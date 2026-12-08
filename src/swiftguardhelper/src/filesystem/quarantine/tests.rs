use super::*;
use std::os::unix::fs::symlink;

/// Create a descriptor-bound synthetic file and return its owning UID.
fn fixture() -> (tempfile::TempDir, Node, u32) {
    let directory = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
    let path = directory.path().join("selected");
    std::fs::write(&path, b"original fixture data").unwrap();
    let file = File::open(&path).unwrap();
    let original = file.metadata().unwrap();
    let uid = original.uid();
    assert_ne!(uid, 0, "Never run quarantine tests as root");
    let node = Node {
        file: crate::filesystem::PreflightFile::new(file, false).unwrap(),
        parent: File::open(directory.path()).unwrap(),
        name: OsString::from("selected"),
        original,
    };
    (directory, node, uid)
}

/// Repeating recovery preserves the original name and bytes.
#[test]
fn successful_recovery_is_idempotent_and_preserves_bytes() {
    let (directory, mut node, uid) = fixture();
    let mut quarantine = Quarantine::claim(&mut node, uid).unwrap();
    assert!(!directory.path().join("selected").exists());
    quarantine.recover().unwrap();
    quarantine.recover().unwrap();
    assert!(!quarantine.active);
    assert_eq!(
        std::fs::read(directory.path().join("selected")).unwrap(),
        b"original fixture data"
    );
    assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 1);
}

/// The created quarantine is private, user-owned and holds the selected identity.
#[test]
fn claim_creates_private_directory_with_original_item() {
    let (directory, mut node, uid) = fixture();
    let original = node.original.clone();
    let mut quarantine = Quarantine::claim(&mut node, uid).unwrap();
    let metadata = quarantine.directory.metadata().unwrap();
    assert_eq!(metadata.uid(), uid);
    assert_eq!(metadata.mode() & 0o077, 0);
    assert!(same(&original, &node.file.metadata().unwrap()));
    assert!(!directory.path().join("selected").exists());
    assert_eq!(
        std::fs::read(directory.path().join(&quarantine.name).join("item")).unwrap(),
        b"original fixture data"
    );
    quarantine.recover().unwrap();
}

/// A substituted quarantine item cannot be restored as the original file.
#[test]
fn replacement_item_is_never_restored_as_the_original() {
    let (directory, mut node, uid) = fixture();
    let mut quarantine = Quarantine::claim(&mut node, uid).unwrap();
    let claimed = directory.path().join(&quarantine.name);
    std::fs::rename(claimed.join("item"), claimed.join("original")).unwrap();
    std::fs::write(claimed.join("item"), b"replacement").unwrap();
    assert!(matches!(quarantine.recover(), Err(Error::Unknown)));
    assert!(!directory.path().join("selected").exists());
    assert_eq!(std::fs::read(claimed.join("item")).unwrap(), b"replacement");
    assert_eq!(
        std::fs::read(claimed.join("original")).unwrap(),
        b"original fixture data"
    );
}

/// Recovery rejects a symlink without following its target.
#[test]
fn symlink_recovery_failure_does_not_follow_the_target() {
    let (directory, mut node, uid) = fixture();
    let mut quarantine = Quarantine::claim(&mut node, uid).unwrap();
    let claimed = directory.path().join(&quarantine.name);
    std::fs::rename(claimed.join("item"), claimed.join("original")).unwrap();
    symlink("original", claimed.join("item")).unwrap();
    assert!(quarantine.recover().is_err());
    assert!(claimed.join("item").is_symlink());
    assert!(!directory.path().join("selected").exists());
}

/// Finalization refuses a quarantine directory replaced after claiming.
#[test]
fn finish_refuses_a_replaced_quarantine_directory() {
    let (directory, mut node, uid) = fixture();
    let mut quarantine = Quarantine::claim(&mut node, uid).unwrap();
    let claimed = directory.path().join(&quarantine.name);
    let moved = directory.path().join("moved-quarantine");
    std::fs::rename(&claimed, &moved).unwrap();
    std::fs::create_dir(&claimed).unwrap();
    assert!(matches!(quarantine.finish(), Err(Error::Unknown)));
    assert!(quarantine.active);
    assert!(claimed.is_dir());
    assert_eq!(
        std::fs::read(moved.join("item")).unwrap(),
        b"original fixture data"
    );
}

/// Exclusive rename cannot overwrite an existing destination or use invalid names.
#[test]
fn exclusive_rename_refuses_invalid_names_and_existing_destinations() {
    let (directory, node, uid) = fixture();
    assert!(
        rename_exclusive(
            &node.parent,
            OsStr::new("selected\0suffix"),
            &node.parent,
            OsStr::new("unused")
        )
        .is_err()
    );
    assert!(
        rename_exclusive(
            &node.parent,
            OsStr::new("selected"),
            &node.parent,
            OsStr::new("unused\0suffix")
        )
        .is_err()
    );
    std::fs::write(directory.path().join("destination"), b"preserve").unwrap();
    assert!(
        rename_exclusive(
            &node.parent,
            OsStr::new("selected"),
            &node.parent,
            OsStr::new("destination")
        )
        .is_err()
    );
    assert_eq!(
        std::fs::read(directory.path().join("destination")).unwrap(),
        b"preserve"
    );
    let mut node = node;
    assert!(Quarantine::claim(&mut node, uid + 1).is_err());
    assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 2);
}
