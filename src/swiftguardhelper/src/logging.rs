//! Send bounded, sanitized service events to the configured logging destination.

use std::ffi::CString;
use std::sync::atomic::{AtomicBool, Ordering};

static SYSTEM_LOG: AtomicBool = AtomicBool::new(false);

/// Enables syslog for subsequent events.
pub fn enable_system_log() {
    // SAFETY: openlog retains a static identifier; this runs before service threads start.
    unsafe {
        libc::openlog(
            c"swiftguardhelper".as_ptr(),
            libc::LOG_PID,
            libc::LOG_DAEMON,
        );
    }
    SYSTEM_LOG.store(true, Ordering::Release);
}

/// Emits a pre-sanitized event; callers must not pass paths or payloads.
pub fn event(message: &str) {
    eprintln!("swiftguardhelper: {message}");
    system_event(message, libc::LOG_NOTICE);
}

/// Emits diagnostics only at syslog debug priority, never on standard error.
pub fn debug(message: &str) {
    system_event(message, libc::LOG_DEBUG);
}

/// Send a fixed-format syslog entry when system logging is enabled.
fn system_event(message: &str, priority: libc::c_int) {
    if SYSTEM_LOG.load(Ordering::Acquire) {
        match CString::new(message) {
            Ok(message) => {
                // SAFETY: The format is fixed, and the message is a valid NUL-terminated argument.
                unsafe {
                    libc::syslog(priority, c"%s".as_ptr(), message.as_ptr());
                }
            }
            Err(_) => {
                // SAFETY: Both strings are static NUL-terminated strings, with no format arguments.
                unsafe {
                    libc::syslog(libc::LOG_ERR, c"invalid_log_message".as_ptr());
                }
            }
        }
    }
}
