use super::*;

/// Worker command configuration strips ambient variables before any spawn.
#[test]
fn worker_command_has_only_fixed_arguments_and_clean_environment() {
    let policy: Policy = serde_json::from_str(include_str!(
        "../../tests/fixtures/development-policy.test.json"
    ))
    .unwrap();
    let policy = ValidatedPolicy::try_from(policy).unwrap();
    let (input, _peer) = UnixStream::pair().unwrap();
    let process = worker_process(
        std::path::Path::new("/fixture/worker"),
        input,
        &policy,
        WorkerCredentials::Drop,
    );
    assert_eq!(process.get_program(), "/fixture/worker");
    assert_eq!(
        process.get_args().collect::<Vec<_>>(),
        [std::ffi::OsStr::new("--filesystem-worker")]
    );
    assert_eq!(process.get_current_dir(), Some(std::path::Path::new("/")));
    assert_eq!(process.get_envs().count(), 0);
}

/// Supervision invokes the injected inert worker and validates its reports.
#[test]
fn worker_runs_only_the_injected_inert_process_and_validates_its_reports() {
    let policy: Policy = serde_json::from_str(include_str!(
        "../../tests/fixtures/development-policy.test.json"
    ))
    .unwrap();
    let validated = ValidatedPolicy::try_from(policy).unwrap();
    let stop = AtomicBool::new(false);
    let (directory, executable) = inert_worker("printf '%s' '\"ok\"'\n");
    let permission = worker_with_executable(
        &validated,
        &Command::Permissions {
            paths: vec!["/Users/alice/fixture".into()],
        },
        &stop,
        1,
        None,
        None,
        WorkerProcess {
            executable: Some(&executable),
            credentials: WorkerCredentials::Keep,
        },
    );
    assert!(matches!(permission, Ok(ActionResult::Completed)));
    drop(directory);

    let (directory, executable) = inert_worker("printf '%s' '\"accessible\"'\n");
    let privacy = worker_with_executable(
        &validated,
        &Command::PrivacyAccess {},
        &stop,
        1,
        None,
        None,
        WorkerProcess {
            executable: Some(&executable),
            credentials: WorkerCredentials::Keep,
        },
    );
    assert!(matches!(
        privacy,
        Ok(ActionResult::Privacy(state)) if state == "accessible"
    ));
    drop(directory);

    let (directory, executable) =
        inert_worker("printf '%s' '{\"completed_indices\":[0],\"failed_indices\":[]}'\n");
    let shred = worker_with_executable(
        &validated,
        &Command::Shred {
            paths: vec!["/Users/alice/fixture".into()],
            force: false,
        },
        &stop,
        1,
        None,
        None,
        WorkerProcess {
            executable: Some(&executable),
            credentials: WorkerCredentials::Keep,
        },
    );
    assert!(matches!(
        shred,
        Ok(ActionResult::Shred(report)) if report.completed_indices == [0]
    ));
    drop(directory);

    let (directory, executable) = inert_worker("exit 7\n");
    assert!(matches!(
        worker_with_executable(
            &validated,
            &Command::Permissions {
                paths: vec!["/Users/alice/fixture".into()],
            },
            &stop,
            1,
            None,
            None,
            WorkerProcess {
                executable: Some(&executable),
                credentials: WorkerCredentials::Keep,
            },
        ),
        Err(Error::WorkerExit {
            phase: "filesystem_worker",
            status: Some(7)
        })
    ));
    drop(directory);
}
