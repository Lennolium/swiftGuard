use super::*;

/// A stalled input transfer times out and leaves no running child.
#[test]
fn stalled_stdin_delivery_is_bounded_and_child_is_reaped() {
    let (mut child, mut input) = socket_child("/bin/sleep", &["30"]);
    let start = Instant::now();
    let bytes = vec![0; 1024 * 1024];
    assert!(matches!(
        supervise(
            &mut child,
            Some((&mut input, &bytes)),
            start + Duration::from_millis(100),
            &AtomicBool::new(false),
            None,
        ),
        Err(Error::Deadline {
            phase: "worker_input_write"
        })
    ));
    assert!(start.elapsed() < Duration::from_secs(2));
    assert!(child.try_wait().unwrap().is_some());
}

/// Service shutdown interrupts and reaps an active child.
#[test]
fn service_stop_interrupts_an_active_child() {
    let mut child = sleeping_child();
    let stop = AtomicBool::new(false);
    let start = Instant::now();
    thread::scope(|scope| {
        scope.spawn(|| {
            thread::sleep(Duration::from_millis(50));
            stop.store(true, Ordering::Release);
        });
        assert!(matches!(
            supervise(
                &mut child,
                None,
                start + Duration::from_secs(30),
                &stop,
                None
            ),
            Err(Error::Cancelled {
                phase: "child_wait"
            })
        ));
    });
    assert!(start.elapsed() < Duration::from_secs(2));
    assert!(child.try_wait().unwrap().is_some());
}

/// Preempting a permission check reaps its child without stopping the service.
#[test]
fn permission_preemption_reaps_child_without_stopping_service() {
    let (mut child, mut input) = socket_child("/bin/sleep", &["30"]);
    let stop = AtomicBool::new(false);
    let cancel = AtomicBool::new(false);
    let start = Instant::now();
    thread::scope(|scope| {
        scope.spawn(|| {
            thread::sleep(Duration::from_millis(50));
            cancel.store(true, Ordering::Release);
        });
        assert!(matches!(
            supervise(
                &mut child,
                Some((&mut input, b"inert permission worker input")),
                start + Duration::from_secs(30),
                &stop,
                Some(&cancel),
            ),
            Err(Error::Cancelled { .. })
        ));
    });
    assert!(start.elapsed() < Duration::from_secs(2));
    assert!(child.try_wait().unwrap().is_some());
    assert!(!stop.load(Ordering::Acquire));
}
