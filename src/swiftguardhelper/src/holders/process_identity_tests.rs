use super::*;
use std::os::unix::fs::symlink;
use std::time::Duration;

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
