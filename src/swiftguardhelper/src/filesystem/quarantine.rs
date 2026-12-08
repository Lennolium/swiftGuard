//! Claim selected entries in a private quarantine before destructive operations.

use super::{Node, c_name, open_at, same, unlink_at, verify};
use crate::{Error, Result, logging};
use rustix::fs::{Mode, RenameFlags};
use std::ffi::{OsStr, OsString};
use std::fs::{File, Metadata};
use std::io::Read;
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
    rustix::fs::renameat_with(
        from,
        name.as_c_str(),
        to,
        destination.as_c_str(),
        RenameFlags::NOREPLACE,
    )
    .map_err(std::io::Error::from)?;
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
                logging::error("quarantine_recovery_failed");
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
        rustix::fs::mkdirat(&node.parent, c_name.as_c_str(), Mode::RWXU)
            .map_err(std::io::Error::from)?;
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
            logging::error("quarantine_identity_changed_recovery_required");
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
            logging::error("quarantine_recovery_failed_recovery_required");
        }
    }
}

#[cfg(test)]
mod tests;
