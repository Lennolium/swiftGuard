//! Policy-restricted macOS helper and its local protocol.
#![deny(unsafe_op_in_unsafe_fn)]
#![deny(missing_docs)]

/// Privilege-separated action execution.
pub mod actions;
mod error;
/// Descriptor-relative filesystem verification and operations.
pub mod filesystem;
/// Fuzzing entry points; compiled only by `cargo fuzz`.
#[cfg(fuzzing)]
#[doc(hidden)]
pub mod fuzzing;
mod holders;
/// Kernel peer and production code-signing verification.
pub mod identity;
/// Persistent at-most-once request journal.
pub mod journal;
/// Sanitized service logging.
pub mod logging;
/// Configuration parsing and validation.
pub mod policy;
/// Framed local protocol.
pub mod protocol;
/// Service lifecycle and deployment modes.
pub mod server;
/// Active-console identity and fixed runtime scope.
pub mod session;
mod signing;
mod trust;

pub use error::{Error, Result};

/// Read a NUL-terminated native string without searching beyond its buffer.
pub(crate) fn bounded_c_string(bytes: &[u8]) -> Result<&std::ffi::CStr> {
    std::ffi::CStr::from_bytes_until_nul(bytes).map_err(|_| Error::Denied)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Bounded native strings accept arbitrary bytes but require a terminator.
    #[test]
    fn bounded_c_string_requires_a_terminator_within_the_buffer() {
        assert_eq!(
            bounded_c_string(b"hello\0ignored").unwrap().to_bytes(),
            b"hello"
        );
        assert_eq!(bounded_c_string(b"\xff\0").unwrap().to_bytes(), b"\xff");
        assert_eq!(bounded_c_string(b"\0").unwrap().to_bytes(), b"");
        assert!(bounded_c_string(b"unterminated").is_err());
        assert!(bounded_c_string(b"").is_err());
    }
}
