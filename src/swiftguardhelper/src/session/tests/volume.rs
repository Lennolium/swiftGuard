use super::super::*;
use std::fs::File;

/// System locations, app bundles and mount-root aliases are not user targets.
#[test]
fn user_scopes_reject_system_roots_apps_and_mount_root_aliases() {
    let policy = build_policy(
        501,
        20,
        vec![
            PathBuf::from("/Users/alice"),
            PathBuf::from("/Volumes/Backup"),
        ],
    )
    .unwrap();
    for path in [
        "/Users/alice/Library/Preferences/file",
        "/Users/alice/archive/Library/Preferences/file",
        "/Users/alice/archive/library/Preferences/file",
        "/Users/alice/Applications/App.app/Contents/file",
        "/Volumes/Backup/Applications/App.app",
        "/Volumes/Backup/Library/data",
        "/Volumes/Backup/private/etc/passwd",
        "/Volumes/Backup/usr/bin/tool",
        "/Volumes/Backup/archive/System/Library/file",
        "/Volumes/Backup/archive/system/Library/file",
        "/Volumes/Backup/archive/bin/tool",
        "/System/Library/file",
        "/Applications/App.app",
    ] {
        assert!(!policy.permits_path(Path::new(path)), "{path}");
    }
    let excluded = HashSet::from([1, 2]);
    let mount = |path: &str, device| MountInfo {
        mount_point: PathBuf::from(path),
        device,
        fsid: [device as i32, 1],
        local: true,
    };
    assert!(!is_external_mount(
        Path::new("/Volumes/Macintosh HD"),
        &mount("/Volumes/Macintosh HD", 1),
        3,
        &excluded
    ));
    assert!(!is_external_mount(
        Path::new("/Volumes/Backup"),
        &mount("/Volumes", 4),
        3,
        &excluded
    ));
    assert!(!is_external_mount(
        Path::new("/Volumes"),
        &mount("/Volumes", 4),
        3,
        &excluded
    ));
    assert!(is_external_mount(
        Path::new("/Volumes/Backup"),
        &mount("/Volumes/Backup", 4),
        3,
        &excluded
    ));
}

/// A mount at the same path must still match the snapshotted identity.
#[test]
fn remounted_aliases_do_not_match_snapshotted_mount_identity() {
    let root = ScopedRoot {
        path: PathBuf::from("/Volumes/Backup"),
        device: 4,
        fsid: Some([10, 11]),
    };
    assert!(matches_mount(
        &root,
        &MountInfo {
            mount_point: root.path.clone(),
            device: 4,
            fsid: [10, 11],
            local: true,
        }
    ));
    for info in [
        MountInfo {
            mount_point: PathBuf::from("/Volumes/Other"),
            device: 4,
            fsid: [10, 11],
            local: true,
        },
        MountInfo {
            mount_point: root.path.clone(),
            device: 5,
            fsid: [10, 11],
            local: true,
        },
        MountInfo {
            mount_point: root.path.clone(),
            device: 4,
            fsid: [12, 13],
            local: true,
        },
        MountInfo {
            mount_point: root.path.clone(),
            device: 4,
            fsid: [10, 11],
            local: false,
        },
    ] {
        assert!(!matches_mount(&root, &info));
    }
}

/// Discovering system mounts requires both expected system volumes.
#[test]
fn system_mount_discovery_requires_root_and_data_volumes() {
    assert!(!system_volume_devices().unwrap().is_empty());
}

/// Mount identity is obtained from the already-open directory descriptor.
#[test]
fn mount_information_comes_from_the_open_directory_descriptor() {
    let directory = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
    let file = File::open(directory.path()).unwrap();
    let info = mount_info(&file).unwrap();
    assert!(info.mount_point.is_absolute());
    assert_ne!(info.device, 0);
    assert!(info.mount_point.starts_with("/"));
    assert_eq!(is_local_filesystem(&file).unwrap(), info.local);
}

/// External mounts with inconsistent identities do not enter the scope.
#[test]
fn external_mount_candidates_fail_closed_on_identity_mismatches() {
    let path = Path::new("/Volumes/Backup");
    let mount = |mount_point: &str, device, local| MountInfo {
        mount_point: PathBuf::from(mount_point),
        device,
        fsid: [device as i32, 1],
        local,
    };
    let excluded = HashSet::from([5, 6]);
    assert!(is_external_mount(
        path,
        &mount("/Volumes/Backup", 7, true),
        4,
        &excluded
    ));
    for (candidate, info, volume_device) in [
        (path, mount("/Volumes/Other", 7, true), 4),
        (path, mount("/Volumes/Backup", 5, true), 4),
        (path, mount("/Volumes/Backup", 4, true), 4),
        (path, mount("/Volumes/Backup", 7, false), 4),
        (
            Path::new("/Volumes/../Users/alice"),
            mount("/Volumes/../Users/alice", 7, true),
            4,
        ),
    ] {
        assert!(!is_external_mount(
            candidate,
            &info,
            volume_device,
            &excluded
        ));
    }
}
