use super::VERSION;
use crate::policy::MAX_SELECTED_PATHS;
use crate::{Error, Result};
use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
/// A client request; call [`Request::validate`] before dispatch.
pub struct Request {
    /// Wire version.
    pub protocol: u32,
    /// Lowercase 128-bit hexadecimal request identifier.
    pub id: String,
    /// Requested operation.
    pub command: Command,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(tag = "name", deny_unknown_fields)]
/// Commands supported by the helper.
pub enum Command {
    /// Probe one fixed privacy-protected directory without reading contents.
    #[serde(rename = "PRIVACY_ACCESS")]
    PrivacyAccess {},
    /// Authenticate this connection.
    #[serde(rename = "LOGIN")]
    Login {
        /// Restrict this connection to bounded, read-only health polling.
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        health_only: bool,
    },
    /// Close the connection.
    #[serde(rename = "LOGOUT")]
    Logout {},
    /// Stop the service when policy permits.
    #[serde(rename = "EXIT")]
    Exit {},
    /// Query readiness and capabilities.
    #[serde(rename = "STATUS")]
    Status {},
    /// Query the helper version.
    #[serde(rename = "VERSION")]
    Version {},
    /// Query supported commands.
    #[serde(rename = "HELP")]
    Help {},
    /// Submit shutdown.
    #[serde(rename = "SHUTDOWN")]
    Shutdown {},
    /// Submit sleep.
    #[serde(rename = "HIBERNATE")]
    Hibernate {},
    /// Overwrite and remove selected paths.
    #[serde(rename = "SHRED")]
    Shred {
        /// Absolute target paths.
        paths: Vec<String>,
        /// Permit constrained termination of verified file holders.
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        force: bool,
    },
    /// Check selection permissions without deleting.
    #[serde(rename = "PERMISSIONS")]
    Permissions {
        /// Absolute target paths.
        paths: Vec<String>,
    },
}

impl Command {
    /// Returns the stable wire command name.
    pub fn name(&self) -> &'static str {
        match self {
            Self::Login { .. } => "LOGIN",
            Self::Logout {} => "LOGOUT",
            Self::Exit {} => "EXIT",
            Self::Status {} => "STATUS",
            Self::Version {} => "VERSION",
            Self::Help {} => "HELP",
            Self::Shutdown {} => "SHUTDOWN",
            Self::Hibernate {} => "HIBERNATE",
            Self::Shred { .. } => "SHRED",
            Self::Permissions { .. } => "PERMISSIONS",
            Self::PrivacyAccess {} => "PRIVACY_ACCESS",
        }
    }

    /// Whether losing the reply may leave a privileged request unresolved.
    pub fn mutates(&self) -> bool {
        matches!(
            self,
            Self::Shutdown {}
                | Self::Hibernate {}
                | Self::Shred { .. }
                | Self::Permissions { .. }
                | Self::PrivacyAccess {}
                | Self::Exit {}
        )
    }

    /// Whether dispatch requires a durable, cross-restart ID reservation.
    pub fn requires_journal(&self) -> bool {
        matches!(
            self,
            Self::Shutdown {} | Self::Hibernate {} | Self::Shred { .. } | Self::Exit {}
        )
    }
}

impl Request {
    /// Checks the protocol version, ID and bounded request fields.
    ///
    /// # Errors
    /// Returns an error when the request is malformed.
    pub fn validate(&self) -> Result<()> {
        if self.protocol != VERSION
            || self.id.len() != 32
            || !self
                .id
                .bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        {
            return Err(Error::Invalid);
        }
        if let Command::Shred { paths, .. } | Command::Permissions { paths } = &self.command
            && (paths.is_empty()
                || paths.len() > MAX_SELECTED_PATHS
                || paths.iter().any(|p| p.len() > 4096 || p.contains('\0')))
        {
            return Err(Error::Invalid);
        }
        Ok(())
    }
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
/// Response to one request.
pub struct Response {
    /// Wire version.
    pub protocol: u32,
    /// Original request ID.
    pub id: String,
    /// Original command name.
    pub command: String,
    /// Execution outcome.
    pub outcome: Outcome,
    /// Sanitized protocol status code.
    pub code: String,
    /// Command-specific JSON payload.
    pub data: serde_json::Value,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
/// Status of a request; unknown outcomes must not be retried.
pub enum Outcome {
    /// Operation completed.
    Completed,
    /// Operation was submitted but not confirmed complete.
    Submitted,
    /// Simulation deliberately skipped execution.
    Simulated,
    /// Operation was rejected or failed before an uncertain mutation.
    Failed,
    /// The operation may have partially executed.
    Unknown,
}

impl Response {
    /// Constructs a response preserving request identity.
    pub fn new(request: &Request, outcome: Outcome, code: &str, data: serde_json::Value) -> Self {
        Self {
            protocol: VERSION,
            id: request.id.clone(),
            command: request.command.name().to_owned(),
            outcome,
            code: code.to_owned(),
            data,
        }
    }
}
