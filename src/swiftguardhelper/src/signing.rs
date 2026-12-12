//! Production request authentication. This layer does not encrypt socket traffic.

use crate::protocol::{Command, Request};
use crate::{Error, Result};
use serde::{Deserialize, Serialize};
use std::ffi::OsStr;
use std::fs::File;
use std::io::{Read, Write};
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::sync::Mutex;

const DOMAIN: &[u8] = b"swiftGuard/helper-request/v1\0";
pub(crate) const MAX_PAYLOAD: usize = 32_000;
const MAX_RECORD: u64 = 512;
static ENROLLMENT: Mutex<()> = Mutex::new(());

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
/// Signed request and its per-connection replay protection fields.
struct Envelope {
    signing: u32,
    sequence: u64,
    public_key: String,
    payload: String,
    signature: String,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
/// Persisted public key enrolled for one console user.
struct Record {
    version: u32,
    uid: u32,
    public_key: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
/// Administrator-granted permission to enroll one user's public key.
struct Permit {
    version: u32,
    uid: u32,
}

/// Per-connection challenge, expected sequence and pinned signing key.
pub(crate) struct Connection {
    challenge: [u8; 32],
    sequence: u64,
    key: Option<Vec<u8>>,
}

impl Connection {
    /// Construct the fixed cross-language challenge only inside the Rust test build.
    #[cfg(test)]
    pub(crate) fn test_vector() -> Self {
        let fixture: serde_json::Value =
            serde_json::from_str(include_str!("../tests/fixtures/request-signing.json")).unwrap();
        let challenge = unhex(fixture["challenge"].as_str().unwrap(), 32).unwrap();
        Self {
            challenge: challenge.try_into().unwrap(),
            sequence: 0,
            key: None,
        }
    }

    /// Generate a fresh challenge before accepting authenticated requests.
    pub(crate) fn new() -> Result<Self> {
        let mut challenge = [0; 32];
        native::random(&mut challenge)?;
        Ok(Self {
            challenge,
            sequence: 0,
            key: None,
        })
    }

    /// Serialize the challenge and initial sequence for the client.
    pub(crate) fn challenge(&self) -> Result<Vec<u8>> {
        serde_json::to_vec(&serde_json::json!({
            "signing": 1, "challenge": hex(&self.challenge), "sequence": 0
        }))
        .map_err(|_| Error::Invalid)
    }

    /// Verify a bounded signed frame before advancing the connection sequence.
    pub(crate) fn verify(&mut self, frame: &[u8]) -> Result<(Request, Vec<u8>)> {
        let envelope: Envelope = serde_json::from_slice(frame).map_err(|_| Error::Invalid)?;
        let (key, payload) = self.verify_envelope(&envelope)?;
        let request: Request = serde_json::from_slice(&payload).map_err(|_| Error::Invalid)?;
        request.validate()?;
        if self.sequence == 0 && !matches!(request.command, Command::Login { .. }) {
            return Err(Error::Denied);
        }
        self.sequence = self.sequence.checked_add(1).ok_or(Error::Denied)?;
        self.key = Some(key.clone());
        Ok((request, key))
    }

    /// Authenticate envelope fields and bytes without changing connection state.
    fn verify_envelope(&self, envelope: &Envelope) -> Result<(Vec<u8>, Vec<u8>)> {
        if envelope.signing != 1
            || self.sequence != envelope.sequence
            || envelope.payload.is_empty()
            || envelope.payload.len() > MAX_PAYLOAD * 2
        {
            return Err(Error::Denied);
        }
        let key = unhex(&envelope.public_key, 65)?;
        self.validate_key(&key)?;
        let payload = unhex(&envelope.payload, MAX_PAYLOAD)?;
        let signature = unhex(&envelope.signature, 72)?;
        let mut message = Vec::with_capacity(DOMAIN.len() + 40 + payload.len());
        message.extend_from_slice(DOMAIN);
        message.extend_from_slice(&self.challenge);
        message.extend_from_slice(&envelope.sequence.to_be_bytes());
        message.extend_from_slice(&payload);
        native::verify(&key, &signature, &message)?;
        Ok((key, payload))
    }

    /// Require one uncompressed P-256 key for the entire connection.
    fn validate_key(&self, key: &[u8]) -> Result<()> {
        if key.len() != 65
            || key[0] != 4
            || self.key.as_ref().is_some_and(|previous| previous != key)
        {
            return Err(Error::Denied);
        }
        Ok(())
    }
}

/// Encode bytes as lowercase hexadecimal for the signing protocol.
fn hex(bytes: &[u8]) -> String {
    const DIGITS: &[u8] = b"0123456789abcdef";
    let mut result = String::with_capacity(bytes.len() * 2);
    for &byte in bytes {
        result.push(DIGITS[(byte >> 4) as usize] as char);
        result.push(DIGITS[(byte & 15) as usize] as char);
    }
    result
}

/// Decode bounded lowercase hexadecimal, rejecting malformed input.
fn unhex(text: &str, max: usize) -> Result<Vec<u8>> {
    if text.len() > max * 2
        || !text.len().is_multiple_of(2)
        || !text
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    {
        return Err(Error::Invalid);
    }
    Ok(text
        .as_bytes()
        .as_chunks::<2>()
        .0
        .iter()
        .map(|pair| {
            let digit = |b: u8| if b <= b'9' { b - b'0' } else { b - b'a' + 10 };
            digit(pair[0]) * 16 + digit(pair[1])
        })
        .collect())
}

/// Protected directory holding per-user enrollment permits and public keys.
pub(crate) struct Store {
    directory: File,
    owner: u32,
}

impl Store {
    /// Open the root-protected production enrollment directory.
    pub(crate) fn open() -> Result<Self> {
        let directory =
            crate::filesystem::open_absolute(Path::new(crate::policy::STATE), true, Some(0))?;
        if directory.metadata()?.mode() & 0o077 != 0 {
            return Err(Error::Denied);
        }
        Ok(Self {
            directory,
            owner: 0,
        })
    }

    /// Read a bounded root-owned enrollment record without following links.
    fn read(&self, name: &str) -> Result<Option<Vec<u8>>> {
        let file = match crate::filesystem::open_at(
            &self.directory,
            OsStr::new(name),
            libc::O_RDONLY | libc::O_NONBLOCK,
            0,
        ) {
            Ok(file) => file,
            Err(Error::Io(error)) if error.kind() == std::io::ErrorKind::NotFound => {
                return Ok(None);
            }
            Err(error) => return Err(error),
        };
        self.read_record(file).map(Some)
    }

    /// Validate metadata and ACL before reading bounded enrollment bytes.
    fn read_record(&self, mut file: File) -> Result<Vec<u8>> {
        let metadata = file.metadata()?;
        if !metadata.is_file()
            || metadata.uid() != self.owner
            || metadata.mode() & 0o077 != 0
            || metadata.nlink() != 1
            || metadata.len() > MAX_RECORD
        {
            return Err(Error::Denied);
        }
        crate::filesystem::no_write_acl(&file, None)?;
        let mut bytes = Vec::new();
        Read::by_ref(&mut file)
            .take(MAX_RECORD + 1)
            .read_to_end(&mut bytes)?;
        if bytes.len() as u64 > MAX_RECORD {
            return Err(Error::Capacity);
        }
        Ok(bytes)
    }

    /// Called only after kernel identity, signature, request validation and LOGIN checks.
    pub(crate) fn authorize(&self, uid: u32, key: &[u8]) -> Result<()> {
        let _lock = ENROLLMENT.lock().map_err(|_| Error::Denied)?;
        let record = format!("request-key-{uid}.json");
        let permit = format!("enrollment-permit-{uid}.json");
        let pending = format!("enrollment-pending-{uid}.json");
        let staged = format!("request-key-pending-{uid}.json");
        // Any interrupted transaction requires explicit administrator recovery.
        if self.read(&pending)?.is_some() || self.read(&staged)?.is_some() {
            return Err(Error::Denied);
        }
        if let Some(bytes) = self.read(&record)? {
            return self.authorize_saved(uid, key, &bytes, &permit);
        }
        self.require_permit(uid, key, &permit)?;
        self.enroll(uid, key, &permit, &pending, &staged, &record)
    }

    /// Accept only the enrolled key without a contradictory enrollment permit.
    fn authorize_saved(&self, uid: u32, key: &[u8], bytes: &[u8], permit: &str) -> Result<()> {
        let saved: Record = serde_json::from_slice(bytes).map_err(|_| Error::Invalid)?;
        if saved.version != 1
            || saved.uid != uid
            || unhex(&saved.public_key, 65)? != key
            || self.read(permit)?.is_some()
        {
            return Err(Error::Denied);
        }
        Ok(())
    }

    /// Require explicit administrator consent for this user's initial public key.
    fn require_permit(&self, uid: u32, key: &[u8], permit: &str) -> Result<()> {
        let bytes = self.read(permit)?.ok_or(Error::Denied)?;
        let approved: Permit = serde_json::from_slice(&bytes).map_err(|_| Error::Invalid)?;
        if approved.version != 1 || approved.uid != uid || key.len() != 65 || key[0] != 4 {
            return Err(Error::Denied);
        }
        Ok(())
    }

    /// Consume the permit durably before publishing a new enrollment record.
    fn enroll(
        &self,
        uid: u32,
        key: &[u8],
        permit: &str,
        pending: &str,
        staged: &str,
        record: &str,
    ) -> Result<()> {
        rename(&self.directory, permit, pending)?;
        crate::journal::full_sync(&self.directory)?;
        self.write_staged_key(uid, key, staged)?;
        rename(&self.directory, staged, record)?;
        crate::journal::full_sync(&self.directory)?;
        crate::filesystem::unlink_at(&self.directory, OsStr::new(pending), false)?;
        crate::journal::full_sync(&self.directory)?;
        Ok(())
    }

    /// Write and flush a new exclusive public-key record before its publication.
    fn write_staged_key(&self, uid: u32, key: &[u8], staged: &str) -> Result<()> {
        let mut file = crate::filesystem::open_at(
            &self.directory,
            OsStr::new(staged),
            libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL,
            0o600,
        )?;
        file.write_all(
            &serde_json::to_vec(&Record {
                version: 1,
                uid,
                public_key: hex(key),
            })
            .map_err(|_| Error::Invalid)?,
        )?;
        crate::journal::full_sync(&file)?;
        Ok(())
    }
}

/// Atomically rename generated record names within the protected directory.
fn rename(directory: &File, from: &str, to: &str) -> Result<()> {
    let from = std::ffi::CString::new(from).map_err(|_| Error::Invalid)?;
    let to = std::ffi::CString::new(to).map_err(|_| Error::Invalid)?;
    rustix::fs::renameat(directory, from.as_c_str(), directory, to.as_c_str())
        .map_err(std::io::Error::from)?;
    Ok(())
}

/// Use macOS Security and Core Foundation for randomness and signature checks.
mod native {
    use crate::{Error, Result};
    use std::ffi::c_void;
    use std::ptr;
    /// Opaque Core Foundation handle used by the native cryptographic APIs.
    type CF = *const c_void;

    #[link(name = "CoreFoundation", kind = "framework")]
    unsafe extern "C" {
        /// Copy bytes into an owned Core Foundation data object.
        fn CFDataCreate(allocator: CF, bytes: *const u8, length: isize) -> CF;
        /// Create a dictionary from caller-provided keys and values.
        fn CFDictionaryCreate(
            allocator: CF,
            keys: *const CF,
            values: *const CF,
            count: isize,
            key_callbacks: CF,
            value_callbacks: CF,
        ) -> CF;
        /// Release an owned Core Foundation reference.
        fn CFRelease(value: CF);
    }

    #[cfg(test)]
    mod tests {
        use crate::signing::*;
        use serde_json::{Value, json};
        use std::os::unix::fs::{PermissionsExt, symlink};

        /// Load the cross-language request-signing test vectors.
        fn fixture() -> Value {
            serde_json::from_str(include_str!("../tests/fixtures/request-signing.json")).unwrap()
        }

        /// Create a fresh connection using the fixture's fixed challenge.
        fn connection() -> Connection {
            Connection::test_vector()
        }

        /// Encode a fixture value as the bytes received by the protocol.
        fn bytes(value: &Value) -> Vec<u8> {
            serde_json::to_vec(value).unwrap()
        }

        #[test]
        fn unhex_preserves_lowercase_decoding_and_rejects_invalid_input() {
            assert_eq!(unhex("", 0).unwrap(), Vec::<u8>::new());
            assert_eq!(unhex("0009abcdef", 5).unwrap(), [0, 9, 0xab, 0xcd, 0xef]);
            for (text, max) in [("00", 0), ("0", 1), ("0A", 1), ("0g", 1)] {
                assert!(matches!(unhex(text, max), Err(Error::Invalid)), "{text}");
            }
        }

        /// Native verification accepts Python P-256 vectors and rejects replay.
        #[test]
        fn python_p256_vectors_verify_with_native_security_and_replay_fails() {
            let fixture = fixture();
            let mut connection = connection();
            let login = bytes(&fixture["requests"][0]);
            let status = bytes(&fixture["requests"][1]);
            let (request, key) = connection.verify(&login).unwrap();
            assert!(matches!(request.command, Command::Login { .. }));
            assert_eq!(hex(&key), fixture["public_key"].as_str().unwrap());
            assert!(connection.verify(&login).is_err());
            assert!(matches!(
                connection.verify(&status).unwrap().0.command,
                Command::Status {}
            ));
            assert!(connection.verify(&status).is_err());
            connection.sequence = u64::MAX;
            assert!(connection.verify(&status).is_err());
        }

        /// Native verification accepts the app-generated public-key fixture.
        #[test]
        fn app_generated_public_only_fixture_verifies_with_native_security() {
            let payload =
                br#"{"protocol":2,"id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","command":{"name":"LOGIN"}}"#;
            let envelope = json!({
                "signing": 1,
                "sequence": 0,
                "public_key": "0495be05a97899b6307260983c6d4fbd50e3df88a1d78a4a2514cd7b8969e3b443dc9b8bed57748b5807a1efd56b54dff789c1e0b88aebf24eb57fd18aac660f1e",
                "payload": hex(payload),
                "signature": "3046022100b689fbe506d435bad1c68aa061f568c5aab043434f453db531396131070bc849022100d875ed8bc8522a7cc6781ac8829c2327fa4bbf881cc42fb4d02c39db15b5d4a5",
            });
            let (request, _) = connection().verify(&bytes(&envelope)).unwrap();
            assert!(matches!(request.command, Command::Login { .. }));
            assert_eq!(request.id, "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa");
        }

        /// Tampering, downgrade attempts and malformed signed requests fail closed.
        #[test]
        fn tampering_downgrade_bad_encodings_challenge_and_unknown_fields_fail() {
            let fixture = fixture();
            let login = &fixture["requests"][0];
            for (field, value) in [
                ("signing", json!(0)),
                ("signing", json!(true)),
                ("sequence", json!(1)),
                ("sequence", json!(-1)),
                ("sequence", json!(0.0)),
                ("sequence", json!(true)),
                ("payload", json!("00")),
                ("payload", json!("a".repeat(MAX_PAYLOAD * 2 + 2))),
                (
                    "payload",
                    json!(format!("{}20", login["payload"].as_str().unwrap())),
                ),
                (
                    "payload",
                    json!(login["payload"].as_str().unwrap().to_uppercase()),
                ),
                ("public_key", json!("04".to_owned() + &"00".repeat(64))),
                ("public_key", json!("00".repeat(65))),
                ("public_key", json!("04")),
                ("public_key", json!("G".repeat(130))),
                ("signature", json!("00".repeat(70))),
                ("signature", json!("30440220")),
                ("signature", json!("00".repeat(73))),
                ("challenge", json!(fixture["challenge"])),
                ("allow_unsigned", json!(true)),
            ] {
                let mut input = login.clone();
                input[field] = value;
                assert!(connection().verify(&bytes(&input)).is_err(), "{field}");
            }
            for input in [
                b"{}".as_slice(),
                b"null",
                b"{\"signing\":1,\"signing\":1}",
                b"{\"protocol\":2,\"id\":\"00000000000000000000000000000000\",\"command\":{\"name\":\"LOGIN\"}}",
            ] {
                assert!(connection().verify(input).is_err());
            }
            let mut wrong_challenge = connection();
            wrong_challenge.challenge[0] ^= 1;
            assert!(wrong_challenge.verify(&bytes(login)).is_err());
            let mut wrong_key = connection();
            wrong_key.key = Some(vec![4; 65]);
            assert!(wrong_key.verify(&bytes(login)).is_err());
            // Even a valid signature cannot enroll through STATUS.
            assert!(
                connection()
                    .verify(&bytes(&fixture["requests"][2]))
                    .is_err()
            );
        }

        /// A rejected frame must not advance or enroll the connection.
        #[test]
        fn failed_verification_does_not_consume_sequence_or_pin_a_key() {
            let fixture = fixture();
            let login = &fixture["requests"][0];
            let mut connection = connection();
            let mut invalid = login.clone();
            invalid["signature"] = json!("00".repeat(70));
            assert!(connection.verify(&bytes(&invalid)).is_err());
            assert_eq!(connection.sequence, 0);
            assert!(connection.key.is_none());
            let (_, key) = connection.verify(&bytes(login)).unwrap();
            assert_eq!(connection.sequence, 1);
            assert_eq!(connection.key.as_ref(), Some(&key));
        }

        /// Each connection receives a nonzero, freshly generated challenge.
        #[test]
        fn each_connection_gets_a_fresh_system_challenge() {
            let a = Connection::new().unwrap();
            let b = Connection::new().unwrap();
            assert_ne!(a.challenge, b.challenge);
            assert_ne!(a.challenge, [0; 32]);
            let challenge: Value = serde_json::from_slice(&a.challenge().unwrap()).unwrap();
            assert_eq!(
                challenge,
                json!({"signing":1,"sequence":0,"challenge":hex(&a.challenge)})
            );
        }

        /// Open a fixture enrollment store owned by the current non-root user.
        fn store(directory: &Path) -> Store {
            let owner = rustix::process::geteuid().as_raw();
            assert_ne!(owner, 0, "Never run helper tests as root");
            Store {
                directory: File::open(directory).unwrap(),
                owner,
            }
        }

        /// Write a private JSON enrollment record under the fixture directory.
        fn write_record(directory: &Path, name: &str, value: &Value) {
            let path = directory.join(name);
            std::fs::write(&path, bytes(value)).unwrap();
            std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o600)).unwrap();
        }

        #[test]
        fn enrollment_rename_uses_open_directory_and_replaces_destination() {
            let fixture =
                tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
            let original = fixture.path().join("original");
            let moved = fixture.path().join("moved");
            std::fs::create_dir(&original).unwrap();
            std::fs::write(original.join("from"), b"new").unwrap();
            std::fs::write(original.join("to"), b"old").unwrap();
            let directory = File::open(&original).unwrap();
            std::fs::rename(&original, &moved).unwrap();
            std::fs::create_dir(&original).unwrap();
            std::fs::write(original.join("from"), b"decoy").unwrap();

            assert!(matches!(
                rename(&directory, "from\0bad", "to"),
                Err(Error::Invalid)
            ));
            assert!(matches!(
                rename(&directory, "from", "to\0bad"),
                Err(Error::Invalid)
            ));
            assert!(rename(&directory, "missing", "to").is_err());
            assert_eq!(std::fs::read(moved.join("to")).unwrap(), b"old");
            rename(&directory, "from", "to").unwrap();
            assert_eq!(std::fs::read(moved.join("to")).unwrap(), b"new");
            assert!(!moved.join("from").exists());
            assert_eq!(std::fs::read(original.join("from")).unwrap(), b"decoy");
        }

        /// Enrollment requires a permit and never silently replaces an existing key.
        #[test]
        fn enrollment_requires_explicit_permit_preserves_key_and_never_replaces_it() {
            let directory =
                tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
            let store = store(directory.path());
            let key = unhex(fixture()["public_key"].as_str().unwrap(), 65).unwrap();
            assert!(store.authorize(501, &key).is_err());
            write_record(
                directory.path(),
                "enrollment-permit-501.json",
                &json!({"version":1,"uid":501}),
            );
            assert!(store.authorize(502, &key).is_err());
            store.authorize(501, &key).unwrap();
            let record = directory.path().join("request-key-501.json");
            let before = std::fs::read(&record).unwrap();
            let inode = record.metadata().unwrap().ino();
            store.authorize(501, &key).unwrap();
            assert!(store.authorize(501, &[4; 65]).is_err());
            assert_eq!(before, std::fs::read(&record).unwrap());
            assert_eq!(inode, record.metadata().unwrap().ino());
            assert!(!directory.path().join("enrollment-permit-501.json").exists());
            assert!(
                !directory
                    .path()
                    .join("enrollment-pending-501.json")
                    .exists()
            );
            write_record(
                directory.path(),
                "enrollment-permit-501.json",
                &json!({"version":1,"uid":501}),
            );
            assert!(
                store.authorize(501, &key).is_err(),
                "key+permit conflict fails closed"
            );
        }

        /// Unsafe, malformed or interrupted enrollment state is not auto-repaired.
        #[test]
        fn malformed_unsafe_and_interrupted_enrollment_is_not_repaired() {
            let key = unhex(fixture()["public_key"].as_str().unwrap(), 65).unwrap();
            for (name, value) in [
                ("enrollment-permit-501.json", json!({"version":1,"uid":502})),
                (
                    "enrollment-permit-501.json",
                    json!({"version":1,"uid":501,"public_key":"04"}),
                ),
                (
                    "enrollment-permit-501.json",
                    json!({"version":true,"uid":501}),
                ),
                (
                    "request-key-501.json",
                    json!({"version":1,"uid":501,"public_key":"04"}),
                ),
                ("enrollment-pending-501.json", json!({})),
                ("request-key-pending-501.json", json!({})),
            ] {
                let directory =
                    tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
                write_record(directory.path(), name, &value);
                assert!(
                    store(directory.path()).authorize(501, &key).is_err(),
                    "{name}"
                );
                assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 1);
            }
            let directory =
                tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
            let permit = directory.path().join("enrollment-permit-501.json");
            write_record(
                directory.path(),
                "original",
                &json!({"version":1,"uid":501}),
            );
            symlink("original", &permit).unwrap();
            assert!(store(directory.path()).authorize(501, &key).is_err());
            std::fs::remove_file(&permit).unwrap();
            std::fs::hard_link(directory.path().join("original"), &permit).unwrap();
            assert!(store(directory.path()).authorize(501, &key).is_err());
            std::fs::remove_file(&permit).unwrap();
            write_record(
                directory.path(),
                "enrollment-permit-501.json",
                &json!({"version":1,"uid":501}),
            );
            std::fs::set_permissions(&permit, std::fs::Permissions::from_mode(0o644)).unwrap();
            assert!(store(directory.path()).authorize(501, &key).is_err());
            std::fs::set_permissions(&permit, std::fs::Permissions::from_mode(0o600)).unwrap();
            std::process::Command::new("/bin/chmod")
                .args(["+a", "everyone allow write"])
                .arg(&permit)
                .status()
                .unwrap();
            assert!(store(directory.path()).authorize(501, &key).is_err());
        }
    }
    #[link(name = "Security", kind = "framework")]
    unsafe extern "C" {
        static kSecAttrKeyType: CF;
        static kSecAttrKeyTypeECSECPrimeRandom: CF;
        static kSecAttrKeyClass: CF;
        static kSecAttrKeyClassPublic: CF;
        static kSecKeyAlgorithmECDSASignatureMessageX962SHA256: CF;
        /// Create a Security key from encoded data and key attributes.
        fn SecKeyCreateWithData(data: CF, attributes: CF, error: *mut CF) -> CF;
        /// Verify a signature with the selected Security algorithm.
        fn SecKeyVerifySignature(
            key: CF,
            algorithm: CF,
            data: CF,
            signature: CF,
            error: *mut CF,
        ) -> bool;
        /// Fill the provided buffer from the system random source.
        fn SecRandomCopyBytes(random: CF, count: usize, bytes: *mut u8) -> i32;
    }

    /// Own a non-null Core Foundation Create result until drop.
    struct Owned(CF);
    impl Owned {
        /// Reject a null native result rather than creating an invalid owner.
        fn new(raw: CF) -> Result<Self> {
            if raw.is_null() {
                Err(Error::Denied)
            } else {
                Ok(Self(raw))
            }
        }
        /// Copy a byte slice into an owned Core Foundation data object.
        fn data(bytes: &[u8]) -> Result<Self> {
            // SAFETY: The byte slice is live and CFDataCreate copies it.
            Self::new(unsafe { CFDataCreate(ptr::null(), bytes.as_ptr(), bytes.len() as isize) })
        }
    }
    impl Drop for Owned {
        /// Release the owned Core Foundation reference.
        fn drop(&mut self) {
            // SAFETY: This non-null reference is owned by a Create function.
            unsafe { CFRelease(self.0) };
        }
    }

    /// Fill the provided buffer using the system cryptographic RNG.
    pub(super) fn random(bytes: &mut [u8]) -> Result<()> {
        // SAFETY: Null selects the system RNG; the writable buffer has count bytes.
        if unsafe { SecRandomCopyBytes(ptr::null(), bytes.len(), bytes.as_mut_ptr()) } == 0 {
            Ok(())
        } else {
            Err(Error::Denied)
        }
    }

    /// Verify a bounded P-256 ECDSA SHA-256 signature with the supplied public key.
    pub(super) fn verify(public: &[u8], signature: &[u8], message: &[u8]) -> Result<()> {
        if public.len() != 65 || public[0] != 4 || !(8..=72).contains(&signature.len()) {
            return Err(Error::Denied);
        }
        let public = Owned::data(public)?;
        let message = Owned::data(message)?;
        let signature = Owned::data(signature)?;
        // SAFETY: Security exports these process-lifetime CFString constants.
        let keys = unsafe { [kSecAttrKeyType, kSecAttrKeyClass] };
        // SAFETY: Security exports these process-lifetime CFString constants.
        let values = unsafe { [kSecAttrKeyTypeECSECPrimeRandom, kSecAttrKeyClassPublic] };
        // SAFETY: The dictionary borrows the live process-lifetime constants.
        let attributes = Owned::new(unsafe {
            CFDictionaryCreate(
                ptr::null(),
                keys.as_ptr(),
                values.as_ptr(),
                2,
                ptr::null(),
                ptr::null(),
            )
        })?;
        // SAFETY: Both data and attributes are live; the Create result is owned.
        let key =
            Owned::new(unsafe { SecKeyCreateWithData(public.0, attributes.0, ptr::null_mut()) })?;
        // SAFETY: The key and data objects are live; the algorithm is a Security constant.
        if !unsafe {
            SecKeyVerifySignature(
                key.0,
                kSecKeyAlgorithmECDSASignatureMessageX962SHA256,
                message.0,
                signature.0,
                ptr::null_mut(),
            )
        } {
            return Err(Error::Denied);
        }
        Ok(())
    }
}
