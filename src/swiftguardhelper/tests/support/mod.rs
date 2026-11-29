use std::path::Path;
use swiftguardhelper::policy::{Identity, Policy};

pub fn policy(root: &Path) -> Policy {
    // SAFETY: Identity queries have no preconditions or side effects.
    let (uid, gid) = unsafe { (libc::geteuid(), libc::getegid()) };
    assert_ne!(uid, 0, "Never run the test suite as root");
    Policy {
        version: 1,
        uid,
        gid,
        identity: Identity::DevelopmentUser {
            acknowledge_same_user_trust: true,
        },
        allow_shutdown: true,
        allow_hibernate: true,
        allow_exit: true,
        filesystem_roots: vec![root.to_owned()],
        max_bytes: 1024 * 1024,
        max_entries: 64,
        action_timeout_seconds: 5,
    }
}

pub fn temporary() -> tempfile::TempDir {
    tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target"))
        .expect("private workspace temporary directory")
}
