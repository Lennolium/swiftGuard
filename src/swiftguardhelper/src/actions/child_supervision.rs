use super::*;

/// The child guard reaps its child even during stack unwinding.
#[test]
fn guard_reaps_child_when_scope_unwinds() {
    let mut child = sleeping_child();
    let stop = AtomicBool::new(false);
    let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        let _guard = ChildGuard {
            child: &mut child,
            stop: &stop,
            reaped: false,
        };
        panic!("synthetic unwind");
    }));
    assert!(result.is_err());
    assert!(child.try_wait().unwrap().is_some());
    assert!(!stop.load(Ordering::Acquire));
}

/// The supervisor delivers input and returns the fixture child's exit status.
#[test]
fn supervisor_delivers_input_and_reports_child_status() {
    let (mut count, mut input) = socket_child("/usr/bin/wc", &["-c"]);
    let status = supervise(
        &mut count,
        Some((&mut input, b"fixture input")),
        Instant::now() + Duration::from_secs(2),
        &AtomicBool::new(false),
        None,
    )
    .unwrap();
    assert!(status.success());

    let mut failure = child("/usr/bin/false", &[], Stdio::null(), Stdio::null());
    let status = supervise(
        &mut failure,
        None,
        Instant::now() + Duration::from_secs(2),
        &AtomicBool::new(false),
        None,
    )
    .unwrap();
    assert!(!status.success());
}

/// A closed input socket still causes the child to be reaped.
#[test]
fn supervisor_reaps_a_child_when_input_socket_is_closed() {
    let mut child = child("/bin/sleep", &["30"], Stdio::null(), Stdio::null());
    let (mut input, other) = UnixStream::pair().unwrap();
    drop(other);
    assert!(matches!(
        supervise(
            &mut child,
            Some((&mut input, b"unused")),
            Instant::now() + Duration::from_secs(2),
            &AtomicBool::new(false),
            None,
        ),
        Err(Error::ContextIo {
            phase: "worker_input_write",
            ..
        })
    ));
    assert!(child.try_wait().unwrap().is_some());
}

/// Cleaning up a child that already exited does not stop the service.
#[test]
fn termination_of_an_already_exited_child_does_not_stop_the_service() {
    let mut child = child("/usr/bin/true", &[], Stdio::null(), Stdio::null());
    assert!(child.wait().unwrap().success());
    let stop = AtomicBool::new(false);
    terminate(&mut child, &stop);
    assert!(!stop.load(Ordering::Acquire));
    assert!(child.try_wait().unwrap().is_some());
}

/// Inert system commands exercise supervision and failure propagation safely.
#[test]
fn system_command_supervision_uses_inert_commands_and_preserves_failures() {
    assert!(matches!(
        system_command("/usr/bin/true", &[], &AtomicBool::new(false)),
        Ok(ActionResult::Submitted)
    ));
    assert!(matches!(
        system_command("/usr/bin/false", &[], &AtomicBool::new(false)),
        Err(Error::WorkerExit {
            phase: "system_command",
            status: Some(1)
        })
    ));
    assert!(matches!(
        system_command("/usr/bin/true", &[], &AtomicBool::new(true)),
        Err(Error::Cancelled {
            phase: "system_command_start"
        })
    ));
}
