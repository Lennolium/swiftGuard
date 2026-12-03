//! Define and validate the bounded local socket protocol and its frames.

use crate::policy::MAX_SELECTED_PATHS;
use crate::{Error, Result};
use rustix::event::{PollFd, PollFlags, Timespec, poll};
use serde::{Deserialize, Serialize};
use std::io::{self, Read, Write};
use std::os::unix::net::UnixStream;
use std::time::{Duration, Instant};

/// Current wire protocol version.
pub const VERSION: u32 = 2;
/// Maximum JSON frame payload in bytes.
pub const MAX_FRAME: usize = 65_536;
/// Deadline for a frame after its first byte.
pub const FRAME_TIMEOUT: Duration = Duration::from_secs(5);
/// Supported command names.
pub const COMMANDS: &[&str] = &[
    "LOGIN",
    "LOGOUT",
    "EXIT",
    "STATUS",
    "VERSION",
    "HELP",
    "SHUTDOWN",
    "HIBERNATE",
    "SHRED",
    "PERMISSIONS",
    "PRIVACY_ACCESS",
];

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
/// A client request; call [`Request::validate`] before dispatch.
pub struct Request {
    /// Wire version.
    pub protocol: u32,
    /// Lowercase 128-bit hexadecimal request identifier.
    pub id: String,
    /// Requested operation.
    pub command: Command,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(tag = "name", deny_unknown_fields)]
/// Commands supported by the helper.
pub enum Command {
    /// Probe one fixed privacy-protected directory without reading contents.
    #[serde(rename = "PRIVACY_ACCESS")]
    PrivacyAccess {},
    /// Authenticate this connection.
    #[serde(rename = "LOGIN")]
    Login {
        /// Restrict this connection to bounded, read-only health polling.
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        health_only: bool,
    },
    /// Close the connection.
    #[serde(rename = "LOGOUT")]
    Logout {},
    /// Stop the service when policy permits.
    #[serde(rename = "EXIT")]
    Exit {},
    /// Query readiness and capabilities.
    #[serde(rename = "STATUS")]
    Status {},
    /// Query the helper version.
    #[serde(rename = "VERSION")]
    Version {},
    /// Query supported commands.
    #[serde(rename = "HELP")]
    Help {},
    /// Submit shutdown.
    #[serde(rename = "SHUTDOWN")]
    Shutdown {},
    /// Submit sleep.
    #[serde(rename = "HIBERNATE")]
    Hibernate {},
    /// Overwrite and remove selected paths.
    #[serde(rename = "SHRED")]
    Shred {
        /// Absolute target paths.
        paths: Vec<String>,
        /// Permit constrained termination of verified file holders.
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        force: bool,
    },
    /// Check selection permissions without deleting.
    #[serde(rename = "PERMISSIONS")]
    Permissions {
        /// Absolute target paths.
        paths: Vec<String>,
    },
}

impl Command {
    /// Returns the stable wire command name.
    pub fn name(&self) -> &'static str {
        match self {
            Self::Login { .. } => "LOGIN",
            Self::Logout {} => "LOGOUT",
            Self::Exit {} => "EXIT",
            Self::Status {} => "STATUS",
            Self::Version {} => "VERSION",
            Self::Help {} => "HELP",
            Self::Shutdown {} => "SHUTDOWN",
            Self::Hibernate {} => "HIBERNATE",
            Self::Shred { .. } => "SHRED",
            Self::Permissions { .. } => "PERMISSIONS",
            Self::PrivacyAccess {} => "PRIVACY_ACCESS",
        }
    }

    /// Whether losing the reply may leave a privileged request unresolved.
    pub fn mutates(&self) -> bool {
        matches!(
            self,
            Self::Shutdown {}
                | Self::Hibernate {}
                | Self::Shred { .. }
                | Self::Permissions { .. }
                | Self::PrivacyAccess {}
                | Self::Exit {}
        )
    }

    /// Whether dispatch requires a durable, cross-restart ID reservation.
    pub fn requires_journal(&self) -> bool {
        matches!(
            self,
            Self::Shutdown {} | Self::Hibernate {} | Self::Shred { .. } | Self::Exit {}
        )
    }
}

impl Request {
    /// Checks the protocol version, ID and bounded request fields.
    ///
    /// # Errors
    /// Returns an error when the request is malformed.
    pub fn validate(&self) -> Result<()> {
        if self.protocol != VERSION
            || self.id.len() != 32
            || !self
                .id
                .bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        {
            return Err(Error::Invalid);
        }
        if let Command::Shred { paths, .. } | Command::Permissions { paths } = &self.command
            && (paths.is_empty()
                || paths.len() > MAX_SELECTED_PATHS
                || paths.iter().any(|p| p.len() > 4096 || p.contains('\0')))
        {
            return Err(Error::Invalid);
        }
        Ok(())
    }
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
/// Response to one request.
pub struct Response {
    /// Wire version.
    pub protocol: u32,
    /// Original request ID.
    pub id: String,
    /// Original command name.
    pub command: String,
    /// Execution outcome.
    pub outcome: Outcome,
    /// Sanitized protocol status code.
    pub code: String,
    /// Command-specific JSON payload.
    pub data: serde_json::Value,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
/// Status of a request; unknown outcomes must not be retried.
pub enum Outcome {
    /// Operation completed.
    Completed,
    /// Operation was submitted but not confirmed complete.
    Submitted,
    /// Simulation deliberately skipped execution.
    Simulated,
    /// Operation was rejected or failed before an uncertain mutation.
    Failed,
    /// The operation may have partially executed.
    Unknown,
}

impl Response {
    /// Constructs a response preserving request identity.
    pub fn new(request: &Request, outcome: Outcome, code: &str, data: serde_json::Value) -> Self {
        Self {
            protocol: VERSION,
            id: request.id.clone(),
            command: request.command.name().to_owned(),
            outcome,
            code: code.to_owned(),
            data,
        }
    }
}

/// Reject an expired absolute frame deadline.
fn remaining(deadline: Instant) -> io::Result<Duration> {
    deadline
        .checked_duration_since(Instant::now())
        .filter(|duration| !duration.is_zero())
        .ok_or_else(|| io::Error::new(io::ErrorKind::TimedOut, "frame deadline exceeded"))
}

/// Reads a length-prefixed bounded frame with idle and total deadlines.
///
/// # Errors
/// Returns an error on timeout, malformed length, EOF or socket failure.
pub fn read_frame(stream: &mut UnixStream, idle: Duration) -> Result<Vec<u8>> {
    stream.set_nonblocking(true)?;
    let mut prefix = [0; 4];
    read_until(stream, &mut prefix[..1], Instant::now() + idle)?;
    let deadline = Instant::now() + FRAME_TIMEOUT;
    read_until(stream, &mut prefix[1..], deadline)?;
    let size = u32::from_be_bytes(prefix) as usize;
    if size == 0 || size > MAX_FRAME {
        return Err(Error::Invalid);
    }
    let mut data = vec![0; size];
    read_until(stream, &mut data, deadline)?;
    Ok(data)
}

/// Read exactly the requested bytes without extending the absolute deadline.
fn read_until(stream: &mut UnixStream, mut buffer: &mut [u8], deadline: Instant) -> Result<()> {
    while !buffer.is_empty() {
        wait_ready(stream, PollFlags::IN, deadline)?;
        match stream.read(buffer) {
            Ok(0) => return Err(io::Error::from(io::ErrorKind::UnexpectedEof).into()),
            Ok(size) => buffer = &mut buffer[size..],
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(error) if error.kind() == io::ErrorKind::WouldBlock => continue,
            Err(error) => return Err(error.into()),
        }
    }
    remaining(deadline)?;
    Ok(())
}

/// Writes a length-prefixed bounded frame before its deadline.
///
/// # Errors
/// Returns an error for invalid size, timeout or socket failure.
pub fn write_frame(stream: &mut UnixStream, data: &[u8]) -> Result<()> {
    if data.is_empty() || data.len() > MAX_FRAME {
        return Err(Error::Invalid);
    }
    stream.set_nonblocking(true)?;
    let deadline = Instant::now() + FRAME_TIMEOUT;
    for bytes in [&(data.len() as u32).to_be_bytes()[..], data] {
        write_until(stream, bytes, deadline)?;
    }
    remaining(deadline)?;
    Ok(())
}

/// Write an entire buffer without extending the shared frame deadline.
fn write_until(stream: &mut UnixStream, mut bytes: &[u8], deadline: Instant) -> Result<()> {
    while !bytes.is_empty() {
        wait_ready(stream, PollFlags::OUT, deadline)?;
        match stream.write(bytes) {
            Ok(0) => return Err(io::Error::from(io::ErrorKind::WriteZero).into()),
            Ok(size) => bytes = &bytes[size..],
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(error) if error.kind() == io::ErrorKind::WouldBlock => continue,
            Err(error) => return Err(error.into()),
        }
    }
    Ok(())
}

/// Poll for socket readiness while preserving the original deadline.
fn wait_ready(stream: &UnixStream, events: PollFlags, deadline: Instant) -> Result<()> {
    loop {
        let timeout = poll_timeout(remaining(deadline)?);
        let mut descriptors = [PollFd::new(stream, events)];
        match poll(&mut descriptors, Some(&timeout)) {
            Ok(0) | Err(rustix::io::Errno::INTR) => continue,
            Ok(_) => {
                remaining(deadline)?;
                return Ok(());
            }
            Err(error) => return Err(io::Error::from(error).into()),
        }
    }
}

/// Preserve the original extra millisecond and maximum native poll timeout.
fn poll_timeout(duration: Duration) -> Timespec {
    let millis = duration.as_millis().saturating_add(1).min(i32::MAX as u128) as i64;
    Timespec {
        tv_sec: millis / 1000,
        tv_nsec: ((millis % 1000) * 1_000_000) as _,
    }
}

#[cfg(test)]
mod tests {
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

    /// Poll retains the previous millisecond rounding and saturation.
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
            let response =
                Response::new(&request, Outcome::Unknown, "fixture", serde_json::json!({}));
            assert_eq!(response.id, request.id);
            assert_eq!(response.command, name);
            assert_eq!(response.protocol, VERSION);
            assert_eq!(response.outcome, Outcome::Unknown);
            assert_eq!(response.code, "fixture");
        }
    }
}
