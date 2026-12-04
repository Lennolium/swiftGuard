//! Exercise filesystem policy and destructive operations in isolated fixtures.

mod support;

use std::fs;
use std::os::unix::fs::symlink;
use swiftguardhelper::filesystem::{permissions, shred};

/// Invalid resource limits block both probes and shredding without modifying data.
#[test]
fn invalid_policy_cannot_be_validated_or_execute_filesystem_operations() {
    let directory = support::temporary();
    let target = directory.path().join("sentinel");
    std::fs::write(&target, b"synthetic").unwrap();
    let mut policy = support::policy(directory.path());
    policy.max_entries = 0;
    assert!(swiftguardhelper::policy::ValidatedPolicy::try_from(policy.clone()).is_err());
    let paths = vec![target.to_str().unwrap().to_owned()];
    assert!(shred(&policy, &paths).is_err());
    assert!(permissions(&policy, &paths).is_err());
    assert_eq!(std::fs::read(target).unwrap(), b"synthetic");
}
use swiftguardhelper::policy::Identity;

/// Byte, entry and depth thresholds report distinct failures without mutation.
#[test]
fn permission_limits_report_exact_causes_without_mutation() {
    use swiftguardhelper::Error;
    let directory = support::temporary();
    let target = directory.path().join("large");
    let file = fs::File::create(&target).unwrap();
    file.set_len(1024 * 1024 * 1024).unwrap();
    let mut policy = support::policy(directory.path());
    policy.max_bytes = 1024 * 1024 * 1024;
    policy.max_entries = 256;
    let paths = vec![target.to_str().unwrap().to_owned()];
    permissions(&policy, &paths).unwrap();
    file.set_len(1024 * 1024 * 1024 + 1).unwrap();
    assert!(matches!(
        permissions(&policy, &paths),
        Err(Error::SizeLimit)
    ));
    assert_eq!(file.metadata().unwrap().len(), 1024 * 1024 * 1024 + 1);

    let tree = directory.path().join("entries");
    fs::create_dir(&tree).unwrap();
    for index in 0..255 {
        fs::write(tree.join(index.to_string()), b"").unwrap();
    }
    let paths = vec![tree.to_str().unwrap().to_owned()];
    permissions(&policy, &paths).unwrap();
    fs::write(tree.join("extra"), b"").unwrap();
    assert!(matches!(
        permissions(&policy, &paths),
        Err(Error::EntryLimit)
    ));
    assert_eq!(fs::read_dir(&tree).unwrap().count(), 256);

    let root = directory.path().join("depth");
    fs::create_dir(&root).unwrap();
    let mut child = root.clone();
    for _ in 0..64 {
        child = child.join("d");
        fs::create_dir(&child).unwrap();
    }
    let paths = vec![root.to_str().unwrap().to_owned()];
    permissions(&policy, &paths).unwrap();
    fs::create_dir(child.join("d")).unwrap();
    assert!(matches!(
        permissions(&policy, &paths),
        Err(Error::DepthLimit)
    ));
    assert!(child.join("d").is_dir());
}

/// Same-user trust requires consent, and unsafe or ambiguous roots are rejected.
#[test]
fn policy_requires_explicit_development_consent_and_bounded_scopes() {
    let temporary = support::temporary();
    let mut policy = support::policy(temporary.path());
    policy.validate().unwrap();
    policy.identity = Identity::DevelopmentUser {
        acknowledge_same_user_trust: false,
    };
    assert!(policy.validate().is_err());
    policy.identity = Identity::PinnedCode {
        cdhash: "a".repeat(40),
        app_bundle: "/Applications/swiftGuard.app".into(),
    };
    policy.validate().unwrap();
    for root in [
        "/",
        "/Users",
        "/System/Library/Files",
        "/private/var/tmp/test",
        "/Users/test/../other",
        "/Users//test/folder",
    ] {
        policy.filesystem_roots = vec![root.into()];
        assert!(policy.validate().is_err(), "{root}");
    }
}

/// Permission probes neither truncate existing names nor leave test files behind.
#[test]
fn permission_probe_preserves_existing_files_and_cleans_up() {
    let temporary = support::temporary();
    let folder = temporary.path().join("folder");
    fs::create_dir(&folder).unwrap();
    let sentinel = folder.join(".sg_perm_test");
    fs::write(&sentinel, b"do not truncate").unwrap();
    let policy = support::policy(temporary.path());
    permissions(&policy, &[folder.to_str().unwrap().into()]).unwrap();
    permissions(&policy, &[sentinel.to_str().unwrap().into()]).unwrap();
    assert_eq!(fs::read(&sentinel).unwrap(), b"do not truncate");
    assert_eq!(fs::read_dir(&folder).unwrap().count(), 1);
}

/// A selected fixture tree is removed while its unselected sibling survives.
#[test]
fn shreds_only_the_selected_temporary_tree() {
    let temporary = support::temporary();
    let folder = temporary.path().join("selected");
    fs::create_dir_all(folder.join("nested")).unwrap();
    fs::write(folder.join("nested/data"), b"synthetic test data").unwrap();
    fs::write(folder.join("empty"), b"").unwrap();
    let sentinel = temporary.path().join("untouched");
    fs::write(&sentinel, b"outside selection").unwrap();
    let policy = support::policy(temporary.path());
    shred(&policy, &[folder.to_str().unwrap().into()]).unwrap();
    assert!(!folder.exists());
    assert_eq!(fs::read(&sentinel).unwrap(), b"outside selection");
}

/// A selection-time probe does not freeze the contents of a selected directory.
#[test]
fn shred_batch_uses_current_contents_after_selection_time_probe() {
    let temporary = support::temporary();
    let folder = temporary.path().join("selected");
    fs::create_dir(&folder).unwrap();
    fs::write(folder.join("edited"), b"original").unwrap();
    fs::write(folder.join("removed"), b"no longer present at the incident").unwrap();
    let sentinel = temporary.path().join("untouched");
    fs::write(&sentinel, b"outside selection").unwrap();
    let mut policy = support::policy(temporary.path());
    let paths = vec![folder.to_str().unwrap().to_owned()];
    permissions(&policy, &paths).unwrap();

    fs::write(folder.join("edited"), b"changed since selection").unwrap();
    fs::remove_file(folder.join("removed")).unwrap();
    fs::create_dir_all(folder.join("added/nested")).unwrap();
    fs::write(folder.join("added/nested/new"), b"added after selection").unwrap();
    fs::write(folder.join("added/empty"), b"").unwrap();
    let edited = fs::File::open(folder.join("edited")).unwrap();
    let added = fs::File::open(folder.join("added/nested/new")).unwrap();
    policy.max_bytes = edited.metadata().unwrap().len() + added.metadata().unwrap().len();
    let report = swiftguardhelper::filesystem::shred_batch(&policy, &paths, false, 0).unwrap();
    assert_eq!(report.completed_indices, vec![0]);
    assert!(report.failed_indices.is_empty());
    assert!(!folder.exists());
    // Retained descriptors prove that both versions were unlinked and overwritten.
    use std::os::unix::fs::{FileExt, MetadataExt};
    for (file, original) in [
        (edited, b"changed since selection".as_slice()),
        (added, b"added after selection".as_slice()),
    ] {
        assert_eq!(file.metadata().unwrap().nlink(), 0);
        let mut bytes = vec![0; original.len()];
        file.read_exact_at(&mut bytes, 0).unwrap();
        assert_ne!(bytes, original);
    }
    assert_eq!(fs::read(sentinel).unwrap(), b"outside selection");
}

/// Protected descendants prevent mutation of the entire selected tree.
#[test]
fn protected_descendants_fail_preflight_without_touching_selected_tree() {
    let temporary = support::temporary();
    let folder = temporary.path().join("selected");
    fs::create_dir_all(folder.join("Library/Preferences")).unwrap();
    fs::create_dir_all(folder.join("Applications/Example.app/Contents")).unwrap();
    fs::create_dir_all(folder.join("ordinary")).unwrap();
    fs::write(folder.join("Library/Preferences/sentinel"), b"protected").unwrap();
    fs::write(
        folder.join("Applications/Example.app/Contents/sentinel"),
        b"protected app data",
    )
    .unwrap();
    fs::write(folder.join("ordinary/sentinel"), b"ordinary sibling").unwrap();

    let policy = support::policy(temporary.path());
    assert!(shred(&policy, &[folder.to_str().unwrap().into()]).is_err());
    assert_eq!(
        fs::read(folder.join("Library/Preferences/sentinel")).unwrap(),
        b"protected"
    );
    assert_eq!(
        fs::read(folder.join("Applications/Example.app/Contents/sentinel")).unwrap(),
        b"protected app data"
    );
    assert_eq!(
        fs::read(folder.join("ordinary/sentinel")).unwrap(),
        b"ordinary sibling"
    );
}

/// Symlinks prevent preflight and cannot redirect a shred outside its scope.
#[test]
fn symlinks_are_rejected_before_any_file_is_overwritten() {
    let temporary = support::temporary();
    let outside = support::temporary();
    let sentinel = outside.path().join("sentinel");
    fs::write(&sentinel, b"must survive").unwrap();
    let folder = temporary.path().join("selected");
    fs::create_dir(&folder).unwrap();
    fs::write(folder.join("first"), b"also survives preflight").unwrap();
    symlink(outside.path(), folder.join("linked-directory")).unwrap();
    let policy = support::policy(temporary.path());
    assert!(shred(&policy, &[folder.to_str().unwrap().into()]).is_err());
    assert_eq!(fs::read(&sentinel).unwrap(), b"must survive");
    assert_eq!(
        fs::read(folder.join("first")).unwrap(),
        b"also survives preflight"
    );
    assert!(
        shred(
            &policy,
            &[folder
                .join("linked-directory/sentinel")
                .to_str()
                .unwrap()
                .into()]
        )
        .is_err()
    );
}

/// Hard links, scope roots and traversal paths cannot reach unrelated data.
#[test]
fn hard_links_and_scope_escapes_are_rejected() {
    let temporary = support::temporary();
    let outside = support::temporary();
    let sentinel = outside.path().join("sentinel");
    fs::write(&sentinel, b"must survive").unwrap();
    let link = temporary.path().join("hard-link");
    fs::hard_link(&sentinel, &link).unwrap();
    let policy = support::policy(temporary.path());
    assert!(shred(&policy, &[link.to_str().unwrap().into()]).is_err());
    assert!(shred(&policy, &[sentinel.to_str().unwrap().into()]).is_err());
    assert!(shred(&policy, &[temporary.path().to_str().unwrap().into()]).is_err());
    assert!(
        shred(
            &policy,
            &[format!("{}/../escape", temporary.path().display())]
        )
        .is_err()
    );
    assert_eq!(fs::read(&sentinel).unwrap(), b"must survive");
}

/// Oversized or repeated targets leave the selected data intact.
#[test]
fn resource_limits_and_duplicate_targets_fail_before_mutation() {
    let temporary = support::temporary();
    let file = temporary.path().join("data");
    fs::write(&file, b"synthetic").unwrap();
    let mut policy = support::policy(temporary.path());
    policy.max_bytes = 1;
    let path = file.to_str().unwrap().to_owned();
    assert!(shred(&policy, std::slice::from_ref(&path)).is_err());
    policy.max_bytes = 100;
    assert!(shred(&policy, &[path.clone(), path]).is_err());
    assert_eq!(fs::read(&file).unwrap(), b"synthetic");
}

/// A FIFO is rejected without opening it as an ordinary file.
#[test]
fn special_files_are_not_opened_as_data() {
    let temporary = support::temporary();
    let fifo = temporary.path().join("fifo");
    let name = std::ffi::CString::new(fifo.to_str().unwrap()).unwrap();
    // SAFETY: A valid private temporary path is used to create a test FIFO.
    assert_eq!(unsafe { libc::mkfifo(name.as_ptr(), 0o600) }, 0);
    let policy = support::policy(temporary.path());
    assert!(shred(&policy, &[fifo.to_str().unwrap().into()]).is_err());
}

/// An open descriptor observes changed content at the original length after unlink.
#[test]
fn overwrite_preserves_length_before_unlink_instead_of_truncating() {
    use std::io::Read;
    let temporary = support::temporary();
    let path = temporary.path().join("synthetic-content");
    let original = vec![0x5a; 131_123];
    fs::write(&path, &original).unwrap();
    let mut retained = fs::File::open(&path).unwrap();
    let policy = support::policy(temporary.path());
    shred(&policy, &[path.to_str().unwrap().into()]).unwrap();
    assert!(!path.exists());
    let mut overwritten = Vec::new();
    retained.read_to_end(&mut overwritten).unwrap();
    assert_eq!(overwritten.len(), original.len());
    assert_ne!(overwritten, original);
}

/// A nonexistent selection cannot be reported as a successful operation.
#[test]
fn missing_targets_are_errors_not_success_shaped_results() {
    let temporary = support::temporary();
    let missing = temporary.path().join("missing");
    let policy = support::policy(temporary.path());
    let paths = [missing.to_str().unwrap().to_owned()];
    assert!(shred(&policy, &paths).is_err());
    assert!(permissions(&policy, &paths).is_err());
    assert!(!missing.exists());
}

/// A user-writable executable cannot satisfy installation immutability checks.
#[test]
fn user_writable_installations_are_not_accepted_as_pinned_release_code() {
    let temporary = support::temporary();
    let path = temporary.path().join("executable");
    fs::write(&path, b"not trusted release code").unwrap();
    assert!(swiftguardhelper::filesystem::immutable_installation(&path).is_err());
}

/// Production policy requires a valid pinned bundle and prohibits client exit.
#[test]
fn production_requires_pinned_bundle_and_disallows_client_service_exit() {
    let temporary = support::temporary();
    let mut policy = support::policy(temporary.path());
    assert!(policy.require_production().is_err());
    policy.identity = Identity::PinnedCode {
        cdhash: "a".repeat(40),
        app_bundle: "/Applications/swiftGuard.app".into(),
    };
    assert!(policy.require_production().is_err());
    policy.allow_exit = false;
    policy.require_production().unwrap();
    for path in [
        "relative.app",
        "/Applications/not-a-bundle",
        "/Applications/../Other.app",
    ] {
        policy.identity = Identity::PinnedCode {
            cdhash: "a".repeat(40),
            app_bundle: path.into(),
        };
        assert!(policy.require_production().is_err(), "{path}");
    }
}

/// The maximum filesystem action budget is 120 seconds, not 121.
#[test]
fn filesystem_deadline_cannot_exceed_the_client_response_budget() {
    let temporary = support::temporary();
    let mut policy = support::policy(temporary.path());
    policy.action_timeout_seconds = 120;
    policy.validate().unwrap();
    policy.action_timeout_seconds = 121;
    assert!(policy.validate().is_err());
}

/// File and parent permission failures block both checks and shredding.
#[test]
fn readonly_files_and_unwritable_parents_fail_shared_preflight_without_changes() {
    use std::os::unix::fs::PermissionsExt;
    let temporary = support::temporary();
    let file = temporary.path().join("readonly");
    fs::write(&file, b"preserve").unwrap();
    fs::set_permissions(&file, fs::Permissions::from_mode(0o400)).unwrap();
    let policy = support::policy(temporary.path());
    let paths = [file.to_str().unwrap().to_owned()];
    assert!(permissions(&policy, &paths).is_err());
    assert!(shred(&policy, &paths).is_err());
    assert_eq!(fs::read(&file).unwrap(), b"preserve");
    fs::set_permissions(&file, fs::Permissions::from_mode(0o600)).unwrap();
    fs::set_permissions(temporary.path(), fs::Permissions::from_mode(0o500)).unwrap();
    assert!(permissions(&policy, &paths).is_err());
    assert!(shred(&policy, &paths).is_err());
    fs::set_permissions(temporary.path(), fs::Permissions::from_mode(0o700)).unwrap();
    assert_eq!(fs::read(file).unwrap(), b"preserve");
}

/// Recursive permission checks reject a symlink without modifying its sibling.
#[test]
fn permissions_recursively_rejects_bad_children_before_shredding() {
    let temporary = support::temporary();
    let folder = temporary.path().join("folder");
    fs::create_dir(&folder).unwrap();
    fs::write(folder.join("data"), b"preserve").unwrap();
    symlink("data", folder.join("link")).unwrap();
    assert!(
        permissions(
            &support::policy(temporary.path()),
            &[folder.to_str().unwrap().into()]
        )
        .is_err()
    );
    assert_eq!(fs::read(folder.join("data")).unwrap(), b"preserve");
}

/// Batch results preserve incomplete folders while continuing with later targets.
#[test]
fn batch_continues_after_missing_files_and_restores_incomplete_folders() {
    let temporary = support::temporary();
    let folder = temporary.path().join("folder");
    fs::create_dir(&folder).unwrap();
    let removable = folder.join("removable");
    fs::write(&removable, b"synthetic removable").unwrap();
    symlink("removable", folder.join("rejected-link")).unwrap();
    let other = temporary.path().join("other");
    fs::write(&other, b"synthetic other").unwrap();
    let paths = vec![
        temporary
            .path()
            .join("missing")
            .to_str()
            .unwrap()
            .to_owned(),
        folder.to_str().unwrap().to_owned(),
        other.to_str().unwrap().to_owned(),
    ];
    let report = swiftguardhelper::filesystem::shred_batch(
        &support::policy(temporary.path()),
        &paths,
        false,
        std::process::id(),
    )
    .unwrap();
    assert_eq!(report.completed_indices, [2]);
    assert_eq!(report.failed_indices, [0, 1]);
    assert_eq!(report.failure_reasons, ["missing", "other"]);
    assert!(folder.exists());
    assert!(!removable.exists());
    assert!(!other.exists());
    assert!(
        fs::symlink_metadata(folder.join("rejected-link"))
            .unwrap()
            .file_type()
            .is_symlink()
    );
    assert_eq!(fs::read_dir(temporary.path()).unwrap().count(), 1);
}

/// A rejected oversized child cannot exhaust the budget for other selected files.
#[test]
fn rejected_oversized_child_does_not_consume_other_targets_byte_budget() {
    let temporary = support::temporary();
    let folder = temporary.path().join("folder");
    fs::create_dir(&folder).unwrap();
    let oversized = folder.join("oversized");
    let small = folder.join("small");
    let other = temporary.path().join("other");
    fs::write(&oversized, b"preserve").unwrap();
    fs::write(&small, b"ok").unwrap();
    fs::write(&other, b"ok").unwrap();
    let mut policy = support::policy(temporary.path());
    policy.max_bytes = 4;
    let report = swiftguardhelper::filesystem::shred_batch(
        &policy,
        &[
            folder.to_str().unwrap().to_owned(),
            other.to_str().unwrap().to_owned(),
        ],
        false,
        std::process::id(),
    )
    .unwrap();
    assert_eq!(report.completed_indices, [1]);
    assert_eq!(report.failed_indices, [0]);
    assert_eq!(fs::read(oversized).unwrap(), b"preserve");
    assert!(!small.exists());
    assert!(!other.exists());
}
