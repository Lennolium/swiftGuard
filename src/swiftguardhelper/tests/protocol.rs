//! Verify protocol schema validation, bounded framing and transport behavior.

use std::io::{Read, Write};
use std::os::unix::net::UnixStream;
use std::thread;
use std::time::Duration;
use swiftguardhelper::protocol::{self, Command, MAX_FRAME, Request};

/// Encode a valid legacy-compatible login request for framing tests.
fn login() -> Vec<u8> {
    serde_json::to_vec(&Request {
        protocol: 2,
        id: "0123456789abcdef0123456789abcdef".into(),
        command: Command::Login { health_only: false },
    })
    .unwrap()
}

/// Every command name matches its serialized protocol discriminator.
#[test]
fn command_names_match_wire_discriminators() {
    for (command, name) in [
        (Command::Login { health_only: false }, "LOGIN"),
        (Command::Logout {}, "LOGOUT"),
        (Command::Exit {}, "EXIT"),
        (Command::Status {}, "STATUS"),
        (Command::Version {}, "VERSION"),
        (Command::Help {}, "HELP"),
        (Command::Shutdown {}, "SHUTDOWN"),
        (Command::Hibernate {}, "HIBERNATE"),
        (
            Command::Shred {
                paths: vec!["/Users/fixture/file".into()],
                force: false,
            },
            "SHRED",
        ),
        (
            Command::Permissions {
                paths: vec!["/Users/fixture/file".into()],
            },
            "PERMISSIONS",
        ),
        (Command::PrivacyAccess {}, "PRIVACY_ACCESS"),
    ] {
        assert_eq!(command.name(), name);
        assert_eq!(serde_json::to_value(&command).unwrap()["name"], name);
    }
}

/// Unsupported commands, duplicate keys and fields of the wrong type fail decoding.
#[test]
fn strict_schema_and_supported_commands() {
    let request: Request = serde_json::from_slice(&login()).unwrap();
    request.validate().unwrap();
    for data in [
        r#"{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"FILEVAULT"}}"#,
        r#"{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"SLEEP"}}"#,
        r#"{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"LOGIN","paths":[]}}"#,
        r#"{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"LOGIN"},"extra":1}"#,
        r#"{"protocol":2,"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"LOGIN"}}"#,
        r#"{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"PERMISSIONS","paths":["/Users/test/data"],"force":true}}"#,
        r#"{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"SHRED","paths":["/Users/test/data"],"force":"yes"}}"#,
        r#"{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"LOGIN","health_only":1}}"#,
        r#"{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"LOGIN","health_only":null}}"#,
        r#"{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"STATUS","health_only":true}}"#,
    ] {
        assert!(serde_json::from_str::<Request>(data).is_err(), "{data}");
    }
}

/// Decoding errors take precedence over request validation and follow field order.
#[test]
fn wire_field_errors_precede_request_validation() {
    for (body, expected) in [
        (
            r#"{"protocol":1,"id":"bad","extra":0,"command":{"name":"BOGUS"}}"#,
            "unknown field `extra`",
        ),
        (
            r#"{"protocol":1,"id":"bad","command":{"name":"BOGUS"},"extra":0}"#,
            "unknown variant `BOGUS`",
        ),
        (
            r#"{"protocol":1,"protocol":2,"id":"bad","command":{"name":"BOGUS"}}"#,
            "duplicate field `protocol`",
        ),
    ] {
        let error = serde_json::from_str::<Request>(body).unwrap_err();
        assert!(error.to_string().starts_with(expected), "{error}");
    }

    let request: Request =
        serde_json::from_str(r#"{"protocol":1,"id":"bad","command":{"name":"LOGIN"}}"#).unwrap();
    assert!(matches!(
        request.validate(),
        Err(swiftguardhelper::Error::Invalid)
    ));
}

/// Older clients retain a regular login unless they request the restricted mode.
#[test]
fn health_only_is_an_explicit_login_restriction_with_legacy_default() {
    for (field, expected) in [("", false), (r#","health_only":true"#, true)] {
        let body = format!(
            r#"{{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{{"name":"LOGIN"{field}}}}}"#
        );
        let request: Request = serde_json::from_str(&body).unwrap();
        request.validate().unwrap();
        assert!(
            matches!(request.command, Command::Login { health_only } if health_only == expected)
        );
    }
}

/// Forced shredding requires an explicit opt-in rather than a legacy default.
#[test]
fn force_is_false_for_legacy_requests_and_explicit_for_new_requests() {
    for (field, expected) in [("", false), (r#","force":true"#, true)] {
        let body = format!(
            r#"{{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{{"name":"SHRED","paths":["/Users/test/data"]{field}}}}}"#
        );
        let request: Request = serde_json::from_str(&body).unwrap();
        request.validate().unwrap();
        assert!(matches!(request.command, Command::Shred { force, .. } if force == expected));
    }
}

/// Reject invalid identifiers, protocol versions and paths outside schema bounds.
#[test]
fn validates_versions_ids_and_paths() {
    let mut request: Request = serde_json::from_slice(&login()).unwrap();
    for id in ["", "a", "0123456789ABCDEF0123456789ABCDEF", "../bad"] {
        request.id = id.into();
        assert!(request.validate().is_err());
    }
    request.id = "0123456789abcdef0123456789abcdef".into();
    request.protocol = 1;
    assert!(request.validate().is_err());
    request.protocol = 2;
    request.command = Command::Shred {
        paths: vec![],
        force: false,
    };
    assert!(request.validate().is_err());
    request.command = Command::Shred {
        paths: vec!["a\0b".into()],
        force: false,
    };
    assert!(request.validate().is_err());
    request.command = Command::Shred {
        paths: vec!["a".repeat(4097)],
        force: false,
    };
    assert!(request.validate().is_err());
    request.command = Command::Permissions {
        paths: vec!["/Users/alice/file".into(); 32],
    };
    request.validate().unwrap();
    request.command = Command::Permissions {
        paths: vec!["/Users/alice/file".into(); 33],
    };
    assert!(request.validate().is_err());
}

/// Frame boundaries survive both bytewise writes and consecutive frames.
#[test]
fn fragmented_and_coalesced_frames_are_read_exactly() {
    let (mut client, mut server) = UnixStream::pair().unwrap();
    let body = login();
    let expected = body.clone();
    let sender = thread::spawn(move || {
        let frame = [&(body.len() as u32).to_be_bytes()[..], &body].concat();
        for byte in &frame {
            client.write_all(&[*byte]).unwrap();
        }
        client.write_all(&frame).unwrap();
    });
    assert_eq!(
        protocol::read_frame(&mut server, Duration::from_secs(1)).unwrap(),
        expected
    );
    assert_eq!(
        protocol::read_frame(&mut server, Duration::from_secs(1)).unwrap(),
        expected
    );
    sender.join().unwrap();
}

/// Invalid lengths and a disconnected partial sender cannot produce a request.
#[test]
fn oversized_empty_and_truncated_frames_fail_closed() {
    for size in [0u32, MAX_FRAME as u32 + 1, u32::MAX] {
        let (mut client, mut server) = UnixStream::pair().unwrap();
        client.write_all(&size.to_be_bytes()).unwrap();
        assert!(protocol::read_frame(&mut server, Duration::from_secs(1)).is_err());
    }
    let (mut client, mut server) = UnixStream::pair().unwrap();
    client.write_all(&100u32.to_be_bytes()).unwrap();
    client.write_all(b"short").unwrap();
    drop(client);
    assert!(protocol::read_frame(&mut server, Duration::from_secs(1)).is_err());
}

/// The wire length is big-endian and outgoing payload limits are enforced.
#[test]
fn writer_produces_network_order_length() {
    let (mut client, mut server) = UnixStream::pair().unwrap();
    protocol::write_frame(&mut client, b"hello").unwrap();
    let mut wire = [0; 9];
    server.read_exact(&mut wire).unwrap();
    assert_eq!(&wire, b"\0\0\0\x05hello");
    assert!(protocol::write_frame(&mut client, b"").is_err());
    assert!(protocol::write_frame(&mut client, &vec![0; MAX_FRAME + 1]).is_err());
}

/// An idle peer cannot retain a reader beyond the configured deadline.
#[test]
fn idle_peer_does_not_hold_a_connection_forever() {
    let (_client, mut server) = UnixStream::pair().unwrap();
    assert!(protocol::read_frame(&mut server, Duration::from_millis(20)).is_err());
}
