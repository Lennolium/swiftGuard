//! Define and validate the bounded local socket protocol and its frames.

use std::time::Duration;

mod frame;
mod wire;

pub use frame::{read_frame, write_frame};
pub use wire::{Command, Outcome, Request, Response};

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
