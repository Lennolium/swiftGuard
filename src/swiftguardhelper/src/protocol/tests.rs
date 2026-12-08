use super::super::{Command, Outcome, Request, Response, VERSION};
use super::*;

/// Fragmented writes preserve all bytes and expired waits do not extend their budget.
#[test]
fn bounded_writes_preserve_payload_and_deadline() {
    let (mut client, mut peer) = UnixStream::pair().unwrap();
    client.set_nonblocking(true).unwrap();
    let payload = vec![b'x'; MAX_FRAME];
    let expected = payload.clone();
    let reader = std::thread::spawn(move || {
        let mut received = vec![0; expected.len()];
        peer.read_exact(&mut received).unwrap();
        assert_eq!(received, expected);
    });
    write_until(&mut client, &payload, Instant::now() + FRAME_TIMEOUT).unwrap();
    reader.join().unwrap();
    assert!(write_until(&mut client, b"x", Instant::now()).is_err());
}

/// Expired deadlines reject both empty reads and already-ready sockets.
#[test]
fn expired_deadlines_reject_even_empty_or_ready_operations() {
    let (mut client, _peer) = UnixStream::pair().unwrap();
    let deadline = Instant::now();
    assert_eq!(
        remaining(deadline).unwrap_err().kind(),
        io::ErrorKind::TimedOut
    );
    assert!(read_until(&mut client, &mut [], deadline).is_err());
    assert!(wait_ready(&client, PollFlags::OUT, deadline).is_err());
}

/// Poll adds a millisecond and saturates at the native timeout limit.
#[test]
fn poll_timeout_preserves_rounding_and_cap() {
    for (duration, millis) in [
        (Duration::ZERO, 1),
        (Duration::from_nanos(1), 1),
        (Duration::from_millis(1), 2),
        (Duration::from_micros(1_999), 2),
        (Duration::from_secs(u64::MAX), i32::MAX as i64),
    ] {
        let timeout = poll_timeout(duration);
        assert_eq!(timeout.tv_sec * 1000 + timeout.tv_nsec / 1_000_000, millis);
    }
}

/// A hangup wakes the poll even when only reading is requested.
#[test]
fn poll_handles_hangup_and_buffered_data() {
    let (mut client, mut peer) = UnixStream::pair().unwrap();
    peer.write_all(b"x").unwrap();
    drop(peer);
    client.set_nonblocking(true).unwrap();
    let deadline = Instant::now() + Duration::from_secs(1);
    let mut byte = [0];
    read_until(&mut client, &mut byte, deadline).unwrap();
    assert_eq!(&byte, b"x");
    wait_ready(&client, PollFlags::IN, deadline).unwrap();
    assert!(read_until(&mut client, &mut byte, deadline).is_err());
}

/// An idle socket must expire against the original absolute deadline.
#[test]
fn poll_idle_socket_expires() {
    let (client, _peer) = UnixStream::pair().unwrap();
    let deadline = Instant::now() + Duration::from_millis(20);
    assert!(matches!(
        wait_ready(&client, PollFlags::IN, deadline),
        Err(Error::Io(error)) if error.kind() == io::ErrorKind::TimedOut
    ));
}

/// Peer disconnection cannot be reported as a successful exchange.
#[test]
fn closed_peers_fail_reads_and_writes_without_success() {
    let (mut client, peer) = UnixStream::pair().unwrap();
    peer.shutdown(std::net::Shutdown::Both).unwrap();
    assert!(write_frame(&mut client, b"not delivered").is_err());
    assert!(read_frame(&mut client, Duration::from_secs(1)).is_err());
}

/// Verify command classification and correlated response fields.
#[test]
fn command_names_and_durable_reservations_match_the_wire_contract() {
    let commands = [
        (Command::Login { health_only: false }, "LOGIN", false, false),
        (Command::Logout {}, "LOGOUT", false, false),
        (Command::Exit {}, "EXIT", true, true),
        (Command::Status {}, "STATUS", false, false),
        (Command::Version {}, "VERSION", false, false),
        (Command::Help {}, "HELP", false, false),
        (Command::Shutdown {}, "SHUTDOWN", true, true),
        (Command::Hibernate {}, "HIBERNATE", true, true),
        (
            Command::Shred {
                paths: vec!["/synthetic/file".into()],
                force: true,
            },
            "SHRED",
            true,
            true,
        ),
        (
            Command::Permissions {
                paths: vec!["/synthetic/file".into()],
            },
            "PERMISSIONS",
            true,
            false,
        ),
        (Command::PrivacyAccess {}, "PRIVACY_ACCESS", true, false),
    ];
    for (command, name, mutates, journal) in commands {
        assert_eq!(command.name(), name);
        assert_eq!(command.mutates(), mutates);
        assert_eq!(command.requires_journal(), journal);
        let request = Request {
            protocol: VERSION,
            id: "0123456789abcdef0123456789abcdef".into(),
            command,
        };
        request.validate().unwrap();
        let response = Response::new(&request, Outcome::Unknown, "fixture", serde_json::json!({}));
        assert_eq!(response.id, request.id);
        assert_eq!(response.command, name);
        assert_eq!(response.protocol, VERSION);
        assert_eq!(response.outcome, Outcome::Unknown);
        assert_eq!(response.code, "fixture");
    }
}
