use super::super::*;
use std::fs::File;

/// Malformed roots and roots inconsistent with policy are rejected.
#[test]
fn filesystem_scope_rejects_malformed_or_policy_mismatched_roots() {
    let home = PathBuf::from("/Users/alice");
    let volume = PathBuf::from("/Volumes/Backup");
    let policy = build_policy(501, 20, vec![home.clone(), volume.clone()]).unwrap();
    let scope = FilesystemScope {
        home: ScopedRoot {
            path: home.clone(),
            device: 10,
            fsid: None,
        },
        volumes: vec![ScopedRoot {
            path: volume.clone(),
            device: 11,
            fsid: Some([1, 2]),
        }],
    };
    assert!(scope.validate(&policy).is_ok());

    for roots in [
        vec![],
        vec![volume.clone(), home.clone()],
        vec![home.clone(), volume.clone(), volume.clone()],
        vec![home.clone(), PathBuf::from("/Volumes/Other")],
    ] {
        let mut mismatched = policy.clone();
        mismatched.filesystem_roots = roots;
        assert!(matches!(scope.validate(&mismatched), Err(Error::Denied)));
    }
    let mut home_only = scope.clone();
    home_only.volumes.clear();
    assert!(
        home_only
            .validate(&build_policy(501, 20, vec![home.clone()]).unwrap())
            .is_ok()
    );

    let mut malformed = scope.clone();
    malformed.home.device = 0;
    assert!(malformed.validate(&policy).is_err());
    let mut malformed = scope.clone();
    malformed.home.fsid = Some([1, 2]);
    assert!(malformed.validate(&policy).is_err());
    let mut malformed = scope.clone();
    malformed.volumes[0].path = PathBuf::from("/Users/elsewhere");
    assert!(malformed.validate(&policy).is_err());
    let mut malformed = scope.clone();
    malformed.volumes[0].path = PathBuf::from("/Volumes/Backup/nested");
    assert!(malformed.validate(&policy).is_err());
    let mut malformed = scope.clone();
    malformed.volumes[0].device = 0;
    assert!(malformed.validate(&policy).is_err());
    let mut malformed = scope.clone();
    malformed.volumes[0].fsid = None;
    assert!(malformed.validate(&policy).is_err());

    let mut too_many = scope.clone();
    too_many.volumes = (0..=MAX_EXTERNAL_VOLUMES)
        .map(|index| ScopedRoot {
            path: PathBuf::from(format!("/Volumes/Backup-{index}")),
            device: index as u64 + 1,
            fsid: Some([index as i32, 1]),
        })
        .collect();
    let mut too_many_policy = policy.clone();
    too_many_policy.filesystem_roots = vec![home.clone()];
    too_many_policy
        .filesystem_roots
        .extend(too_many.volumes.iter().map(|root| root.path.clone()));
    assert!(too_many.validate(&too_many_policy).is_err());
    assert!(
        scope
            .validate(&build_policy(501, 20, vec![home]).unwrap())
            .is_err()
    );
}

/// Parent verification binds the home device and rejects out-of-scope paths.
#[test]
fn target_parent_verification_binds_home_device_and_rejects_unscoped_paths() {
    let directory = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
    let parent = File::open(directory.path()).unwrap();
    let device = parent.metadata().unwrap().dev();
    let scope = FilesystemScope {
        home: ScopedRoot {
            path: directory.path().to_owned(),
            device,
            fsid: None,
        },
        volumes: Vec::new(),
    };
    assert!(
        scope
            .verify_target_parent(&directory.path().join("fixture"), &parent)
            .is_ok()
    );

    let wrong_device = FilesystemScope {
        home: ScopedRoot {
            path: directory.path().to_owned(),
            device: device.wrapping_add(1),
            fsid: None,
        },
        volumes: Vec::new(),
    };
    assert!(
        wrong_device
            .verify_target_parent(&directory.path().join("fixture"), &parent)
            .is_err()
    );
    assert!(
        scope
            .verify_target_parent(Path::new("/Users/outside/fixture"), &parent)
            .is_err()
    );
}
