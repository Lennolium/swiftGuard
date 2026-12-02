//! Fixed, administrator-approved production identity pins, never action policy.

use crate::policy::{Identity, Policy};
use crate::{Error, Result};
use serde::Deserialize;
use std::io::Read;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

/// The only production trust configuration location.
pub const CONFIG: &str =
    "/Library/Application Support/dev.lennolium.swiftguard/production-trust.json";
/// Canonical immutable application location (not the admin-writable /Applications).
pub const APP: &str = "/Library/Application Support/dev.lennolium.swiftguard/swiftGuard.app";
/// Canonical privileged executable location.
pub const HELPER: &str = "/Library/PrivilegedHelperTools/swiftGuardhelper";
const MAX_CONFIG_BYTES: u64 = 4096;

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
/// Administrator-approved identity pins and the authorized service account.
pub(crate) struct Trust {
    version: u32,
    app_profile: String,
    app_bundle: PathBuf,
    app_cdhash: String,
    helper_binary: PathBuf,
    service_uid: u32,
}

impl Trust {
    /// Load trust only from the fixed production configuration path.
    pub(crate) fn load() -> Result<Self> {
        Self::load_path(Path::new(CONFIG))
    }

    /// Open a protected trust file without following links and validate its contents.
    fn load_path(path: &Path) -> Result<Self> {
        // Includes no-follow traversal, protected ancestors and write-ACL checks.
        let mut file = crate::filesystem::open_absolute(path, false, Some(0))?;
        let metadata = file.metadata()?;
        Self::validate_metadata(
            metadata.is_file(),
            metadata.uid(),
            metadata.mode(),
            metadata.nlink(),
            metadata.len(),
        )?;
        Self::decode(&Self::read_config(&mut file)?)
    }

    /// Reject malformed records and pins outside the fixed production profile.
    fn decode(bytes: &[u8]) -> Result<Self> {
        if bytes.len() as u64 > MAX_CONFIG_BYTES {
            return Err(Error::Capacity);
        }
        let trust: Self = serde_json::from_slice(bytes).map_err(|_| Error::Invalid)?;
        Self::validate_pins(&trust)?;
        Ok(trust)
    }

    /// Validate trust fields in the same order used by the original decode gate.
    fn validate_pins(trust: &Self) -> Result<()> {
        if trust.version != 2 {
            return Err(Error::Denied);
        }
        if trust.service_uid < 501 {
            return Err(Error::Denied);
        }
        if trust.app_profile != "certificate_pinned_v1" {
            return Err(Error::Denied);
        }
        if trust.app_bundle.as_os_str() != Path::new(APP).as_os_str() {
            return Err(Error::Denied);
        }
        if trust.helper_binary.as_os_str() != Path::new(HELPER).as_os_str() {
            return Err(Error::Denied);
        }
        Self::validate_cdhash(&trust.app_cdhash)
    }

    /// Require the canonical lowercase hexadecimal representation of a SHA-1 CDHash.
    fn validate_cdhash(hash: &str) -> Result<()> {
        if hash.len() != 40 {
            return Err(Error::Denied);
        }
        if !hash
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
        {
            return Err(Error::Denied);
        }
        Ok(())
    }

    /// Require a bounded root-owned regular file with one link and no write access.
    fn validate_metadata(
        is_file: bool,
        uid: u32,
        mode: u32,
        nlink: u64,
        length: u64,
    ) -> Result<()> {
        if !is_file || uid != 0 || mode & 0o022 != 0 || nlink != 1 || length > MAX_CONFIG_BYTES {
            return Err(Error::Denied);
        }
        Ok(())
    }

    /// Read at most one byte beyond the limit so oversized records can be rejected.
    fn read_config(reader: &mut impl Read) -> Result<Vec<u8>> {
        let mut bytes = Vec::new();
        reader.take(MAX_CONFIG_BYTES + 1).read_to_end(&mut bytes)?;
        Ok(bytes)
    }

    /// Construct the app identity pinned by the administrator's trust record.
    pub(crate) fn identity(&self) -> Identity {
        Identity::PinnedCode {
            cdhash: self.app_cdhash.clone(),
            app_bundle: self.app_bundle.clone(),
        }
    }

    /// Return the console user authorized to connect to the production service.
    pub(crate) fn service_uid(&self) -> u32 {
        self.service_uid
    }

    /// Verify the running helper path, protected installation and pinned app.
    pub(crate) fn verify_installation(&self) -> Result<()> {
        if std::env::current_exe()? != self.helper_binary {
            return Err(Error::Denied);
        }
        crate::filesystem::immutable_installation(&self.helper_binary)?;
        crate::identity::validate_installation(&self.app_bundle, &self.app_cdhash)
    }

    /// Require production policy identity and UID to match the trusted pins.
    pub(crate) fn verify_policy(&self, policy: &Policy) -> Result<()> {
        policy.require_production()?;
        match &policy.identity {
            Identity::PinnedCode { cdhash, app_bundle }
                if cdhash == &self.app_cdhash
                    && app_bundle == &self.app_bundle
                    && policy.uid == self.service_uid =>
            {
                Ok(())
            }
            _ => Err(Error::Denied),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::os::unix::fs::{PermissionsExt, symlink};

    /// Produce a valid pinned trust configuration for mutation-based tests.
    fn config() -> serde_json::Value {
        json!({"version":2,"app_profile":"certificate_pinned_v1","app_bundle":APP,"app_cdhash":"a".repeat(40),"helper_binary":HELPER,"service_uid":501})
    }

    /// Trust pins cannot redirect executable paths or expand production policy.
    #[test]
    fn strict_pins_cannot_select_paths_or_widen_policy() {
        assert!(Trust::decode(&serde_json::to_vec(&config()).unwrap()).is_ok());
        let mut numeric_hash = config();
        numeric_hash["app_cdhash"] = json!("1234567890".repeat(4));
        assert!(Trust::decode(&serde_json::to_vec(&numeric_hash).unwrap()).is_ok());
        for (field, value) in [
            ("version", json!(1)),
            ("version", json!(3)),
            ("service_uid", json!(500)),
            ("service_uid", json!(true)),
            ("service_uid", json!(-1)),
            ("service_uid", json!(501.0)),
            ("service_uid", json!(u64::MAX)),
            ("app_profile", json!("helper")),
            ("app_profile", json!("ad_hoc_pinned_v1")),
            ("app_profile", json!(false)),
            ("app_bundle", json!("/Applications/swiftGuard.app")),
            ("helper_binary", json!("/usr/bin/true")),
            (
                "helper_binary",
                json!("/Library/PrivilegedHelperTools/dev.lennolium.swiftguardhelper"),
            ),
            ("app_cdhash", json!("A".repeat(40))),
            ("app_cdhash", json!("g".repeat(40))),
            ("app_cdhash", json!("a".repeat(39))),
            ("allow_exit", json!(true)),
            ("uid", json!(501)),
            ("max_bytes", json!(u64::MAX)),
            ("identity", json!({"mode":"development_user"})),
        ] {
            let mut input = config();
            input[field] = value;
            assert!(
                Trust::decode(&serde_json::to_vec(&input).unwrap()).is_err(),
                "{field}"
            );
        }
        for bytes in [
            b"{}".as_slice(),
            b"null",
            b"{\"version\":1,\"version\":1}",
            b"{}{}",
        ] {
            assert!(Trust::decode(bytes).is_err());
        }
        assert!(Trust::decode(&vec![b' '; 4097]).is_err());
        let mut old = config();
        old.as_object_mut().unwrap().remove("service_uid");
        old["version"] = json!(1);
        assert!(Trust::decode(&serde_json::to_vec(&old).unwrap()).is_err());
    }

    /// Decode reports capacity, syntax and pin failures in their established order.
    #[test]
    fn decode_preserves_capacity_parse_and_pin_error_precedence() {
        assert!(matches!(
            Trust::decode(&vec![b'{'; MAX_CONFIG_BYTES as usize + 1]),
            Err(Error::Capacity)
        ));
        assert!(matches!(Trust::decode(b"{"), Err(Error::Invalid)));
        let mut invalid_pin = config();
        invalid_pin["version"] = json!(1);
        assert!(matches!(
            Trust::decode(&serde_json::to_vec(&invalid_pin).unwrap()),
            Err(Error::Denied)
        ));
    }

    /// The approved service UID must agree with the production policy.
    #[test]
    fn approved_service_uid_must_match_production_policy() {
        let trust = Trust::decode(&serde_json::to_vec(&config()).unwrap()).unwrap();
        assert_eq!(trust.service_uid(), 501);
        let mut policy = crate::policy::Policy {
            version: 1,
            uid: 501,
            gid: 20,
            identity: trust.identity(),
            allow_shutdown: false,
            allow_hibernate: false,
            allow_exit: false,
            filesystem_roots: vec![],
            max_bytes: 1024,
            max_entries: 10,
            action_timeout_seconds: 5,
        };
        assert!(trust.verify_policy(&policy).is_ok());
        policy.uid = 502;
        assert!(trust.verify_policy(&policy).is_err());
        policy.uid = 501;
        policy.allow_exit = true;
        assert!(trust.verify_policy(&policy).is_err());
        policy.allow_exit = false;
        policy.identity = Identity::DevelopmentUser {
            acknowledge_same_user_trust: true,
        };
        assert!(trust.verify_policy(&policy).is_err());
    }

    /// Configuration metadata must identify a root-owned single-link regular file.
    #[test]
    fn config_metadata_require_root_owned_single_link_regular_file() {
        assert!(Trust::validate_metadata(true, 0, 0o600, 1, 128).is_ok());
        for metadata in [
            (false, 0, 0o600, 1, 128),
            (true, 501, 0o600, 1, 128),
            (true, 0, 0o622, 1, 128),
            (true, 0, 0o600, 2, 128),
            (true, 0, 0o600, 1, MAX_CONFIG_BYTES + 1),
        ] {
            assert!(
                Trust::validate_metadata(
                    metadata.0, metadata.1, metadata.2, metadata.3, metadata.4
                )
                .is_err(),
                "{metadata:?}"
            );
        }
    }

    /// Bounded configuration reads propagate errors from the underlying reader.
    #[test]
    fn bounded_config_reads_propagate_io_failures() {
        let input = serde_json::to_vec(&config()).unwrap();
        let bytes = Trust::read_config(&mut std::io::Cursor::new(&input)).unwrap();
        assert_eq!(bytes, input);

        let too_long = vec![b' '; MAX_CONFIG_BYTES as usize + 1];
        let bytes = Trust::read_config(&mut std::io::Cursor::new(too_long)).unwrap();
        assert_eq!(bytes.len(), MAX_CONFIG_BYTES as usize + 1);
        assert!(matches!(Trust::decode(&bytes), Err(Error::Capacity)));

        /// Simulate an input source that fails before yielding configuration bytes.
        struct FailedReader;
        impl Read for FailedReader {
            /// Propagate a synthetic I/O failure to the configuration loader.
            fn read(&mut self, _: &mut [u8]) -> std::io::Result<usize> {
                Err(std::io::ErrorKind::PermissionDenied.into())
            }
        }
        assert!(Trust::read_config(&mut FailedReader).is_err());
    }

    /// User-owned, read-only and symlink configurations are not trusted.
    #[test]
    fn user_owned_read_only_and_symlink_configs_are_not_trusted() {
        // A non-root owner never becomes trusted just by removing write permissions.
        // SAFETY: geteuid has no preconditions or side effects.
        assert_ne!(unsafe { libc::geteuid() }, 0, "Never run tests as root");
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let path = directory.path().join("trust.json");
        std::fs::write(&path, serde_json::to_vec(&config()).unwrap()).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o444)).unwrap();
        assert!(Trust::load_path(&path).is_err());
        let alias = directory.path().join("alias.json");
        symlink(&path, &alias).unwrap();
        assert!(Trust::load_path(&alias).is_err());
        assert!(Trust::load_path(directory.path()).is_err());
    }
}
