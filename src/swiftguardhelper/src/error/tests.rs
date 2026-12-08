use super::*;
use std::error::Error as _;

/// Stable error codes remain distinct, including non-retryable outcomes.
#[test]
fn terminal_error_codes_preserve_protocol_classifications() {
    let _: crate::Error = Error::Denied;
    let _: Error = crate::Error::Denied;
    let _: crate::Result<()> = Result::Err(Error::Denied);
    let _: Result<()> = crate::Result::Err(crate::Error::Denied);
    let _: crate::Error = io::Error::from(io::ErrorKind::Other).into();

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
        assert_eq!(error.phase(), None);
        if !matches!(error, Error::Io(_)) {
            assert_eq!(error.diagnostic(), "detail=none");
        }
        let contextual = error.context("fixture");
        assert_eq!(contextual.code(), code);
        assert_eq!(contextual.uncertain(), uncertain);
        assert_eq!(contextual.phase(), Some("fixture"));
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

/// Context preserves both mutation states through nested error wrappers.
#[test]
fn nested_context_preserves_io_and_json_mutation_status() {
    for uncertain in [false, true] {
        let io = Error::ContextIo {
            phase: "worker_read",
            source: io::Error::from_raw_os_error(libc::EACCES),
            uncertain,
        };
        let json = Error::ContextJson {
            phase: "worker_decode",
            source: serde_json::from_slice::<serde_json::Value>(b"{").unwrap_err(),
            uncertain,
        };
        for (error, phase, certain_code) in [
            (io, "worker_read", "io_error"),
            (json, "worker_decode", "invalid"),
        ] {
            let diagnostic = error.diagnostic();
            let error = error.context("inner").context("outer");
            assert_eq!(error.uncertain(), uncertain);
            assert_eq!(
                error.code(),
                if uncertain {
                    "unknown_do_not_retry"
                } else {
                    certain_code
                }
            );
            assert_eq!(error.phase(), Some(phase));
            assert_eq!(error.diagnostic(), diagnostic);
        }
    }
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
