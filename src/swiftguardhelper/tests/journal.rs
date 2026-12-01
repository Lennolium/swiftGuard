//! Verify durable replay reservations and fail-closed journal behavior.

use std::io::{Seek, SeekFrom, Write};
use swiftguardhelper::Error;
use swiftguardhelper::journal::{Journal, MAX_RECORDS};

/// A durable reservation remains replay-protected after reopening the journal.
#[test]
fn reservations_survive_restarts_and_are_not_replayed() {
    let file = tempfile::tempfile_in("target").unwrap();
    let duplicate = file.try_clone().unwrap();
    let mut journal = Journal::open(file).unwrap();
    let id = "0123456789abcdef0123456789abcdef";
    journal.reserve(id).unwrap();
    assert!(matches!(journal.reserve(id), Err(Error::Replay)));
    drop(journal);
    let mut reopened = Journal::open(duplicate).unwrap();
    assert!(matches!(reopened.reserve(id), Err(Error::Replay)));
    reopened
        .reserve("1123456789abcdef0123456789abcdef")
        .unwrap();
}

/// Partial, malformed and duplicate records prevent the journal from opening.
#[test]
fn incomplete_corrupted_and_duplicate_journals_fail_closed() {
    for data in [
        "0123456789abcdef0123456789abcdef",
        "invalid\n",
        "0123456789abcdef0123456789abcdef\n0123456789abcdef0123456789abcdef\n",
    ] {
        let mut file = tempfile::tempfile_in("target").unwrap();
        file.write_all(data.as_bytes()).unwrap();
        file.seek(SeekFrom::Start(0)).unwrap();
        assert!(Journal::open(file).is_err());
    }
}

/// Invalid identifiers do not append attacker-controlled bytes to the journal.
#[test]
fn invalid_ids_are_not_written() {
    let file = tempfile::tempfile_in("target").unwrap();
    let duplicate = file.try_clone().unwrap();
    let mut journal = Journal::open(file).unwrap();
    assert!(journal.reserve("bad\ninjection").is_err());
    assert_eq!(duplicate.metadata().unwrap().len(), 0);
}

/// An append failure disables future reservations rather than risking replay.
#[test]
fn write_failure_poisoned_journal_cannot_be_used_again() {
    let temporary = tempfile::tempdir_in("target").unwrap();
    let path = temporary.path().join("journal");
    std::fs::write(&path, b"").unwrap();
    let mut journal = Journal::open(std::fs::File::open(path).unwrap()).unwrap();
    assert!(journal.reserve("0123456789abcdef0123456789abcdef").is_err());
    assert!(!journal.available());
    assert!(matches!(
        journal.reserve("1123456789abcdef0123456789abcdef"),
        Err(Error::Denied)
    ));
}

/// A full journal rejects new IDs while retaining replay detection across restarts.
#[test]
fn near_capacity_warning_and_exhaustion_preserve_replay_ids() {
    let mut file = tempfile::tempfile_in("target").unwrap();
    for id in 0..MAX_RECORDS {
        writeln!(file, "{id:032x}").unwrap();
    }

    let duplicate = file.try_clone().unwrap();
    assert_eq!(file.metadata().unwrap().len(), (MAX_RECORDS * 33) as u64);
    let mut journal = Journal::open(file).unwrap();
    assert_eq!(journal.used(), MAX_RECORDS);
    assert_eq!(journal.remaining(), 0);
    assert!(journal.warning());
    assert!(!journal.available());
    assert!(matches!(
        journal.reserve(&format!("{:032x}", MAX_RECORDS)),
        Err(Error::Capacity)
    ));
    assert!(matches!(
        journal.reserve(&format!("{:032x}", 0)),
        Err(Error::Replay)
    ));
    drop(journal);
    let mut reopened = Journal::open(duplicate).unwrap();
    assert!(matches!(
        reopened.reserve(&format!("{:032x}", 0)),
        Err(Error::Replay)
    ));
}

/// Records at the former limit remain protected and new IDs can still be reserved.
#[test]
fn former_capacity_remains_replay_protected_and_allows_new_reservations() {
    let mut file = tempfile::tempfile_in("target").unwrap();
    for id in 0..32_768 {
        writeln!(file, "{id:032x}").unwrap();
    }
    let duplicate = file.try_clone().unwrap();
    let mut journal = Journal::open(file).unwrap();
    assert_eq!(journal.used(), 32_768);
    assert!(journal.available());
    assert!(!journal.warning());
    assert!(matches!(
        journal.reserve(&format!("{:032x}", 0)),
        Err(Error::Replay)
    ));
    let new_id = format!("{:032x}", 32_768);
    journal.reserve(&new_id).unwrap();
    drop(journal);
    let mut reopened = Journal::open(duplicate).unwrap();
    assert!(matches!(reopened.reserve(&new_id), Err(Error::Replay)));
    assert_eq!(reopened.used(), 32_769);
}

/// A file exceeding the maximum serialized record size is refused.
#[test]
fn oversized_journal_is_rejected_at_the_exact_record_limit() {
    let file = tempfile::tempfile_in("target").unwrap();
    file.set_len((MAX_RECORDS * 33 + 1) as u64).unwrap();
    assert!(matches!(Journal::open(file), Err(Error::Capacity)));
}

/// The warning becomes active exactly when ten percent of capacity remains.
#[test]
fn warning_starts_at_ten_percent_remaining() {
    let mut file = tempfile::tempfile_in("target").unwrap();
    let count = MAX_RECORDS - MAX_RECORDS / 10 - 1;
    let mut records = String::new();
    for id in 0..count {
        records.push_str(&format!("{id:032x}\n"));
    }
    file.write_all(records.as_bytes()).unwrap();
    let mut journal = Journal::open(file).unwrap();
    assert!(!journal.warning());
    journal.reserve(&format!("{count:032x}")).unwrap();
    assert_eq!(journal.remaining(), MAX_RECORDS / 10);
    assert!(journal.warning());
}
