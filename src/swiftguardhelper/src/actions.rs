//! Supervise privileged responses and isolated filesystem workers.

use crate::policy::{MAX_SELECTED_PATHS, Policy, ValidatedPolicy};
use crate::protocol::{Command, MAX_FRAME, Outcome};
use crate::{Error, Result, filesystem, logging};
use rustix::fs::OFlags;
use serde::{Deserialize, Serialize};
use std::io::{Read, Write};
use std::os::fd::{AsRawFd, OwnedFd};
use std::os::unix::net::UnixStream;
use std::os::unix::process::CommandExt;
use std::process::{Child, Command as Process, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;
use std::time::{Duration, Instant};

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
/// Serialized input to the unprivileged filesystem worker.
pub struct Work {
    /// Policy that the worker independently validates.
    pub policy: Policy,
    /// Filesystem operation to perform.
    pub command: Command,
    /// Requester PID whose ancestry must be protected.
    pub client_pid: u32,
    /// Root-derived mount identity snapshot, present for real service requests.
    #[serde(default)]
    pub scope: Option<crate::session::FilesystemScope>,
}

const POLL: Duration = Duration::from_millis(10);
const REAP_TIMEOUT: Duration = Duration::from_secs(1);

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
/// Sanitized permission-probe outcomes exchanged with a worker.
enum PermissionReport {
    Ok,
    Denied,
    FileBusy,
    Timeout,
    Capacity,
    SizeLimit,
    EntryLimit,
    DepthLimit,
    Invalid,
    IoError,
}

impl PermissionReport {
    /// Classify permission failures without exposing paths or error details.
    fn from_result(result: Result<()>) -> Self {
        match result {
            Ok(()) => Self::Ok,
            Err(error) => {
                logging::event(&format!(
                    "permissions_probe_failed code={} phase={} {}",
                    error.code(),
                    error.phase().unwrap_or("unspecified"),
                    error.diagnostic()
                ));
                match error {
                    Error::Busy => Self::FileBusy,
                    Error::Deadline { .. } => Self::Timeout,
                    Error::Invalid | Error::ContextJson { .. } => Self::Invalid,
                    Error::Io(source) | Error::ContextIo { source, .. }
                        if source.kind() == std::io::ErrorKind::PermissionDenied =>
                    {
                        Self::Denied
                    }
                    Error::Io(_) | Error::ContextIo { .. } => Self::IoError,
                    other => Self::from_limit(other),
                }
            }
        }
    }

    /// Keep resource-limit reports distinct from denied permission probes.
    fn from_limit(error: Error) -> Self {
        match error {
            Error::Capacity => Self::Capacity,
            Error::SizeLimit => Self::SizeLimit,
            Error::EntryLimit => Self::EntryLimit,
            Error::DepthLimit => Self::DepthLimit,
            _ => Self::Denied,
        }
    }

    /// Convert a worker's permission report to the corresponding service result.
    fn into_result(self) -> Result<ActionResult> {
        match self {
            Self::Ok => Ok(ActionResult::Completed),
            Self::Denied => Err(Error::Denied),
            Self::FileBusy => Err(Error::FileBusy),
            Self::Timeout => Err(Error::PermissionsTimeout),
            Self::Capacity => Err(Error::Capacity),
            Self::SizeLimit => Err(Error::SizeLimit),
            Self::EntryLimit => Err(Error::EntryLimit),
            Self::DepthLimit => Err(Error::DepthLimit),
            Self::Invalid => Err(Error::Invalid),
            Self::IoError => Err(Error::ContextIo {
                phase: "permissions_probe",
                source: std::io::Error::from(std::io::ErrorKind::Other),
                uncertain: false,
            }),
        }
    }
}

/// Reject work once the service stops, the request is cancelled or its deadline expires.
fn check_execution(
    deadline: Instant,
    stop: &AtomicBool,
    cancel: Option<&AtomicBool>,
    phase: &'static str,
) -> Result<()> {
    if stop.load(Ordering::Acquire) || cancel.is_some_and(|flag| flag.load(Ordering::Acquire)) {
        return Err(Error::Cancelled { phase });
    }
    if Instant::now() >= deadline {
        return Err(Error::Deadline { phase });
    }
    Ok(())
}

/// Ensure a supervised child is terminated if execution leaves before reaping it.
struct ChildGuard<'a> {
    child: &'a mut Child,
    stop: &'a AtomicBool,
    reaped: bool,
}

impl Drop for ChildGuard<'_> {
    /// Terminate and reap an outstanding child on error or unwind.
    fn drop(&mut self) {
        if !self.reaped {
            terminate(self.child, self.stop);
        }
    }
}

/// Poll for a child exit while honoring shutdown, cancellation and deadline.
fn wait(
    child: &mut Child,
    deadline: Instant,
    stop: &AtomicBool,
    cancel: Option<&AtomicBool>,
) -> Result<std::process::ExitStatus> {
    loop {
        check_execution(deadline, stop, cancel, "child_wait")?;
        if let Some(status) = child.try_wait().map_err(|source| Error::ContextIo {
            phase: "child_wait",
            source,
            uncertain: true,
        })? {
            return Ok(status);
        }
        thread::sleep(POLL);
    }
}

/// Terminate a child and stop the service if bounded reaping fails.
fn terminate(child: &mut Child, stop: &AtomicBool) {
    if child.kill().is_err() {
        logging::event("child_termination_failed");
    }
    let deadline = Instant::now() + REAP_TIMEOUT;
    loop {
        match child.try_wait() {
            Ok(Some(_)) => return,
            Ok(None) if Instant::now() < deadline => thread::sleep(POLL),
            _ => {
                logging::event("child_reaping_deadline_service_stopping");
                stop.store(true, Ordering::Release);
                return;
            }
        }
    }
}

/// Deliver bounded worker input without blocking past the execution deadline.
fn deliver(
    input: &mut UnixStream,
    bytes: &[u8],
    deadline: Instant,
    stop: &AtomicBool,
    cancel: Option<&AtomicBool>,
) -> Result<()> {
    input
        .set_nonblocking(true)
        .map_err(|source| Error::ContextIo {
            phase: "worker_input_flags",
            source,
            uncertain: true,
        })?;
    let mut position = 0;
    while position < bytes.len() {
        check_execution(deadline, stop, cancel, "worker_input_write")?;
        match input.write(&bytes[position..]) {
            Ok(0) => return Err(Error::Unknown),
            Ok(count) => position += count,
            Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => thread::sleep(POLL),
            Err(error) if error.kind() == std::io::ErrorKind::Interrupted => {}
            Err(source) => {
                return Err(Error::ContextIo {
                    phase: "worker_input_write",
                    source,
                    uncertain: true,
                });
            }
        }
    }
    Ok(())
}

/// Deliver input and wait for the child, cleaning it up on every error path.
fn supervise(
    child: &mut Child,
    input: Option<(&mut UnixStream, &[u8])>,
    deadline: Instant,
    stop: &AtomicBool,
    cancel: Option<&AtomicBool>,
) -> Result<std::process::ExitStatus> {
    let mut guard = ChildGuard {
        child,
        stop,
        reaped: false,
    };
    let status = (|| {
        if let Some((stream, bytes)) = input {
            deliver(stream, bytes, deadline, stop, cancel)?;
            stream.shutdown(std::net::Shutdown::Write)?;
        }
        wait(guard.child, deadline, stop, cancel)
    })()?;
    guard.reaped = true;
    Ok(status)
}

/// Dispatch a fixed system command through the common child supervisor.
fn system(program: &str, arguments: &[&str], stop: &AtomicBool) -> Result<Outcome> {
    system_command(program, arguments, stop)
}

/// Run a sanitized, time-limited power command and report submission only.
fn system_command(program: &str, arguments: &[&str], stop: &AtomicBool) -> Result<Outcome> {
    let deadline = Instant::now() + Duration::from_secs(15);
    check_execution(deadline, stop, None, "system_command_start")?;
    let mut child = Process::new(program)
        .args(arguments)
        .env_clear()
        .env("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
        .env("LANG", "C")
        .current_dir("/")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()?;
    let status = supervise(&mut child, None, deadline, stop, None)?;
    if status.success() {
        Ok(Outcome::Submitted)
    } else {
        Err(Error::WorkerExit {
            phase: "system_command",
            status: status.code(),
        })
    }
}

/// Distinguish submitted power commands from completed worker results.
pub(crate) enum ActionResult {
    Submitted,
    Completed,
    Shred(filesystem::ShredReport),
    Privacy(String),
}

/// Dispatch only policy-authorized commands to supervised processes.
pub(crate) fn execute(
    policy: &ValidatedPolicy,
    command: &Command,
    stop: &AtomicBool,
    client_pid: u32,
    scope: Option<&crate::session::FilesystemScope>,
    cancel_check: Option<&AtomicBool>,
) -> Result<ActionResult> {
    match command {
        Command::Shutdown {} if policy.allow_shutdown => {
            system("/sbin/shutdown", &["-h", "now"], stop).map(|_| ActionResult::Submitted)
        }
        Command::Hibernate {} if policy.allow_hibernate => {
            system("/usr/bin/pmset", &["sleepnow"], stop).map(|_| ActionResult::Submitted)
        }
        Command::Shred { .. } => worker(policy, command, stop, client_pid, scope, None),
        Command::Permissions { .. } | Command::PrivacyAccess {} => {
            worker(policy, command, stop, client_pid, scope, cancel_check).map_err(|error| {
                logging::event(&format!(
                    "permissions_check_failed phase={} {}",
                    error.phase().unwrap_or("unspecified"),
                    error.diagnostic()
                ));
                match error {
                    Error::Cancelled { .. } => Error::Busy,
                    Error::Deadline { .. } => Error::PermissionsTimeout,
                    Error::WorkerExit { .. } => Error::Denied,
                    other => other,
                }
            })
        }
        _ => Err(Error::Denied),
    }
}

/// Derive the filesystem worker deadline from the validated action budget.
fn worker_deadline(start: Instant, policy: &ValidatedPolicy) -> Instant {
    start + Duration::from_secs(policy.action_timeout_seconds)
}

/// Give privacy probes their shorter deadline and other work its policy budget.
fn deadline_for_worker(start: Instant, policy: &ValidatedPolicy, command: &Command) -> Instant {
    if matches!(command, Command::PrivacyAccess {}) {
        start + Duration::from_secs(10)
    } else {
        worker_deadline(start, policy)
    }
}

/// Validate the worker report against its originating command and selection.
fn decode_worker_result(command: &Command, output: &[u8]) -> Result<ActionResult> {
    if matches!(command, Command::PrivacyAccess {}) {
        let state: String =
            serde_json::from_slice(output).map_err(|source| Error::ContextJson {
                phase: "privacy_report_decode",
                source,
                uncertain: false,
            })?;
        if !matches!(state.as_str(), "accessible" | "denied" | "unavailable") {
            return Err(Error::Invalid);
        }
        return Ok(ActionResult::Privacy(state));
    }
    if matches!(command, Command::Permissions { .. }) {
        let report: PermissionReport =
            serde_json::from_slice(output).map_err(|source| Error::ContextJson {
                phase: "permissions_report_decode",
                source,
                uncertain: false,
            })?;
        return report.into_result();
    }
    if let Command::Shred { paths, .. } = command {
        return decode_shred_report(paths, output).map(ActionResult::Shred);
    }
    Ok(ActionResult::Completed)
}

/// Require a complete, disjoint report for the original selected paths.
fn decode_shred_report(paths: &[String], output: &[u8]) -> Result<filesystem::ShredReport> {
    let report: filesystem::ShredReport =
        serde_json::from_slice(output).map_err(|source| Error::ContextJson {
            phase: "worker_report_decode",
            source,
            uncertain: true,
        })?;
    let mut indices = std::collections::HashSet::new();
    if report
        .completed_indices
        .iter()
        .chain(&report.failed_indices)
        .any(|index| *index >= paths.len() || !indices.insert(*index))
        || indices.len() != paths.len()
    {
        return Err(Error::Unknown);
    }
    Ok(report)
}

/// Launch the installed worker with privileges dropped to the policy user.
fn worker(
    policy: &ValidatedPolicy,
    command: &Command,
    stop: &AtomicBool,
    client_pid: u32,
    scope: Option<&crate::session::FilesystemScope>,
    cancel: Option<&AtomicBool>,
) -> Result<ActionResult> {
    worker_with_executable(
        policy,
        command,
        stop,
        client_pid,
        scope,
        cancel,
        WorkerProcess {
            executable: None,
            credentials: WorkerCredentials::Drop,
        },
    )
}

#[derive(Clone, Copy)]
/// Select privilege dropping or, in tests only, existing fixture credentials.
enum WorkerCredentials {
    Drop,
    #[cfg(test)]
    Keep,
}

/// Carry the worker executable override and credential mode for supervision.
struct WorkerProcess<'a> {
    executable: Option<&'a std::path::Path>,
    credentials: WorkerCredentials,
}

/// Validate, spawn and supervise a worker using the configured executable.
fn worker_with_executable(
    policy: &ValidatedPolicy,
    command: &Command,
    stop: &AtomicBool,
    client_pid: u32,
    scope: Option<&crate::session::FilesystemScope>,
    cancel: Option<&AtomicBool>,
    process_config: WorkerProcess<'_>,
) -> Result<ActionResult> {
    let deadline = deadline_for_worker(Instant::now(), policy, command);
    check_execution(deadline, stop, cancel, "filesystem_worker_start")?;
    let bytes = encode_worker_work(policy, command, client_pid, scope)?;
    let executable = match process_config.executable {
        Some(path) => path.to_owned(),
        None => {
            let path = std::path::Path::new(crate::trust::HELPER);
            filesystem::immutable_installation(path)?;
            check_execution(deadline, stop, cancel, "filesystem_worker_start")?;
            path.to_owned()
        }
    };
    let (mut parent_input, child_input) = UnixStream::pair()?;
    let mut process = worker_process(&executable, child_input, policy, process_config.credentials);
    let mut child = process.spawn()?;
    let status = supervise(
        &mut child,
        Some((&mut parent_input, &bytes)),
        deadline,
        stop,
        cancel,
    )?;
    worker_result(command, &mut child, status)
}

/// Serialize bounded work before creating any worker process.
fn encode_worker_work(
    policy: &ValidatedPolicy,
    command: &Command,
    client_pid: u32,
    scope: Option<&crate::session::FilesystemScope>,
) -> Result<Vec<u8>> {
    let bytes = serde_json::to_vec(&Work {
        policy: policy.as_policy().clone(),
        command: command.clone(),
        client_pid,
        scope: scope.cloned(),
    })
    .map_err(|source| Error::ContextJson {
        phase: "worker_encode",
        source,
        uncertain: false,
    })?;
    if bytes.len() > MAX_FRAME {
        return Err(Error::Capacity);
    }
    Ok(bytes)
}

/// Configure the isolated worker environment and optional credential drop.
fn worker_process(
    executable: &std::path::Path,
    child_input: UnixStream,
    policy: &ValidatedPolicy,
    credentials: WorkerCredentials,
) -> Process {
    let mut process = Process::new(executable);
    process
        .arg("--filesystem-worker")
        .env_clear()
        .current_dir("/")
        .stdin(Stdio::from(OwnedFd::from(child_input)))
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    let uid = policy.uid;
    let gid = policy.gid;
    if matches!(credentials, WorkerCredentials::Drop) {
        // SAFETY: Only async-signal-safe credential calls execute between fork and exec.
        unsafe {
            process.pre_exec(move || {
                if libc::setgroups(0, std::ptr::null()) != 0
                    || libc::setgid(gid) != 0
                    || libc::setuid(uid) != 0
                    || libc::geteuid() == 0
                {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
    }
    process
}

/// Preserve failure uncertainty and decode bounded reports only after success.
fn worker_result(
    command: &Command,
    child: &mut Child,
    status: std::process::ExitStatus,
) -> Result<ActionResult> {
    if status.success() {
        if matches!(
            command,
            Command::PrivacyAccess {} | Command::Permissions { .. } | Command::Shred { .. }
        ) {
            let uncertain = matches!(command, Command::Shred { .. });
            let output = read_worker_report(child, uncertain)?;
            decode_worker_result(command, &output)
        } else {
            Ok(ActionResult::Completed)
        }
    } else {
        // A worker can fail after modifying earlier files. Never report rollback or retry.
        Err(Error::WorkerExit {
            phase: "filesystem_worker",
            status: status.code(),
        })
    }
}

/// Read a bounded worker report while preserving mutation uncertainty.
fn read_worker_report(child: &mut Child, uncertain: bool) -> Result<Vec<u8>> {
    let mut output = Vec::new();
    let pipe = child.stdout.take().ok_or(if uncertain {
        Error::Unknown
    } else {
        Error::Invalid
    })?;
    let flags = rustix::fs::fcntl_getfl(&pipe).map_err(|source| Error::ContextIo {
        phase: "worker_report_flags",
        source: source.into(),
        uncertain,
    })?;
    rustix::fs::fcntl_setfl(&pipe, flags | OFlags::NONBLOCK).map_err(|source| {
        Error::ContextIo {
            phase: "worker_report_flags",
            source: source.into(),
            uncertain,
        }
    })?;
    pipe.take(4097)
        .read_to_end(&mut output)
        .map_err(|source| Error::ContextIo {
            phase: "worker_report_read",
            source,
            uncertain,
        })?;
    if output.len() > 4096 {
        return Err(if uncertain {
            Error::Unknown
        } else {
            Error::Invalid
        });
    }
    Ok(output)
}

/// Runs a worker after authenticating its root parent's input socket.
///
/// # Errors
/// Returns an error on an unauthenticated parent, invalid work, credential mismatch,
/// or an incomplete operation.
pub fn run_worker() -> Result<()> {
    authorize_worker(&std::io::stdin())?;
    // SAFETY: geteuid/getegid have no preconditions or side effects.
    let (uid, gid) = unsafe { (libc::geteuid(), libc::getegid()) };
    run_worker_with(uid, gid, std::io::stdin(), std::io::stdout())
}

/// Require the worker input socket to belong to its root parent process.
fn authorize_worker(stream: &impl AsRawFd) -> Result<()> {
    let peer = crate::identity::peer(stream).map_err(|_| Error::Denied)?;
    // SAFETY: getppid has no preconditions or side effects.
    let parent = unsafe { libc::getppid() }; // nosemgrep: rust.lang.security.unsafe-usage.unsafe-usage
    if peer.uid != 0 || parent <= 1 || peer.pid() != parent as u32 {
        return Err(Error::Denied);
    }
    Ok(())
}

/// Validate worker credentials and input before accessing selected files.
fn run_worker_with(uid: u32, gid: u32, input: impl Read, mut output: impl Write) -> Result<()> {
    if uid == 0 {
        return Err(Error::Denied);
    }
    let mut bytes = Vec::new();
    input.take((MAX_FRAME + 1) as u64).read_to_end(&mut bytes)?;
    if bytes.len() > MAX_FRAME {
        return Err(Error::Capacity);
    }
    let work: Work = serde_json::from_slice(&bytes).map_err(|source| Error::ContextJson {
        phase: "worker_decode",
        source,
        uncertain: false,
    })?;
    let policy = ValidatedPolicy::try_from(work.policy)?;
    if policy.uid != uid || policy.gid != gid {
        return Err(Error::Denied);
    }
    if matches!(work.command, Command::PrivacyAccess {}) {
        return write_privacy_report(&policy, work.scope.as_ref(), &mut output);
    }
    validate_worker_paths(&policy, &work.command, work.scope.as_ref())?;
    write_filesystem_report(
        &policy,
        work.command,
        work.client_pid,
        work.scope.as_ref(),
        &mut output,
    )
}

/// Validate filesystem path count before validating its optional mount scope.
fn validate_worker_paths(
    policy: &ValidatedPolicy,
    command: &Command,
    scope: Option<&crate::session::FilesystemScope>,
) -> Result<()> {
    let paths = match command {
        Command::Shred { paths, .. } | Command::Permissions { paths } => paths,
        _ => return Err(Error::Denied),
    };
    if paths.is_empty() || paths.len() > MAX_SELECTED_PATHS {
        return Err(Error::Invalid);
    }
    if let Some(scope) = scope {
        scope.validate(policy.as_policy())?;
    }
    Ok(())
}

/// Encode the privacy probe without converting its limited scope into write authority.
fn write_privacy_report(
    policy: &ValidatedPolicy,
    scope: Option<&crate::session::FilesystemScope>,
    output: &mut impl Write,
) -> Result<()> {
    if let Some(scope) = scope {
        scope.validate(policy.as_policy())?;
    }
    let home = policy.filesystem_roots.first().ok_or(Error::Denied)?;
    let result = filesystem::privacy_access(home);
    serde_json::to_writer(output, &result).map_err(|source| Error::ContextJson {
        phase: "privacy_report_encode",
        source,
        uncertain: false,
    })
}

/// Encode per-command evidence while retaining mutation uncertainty on output failure.
fn write_filesystem_report(
    policy: &ValidatedPolicy,
    command: Command,
    client_pid: u32,
    scope: Option<&crate::session::FilesystemScope>,
    output: &mut impl Write,
) -> Result<()> {
    match command {
        Command::Shred { paths, force } => {
            let report = filesystem::shred_batch_scoped(policy, &paths, force, client_pid, scope)?;
            serde_json::to_writer(output, &report).map_err(|source| Error::ContextJson {
                phase: "worker_report_encode",
                source,
                uncertain: true,
            })
        }
        Command::Permissions { paths } => {
            let report = PermissionReport::from_result(filesystem::permissions_scoped(
                policy, &paths, scope,
            ));
            serde_json::to_writer(output, &report).map_err(|source| Error::ContextJson {
                phase: "permissions_report_encode",
                source,
                uncertain: false,
            })
        }
        _ => Err(Error::Denied),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Worker command configuration strips ambient variables before any spawn.
    #[test]
    fn worker_command_has_only_fixed_arguments_and_clean_environment() {
        let policy: Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        let policy = ValidatedPolicy::try_from(policy).unwrap();
        let (input, _peer) = UnixStream::pair().unwrap();
        let process = worker_process(
            std::path::Path::new("/fixture/worker"),
            input,
            &policy,
            WorkerCredentials::Drop,
        );
        assert_eq!(process.get_program(), "/fixture/worker");
        assert_eq!(
            process.get_args().collect::<Vec<_>>(),
            [std::ffi::OsStr::new("--filesystem-worker")]
        );
        assert_eq!(process.get_current_dir(), Some(std::path::Path::new("/")));
        assert_eq!(process.get_envs().count(), 0);
    }

    /// Permission reports retain distinct sanitized failure categories.
    #[test]
    fn permissions_report_preserves_safe_failure_categories() {
        for (error, expected) in [
            (Error::SizeLimit, "size_limit"),
            (Error::EntryLimit, "entry_limit"),
            (Error::DepthLimit, "depth_limit"),
            (Error::Busy, "file_busy"),
            (
                Error::Deadline {
                    phase: "filesystem_preflight",
                },
                "timeout",
            ),
            (Error::Denied, "denied"),
            (Error::Capacity, "capacity"),
            (Error::Invalid, "invalid"),
            (
                Error::ContextJson {
                    phase: "test",
                    source: serde_json::from_slice::<()>(b"{").unwrap_err(),
                    uncertain: false,
                },
                "invalid",
            ),
            (
                Error::Io(std::io::Error::from(std::io::ErrorKind::PermissionDenied)),
                "denied",
            ),
            (
                Error::ContextIo {
                    phase: "test",
                    source: std::io::Error::from(std::io::ErrorKind::PermissionDenied),
                    uncertain: true,
                },
                "denied",
            ),
            (
                Error::Io(std::io::Error::from(std::io::ErrorKind::NotFound)),
                "io_error",
            ),
            (
                Error::ContextIo {
                    phase: "test",
                    source: std::io::Error::from(std::io::ErrorKind::NotFound),
                    uncertain: false,
                },
                "io_error",
            ),
            (Error::Unknown, "denied"),
        ] {
            let report = PermissionReport::from_result(Err(error));
            let wire = serde_json::to_vec(&report).unwrap();
            let decoded: PermissionReport = serde_json::from_slice(&wire).unwrap();
            let failure = decoded.into_result().err().unwrap();
            assert_eq!(failure.code(), expected);
            assert!(!failure.uncertain());
        }
        assert!(matches!(
            PermissionReport::from_result(Ok(())).into_result(),
            Ok(ActionResult::Completed)
        ));
        assert!(serde_json::from_slice::<PermissionReport>(b"null").is_err());
        assert!(serde_json::from_slice::<PermissionReport>(b"\"success\"").is_err());
        assert!(matches!(
            PermissionReport::IoError.into_result(),
            Err(Error::ContextIo {
                phase: "permissions_probe",
                uncertain: false,
                ..
            })
        ));
    }

    /// Worker execution stops for service shutdown, cancellation and expiration.
    #[test]
    fn execution_checks_reject_stop_cancellation_and_expiry() {
        let future = Instant::now() + Duration::from_secs(30);
        assert!(check_execution(future, &AtomicBool::new(false), None, "test").is_ok());
        assert!(matches!(
            check_execution(future, &AtomicBool::new(true), None, "stopped"),
            Err(Error::Cancelled { phase: "stopped" })
        ));
        let cancelled = AtomicBool::new(true);
        assert!(matches!(
            check_execution(
                future,
                &AtomicBool::new(false),
                Some(&cancelled),
                "cancelled"
            ),
            Err(Error::Cancelled { phase: "cancelled" })
        ));
        assert!(matches!(
            check_execution(Instant::now(), &AtomicBool::new(false), None, "expired"),
            Err(Error::Deadline { phase: "expired" })
        ));
    }

    /// Filesystem workers receive the full action budget defined by policy.
    #[test]
    fn filesystem_worker_deadline_uses_entire_policy_budget() {
        let mut policy: Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        let start = Instant::now();
        for seconds in [5, 20, 21, 120] {
            policy.action_timeout_seconds = seconds;
            let validated = ValidatedPolicy::try_from(policy.clone()).unwrap();
            assert_eq!(
                worker_deadline(start, &validated).duration_since(start),
                Duration::from_secs(seconds)
            );
        }
    }

    /// Privacy probes have a shorter bound than filesystem operations.
    #[test]
    fn privacy_worker_deadline_is_shorter_than_filesystem_policy_deadline() {
        let policy: Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        let validated = ValidatedPolicy::try_from(policy).unwrap();
        let start = Instant::now();
        assert_eq!(
            deadline_for_worker(start, &validated, &Command::PrivacyAccess {})
                .duration_since(start),
            Duration::from_secs(10)
        );
        assert_eq!(
            deadline_for_worker(
                start,
                &validated,
                &Command::Permissions { paths: Vec::new() }
            )
            .duration_since(start),
            Duration::from_secs(validated.action_timeout_seconds)
        );
    }

    /// Worker response decoders validate each permitted sanitized report shape.
    #[test]
    fn worker_result_decoders_validate_each_sanitized_report() {
        for state in ["accessible", "denied", "unavailable"] {
            assert!(matches!(
                decode_worker_result(
                    &Command::PrivacyAccess {},
                    &serde_json::to_vec(state).unwrap()
                ),
                Ok(ActionResult::Privacy(actual)) if actual == state
            ));
        }
        assert!(matches!(
            decode_worker_result(&Command::PrivacyAccess {}, b"\"unknown\""),
            Err(Error::Invalid)
        ));
        assert!(matches!(
            decode_worker_result(&Command::PrivacyAccess {}, b"{"),
            Err(Error::ContextJson {
                phase: "privacy_report_decode",
                uncertain: false,
                ..
            })
        ));

        assert!(matches!(
            decode_worker_result(&Command::Permissions { paths: Vec::new() }, b"\"ok\""),
            Ok(ActionResult::Completed)
        ));
        assert!(matches!(
            decode_worker_result(
                &Command::Permissions { paths: Vec::new() },
                b"\"file_busy\""
            ),
            Err(Error::FileBusy)
        ));
        assert!(matches!(
            decode_worker_result(&Command::Permissions { paths: Vec::new() }, b"{"),
            Err(Error::ContextJson {
                phase: "permissions_report_decode",
                uncertain: false,
                ..
            })
        ));

        let shred = Command::Shred {
            paths: vec!["first".into(), "second".into()],
            force: false,
        };
        let valid = br#"{"completed_indices":[0],"failed_indices":[1],"failure_reasons":["busy"]}"#;
        assert!(matches!(
            decode_worker_result(&shred, valid),
            Ok(ActionResult::Shred(report))
                if report.completed_indices == [0]
                    && report.failed_indices == [1]
                    && report.failure_reasons == ["busy"]
        ));
        for invalid in [
            br#"{"completed_indices":[2],"failed_indices":[0]}"#.as_slice(),
            br#"{"completed_indices":[0,0],"failed_indices":[1]}"#.as_slice(),
            br#"{"completed_indices":[0],"failed_indices":[]}"#.as_slice(),
        ] {
            assert!(matches!(
                decode_worker_result(&shred, invalid),
                Err(Error::Unknown)
            ));
        }
        assert!(matches!(
            decode_worker_result(&shred, b"{"),
            Err(Error::ContextJson {
                phase: "worker_report_decode",
                uncertain: true,
                ..
            })
        ));
    }

    /// A same-user socket is insufficient to authenticate a worker channel.
    #[test]
    fn worker_rejects_a_same_user_socket() {
        let (input, _peer) = UnixStream::pair().unwrap();
        assert!(matches!(authorize_worker(&input), Err(Error::Denied)));
    }

    /// Malformed worker inputs fail before touching the filesystem.
    #[test]
    fn worker_input_validation_fails_closed_before_filesystem_operations() {
        let policy: Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        let valid_work = |command| Work {
            policy: policy.clone(),
            command,
            client_pid: 1,
            scope: None,
        };
        assert!(matches!(
            run_worker_with(0, policy.gid, b"{}".as_slice(), Vec::new()),
            Err(Error::Denied)
        ));
        assert!(matches!(
            run_worker_with(policy.uid, policy.gid, b"{".as_slice(), Vec::new()),
            Err(Error::ContextJson {
                phase: "worker_decode",
                ..
            })
        ));
        assert!(matches!(
            run_worker_with(
                policy.uid,
                policy.gid,
                vec![0; MAX_FRAME + 1].as_slice(),
                Vec::new()
            ),
            Err(Error::Capacity)
        ));

        let wrong_identity = Work {
            policy: policy.clone(),
            command: Command::PrivacyAccess {},
            client_pid: 1,
            scope: None,
        };
        assert!(matches!(
            run_worker_with(
                policy.uid + 1,
                policy.gid,
                serde_json::to_vec(&wrong_identity).unwrap().as_slice(),
                Vec::new()
            ),
            Err(Error::Denied)
        ));

        for command in [
            Command::Logout {},
            Command::Shred {
                paths: Vec::new(),
                force: false,
            },
            Command::Permissions { paths: Vec::new() },
            Command::Shred {
                paths: vec!["/Users/alice/file".into(); MAX_SELECTED_PATHS + 1],
                force: false,
            },
            Command::Permissions {
                paths: vec!["/Users/alice/file".into(); MAX_SELECTED_PATHS + 1],
            },
        ] {
            let work = valid_work(command);
            assert!(matches!(
                run_worker_with(
                    policy.uid,
                    policy.gid,
                    serde_json::to_vec(&work).unwrap().as_slice(),
                    Vec::new()
                ),
                Err(Error::Invalid | Error::Denied)
            ));
        }
    }

    /// Oversized worker input is refused before a child process is spawned.
    #[test]
    fn oversized_worker_payload_is_rejected_without_spawning_a_process() {
        let policy: Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        let validated = ValidatedPolicy::try_from(policy).unwrap();
        let command = Command::Permissions {
            paths: vec!["x".repeat(MAX_FRAME + 1)],
        };
        assert!(matches!(
            worker(&validated, &command, &AtomicBool::new(false), 1, None, None),
            Err(Error::Capacity)
        ));
    }

    /// Supervision invokes the injected inert worker and validates its reports.
    #[test]
    fn worker_runs_only_the_injected_inert_process_and_validates_its_reports() {
        let policy: Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        let validated = ValidatedPolicy::try_from(policy).unwrap();
        let stop = AtomicBool::new(false);
        let (directory, executable) = inert_worker("printf '%s' '\"ok\"'\n");
        let permission = worker_with_executable(
            &validated,
            &Command::Permissions {
                paths: vec!["/Users/alice/fixture".into()],
            },
            &stop,
            1,
            None,
            None,
            WorkerProcess {
                executable: Some(&executable),
                credentials: WorkerCredentials::Keep,
            },
        );
        assert!(matches!(permission, Ok(ActionResult::Completed)));
        drop(directory);

        let (directory, executable) = inert_worker("printf '%s' '\"accessible\"'\n");
        let privacy = worker_with_executable(
            &validated,
            &Command::PrivacyAccess {},
            &stop,
            1,
            None,
            None,
            WorkerProcess {
                executable: Some(&executable),
                credentials: WorkerCredentials::Keep,
            },
        );
        assert!(matches!(
            privacy,
            Ok(ActionResult::Privacy(state)) if state == "accessible"
        ));
        drop(directory);

        let (directory, executable) =
            inert_worker("printf '%s' '{\"completed_indices\":[0],\"failed_indices\":[]}'\n");
        let shred = worker_with_executable(
            &validated,
            &Command::Shred {
                paths: vec!["/Users/alice/fixture".into()],
                force: false,
            },
            &stop,
            1,
            None,
            None,
            WorkerProcess {
                executable: Some(&executable),
                credentials: WorkerCredentials::Keep,
            },
        );
        assert!(matches!(
            shred,
            Ok(ActionResult::Shred(report)) if report.completed_indices == [0]
        ));
        drop(directory);

        let (directory, executable) = inert_worker("exit 7\n");
        assert!(matches!(
            worker_with_executable(
                &validated,
                &Command::Permissions {
                    paths: vec!["/Users/alice/fixture".into()],
                },
                &stop,
                1,
                None,
                None,
                WorkerProcess {
                    executable: Some(&executable),
                    credentials: WorkerCredentials::Keep,
                },
            ),
            Err(Error::WorkerExit {
                phase: "filesystem_worker",
                status: Some(7)
            })
        ));
        drop(directory);
    }

    /// Permission workers inspect only private fixtures and do not modify them.
    #[test]
    fn permission_worker_checks_only_private_fixtures_without_modifying_them() {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let file = directory.path().join("permission-fixture");
        std::fs::write(&file, b"unchanged test fixture").unwrap();
        let policy = test_policy_at(directory.path());
        let work = Work {
            policy: policy.clone(),
            command: Command::Permissions {
                paths: vec![file.to_string_lossy().into_owned()],
            },
            client_pid: 1,
            scope: None,
        };
        let mut output = Vec::new();
        run_worker_with(
            policy.uid,
            policy.gid,
            serde_json::to_vec(&work).unwrap().as_slice(),
            &mut output,
        )
        .unwrap();
        assert_eq!(serde_json::from_slice::<String>(&output).unwrap(), "ok");
        assert_eq!(std::fs::read(&file).unwrap(), b"unchanged test fixture");

        let missing = Work {
            policy: policy.clone(),
            command: Command::Permissions {
                paths: vec![
                    directory
                        .path()
                        .join("missing")
                        .to_string_lossy()
                        .into_owned(),
                ],
            },
            client_pid: 1,
            scope: None,
        };
        let mut output = Vec::new();
        run_worker_with(
            policy.uid,
            policy.gid,
            serde_json::to_vec(&missing).unwrap().as_slice(),
            &mut output,
        )
        .unwrap();
        assert_eq!(
            serde_json::from_slice::<String>(&output).unwrap(),
            "io_error"
        );
    }

    /// The worker confines shredding to the explicitly selected fixture.
    #[test]
    fn worker_shreds_only_its_selected_synthetic_fixture() {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let selected = directory.path().join("selected");
        let untouched = directory.path().join("untouched");
        std::fs::write(&selected, b"synthetic fixture").unwrap();
        std::fs::write(&untouched, b"unchanged").unwrap();
        let policy = test_policy_at(directory.path());
        let work = Work {
            policy: policy.clone(),
            command: Command::Shred {
                paths: vec![selected.to_string_lossy().into_owned()],
                force: false,
            },
            client_pid: std::process::id(),
            scope: None,
        };
        let mut output = Vec::new();
        run_worker_with(
            policy.uid,
            policy.gid,
            serde_json::to_vec(&work).unwrap().as_slice(),
            &mut output,
        )
        .unwrap();
        let report: filesystem::ShredReport = serde_json::from_slice(&output).unwrap();
        assert_eq!(report.completed_indices, [0]);
        assert!(report.failed_indices.is_empty());
        assert!(!selected.exists());
        assert_eq!(std::fs::read(untouched).unwrap(), b"unchanged");
    }

    /// A locked fixture is reported without writing to it.
    #[test]
    fn permission_worker_reports_a_locked_fixture_without_writing() {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let file = directory.path().join("locked");
        std::fs::write(&file, b"unchanged").unwrap();
        let held = std::fs::File::open(&file).unwrap();
        assert_eq!(
            // SAFETY: held is a live descriptor and the lock is nonblocking.
            unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
            0
        );
        let policy = test_policy_at(directory.path());
        let work = Work {
            policy: policy.clone(),
            command: Command::Permissions {
                paths: vec![file.to_string_lossy().into_owned()],
            },
            client_pid: std::process::id(),
            scope: None,
        };
        let bytes = serde_json::to_vec(&work).unwrap();
        for expected in ["file_busy", "ok"] {
            let mut output = Vec::new();
            run_worker_with(policy.uid, policy.gid, bytes.as_slice(), &mut output).unwrap();
            assert_eq!(serde_json::from_slice::<String>(&output).unwrap(), expected);
            assert_eq!(std::fs::read(&file).unwrap(), b"unchanged");
            // SAFETY: held remains live for both iterations.
            assert_eq!(unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_UN) }, 0);
        }
    }

    /// Privacy workers report access without reading or changing fixture files.
    #[test]
    fn privacy_worker_reports_access_without_reading_or_changing_fixture_files() {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let safari = directory.path().join("Library/Safari");
        std::fs::create_dir_all(&safari).unwrap();
        let fixture = safari.join("fixture");
        std::fs::write(&fixture, b"private fixture content").unwrap();
        let mut policy = test_policy_at(directory.path());
        let work = Work {
            policy: policy.clone(),
            command: Command::PrivacyAccess {},
            client_pid: 1,
            scope: None,
        };
        let mut output = Vec::new();
        run_worker_with(
            policy.uid,
            policy.gid,
            serde_json::to_vec(&work).unwrap().as_slice(),
            &mut output,
        )
        .unwrap();
        assert_eq!(
            serde_json::from_slice::<String>(&output).unwrap(),
            "accessible"
        );
        assert_eq!(std::fs::read(fixture).unwrap(), b"private fixture content");

        let unavailable =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        policy.filesystem_roots = vec![unavailable.path().to_owned()];
        let work = Work {
            policy: policy.clone(),
            command: Command::PrivacyAccess {},
            client_pid: 1,
            scope: None,
        };
        let mut output = Vec::new();
        run_worker_with(
            policy.uid,
            policy.gid,
            serde_json::to_vec(&work).unwrap().as_slice(),
            &mut output,
        )
        .unwrap();
        assert_eq!(
            serde_json::from_slice::<String>(&output).unwrap(),
            "unavailable"
        );
    }

    /// Report write errors retain their phase and whether side effects are uncertain.
    #[test]
    fn worker_report_write_failures_keep_their_phase_and_certainty() {
        /// Simulate a report destination that fails on every write.
        struct BrokenPipe;
        impl Write for BrokenPipe {
            /// Reject every report write with a broken-pipe error.
            fn write(&mut self, _: &[u8]) -> std::io::Result<usize> {
                Err(std::io::Error::from(std::io::ErrorKind::BrokenPipe))
            }

            /// Flush has no buffered data to process.
            fn flush(&mut self) -> std::io::Result<()> {
                Ok(())
            }
        }

        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let policy = test_policy_at(directory.path());
        let work = Work {
            policy: policy.clone(),
            command: Command::PrivacyAccess {},
            client_pid: 1,
            scope: None,
        };
        assert!(matches!(
            run_worker_with(
                policy.uid,
                policy.gid,
                serde_json::to_vec(&work).unwrap().as_slice(),
                BrokenPipe
            ),
            Err(Error::ContextJson {
                phase: "privacy_report_encode",
                uncertain: false,
                ..
            })
        ));
    }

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

    /// Spawn a long-lived inert child for cancellation and cleanup tests.
    fn sleeping_child() -> Child {
        Process::new("/bin/sleep")
            .arg("30")
            .stdin(Stdio::piped())
            .spawn()
            .unwrap()
    }

    /// Scope a non-root development policy to the supplied fixture directory.
    fn test_policy_at(root: &std::path::Path) -> Policy {
        // SAFETY: geteuid/getegid read the test process identity without side effects.
        let (uid, gid) = unsafe { (libc::geteuid(), libc::getegid()) };
        assert_ne!(uid, 0, "Never run action tests as root");
        let mut policy: Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        policy.uid = uid;
        policy.gid = gid;
        policy.filesystem_roots = vec![root.to_owned()];
        policy
    }

    /// Create a private test worker that consumes input before running its body.
    fn inert_worker(body: &str) -> (tempfile::TempDir, std::path::PathBuf) {
        use std::os::unix::fs::PermissionsExt;
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let executable = directory.path().join("inert-worker");
        std::fs::write(
            &executable,
            format!("#!/bin/sh\n/bin/cat >/dev/null\n{body}"),
        )
        .unwrap();
        std::fs::set_permissions(&executable, std::fs::Permissions::from_mode(0o700)).unwrap();
        (directory, executable)
    }

    /// Spawn a fixture process with explicitly supplied input and output streams.
    fn child(program: &str, arguments: &[&str], stdin: Stdio, stdout: Stdio) -> Child {
        Process::new(program)
            .args(arguments)
            .stdin(stdin)
            .stdout(stdout)
            .stderr(Stdio::null())
            .spawn()
            .unwrap()
    }

    /// Connect a fixture child's standard input to one end of a socket pair.
    fn socket_child(program: &str, arguments: &[&str]) -> (Child, UnixStream) {
        let (parent, input) = UnixStream::pair().unwrap();
        (
            child(
                program,
                arguments,
                Stdio::from(OwnedFd::from(input)),
                Stdio::null(),
            ),
            parent,
        )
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

    /// Worker reports remain bounded and are decoded only after successful reads.
    #[test]
    fn worker_reports_are_bounded_and_decode_only_after_successful_reads() {
        let mut valid = child(
            "/usr/bin/printf",
            &["fixture report"],
            Stdio::null(),
            Stdio::piped(),
        );
        valid.wait().unwrap();
        assert_eq!(
            read_worker_report(&mut valid, false).unwrap(),
            b"fixture report"
        );

        let mut missing = child("/usr/bin/true", &[], Stdio::null(), Stdio::null());
        missing.wait().unwrap();
        assert!(matches!(
            read_worker_report(&mut missing, false),
            Err(Error::Invalid)
        ));
        assert!(matches!(
            read_worker_report(&mut missing, true),
            Err(Error::Unknown)
        ));

        let mut large = child(
            "/usr/bin/head",
            &["-c", "4097", "/dev/zero"],
            Stdio::null(),
            Stdio::piped(),
        );
        large.wait().unwrap();
        assert!(matches!(
            read_worker_report(&mut large, false),
            Err(Error::Invalid)
        ));
        let mut uncertain = child(
            "/usr/bin/head",
            &["-c", "4097", "/dev/zero"],
            Stdio::null(),
            Stdio::piped(),
        );
        uncertain.wait().unwrap();
        assert!(matches!(
            read_worker_report(&mut uncertain, true),
            Err(Error::Unknown)
        ));
    }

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

    /// A cancelled preflight does not create a worker process.
    #[test]
    fn cancelled_preflight_never_starts_a_worker() {
        let result = check_execution(
            Instant::now() + Duration::from_secs(30),
            &AtomicBool::new(false),
            Some(&AtomicBool::new(true)),
            "filesystem_worker_start",
        );
        assert!(matches!(
            result,
            Err(Error::Cancelled {
                phase: "filesystem_worker_start"
            })
        ));
    }

    /// Cancellation is checked before power commands or worker side effects.
    #[test]
    fn action_dispatch_cancels_before_power_or_worker_side_effects() {
        let mut policy: Policy = serde_json::from_str(include_str!(
            "../tests/fixtures/development-policy.test.json"
        ))
        .unwrap();
        policy.allow_shutdown = true;
        policy.allow_hibernate = true;
        let validated = ValidatedPolicy::try_from(policy).unwrap();
        let stop = AtomicBool::new(true);
        for command in [
            Command::Shutdown {},
            Command::Hibernate {},
            Command::Shred {
                paths: vec!["/Users/alice/fixture".into()],
                force: false,
            },
        ] {
            let result = execute(&validated, &command, &stop, 1, None, None);
            assert!(matches!(
                result,
                Err(Error::Cancelled {
                    phase: "system_command_start" | "filesystem_worker_start"
                })
            ));
        }
        for command in [
            Command::Permissions {
                paths: vec!["/Users/alice/fixture".into()],
            },
            Command::PrivacyAccess {},
        ] {
            assert!(matches!(
                execute(&validated, &command, &stop, 1, None, None),
                Err(Error::Busy)
            ));
        }

        for command in [
            Command::Login { health_only: false },
            Command::Status {},
            Command::Exit {},
            Command::Logout {},
            Command::Version {},
            Command::Help {},
        ] {
            assert!(matches!(
                execute(&validated, &command, &AtomicBool::new(false), 1, None, None),
                Err(Error::Denied)
            ));
        }
    }

    /// Inert system commands exercise supervision and failure propagation safely.
    #[test]
    fn system_command_supervision_uses_inert_commands_and_preserves_failures() {
        assert!(matches!(
            system_command("/usr/bin/true", &[], &AtomicBool::new(false)),
            Ok(Outcome::Submitted)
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
}
