use super::*;

/// Worker execution stops for service shutdown, cancellation and expiration.
#[test]
fn execution_checks_reject_stop_cancellation_and_expiry() {
    let future = Instant::now() + Duration::from_secs(30);
    assert!(check_execution(future, &AtomicBool::new(false), None, "test").is_ok());
    assert!(matches!(
        check_execution(future, &AtomicBool::new(true), None, "stopped"),
        Err(Error::Cancelled { phase: "stopped" })
    ));
    let cancelled = AtomicBool::new(true);
    assert!(matches!(
        check_execution(
            future,
            &AtomicBool::new(false),
            Some(&cancelled),
            "cancelled"
        ),
        Err(Error::Cancelled { phase: "cancelled" })
    ));
    assert!(matches!(
        check_execution(Instant::now(), &AtomicBool::new(false), None, "expired"),
        Err(Error::Deadline { phase: "expired" })
    ));
}

/// Filesystem workers receive the full action budget defined by policy.
#[test]
fn filesystem_worker_deadline_uses_entire_policy_budget() {
    let mut policy: Policy = serde_json::from_str(include_str!(
        "../../tests/fixtures/development-policy.test.json"
    ))
    .unwrap();
    let start = Instant::now();
    for seconds in [5, 20, 21, 120] {
        policy.action_timeout_seconds = seconds;
        let validated = ValidatedPolicy::try_from(policy.clone()).unwrap();
        assert_eq!(
            worker_deadline(start, &validated).duration_since(start),
            Duration::from_secs(seconds)
        );
    }
}

/// Privacy probes have a shorter bound than filesystem operations.
#[test]
fn privacy_worker_deadline_is_shorter_than_filesystem_policy_deadline() {
    let policy: Policy = serde_json::from_str(include_str!(
        "../../tests/fixtures/development-policy.test.json"
    ))
    .unwrap();
    let validated = ValidatedPolicy::try_from(policy).unwrap();
    let start = Instant::now();
    assert_eq!(
        deadline_for_worker(start, &validated, &Command::PrivacyAccess {}).duration_since(start),
        Duration::from_secs(10)
    );
    assert_eq!(
        deadline_for_worker(
            start,
            &validated,
            &Command::Permissions { paths: Vec::new() }
        )
        .duration_since(start),
        Duration::from_secs(validated.action_timeout_seconds)
    );
}

/// A cancelled preflight does not create a worker process.
#[test]
fn cancelled_preflight_never_starts_a_worker() {
    let result = check_execution(
        Instant::now() + Duration::from_secs(30),
        &AtomicBool::new(false),
        Some(&AtomicBool::new(true)),
        "filesystem_worker_start",
    );
    assert!(matches!(
        result,
        Err(Error::Cancelled {
            phase: "filesystem_worker_start"
        })
    ));
}

/// Cancellation is checked before power commands or worker side effects.
#[test]
fn action_dispatch_cancels_before_power_or_worker_side_effects() {
    let mut policy: Policy = serde_json::from_str(include_str!(
        "../../tests/fixtures/development-policy.test.json"
    ))
    .unwrap();
    policy.allow_shutdown = true;
    policy.allow_hibernate = true;
    let validated = ValidatedPolicy::try_from(policy).unwrap();
    let stop = AtomicBool::new(true);
    for command in [
        Command::Shutdown {},
        Command::Hibernate {},
        Command::Shred {
            paths: vec!["/Users/alice/fixture".into()],
            force: false,
        },
    ] {
        let result = execute(&validated, &command, &stop, 1, None, None);
        assert!(matches!(
            result,
            Err(Error::Cancelled {
                phase: "system_command_start" | "filesystem_worker_start"
            })
        ));
    }
    for command in [
        Command::Permissions {
            paths: vec!["/Users/alice/fixture".into()],
        },
        Command::PrivacyAccess {},
    ] {
        assert!(matches!(
            execute(&validated, &command, &stop, 1, None, None),
            Err(Error::Busy)
        ));
    }

    for command in [
        Command::Login { health_only: false },
        Command::Status {},
        Command::Exit {},
        Command::Logout {},
        Command::Version {},
        Command::Help {},
    ] {
        assert!(matches!(
            execute(&validated, &command, &AtomicBool::new(false), 1, None, None),
            Err(Error::Denied)
        ));
    }
}
