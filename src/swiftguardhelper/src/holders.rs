//! Identify processes holding selected files and protect excluded processes.

use crate::{Error, Result, logging};
use std::collections::HashSet;
use std::ffi::{CStr, CString};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::time::Instant;

const PROC_PIDTBSDINFO: i32 = 3;
const PROC_PIDT_SHORTBSDINFO: i32 = 13;
const PROC_UID_ONLY: u32 = 4;
const PROC_FLAG_SYSTEM: u32 = 1;
const SZOMB: u32 = 5;
const MAX_ANCESTRY_DEPTH: usize = 64;

#[repr(C)]
#[derive(Clone, Copy, Default, PartialEq, Eq)]
/// macOS `proc_bsdinfo` layout, including the process birth timestamp.
struct ProcessInfo {
    flags: u32,
    status: u32,
    exit_status: u32,
    pid: u32,
    parent: u32,
    uid: u32,
    gid: u32,
    real_uid: u32,
    real_gid: u32,
    saved_uid: u32,
    saved_gid: u32,
    reserved: u32,
    command: [u8; 16],
    name: [u8; 32],
    files: u32,
    group: u32,
    jobs: u32,
    device: u32,
    device_group: u32,
    nice: i32,
    start_seconds: u64,
    start_micros: u64,
}

#[repr(C)]
#[derive(Default)]
/// macOS short process record used to traverse the protected ancestry.
struct ShortProcessInfo {
    pid: u32,
    parent: u32,
    group: u32,
    status: u32,
    command: [u8; 16],
    flags: u32,
    uid: u32,
    gid: u32,
    real_uid: u32,
    real_gid: u32,
    saved_uid: u32,
    saved_gid: u32,
    reserved: u32,
}

#[link(name = "proc")]
unsafe extern "C" {
    /// Enumerate process IDs with references to a path using libproc.
    fn proc_listpidspath(
        kind: u32,
        uid: u32,
        path: *const i8,
        flags: u32,
        buffer: *mut i32,
        size: i32,
    ) -> i32;
    /// Query a kernel process record into a caller-provided buffer.
    fn proc_pidinfo(pid: i32, flavor: i32, arg: u64, buffer: *mut libc::c_void, size: i32) -> i32;
    /// Resolve a process executable path into a caller-provided buffer.
    fn proc_pidpath(pid: i32, buffer: *mut u8, size: u32) -> i32;
}

/// Read the full kernel process record or fail if the result is incomplete.
fn info(pid: i32) -> Result<ProcessInfo> {
    let mut result = ProcessInfo::default();
    let size = std::mem::size_of::<ProcessInfo>() as i32;
    // SAFETY: PROC_PIDTBSDINFO fills a correctly sized, initialized C-layout buffer.
    let bytes = unsafe {
        proc_pidinfo(
            pid,
            PROC_PIDTBSDINFO,
            0,
            (&mut result as *mut ProcessInfo).cast(),
            size,
        )
    };
    if bytes != size {
        let error = std::io::Error::last_os_error();
        #[cfg(test)]
        eprintln!(
            "holder test process query failed: pid={pid} returned={bytes} errno={:?}",
            error.raw_os_error()
        );
        return Err(error.into());
    }
    Ok(result)
}

/// Resolve one verified parent PID, rejecting malformed or cyclic records.
fn parent(pid: i32) -> Result<i32> {
    if pid <= 1 {
        return Err(Error::Denied);
    }
    let mut result = ShortProcessInfo::default();
    let size = std::mem::size_of::<ShortProcessInfo>() as i32;
    // SAFETY: The SDK short-info layout has a live, exactly sized output buffer.
    let bytes = unsafe {
        proc_pidinfo(
            pid,
            PROC_PIDT_SHORTBSDINFO,
            0,
            (&mut result as *mut ShortProcessInfo).cast(),
            size,
        )
    };
    if bytes != size {
        let error = std::io::Error::last_os_error();
        #[cfg(test)]
        eprintln!(
            "holder test ancestor query failed: pid={pid} returned={bytes} errno={:?}",
            error.raw_os_error()
        );
        return Err(error.into());
    }
    if result.pid != pid as u32 || result.parent > i32::MAX as u32 || result.parent == result.pid {
        return Err(Error::Denied);
    }
    Ok(result.parent as i32)
}

/// Protect the client, helper and their ancestors from forced termination.
pub fn protected(client_pid: u32) -> Result<HashSet<i32>> {
    let client = i32::try_from(client_pid).map_err(|_| Error::Denied)?;
    protected_with([rustix::process::getpid().as_raw_pid(), client], parent)
}

/// Return a protection set only after both bounded walks have reached a root.
fn protected_with(
    starts: [i32; 2],
    mut lookup: impl FnMut(i32) -> Result<i32>,
) -> Result<HashSet<i32>> {
    let mut result = HashSet::from([0, 1]);
    for mut pid in starts {
        let mut chain = HashSet::new();
        while pid != 0 && pid != 1 {
            if pid < 0 || chain.len() == MAX_ANCESTRY_DEPTH || !chain.insert(pid) {
                return Err(Error::Denied);
            }
            pid = lookup(pid)?;
        }
        result.extend(chain);
    }
    Ok(result)
}

/// Enumerate a bounded set of same-user processes holding the path.
fn holders(path: &Path, uid: u32) -> Result<Vec<i32>> {
    let path = CString::new(path.as_os_str().as_bytes()).map_err(|_| Error::Invalid)?;
    let mut pids = vec![0i32; 4096];
    let size = std::mem::size_of_val(pids.as_slice()) as i32;
    // SAFETY: PROC_UID_ONLY scopes enumeration to the worker's UID, with a bounded live output buffer.
    let bytes = unsafe {
        proc_listpidspath(
            PROC_UID_ONLY,
            uid,
            path.as_ptr(),
            0,
            pids.as_mut_ptr(),
            size,
        )
    };
    if bytes < 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    if bytes >= size || bytes % 4 != 0 {
        return Err(Error::Capacity);
    }
    pids.truncate(bytes as usize / 4);
    Ok(pids)
}

/// Validate process credentials and reject protected or system applications.
fn user_app(pid: i32, uid: u32, excluded: &HashSet<i32>) -> Result<ProcessInfo> {
    if pid <= 1 || excluded.contains(&pid) {
        return Err(Error::Denied);
    }
    let process = info(pid)?;
    if !user_app_credentials_valid(&process, pid, uid) {
        return Err(Error::Denied);
    }
    validate_user_app_path(pid)?;
    Ok(process)
}

/// Require a matching process identity, same-user credentials and non-system status.
fn user_app_credentials_valid(process: &ProcessInfo, pid: i32, uid: u32) -> bool {
    process.pid == pid as u32
        && process.uid == uid
        && process.real_uid == uid
        && process.saved_uid == uid
        && process.flags & PROC_FLAG_SYSTEM == 0
}

/// Resolve the executable path and require an app bundle outside protected system roots.
fn validate_user_app_path(pid: i32) -> Result<()> {
    let mut bytes = [0u8; 4096];
    // SAFETY: proc_pidpath writes at most the provided buffer length.
    if unsafe { proc_pidpath(pid, bytes.as_mut_ptr(), bytes.len() as u32) } <= 0 {
        return Err(Error::Denied);
    }
    let path = CStr::from_bytes_until_nul(&bytes)
        .map_err(|_| Error::Denied)?
        .to_bytes();
    if !user_app_path_allowed(path) {
        return Err(Error::Denied);
    }
    Ok(())
}

/// Accept only executable paths inside an app bundle, excluding system locations.
fn user_app_path_allowed(path: &[u8]) -> bool {
    path.windows(b".app/Contents/".len())
        .any(|part| part == b".app/Contents/")
        && ![
            b"/System/".as_slice(),
            b"/usr/",
            b"/bin/",
            b"/sbin/",
            b"/Library/Apple/",
        ]
        .iter()
        .any(|prefix| path.starts_with(prefix))
}

/// Match kernel birth timestamps so a recycled PID is not treated as the same process.
fn same_process_birth(first: &ProcessInfo, second: &ProcessInfo) -> bool {
    first.start_seconds == second.start_seconds && first.start_micros == second.start_micros
}

/// Terminate verified same-user app holders while the target identity is unchanged.
///
/// The caller must drop root privileges first. Birth-time revalidation reduces
/// PID reuse risk but does not make the subsequent signal atomic with the check.
pub fn terminate(
    path: &Path,
    uid: u32,
    identity: (u64, u64),
    excluded: &HashSet<i32>,
    deadline: Instant,
) -> Result<()> {
    if uid == 0 || rustix::process::geteuid().as_raw() != uid {
        return Err(Error::Denied);
    }
    require_deadline(deadline)?;
    unchanged_target(path, identity)?;
    for pid in holders(path, uid)? {
        require_deadline(deadline)?;
        if let Some(process) = revalidated_holder(path, uid, identity, excluded, deadline, pid)? {
            signal_holder(pid, &process, deadline);
        }
    }
    Ok(())
}

/// Reject an exhausted force-shred deadline without assuming a reversible outcome.
fn require_deadline(deadline: Instant) -> Result<()> {
    if Instant::now() >= deadline {
        return Err(Error::Unknown);
    }
    Ok(())
}

/// Bind the selected file to its original inode without following a substituted link.
fn unchanged_target(path: &Path, identity: (u64, u64)) -> Result<()> {
    let metadata = std::fs::symlink_metadata(path)?;
    if (metadata.dev(), metadata.ino()) != identity || metadata.file_type().is_symlink() {
        return Err(Error::Unknown);
    }
    Ok(())
}

/// Recheck the holder, user, birth time and target before permitting a signal.
fn revalidated_holder(
    path: &Path,
    uid: u32,
    identity: (u64, u64),
    excluded: &HashSet<i32>,
    deadline: Instant,
    pid: i32,
) -> Result<Option<ProcessInfo>> {
    let process = match user_app(pid, uid, excluded) {
        Ok(process) => process,
        Err(_) => {
            logging::event("force_shred_holder_protected_or_unverifiable");
            return Ok(None);
        }
    };
    // Check the open reference again, then revalidate UID and process birth time.
    if !holders(path, uid)?.contains(&pid) || Instant::now() >= deadline {
        return Ok(None);
    }
    let current = user_app(pid, uid, excluded)?;
    unchanged_target(path, identity)?;
    if !same_process_birth(&process, &current) {
        logging::event("force_shred_holder_identity_changed");
        return Ok(None);
    }
    require_deadline(deadline)?;
    Ok(Some(process))
}

/// Signal only a revalidated user app and briefly observe its original birth identity.
fn signal_holder(pid: i32, process: &ProcessInfo, deadline: Instant) {
    if signal_pid(pid).is_none_or(|pid| {
        rustix::process::kill_process(pid, rustix::process::Signal::KILL).is_err()
    }) {
        logging::event("force_shred_holder_kill_failed");
    } else {
        logging::event("force_shred_holder_kill_sent");
        let wait_until = (Instant::now() + std::time::Duration::from_millis(100)).min(deadline);
        while Instant::now() < wait_until {
            match info(pid) {
                Ok(current) if same_process_birth(process, &current) && current.status != SZOMB => {
                    std::thread::sleep(std::time::Duration::from_millis(5));
                }
                _ => break,
            }
        }
    }
}

/// Reject POSIX group and special PID targets, including the protected init process.
fn signal_pid(pid: i32) -> Option<rustix::process::Pid> {
    if pid <= 1 {
        return None;
    }
    rustix::process::Pid::from_raw(pid)
}

#[cfg(test)]
#[path = "holders/ancestry_tests.rs"]
mod ancestry_tests;

#[cfg(test)]
#[path = "holders/process_identity_tests.rs"]
mod process_identity_tests;

#[cfg(test)]
#[path = "holders/process_info_layout_tests.rs"]
mod process_info_layout_tests;

#[cfg(test)]
#[path = "holders/termination_tests.rs"]
mod termination_tests;
