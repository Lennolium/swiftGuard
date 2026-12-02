//! Parse and validate helper identity, resource limits and allowed paths.

use crate::{Error, Result};
use serde::{Deserialize, Serialize};
use std::io::Read;
use std::path::{Component, Path, PathBuf};

/// Shared root-owned runtime directory.
pub const RUNTIME: &str = "/Library/Application Support/dev.lennolium.swiftguard/helper-run";
/// Persistent request journal directory.
pub const STATE: &str = "/Library/Application Support/dev.lennolium.swiftguard/helper-state";
/// Maximum permitted action duration.
pub const MAX_ACTION_SECONDS: u64 = 120;
/// Maximum aggregate logical bytes accepted by any filesystem operation.
pub const MAX_ACTION_BYTES: u64 = 1 << 30;
/// Maximum filesystem entries accepted by any operation.
pub const MAX_ACTION_ENTRIES: usize = 256;
/// Maximum number of top-level paths accepted by the wire protocol.
pub const MAX_SELECTED_PATHS: usize = 32;

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
/// Immutable runtime snapshot; simulation policies are test-only inputs.
pub struct Policy {
    /// Schema version.
    pub version: u32,
    /// Required unprivileged user ID.
    pub uid: u32,
    /// Required unprivileged group ID.
    pub gid: u32,
    /// Client authentication rule.
    pub identity: Identity,
    /// Whether shutdown is allowed.
    pub allow_shutdown: bool,
    /// Whether sleep is allowed.
    pub allow_hibernate: bool,
    /// Whether a client may stop the service.
    pub allow_exit: bool,
    /// Allowed filesystem subtrees.
    pub filesystem_roots: Vec<PathBuf>,
    /// Aggregate file byte limit.
    pub max_bytes: u64,
    /// Aggregate node limit.
    pub max_entries: usize,
    /// Maximum filesystem operation time.
    pub action_timeout_seconds: u64,
}

#[derive(Clone, Debug)]
/// An immutable snapshot that passed general validation.
///
/// Production deployment additionally requires [`Policy::require_production`].
pub struct ValidatedPolicy(Policy);

impl TryFrom<Policy> for ValidatedPolicy {
    type Error = Error;

    /// Validate the policy before creating an immutable snapshot.
    fn try_from(policy: Policy) -> Result<Self> {
        policy.validate()?;
        Ok(Self(policy))
    }
}

impl std::ops::Deref for ValidatedPolicy {
    type Target = Policy;

    /// Borrow the policy without allowing it to be mutated.
    fn deref(&self) -> &Policy {
        &self.0
    }
}

impl ValidatedPolicy {
    /// Borrows the validated snapshot without permitting mutation.
    pub fn as_policy(&self) -> &Policy {
        &self.0
    }
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(tag = "mode", rename_all = "snake_case", deny_unknown_fields)]
/// Client identity trust mode.
pub enum Identity {
    /// Trust the configured user only; unsuitable for production.
    DevelopmentUser {
        /// Explicit acknowledgment that same-user processes are trusted.
        acknowledge_same_user_trust: bool,
    },
    /// Require the signed code hash and immutable application bundle.
    PinnedCode {
        /// Forty hexadecimal digits identifying signed code.
        cdhash: String,
        /// Root-owned application bundle path.
        app_bundle: PathBuf,
    },
}

/// Tests whether a path is absolute and contains only normal components.
pub fn normal_absolute(path: &Path) -> bool {
    path.is_absolute()
        && path
            .components()
            .all(|c| matches!(c, Component::RootDir | Component::Normal(_)))
        && !path
            .as_os_str()
            .as_encoded_bytes()
            .windows(3)
            .any(|p| p == b"/./")
        && !path
            .as_os_str()
            .as_encoded_bytes()
            .windows(2)
            .any(|p| p == b"//")
        && !path.as_os_str().as_encoded_bytes().ends_with(b"/.")
}

impl Policy {
    /// Validates bounds, trust mode and filesystem scopes.
    ///
    /// # Errors
    /// Returns an error if any constraint is violated.
    pub fn validate(&self) -> Result<()> {
        self.validate_bounds()?;
        self.validate_identity()?;
        self.validate_roots()
    }

    /// Require the declared protocol, account and resource ceilings.
    fn validate_bounds(&self) -> Result<()> {
        if self.version != 1
            || self.uid == 0
            || self.gid == 0
            || self.max_entries == 0
            || self.max_entries > MAX_ACTION_ENTRIES
            || self.max_bytes == 0
            || self.max_bytes > MAX_ACTION_BYTES
            || !(5..=MAX_ACTION_SECONDS).contains(&self.action_timeout_seconds)
            || self.filesystem_roots.len() > 33
        {
            return Err(Error::Invalid);
        }
        Ok(())
    }

    /// Accept only acknowledged development trust or a well-formed code pin.
    fn validate_identity(&self) -> Result<()> {
        match &self.identity {
            Identity::DevelopmentUser {
                acknowledge_same_user_trust: true,
            } => {}
            Identity::PinnedCode { cdhash, app_bundle }
                if cdhash.len() == 40
                    && cdhash.bytes().all(|b| b.is_ascii_hexdigit())
                    && normal_absolute(app_bundle)
                    && app_bundle.extension().is_some_and(|ext| ext == "app") => {}
            _ => return Err(Error::Denied),
        }
        Ok(())
    }

    /// Reject unsafe, sensitive or overlapping filesystem roots.
    fn validate_roots(&self) -> Result<()> {
        for root in &self.filesystem_roots {
            let count = root.components().count();
            if !normal_absolute(root)
                || count < 3
                || [
                    "/System", "/Library", "/private", "/usr", "/bin", "/sbin", "/dev",
                ]
                .iter()
                .any(|p| root.starts_with(p))
                || self
                    .filesystem_roots
                    .iter()
                    .any(|other| other != root && root.starts_with(other))
            {
                return Err(Error::Denied);
            }
        }
        Ok(())
    }

    /// Applies additional production-only identity and lifecycle restrictions.
    ///
    /// # Errors
    /// Returns an error if the policy is invalid or unsuitable for production.
    pub fn require_production(&self) -> Result<()> {
        self.validate()?;
        if !matches!(self.identity, Identity::PinnedCode { .. }) || self.allow_exit {
            return Err(Error::Denied);
        }
        Ok(())
    }

    /// Checks lexical containment in an allowed root and excludes sensitive app/system areas.
    pub fn permits_path(&self, path: &Path) -> bool {
        normal_absolute(path)
            && !self.is_sensitive_path(path)
            && self
                .filesystem_roots
                .iter()
                .any(|root| path != root && path.starts_with(root))
    }

    /// Exclude application bundles and sensitive directories inside policy roots.
    fn is_sensitive_path(&self, path: &Path) -> bool {
        let system_roots = [
            "/System",
            "/Library",
            "/Applications",
            "/private",
            "/usr",
            "/bin",
            "/sbin",
            "/dev",
        ];
        if system_roots.iter().any(|root| path.starts_with(root)) {
            return true;
        }
        if path.components().any(|component| {
            Path::new(component.as_os_str())
                .extension()
                .is_some_and(|extension| extension.eq_ignore_ascii_case("app"))
        }) {
            return true;
        }
        let sensitive_directories = [
            "System",
            "Library",
            "Applications",
            "private",
            "usr",
            "bin",
            "sbin",
            "dev",
        ];
        self.filesystem_roots.iter().any(|root| {
            path.starts_with(root)
                && path.strip_prefix(root).is_ok_and(|relative| {
                    relative.components().any(|component| {
                        sensitive_directories.iter().any(|name| {
                            component
                                .as_os_str()
                                .to_string_lossy()
                                .eq_ignore_ascii_case(name)
                        })
                    })
                })
        })
    }

    /// Loads a bounded policy for the unprivileged simulation server only.
    ///
    /// # Errors
    /// Returns an error for inaccessible, malformed or invalid test input.
    pub fn load_simulation(path: &Path) -> Result<Self> {
        let mut file = std::fs::File::open(path)?;
        let metadata = file.metadata()?;
        if metadata.len() > 65_536 || !metadata.is_file() {
            return Err(Error::Denied);
        }
        let mut bytes = Vec::new();
        file.by_ref().take(65_537).read_to_end(&mut bytes)?;
        if bytes.len() > 65_536 {
            return Err(Error::Capacity);
        }
        let policy: Self = serde_json::from_slice(&bytes).map_err(|source| Error::ContextJson {
            phase: "policy_decode",
            source,
            uncertain: false,
        })?;
        policy.validate()?;
        Ok(policy)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Validate bounds before identity and scopes without relaxing any rejection.
    #[test]
    fn validation_phases_preserve_error_order_and_scope_rules() {
        let mut policy = test_policy();
        policy.identity = Identity::DevelopmentUser {
            acknowledge_same_user_trust: false,
        };
        policy.filesystem_roots = vec![PathBuf::from("/System")];
        policy.version = 0;
        assert!(matches!(policy.validate(), Err(Error::Invalid)));
        policy.version = 1;
        assert!(matches!(policy.validate(), Err(Error::Denied)));
        policy.identity = Identity::DevelopmentUser {
            acknowledge_same_user_trust: true,
        };
        assert!(matches!(policy.validate(), Err(Error::Denied)));
        for roots in [
            vec!["/Users/alice", "/Users/alice/Documents"],
            vec!["relative/root"],
            vec!["/Users/../alice"],
            vec!["/Library/selected"],
        ] {
            policy.filesystem_roots = roots.into_iter().map(PathBuf::from).collect();
            assert!(matches!(policy.validate(), Err(Error::Denied)));
        }
        policy.filesystem_roots = vec![PathBuf::from("/Users/alice")];
        policy.identity = Identity::PinnedCode {
            cdhash: "a".repeat(40),
            app_bundle: PathBuf::from("/Applications/swiftGuard.app"),
        };
        policy.validate().unwrap();
        policy.identity = Identity::PinnedCode {
            cdhash: "invalid".into(),
            app_bundle: PathBuf::from("/Applications/swiftGuard.app"),
        };
        assert!(matches!(policy.validate(), Err(Error::Denied)));
    }

    /// Load a development fixture with a representative user-home scope.
    fn test_policy() -> Policy {
        let mut policy: Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        policy.filesystem_roots = vec![PathBuf::from("/Users/alice")];
        policy
    }

    /// Configured byte, entry and time budgets cannot exceed fixed ceilings.
    #[test]
    fn policy_bounds_cannot_exceed_fixed_runtime_ceilings() {
        let policy = test_policy();
        assert!(policy.validate().is_ok());

        let mut excessive_bytes = policy.clone();
        excessive_bytes.max_bytes = MAX_ACTION_BYTES + 1;
        assert!(excessive_bytes.validate().is_err());

        let mut excessive_entries = policy.clone();
        excessive_entries.max_entries = MAX_ACTION_ENTRIES + 1;
        assert!(excessive_entries.validate().is_err());

        let mut excessive_timeout = policy.clone();
        excessive_timeout.action_timeout_seconds = MAX_ACTION_SECONDS + 1;
        assert!(excessive_timeout.validate().is_err());
    }
}
