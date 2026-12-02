//! Policy-restricted macOS helper and its local protocol.
#![deny(unsafe_op_in_unsafe_fn)]
#![deny(missing_docs)]

/// Privilege-separated action execution.
pub mod actions;
/// Descriptor-relative filesystem verification and operations.
pub mod filesystem;
mod holders;
/// Kernel peer and production code-signing verification.
pub mod identity;
/// Persistent at-most-once request journal.
pub mod journal;
/// Sanitized service logging.
pub mod logging;
/// Configuration parsing and validation.
pub mod policy;
/// Framed local protocol.
pub mod protocol;
/// Service lifecycle and deployment modes.
pub mod server;
/// Active-console identity and fixed runtime scope.
pub mod session;
mod signing;
mod trust;

use std::io;

/// Read a NUL-terminated native string without searching beyond its buffer.
pub(crate) fn bounded_c_string(bytes: &[u8]) -> Result<&std::ffi::CStr> {
    std::ffi::CStr::from_bytes_until_nul(bytes).map_err(|_| Error::Denied)
}

#[derive(Debug, thiserror::Error)]
/// Internal failures with sanitized protocol classifications.
pub enum Error {
    /// A fixed diagnostic phase around an existing failure.
    #[error("{phase}: {source}")]
    Context {
        /// Fixed operation phase, never client input.
        phase: &'static str,
        /// Original failure with its protocol classification preserved.
        #[source]
        source: Box<Error>,
    },
    /// An I/O operation failed.
    #[error("I/O operation failed")]
    Io(#[from] io::Error),
    /// An I/O failure with a non-sensitive phase and mutation status.
    #[error("{phase}: I/O operation failed")]
    ContextIo {
        /// Fixed operation phase, never a path or client input.
        phase: &'static str,
        /// Original I/O failure, retained for local diagnostics.
        #[source]
        source: io::Error,
        /// Whether an operation may already have mutated state.
        uncertain: bool,
    },
    /// A JSON failure with a non-sensitive phase and mutation status.
    #[error("{phase}: JSON operation failed")]
    ContextJson {
        /// Fixed operation phase, never a path or client input.
        phase: &'static str,
        /// Original JSON parsing or serialization failure.
        #[source]
        source: serde_json::Error,
        /// Whether an operation may already have mutated state.
        uncertain: bool,
    },
    /// A supervised child exited unsuccessfully after it may have acted.
    #[error("{phase}: child exited unsuccessfully")]
    WorkerExit {
        /// Fixed operation phase.
        phase: &'static str,
        /// Process exit code when available.
        status: Option<i32>,
    },
    /// A supervised operation exhausted its deadline after it may have acted.
    #[error("{phase}: execution deadline exceeded")]
    Deadline {
        /// Fixed operation phase.
        phase: &'static str,
    },
    /// Service shutdown interrupted an operation that may already have acted.
    #[error("{phase}: execution cancelled")]
    Cancelled {
        /// Fixed operation phase.
        phase: &'static str,
    },
    /// Invalid request or configuration.
    #[error("invalid request or configuration")]
    Invalid,
    /// Authorization or security check failed.
    #[error("operation denied")]
    Denied,
    /// The request ID has already been reserved.
    #[error("request ID has already been used; do not retry")]
    Replay,
    /// A bounded resource is exhausted.
    #[error("resource limit reached")]
    Capacity,
    /// Selected logical bytes exceed the operation budget.
    #[error("selection exceeds byte limit")]
    SizeLimit,
    /// Selected files and directories exceed the node budget.
    #[error("selection exceeds entry limit")]
    EntryLimit,
    /// A selected tree exceeds the permitted nesting depth.
    #[error("selection exceeds depth limit")]
    DepthLimit,
    /// A nonblocking lock is held.
    #[error("operation busy")]
    Busy,
    /// A file lock prevented a non-destructive permission check.
    #[error("selected file is busy")]
    FileBusy,
    /// A non-destructive permission check exhausted its deadline.
    #[error("permission check timed out")]
    PermissionsTimeout,
    /// The operation may have partially executed and must not be retried.
    #[error("outcome unknown; do not retry")]
    Unknown,
}

impl Error {
    /// Adds a fixed local diagnostic phase without changing the wire classification.
    pub fn context(self, phase: &'static str) -> Self {
        Self::Context {
            phase,
            source: Box::new(self),
        }
    }

    /// Returns the stable, sanitized wire code.
    pub fn code(&self) -> &'static str {
        match self {
            Self::Context { source, .. } => source.code(),
            Self::Io(_) => "io_error",
            Self::ContextIo {
                uncertain: true, ..
            }
            | Self::ContextJson {
                uncertain: true, ..
            } => "unknown_do_not_retry",
            Self::ContextIo { .. } => "io_error",
            Self::ContextJson { .. } => "invalid",
            Self::Invalid => "invalid",
            Self::Denied => "denied",
            Self::Replay => "duplicate_do_not_retry",
            Self::Capacity => "capacity",
            Self::SizeLimit => "size_limit",
            Self::EntryLimit => "entry_limit",
            Self::DepthLimit => "depth_limit",
            Self::Busy => "busy",
            Self::FileBusy => "file_busy",
            Self::PermissionsTimeout => "timeout",
            Self::Unknown
            | Self::WorkerExit { .. }
            | Self::Deadline { .. }
            | Self::Cancelled { .. } => "unknown_do_not_retry",
        }
    }

    /// Whether a response must communicate an unknown outcome.
    pub fn uncertain(&self) -> bool {
        if let Self::Context { source, .. } = self {
            return source.uncertain();
        }
        matches!(
            self,
            Self::Unknown
                | Self::Replay
                | Self::WorkerExit { .. }
                | Self::Deadline { .. }
                | Self::Cancelled { .. }
                | Self::ContextIo {
                    uncertain: true,
                    ..
                }
                | Self::ContextJson {
                    uncertain: true,
                    ..
                }
        )
    }

    /// Returns a fixed, non-sensitive diagnostic phase when available.
    pub fn phase(&self) -> Option<&'static str> {
        match self {
            Self::Context { phase, source } => source.phase().or(Some(phase)),
            Self::ContextIo { phase, .. }
            | Self::ContextJson { phase, .. }
            | Self::WorkerExit { phase, .. }
            | Self::Deadline { phase }
            | Self::Cancelled { phase } => Some(phase),
            _ => None,
        }
    }

    /// Returns only non-sensitive error categories for operational diagnostics.
    pub fn diagnostic(&self) -> String {
        match self {
            Self::Context { source, .. } => source.diagnostic(),
            Self::Io(source) | Self::ContextIo { source, .. } => format!(
                "io_kind={:?} errno={}",
                source.kind(),
                source.raw_os_error().unwrap_or(0)
            ),
            Self::ContextJson { source, .. } => {
                format!("json_category={:?}", source.classify())
            }
            Self::WorkerExit { status, .. } => format!(
                "exit_status={}",
                status.map_or_else(|| "signal".to_owned(), |value| value.to_string())
            ),
            _ => "detail=none".to_owned(),
        }
    }
}

/// Result using the helper's internal error classification.
pub type Result<T> = std::result::Result<T, Error>;

#[cfg(test)]
mod tests {
    use super::*;

    /// Bounded native strings accept arbitrary bytes but require a terminator.
    #[test]
    fn bounded_c_string_requires_a_terminator_within_the_buffer() {
        assert_eq!(
            bounded_c_string(b"hello\0ignored").unwrap().to_bytes(),
            b"hello"
        );
        assert_eq!(bounded_c_string(b"\xff\0").unwrap().to_bytes(), b"\xff");
        assert_eq!(bounded_c_string(b"\0").unwrap().to_bytes(), b"");
        assert!(bounded_c_string(b"unterminated").is_err());
        assert!(bounded_c_string(b"").is_err());
    }
    use std::error::Error as _;

    /// Stable error codes remain distinct, including non-retryable outcomes.
    #[test]
    fn terminal_error_codes_preserve_protocol_classifications() {
        for (error, code, uncertain) in [
            (Error::Invalid, "invalid", false),
            (Error::Denied, "denied", false),
            (Error::Replay, "duplicate_do_not_retry", true),
            (Error::Capacity, "capacity", false),
            (Error::SizeLimit, "size_limit", false),
            (Error::EntryLimit, "entry_limit", false),
            (Error::DepthLimit, "depth_limit", false),
            (Error::Busy, "busy", false),
            (Error::FileBusy, "file_busy", false),
            (Error::PermissionsTimeout, "timeout", false),
            (Error::Unknown, "unknown_do_not_retry", true),
            (
                Error::Io(io::Error::from(io::ErrorKind::Other)),
                "io_error",
                false,
            ),
        ] {
            assert_eq!(error.code(), code);
            assert_eq!(error.uncertain(), uncertain);
            let contextual = error.context("fixture");
            assert_eq!(contextual.code(), code);
            assert_eq!(contextual.uncertain(), uncertain);
        }
    }

    /// Diagnostic context retains both failure classification and underlying cause.
    #[test]
    fn diagnostic_context_preserves_failure_classification_and_cause() {
        let error = Error::Denied.context("peer_runtime_flags");
        assert_eq!(error.code(), "denied");
        assert_eq!(error.phase(), Some("peer_runtime_flags"));
        assert_eq!(error.diagnostic(), "detail=none");
        assert!(!error.uncertain());
        assert!(error.source().is_some());
        let error = Error::Unknown.context("request_signing");
        assert_eq!(error.code(), "unknown_do_not_retry");
        assert!(error.uncertain());
        let error = Error::ContextIo {
            phase: "specific_operation",
            source: io::Error::from_raw_os_error(libc::EACCES),
            uncertain: false,
        }
        .context("peer_installation");
        assert_eq!(error.phase(), Some("specific_operation"));
        assert_eq!(error.code(), "io_error");
        assert!(error.diagnostic().contains("errno=13"));
    }

    /// Contextual errors retain causes without exposing sensitive details.
    #[test]
    fn contextual_errors_preserve_causes_without_exposing_sensitive_details() {
        let error = Error::ContextIo {
            phase: "worker_report_read",
            source: io::Error::new(io::ErrorKind::PermissionDenied, "/sensitive/path"),
            uncertain: true,
        };
        assert_eq!(error.code(), "unknown_do_not_retry");
        assert!(error.uncertain());
        assert!(error.source().is_some());
        assert!(!error.to_string().contains("/sensitive/path"));
        assert!(!error.diagnostic().contains("/sensitive/path"));
        assert_eq!(error.phase(), Some("worker_report_read"));
    }

    /// JSON errors preserve their source and pre-mutation certainty.
    #[test]
    fn json_errors_keep_source_and_pre_mutation_classification() {
        let source = serde_json::from_slice::<serde_json::Value>(b"{").unwrap_err();
        let error = Error::ContextJson {
            phase: "worker_decode",
            source,
            uncertain: false,
        };
        assert!(error.source().is_some());
        assert_eq!(error.code(), "invalid");
        assert!(!error.uncertain());
    }

    /// Uncertain worker failures retain sanitized diagnostic information.
    #[test]
    fn uncertain_worker_failures_preserve_sanitized_diagnostics() {
        for (error, expected) in [
            (
                Error::WorkerExit {
                    phase: "worker_wait",
                    status: Some(23),
                },
                "exit_status=23",
            ),
            (
                Error::WorkerExit {
                    phase: "worker_wait",
                    status: None,
                },
                "exit_status=signal",
            ),
            (
                Error::Deadline {
                    phase: "worker_wait",
                },
                "detail=none",
            ),
            (
                Error::Cancelled {
                    phase: "worker_wait",
                },
                "detail=none",
            ),
        ] {
            assert!(error.uncertain());
            assert_eq!(error.code(), "unknown_do_not_retry");
            assert_eq!(error.phase(), Some("worker_wait"));
            assert_eq!(error.diagnostic(), expected);
            assert!(!error.to_string().is_empty());
        }
        let error = Error::ContextJson {
            phase: "worker_decode",
            source: serde_json::from_slice::<serde_json::Value>(b"{").unwrap_err(),
            uncertain: true,
        };
        assert_eq!(error.code(), "unknown_do_not_retry");
        assert!(error.uncertain());
        assert!(error.diagnostic().starts_with("json_category="));
    }
}
