//! Validate and operate on selected filesystem trees through file descriptors.

use crate::policy::{MAX_SELECTED_PATHS, Policy, normal_absolute};
use crate::{Error, Result, logging};
use rustix::fs::{Access, AtFlags, FlockOperation, Mode, OFlags};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::ffi::{CString, OsStr, OsString};
use std::fs::{File, Metadata};
use std::io::Read;
use std::os::fd::AsRawFd;
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::fs::{FileExt, MetadataExt};
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

mod quarantine;
use quarantine::Quarantine;

/// Budget for one installation or peer identity verification.
///
/// Each check walks the whole app tree and validates every nested signature;
/// the margin absorbs cold caches and incident load.
pub(crate) const VERIFICATION_BUDGET: Duration = Duration::from_secs(8);
// The app allows ten seconds for each identity-checked challenge and request.
const _: () = assert!(VERIFICATION_BUDGET.as_secs() < 10);

/// Bound filesystem verification to a deadline and service stop signal.
pub(crate) struct Verification<'a> {
    pub(crate) deadline: Instant,
    pub(crate) stop: &'a AtomicBool,
}

impl Verification<'_> {
    /// Fail closed when verification is cancelled or expires.
    pub(crate) fn check(&self) -> Result<()> {
        if self.stop.load(Ordering::Acquire) {
            return Err(Error::Denied.context("verification_stopped"));
        }
        if Instant::now() >= self.deadline {
            return Err(Error::Denied.context("verification_deadline"));
        }
        Ok(())
    }
}

/// Reject embedded NUL bytes before passing a filename to libc.
fn c_name(name: &OsStr) -> Result<CString> {
    CString::new(name.as_bytes()).map_err(|_| Error::Invalid)
}

/// Open relative to a live directory without following the final symlink.
pub(crate) fn open_at(parent: &File, name: &OsStr, flags: i32, mode: u32) -> Result<File> {
    let name = c_name(name)?;
    let flags = OFlags::from_bits_retain(flags as u32) | OFlags::NOFOLLOW | OFlags::CLOEXEC;
    let mode = u16::try_from(mode).map_err(|_| Error::Invalid)?;
    let fd = rustix::fs::openat(parent, name.as_c_str(), flags, Mode::from_bits_retain(mode))
        .map_err(std::io::Error::from)?;
    Ok(File::from(fd))
}

/// Open an absolute path component by component, optionally verifying ownership.
pub(crate) fn open_absolute(
    path: &Path,
    directory: bool,
    trusted_owner: Option<u32>,
) -> Result<File> {
    open_absolute_checked(path, directory, trusted_owner, None)
}

/// Traverse without following symlinks and honor an optional verification deadline.
fn open_absolute_checked(
    path: &Path,
    directory: bool,
    trusted_owner: Option<u32>,
    verification: Option<&Verification<'_>>,
) -> Result<File> {
    if !normal_absolute(path) {
        return Err(Error::Invalid);
    }
    let mut parent = File::open("/")?;
    let components = absolute_components(path);
    for (index, name) in components.iter().enumerate() {
        let is_directory = directory || index + 1 < components.len();
        parent = open_absolute_component(&parent, name, is_directory, trusted_owner, verification)?;
    }
    if let Some(owner) = trusted_owner {
        trusted(&parent, owner, verification)?;
    }
    Ok(parent)
}

/// Return only normal path components after the caller validates absoluteness.
fn absolute_components(path: &Path) -> Vec<&OsStr> {
    path.components()
        .filter_map(|component| match component {
            Component::Normal(name) => Some(name),
            _ => None,
        })
        .collect()
}

/// Check the live parent before opening one no-follow path component.
fn open_absolute_component(
    parent: &File,
    name: &OsStr,
    directory: bool,
    trusted_owner: Option<u32>,
    verification: Option<&Verification<'_>>,
) -> Result<File> {
    if let Some(verification) = verification {
        verification.check()?;
    }
    if let Some(owner) = trusted_owner {
        trusted(parent, owner, verification)?;
    }
    open_at(
        parent,
        name,
        libc::O_RDONLY | libc::O_NONBLOCK | if directory { libc::O_DIRECTORY } else { 0 },
        0,
    )
}

/// Require trusted ownership and reject group, world and ACL write access.
fn trusted(file: &File, owner: u32, verification: Option<&Verification<'_>>) -> Result<()> {
    let metadata = file.metadata()?;
    if metadata.uid() != owner || metadata.mode() & 0o022 != 0 {
        return Err(Error::Denied);
    }
    no_write_acl(file, verification)
}

/// Reject ACL allow entries granting write-like permissions to any principal.
pub(crate) fn no_write_acl(file: &File, verification: Option<&Verification<'_>>) -> Result<()> {
    use std::ffi::c_void;
    unsafe extern "C" {
        /// Obtain the extended ACL associated with a file descriptor.
        fn acl_get_fd_np(fd: i32, kind: u32) -> *mut c_void;
        /// Iterate the entries in an open ACL.
        fn acl_get_entry(acl: *mut c_void, id: i32, entry: *mut *mut c_void) -> i32;
        /// Read the allow or deny tag of an ACL entry.
        fn acl_get_tag_type(entry: *mut c_void, tag: *mut u32) -> i32;
        /// Borrow the permission set of an ACL entry.
        fn acl_get_permset(entry: *mut c_void, set: *mut *mut c_void) -> i32;
        /// Test a permission bit in a borrowed ACL permission set.
        fn acl_get_perm_np(set: *mut c_void, permission: u32) -> i32;
        /// Release an ACL returned by the native ACL API.
        fn acl_free(acl: *mut c_void) -> i32;
    }
    /// Own the extended ACL returned for an open file descriptor.
    struct Acl(*mut c_void);
    impl Drop for Acl {
        /// Release the ACL obtained from the file descriptor.
        fn drop(&mut self) {
            // SAFETY: This ACL is owned by a successful acl_get_fd_np.
            unsafe {
                acl_free(self.0);
            }
        }
    }
    // SAFETY: ACL_TYPE_EXTENDED is the macOS ACL type; file is live.
    let raw = unsafe { acl_get_fd_np(file.as_raw_fd(), 0x100) };
    if raw.is_null() {
        let error = std::io::Error::last_os_error();
        if error.raw_os_error() == Some(libc::ENOENT) {
            return Ok(());
        }
        return Err(error.into());
    }
    let acl = Acl(raw);
    let mut id = 0;
    loop {
        if let Some(verification) = verification {
            verification.check()?;
        }
        let mut entry = std::ptr::null_mut();
        // SAFETY: ACL and output entry pointer are valid.
        let result = unsafe { acl_get_entry(acl.0, id, &mut entry) };
        if result != 0 {
            let error = std::io::Error::last_os_error();
            if error.raw_os_error() == Some(libc::EINVAL) {
                break;
            }
            return Err(error.into());
        }
        id = -1;
        let mut tag = 0;
        let mut set = std::ptr::null_mut();
        // SAFETY: The entry belongs to the live ACL; both output pointers are correctly sized.
        if unsafe { acl_get_tag_type(entry, &mut tag) } != 0
            // SAFETY: The same live entry and a valid output pointer are used.
            || unsafe { acl_get_permset(entry, &mut set) } != 0
        {
            return Err(std::io::Error::last_os_error().into());
        }
        if tag == 1 {
            for permission in [
                1 << 2,
                1 << 4,
                1 << 5,
                1 << 6,
                1 << 8,
                1 << 10,
                1 << 12,
                1 << 13,
            ] {
                // SAFETY: The permission set belongs to the live ACL; these are macOS write permissions.
                match unsafe { acl_get_perm_np(set, permission) } {
                    0 => {}
                    1 => return Err(Error::Denied),
                    _ => return Err(std::io::Error::last_os_error().into()),
                }
            }
        }
    }
    Ok(())
}

/// Remove a named file or directory relative to the validated parent descriptor.
pub(crate) fn unlink_at(parent: &File, name: &OsStr, directory: bool) -> Result<()> {
    let name = c_name(name)?;
    let flags = if directory {
        AtFlags::REMOVEDIR
    } else {
        AtFlags::empty()
    };
    rustix::fs::unlinkat(parent, name.as_c_str(), flags).map_err(std::io::Error::from)?;
    Ok(())
}

/// Enumerate at most the specified number of entries from an open directory.
fn names(directory: &File, limit: usize) -> Result<Vec<OsString>> {
    names_checked(directory, limit, None)
}

/// Enumerate bounded directory entries while honoring optional cancellation.
fn names_checked(
    directory: &File,
    limit: usize,
    verification: Option<&Verification<'_>>,
) -> Result<Vec<OsString>> {
    let mut directory =
        rustix::fs::Dir::new(directory.try_clone()?).map_err(std::io::Error::from)?;
    read_directory_entries(&mut directory, limit, verification)
}

/// Consume directory entries until EOF, cancellation, error or the supplied bound.
fn read_directory_entries(
    directory: &mut rustix::fs::Dir,
    limit: usize,
    verification: Option<&Verification<'_>>,
) -> Result<Vec<OsString>> {
    let mut entries = Vec::new();
    loop {
        if let Some(verification) = verification {
            verification.check()?;
        }
        let Some(entry) = directory.read() else {
            break;
        };
        let entry = entry.map_err(std::io::Error::from)?;
        let name = entry.file_name().to_bytes();
        if name != b"." && name != b".." {
            if entries.len() >= limit {
                return Err(Error::Capacity);
            }
            entries.push(OsString::from_vec(name.to_vec()));
        }
    }
    Ok(entries)
}

/// Resolves the running executable through the kernel process table.
///
/// Unlike `std::env::current_exe`, the result does not depend on the path
/// supplied by the launching process.
///
/// # Errors
/// Rejects failed kernel lookups and unterminated or relative paths.
pub fn running_executable() -> Result<PathBuf> {
    let mut bytes = [0u8; libc::PROC_PIDPATHINFO_MAXSIZE as usize];
    // SAFETY: proc_pidpath writes at most the provided buffer length.
    let length = unsafe {
        libc::proc_pidpath(
            rustix::process::getpid().as_raw_pid(),
            bytes.as_mut_ptr().cast(),
            bytes.len() as u32,
        )
    };
    if length <= 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    let path = Path::new(OsStr::from_bytes(
        crate::bounded_c_string(&bytes)?.to_bytes(),
    ));
    if !path.is_absolute() {
        return Err(Error::Denied);
    }
    Ok(path.to_path_buf())
}

/// Verifies an entire root-owned installation tree without following symlinks.
///
/// # Errors
/// Rejects untrusted metadata, ACLs, limits, timeout and filesystem failures.
pub fn immutable_installation(path: &Path) -> Result<()> {
    let stop = AtomicBool::new(false);
    immutable_installation_checked(
        path,
        &Verification {
            deadline: Instant::now() + VERIFICATION_BUDGET,
            stop: &stop,
        },
    )
}

/// Validate the root-owned installation tree within the caller's deadline.
pub(crate) fn immutable_installation_checked(
    path: &Path,
    verification: &Verification<'_>,
) -> Result<()> {
    verification.check()?;
    let file = open_absolute_checked(path, false, Some(0), Some(verification))?;
    let mut remaining = 100_000;
    /// Recursively validate ownership, permissions, ACLs, types and link counts.
    fn check(
        file: File,
        remaining: &mut usize,
        depth: usize,
        verification: &Verification<'_>,
    ) -> Result<()> {
        verification.check()?;
        if *remaining == 0 || depth > 64 {
            return Err(Error::Capacity);
        }
        *remaining -= 1;
        let metadata = check_installation_metadata(&file, verification)?;
        if metadata.is_dir() {
            check_installation_children(&file, remaining, depth, verification)?;
        }
        verification.check()?;
        Ok(())
    }
    /// Validate metadata and ACLs, retaining the snapshot for traversal.
    fn check_installation_metadata(
        file: &File,
        verification: &Verification<'_>,
    ) -> Result<Metadata> {
        let metadata = file.metadata()?;
        no_write_acl(file, Some(verification))?;
        if metadata.uid() != 0
            || metadata.mode() & 0o022 != 0
            || (!metadata.is_dir() && !metadata.is_file())
            || (metadata.is_file() && metadata.nlink() != 1)
        {
            return Err(Error::Denied);
        }
        Ok(metadata)
    }
    /// Visit each installation child under the same shared limits.
    fn check_installation_children(
        file: &File,
        remaining: &mut usize,
        depth: usize,
        verification: &Verification<'_>,
    ) -> Result<()> {
        for name in names_checked(file, *remaining, Some(verification))? {
            verification.check()?;
            let child = open_at(file, &name, libc::O_RDONLY | libc::O_NONBLOCK, 0)?;
            check(child, remaining, depth + 1, verification)?;
        }
        Ok(())
    }
    check(file, &mut remaining, 0, verification)
}

/// Keep open descriptors and original identity for one preflighted filesystem entry.
struct Node {
    file: PreflightFile,
    parent: File,
    name: OsString,
    original: Metadata,
}

/// Bind an advisory lock to the operation, not inherited descriptor lifetime.
struct PreflightFile {
    file: File,
    locked: bool,
}

impl PreflightFile {
    /// Acquire exclusively without waiting or weakening a real lock conflict.
    fn new(file: File, locked: bool) -> Result<Self> {
        if locked
            && let Err(error) = rustix::fs::flock(&file, FlockOperation::NonBlockingLockExclusive)
        {
            let source = std::io::Error::from(error);
            logging::event(&format!(
                "filesystem_lock_failed operation=exclusive_nonblocking errno={} \
                     io_kind={:?} lock_conflict={}",
                source.raw_os_error().unwrap_or(0),
                source.kind(),
                source.kind() == std::io::ErrorKind::WouldBlock
            ));
            return Err(Error::Busy);
        }
        Ok(Self { file, locked })
    }
}

impl std::ops::Deref for PreflightFile {
    type Target = File;

    /// Borrow the descriptor without transferring its lock ownership.
    fn deref(&self) -> &File {
        &self.file
    }
}

impl Drop for PreflightFile {
    /// Explicitly release even when a forked process still holds a duplicate.
    fn drop(&mut self) {
        if self.locked
            && let Err(error) = rustix::fs::flock(&self.file, FlockOperation::Unlock)
        {
            logging::event(&format!(
                "filesystem_unlock_failed errno={}",
                std::io::Error::from(error).raw_os_error().unwrap_or(0)
            ));
        }
    }
}

/// Enforce aggregate entry and byte limits across one filesystem operation.
#[derive(Clone, Copy)]
struct ResourceBudget {
    entries: usize,
    bytes: u64,
}

impl From<&Policy> for ResourceBudget {
    /// Initialize the shared resource budget from policy ceilings.
    fn from(policy: &Policy) -> Self {
        Self {
            entries: policy.max_entries,
            bytes: policy.max_bytes,
        }
    }
}

/// Compare filesystem identity by device and inode.
fn same(left: &Metadata, right: &Metadata) -> bool {
    left.dev() == right.dev() && left.ino() == right.ino()
}

/// Require user ownership and reject nonregular or multiply linked files.
fn check_owner(metadata: &Metadata, uid: u32) -> Result<()> {
    if metadata.uid() != uid
        || (!metadata.is_dir() && (!metadata.is_file() || metadata.nlink() != 1))
    {
        return Err(Error::Denied);
    }
    Ok(())
}

/// Hold bounded, descriptor-backed preflight state for a selected batch.
struct Plan<'a> {
    policy: &'a Policy,
    budget: ResourceBudget,
    nodes: Vec<Node>,
    seen: HashSet<(u64, u64)>,
    bytes: u64,
    roots: Vec<usize>,
    lock: bool,
    deadline: Instant,
    best_effort: bool,
    incomplete: bool,
}

impl Plan<'_> {
    /// Validate and record a subtree, subject to identity, scope and resource limits.
    fn visit(
        &mut self,
        parent: File,
        name: OsString,
        path: PathBuf,
        device: u64,
        depth: usize,
    ) -> Result<()> {
        self.check_visit_limits(&path, depth)?;
        let (probe, metadata) = self.probe_visit(&parent, &name, device)?;
        let file = self.open_visit_file(&parent, &name, probe, &metadata)?;
        let opened = self.check_visit_opened(&file, &metadata)?;
        let directory = if opened.is_dir() {
            Some(file.try_clone()?)
        } else {
            None
        };
        self.nodes.push(Node {
            parent,
            name,
            original: opened,
            file,
        });
        if let Some(directory) = directory {
            self.visit_children(&directory, &path, device, depth)?;
        }
        Ok(())
    }

    /// Validate the parent and bind a new entry identity to the traversal.
    fn probe_visit(
        &mut self,
        parent: &File,
        name: &OsStr,
        device: u64,
    ) -> Result<(File, Metadata)> {
        writable_directory(parent)?;
        let probe = open_at(parent, name, libc::O_RDONLY | libc::O_NONBLOCK, 0)?;
        let metadata = probe.metadata()?;
        check_owner(&metadata, self.policy.uid)?;
        if metadata.dev() != device || !self.seen.insert((metadata.dev(), metadata.ino())) {
            return Err(Error::Denied);
        }
        Ok((probe, metadata))
    }

    /// Check the deadline, path and structural limits before opening an entry.
    fn check_visit_limits(&self, path: &Path, depth: usize) -> Result<()> {
        if Instant::now() >= self.deadline {
            return Err(Error::Deadline {
                phase: "filesystem_preflight",
            });
        }
        if !self.policy.permits_path(path) {
            return Err(Error::Denied);
        }
        if depth > 64 {
            return Err(Error::DepthLimit);
        }
        if self.nodes.len() >= self.budget.entries {
            return Err(Error::EntryLimit);
        }
        Ok(())
    }

    /// Open a writable file or check directory access and account for its bytes.
    fn open_visit_file(
        &mut self,
        parent: &File,
        name: &OsStr,
        probe: File,
        metadata: &Metadata,
    ) -> Result<PreflightFile> {
        if metadata.is_file() {
            let writable = open_at(parent, name, libc::O_RDWR | libc::O_NONBLOCK, 0)?;
            if !same(metadata, &writable.metadata()?) {
                return Err(Error::Denied);
            }
            let writable = PreflightFile::new(writable, self.lock)?;
            let bytes = self
                .bytes
                .checked_add(metadata.len())
                .ok_or(Error::SizeLimit)?;
            if bytes > self.budget.bytes {
                return Err(Error::SizeLimit);
            }
            self.bytes = bytes;
            Ok(writable)
        } else {
            writable_directory(&probe)?;
            PreflightFile::new(probe, false)
        }
    }

    /// Bind the baseline to the final open descriptor after checking identity and content.
    fn check_visit_opened(&self, file: &File, metadata: &Metadata) -> Result<Metadata> {
        // macOS may change ctime on O_RDWR open without a content write.
        // Bind subsequent checks to that opened descriptor, not the probe.
        let opened = file.metadata()?;
        check_owner(&opened, self.policy.uid)?;
        if !same(metadata, &opened)
            || metadata.len() != opened.len()
            || metadata.mtime() != opened.mtime()
            || metadata.mtime_nsec() != opened.mtime_nsec()
        {
            return Err(Error::Denied);
        }
        Ok(opened)
    }

    /// Traverse children in enumeration order, recording best-effort failures.
    fn visit_children(
        &mut self,
        file: &File,
        path: &Path,
        device: u64,
        depth: usize,
    ) -> Result<()> {
        let children = names(file, self.budget.entries).map_err(|error| {
            if matches!(error, Error::Capacity) {
                Error::EntryLimit
            } else {
                error
            }
        })?;
        for name in children {
            let child_path = path.join(&name);
            if let Err(error) = self.visit(file.try_clone()?, name, child_path, device, depth + 1) {
                if !self.best_effort {
                    return Err(error);
                }
                self.incomplete = true;
                logging::event(&format!(
                    "shred_child_preflight_failed code={} {}",
                    error.code(),
                    error.diagnostic()
                ));
            }
        }
        Ok(())
    }
}

/// Check effective write and search access, including ACL enforcement.
fn writable_directory(directory: &File) -> Result<()> {
    rustix::fs::accessat(
        directory,
        c".",
        Access::WRITE_OK | Access::EXEC_OK,
        AtFlags::EACCESS,
    )
    .map_err(std::io::Error::from)?;
    Ok(())
}

/// Detect identity, size or timestamp changes since the expected snapshot.
fn stable(expected: &Metadata, current: &Metadata) -> bool {
    same(expected, current)
        && expected.len() == current.len()
        && expected.mtime() == current.mtime()
        && expected.mtime_nsec() == current.mtime_nsec()
        && expected.ctime() == current.ctime()
        && expected.ctime_nsec() == current.ctime_nsec()
}

/// Recheck ownership, open-descriptor identity and expected file metadata.
fn verify(node: &Node, uid: u32, expected: &Metadata) -> Result<()> {
    let metadata = node.file.metadata()?;
    check_owner(&metadata, uid)?;
    let current = open_at(
        &node.parent,
        &node.name,
        libc::O_RDONLY | libc::O_NONBLOCK,
        0,
    )?;
    if !same(&metadata, &node.original) || !same(&metadata, &current.metadata()?) {
        return Err(Error::Denied);
    }
    if metadata.is_file() && (!stable(expected, &metadata) || metadata.len() != node.original.len())
    {
        return Err(Error::Unknown);
    }
    Ok(())
}

/// Preflight a complete selection with locks and the policy deadline.
fn preflight<'a>(policy: &'a Policy, paths: &[String]) -> Result<Plan<'a>> {
    preflight_until(
        policy,
        paths,
        ResourceBudget::from(policy),
        true,
        false,
        Instant::now() + Duration::from_secs(policy.action_timeout_seconds),
    )
}

/// Preflight a selection using the supplied resource budget and deadline.
fn preflight_until<'a>(
    policy: &'a Policy,
    paths: &[String],
    budget: ResourceBudget,
    lock: bool,
    best_effort: bool,
    deadline: Instant,
) -> Result<Plan<'a>> {
    preflight_until_scoped(policy, paths, budget, lock, best_effort, deadline, None)
}

/// Bind selected paths to optional mount identities and validate all planned nodes.
fn preflight_until_scoped<'a>(
    policy: &'a Policy,
    paths: &[String],
    budget: ResourceBudget,
    lock: bool,
    best_effort: bool,
    deadline: Instant,
    scope: Option<&'a crate::session::FilesystemScope>,
) -> Result<Plan<'a>> {
    validate_preflight_selection(policy, paths, scope)?;
    let mut plan = Plan {
        policy,
        budget,
        nodes: Vec::new(),
        seen: HashSet::new(),
        bytes: 0,
        roots: Vec::new(),
        lock,
        deadline,
        best_effort,
        incomplete: false,
    };
    for path in paths {
        preflight_path(&mut plan, policy, path, scope)?;
    }
    verify_preflight_nodes(&plan, deadline)?;
    Ok(plan)
}

/// Reject invalid selection bounds before validating any optional filesystem scope.
fn validate_preflight_selection(
    policy: &Policy,
    paths: &[String],
    scope: Option<&crate::session::FilesystemScope>,
) -> Result<()> {
    if paths.is_empty() || paths.len() > MAX_SELECTED_PATHS {
        return Err(Error::Invalid);
    }
    if let Some(scope) = scope {
        scope.validate(policy)?;
    }
    Ok(())
}

/// Open and bind one selected root before adding it to the shared preflight plan.
fn preflight_path(
    plan: &mut Plan<'_>,
    policy: &Policy,
    selected: &str,
    scope: Option<&crate::session::FilesystemScope>,
) -> Result<()> {
    let path = Path::new(selected);
    if !policy.permits_path(path) {
        return Err(Error::Denied);
    }
    let parent = open_absolute(path.parent().ok_or(Error::Invalid)?, true, None)?;
    if let Some(scope) = scope {
        scope.verify_target_parent(path, &parent)?;
    }
    let device = parent.metadata()?.dev();
    plan.roots.push(plan.nodes.len());
    plan.visit(
        parent,
        path.file_name().ok_or(Error::Invalid)?.to_owned(),
        path.to_owned(),
        device,
        0,
    )
}

/// Recheck every recorded node against its original identity within the deadline.
fn verify_preflight_nodes(plan: &Plan<'_>, deadline: Instant) -> Result<()> {
    for node in &plan.nodes {
        if Instant::now() >= deadline {
            return Err(Error::Deadline {
                phase: "filesystem_preflight",
            });
        }
        verify(node, plan.policy.uid, &node.original)?;
    }
    if Instant::now() >= deadline {
        return Err(Error::Deadline {
            phase: "filesystem_preflight",
        });
    }
    Ok(())
}

/// Overwrite the validated file and verify the final pass without changing its size.
fn overwrite(
    node: &Node,
    uid: u32,
    random: &mut impl Read,
    buffer: &mut [u8],
    deadline: Instant,
) -> Result<Metadata> {
    let mut expected = node.original.clone();
    let passes = overwrite_pass_count(expected.len());
    for pass in 0..passes {
        let written = overwrite_pass(node, uid, random, buffer, deadline, &mut expected)?;
        if pass + 1 == passes {
            verify_overwrite_contents(node, uid, buffer, deadline, &expected, written)?;
        }
    }
    Ok(expected)
}

/// Use one overwrite pass from 100 MiB upward, three below.
fn overwrite_pass_count(size: u64) -> usize {
    if size >= 100 * 1024 * 1024 { 1 } else { 3 }
}

/// Write and revalidate one overwrite pass, returning its digest for final comparison.
fn overwrite_pass(
    node: &Node,
    uid: u32,
    random: &mut impl Read,
    buffer: &mut [u8],
    deadline: Instant,
    expected: &mut Metadata,
) -> Result<Sha256> {
    let mut written = Sha256::new();
    let mut position = 0;
    while position < node.original.len() {
        position = overwrite_chunk(
            node,
            uid,
            random,
            (buffer, &mut written),
            deadline,
            expected,
            position,
        )?;
    }
    node.file.sync_all()?;
    verify(node, uid, expected)?;
    Ok(written)
}

/// Write one bounded chunk only after checking its deadline and current identity.
fn overwrite_chunk(
    node: &Node,
    uid: u32,
    random: &mut impl Read,
    output: (&mut [u8], &mut Sha256),
    deadline: Instant,
    expected: &mut Metadata,
    position: u64,
) -> Result<u64> {
    let (buffer, written) = output;
    check_deadline(deadline)?;
    verify(node, uid, expected)?;
    let size = (node.original.len() - position).min(buffer.len() as u64) as usize;
    random.read_exact(&mut buffer[..size])?;
    node.file.write_all_at(&buffer[..size], position)?;
    written.update(&buffer[..size]);
    *expected = node.file.metadata()?;
    check_owner(expected, uid)?;
    if expected.len() != node.original.len() {
        return Err(Error::Unknown);
    }
    Ok(position + size as u64)
}

/// Compare the final pass with the bytes read back from the same open descriptor.
fn verify_overwrite_contents(
    node: &Node,
    uid: u32,
    buffer: &mut [u8],
    deadline: Instant,
    expected: &Metadata,
    written: Sha256,
) -> Result<()> {
    let mut observed = Sha256::new();
    let mut position = 0;
    while position < node.original.len() {
        check_deadline(deadline)?;
        let size = (node.original.len() - position).min(buffer.len() as u64) as usize;
        node.file.read_exact_at(&mut buffer[..size], position)?;
        observed.update(&buffer[..size]);
        position += size as u64;
    }
    if written.finalize() != observed.finalize() {
        return Err(Error::Unknown);
    }
    verify(node, uid, expected)
}

/// Overwrites and removes a validated selection with all-or-error preflight.
///
/// # Errors
/// Rejects invalid policy or unsafe paths and reports incomplete operations.
pub fn shred(policy: &Policy, paths: &[String]) -> Result<()> {
    policy.validate()?;
    execute_plan(preflight(policy, paths)?)
}

/// Treat an expired mutation deadline as an uncertain outcome.
fn check_deadline(deadline: Instant) -> Result<()> {
    if Instant::now() >= deadline {
        return Err(Error::Unknown);
    }
    Ok(())
}

/// Execute a preflighted plan and attempt quarantine recovery after failure.
fn execute_plan(mut plan: Plan<'_>) -> Result<()> {
    let mut quarantines = Vec::new();
    let result = execute_claimed_plan(&mut plan, &mut quarantines);
    if result.is_err() {
        let mut recovery_failed = false;
        for quarantine in quarantines.iter_mut().rev() {
            if quarantine.recover().is_err() {
                recovery_failed = true;
                logging::error("quarantine_recovery_failed_recovery_required");
            }
        }
        if recovery_failed {
            return Err(Error::Unknown);
        }
    }
    result
}

/// Claim selected roots before overwriting and removing their validated contents.
fn execute_claimed_plan(plan: &mut Plan<'_>, quarantines: &mut Vec<Quarantine>) -> Result<()> {
    let policy = plan.policy;
    for index in &plan.roots {
        check_deadline(plan.deadline)?;
        quarantines.push(Quarantine::claim(&mut plan.nodes[*index], policy.uid)?);
    }
    let mut random = File::open("/dev/urandom")?;
    let mut buffer = vec![0; 64 * 1024];
    let mut incomplete = plan.incomplete;
    execute_files(plan, &mut random, &mut buffer, &mut incomplete)?;
    execute_directories(plan, &mut incomplete)?;
    if incomplete {
        return Err(Error::Unknown);
    }
    for quarantine in quarantines {
        quarantine.finish()?;
    }
    Ok(())
}

/// Process files in plan order and preserve best-effort failure reporting.
fn execute_files(
    plan: &Plan<'_>,
    random: &mut File,
    buffer: &mut [u8],
    incomplete: &mut bool,
) -> Result<()> {
    let mut files_left = plan
        .nodes
        .iter()
        .filter(|node| node.original.is_file())
        .count();
    for node in &plan.nodes {
        if node.original.is_file() {
            let file_deadline = if plan.best_effort {
                Instant::now()
                    + plan.deadline.saturating_duration_since(Instant::now())
                        / files_left.max(1) as u32
            } else {
                plan.deadline
            };
            files_left = files_left.saturating_sub(1);
            let result = execute_file(node, plan.policy.uid, random, buffer, file_deadline);
            if let Err(error) = result {
                if !plan.best_effort {
                    return Err(error);
                }
                *incomplete = true;
                logging::event(&format!(
                    "shred_child_execution_failed code={} {}",
                    error.code(),
                    error.diagnostic()
                ));
            }
        }
    }
    Ok(())
}

/// Overwrite, verify and unlink one already claimed file.
fn execute_file(
    node: &Node,
    uid: u32,
    random: &mut File,
    buffer: &mut [u8],
    deadline: Instant,
) -> Result<()> {
    check_deadline(deadline)?;
    verify(node, uid, &node.original)?;
    let expected = overwrite(node, uid, random, buffer, deadline)?;
    verify(node, uid, &expected)?;
    unlink_at(&node.parent, &node.name, false)?;
    node.parent.sync_all()?;
    Ok(())
}

/// Remove directories bottom-up and preserve best-effort failure reporting.
fn execute_directories(plan: &Plan<'_>, incomplete: &mut bool) -> Result<()> {
    for node in plan.nodes.iter().rev().filter(|n| n.original.is_dir()) {
        let result = execute_directory(node, plan.policy.uid, plan.deadline);
        if let Err(error) = result {
            if !plan.best_effort {
                return Err(error);
            }
            *incomplete = true;
            logging::event(&format!(
                "shred_directory_not_completed code={} {}",
                error.code(),
                error.diagnostic()
            ));
        }
    }
    Ok(())
}

/// Verify and remove one already claimed directory.
fn execute_directory(node: &Node, uid: u32, deadline: Instant) -> Result<()> {
    check_deadline(deadline)?;
    verify(node, uid, &node.original)?;
    unlink_at(&node.parent, &node.name, true)?;
    node.parent.sync_all()?;
    Ok(())
}

#[derive(Debug, Default, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
/// Completion status indexed by the original target order.
pub struct ShredReport {
    /// Targets fully completed.
    pub completed_indices: Vec<usize>,
    /// Targets not fully completed; do not retry automatically.
    pub failed_indices: Vec<usize>,
    /// Sanitized reasons in the same order as failed_indices.
    #[serde(default)]
    pub failure_reasons: Vec<String>,
}

/// Reduce detailed errors to a sanitized per-target failure category.
fn shred_failure_reason(error: &Error) -> &'static str {
    match error {
        Error::Context { source, .. } => shred_failure_reason(source),
        Error::Io(source) | Error::ContextIo { source, .. }
            if source.kind() == std::io::ErrorKind::NotFound =>
        {
            "missing"
        }
        Error::Io(_) | Error::ContextIo { .. } => "io_error",
        _ => "other",
    }
}

/// Derive a node's current parent path from its open descriptor.
fn node_path(node: &Node) -> Result<std::path::PathBuf> {
    let mut bytes = [0u8; 1024];
    // SAFETY: F_GETPATH fills a MAXPATHLEN-sized buffer for the live directory descriptor.
    if unsafe { libc::fcntl(node.parent.as_raw_fd(), libc::F_GETPATH, bytes.as_mut_ptr()) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    let bytes = crate::bounded_c_string(&bytes)?.to_bytes();
    Ok(Path::new(OsStr::from_bytes(bytes)).join(&node.name))
}

/// Reserve part of the action budget for reporting the worker outcome.
fn shred_deadline(start: Instant, policy: &Policy) -> Instant {
    start + Duration::from_secs(policy.action_timeout_seconds.saturating_sub(1))
}

/// Processes targets independently under one aggregate resource budget.
///
/// # Errors
/// Rejects invalid policy or selection before processing; individual failures
/// are reported by index and may have partially modified data.
pub fn shred_batch(
    policy: &Policy,
    paths: &[String],
    force: bool,
    client_pid: u32,
) -> Result<ShredReport> {
    shred_batch_scoped(policy, paths, force, client_pid, None)
}

/// Processes targets using a root-derived mount identity snapshot.
///
/// # Errors
/// Rejects invalid policy/scope or reports per-target incomplete operations.
pub fn shred_batch_scoped(
    policy: &Policy,
    paths: &[String],
    force: bool,
    client_pid: u32,
    scope: Option<&crate::session::FilesystemScope>,
) -> Result<ShredReport> {
    validate_shred_batch(policy, paths, scope)?;
    let start = Instant::now();
    // Leave room for serialization and the parent's kill/reap margin.
    let deadline = shred_deadline(start, policy);
    let kill_deadline = start + Duration::from_millis(1500);
    let excluded = force_exclusions(force, client_pid);
    let mut report = ShredReport::default();
    let mut remaining = ResourceBudget::from(policy);
    for (index, path) in paths.iter().enumerate() {
        let left = paths.len() - index;
        let budget = deadline.saturating_duration_since(Instant::now()) / left as u32;
        let target_deadline = Instant::now() + budget;
        let result = shred_batch_target(
            policy,
            path,
            &mut remaining,
            excluded.as_ref(),
            target_deadline,
            kill_deadline,
            scope,
        );
        record_shred_target(&mut report, index, result);
    }
    Ok(report)
}

/// Validate batch policy, scope and nonoverlapping selected paths before work begins.
fn validate_shred_batch(
    policy: &Policy,
    paths: &[String],
    scope: Option<&crate::session::FilesystemScope>,
) -> Result<()> {
    policy.validate()?;
    if let Some(scope) = scope {
        scope.validate(policy)?;
    }
    if paths.is_empty() || paths.len() > MAX_SELECTED_PATHS {
        return Err(Error::Invalid);
    }
    let mut unique = HashSet::new();
    for path in paths {
        validate_shred_path(policy, paths, &mut unique, path)?;
    }
    Ok(())
}

/// Reject an unauthorized, repeated or ancestor-overlapping target in original order.
fn validate_shred_path<'a>(
    policy: &Policy,
    paths: &'a [String],
    unique: &mut HashSet<&'a String>,
    path: &'a String,
) -> Result<()> {
    if !policy.permits_path(Path::new(path))
        || !unique.insert(path)
        || paths
            .iter()
            .any(|other| other != path && Path::new(path).starts_with(other))
    {
        return Err(Error::Denied);
    }
    Ok(())
}

/// Resolve protected processes once; lookup failure disables killing, not shredding.
fn force_exclusions(force: bool, client_pid: u32) -> Option<HashSet<i32>> {
    if force {
        match crate::holders::protected(client_pid) {
            Ok(excluded) => Some(excluded),
            Err(_) => {
                logging::event("force_shred_protection_lookup_failed_killing_disabled");
                None
            }
        }
    } else {
        None
    }
}

/// Preflight, optionally terminate eligible holders, then execute one target.
fn shred_batch_target(
    policy: &Policy,
    path: &String,
    remaining: &mut ResourceBudget,
    excluded: Option<&HashSet<i32>>,
    target_deadline: Instant,
    kill_deadline: Instant,
    scope: Option<&crate::session::FilesystemScope>,
) -> Result<()> {
    check_deadline(target_deadline)?;
    let selection = std::slice::from_ref(path);
    if let Some(excluded) = excluded {
        let plan = preflight_until_scoped(
            policy,
            selection,
            *remaining,
            false,
            true,
            target_deadline,
            scope,
        )?;
        terminate_batch_holders(&plan, policy, excluded, kill_deadline, target_deadline)?;
    }
    let plan = preflight_until_scoped(
        policy,
        selection,
        *remaining,
        true,
        true,
        target_deadline,
        scope,
    )?;
    remaining.bytes = remaining.bytes.saturating_sub(plan.bytes);
    remaining.entries = remaining.entries.saturating_sub(plan.nodes.len());
    execute_plan(plan)
}

/// Attempt force-holder handling under the shared kill deadline.
fn terminate_batch_holders(
    plan: &Plan<'_>,
    policy: &Policy,
    excluded: &HashSet<i32>,
    kill_deadline: Instant,
    target_deadline: Instant,
) -> Result<()> {
    for node in &plan.nodes {
        if Instant::now() >= kill_deadline {
            logging::event("force_shred_holder_budget_exhausted");
            break;
        }
        if crate::holders::terminate(
            &node_path(node)?,
            policy.uid,
            (node.original.dev(), node.original.ino()),
            excluded,
            kill_deadline.min(target_deadline),
        )
        .is_err()
        {
            logging::event("force_shred_holder_scan_failed");
        }
    }
    Ok(())
}

/// Record each target's outcome with a sanitized failure category.
fn record_shred_target(report: &mut ShredReport, index: usize, result: Result<()>) {
    match result {
        Ok(()) => report.completed_indices.push(index),
        Err(error) => {
            logging::event(&format!(
                "shred_target_not_completed index={index} code={} {}",
                error.code(),
                error.diagnostic()
            ));
            report.failed_indices.push(index);
            report
                .failure_reasons
                .push(shred_failure_reason(&error).to_owned());
        }
    }
}

/// Checks whether a selection passes filesystem preflight without modifying it.
///
/// # Errors
/// Rejects invalid policy, inaccessible targets and unsafe metadata.
pub fn permissions(policy: &Policy, paths: &[String]) -> Result<()> {
    permissions_scoped(policy, paths, None)
}

/// Probe fixed protected directories without reading or enumerating their contents.
pub(crate) fn privacy_access(home: &Path) -> &'static str {
    // Fixed protected directories only; never enumerate or read their data.
    for (index, relative) in ["Library/Safari", "Library/Mail", "Library/Messages"]
        .iter()
        .enumerate()
    {
        match open_absolute(&home.join(relative), true, None) {
            Ok(_) => return "accessible",
            Err(error) => {
                logging::event(&format!(
                    "privacy_probe_failed candidate={index} code={} {}",
                    error.code(),
                    error.diagnostic()
                ));
                if matches!(
                    error,
                    Error::Io(ref source) | Error::ContextIo { ref source, .. }
                        if source.kind() == std::io::ErrorKind::PermissionDenied
                ) {
                    return "denied";
                }
            }
        }
    }
    "unavailable"
}

/// Checks a selection against a root-derived mount identity snapshot.
///
/// # Errors
/// Rejects invalid policy/scope, inaccessible targets or unsafe metadata.
pub fn permissions_scoped(
    policy: &Policy,
    paths: &[String],
    scope: Option<&crate::session::FilesystemScope>,
) -> Result<()> {
    policy.validate()?;
    if let Some(scope) = scope {
        scope.validate(policy)?;
    }
    let _plan = preflight_until_scoped(
        policy,
        paths,
        ResourceBudget::from(policy),
        true,
        false,
        Instant::now() + Duration::from_secs(policy.action_timeout_seconds),
        scope,
    )?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    /// Absolute traversal opens regular components but never follows substituted symlinks.
    #[test]
    fn absolute_open_rejects_intermediate_and_final_symlinks() {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let real = directory.path().join("real");
        std::fs::create_dir(&real).unwrap();
        let file = real.join("selected");
        std::fs::write(&file, b"inert fixture").unwrap();
        let intermediate = directory.path().join("alias");
        let final_link = directory.path().join("final-link");
        std::os::unix::fs::symlink(&real, &intermediate).unwrap();
        std::os::unix::fs::symlink(&file, &final_link).unwrap();

        assert!(open_absolute_checked(&file, false, None, None).is_ok());
        assert!(open_absolute_checked(&intermediate.join("selected"), false, None, None).is_err());
        assert!(open_absolute_checked(&final_link, false, None, None).is_err());
        assert_eq!(std::fs::read(&file).unwrap(), b"inert fixture");
    }

    /// Descriptor-relative opens retain close-on-exec and refuse symlink targets.
    #[test]
    fn open_at_preserves_descriptor_and_symlink_boundaries() {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let parent = File::open(directory.path()).unwrap();
        std::fs::write(directory.path().join("target"), b"fixture").unwrap();
        std::os::unix::fs::symlink("target", directory.path().join("link")).unwrap();

        let file = open_at(&parent, OsStr::new("target"), libc::O_RDONLY, 0).unwrap();
        assert!(
            rustix::io::fcntl_getfd(&file)
                .unwrap()
                .contains(rustix::io::FdFlags::CLOEXEC)
        );
        assert!(open_at(&parent, OsStr::new("link"), libc::O_RDONLY, 0).is_err());
        assert!(matches!(
            open_at(&parent, OsStr::new("bad\0name"), libc::O_RDONLY, 0),
            Err(Error::Invalid)
        ));
        assert!(matches!(
            open_at(&parent, OsStr::new("target"), libc::O_RDONLY, u32::MAX),
            Err(Error::Invalid)
        ));
        assert_eq!(
            std::fs::read(directory.path().join("target")).unwrap(),
            b"fixture"
        );
    }

    /// Privacy probing opens the designated directory without reading its contents.
    #[test]
    fn privacy_probe_opens_only_fixed_directory_without_reading_contents() {
        let home = tempfile::tempdir().unwrap();
        let root = home.path().canonicalize().unwrap();
        assert_eq!(privacy_access(&root), "unavailable");
        let directory = root.join("Library/Safari");
        std::fs::create_dir_all(&directory).unwrap();
        let file = directory.join("unchanged");
        std::fs::write(&file, b"private fixture").unwrap();
        assert_eq!(privacy_access(&root), "accessible");
        assert_eq!(std::fs::read(file).unwrap(), b"private fixture");
        std::fs::remove_dir_all(&directory).unwrap();
        std::os::unix::fs::symlink(&root, &directory).unwrap();
        assert_eq!(privacy_access(&root), "unavailable");
    }

    /// Fixed fallback locations can be probed without reading protected data.
    #[test]
    fn privacy_probe_uses_fixed_protected_fallbacks_without_reading_data() {
        for relative in ["Library/Mail", "Library/Messages"] {
            let home = tempfile::tempdir().unwrap();
            let root = home.path().canonicalize().unwrap();
            let directory = root.join(relative);
            std::fs::create_dir_all(&directory).unwrap();
            let file = directory.join("unchanged");
            std::fs::write(&file, b"private fixture").unwrap();
            assert_eq!(privacy_access(&root), "accessible");
            assert_eq!(std::fs::read(&file).unwrap(), b"private fixture");
            std::fs::remove_dir_all(&directory).unwrap();
            std::os::unix::fs::symlink(&root, &directory).unwrap();
            assert_eq!(privacy_access(&root), "unavailable");
        }
    }

    /// A denied protected location is not masked by an accessible fallback.
    #[test]
    fn privacy_probe_does_not_bypass_denial_using_an_accessible_fallback() {
        use std::os::unix::fs::PermissionsExt;
        let home = tempfile::tempdir().unwrap();
        let root = home.path().canonicalize().unwrap();
        let safari = root.join("Library/Safari");
        std::fs::create_dir_all(&safari).unwrap();
        std::fs::create_dir_all(root.join("Library/Mail")).unwrap();
        std::fs::set_permissions(&safari, std::fs::Permissions::from_mode(0o0)).unwrap();
        let result = privacy_access(&root);
        std::fs::set_permissions(&safari, std::fs::Permissions::from_mode(0o700)).unwrap();
        assert_eq!(result, "denied");
    }

    /// Shredding leaves time within the policy budget for reporting its result.
    #[test]
    fn shred_work_deadline_reserves_reporting_time_from_policy_budget() {
        let mut policy: Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        let start = Instant::now();
        for seconds in [5, 20, 21, 120] {
            policy.action_timeout_seconds = seconds;
            assert_eq!(
                shred_deadline(start, &policy).duration_since(start),
                Duration::from_secs(seconds - 1)
            );
        }
    }

    /// Batch validation rejects duplicates and ancestor overlap without touching fixtures.
    #[test]
    fn batch_rejects_duplicate_and_overlapping_targets_before_mutation() {
        let (directory, policy, path) = fixture();
        std::fs::remove_file(&path).unwrap();
        std::fs::create_dir(&path).unwrap();
        let child = Path::new(&path).join("child");
        std::fs::write(&child, b"preserve this").unwrap();
        let duplicate = vec![path.clone(), path.clone()];
        assert!(matches!(
            shred_batch_scoped(&policy, &duplicate, false, std::process::id(), None),
            Err(Error::Denied)
        ));
        let overlap = vec![path.clone(), child.to_str().unwrap().to_owned()];
        assert!(matches!(
            shred_batch_scoped(&policy, &overlap, false, std::process::id(), None),
            Err(Error::Denied)
        ));
        assert_eq!(std::fs::read(child).unwrap(), b"preserve this");
        assert!(directory.path().join("selected").is_dir());
    }

    /// Installation verification stops when work expires or is cancelled.
    #[test]
    fn installation_verification_rejects_expired_or_cancelled_work() {
        let directory = tempfile::tempdir_in("target").unwrap();
        let file = File::open(directory.path()).unwrap();
        let stop = AtomicBool::new(false);
        let expired = Verification {
            deadline: Instant::now(),
            stop: &stop,
        };
        assert!(names_checked(&file, 100, Some(&expired)).is_err());
        assert!(immutable_installation_checked(directory.path(), &expired).is_err());
        assert_eq!(
            expired.check().unwrap_err().phase(),
            Some("verification_deadline")
        );
        stop.store(true, Ordering::Release);
        let cancelled = Verification {
            deadline: Instant::now() + Duration::from_secs(30),
            stop: &stop,
        };
        assert!(names_checked(&file, 100, Some(&cancelled)).is_err());
        assert_eq!(
            cancelled.check().unwrap_err().phase(),
            Some("verification_stopped")
        );
    }

    /// The kernel-reported executable path identifies the running test binary.
    #[test]
    fn running_executable_identifies_the_current_binary() {
        let path = running_executable().unwrap();
        assert!(path.is_absolute());
        let running = std::fs::metadata(&path).unwrap();
        let launched = std::fs::metadata(std::env::args_os().next().unwrap()).unwrap();
        assert_eq!(
            (running.dev(), running.ino()),
            (launched.dev(), launched.ino())
        );
    }

    /// Directory enumeration allows exactly the limit and rejects an excess entry.
    #[test]
    fn directory_enumeration_handles_zero_and_exact_entry_limits() {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let descriptor = File::open(directory.path()).unwrap();
        assert!(names(&descriptor, 0).unwrap().is_empty());
        std::fs::write(directory.path().join("one"), b"fixture").unwrap();
        let descriptor = File::open(directory.path()).unwrap();
        assert!(matches!(names(&descriptor, 0), Err(Error::Capacity)));
        let descriptor = File::open(directory.path()).unwrap();
        assert_eq!(names(&descriptor, 1).unwrap(), vec![OsString::from("one")]);
    }

    /// Enumeration remains bound to the open directory after its path is replaced.
    #[test]
    fn directory_enumeration_uses_open_descriptor_after_rename() {
        let parent = tempfile::tempdir_in("target").unwrap();
        let original = parent.path().join("original");
        let moved = parent.path().join("moved");
        std::fs::create_dir(&original).unwrap();
        std::fs::write(original.join("old"), b"fixture").unwrap();
        let descriptor = File::open(&original).unwrap();
        std::fs::rename(&original, &moved).unwrap();
        std::fs::create_dir(&original).unwrap();
        std::fs::write(original.join("replacement"), b"fixture").unwrap();
        assert_eq!(names(&descriptor, 1).unwrap(), vec![OsString::from("old")]);
    }

    /// A failed stream creation must leave the caller's file descriptor usable.
    #[test]
    fn directory_enumeration_rejects_regular_file_without_closing_caller() {
        let parent = tempfile::tempdir_in("target").unwrap();
        let path = parent.path().join("file");
        std::fs::write(&path, b"fixture").unwrap();
        let file = File::open(path).unwrap();
        for _ in 0..64 {
            assert!(names(&file, 1).is_err());
            assert_eq!(file.metadata().unwrap().len(), 7);
        }
    }

    /// Recovery reports a name conflict without replacing either file.
    #[test]
    fn explicit_quarantine_recovery_reports_conflicts_without_replacement() {
        let (_directory, policy, path) = fixture();
        let mut plan = preflight(&policy, std::slice::from_ref(&path)).unwrap();
        let mut quarantine = Quarantine::claim(&mut plan.nodes[0], policy.uid).unwrap();
        std::fs::write(&path, b"replacement").unwrap();
        assert!(quarantine.recover().is_err());
        assert_eq!(std::fs::read(&path).unwrap(), b"replacement");
        assert!(open_at(&quarantine.directory, OsStr::new("item"), libc::O_RDONLY, 0).is_ok());
    }

    /// Create a non-root scoped policy and a populated synthetic target file.
    fn fixture() -> (tempfile::TempDir, Policy, String) {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let mut policy: Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        (policy.uid, policy.gid) = (
            rustix::process::geteuid().as_raw(),
            rustix::process::getegid().as_raw(),
        );
        assert_ne!(policy.uid, 0, "Never run filesystem tests as root");
        policy.filesystem_roots = vec![directory.path().to_owned()];
        let path = directory.path().join("selected");
        std::fs::write(&path, vec![0x5a; 131_123]).unwrap();
        (directory, policy, path.to_str().unwrap().to_owned())
    }

    /// Directory enumeration retains filename bytes and enforces its entry bound.
    #[test]
    fn directory_enumeration_is_bounded_and_preserves_filename_bytes() {
        let (directory, _policy, _path) = fixture();
        let name = OsString::from("name with spaces");
        std::fs::write(directory.path().join(&name), b"fixture").unwrap();
        let parent = File::open(directory.path()).unwrap();
        assert!(matches!(names(&parent, 1), Err(Error::Capacity)));
        let parent = File::open(directory.path()).unwrap();
        let entries = names(&parent, 2).unwrap();
        assert_eq!(entries.len(), 2);
        assert!(entries.contains(&name));
        assert!(entries.contains(&OsString::from("selected")));
    }

    /// Access checks use the effective user and reject a non-writable directory.
    #[test]
    fn directory_access_checks_effective_write_and_search_permissions() {
        use std::os::unix::fs::PermissionsExt;
        let (directory, _policy, _path) = fixture();
        let parent = File::open(directory.path()).unwrap();
        assert!(writable_directory(&parent).is_ok());
        std::fs::set_permissions(directory.path(), std::fs::Permissions::from_mode(0o500)).unwrap();
        let result = writable_directory(&parent);
        std::fs::set_permissions(directory.path(), std::fs::Permissions::from_mode(0o700)).unwrap();
        assert!(result.is_err());
    }

    /// Parent paths come from the live descriptor after a directory rename.
    #[test]
    fn node_path_uses_current_descriptor_path() {
        let (directory, policy, path) = fixture();
        let subdirectory = directory.path().join("before");
        std::fs::create_dir(&subdirectory).unwrap();
        let child = subdirectory.join("child");
        std::fs::rename(&path, &child).unwrap();
        let plan = preflight(&policy, &[child.to_str().unwrap().to_owned()]).unwrap();
        let renamed = directory.path().join("after");
        std::fs::rename(&subdirectory, &renamed).unwrap();
        assert_eq!(node_path(&plan.nodes[0]).unwrap(), renamed.join("child"));
    }

    /// Recursive preflight applies entry and byte limits to the entire tree.
    #[test]
    fn recursive_preflight_enforces_shared_limits() {
        let (_directory, policy, path) = fixture();
        std::fs::remove_file(&path).unwrap();
        std::fs::create_dir(&path).unwrap();
        std::fs::write(Path::new(&path).join("child"), b"abcd").unwrap();
        let deadline = Instant::now() + Duration::from_secs(10);
        assert!(matches!(
            preflight_until(
                &policy,
                std::slice::from_ref(&path),
                ResourceBudget {
                    entries: 1,
                    bytes: 4
                },
                false,
                false,
                deadline
            ),
            Err(Error::EntryLimit)
        ));
        assert!(matches!(
            preflight_until(
                &policy,
                &[path],
                ResourceBudget {
                    entries: 2,
                    bytes: 3
                },
                false,
                false,
                deadline
            ),
            Err(Error::SizeLimit)
        ));
    }

    /// An expired preflight deadline fails before any selected file is modified.
    #[test]
    fn preflight_rejects_an_expired_deadline_without_mutation() {
        let (_directory, policy, path) = fixture();
        let before = std::fs::read(&path).unwrap();
        let result = preflight_until(
            &policy,
            std::slice::from_ref(&path),
            ResourceBudget::from(&policy),
            false,
            false,
            Instant::now(),
        );
        assert!(matches!(result, Err(Error::Deadline { .. })));
        assert_eq!(std::fs::read(path).unwrap(), before);
    }

    /// A protected child leaves the restored target incomplete in best-effort execution.
    #[test]
    fn best_effort_execution_restores_incomplete_tree() {
        let (_directory, policy, path) = fixture();
        std::fs::remove_file(&path).unwrap();
        std::fs::create_dir(&path).unwrap();
        let safe = Path::new(&path).join("safe");
        let protected = Path::new(&path).join("protected.app");
        std::fs::write(&safe, b"fixture").unwrap();
        std::fs::create_dir(&protected).unwrap();
        let plan = preflight_until(
            &policy,
            std::slice::from_ref(&path),
            ResourceBudget::from(&policy),
            true,
            true,
            Instant::now() + Duration::from_secs(10),
        )
        .unwrap();
        assert!(plan.incomplete);
        assert!(matches!(execute_plan(plan), Err(Error::Unknown)));
        assert!(protected.is_dir());
        assert!(!safe.exists());
    }

    /// Successful fixture execution removes a claimed tree and its quarantine.
    #[test]
    fn execution_finishes_a_complete_fixture_tree() {
        let (directory, policy, path) = fixture();
        std::fs::remove_file(&path).unwrap();
        std::fs::create_dir(&path).unwrap();
        std::fs::write(Path::new(&path).join("child"), b"fixture").unwrap();
        let plan = preflight(&policy, std::slice::from_ref(&path)).unwrap();
        execute_plan(plan).unwrap();
        assert!(!Path::new(&path).exists());
        assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 0);
    }

    /// File mutations after preflight are detected before the file is claimed.
    #[test]
    fn append_or_same_size_mutation_after_preflight_fails_before_claiming() {
        for append in [true, false] {
            let (_directory, policy, path) = fixture();
            let mut plan = preflight(&policy, std::slice::from_ref(&path)).unwrap();
            let mut writer = std::fs::OpenOptions::new().write(true).open(&path).unwrap();
            if append {
                writer.set_len(131_124).unwrap();
            } else {
                writer.write_all(b"changed").unwrap();
            }

            assert!(Quarantine::claim(&mut plan.nodes[0], policy.uid).is_err());
            assert!(Path::new(&path).exists());
        }
    }

    /// Older modification dates do not cause a destructive permission probe.
    #[test]
    fn permission_preflight_accepts_old_dated_files_without_changing_content() {
        let (_directory, policy, path) = fixture();
        let file = std::fs::OpenOptions::new().write(true).open(&path).unwrap();
        file.set_times(
            std::fs::FileTimes::new()
                .set_modified(std::time::UNIX_EPOCH + Duration::from_secs(1_713_703_119)),
        )
        .unwrap();
        drop(file);
        let before = std::fs::read(&path).unwrap();
        permissions(&policy, std::slice::from_ref(&path)).unwrap();
        let plan = preflight(&policy, std::slice::from_ref(&path)).unwrap();
        let node = &plan.nodes[0];
        assert!(stable(&node.original, &node.file.metadata().unwrap()));
        assert_eq!(std::fs::read(&path).unwrap(), before);
    }

    /// A later content change does not retroactively invalidate a completed check.
    #[test]
    fn later_content_changes_do_not_invalidate_an_earlier_permission_check() {
        let (_directory, policy, path) = fixture();
        permissions(&policy, std::slice::from_ref(&path)).unwrap();
        std::fs::write(&path, b"edited after GUI selection").unwrap();
        permissions(&policy, std::slice::from_ref(&path)).unwrap();
        let plan = preflight(&policy, std::slice::from_ref(&path)).unwrap();
        assert_eq!(plan.nodes[0].original.len(), 26);
        assert_eq!(std::fs::read(&path).unwrap(), b"edited after GUI selection");
    }

    /// An inherited descriptor must not extend a completed preflight's lock.
    #[test]
    fn completed_preflight_unlocks_descriptors_retained_by_a_child() {
        let (_directory, policy, path) = fixture();
        let plan = preflight(&policy, std::slice::from_ref(&path)).unwrap();
        let inherited = plan.nodes[0].file.try_clone().unwrap();
        let mut child = std::process::Command::new("/bin/sleep")
            .arg("30")
            .stdin(std::process::Stdio::from(inherited))
            .spawn()
            .unwrap();
        let locked = permissions(&policy, std::slice::from_ref(&path));
        drop(plan);
        let released = permissions(&policy, std::slice::from_ref(&path));
        let stopped = child.kill();
        let waited = child.wait();
        stopped.unwrap();
        waited.unwrap();
        assert!(matches!(locked, Err(Error::Busy)));
        assert!(
            released.is_ok(),
            "Completed preflight retained a child-owned lock: {released:?}"
        );
    }

    /// Error unwinding releases a lock even if another descriptor survives.
    #[test]
    fn failed_preflight_scope_unlocks_retained_descriptors() {
        let (_directory, policy, path) = fixture();
        let file = std::fs::OpenOptions::new()
            .read(true)
            .write(true)
            .open(&path)
            .unwrap();
        let retained = file.try_clone().unwrap();
        let result = (|| -> Result<()> {
            let _guard = PreflightFile::new(file, true)?;
            assert!(matches!(
                permissions(&policy, std::slice::from_ref(&path)),
                Err(Error::Busy)
            ));
            Err(Error::SizeLimit)
        })();
        assert!(matches!(result, Err(Error::SizeLimit)));
        permissions(&policy, std::slice::from_ref(&path)).unwrap();
        assert_eq!(retained.metadata().unwrap().len(), 131_123);
    }

    /// A replacement at the original path is neither overwritten nor unlinked.
    #[test]
    fn replacement_at_the_original_name_is_not_overwritten_or_unlinked() {
        let (directory, policy, path) = fixture();
        let mut plan = preflight(&policy, std::slice::from_ref(&path)).unwrap();
        let mut quarantine = Quarantine::claim(&mut plan.nodes[0], policy.uid).unwrap();
        std::fs::write(&path, b"replacement must survive").unwrap();
        let node = &plan.nodes[0];
        let mut random = File::open("/dev/urandom").unwrap();
        overwrite(
            node,
            policy.uid,
            &mut random,
            &mut [0; 65536],
            Instant::now() + Duration::from_secs(5),
        )
        .unwrap();
        unlink_at(&node.parent, &node.name, false).unwrap();
        quarantine.finish().unwrap();
        assert_eq!(std::fs::read(&path).unwrap(), b"replacement must survive");
        assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 1);
    }

    /// Random source that modifies the target while overwrite is in progress.
    struct MutatingRandom {
        writer: File,
        calls: usize,
        append: bool,
    }

    impl Read for MutatingRandom {
        /// Supply fixture bytes and inject a concurrent target mutation.
        fn read(&mut self, buffer: &mut [u8]) -> std::io::Result<usize> {
            self.calls += 1;
            if self.append && self.calls == 1 {
                self.writer.set_len(131_124)?;
            } else if !self.append && self.calls == 9 {
                self.writer.write_all_at(b"concurrent modification", 0)?;
            }
            buffer.fill(0x33);
            Ok(buffer.len())
        }
    }

    /// Concurrent growth or modification during overwrite is reported as uncertain.
    #[test]
    fn growth_and_same_size_modification_during_overwrite_are_unknown_not_completed() {
        for append in [true, false] {
            let (_directory, policy, path) = fixture();
            let mut plan = preflight(&policy, std::slice::from_ref(&path)).unwrap();
            let quarantine = Quarantine::claim(&mut plan.nodes[0], policy.uid).unwrap();
            let mut random = MutatingRandom {
                writer: plan.nodes[0].file.try_clone().unwrap(),
                calls: 0,
                append,
            };
            assert!(matches!(
                overwrite(
                    &plan.nodes[0],
                    policy.uid,
                    &mut random,
                    &mut [0; 65536],
                    Instant::now() + Duration::from_secs(5)
                ),
                Err(Error::Unknown)
            ));
            drop(quarantine);
            assert!(Path::new(&path).exists());
        }
    }

    /// Preserve the established pass-count boundary for large and smaller files.
    #[test]
    fn overwrite_pass_count_keeps_large_file_threshold() {
        let threshold = 100 * 1024 * 1024;
        assert_eq!(overwrite_pass_count(threshold - 1), 3);
        assert_eq!(overwrite_pass_count(threshold), 1);
        assert_eq!(overwrite_pass_count(threshold + 1), 1);
    }

    /// Rollback restores the original name only when no replacement would be lost.
    #[test]
    fn rollback_restores_the_original_name_but_never_replaces_new_data() {
        for conflict in [true, false] {
            let (directory, policy, path) = fixture();
            let original = std::fs::read(&path).unwrap();
            let mut plan = preflight(&policy, std::slice::from_ref(&path)).unwrap();
            let quarantine = Quarantine::claim(&mut plan.nodes[0], policy.uid).unwrap();
            if conflict {
                std::fs::write(&path, b"new data").unwrap();
            }
            drop(quarantine);
            if conflict {
                assert_eq!(std::fs::read(&path).unwrap(), b"new data");
                assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 2);
            } else {
                assert_eq!(std::fs::read(&path).unwrap(), original);
                assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 1);
            }
        }
    }

    /// An existing cooperative lock causes a bounded failure rather than a wait.
    #[test]
    fn cooperative_locks_fail_closed_instead_of_waiting() {
        let (_directory, policy, path) = fixture();
        let _held = preflight(&policy, std::slice::from_ref(&path)).unwrap();
        assert!(matches!(preflight(&policy, &[path]), Err(Error::Busy)));
    }

    /// Every write-like ACL bit is rejected independently, on files and directories.
    #[test]
    fn extended_acls_cannot_bypass_installation_write_checks() {
        let (directory, _policy, path) = fixture();
        for path in [Path::new(&path), directory.path()] {
            let file = File::open(path).unwrap();
            no_write_acl(&file, None).unwrap();
            for permission in [
                "read",
                "write",
                "delete",
                "append",
                "delete_child",
                "writeattr",
                "writeextattr",
                "writesecurity",
                "chown",
            ] {
                assert!(
                    std::process::Command::new("/bin/chmod")
                        .arg("-N")
                        .arg(path)
                        .status()
                        .unwrap()
                        .success()
                );
                let result = std::process::Command::new("/bin/chmod")
                    .args(["+a", &format!("everyone allow {permission}")])
                    .arg(path)
                    .output()
                    .unwrap();
                assert!(
                    result.status.success(),
                    "{permission}: {}",
                    String::from_utf8_lossy(&result.stderr)
                );
                let result = no_write_acl(&file, None);
                if permission == "read" {
                    result.unwrap();
                    let stop = AtomicBool::new(true);
                    let cancelled = Verification {
                        deadline: Instant::now() + Duration::from_secs(30),
                        stop: &stop,
                    };
                    let error = no_write_acl(&file, Some(&cancelled)).unwrap_err();
                    assert_eq!(error.code(), "denied");
                    assert_eq!(error.phase(), Some("verification_stopped"));
                    stop.store(false, Ordering::Release);
                    let expired = Verification {
                        deadline: Instant::now(),
                        stop: &stop,
                    };
                    let error = no_write_acl(&file, Some(&expired)).unwrap_err();
                    assert_eq!(error.code(), "denied");
                    assert_eq!(error.phase(), Some("verification_deadline"));
                } else {
                    assert!(matches!(result, Err(Error::Denied)), "{permission}");
                }
            }
        }
    }

    /// A system executable satisfies ancestor ownership and ACL safety checks.
    #[test]
    fn system_executable_satisfies_root_ancestor_and_acl_checks() {
        open_absolute(Path::new("/usr/bin/true"), false, Some(0)).unwrap();
    }
}
