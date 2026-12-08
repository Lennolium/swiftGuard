//! Resolve the active console user and construct bounded production sessions.

use crate::policy::{
    Identity, MAX_ACTION_BYTES, MAX_ACTION_ENTRIES, MAX_ACTION_SECONDS, Policy, normal_absolute,
};
use crate::{Error, Result};
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::ffi::{CStr, c_void};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

const MIN_LOCAL_UID: u32 = 500;
const MAX_EXTERNAL_VOLUMES: usize = 32;
const PASSWD_BUFFER_SIZE: usize = 16_384;
const SYSTEM_VOLUMES: [&str; 4] = [
    "/System/Volumes/Preboot",
    "/System/Volumes/Update",
    "/System/Volumes/VM",
    "/System/Volumes/iSCPreboot",
];

/// Opaque Core Foundation handle used by the macOS session APIs.
type Cf = *const c_void;

#[link(name = "CoreFoundation", kind = "framework")]
unsafe extern "C" {
    /// Return the runtime type of a live Core Foundation object.
    fn CFGetTypeID(value: Cf) -> usize;
    /// Return the Core Foundation string type identifier.
    fn CFStringGetTypeID() -> usize;
    /// Return the Core Foundation array type identifier.
    fn CFArrayGetTypeID() -> usize;
    /// Create an owned string from NUL-terminated text.
    fn CFStringCreateWithCString(allocator: Cf, text: *const i8, encoding: u32) -> Cf;
    /// Return the length of a Core Foundation string.
    fn CFStringGetLength(value: Cf) -> isize;
    /// Copy an encoded Core Foundation string into the supplied buffer.
    fn CFStringGetCString(value: Cf, buffer: *mut i8, size: isize, encoding: u32) -> bool;
    /// Return the number of elements in a Core Foundation array.
    fn CFArrayGetCount(value: Cf) -> isize;
    /// Borrow an array element for the lifetime of its parent array.
    fn CFArrayGetValueAtIndex(value: Cf, index: isize) -> Cf;
    /// Release an owned Core Foundation reference.
    fn CFRelease(value: Cf);
}

#[link(name = "SystemConfiguration", kind = "framework")]
unsafe extern "C" {
    /// Create an owned dynamic store for console-session queries.
    fn SCDynamicStoreCreate(allocator: Cf, name: Cf, callback: Cf, context: Cf) -> Cf;
    /// Copy the active console user and fill the corresponding UID and GID.
    fn SCDynamicStoreCopyConsoleUser(store: Cf, uid: *mut libc::uid_t, gid: *mut libc::gid_t)
    -> Cf;
    /// Return the current thread's SystemConfiguration error.
    fn SCError() -> i32;
}

#[link(name = "OpenDirectory", kind = "framework")]
unsafe extern "C" {
    /// Create an owned OpenDirectory node for the requested node type.
    fn ODNodeCreateWithNodeType(allocator: Cf, session: Cf, node_type: u32, error: *mut Cf) -> Cf;
    /// Copy a named directory record from an open node.
    fn ODNodeCopyRecord(
        node: Cf,
        record_type: Cf,
        record_name: Cf,
        attributes: Cf,
        error: *mut Cf,
    ) -> Cf;
    /// Copy the values associated with a directory-record attribute.
    fn ODRecordCopyValues(record: Cf, attribute: Cf, error: *mut Cf) -> Cf;
    static kODSessionDefault: Cf;
    static kODRecordTypeUsers: Cf;
    static kODAttributeTypeUniqueID: Cf;
    static kODAttributeTypePrimaryGroupID: Cf;
    static kODAttributeTypeNFSHomeDirectory: Cf;
}

/// Own a non-null Core Foundation object returned by a Create or Copy call.
struct CfObject(Cf);

impl CfObject {
    /// Reject null results before taking ownership of a native object.
    fn new(value: Cf) -> Result<Self> {
        if value.is_null() {
            Err(Error::Denied)
        } else {
            Ok(Self(value))
        }
    }
}

impl Drop for CfObject {
    /// Release the owned Core Foundation reference exactly once.
    fn drop(&mut self) {
        // SAFETY: Each object is a non-null +1 reference returned by a Copy/Create API.
        unsafe { CFRelease(self.0) };
    }
}

/// Snapshots the active local console identity at startup; mounts refresh per filesystem request.
/// Requests and environment variables cannot select the user or resource ceilings.
pub(crate) fn runtime_identity() -> Result<RuntimeIdentity> {
    let (uid, gid) = console_user()?;
    let (home, username) = passwd_home(uid, gid)?;
    verify_local_account(&username, uid, gid, &home)?;
    let home_file = crate::filesystem::open_absolute(&home, true, None)?;
    let home_metadata = home_file.metadata()?;
    if home_metadata.uid() != uid || !is_local_filesystem(&home_file)? {
        return Err(Error::Denied);
    }
    Ok(RuntimeIdentity {
        uid,
        gid,
        home,
        home_device: home_metadata.dev(),
        identity: Identity::DevelopmentUser {
            acknowledge_same_user_trust: true,
        },
    })
}

#[derive(Clone, Debug)]
/// Snapshot the local console identity and its validated home filesystem.
pub(crate) struct RuntimeIdentity {
    uid: u32,
    gid: u32,
    home: PathBuf,
    home_device: u64,
    identity: Identity,
}

impl RuntimeIdentity {
    /// Replace the development identity only with a pinned production identity.
    pub(crate) fn with_production_identity(mut self, identity: Identity) -> Result<Self> {
        if !matches!(identity, Identity::PinnedCode { .. }) {
            return Err(Error::Denied);
        }
        self.identity = identity;
        Ok(self)
    }

    /// Capture currently mounted external volumes and bind them to a policy.
    pub(crate) fn snapshot(&self) -> Result<FilesystemSnapshot> {
        let volumes = external_volumes()?;
        let mut roots = vec![self.home.clone()];
        roots.extend(volumes.iter().map(|volume| volume.path.clone()));
        let policy = self.policy_for_roots(roots)?;
        Ok(FilesystemSnapshot {
            policy,
            scope: FilesystemScope {
                home: ScopedRoot {
                    path: self.home.clone(),
                    device: self.home_device,
                    fsid: None,
                },
                volumes,
            },
        })
    }

    /// Construct policy for validated roots while retaining the authenticated identity.
    fn policy_for_roots(&self, roots: Vec<PathBuf>) -> Result<Policy> {
        let mut policy = build_policy(self.uid, self.gid, roots)?;
        policy.identity = self.identity.clone();
        policy.allow_exit = matches!(self.identity, Identity::DevelopmentUser { .. });
        if !policy.allow_exit {
            policy.require_production()?;
        }
        Ok(policy)
    }
}

#[derive(Clone, Debug)]
/// Pair a worker policy with the filesystem identities captured for that request.
pub(crate) struct FilesystemSnapshot {
    pub(crate) policy: Policy,
    pub(crate) scope: FilesystemScope,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
/// Root-derived filesystem mount identities bound to a single worker request.
pub struct FilesystemScope {
    home: ScopedRoot,
    volumes: Vec<ScopedRoot>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
/// Bind an allowed root to its device and, for removable volumes, filesystem ID.
struct ScopedRoot {
    path: PathBuf,
    device: u64,
    fsid: Option<[i32; 2]>,
}

impl FilesystemScope {
    /// Reject scopes that differ from the policy roots or fixed mount constraints.
    pub(crate) fn validate(&self, policy: &Policy) -> Result<()> {
        let roots =
            std::iter::once(&self.home.path).chain(self.volumes.iter().map(|volume| &volume.path));
        if !roots.eq(&policy.filesystem_roots)
            || self.volumes.len() > MAX_EXTERNAL_VOLUMES
            || self.home.device == 0
            || self.home.fsid.is_some()
            || self.volumes.iter().any(|volume| {
                !volume.path.starts_with("/Volumes")
                    || volume.path.components().count() != 3
                    || volume.device == 0
                    || volume.fsid.is_none()
            })
        {
            return Err(Error::Denied);
        }
        Ok(())
    }

    /// Verify the open target parent still belongs to the snapshotted filesystem.
    pub(crate) fn verify_target_parent(&self, path: &Path, parent: &std::fs::File) -> Result<()> {
        let metadata = parent.metadata()?;
        if path.starts_with(&self.home.path) {
            if metadata.dev() != self.home.device {
                return Err(Error::Denied);
            }
            return Ok(());
        }
        let root = self
            .volumes
            .iter()
            .find(|root| path.starts_with(&root.path))
            .ok_or(Error::Denied)?;
        let info = mount_info(parent)?;
        if metadata.dev() != root.device || !matches_mount(root, &info) {
            return Err(Error::Denied);
        }
        Ok(())
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
/// Mount identity derived from an open descriptor rather than a path lookup.
struct MountInfo {
    mount_point: PathBuf,
    device: u64,
    fsid: [i32; 2],
    local: bool,
}

/// Read and validate mount information for an already open filesystem entry.
fn mount_info(file: &std::fs::File) -> Result<MountInfo> {
    let filesystem = rustix::fs::fstatfs(file).map_err(std::io::Error::from)?;
    let mount_bytes = filesystem.f_mntonname.map(|byte| byte as u8);
    let mount = crate::bounded_c_string(&mount_bytes)?.to_bytes();
    let mount_point = PathBuf::from(std::ffi::OsStr::from_bytes(mount));
    if !normal_absolute(&mount_point) {
        return Err(Error::Denied);
    }
    // SAFETY: macOS fsid_t is a C-layout pair of i32 values, matching statfs.f_fsid.
    let fsid =
        unsafe { std::ptr::read((&filesystem.f_fsid as *const libc::fsid_t).cast::<[i32; 2]>()) };
    Ok(MountInfo {
        mount_point,
        device: file.metadata()?.dev(),
        fsid,
        local: filesystem.f_flags & libc::MNT_LOCAL as u32 != 0,
    })
}

/// Require an eligible active console UID and GID.
fn console_user() -> Result<(u32, u32)> {
    optional_console_user()?.ok_or(Error::Denied)
}

/// Distinguish an absent console session from an invalid or failed lookup.
pub(crate) fn optional_console_user() -> Result<Option<(u32, u32)>> {
    const UTF8_ENCODING: u32 = 0x0800_0100;
    // SAFETY: The static name is valid UTF-8 and the returned CFString is +1 owned.
    let name = CfObject::new(unsafe {
        CFStringCreateWithCString(
            std::ptr::null(),
            c"dev.lennolium.swiftguardhelper".as_ptr(),
            UTF8_ENCODING,
        )
    })?;
    // SAFETY: A live name and null callback/context are accepted for a read-only store.
    let store = CfObject::new(unsafe {
        SCDynamicStoreCreate(std::ptr::null(), name.0, std::ptr::null(), std::ptr::null())
    })?;
    let mut uid = 0;
    let mut gid = 0;
    // SAFETY: The store is live and the output pointers have the required uid/gid types.
    let raw = unsafe { SCDynamicStoreCopyConsoleUser(store.0, &mut uid, &mut gid) };
    if raw.is_null() {
        // SAFETY: SCError reads the current thread's immediately preceding SC result.
        return match unsafe { SCError() } {
            0 | 1004 => Ok(None), // kSCStatusOK / kSCStatusNoKey: no console session.
            _ => Err(Error::Denied),
        };
    }
    let user = CfObject::new(raw)?;
    // SAFETY: CFStringGetLength accepts the non-null value returned by CopyConsoleUser.
    if unsafe { CFStringGetLength(user.0) } <= 0 {
        return Err(Error::Denied);
    }
    if uid < MIN_LOCAL_UID {
        return Ok(None);
    }
    if gid == 0 {
        return Err(Error::Denied);
    }
    Ok(Some((uid, gid)))
}

/// Resolve the console account's name and home while checking its primary GID.
fn passwd_home(uid: u32, expected_gid: u32) -> Result<(PathBuf, String)> {
    let mut buffer = vec![0u8; PASSWD_BUFFER_SIZE];
    let record = lookup_passwd(uid, &mut buffer)?;
    validate_passwd_identity(&record, uid, expected_gid)?;
    let bytes = passwd_string(&buffer, record.pw_dir)?.to_bytes();
    let home = PathBuf::from(std::ffi::OsStr::from_bytes(bytes));
    let username = passwd_string(&buffer, record.pw_name)?
        .to_str()
        .map_err(|_| Error::Denied)?
        .to_owned();
    if !valid_home_path(&home) {
        return Err(Error::Denied);
    }
    Ok((home, username))
}

/// Read one UID record using the fixed-size reentrant passwd buffer.
fn lookup_passwd(uid: u32, buffer: &mut [u8]) -> Result<libc::passwd> {
    let mut record = std::mem::MaybeUninit::<libc::passwd>::zeroed();
    let mut result = std::ptr::null_mut();
    // SAFETY: The record, bounded buffer and result pointer are valid for getpwuid_r.
    let status = unsafe {
        libc::getpwuid_r(
            uid,
            record.as_mut_ptr(),
            buffer.as_mut_ptr().cast(),
            buffer.len(),
            &mut result,
        )
    };
    if status != 0 || result.is_null() {
        return Err(Error::Denied);
    }
    // SAFETY: A non-null result means getpwuid_r initialized the record and its strings.
    Ok(unsafe { record.assume_init() })
}

/// Require passwd identity fields to match the kernel-selected console account.
fn validate_passwd_identity(record: &libc::passwd, uid: u32, expected_gid: u32) -> Result<()> {
    if record.pw_uid != uid
        || record.pw_gid != expected_gid
        || record.pw_dir.is_null()
        || record.pw_name.is_null()
    {
        return Err(Error::Denied);
    }
    Ok(())
}

/// Read a passwd string only when its pointer and terminator fit in the lookup buffer.
fn passwd_string(buffer: &[u8], pointer: *const libc::c_char) -> Result<&CStr> {
    let offset = pointer
        .addr()
        .checked_sub(buffer.as_ptr().addr())
        .ok_or(Error::Denied)?;
    crate::bounded_c_string(buffer.get(offset..).ok_or(Error::Denied)?)
}

/// Require the console identity to match exactly one local directory record.
fn verify_local_account(username: &str, uid: u32, gid: u32, home: &Path) -> Result<()> {
    let node = local_directory_node()?;
    let (record, _name) = local_user_record(&node, username)?;
    verify_local_record(&record, uid, gid, home)
}

/// Open the fixed local directory node used for account verification.
fn local_directory_node() -> Result<CfObject> {
    // SAFETY: The local-node singleton and record type are OpenDirectory constants.
    CfObject::new(unsafe {
        ODNodeCreateWithNodeType(
            std::ptr::null(),
            kODSessionDefault,
            0x2200,
            std::ptr::null_mut(),
        )
    })
}

/// Copy the named account from the already-open local directory node.
fn local_user_record(node: &CfObject, username: &str) -> Result<(CfObject, CfObject)> {
    const UTF8_ENCODING: u32 = 0x0800_0100;
    let c_username = std::ffi::CString::new(username).map_err(|_| Error::Denied)?;
    // SAFETY: The username is NUL-free UTF-8 and the node is a live local-node reference.
    let name = CfObject::new(unsafe {
        CFStringCreateWithCString(std::ptr::null(), c_username.as_ptr(), UTF8_ENCODING)
    })?;
    // SAFETY: The node and record name are live; this query is limited to LocalNodes.
    let record = CfObject::new(unsafe {
        ODNodeCopyRecord(
            node.0,
            kODRecordTypeUsers,
            name.0,
            std::ptr::null(),
            std::ptr::null_mut(),
        )
    })?;
    Ok((record, name))
}

/// Compare the local record's UID, primary GID and home in the existing lookup order.
fn verify_local_record(record: &CfObject, uid: u32, gid: u32, home: &Path) -> Result<()> {
    // SAFETY: OpenDirectory exports these live CFString attribute-name constants.
    let uid_attribute = unsafe { kODAttributeTypeUniqueID };
    // SAFETY: OpenDirectory exports these live CFString attribute-name constants.
    let gid_attribute = unsafe { kODAttributeTypePrimaryGroupID };
    // SAFETY: OpenDirectory exports these live CFString attribute-name constants.
    let home_attribute = unsafe { kODAttributeTypeNFSHomeDirectory };
    let local_uid = local_record_value(record.0, uid_attribute)?;
    let local_gid = local_record_value(record.0, gid_attribute)?;
    let local_home = local_record_value(record.0, home_attribute)?;
    if local_uid.parse::<u32>().ok() != Some(uid)
        || local_gid.parse::<u32>().ok() != Some(gid)
        || Path::new(&local_home) != home
    {
        return Err(Error::Denied);
    }
    Ok(())
}

/// Read a single UTF-8 attribute from a local directory record.
fn local_record_value(record: Cf, attribute: Cf) -> Result<String> {
    // SAFETY: The local OD record and attribute constant are valid.
    let values =
        CfObject::new(unsafe { ODRecordCopyValues(record, attribute, std::ptr::null_mut()) })?;
    local_attribute_string(&values)
}

/// Decode exactly one bounded UTF-8 string from an owned native attribute array.
fn local_attribute_string(values: &CfObject) -> Result<String> {
    const UTF8_ENCODING: u32 = 0x0800_0100;
    // SAFETY: Type queries accept any live CF object; the owner keeps it alive.
    if unsafe { CFGetTypeID(values.0) != CFArrayGetTypeID() } {
        return Err(Error::Denied);
    }
    // SAFETY: The live object was checked to be a CFArray.
    if unsafe { CFArrayGetCount(values.0) } != 1 {
        return Err(Error::Denied);
    }
    // SAFETY: Index zero exists in the checked, live CFArray.
    let value = unsafe { CFArrayGetValueAtIndex(values.0, 0) };
    // SAFETY: A non-null element is live while its owning array remains borrowed.
    if value.is_null() || unsafe { CFGetTypeID(value) != CFStringGetTypeID() } {
        return Err(Error::Denied);
    }
    let mut buffer = [0u8; 4096];
    // SAFETY: The type-checked CFString is live and the buffer has the provided length.
    if !unsafe {
        CFStringGetCString(
            value,
            buffer.as_mut_ptr().cast(),
            buffer.len() as isize,
            UTF8_ENCODING,
        )
    } {
        return Err(Error::Denied);
    }
    let text = crate::bounded_c_string(&buffer)?
        .to_str()
        .map_err(|_| Error::Denied)?;
    // SAFETY: value remains a live, type-checked CFString.
    let length = unsafe { CFStringGetLength(value) };
    if usize::try_from(length).ok() != Some(text.encode_utf16().count()) {
        return Err(Error::Denied);
    }
    Ok(text.to_owned())
}

/// Accept only canonical direct user homes, excluding the shared directory.
fn valid_home_path(home: &Path) -> bool {
    normal_absolute(home)
        && home.starts_with("/Users")
        && home.components().count() == 3
        && home.file_name().is_some_and(|name| name != "Shared")
}

/// Determine whether the open entry belongs to a local filesystem.
fn is_local_filesystem(file: &std::fs::File) -> Result<bool> {
    Ok(mount_info(file)?.local)
}

/// Enumerate bounded local external mount roots without trusting path aliases.
fn external_volumes() -> Result<Vec<ScopedRoot>> {
    let volumes_path = Path::new("/Volumes");
    let volumes_directory = crate::filesystem::open_absolute(volumes_path, true, Some(0))?;
    let volumes_metadata = volumes_directory.metadata()?;
    if volumes_metadata.mode() & 0o022 != 0 {
        return Err(Error::Denied);
    }
    let excluded_devices = system_volume_devices()?;
    collect_external_volumes(volumes_path, volumes_metadata.dev(), &excluded_devices)
}

/// Enumerate mount entries after the protected volume directory and system devices are checked.
fn collect_external_volumes(
    volumes_path: &Path,
    volumes_device: u64,
    excluded_devices: &HashSet<u64>,
) -> Result<Vec<ScopedRoot>> {
    let mut roots = Vec::new();
    for entry in std::fs::read_dir(volumes_path)? {
        let entry = entry?;
        let path = entry.path();
        let Some(root) = external_volume_root(&path, volumes_device, excluded_devices)? else {
            continue;
        };
        if roots.len() == MAX_EXTERNAL_VOLUMES {
            return Err(Error::Capacity);
        }
        roots.push(root);
    }
    Ok(roots)
}

/// Inspect one candidate mount, skipping unopenable/nonmatching entries but propagating metadata errors.
fn external_volume_root(
    path: &Path,
    volumes_device: u64,
    excluded_devices: &HashSet<u64>,
) -> Result<Option<ScopedRoot>> {
    if !normal_absolute(path) || path.components().count() != 3 {
        return Ok(None);
    }
    let Ok(file) = crate::filesystem::open_absolute(path, true, None) else {
        return Ok(None);
    };
    let info = mount_info(&file)?;
    if !file.metadata()?.is_dir()
        || !is_external_mount(path, &info, volumes_device, excluded_devices)
    {
        return Ok(None);
    }
    Ok(Some(ScopedRoot {
        path: path.to_path_buf(),
        device: info.device,
        fsid: Some(info.fsid),
    }))
}

/// Identify system devices that must never be treated as external volumes.
fn system_volume_devices() -> Result<HashSet<u64>> {
    let mut devices = HashSet::new();
    for (path, required) in [("/", true), ("/System/Volumes/Data", true)]
        .into_iter()
        .chain(SYSTEM_VOLUMES.into_iter().map(|path| (path, false)))
    {
        let file = match crate::filesystem::open_absolute(Path::new(path), true, None) {
            Ok(file) => file,
            Err(crate::Error::Io(error))
                if !required && error.kind() == std::io::ErrorKind::NotFound =>
            {
                continue;
            }
            Err(error) => return Err(error),
        };
        let info = mount_info(&file)?;
        if required && (info.mount_point != Path::new(path) || !info.local) {
            return Err(Error::Denied);
        }
        devices.insert(info.device);
    }
    Ok(devices)
}

/// Reject aliases, nonlocal mounts and devices belonging to system volumes.
fn is_external_mount(
    path: &Path,
    info: &MountInfo,
    volumes_device: u64,
    excluded_devices: &HashSet<u64>,
) -> bool {
    normal_absolute(path)
        && path.starts_with("/Volumes")
        && path.components().count() == 3
        && info.mount_point == path
        && info.local
        && info.device != volumes_device
        && !excluded_devices.contains(&info.device)
}

/// Compare a live mount with the path, device and filesystem identity snapshot.
fn matches_mount(root: &ScopedRoot, info: &MountInfo) -> bool {
    info.local
        && info.mount_point == root.path
        && info.device == root.device
        && Some(info.fsid) == root.fsid
}

/// Construct a bounded runtime policy from an eligible user and verified roots.
fn build_policy(uid: u32, gid: u32, filesystem_roots: Vec<PathBuf>) -> Result<Policy> {
    if uid < MIN_LOCAL_UID
        || gid == 0
        || filesystem_roots.is_empty()
        || filesystem_roots.len() > MAX_EXTERNAL_VOLUMES + 1
        || !valid_home_path(&filesystem_roots[0])
        || filesystem_roots[1..].iter().any(|path| {
            !normal_absolute(path)
                || !path.starts_with("/Volumes")
                || path.components().count() != 3
        })
    {
        return Err(Error::Denied);
    }
    let policy = Policy {
        version: 1,
        uid,
        gid,
        identity: Identity::DevelopmentUser {
            acknowledge_same_user_trust: true,
        },
        allow_shutdown: true,
        allow_hibernate: true,
        allow_exit: true,
        filesystem_roots,
        max_bytes: MAX_ACTION_BYTES,
        max_entries: MAX_ACTION_ENTRIES,
        action_timeout_seconds: MAX_ACTION_SECONDS,
    };
    policy.validate()?;
    Ok(policy)
}

#[cfg(test)]
#[path = "session/tests.rs"]
mod tests;
