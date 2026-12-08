use super::*;

/// Permission reports retain distinct sanitized failure categories.
#[test]
fn permissions_report_preserves_safe_failure_categories() {
    for (error, expected) in [
        (Error::SizeLimit, "size_limit"),
        (Error::EntryLimit, "entry_limit"),
        (Error::DepthLimit, "depth_limit"),
        (Error::Busy, "file_busy"),
        (
            Error::Deadline {
                phase: "filesystem_preflight",
            },
            "timeout",
        ),
        (Error::Denied, "denied"),
        (Error::Capacity, "capacity"),
        (Error::Invalid, "invalid"),
        (
            Error::ContextJson {
                phase: "test",
                source: serde_json::from_slice::<()>(b"{").unwrap_err(),
                uncertain: false,
            },
            "invalid",
        ),
        (
            Error::Io(std::io::Error::from(std::io::ErrorKind::PermissionDenied)),
            "denied",
        ),
        (
            Error::ContextIo {
                phase: "test",
                source: std::io::Error::from(std::io::ErrorKind::PermissionDenied),
                uncertain: true,
            },
            "denied",
        ),
        (
            Error::Io(std::io::Error::from(std::io::ErrorKind::NotFound)),
            "io_error",
        ),
        (
            Error::ContextIo {
                phase: "test",
                source: std::io::Error::from(std::io::ErrorKind::NotFound),
                uncertain: false,
            },
            "io_error",
        ),
        (Error::Unknown, "denied"),
    ] {
        let report = PermissionReport::from_result(Err(error));
        let wire = serde_json::to_vec(&report).unwrap();
        let decoded: PermissionReport = serde_json::from_slice(&wire).unwrap();
        let failure = decoded.into_result().err().unwrap();
        assert_eq!(failure.code(), expected);
        assert!(!failure.uncertain());
    }
    assert!(matches!(
        PermissionReport::from_result(Ok(())).into_result(),
        Ok(ActionResult::Completed)
    ));
    assert!(serde_json::from_slice::<PermissionReport>(b"null").is_err());
    assert!(serde_json::from_slice::<PermissionReport>(b"\"success\"").is_err());
    assert!(matches!(
        PermissionReport::IoError.into_result(),
        Err(Error::ContextIo {
            phase: "permissions_probe",
            uncertain: false,
            ..
        })
    ));
}

/// Worker response decoders validate each permitted sanitized report shape.
#[test]
fn worker_result_decoders_validate_each_sanitized_report() {
    for state in ["accessible", "denied", "unavailable"] {
        assert!(matches!(
            decode_worker_result(
                &Command::PrivacyAccess {},
                &serde_json::to_vec(state).unwrap()
            ),
            Ok(ActionResult::Privacy(actual)) if actual == state
        ));
    }
    assert!(matches!(
        decode_worker_result(&Command::PrivacyAccess {}, b"\"unknown\""),
        Err(Error::Invalid)
    ));
    assert!(matches!(
        decode_worker_result(&Command::PrivacyAccess {}, b"{"),
        Err(Error::ContextJson {
            phase: "privacy_report_decode",
            uncertain: false,
            ..
        })
    ));

    assert!(matches!(
        decode_worker_result(&Command::Permissions { paths: Vec::new() }, b"\"ok\""),
        Ok(ActionResult::Completed)
    ));
    assert!(matches!(
        decode_worker_result(
            &Command::Permissions { paths: Vec::new() },
            b"\"file_busy\""
        ),
        Err(Error::FileBusy)
    ));
    assert!(matches!(
        decode_worker_result(&Command::Permissions { paths: Vec::new() }, b"{"),
        Err(Error::ContextJson {
            phase: "permissions_report_decode",
            uncertain: false,
            ..
        })
    ));

    let shred = Command::Shred {
        paths: vec!["first".into(), "second".into()],
        force: false,
    };
    let valid = br#"{"completed_indices":[0],"failed_indices":[1],"failure_reasons":["busy"]}"#;
    assert!(matches!(
        decode_worker_result(&shred, valid),
        Ok(ActionResult::Shred(report))
            if report.completed_indices == [0]
                && report.failed_indices == [1]
                && report.failure_reasons == ["busy"]
    ));
    for invalid in [
        br#"{"completed_indices":[2],"failed_indices":[0]}"#.as_slice(),
        br#"{"completed_indices":[0,0],"failed_indices":[1]}"#.as_slice(),
        br#"{"completed_indices":[0],"failed_indices":[]}"#.as_slice(),
    ] {
        assert!(matches!(
            decode_worker_result(&shred, invalid),
            Err(Error::Unknown)
        ));
    }
    assert!(matches!(
        decode_worker_result(&shred, b"{"),
        Err(Error::ContextJson {
            phase: "worker_report_decode",
            uncertain: true,
            ..
        })
    ));
}

/// Report write errors retain their phase and whether side effects are uncertain.
#[test]
fn worker_report_write_failures_keep_their_phase_and_certainty() {
    /// Simulate a report destination that fails on every write.
    struct BrokenPipe;
    impl Write for BrokenPipe {
        /// Reject every report write with a broken-pipe error.
        fn write(&mut self, _: &[u8]) -> std::io::Result<usize> {
            Err(std::io::Error::from(std::io::ErrorKind::BrokenPipe))
        }

        /// Flush has no buffered data to process.
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }

    let directory = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
    let policy = test_policy_at(directory.path());
    let work = Work {
        policy: policy.clone(),
        command: Command::PrivacyAccess {},
        client_pid: 1,
        scope: None,
    };
    assert!(matches!(
        run_worker_with(
            policy.uid,
            policy.gid,
            serde_json::to_vec(&work).unwrap().as_slice(),
            BrokenPipe
        ),
        Err(Error::ContextJson {
            phase: "privacy_report_encode",
            uncertain: false,
            ..
        })
    ));
}

/// Worker reports remain bounded and are decoded only after successful reads.
#[test]
fn worker_reports_are_bounded_and_decode_only_after_successful_reads() {
    let mut valid = child(
        "/usr/bin/printf",
        &["fixture report"],
        Stdio::null(),
        Stdio::piped(),
    );
    valid.wait().unwrap();
    assert_eq!(
        read_worker_report(&mut valid, false).unwrap(),
        b"fixture report"
    );

    let mut missing = child("/usr/bin/true", &[], Stdio::null(), Stdio::null());
    missing.wait().unwrap();
    assert!(matches!(
        read_worker_report(&mut missing, false),
        Err(Error::Invalid)
    ));
    assert!(matches!(
        read_worker_report(&mut missing, true),
        Err(Error::Unknown)
    ));

    let mut large = child(
        "/usr/bin/head",
        &["-c", "4097", "/dev/zero"],
        Stdio::null(),
        Stdio::piped(),
    );
    large.wait().unwrap();
    assert!(matches!(
        read_worker_report(&mut large, false),
        Err(Error::Invalid)
    ));
    let mut uncertain = child(
        "/usr/bin/head",
        &["-c", "4097", "/dev/zero"],
        Stdio::null(),
        Stdio::piped(),
    );
    uncertain.wait().unwrap();
    assert!(matches!(
        read_worker_report(&mut uncertain, true),
        Err(Error::Unknown)
    ));
}
