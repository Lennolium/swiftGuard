//! Expose parsers that accept attacker-controlled bytes to `cargo fuzz`.
//!
//! This module exists only when the crate is compiled with `cfg(fuzzing)`.

use crate::protocol::{COMMANDS, MAX_FRAME, Request, read_frame};
use std::io::Write;
use std::os::unix::net::UnixStream;
use std::time::Duration;

/// Read one frame from arbitrary peer bytes and check its bounds.
pub fn frame(data: &[u8]) {
    let Ok((mut writer, mut reader)) = UnixStream::pair() else {
        return;
    };
    let bytes = &data[..data.len().min(MAX_FRAME + 8)];
    if writer.write_all(bytes).is_err() || writer.shutdown(std::net::Shutdown::Write).is_err() {
        return;
    }
    if let Ok(frame) = read_frame(&mut reader, Duration::from_millis(50)) {
        assert!(!frame.is_empty() && frame.len() <= MAX_FRAME);
        assert!(bytes.len() >= frame.len() + 4);
    }
}

/// Decode and validate an unsigned simulation request.
pub fn request(data: &[u8]) {
    let Ok(request) = serde_json::from_slice::<Request>(data) else {
        return;
    };
    if request.validate().is_ok() {
        assert!(COMMANDS.contains(&request.command.name()));
        let encoded = serde_json::to_vec(&request).expect("valid requests encode");
        let decoded: Request = serde_json::from_slice(&encoded).expect("encoded requests decode");
        assert!(decoded.validate().is_ok());
    }
}

/// Verify a signed production envelope against a fresh challenge.
pub fn signed_request(data: &[u8]) {
    if let Ok(mut connection) = crate::signing::Connection::new() {
        // A random challenge makes forged signatures fail; parsing must not panic.
        assert!(connection.verify(data).is_err());
    }
}

/// Decode and validate unprivileged worker input.
pub fn worker_input(data: &[u8]) {
    crate::actions::fuzz_worker_input(data);
}

/// Decode a worker report for an arbitrary command; the first byte splits the input.
pub fn worker_report(data: &[u8]) {
    let Some((&split, rest)) = data.split_first() else {
        return;
    };
    let (command, output) = rest.split_at((split as usize).min(rest.len()));
    crate::actions::fuzz_worker_report(command, output);
}
