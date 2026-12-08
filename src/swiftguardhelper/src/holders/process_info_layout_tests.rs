use super::*;
use std::process::Command;

/// The process-info representation matches the platform SDK layout.
#[test]
fn process_info_layout_matches_macos_sdk() {
    let directory = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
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
