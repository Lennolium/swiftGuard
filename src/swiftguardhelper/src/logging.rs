//! Send bounded, sanitized service events to the configured logging destination.

use std::ffi::CString;
use std::sync::atomic::{AtomicBool, Ordering};

static SYSTEM_LOG: AtomicBool = AtomicBool::new(false);

/// Enables syslog and panic-location records for subsequent events.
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
    install_panic_hook();
}

/// Emits a pre-sanitized event; callers must not pass paths or payloads.
pub fn event(message: &str) {
    eprintln!("swiftguardhelper: {message}");
    system_event(message, libc::LOG_NOTICE);
}

/// Emits a pre-sanitized failure at error priority for later diagnosis.
pub fn error(message: &str) {
    eprintln!("swiftguardhelper: {message}");
    system_event(message, libc::LOG_ERR);
}

/// Emits diagnostics only at syslog debug priority, never on standard error.
pub fn debug(message: &str) {
    system_event(message, libc::LOG_DEBUG);
}

/// Record where a thread panicked; launchd discards the helper's stderr.
///
/// The payload is omitted because panic messages can contain paths or
/// error details. The previous hook still runs afterwards.
fn install_panic_hook() {
    let previous = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        system_event(&panic_message(info), libc::LOG_CRIT);
        previous(info);
    }));
}

/// Format a panic by thread and source location only.
fn panic_message(info: &std::panic::PanicHookInfo<'_>) -> String {
    let location = info.location().map_or_else(
        || "unknown".to_owned(),
        |location| format!("{}:{}", location.file(), location.line()),
    );
    format!(
        "panic thread={} location={location}",
        std::thread::current().name().unwrap_or("unnamed")
    )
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

#[cfg(test)]
mod tests {
    use super::*;

    /// Panic records name the location but never the panic payload.
    #[test]
    fn panic_message_omits_payload() {
        let captured = std::sync::Arc::new(std::sync::Mutex::new(String::new()));
        let sink = captured.clone();
        let previous = std::panic::take_hook();
        // Concurrent tests may also panic while this process-wide hook is set.
        std::panic::set_hook(Box::new(move |info| {
            if std::thread::current().name() == Some("panic-fixture") {
                *sink.lock().unwrap() = panic_message(info);
            }
        }));
        let result = std::thread::Builder::new()
            .name("panic-fixture".to_owned())
            .spawn(|| panic!("/Users/secret/path"))
            .unwrap()
            .join();
        std::panic::set_hook(previous);
        assert!(result.is_err());
        let message = captured.lock().unwrap().clone();
        assert!(message.starts_with("panic thread=panic-fixture location=src/logging.rs:"));
        assert!(!message.contains("secret"));
    }
}
