//! Supply isolated policy and temporary-directory fixtures to helper tests.

use std::path::Path;
use swiftguardhelper::policy::{Identity, Policy};

/// Construct a bounded same-user simulation policy for a private fixture root.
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

/// Create a temporary directory within the helper's test workspace.
pub fn temporary() -> tempfile::TempDir {
    tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target"))
        .expect("private workspace temporary directory")
}
