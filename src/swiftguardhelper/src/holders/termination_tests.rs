use super::*;
use std::os::unix::fs::MetadataExt;
use std::process::{Child, Command, Stdio};
use std::time::Duration;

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
        "../../tests/fixtures/development-policy.test.json"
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
    let report = crate::filesystem::shred_batch(&policy, &paths, true, std::process::id()).unwrap();
    assert_eq!(report.completed_indices, [0, 1]);
    assert!(report.failed_indices.is_empty());
    assert!(!fixture.path.exists());
    assert!(!other.exists());
    assert!(fixture.child.try_wait().unwrap().is_some());
}
