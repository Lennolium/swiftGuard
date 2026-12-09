//! Supervise privileged responses and isolated filesystem workers.

use crate::policy::{MAX_SELECTED_PATHS, Policy, ValidatedPolicy};
use crate::protocol::{Command, MAX_FRAME};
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
                    Error::Capacity => Self::Capacity,
                    Error::SizeLimit => Self::SizeLimit,
                    Error::EntryLimit => Self::EntryLimit,
                    Error::DepthLimit => Self::DepthLimit,
                    _ => Self::Denied,
                }
            }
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

/// Run a sanitized, time-limited power command and report submission only.
fn system_command(program: &str, arguments: &[&str], stop: &AtomicBool) -> Result<ActionResult> {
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
        Ok(ActionResult::Submitted)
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
            system_command("/sbin/shutdown", &["-h", "now"], stop)
        }
        Command::Hibernate {} if policy.allow_hibernate => {
            system_command("/usr/bin/pmset", &["sleepnow"], stop)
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
        Some(path) => path,
        None => {
            let path = std::path::Path::new(crate::trust::HELPER);
            filesystem::immutable_installation(path)?;
            check_execution(deadline, stop, cancel, "filesystem_worker_start")?;
            path
        }
    };
    let (mut parent_input, child_input) = UnixStream::pair()?;
    let mut process = worker_process(executable, child_input, policy, process_config.credentials);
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
    let (uid, gid) = (
        rustix::process::geteuid().as_raw(),
        rustix::process::getegid().as_raw(),
    );
    run_worker_with(uid, gid, std::io::stdin(), std::io::stdout())
}

/// Require the worker input socket to belong to its root parent process.
fn authorize_worker(stream: &impl AsRawFd) -> Result<()> {
    let peer = crate::identity::peer(stream).map_err(|_| Error::Denied)?;
    let parent = rustix::process::getppid()
        .ok_or(Error::Denied)?
        .as_raw_pid();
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

/// Decode and validate untrusted worker input without touching selected files.
#[cfg(fuzzing)]
pub(crate) fn fuzz_worker_input(bytes: &[u8]) {
    let Ok(work) = serde_json::from_slice::<Work>(bytes) else {
        return;
    };
    if let Ok(policy) = ValidatedPolicy::try_from(work.policy) {
        let _ = validate_worker_paths(&policy, &work.command, work.scope.as_ref());
    }
}

/// Decode an untrusted worker report against an untrusted original command.
#[cfg(fuzzing)]
pub(crate) fn fuzz_worker_report(command: &[u8], output: &[u8]) {
    if let Ok(command) = serde_json::from_slice::<Command>(command)
        && let Ok(ActionResult::Shred(report)) = decode_worker_result(&command, output)
        && let Command::Shred { paths, .. } = &command
    {
        assert_eq!(
            report.completed_indices.len() + report.failed_indices.len(),
            paths.len()
        );
    }
}

#[cfg(test)]
#[path = "actions/tests.rs"]
mod tests;
