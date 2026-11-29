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

#[repr(C)]
#[derive(Clone, Copy, Default, PartialEq, Eq)]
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
    fn proc_listpidspath(
        kind: u32,
        uid: u32,
        path: *const i8,
        flags: u32,
        buffer: *mut i32,
        size: i32,
    ) -> i32;
    fn proc_pidinfo(pid: i32, flavor: i32, arg: u64, buffer: *mut libc::c_void, size: i32) -> i32;
    fn proc_pidpath(pid: i32, buffer: *mut u8, size: u32) -> i32;
}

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

pub fn protected(client_pid: u32) -> Result<HashSet<i32>> {
    let mut result = HashSet::from([0, 1, std::process::id() as i32, client_pid as i32]);
    // Protect both the worker/helper ancestry and the requesting GUI's ancestry.
    for mut pid in [std::process::id() as i32, client_pid as i32] {
        for _ in 0..64 {
            if pid <= 1 {
                break;
            }
            result.insert(pid);
            pid = parent(pid)?;
        }
    }
    Ok(result)
}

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

fn user_app(pid: i32, uid: u32, excluded: &HashSet<i32>) -> Result<ProcessInfo> {
    if pid <= 1 || excluded.contains(&pid) {
        return Err(Error::Denied);
    }
    let process = info(pid)?;
    if process.pid != pid as u32
        || process.uid != uid
        || process.real_uid != uid
        || process.saved_uid != uid
        || process.flags & PROC_FLAG_SYSTEM != 0
    {
        return Err(Error::Denied);
    }
    let mut bytes = [0u8; 4096];
    // SAFETY: proc_pidpath writes at most the provided buffer length.
    if unsafe { proc_pidpath(pid, bytes.as_mut_ptr(), bytes.len() as u32) } <= 0 {
        return Err(Error::Denied);
    }
    let path = CStr::from_bytes_until_nul(&bytes)
        .map_err(|_| Error::Denied)?
        .to_bytes();
    if !path
        .windows(b".app/Contents/".len())
        .any(|part| part == b".app/Contents/")
        || [
            b"/System/".as_slice(),
            b"/usr/",
            b"/bin/",
            b"/sbin/",
            b"/Library/Apple/",
        ]
        .iter()
        .any(|prefix| path.starts_with(prefix))
    {
        return Err(Error::Denied);
    }
    Ok(process)
}

pub fn terminate(
    path: &Path,
    uid: u32,
    identity: (u64, u64),
    excluded: &HashSet<i32>,
    deadline: Instant,
) -> Result<()> {
    // SAFETY: geteuid has no preconditions or side effects.
    if uid == 0 || unsafe { libc::geteuid() } != uid {
        return Err(Error::Denied);
    }
    let unchanged = || -> Result<()> {
        let metadata = std::fs::symlink_metadata(path)?;
        if (metadata.dev(), metadata.ino()) != identity || metadata.file_type().is_symlink() {
            return Err(Error::Unknown);
        }
        Ok(())
    };
    if Instant::now() >= deadline {
        return Err(Error::Unknown);
    }
    unchanged()?;
    for pid in holders(path, uid)? {
        if Instant::now() >= deadline {
            return Err(Error::Unknown);
        }
        let process = match user_app(pid, uid, excluded) {
            Ok(process) => process,
            Err(_) => {
                logging::event("force_shred_holder_protected_or_unverifiable");
                continue;
            }
        };
        // Check the open reference again, then revalidate UID and process birth time.
        if !holders(path, uid)?.contains(&pid) || Instant::now() >= deadline {
            continue;
        }
        let current = user_app(pid, uid, excluded)?;
        unchanged()?;
        if process.start_seconds != current.start_seconds
            || process.start_micros != current.start_micros
        {
            logging::event("force_shred_holder_identity_changed");
            continue;
        }
        if Instant::now() >= deadline {
            return Err(Error::Unknown);
        }

        // SAFETY: Only a specific, revalidated same-user app PID is targeted. The caller has dropped root.
        if unsafe { libc::kill(pid, libc::SIGKILL) } != 0 {
            logging::event("force_shred_holder_kill_failed");
        } else {
            logging::event("force_shred_holder_kill_sent");
            let wait_until = (Instant::now() + std::time::Duration::from_millis(100)).min(deadline);
            while Instant::now() < wait_until {
                match info(pid) {
                    Ok(current)
                        if current.start_seconds == process.start_seconds
                            && current.start_micros == process.start_micros
                            && current.status != SZOMB =>
                    {
                        std::thread::sleep(std::time::Duration::from_millis(5));
                    }
                    _ => break,
                }
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::{Child, Command, Stdio};
    use std::time::Duration;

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

    struct Fixture {
        directory: tempfile::TempDir,
        child: Child,
        path: std::path::PathBuf,
        uid: u32,
    }

    impl Fixture {
        fn new() -> Self {
            // SAFETY: geteuid has no preconditions or side effects.
            let uid = unsafe { libc::geteuid() };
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

        fn identity(&self) -> (u64, u64) {
            let metadata = std::fs::metadata(&self.path).unwrap();
            (metadata.dev(), metadata.ino())
        }
    }

    impl Drop for Fixture {
        fn drop(&mut self) {
            if self.child.try_wait().unwrap().is_none() {
                self.child.kill().unwrap();
                self.child.wait().unwrap();
            }
        }
    }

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

    #[test]
    fn force_is_opt_in_and_locked_targets_do_not_block_other_files() {
        let mut fixture = Fixture::new();
        let mut policy: crate::policy::Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        policy.uid = fixture.uid;
        // SAFETY: getegid has no preconditions or side effects.
        policy.gid = unsafe { libc::getegid() };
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
