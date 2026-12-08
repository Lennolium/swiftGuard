use super::*;

/// A same-user socket is insufficient to authenticate a worker channel.
#[test]
fn worker_rejects_a_same_user_socket() {
    let (input, _peer) = UnixStream::pair().unwrap();
    assert!(matches!(authorize_worker(&input), Err(Error::Denied)));
}

/// Malformed worker inputs fail before touching the filesystem.
#[test]
fn worker_input_validation_fails_closed_before_filesystem_operations() {
    let policy: Policy = serde_json::from_str(include_str!(
        "../../tests/fixtures/development-policy.test.json"
    ))
    .unwrap();
    let valid_work = |command| Work {
        policy: policy.clone(),
        command,
        client_pid: 1,
        scope: None,
    };
    assert!(matches!(
        run_worker_with(0, policy.gid, b"{}".as_slice(), Vec::new()),
        Err(Error::Denied)
    ));
    assert!(matches!(
        run_worker_with(policy.uid, policy.gid, b"{".as_slice(), Vec::new()),
        Err(Error::ContextJson {
            phase: "worker_decode",
            ..
        })
    ));
    assert!(matches!(
        run_worker_with(
            policy.uid,
            policy.gid,
            vec![0; MAX_FRAME + 1].as_slice(),
            Vec::new()
        ),
        Err(Error::Capacity)
    ));

    let wrong_identity = Work {
        policy: policy.clone(),
        command: Command::PrivacyAccess {},
        client_pid: 1,
        scope: None,
    };
    assert!(matches!(
        run_worker_with(
            policy.uid + 1,
            policy.gid,
            serde_json::to_vec(&wrong_identity).unwrap().as_slice(),
            Vec::new()
        ),
        Err(Error::Denied)
    ));

    for command in [
        Command::Logout {},
        Command::Shred {
            paths: Vec::new(),
            force: false,
        },
        Command::Permissions { paths: Vec::new() },
        Command::Shred {
            paths: vec!["/Users/alice/file".into(); MAX_SELECTED_PATHS + 1],
            force: false,
        },
        Command::Permissions {
            paths: vec!["/Users/alice/file".into(); MAX_SELECTED_PATHS + 1],
        },
    ] {
        let work = valid_work(command);
        assert!(matches!(
            run_worker_with(
                policy.uid,
                policy.gid,
                serde_json::to_vec(&work).unwrap().as_slice(),
                Vec::new()
            ),
            Err(Error::Invalid | Error::Denied)
        ));
    }
}

/// Oversized worker input is refused before a child process is spawned.
#[test]
fn oversized_worker_payload_is_rejected_without_spawning_a_process() {
    let policy: Policy = serde_json::from_str(include_str!(
        "../../tests/fixtures/development-policy.test.json"
    ))
    .unwrap();
    let validated = ValidatedPolicy::try_from(policy).unwrap();
    let command = Command::Permissions {
        paths: vec!["x".repeat(MAX_FRAME + 1)],
    };
    assert!(matches!(
        worker(&validated, &command, &AtomicBool::new(false), 1, None, None),
        Err(Error::Capacity)
    ));
}
