//! Persist request reservations to prevent action replay across restarts.

use crate::{Error, Result};
use std::collections::HashSet;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom, Write};
use std::os::fd::AsRawFd;

/// Hard ceiling on permanently retained request IDs.
/// Each record is 32 hexadecimal bytes plus a newline: at most 9,900,000 bytes.
pub const MAX_RECORDS: usize = 300_000;
const WARNING_REMAINING: usize = MAX_RECORDS / 10;

/// Flush the journal and request a durable device-cache flush.
pub(crate) fn full_sync(file: &File) -> Result<()> {
    file.sync_all()?;
    // SAFETY: F_FULLFSYNC flushes the live file's device cache on macOS.
    if unsafe { libc::fcntl(file.as_raw_fd(), libc::F_FULLFSYNC) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    Ok(())
}

/// Durable append-only request ID reservations.
pub struct Journal {
    file: File,
    ids: HashSet<String>,
    poisoned: bool,
}

impl Journal {
    /// Whether a new ID can currently be reserved.
    pub fn available(&self) -> bool {
        !self.poisoned && self.ids.len() < MAX_RECORDS
    }

    /// Number of retained IDs.
    pub fn used(&self) -> usize {
        self.ids.len()
    }

    /// Remaining capacity before fail-closed exhaustion.
    pub fn remaining(&self) -> usize {
        MAX_RECORDS.saturating_sub(self.ids.len())
    }

    /// Whether capacity is low or the journal is poisoned.
    pub fn warning(&self) -> bool {
        self.poisoned || self.remaining() <= WARNING_REMAINING
    }

    /// Loads every previously reserved ID and rejects corrupted records.
    ///
    /// # Errors
    /// Returns an error for invalid, oversized or inaccessible journals.
    pub fn open(mut file: File) -> Result<Self> {
        if file.metadata()?.len() > (MAX_RECORDS * 33) as u64 {
            return Err(Error::Capacity);
        }
        file.seek(SeekFrom::Start(0))?;
        let mut contents = String::new();
        Read::by_ref(&mut file)
            .take((MAX_RECORDS * 33 + 1) as u64)
            .read_to_string(&mut contents)?;
        let ids = Self::decode_records(&contents)?;
        file.seek(SeekFrom::End(0))?;
        Ok(Self {
            file,
            ids,
            poisoned: false,
        })
    }

    /// Reject incomplete, malformed or repeated durable reservations.
    fn decode_records(contents: &str) -> Result<HashSet<String>> {
        if !contents.is_empty() && !contents.ends_with('\n') {
            return Err(Error::Invalid);
        }
        let mut ids = HashSet::new();
        for id in contents.lines() {
            if id.len() != 32
                || !id
                    .bytes()
                    .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
                || !ids.insert(id.to_owned())
            {
                return Err(Error::Invalid);
            }
        }
        Ok(ids)
    }

    /// Durably reserves an ID before an operation may run.
    ///
    /// # Errors
    /// Rejects invalid or repeated IDs, exhaustion, and failed durable writes.
    /// A failed write or sync poisons the journal until restart and inspection.
    pub fn reserve(&mut self, id: &str) -> Result<()> {
        self.reserve_with(id, full_sync)
    }

    /// Append and synchronize a reservation, poisoning the journal on failure.
    fn reserve_with(&mut self, id: &str, sync: impl FnOnce(&File) -> Result<()>) -> Result<()> {
        if self.poisoned {
            return Err(Error::Denied);
        }
        if self.ids.contains(id) {
            return Err(Error::Replay);
        }
        if self.ids.len() >= MAX_RECORDS {
            return Err(Error::Capacity);
        }
        if id.len() != 32
            || !id
                .bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        {
            return Err(Error::Invalid);
        }
        self.poisoned = true;
        self.file.write_all(format!("{id}\n").as_bytes())?;
        sync(&self.file)?;
        self.ids.insert(id.to_owned());
        self.poisoned = false;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Parsing rejects truncated, duplicate and noncanonical retained request IDs.
    #[test]
    fn record_parser_preserves_strict_replay_history() {
        let first = "0123456789abcdef0123456789abcdef";
        let second = "1123456789abcdef0123456789abcdef";
        assert!(Journal::decode_records("").unwrap().is_empty());
        assert_eq!(
            Journal::decode_records(&format!("{first}\n{second}\n")).unwrap(),
            HashSet::from([first.to_owned(), second.to_owned()])
        );
        for invalid in [
            first.to_owned(),
            format!("{first}\n{first}\n"),
            format!("{}\n", first.to_uppercase()),
            format!("{first}\n\n"),
            format!("{first}0\n"),
            format!("{}g\n", &first[..31]),
        ] {
            assert!(matches!(
                Journal::decode_records(&invalid),
                Err(Error::Invalid)
            ));
        }
    }

    /// A failed device flush blocks all later reservations.
    #[test]
    fn failed_device_flush_poisoned_journal_cannot_dispatch_again() {
        let mut journal = Journal::open(tempfile::tempfile_in("target").unwrap()).unwrap();
        assert!(
            journal
                .reserve_with("0123456789abcdef0123456789abcdef", |_| Err(Error::Unknown))
                .is_err()
        );
        assert!(!journal.available());
        assert!(matches!(
            journal.reserve("1123456789abcdef0123456789abcdef"),
            Err(Error::Denied)
        ));
    }
}
