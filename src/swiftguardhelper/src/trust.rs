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
        trust.validate_pins()?;
        Ok(trust)
    }

    /// Require the fixed production profile, paths and approved account.
    fn validate_pins(&self) -> Result<()> {
        if self.version != 2 {
            return Err(Error::Denied);
        }
        if self.service_uid < 501 {
            return Err(Error::Denied);
        }
        if self.app_profile != "certificate_pinned_v1" {
            return Err(Error::Denied);
        }
        if self.app_bundle.as_os_str() != Path::new(APP).as_os_str() {
            return Err(Error::Denied);
        }
        if self.helper_binary.as_os_str() != Path::new(HELPER).as_os_str() {
            return Err(Error::Denied);
        }
        Self::validate_cdhash(&self.app_cdhash)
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
        crate::identity::validate_running_helper(&self.helper_binary)?;
        crate::identity::validate_installation(&self.app_bundle, &self.app_cdhash)
    }

    /// Require production policy identity and UID to match the trusted pins.
    pub(crate) fn verify_policy(&self, policy: &Policy) -> Result<()> {
        policy.require_production()?;
        match &policy.identity {
            Identity::PinnedCode { cdhash, app_bundle } => {
                if cdhash != &self.app_cdhash
                    || app_bundle != &self.app_bundle
                    || policy.uid != self.service_uid
                {
                    return Err(Error::Denied);
                }
                Ok(())
            }
            Identity::DevelopmentUser { .. } => Err(Error::Denied),
        }
    }
}

#[cfg(test)]
mod tests;
