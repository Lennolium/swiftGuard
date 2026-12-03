//! Resolve the active console user and construct bounded production sessions.

use crate::policy::{
    Identity, MAX_ACTION_BYTES, MAX_ACTION_ENTRIES, MAX_ACTION_SECONDS, Policy, normal_absolute,
};
use crate::{Error, Result};
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::ffi::{CStr, c_void};
use std::os::fd::AsRawFd;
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

/// Obtains the fixed runtime identity for the active, local console user.
///
/// The service snapshots this identity once at startup. No request or environment
/// variable can select the user or resource ceilings; mount scopes are refreshed
/// for each filesystem request.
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
        let mut roots = vec![self.home.path.clone()];
        roots.extend(self.volumes.iter().map(|volume| volume.path.clone()));
        if roots != policy.filesystem_roots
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
    // SAFETY: fstatfs writes a statfs structure for the live descriptor.
    let mut filesystem = unsafe { std::mem::zeroed::<libc::statfs>() };
    // SAFETY: The descriptor and output structure are valid.
    if unsafe { libc::fstatfs(file.as_raw_fd(), &mut filesystem) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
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
    for (path, required) in std::iter::once(("/", true))
        .chain(std::iter::once(("/System/Volumes/Data", true)))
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
mod tests {
    use super::*;
    use std::fs::File;

    #[link(name = "CoreFoundation", kind = "framework")]
    unsafe extern "C" {
        /// Create a fixture array borrowing its elements without callbacks.
        fn CFArrayCreate(allocator: Cf, values: *const Cf, count: isize, callbacks: Cf) -> Cf;
        /// Create a fixture data object that is deliberately not a string.
        fn CFDataCreate(allocator: Cf, bytes: *const u8, count: isize) -> Cf;
        /// Create a fixture string from bytes, including embedded NUL characters.
        fn CFStringCreateWithBytes(
            allocator: Cf,
            bytes: *const u8,
            count: isize,
            encoding: u32,
            external: bool,
        ) -> Cf;
    }

    /// Attribute conversion rejects wrong native types and non-singleton values.
    #[test]
    fn local_attributes_require_one_native_string() {
        // SAFETY: The live byte slice is copied into an owned CFData.
        let data =
            CfObject::new(unsafe { CFDataCreate(std::ptr::null(), b"501".as_ptr(), 3) }).unwrap();
        assert!(matches!(local_attribute_string(&data), Err(Error::Denied)));
        // SAFETY: The NUL-terminated static UTF-8 input is copied into an owned string.
        let text = CfObject::new(unsafe {
            CFStringCreateWithCString(std::ptr::null(), c"501".as_ptr(), 0x0800_0100)
        })
        .unwrap();
        for elements in [
            vec![],
            vec![std::ptr::null()],
            vec![data.0],
            vec![text.0, text.0],
        ] {
            // SAFETY: The slice and borrowed elements stay live until the array is dropped.
            let values = CfObject::new(unsafe {
                CFArrayCreate(
                    std::ptr::null(),
                    elements.as_ptr(),
                    elements.len() as isize,
                    std::ptr::null(),
                )
            })
            .unwrap();
            assert!(matches!(
                local_attribute_string(&values),
                Err(Error::Denied)
            ));
        }
    }

    /// Valid UTF-8 is preserved while oversized attribute values fail closed.
    #[test]
    fn local_attribute_strings_preserve_utf8_and_enforce_buffer_limit() {
        for expected in [
            String::new(),
            "501".into(),
            "/Users/alice".into(),
            "user-\u{00e4}".into(),
            "user-\u{1f600}".into(),
            "a".repeat(4095),
            "a".repeat(4096),
        ] {
            let input = std::ffi::CString::new(expected.as_str()).unwrap();
            // SAFETY: The NUL-free UTF-8 string remains live while CF copies it.
            let text = CfObject::new(unsafe {
                CFStringCreateWithCString(std::ptr::null(), input.as_ptr(), 0x0800_0100)
            })
            .unwrap();
            // SAFETY: The single element remains owned by text until values is dropped.
            let values = CfObject::new(unsafe {
                CFArrayCreate(std::ptr::null(), &text.0, 1, std::ptr::null())
            })
            .unwrap();
            if expected.len() < 4096 {
                assert_eq!(local_attribute_string(&values).unwrap(), expected);
            } else {
                assert!(matches!(
                    local_attribute_string(&values),
                    Err(Error::Denied)
                ));
            }
        }
    }

    /// Embedded NULs must not turn a different account attribute into a matching prefix.
    #[test]
    fn local_attribute_strings_reject_embedded_nul() {
        for input in [&b"501\0ignored"[..], &b"/Users/alice\0ignored"[..]] {
            // SAFETY: CF copies the live UTF-8 bytes, including their embedded NUL.
            let text = CfObject::new(unsafe {
                CFStringCreateWithBytes(
                    std::ptr::null(),
                    input.as_ptr(),
                    input.len() as isize,
                    0x0800_0100,
                    false,
                )
            })
            .unwrap();
            // SAFETY: The element remains owned by text until the array is dropped.
            let values = CfObject::new(unsafe {
                CFArrayCreate(std::ptr::null(), &text.0, 1, std::ptr::null())
            })
            .unwrap();
            assert!(matches!(
                local_attribute_string(&values),
                Err(Error::Denied)
            ));
        }
    }

    /// Passwd string pointers and their terminators must lie inside the supplied buffer.
    #[test]
    fn passwd_strings_are_confined_to_the_lookup_buffer() {
        let buffer = b"alice\0home";
        assert_eq!(
            passwd_string(buffer, buffer.as_ptr().cast())
                .unwrap()
                .to_bytes(),
            b"alice"
        );
        assert!(passwd_string(buffer, buffer.as_ptr().wrapping_add(6).cast()).is_err());
        assert!(passwd_string(buffer, std::ptr::null()).is_err());
        assert!(passwd_string(buffer, buffer.as_ptr().wrapping_add(buffer.len()).cast()).is_err());
    }

    /// Runtime policy fixes resource ceilings and excludes scope roots themselves.
    #[test]
    fn runtime_policy_fixes_limits_and_scopes_filesystem_roots() {
        let policy = build_policy(
            501,
            20,
            vec![
                PathBuf::from("/Users/alice"),
                PathBuf::from("/Volumes/Backup"),
            ],
        )
        .unwrap();
        assert_eq!(policy.max_bytes, 1 << 30);
        assert_eq!(policy.action_timeout_seconds, 120);
        assert_eq!(policy.max_entries, 256);
        assert_eq!(policy.filesystem_roots.len(), 2);
        assert!(policy.allow_shutdown);
        assert!(policy.allow_hibernate);
        assert!(policy.permits_path(Path::new("/Users/alice/Documents/file")));
        assert!(policy.permits_path(Path::new("/Volumes/Backup/archive/file")));
        assert!(!policy.permits_path(Path::new("/Users/alice")));
        assert!(!policy.permits_path(Path::new("/Volumes/Backup")));
    }

    /// External-volume scopes are bounded to the configured maximum.
    #[test]
    fn runtime_scope_accepts_at_most_32_external_volumes() {
        let volumes = (0..MAX_EXTERNAL_VOLUMES)
            .map(|index| PathBuf::from(format!("/Volumes/Backup-{index}")))
            .collect::<Vec<_>>();
        let mut roots = vec![PathBuf::from("/Users/alice")];
        roots.extend(volumes);
        assert!(build_policy(501, 20, roots).is_ok());

        let mut roots = vec![PathBuf::from("/Users/alice")];
        roots.extend(
            (0..=MAX_EXTERNAL_VOLUMES)
                .map(|index| PathBuf::from(format!("/Volumes/Backup-{index}"))),
        );
        assert!(build_policy(501, 20, roots).is_err());
    }

    /// System locations, app bundles and mount-root aliases are not user targets.
    #[test]
    fn user_scopes_reject_system_roots_apps_and_mount_root_aliases() {
        let policy = build_policy(
            501,
            20,
            vec![
                PathBuf::from("/Users/alice"),
                PathBuf::from("/Volumes/Backup"),
            ],
        )
        .unwrap();
        for path in [
            "/Users/alice/Library/Preferences/file",
            "/Users/alice/archive/Library/Preferences/file",
            "/Users/alice/archive/library/Preferences/file",
            "/Users/alice/Applications/App.app/Contents/file",
            "/Volumes/Backup/Applications/App.app",
            "/Volumes/Backup/Library/data",
            "/Volumes/Backup/private/etc/passwd",
            "/Volumes/Backup/usr/bin/tool",
            "/Volumes/Backup/archive/System/Library/file",
            "/Volumes/Backup/archive/system/Library/file",
            "/Volumes/Backup/archive/bin/tool",
            "/System/Library/file",
            "/Applications/App.app",
        ] {
            assert!(!policy.permits_path(Path::new(path)), "{path}");
        }
        let excluded = HashSet::from([1, 2]);
        let mount = |path: &str, device| MountInfo {
            mount_point: PathBuf::from(path),
            device,
            fsid: [device as i32, 1],
            local: true,
        };
        assert!(!is_external_mount(
            Path::new("/Volumes/Macintosh HD"),
            &mount("/Volumes/Macintosh HD", 1),
            3,
            &excluded
        ));
        assert!(!is_external_mount(
            Path::new("/Volumes/Backup"),
            &mount("/Volumes", 4),
            3,
            &excluded
        ));
        assert!(!is_external_mount(
            Path::new("/Volumes"),
            &mount("/Volumes", 4),
            3,
            &excluded
        ));
        assert!(is_external_mount(
            Path::new("/Volumes/Backup"),
            &mount("/Volumes/Backup", 4),
            3,
            &excluded
        ));
    }

    /// A mount at the same path must still match the snapshotted identity.
    #[test]
    fn remounted_aliases_do_not_match_snapshotted_mount_identity() {
        let root = ScopedRoot {
            path: PathBuf::from("/Volumes/Backup"),
            device: 4,
            fsid: Some([10, 11]),
        };
        assert!(matches_mount(
            &root,
            &MountInfo {
                mount_point: root.path.clone(),
                device: 4,
                fsid: [10, 11],
                local: true,
            }
        ));
        for info in [
            MountInfo {
                mount_point: PathBuf::from("/Volumes/Other"),
                device: 4,
                fsid: [10, 11],
                local: true,
            },
            MountInfo {
                mount_point: root.path.clone(),
                device: 5,
                fsid: [10, 11],
                local: true,
            },
            MountInfo {
                mount_point: root.path.clone(),
                device: 4,
                fsid: [12, 13],
                local: true,
            },
            MountInfo {
                mount_point: root.path.clone(),
                device: 4,
                fsid: [10, 11],
                local: false,
            },
        ] {
            assert!(!matches_mount(&root, &info));
        }
    }

    /// Discovering system mounts requires both expected system volumes.
    #[test]
    fn system_mount_discovery_requires_root_and_data_volumes() {
        assert!(!system_volume_devices().unwrap().is_empty());
    }

    /// Snapshotting a local console user and mounts does not modify them.
    #[test]
    fn local_console_identity_and_mount_snapshot_are_read_only() {
        let Some((uid, gid)) = optional_console_user().unwrap() else {
            return;
        };
        assert!(uid >= MIN_LOCAL_UID);
        assert_ne!(gid, 0);

        let (home, username) = passwd_home(uid, gid).unwrap();
        assert!(valid_home_path(&home));
        verify_local_account(&username, uid, gid, &home).unwrap();

        let identity = runtime_identity().unwrap();
        assert_eq!(identity.uid, uid);
        assert_eq!(identity.gid, gid);
        assert_eq!(identity.home, home);
        let snapshot = identity.snapshot().unwrap();
        assert_eq!(snapshot.policy.uid, uid);
        assert_eq!(snapshot.policy.gid, gid);
        assert_eq!(snapshot.policy.filesystem_roots[0], home);
        assert!(snapshot.scope.validate(&snapshot.policy).is_ok());
    }

    /// Invalid console identities and nonlocal homes cannot establish a session.
    #[test]
    fn invalid_console_users_and_nonlocal_home_paths_fail_closed() {
        for (uid, gid, home) in [
            (0, 0, "/Users/root"),
            (501, 0, "/Users/alice"),
            (499, 20, "/Users/alice"),
            (501, 20, "/Network/alice"),
            (501, 20, "/Users"),
            (501, 20, "/Users/Shared"),
        ] {
            assert!(
                build_policy(uid, gid, vec![PathBuf::from(home)]).is_err(),
                "{uid}:{gid}:{home}"
            );
        }
        assert!(passwd_home(0, 0).is_err());
    }

    /// A home must be a direct local user home rather than an arbitrary path.
    #[test]
    fn home_validation_accepts_only_direct_local_user_homes() {
        for home in ["/Users/alice", "/Users/user-501"] {
            assert!(valid_home_path(Path::new(home)), "{home}");
        }
        for home in [
            "",
            "Users/alice",
            "/Users",
            "/Users/Shared",
            "/Users/alice/Documents",
            "/Network/alice",
            "/Users/../alice",
            "/Users//alice",
            "/Users/alice/.",
        ] {
            assert!(!valid_home_path(Path::new(home)), "{home}");
        }
    }

    /// Malformed roots and roots inconsistent with policy are rejected.
    #[test]
    fn filesystem_scope_rejects_malformed_or_policy_mismatched_roots() {
        let home = PathBuf::from("/Users/alice");
        let volume = PathBuf::from("/Volumes/Backup");
        let policy = build_policy(501, 20, vec![home.clone(), volume.clone()]).unwrap();
        let scope = FilesystemScope {
            home: ScopedRoot {
                path: home.clone(),
                device: 10,
                fsid: None,
            },
            volumes: vec![ScopedRoot {
                path: volume.clone(),
                device: 11,
                fsid: Some([1, 2]),
            }],
        };
        assert!(scope.validate(&policy).is_ok());

        let mut malformed = scope.clone();
        malformed.home.device = 0;
        assert!(malformed.validate(&policy).is_err());
        let mut malformed = scope.clone();
        malformed.home.fsid = Some([1, 2]);
        assert!(malformed.validate(&policy).is_err());
        let mut malformed = scope.clone();
        malformed.volumes[0].path = PathBuf::from("/Users/elsewhere");
        assert!(malformed.validate(&policy).is_err());
        let mut malformed = scope.clone();
        malformed.volumes[0].path = PathBuf::from("/Volumes/Backup/nested");
        assert!(malformed.validate(&policy).is_err());
        let mut malformed = scope.clone();
        malformed.volumes[0].device = 0;
        assert!(malformed.validate(&policy).is_err());
        let mut malformed = scope.clone();
        malformed.volumes[0].fsid = None;
        assert!(malformed.validate(&policy).is_err());

        let mut too_many = scope.clone();
        too_many.volumes = (0..=MAX_EXTERNAL_VOLUMES)
            .map(|index| ScopedRoot {
                path: PathBuf::from(format!("/Volumes/Backup-{index}")),
                device: index as u64 + 1,
                fsid: Some([index as i32, 1]),
            })
            .collect();
        let mut too_many_policy = policy.clone();
        too_many_policy.filesystem_roots = vec![home.clone()];
        too_many_policy
            .filesystem_roots
            .extend(too_many.volumes.iter().map(|root| root.path.clone()));
        assert!(too_many.validate(&too_many_policy).is_err());
        assert!(
            scope
                .validate(&build_policy(501, 20, vec![home]).unwrap())
                .is_err()
        );
    }

    /// Parent verification binds the home device and rejects out-of-scope paths.
    #[test]
    fn target_parent_verification_binds_home_device_and_rejects_unscoped_paths() {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let parent = File::open(directory.path()).unwrap();
        let device = parent.metadata().unwrap().dev();
        let scope = FilesystemScope {
            home: ScopedRoot {
                path: directory.path().to_owned(),
                device,
                fsid: None,
            },
            volumes: Vec::new(),
        };
        assert!(
            scope
                .verify_target_parent(&directory.path().join("fixture"), &parent)
                .is_ok()
        );

        let wrong_device = FilesystemScope {
            home: ScopedRoot {
                path: directory.path().to_owned(),
                device: device.wrapping_add(1),
                fsid: None,
            },
            volumes: Vec::new(),
        };
        assert!(
            wrong_device
                .verify_target_parent(&directory.path().join("fixture"), &parent)
                .is_err()
        );
        assert!(
            scope
                .verify_target_parent(Path::new("/Users/outside/fixture"), &parent)
                .is_err()
        );
    }

    /// Mount identity is obtained from the already-open directory descriptor.
    #[test]
    fn mount_information_comes_from_the_open_directory_descriptor() {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let file = File::open(directory.path()).unwrap();
        let info = mount_info(&file).unwrap();
        assert!(info.mount_point.is_absolute());
        assert_ne!(info.device, 0);
        assert!(info.mount_point.starts_with("/"));
        assert_eq!(is_local_filesystem(&file).unwrap(), info.local);
    }

    /// External mounts with inconsistent identities do not enter the scope.
    #[test]
    fn external_mount_candidates_fail_closed_on_identity_mismatches() {
        let path = Path::new("/Volumes/Backup");
        let mount = |mount_point: &str, device, local| MountInfo {
            mount_point: PathBuf::from(mount_point),
            device,
            fsid: [device as i32, 1],
            local,
        };
        let excluded = HashSet::from([5, 6]);
        assert!(is_external_mount(
            path,
            &mount("/Volumes/Backup", 7, true),
            4,
            &excluded
        ));
        for (candidate, info, volume_device) in [
            (path, mount("/Volumes/Other", 7, true), 4),
            (path, mount("/Volumes/Backup", 5, true), 4),
            (path, mount("/Volumes/Backup", 4, true), 4),
            (path, mount("/Volumes/Backup", 7, false), 4),
            (
                Path::new("/Volumes/../Users/alice"),
                mount("/Volumes/../Users/alice", 7, true),
                4,
            ),
        ] {
            assert!(!is_external_mount(
                candidate,
                &info,
                volume_device,
                &excluded
            ));
        }
    }

    /// Refreshing a production policy cannot relax its pins or resource ceilings.
    #[test]
    fn refreshed_production_policy_preserves_pins_and_fixed_safety_bounds() {
        let session = RuntimeIdentity {
            uid: 501,
            gid: 20,
            home: PathBuf::from("/Users/alice"),
            home_device: 1,
            identity: Identity::DevelopmentUser {
                acknowledge_same_user_trust: true,
            },
        };
        assert!(
            session
                .policy_for_roots(vec![session.home.clone()])
                .unwrap()
                .allow_exit
        );
        assert!(
            session
                .clone()
                .with_production_identity(session.identity.clone())
                .is_err()
        );
        let session = session
            .with_production_identity(Identity::PinnedCode {
                cdhash: "a".repeat(40),
                app_bundle: PathBuf::from(crate::trust::APP),
            })
            .unwrap();
        for roots in [
            vec![session.home.clone()],
            vec![session.home.clone(), PathBuf::from("/Volumes/Backup")],
        ] {
            let policy = session.policy_for_roots(roots.clone()).unwrap();
            policy.require_production().unwrap();
            assert!(
                matches!(policy.identity, Identity::PinnedCode { ref cdhash, ref app_bundle }
                if cdhash == &"a".repeat(40) && app_bundle == Path::new(crate::trust::APP))
            );
            assert!(!policy.allow_exit);
            assert_eq!(policy.filesystem_roots, roots);
            assert_eq!(policy.uid, 501);
            assert_eq!(policy.gid, 20);
            assert_eq!(policy.max_bytes, MAX_ACTION_BYTES);
            assert_eq!(policy.max_entries, MAX_ACTION_ENTRIES);
            assert_eq!(policy.action_timeout_seconds, MAX_ACTION_SECONDS);
        }
    }

    /// Compare a live console snapshot with the authenticated current user.
    #[test]
    #[ignore = "requires an active local console session"]
    fn live_console_snapshot_matches_the_authenticated_process_user() {
        let current_uid = rustix::process::geteuid().as_raw();
        assert_ne!(current_uid, 0, "Never run session tests as root");
        let session = runtime_identity().expect("active local console identity");
        let snapshot = session.snapshot().expect("fresh mount snapshot");
        assert_eq!(snapshot.policy.uid, current_uid);
        assert!(snapshot.policy.filesystem_roots[0].starts_with("/Users"));
        assert_eq!(snapshot.policy.max_bytes, MAX_ACTION_BYTES);
        assert_eq!(snapshot.policy.max_entries, MAX_ACTION_ENTRIES);
        assert_eq!(snapshot.policy.action_timeout_seconds, MAX_ACTION_SECONDS);
    }
}
