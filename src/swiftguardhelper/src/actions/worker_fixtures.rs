use super::*;

/// Permission workers inspect only private fixtures and do not modify them.
#[test]
fn permission_worker_checks_only_private_fixtures_without_modifying_them() {
    let directory = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
    let file = directory.path().join("permission-fixture");
    std::fs::write(&file, b"unchanged test fixture").unwrap();
    let policy = test_policy_at(directory.path());
    let work = Work {
        policy: policy.clone(),
        command: Command::Permissions {
            paths: vec![file.to_string_lossy().into_owned()],
        },
        client_pid: 1,
        scope: None,
    };
    let mut output = Vec::new();
    run_worker_with(
        policy.uid,
        policy.gid,
        serde_json::to_vec(&work).unwrap().as_slice(),
        &mut output,
    )
    .unwrap();
    assert_eq!(serde_json::from_slice::<String>(&output).unwrap(), "ok");
    assert_eq!(std::fs::read(&file).unwrap(), b"unchanged test fixture");

    let missing = Work {
        policy: policy.clone(),
        command: Command::Permissions {
            paths: vec![
                directory
                    .path()
                    .join("missing")
                    .to_string_lossy()
                    .into_owned(),
            ],
        },
        client_pid: 1,
        scope: None,
    };
    let mut output = Vec::new();
    run_worker_with(
        policy.uid,
        policy.gid,
        serde_json::to_vec(&missing).unwrap().as_slice(),
        &mut output,
    )
    .unwrap();
    assert_eq!(
        serde_json::from_slice::<String>(&output).unwrap(),
        "io_error"
    );
}

/// The worker confines shredding to the explicitly selected fixture.
#[test]
fn worker_shreds_only_its_selected_synthetic_fixture() {
    let directory = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
    let selected = directory.path().join("selected");
    let untouched = directory.path().join("untouched");
    std::fs::write(&selected, b"synthetic fixture").unwrap();
    std::fs::write(&untouched, b"unchanged").unwrap();
    let policy = test_policy_at(directory.path());
    let work = Work {
        policy: policy.clone(),
        command: Command::Shred {
            paths: vec![selected.to_string_lossy().into_owned()],
            force: false,
        },
        client_pid: std::process::id(),
        scope: None,
    };
    let mut output = Vec::new();
    run_worker_with(
        policy.uid,
        policy.gid,
        serde_json::to_vec(&work).unwrap().as_slice(),
        &mut output,
    )
    .unwrap();
    let report: filesystem::ShredReport = serde_json::from_slice(&output).unwrap();
    assert_eq!(report.completed_indices, [0]);
    assert!(report.failed_indices.is_empty());
    assert!(!selected.exists());
    assert_eq!(std::fs::read(untouched).unwrap(), b"unchanged");
}

/// A locked fixture is reported without writing to it.
#[test]
fn permission_worker_reports_a_locked_fixture_without_writing() {
    let directory = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
    let file = directory.path().join("locked");
    std::fs::write(&file, b"unchanged").unwrap();
    let held = std::fs::File::open(&file).unwrap();
    rustix::fs::flock(&held, rustix::fs::FlockOperation::NonBlockingLockExclusive).unwrap();
    let policy = test_policy_at(directory.path());
    let work = Work {
        policy: policy.clone(),
        command: Command::Permissions {
            paths: vec![file.to_string_lossy().into_owned()],
        },
        client_pid: std::process::id(),
        scope: None,
    };
    let bytes = serde_json::to_vec(&work).unwrap();
    for expected in ["file_busy", "ok"] {
        let mut output = Vec::new();
        run_worker_with(policy.uid, policy.gid, bytes.as_slice(), &mut output).unwrap();
        assert_eq!(serde_json::from_slice::<String>(&output).unwrap(), expected);
        assert_eq!(std::fs::read(&file).unwrap(), b"unchanged");
        rustix::fs::flock(&held, rustix::fs::FlockOperation::Unlock).unwrap();
    }
}

/// Privacy workers report access without reading or changing fixture files.
#[test]
fn privacy_worker_reports_access_without_reading_or_changing_fixture_files() {
    let directory = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
    let safari = directory.path().join("Library/Safari");
    std::fs::create_dir_all(&safari).unwrap();
    let fixture = safari.join("fixture");
    std::fs::write(&fixture, b"private fixture content").unwrap();
    let mut policy = test_policy_at(directory.path());
    let work = Work {
        policy: policy.clone(),
        command: Command::PrivacyAccess {},
        client_pid: 1,
        scope: None,
    };
    let mut output = Vec::new();
    run_worker_with(
        policy.uid,
        policy.gid,
        serde_json::to_vec(&work).unwrap().as_slice(),
        &mut output,
    )
    .unwrap();
    assert_eq!(
        serde_json::from_slice::<String>(&output).unwrap(),
        "accessible"
    );
    assert_eq!(std::fs::read(fixture).unwrap(), b"private fixture content");

    let unavailable = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
    policy.filesystem_roots = vec![unavailable.path().to_owned()];
    let work = Work {
        policy: policy.clone(),
        command: Command::PrivacyAccess {},
        client_pid: 1,
        scope: None,
    };
    let mut output = Vec::new();
    run_worker_with(
        policy.uid,
        policy.gid,
        serde_json::to_vec(&work).unwrap().as_slice(),
        &mut output,
    )
    .unwrap();
    assert_eq!(
        serde_json::from_slice::<String>(&output).unwrap(),
        "unavailable"
    );
}
