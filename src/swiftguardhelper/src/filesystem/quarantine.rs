//! Claim selected entries in a private quarantine before destructive operations.

use super::{Node, c_name, open_at, same, unlink_at, verify};
use crate::{Error, Result, logging};
use std::ffi::{OsStr, OsString};
use std::fs::{File, Metadata};
use std::io::Read;
use std::os::fd::AsRawFd;
use std::os::unix::fs::MetadataExt;

/// Generate an unpredictable single-component quarantine directory name.
fn random_name() -> Result<OsString> {
    let mut random = [0; 16];
    File::open("/dev/urandom")?.read_exact(&mut random)?;
    let suffix: String = random.iter().map(|b| format!("{b:02x}")).collect();
    Ok(OsString::from(format!(".swiftguard-quarantine-{suffix}")))
}

/// Move an entry relative to open directories without replacing a destination.
fn rename_exclusive(from: &File, name: &OsStr, to: &File, destination: &OsStr) -> Result<()> {
    let name = c_name(name)?;
    let destination = c_name(destination)?;
    // SAFETY: Both descriptors/names are live; RENAME_EXCL never overwrites an existing destination.
    if unsafe {
        libc::renameatx_np(
            from.as_raw_fd(),
            name.as_ptr(),
            to.as_raw_fd(),
            destination.as_ptr(),
            libc::RENAME_EXCL,
        )
    } != 0
    {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(())
}

/// Own a claimed entry and retain the information needed for safe recovery.
pub(super) struct Quarantine {
    parent: File,
    original_name: OsString,
    pub(super) directory: File,
    name: OsString,
    original: Metadata,
    active: bool,
}

impl Quarantine {
    /// Revalidate and claim the selected entry without replacing other files.
    pub(super) fn claim(node: &mut Node, uid: u32) -> Result<Self> {
        verify(node, uid, &node.original)?;
        let mut quarantine = Self::create(node, uid)?;
        if let Err(error) = quarantine.move_item(node) {
            if quarantine.recover().is_err() {
                logging::event("quarantine_recovery_failed");
                return Err(Error::Unknown);
            }
            return Err(error);
        }
        Ok(quarantine)
    }

    /// Create and validate the private sibling directory.
    fn create(node: &Node, uid: u32) -> Result<Self> {
        let name = random_name()?;
        let c_name = c_name(&name)?;
        // SAFETY: The parent is open and the random name is a single component.
        if unsafe { libc::mkdirat(node.parent.as_raw_fd(), c_name.as_ptr(), 0o700) } != 0 {
            return Err(std::io::Error::last_os_error().into());
        }
        let directory = open_at(&node.parent, &name, libc::O_RDONLY | libc::O_DIRECTORY, 0)?;
        let metadata = directory.metadata()?;
        if metadata.uid() != uid || metadata.mode() & 0o077 != 0 {
            return Err(Error::Denied);
        }
        Ok(Self {
            parent: node.parent.try_clone()?,
            original_name: node.name.clone(),
            directory,
            name,
            original: node.original.clone(),
            active: true,
        })
    }

    /// Move and revalidate the selected item before updating its node.
    fn move_item(&self, node: &mut Node) -> Result<()> {
        rename_exclusive(
            &node.parent,
            &node.name,
            &self.directory,
            OsStr::new("item"),
        )?;
        let claimed = open_at(
            &self.directory,
            OsStr::new("item"),
            libc::O_RDONLY | libc::O_NONBLOCK,
            0,
        )?;
        if !same(&node.original, &claimed.metadata()?) {
            logging::event("quarantine_identity_changed_recovery_required");
            return Err(Error::Unknown);
        }
        node.parent = self.directory.try_clone()?;
        node.name = OsString::from("item");
        Self::refresh_node(node)?;
        node.parent.sync_all()?;
        self.parent.sync_all()?;
        Ok(())
    }

    /// Retain the post-rename metadata only if size and modification time match.
    fn refresh_node(node: &mut Node) -> Result<()> {
        let current = node.file.metadata()?;
        if current.len() != node.original.len()
            || current.mtime() != node.original.mtime()
            || current.mtime_nsec() != node.original.mtime_nsec()
        {
            return Err(Error::Unknown);
        }
        node.original = current;
        Ok(())
    }

    /// Remove the verified empty quarantine directory and sync its parent.
    pub(super) fn finish(&mut self) -> Result<()> {
        let entry = open_at(
            &self.parent,
            &self.name,
            libc::O_RDONLY | libc::O_DIRECTORY,
            0,
        )?;
        if !same(&entry.metadata()?, &self.directory.metadata()?) {
            return Err(Error::Unknown);
        }
        unlink_at(&self.parent, &self.name, true)?;
        self.active = false;
        self.parent.sync_all()?;
        Ok(())
    }

    /// Restore the original entry only if its identity and destination are safe.
    pub(super) fn recover(&mut self) -> Result<()> {
        if !self.active {
            return Ok(());
        }
        match open_at(
            &self.directory,
            OsStr::new("item"),
            libc::O_RDONLY | libc::O_NONBLOCK,
            0,
        ) {
            Ok(file) => {
                if !same(&file.metadata()?, &self.original) {
                    return Err(Error::Unknown);
                }
                rename_exclusive(
                    &self.directory,
                    OsStr::new("item"),
                    &self.parent,
                    &self.original_name,
                )?;
                self.directory.sync_all()?;
                self.parent.sync_all()?;
            }
            Err(Error::Io(error)) if error.kind() == std::io::ErrorKind::NotFound => {}
            Err(error) => return Err(error),
        }
        self.finish()
    }
}

impl Drop for Quarantine {
    /// Attempt recovery on scope exit and log conflicts requiring intervention.
    fn drop(&mut self) {
        if self.active && self.recover().is_err() {
            logging::event("quarantine_recovery_failed_recovery_required");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    /// Create a descriptor-bound synthetic file and return its owning UID.
    fn fixture() -> (tempfile::TempDir, Node, u32) {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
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
}
