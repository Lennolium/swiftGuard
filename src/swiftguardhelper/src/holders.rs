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
mod tests {
    use super::*;
    use std::process::{Child, Command, Stdio};
    use std::time::Duration;

    /// Both chains may share ancestors, including at the exact lookup limit.
    #[test]
    fn complete_ancestries_at_the_depth_limit_are_protected() {
        let start = MAX_ANCESTRY_DEPTH as i32 + 1;
        let result = protected_with([start, start - 1], |pid| Ok(pid - 1)).unwrap();
        assert_eq!(result, (0..=start).collect());
    }

    /// An incomplete worker or client chain must never return a partial set.
    #[test]
    fn incomplete_ancestry_disables_holder_termination() {
        let too_deep = MAX_ANCESTRY_DEPTH as i32 + 2;
        for starts in [[too_deep, 2], [2, too_deep]] {
            assert!(matches!(
                protected_with(starts, |pid| Ok(pid - 1)),
                Err(Error::Denied)
            ));
        }
        assert!(
            protected_with([2, 4], |pid| Ok(match pid {
                2 => 1,
                4 => 5,
                _ => 4,
            }))
            .is_err()
        );
        assert!(
            protected_with([2, 4], |pid| if pid == 4 {
                Err(Error::Denied)
            } else {
                Ok(1)
            })
            .is_err()
        );
    }

    #[test]
    fn signal_pid_accepts_only_specific_non_init_processes() {
        for pid in [i32::MIN, -42, -1, 0, 1] {
            assert!(signal_pid(pid).is_none());
        }
        for pid in [2, 42, i32::MAX] {
            assert_eq!(signal_pid(pid).unwrap().as_raw_pid(), pid);
        }
    }

    /// Bundle-path filtering accepts user apps and rejects non-app and system executables.
    #[test]
    fn app_holder_path_filter_preserves_bundle_and_system_boundaries() {
        assert!(user_app_path_allowed(
            b"/Users/example/Applications/Editor.app/Contents/MacOS/editor"
        ));
        assert!(!user_app_path_allowed(b"/Users/example/bin/editor"));
        assert!(!user_app_path_allowed(
            b"/System/Applications/Utility.app/Contents/MacOS/utility"
        ));
        assert!(!user_app_path_allowed(
            b"/Library/Apple/Utility.app/Contents/MacOS/utility"
        ));
    }

    /// Credential validation rejects mismatched identity and system process records.
    #[test]
    fn app_holder_credentials_require_all_user_ids_and_matching_pid() {
        let process = ProcessInfo {
            pid: 42,
            uid: 501,
            real_uid: 501,
            saved_uid: 501,
            ..ProcessInfo::default()
        };
        assert!(user_app_credentials_valid(&process, 42, 501));
        assert!(!user_app_credentials_valid(&process, 43, 501));
        assert!(!user_app_credentials_valid(&process, 42, 502));
        let system = ProcessInfo {
            flags: PROC_FLAG_SYSTEM,
            ..process
        };
        assert!(!user_app_credentials_valid(&system, 42, 501));
    }

    /// Target identity and deadline checks reject replacements without signalling a process.
    #[test]
    fn signal_preconditions_reject_replaced_targets_and_expired_deadlines() {
        use std::os::unix::fs::symlink;
        let directory = tempfile::tempdir_in("target").unwrap();
        let path = directory.path().join("selected");
        std::fs::write(&path, b"inert fixture").unwrap();
        let metadata = std::fs::symlink_metadata(&path).unwrap();
        let identity = (metadata.dev(), metadata.ino());
        unchanged_target(&path, identity).unwrap();
        assert!(matches!(
            unchanged_target(&path, (identity.0, identity.1.wrapping_add(1))),
            Err(Error::Unknown)
        ));
        let link = directory.path().join("link");
        symlink(&path, &link).unwrap();
        let metadata = std::fs::symlink_metadata(&link).unwrap();
        assert!(matches!(
            unchanged_target(&link, (metadata.dev(), metadata.ino())),
            Err(Error::Unknown)
        ));
        assert!(matches!(
            require_deadline(Instant::now()),
            Err(Error::Unknown)
        ));
        require_deadline(Instant::now() + Duration::from_secs(1)).unwrap();
    }

    /// A reused PID with a different birth time must not match the original.
    #[test]
    fn process_birth_check_rejects_recycled_pid() {
        let original = ProcessInfo {
            pid: 123,
            start_seconds: 10,
            start_micros: 20,
            ..Default::default()
        };
        assert!(same_process_birth(&original, &original));
        let mut recycled = original;
        recycled.start_seconds += 1;
        assert!(!same_process_birth(&original, &recycled));
        recycled = original;
        recycled.start_micros += 1;
        assert!(!same_process_birth(&original, &recycled));
    }

    /// The process-info representation matches the platform SDK layout.
    #[test]
    fn process_info_layout_matches_macos_sdk() {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let executable = directory.path().join("layout");
        let status = Command::new("/usr/bin/cc")
            .arg("-std=c11")
            .arg("-Werror")
            .arg(concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/tests/fixtures/process_info_layout.c"
            ))
            .arg("-o")
            .arg(&executable)
            .status()
            .unwrap();
        assert!(status.success());
        let output = Command::new(executable).output().unwrap();
        assert!(output.status.success());
        let actual: Vec<usize> = std::str::from_utf8(&output.stdout)
            .unwrap()
            .split_whitespace()
            .map(|value| value.parse().unwrap())
            .collect();
        let expected = vec![
            std::mem::size_of::<ProcessInfo>(),
            std::mem::align_of::<ProcessInfo>(),
            std::mem::offset_of!(ProcessInfo, flags),
            std::mem::offset_of!(ProcessInfo, status),
            std::mem::offset_of!(ProcessInfo, exit_status),
            std::mem::offset_of!(ProcessInfo, pid),
            std::mem::offset_of!(ProcessInfo, parent),
            std::mem::offset_of!(ProcessInfo, uid),
            std::mem::offset_of!(ProcessInfo, gid),
            std::mem::offset_of!(ProcessInfo, real_uid),
            std::mem::offset_of!(ProcessInfo, real_gid),
            std::mem::offset_of!(ProcessInfo, saved_uid),
            std::mem::offset_of!(ProcessInfo, saved_gid),
            std::mem::offset_of!(ProcessInfo, reserved),
            std::mem::offset_of!(ProcessInfo, command),
            std::mem::offset_of!(ProcessInfo, name),
            std::mem::offset_of!(ProcessInfo, files),
            std::mem::offset_of!(ProcessInfo, group),
            std::mem::offset_of!(ProcessInfo, jobs),
            std::mem::offset_of!(ProcessInfo, device),
            std::mem::offset_of!(ProcessInfo, device_group),
            std::mem::offset_of!(ProcessInfo, nice),
            std::mem::offset_of!(ProcessInfo, start_seconds),
            std::mem::offset_of!(ProcessInfo, start_micros),
            PROC_PIDTBSDINFO as usize,
            PROC_UID_ONLY as usize,
            PROC_FLAG_SYSTEM as usize,
            SZOMB as usize,
            super::super::identity::LOCAL_PEERTOKEN as usize,
            std::mem::size_of::<ShortProcessInfo>(),
            std::mem::align_of::<ShortProcessInfo>(),
            std::mem::offset_of!(ShortProcessInfo, pid),
            std::mem::offset_of!(ShortProcessInfo, parent),
            std::mem::offset_of!(ShortProcessInfo, group),
            std::mem::offset_of!(ShortProcessInfo, status),
            std::mem::offset_of!(ShortProcessInfo, command),
            std::mem::offset_of!(ShortProcessInfo, flags),
            std::mem::offset_of!(ShortProcessInfo, uid),
            std::mem::offset_of!(ShortProcessInfo, gid),
            std::mem::offset_of!(ShortProcessInfo, real_uid),
            std::mem::offset_of!(ShortProcessInfo, real_gid),
            std::mem::offset_of!(ShortProcessInfo, saved_uid),
            std::mem::offset_of!(ShortProcessInfo, saved_gid),
            std::mem::offset_of!(ShortProcessInfo, reserved),
            PROC_PIDT_SHORTBSDINFO as usize,
        ];
        assert_eq!(actual, expected);
    }

    /// The reduced ancestry query retains the identity checks of the full query.
    #[test]
    fn minimal_ancestry_query_matches_full_info_without_weakening_target_checks() {
        let pid = std::process::id() as i32;
        assert_eq!(parent(pid).unwrap(), info(pid).unwrap().parent as i32);
        assert!(parent(0).is_err());
        assert!(parent(-1).is_err());
        assert!(parent(i32::MAX).is_err());
        let mut fixture = Fixture::new();
        let child = fixture.child.id() as i32;
        assert_eq!(parent(child).unwrap(), pid);
        assert_eq!(info(child).unwrap().parent as i32, pid);
        assert!(fixture.child.try_wait().unwrap().is_none());
    }

    /// Own an inert synthetic app that holds one private fixture file.
    struct Fixture {
        directory: tempfile::TempDir,
        child: Child,
        path: std::path::PathBuf,
        uid: u32,
    }

    impl Fixture {
        /// Build and start the holder, waiting until it has opened the file.
        fn new() -> Self {
            let uid = rustix::process::geteuid().as_raw();
            assert_ne!(uid, 0, "Never run process termination tests as root");
            let directory =
                tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
            let executable = directory.path().join("Synthetic.app/Contents/MacOS/Holder");
            std::fs::create_dir_all(executable.parent().unwrap()).unwrap();
            let signed = Command::new("/usr/bin/cc")
                .arg(concat!(
                    env!("CARGO_MANIFEST_DIR"),
                    "/tests/fixtures/holder.c"
                ))
                .arg("-o")
                .arg(&executable)
                .output()
                .unwrap();
            assert!(
                signed.status.success(),
                "{}",
                String::from_utf8_lossy(&signed.stderr)
            );
            let path = directory.path().join("synthetic-data");
            std::fs::write(&path, b"synthetic data\n").unwrap();
            let child = Command::new(executable)
                .arg(&path)
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .spawn()
                .unwrap();
            let mut fixture = Self {
                directory,
                child,
                path,
                uid,
            };
            let deadline = Instant::now() + Duration::from_secs(3);
            while !holders(&fixture.path, uid)
                .unwrap()
                .contains(&(fixture.child.id() as i32))
            {
                assert!(
                    fixture.child.try_wait().unwrap().is_none(),
                    "Synthetic holder exited"
                );
                assert!(Instant::now() < deadline);
                std::thread::sleep(Duration::from_millis(10));
            }
            fixture
        }

        /// Snapshot the fixture file's device and inode.
        fn identity(&self) -> (u64, u64) {
            let metadata = std::fs::metadata(&self.path).unwrap();
            (metadata.dev(), metadata.ino())
        }
    }

    impl Drop for Fixture {
        /// Reap the synthetic fixture process if it is still running.
        fn drop(&mut self) {
            if self.child.try_wait().unwrap().is_none() {
                self.child.kill().unwrap();
                self.child.wait().unwrap();
            }
        }
    }

    /// Termination targets only a verified fixture process holding the fixture file.
    #[test]
    fn kills_only_a_verified_synthetic_user_app_holding_the_file() {
        let mut fixture = Fixture::new();
        let excluded = protected(std::process::id()).unwrap();
        terminate(
            &fixture.path,
            fixture.uid,
            fixture.identity(),
            &excluded,
            Instant::now() + Duration::from_secs(1),
        )
        .unwrap();
        let deadline = Instant::now() + Duration::from_secs(1);
        while fixture.child.try_wait().unwrap().is_none() {
            assert!(Instant::now() < deadline);
            std::thread::sleep(Duration::from_millis(5));
        }
        assert!(fixture.path.exists());
        assert!(fixture.directory.path().exists());
    }

    /// Exclusions, expired deadlines and changed target identities prevent signals.
    #[test]
    fn protected_apps_expired_budget_and_changed_files_are_not_killed() {
        let mut fixture = Fixture::new();
        let excluded = HashSet::from([fixture.child.id() as i32]);
        terminate(
            &fixture.path,
            fixture.uid,
            fixture.identity(),
            &excluded,
            Instant::now() + Duration::from_secs(1),
        )
        .unwrap();
        assert!(fixture.child.try_wait().unwrap().is_none());
        assert!(
            terminate(
                &fixture.path,
                fixture.uid,
                fixture.identity(),
                &HashSet::new(),
                Instant::now()
            )
            .is_err()
        );
        assert!(
            terminate(
                &fixture.path,
                fixture.uid,
                (0, 0),
                &HashSet::new(),
                Instant::now() + Duration::from_secs(1)
            )
            .is_err()
        );
        assert!(fixture.child.try_wait().unwrap().is_none());
        let protected = protected(std::process::id()).unwrap();
        assert!(protected.contains(&(std::process::id() as i32)));
        assert!(user_app(1, fixture.uid, &HashSet::new()).is_err());
        assert!(user_app(fixture.child.id() as i32, fixture.uid + 1, &HashSet::new()).is_err());
    }

    /// Force is opt-in and a locked file does not prevent processing another target.
    #[test]
    fn force_is_opt_in_and_locked_targets_do_not_block_other_files() {
        let mut fixture = Fixture::new();
        let mut policy: crate::policy::Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        policy.uid = fixture.uid;
        policy.gid = rustix::process::getegid().as_raw();
        policy.filesystem_roots = vec![fixture.directory.path().to_owned()];
        policy.action_timeout_seconds = 5;
        let other = fixture.directory.path().join("other");
        std::fs::write(&other, b"synthetic other").unwrap();
        let paths = vec![
            fixture.path.to_str().unwrap().to_owned(),
            other.to_str().unwrap().to_owned(),
        ];
        let report =
            crate::filesystem::shred_batch(&policy, &paths, false, std::process::id()).unwrap();
        assert_eq!(report.completed_indices, [1]);
        assert_eq!(report.failed_indices, [0]);
        assert!(fixture.child.try_wait().unwrap().is_none());
        assert!(fixture.path.exists());
        assert!(!other.exists());
        std::fs::write(&other, b"synthetic second").unwrap();
        let report =
            crate::filesystem::shred_batch(&policy, &paths, true, std::process::id()).unwrap();
        assert_eq!(report.completed_indices, [0, 1]);
        assert!(report.failed_indices.is_empty());
        assert!(!fixture.path.exists());
        assert!(!other.exists());
        assert!(fixture.child.try_wait().unwrap().is_some());
    }
}
