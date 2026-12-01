//! Run the authenticated helper service and supervise client requests.

use crate::filesystem::{open_absolute, open_at, unlink_at};
use crate::journal::{Journal, full_sync};
use crate::policy::{Policy, RUNTIME, STATE, ValidatedPolicy};
use crate::protocol::{self, Command, Outcome, Request, Response};
use crate::{Error, Result, actions, identity, logging};
use serde_json::json;
use std::collections::HashSet;
use std::ffi::{CString, OsStr};
use std::fs::{File, Permissions};
use std::io;
use std::os::fd::AsRawFd;
use std::os::unix::fs::{FileTypeExt, MetadataExt, PermissionsExt};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::{Duration, Instant};

/// Bound connection idle time, including the total lifetime of health sessions.
fn connection_idle(logged_in: bool, health_elapsed: Option<Duration>) -> Result<Duration> {
    if !logged_in {
        return Ok(protocol::FRAME_TIMEOUT);
    }
    match health_elapsed {
        Some(elapsed) => Duration::from_secs(600)
            .checked_sub(elapsed)
            .filter(|remaining| !remaining.is_zero())
            .map(|remaining| remaining.min(Duration::from_secs(90)))
            .ok_or(Error::Denied),
        None => Ok(Duration::from_secs(30)),
    }
}

/// Own the service lock and remove only the socket originally created by this instance.
struct Runtime {
    directory: File,
    _lock: File,
    socket: std::path::PathBuf,
    socket_inode: u64,
}

impl Drop for Runtime {
    /// Remove the socket only if it is still the one this instance created.
    fn drop(&mut self) {
        match std::fs::symlink_metadata(&self.socket) {
            Ok(metadata)
                if metadata.ino() == self.socket_inode && metadata.file_type().is_socket() =>
            {
                if unlink_at(&self.directory, OsStr::new("helper.sock"), false).is_err() {
                    logging::event("socket_cleanup_failed");
                }
            }
            _ => logging::event("socket_identity_changed"),
        }
    }
}

/// Create a validated private runtime, exclusive lock, journal and listener.
fn runtime(
    path: &Path,
    policy: &Policy,
    privileged: bool,
) -> Result<(Runtime, UnixListener, Journal)> {
    // SAFETY: geteuid has no preconditions or side effects.
    let owner = unsafe { libc::geteuid() };
    if privileged {
        let parent = open_absolute(
            Path::new(RUNTIME).parent().ok_or(Error::Invalid)?,
            true,
            Some(0),
        )?;
        let name = CString::new("helper-run").map_err(|_| Error::Invalid)?;
        // SAFETY: Name and directory fd are valid; an existing entry is verified below.
        if unsafe { libc::mkdirat(parent.as_raw_fd(), name.as_ptr(), 0o755) } != 0
            && io::Error::last_os_error().kind() != io::ErrorKind::AlreadyExists
        {
            return Err(io::Error::last_os_error().into());
        }
    }
    let absolute_path = if path.is_absolute() {
        path.to_owned()
    } else if !privileged {
        std::env::current_dir()?.join(path)
    } else {
        return Err(Error::Invalid);
    };
    let directory = open_absolute(
        &absolute_path,
        true,
        if privileged { Some(0) } else { None },
    )?;
    let metadata = directory.metadata()?;
    if metadata.uid() != owner || metadata.mode() & 0o022 != 0 {
        return Err(Error::Denied);
    }
    if privileged {
        // launchd's private umask must not prevent the authorized user reaching the socket.
        directory.set_permissions(Permissions::from_mode(0o755))?;
    }
    let lock = open_at(
        &directory,
        OsStr::new("service.lock"),
        libc::O_RDWR | libc::O_CREAT,
        0o600,
    )?;
    trusted_file(&lock, owner)?;
    // SAFETY: flock operates on a live, owned lock file; nonblocking prevents duplicate services.
    if unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
        return Err(Error::Busy);
    }
    let state = if privileged {
        let parent = open_absolute(
            Path::new(STATE).parent().ok_or(Error::Invalid)?,
            true,
            Some(0),
        )?;
        let name = CString::new("helper-state").map_err(|_| Error::Invalid)?;
        // SAFETY: The root-controlled parent and fixed entry name are valid.
        if unsafe { libc::mkdirat(parent.as_raw_fd(), name.as_ptr(), 0o700) } != 0
            && io::Error::last_os_error().kind() != io::ErrorKind::AlreadyExists
        {
            return Err(io::Error::last_os_error().into());
        }
        let state = open_absolute(Path::new(STATE), true, Some(0))?;
        let metadata = state.metadata()?;
        if metadata.uid() != 0 || metadata.mode() & 0o077 != 0 {
            return Err(Error::Denied);
        }
        parent.sync_all()?;
        state
    } else {
        directory.try_clone()?
    };
    let file = open_at(
        &state,
        OsStr::new("requests.journal"),
        libc::O_RDWR | libc::O_CREAT,
        0o600,
    )?;
    trusted_file(&file, owner)?;
    let journal = Journal::open(file)?;
    state.sync_all()?;
    let journal_file = open_at(&state, OsStr::new("requests.journal"), libc::O_RDONLY, 0)?;
    full_sync(&journal_file)?;
    let socket = path.join("helper.sock");
    match std::fs::symlink_metadata(&socket) {
        Ok(metadata) if metadata.file_type().is_socket() && metadata.uid() == policy.uid => {
            unlink_at(&directory, OsStr::new("helper.sock"), false)?;
        }
        Ok(_) => return Err(Error::Denied),
        Err(error) if error.kind() == io::ErrorKind::NotFound => {}
        Err(error) => return Err(error.into()),
    }
    let listener = UnixListener::bind(&socket)?;
    let inode = std::fs::symlink_metadata(&socket)?.ino();
    let runtime = Runtime {
        directory,
        _lock: lock,
        socket,
        socket_inode: inode,
    };
    std::fs::set_permissions(&runtime.socket, Permissions::from_mode(0o600))?;
    if privileged {
        let name = CString::new(runtime.socket.as_os_str().as_encoded_bytes())
            .map_err(|_| Error::Invalid)?;
        // SAFETY: The root-controlled runtime directory prevents socket path substitution.
        if unsafe { libc::chown(name.as_ptr(), policy.uid, policy.gid) } != 0 {
            return Err(io::Error::last_os_error().into());
        }
    }
    listener.set_nonblocking(true)?;
    Ok((runtime, listener, journal))
}

/// Require a private, single-link regular file owned by the expected user.
fn trusted_file(file: &File, owner: u32) -> Result<()> {
    let metadata = file.metadata()?;
    if !metadata.is_file()
        || metadata.uid() != owner
        || metadata.mode() & 0o077 != 0
        || metadata.nlink() != 1
    {
        return Err(Error::Denied);
    }
    Ok(())
}

/// Track active work and priority requests under the action gate mutex.
#[derive(Default)]
struct ActionState {
    active: bool,
    cancel_check: Option<Arc<AtomicBool>>,
    priority_waiting: bool,
}

/// Serialize actions and permit an action to preempt a read-only check.
#[derive(Default)]
struct ActionGate {
    state: Mutex<ActionState>,
    released: Condvar,
}

/// Release action occupancy on drop, including during unwinding.
struct ActionPermit<'a> {
    gate: &'a ActionGate,
    cancel_check: Option<Arc<AtomicBool>>,
}

impl ActionGate {
    /// Reserve exclusive work, bounding the wait for preempted checks.
    fn acquire(&self, permissions: bool) -> Result<ActionPermit<'_>> {
        let mut state = self.state.lock().map_err(|_| Error::Denied)?;
        if state.priority_waiting {
            return Err(Error::Busy);
        }
        if state.active {
            if permissions {
                return Err(Error::Busy);
            }
            let cancel = state.cancel_check.as_ref().ok_or(Error::Busy)?;
            cancel.store(true, Ordering::Release);
            state.priority_waiting = true;
            // Reserve the next slot while the read-only worker is killed and reaped.
            let (next, _) = self
                .released
                .wait_timeout_while(state, Duration::from_secs(2), |state| state.active)
                .map_err(|_| Error::Denied)?;
            state = next;
            state.priority_waiting = false;
            if state.active {
                return Err(Error::Busy);
            }
        }
        state.active = true;
        state.cancel_check = permissions.then(|| Arc::new(AtomicBool::new(false)));
        Ok(ActionPermit {
            gate: self,
            cancel_check: state.cancel_check.clone(),
        })
    }
}

impl Drop for ActionPermit<'_> {
    /// Release occupancy and notify waiters unless the gate is poisoned.
    fn drop(&mut self) {
        match self.gate.state.lock() {
            Ok(mut state) => {
                state.active = false;
                state.cancel_check = None;
                self.gate.released.notify_all();
            }
            Err(_) => logging::event("action_gate_poisoned"),
        }
    }
}

/// Shared validated policy, durable replay journal and service lifecycle state.
struct Service {
    policy: ValidatedPolicy,
    session: Option<crate::session::RuntimeIdentity>,
    simulation: bool,
    journal: Mutex<Journal>,
    action: ActionGate,
    stop: Arc<AtomicBool>,
}

/// Convert worker results to protocol outcomes without claiming partial work succeeded.
fn action_response(result: actions::ActionResult) -> Result<(Outcome, serde_json::Value)> {
    match result {
        actions::ActionResult::Submitted => Ok((Outcome::Submitted, json!({}))),
        actions::ActionResult::Completed => Ok((Outcome::Completed, json!({}))),
        actions::ActionResult::Privacy(state) => Ok((Outcome::Completed, json!({"access": state}))),
        actions::ActionResult::Shred(report) => {
            let outcome = if report.failed_indices.is_empty() {
                Outcome::Completed
            } else {
                Outcome::Unknown
            };
            let data = serde_json::to_value(report).map_err(|source| Error::ContextJson {
                phase: "response_encode",
                source,
                uncertain: true,
            })?;
            Ok((outcome, data))
        }
    }
}

impl Service {
    /// Enforce policy and durable replay protection before dispatching an action.
    fn dispatch(&self, request: &Request, client_pid: u32) -> Result<(Outcome, serde_json::Value)> {
        let filesystem_snapshot = match &request.command {
            Command::Shred { .. } | Command::Permissions { .. } | Command::PrivacyAccess {} => self
                .session
                .as_ref()
                .map(crate::session::RuntimeIdentity::snapshot)
                .transpose()?,
            _ => None,
        };
        let policy = filesystem_snapshot
            .as_ref()
            .map_or(self.policy.as_policy(), |snapshot| &snapshot.policy);
        let validated_snapshot = filesystem_snapshot
            .as_ref()
            .map(|snapshot| ValidatedPolicy::try_from(snapshot.policy.clone()))
            .transpose()?;
        let action_policy = validated_snapshot.as_ref().unwrap_or(&self.policy);
        let capabilities = json!({
            "commands": protocol::COMMANDS,
            "shutdown": self.policy.allow_shutdown,
            "hibernate": self.policy.allow_hibernate,
            "filesystem": !self.policy.filesystem_roots.is_empty(),
            "exit": self.policy.allow_exit,
            "filevault": false,
            "force_shred": true,
            "shred_report": true,
            "permissions_preemption": true,
            "privacy_access_probe": true,
        });
        match &request.command {
            Command::Login { .. } | Command::Status {} => {
                let journal = self.journal.lock().map_err(|_| Error::Denied)?;
                Ok((
                    Outcome::Completed,
                    json!({
                        "version": env!("SWIFTGUARD_VERSION"),
                        "build": env!("SWIFTGUARD_BUILD"), "simulation": self.simulation,
                        "identity": &self.policy.identity, "capabilities": capabilities,
                        "ready": !self.stop.load(Ordering::Acquire)
                            && journal.available(),
                        "journal": {
                            "capacity": crate::journal::MAX_RECORDS,
                            "used": journal.used(),
                            "remaining": journal.remaining(),
                            "warning": journal.warning(),
                        },
                        "hibernate_semantics": "pmset_sleepnow",
                    }),
                ))
            }
            Command::Version {} => Ok((
                Outcome::Completed,
                json!({
                    "version": env!("SWIFTGUARD_VERSION"),
                    "build": env!("SWIFTGUARD_BUILD"),
                }),
            )),
            Command::Help {} => Ok((Outcome::Completed, capabilities)),
            Command::Logout {} => Ok((Outcome::Completed, json!({}))),
            command => {
                match command {
                    Command::Shutdown {} if self.policy.allow_shutdown => {}
                    Command::Hibernate {} if self.policy.allow_hibernate => {}
                    Command::Exit {} if self.policy.allow_exit => {}
                    Command::PrivacyAccess {} => {}
                    Command::Shred { paths, .. } | Command::Permissions { paths }
                        if paths.iter().all(|p| policy.permits_path(Path::new(p))) => {}
                    _ => return Err(Error::Denied),
                }
                let permit = self.action.acquire(matches!(
                    command,
                    Command::Permissions { .. } | Command::PrivacyAccess {}
                ))?;
                if self.stop.load(Ordering::Acquire) {
                    return Err(Error::Denied);
                }
                if command.requires_journal() {
                    self.journal
                        .lock()
                        .map_err(|_| Error::Denied)?
                        .reserve(&request.id)?;
                }
                if matches!(command, Command::Exit {}) {
                    return Ok((Outcome::Completed, json!({})));
                }
                if self.simulation {
                    return Ok((Outcome::Simulated, json!({"execution": "not_attempted"})));
                }
                if self.stop.load(Ordering::Acquire) {
                    return Err(Error::Unknown);
                }
                let result = actions::execute(
                    action_policy,
                    command,
                    &self.stop,
                    client_pid,
                    filesystem_snapshot.as_ref().map(|snapshot| &snapshot.scope),
                    permit.cancel_check.as_deref(),
                )?;
                action_response(result)
            }
        }
    }

    /// Authenticate and process bounded, correlated requests on one connection.
    fn connection(&self, mut stream: UnixStream) -> Result<()> {
        let peer = identity::authorize_with_stop(&stream, &self.policy, &self.stop)?;
        let mut signing = if !self.simulation
            && matches!(
                self.policy.identity,
                crate::policy::Identity::PinnedCode { .. }
            ) {
            let signing = crate::signing::Connection::new()
                .map_err(|error| error.context("signing_challenge"))?;
            protocol::write_frame(&mut stream, &signing.challenge()?)?;
            Some(signing)
        } else {
            None
        };
        let mut logged_in = false;
        let mut health_started: Option<Instant> = None;
        let mut seen = HashSet::new();
        for _ in 0..256 {
            if self.stop.load(Ordering::Acquire) {
                break;
            }
            let frame = protocol::read_frame(
                &mut stream,
                connection_idle(logged_in, health_started.map(|start| start.elapsed()))?,
            )?;
            let signature_started = Instant::now();
            let (request, request_key): (Request, _) = if let Some(signing) = &mut signing {
                let (request, key) = signing
                    .verify(&frame)
                    .map_err(|error| error.context("request_signature"))?;
                (request, Some(key))
            } else {
                (
                    serde_json::from_slice(&frame).map_err(|source| Error::ContextJson {
                        phase: "request_decode",
                        source,
                        uncertain: false,
                    })?,
                    None,
                )
            };
            request.validate()?;
            let timed = matches!(
                request.command,
                Command::Login { .. } | Command::Status {} | Command::PrivacyAccess {}
            );
            if timed {
                logging::debug(&format!(
                    "request_timing command={} phase=signature elapsed_ms={:.1}",
                    request.command.name(),
                    signature_started.elapsed().as_secs_f64() * 1000.0
                ));
            }
            let identity_started = Instant::now();
            let authorized = identity::authorize_with_stop(&stream, &self.policy, &self.stop);
            if timed {
                logging::debug(&format!(
                    "request_timing command={} phase=client_identity elapsed_ms={:.1} success={}",
                    request.command.name(),
                    identity_started.elapsed().as_secs_f64() * 1000.0,
                    authorized.is_ok()
                ));
            }
            authorized?;
            connection_idle(logged_in, health_started.map(|start| start.elapsed()))?;
            if !logged_in && !matches!(request.command, Command::Login { .. }) {
                return Err(Error::Denied);
            }
            if health_started.is_some()
                && !matches!(
                    request.command,
                    Command::Status {} | Command::Version {} | Command::Logout {}
                )
            {
                return Err(Error::Denied);
            }
            if let Some(key) = request_key
                && !logged_in
            {
                crate::signing::Store::open()
                    .and_then(|store| store.authorize(self.policy.uid, &key))
                    .map_err(|error| error.context("request_key_enrollment"))?;
            }
            let dispatch_started = Instant::now();
            let result = if !seen.insert(request.id.clone()) {
                Err(Error::Replay)
            } else if logged_in && matches!(request.command, Command::Login { .. }) {
                Err(Error::Invalid)
            } else {
                self.dispatch(&request, peer.pid())
            };
            if timed {
                logging::debug(&format!(
                    "request_timing command={} phase=dispatch elapsed_ms={:.1} success={}",
                    request.command.name(),
                    dispatch_started.elapsed().as_secs_f64() * 1000.0,
                    result.is_ok()
                ));
            }
            let response = match result {
                Ok((outcome, data)) => Response::new(&request, outcome, "ok", data),
                Err(error) => {
                    logging::event(&format!(
                        "{} {} phase={} {}",
                        request.command.name(),
                        error.code(),
                        error.phase().unwrap_or("unspecified"),
                        error.diagnostic()
                    ));
                    let outcome = if error.uncertain() {
                        Outcome::Unknown
                    } else {
                        Outcome::Failed
                    };
                    Response::new(&request, outcome, error.code(), json!({}))
                }
            };
            let written = protocol::write_frame(
                &mut stream,
                &serde_json::to_vec(&response).map_err(|source| Error::ContextJson {
                    phase: "response_encode",
                    source,
                    uncertain: request.command.mutates(),
                })?,
            );
            if matches!(request.command, Command::Exit {}) && response.outcome == Outcome::Completed
            {
                self.stop.store(true, Ordering::Release);
            }
            written?;
            if matches!(request.command, Command::Login { health_only: true })
                && response.outcome == Outcome::Completed
            {
                health_started = Some(Instant::now());
            }
            if request.command.mutates() {
                logging::event(&format!(
                    "{} {:?} id={}",
                    request.command.name(),
                    response.outcome,
                    request.id
                ));
            }
            if matches!(request.command, Command::Logout {} | Command::Exit {}) {
                break;
            }
            logged_in = true;
        }
        Ok(())
    }
}

/// Starts production only from the fixed administrator-approved immutable installation.
///
/// # Errors
/// Rejects missing or unsafe trust pins, invalid installed code or ineligible sessions.
/// Production mode never falls back to same-user development trust.
pub fn serve_production() -> Result<()> {
    // SAFETY: geteuid has no preconditions or side effects.
    if unsafe { libc::geteuid() } != 0 {
        return Err(Error::Denied);
    }
    let trust = crate::trust::Trust::load()?;
    trust.verify_installation()?;
    wait_for_approved_console(
        trust.service_uid(),
        crate::session::optional_console_user,
        || thread::sleep(Duration::from_secs(1)),
    )?;
    let session = crate::session::runtime_identity()?.with_production_identity(trust.identity())?;
    let snapshot = session.snapshot()?;
    trust.verify_policy(&snapshot.policy)?;
    if crate::session::optional_console_user()? != Some((snapshot.policy.uid, snapshot.policy.gid))
    {
        return Err(Error::Denied);
    }
    run(snapshot.policy, None, true, Some(session))
}

/// Wait for the approved console UID without treating query errors as absence.
fn wait_for_approved_console(
    approved_uid: u32,
    mut query: impl FnMut() -> Result<Option<(u32, u32)>>,
    mut pause: impl FnMut(),
) -> Result<()> {
    if approved_uid < 501 {
        return Err(Error::Denied);
    }
    let mut waiting_logged = false;
    loop {
        if query()?.is_some_and(|(uid, _)| uid == approved_uid) {
            return Ok(());
        }
        if !waiting_logged {
            logging::event("waiting_for_approved_console");
            waiting_logged = true;
        }
        pause();
    }
}

/// Starts the root service for the authenticated active local console user.
///
/// # Errors
/// Returns an error when there is no eligible local console user or startup fails.
pub fn serve_development() -> Result<()> {
    // SAFETY: geteuid has no preconditions or side effects.
    if unsafe { libc::geteuid() } != 0 {
        return Err(Error::Denied);
    }
    let session = crate::session::runtime_identity()?;
    let snapshot = session.snapshot()?;
    run(snapshot.policy, None, true, Some(session))
}

/// Runs an unprivileged private-directory simulation; actions are never executed.
///
/// # Errors
/// Returns an error for root execution, an invalid policy, or service failures.
pub fn serve(policy: Policy, directory: &Path) -> Result<()> {
    // SAFETY: geteuid has no preconditions or side effects.
    let uid = unsafe { libc::geteuid() };
    if uid == 0 || policy.uid != uid {
        return Err(Error::Denied);
    }
    run(policy, Some(directory), false, None)
}

/// Validate runtime prerequisites and supervise the listener and client threads.
fn run(
    policy: Policy,
    test_directory: Option<&Path>,
    privileged: bool,
    session: Option<crate::session::RuntimeIdentity>,
) -> Result<()> {
    // SAFETY: geteuid has no preconditions or side effects.
    let uid = unsafe { libc::geteuid() };
    if privileged != (uid == 0) {
        return Err(Error::Denied);
    }
    policy.validate()?;
    if privileged && matches!(policy.identity, crate::policy::Identity::PinnedCode { .. }) {
        policy.require_production()?;
    }
    let policy = ValidatedPolicy::try_from(policy)?;
    if privileged {
        let executable = open_absolute(&std::env::current_exe()?, false, Some(0))?;
        let metadata = executable.metadata()?;
        if metadata.uid() != 0 || metadata.mode() & 0o022 != 0 || !metadata.is_file() {
            return Err(Error::Denied);
        }
        for program in [
            policy.allow_shutdown.then_some("/sbin/shutdown"),
            policy.allow_hibernate.then_some("/usr/bin/pmset"),
        ]
        .into_iter()
        .flatten()
        {
            let file = open_absolute(Path::new(program), false, Some(0))?;
            let metadata = file.metadata()?;
            if !metadata.is_file()
                || metadata.uid() != 0
                || metadata.mode() & 0o022 != 0
                || metadata.mode() & 0o111 == 0
            {
                return Err(Error::Denied);
            }
        }
    }
    let (_runtime, listener, journal) = runtime(
        test_directory.unwrap_or(Path::new(RUNTIME)),
        &policy,
        privileged,
    )?;
    let stop = Arc::new(AtomicBool::new(false));
    signal_hook::flag::register(signal_hook::consts::SIGTERM, stop.clone())?;
    signal_hook::flag::register(signal_hook::consts::SIGINT, stop.clone())?;
    let service = Arc::new(Service {
        policy,
        session,
        simulation: !privileged,
        journal: Mutex::new(journal),
        action: ActionGate::default(),
        stop,
    });
    let mut connections: Vec<(thread::JoinHandle<()>, UnixStream)> = Vec::new();
    logging::event(&format!(
        "ready mode={} identity={}",
        if privileged
            && matches!(
                service.policy.identity,
                crate::policy::Identity::PinnedCode { .. }
            )
        {
            "production"
        } else if privileged {
            "development"
        } else {
            "simulation"
        },
        match service.policy.identity {
            crate::policy::Identity::PinnedCode { .. } => "pinned_code",
            crate::policy::Identity::DevelopmentUser { .. } => "development_user",
        }
    ));
    let accepting = (|| -> Result<()> {
        while !service.stop.load(Ordering::Acquire) {
            let mut index = 0;
            while index < connections.len() {
                if connections[index].0.is_finished() {
                    if connections.swap_remove(index).0.join().is_err() {
                        service.stop.store(true, Ordering::Release);
                        return Err(Error::Unknown);
                    }
                } else {
                    index += 1;
                }
            }
            match listener.accept() {
                Ok((stream, _)) => {
                    if connections.len() >= 8 {
                        logging::event("connection_capacity");
                        continue;
                    }
                    let service = service.clone();
                    let control = stream.try_clone()?;
                    let connection = thread::Builder::new()
                        .name("helper-connection".into())
                        .spawn(move || match service.connection(stream) {
                            Ok(()) => {}
                            Err(Error::Io(error))
                                if matches!(
                                    error.kind(),
                                    io::ErrorKind::UnexpectedEof | io::ErrorKind::BrokenPipe
                                ) => {}
                            Err(error) => logging::event(&format!(
                                "connection_{} phase={} {}",
                                error.code(),
                                error.phase().unwrap_or("unspecified"),
                                error.diagnostic()
                            )),
                        })?;
                    connections.push((connection, control));
                }
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => {
                    thread::sleep(Duration::from_millis(20))
                }
                Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                Err(error) => return Err(error.into()),
            }
        }
        Ok(())
    })();
    service.stop.store(true, Ordering::Release);
    for (_, stream) in &connections {
        if let Err(error) = stream.shutdown(std::net::Shutdown::Both)
            && error.kind() != io::ErrorKind::NotConnected
        {
            logging::event("connection_shutdown_failed");
        }
    }
    let deadline = Instant::now() + Duration::from_secs(5);
    while !connections.is_empty() {
        let mut index = 0;
        while index < connections.len() {
            if connections[index].0.is_finished() {
                if connections.swap_remove(index).0.join().is_err() {
                    return Err(Error::Unknown);
                }
            } else {
                index += 1;
            }
        }
        if !connections.is_empty() {
            if Instant::now() >= deadline {
                logging::event("service_shutdown_deadline");
                return Err(Error::Unknown);
            }
            thread::sleep(Duration::from_millis(10));
        }
    }
    accepting
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use std::os::unix::fs::OpenOptionsExt;
    use std::os::unix::fs::PermissionsExt;
    use std::sync::mpsc;

    /// Construct a bounded development policy for the current unprivileged user.
    fn simulation_policy(directory: &Path, allow_shutdown: bool) -> Policy {
        // SAFETY: Identity queries have no preconditions or side effects.
        let (uid, gid) = unsafe { (libc::geteuid(), libc::getegid()) };
        assert_ne!(uid, 0, "Never run the test suite as root");
        Policy {
            version: 1,
            uid,
            gid,
            identity: crate::policy::Identity::DevelopmentUser {
                acknowledge_same_user_trust: true,
            },
            allow_shutdown,
            allow_hibernate: true,
            allow_exit: true,
            filesystem_roots: vec![directory.to_owned()],
            max_bytes: 1024,
            max_entries: 16,
            action_timeout_seconds: 5,
        }
    }

    /// Build a simulated service with a private, persistent fixture journal.
    fn simulation_service(directory: &Path, allow_shutdown: bool) -> Service {
        let policy = simulation_policy(directory, allow_shutdown);
        let journal_file = std::fs::OpenOptions::new()
            .read(true)
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(directory.join("requests.journal"))
            .unwrap();
        Service {
            policy: ValidatedPolicy::try_from(policy).unwrap(),
            session: None,
            simulation: true,
            journal: Mutex::new(Journal::open(journal_file).unwrap()),
            action: ActionGate::default(),
            stop: Arc::new(AtomicBool::new(false)),
        }
    }

    /// Construct a versioned request with a deterministic test identifier.
    fn dispatch_request(id: u64, command: Command) -> Request {
        Request {
            protocol: protocol::VERSION,
            id: format!("{id:032x}"),
            command,
        }
    }

    /// Send a framed request and decode its response within the test deadline.
    fn exchange(stream: &mut UnixStream, request: &Request) -> serde_json::Value {
        protocol::write_frame(stream, &serde_json::to_vec(request).unwrap()).unwrap();
        serde_json::from_slice(&protocol::read_frame(stream, Duration::from_secs(2)).unwrap())
            .unwrap()
    }

    /// Boot waits for the approved UID rather than an unrelated console user.
    #[test]
    fn production_boot_waits_only_for_administrator_approved_uid() {
        let mut queries = [Ok(None), Ok(Some((502, 20))), Ok(Some((501, 20)))].into_iter();
        let mut pauses = 0;
        wait_for_approved_console(
            501,
            || {
                queries
                    .next()
                    .expect("wait must finish at the approved user")
            },
            || pauses += 1,
        )
        .unwrap();
        assert_eq!(pauses, 2);
        assert!(queries.next().is_none());
    }

    /// Console-query faults and invalid approval are not treated as a pending login.
    #[test]
    fn production_boot_does_not_hide_query_faults_or_accept_invalid_approval() {
        let mut pauses = 0;
        assert!(wait_for_approved_console(501, || Err(Error::Denied), || pauses += 1).is_err());
        assert_eq!(pauses, 0);
        assert!(
            wait_for_approved_console(
                500,
                || panic!("invalid approval must not query"),
                || { panic!("invalid approval must not wait") }
            )
            .is_err()
        );
    }

    /// An action preempts an active check and reserves the next gate slot.
    #[test]
    fn actions_preempt_checks_and_reserve_the_next_slot() {
        let gate = ActionGate::default();
        let check = gate.acquire(true).unwrap();
        let cancel = check.cancel_check.as_ref().unwrap().clone();
        let (entered, waiting) = mpsc::channel();
        let (release, released) = mpsc::channel();
        thread::scope(|scope| {
            let action_gate = &gate;
            scope.spawn(move || {
                let action = action_gate.acquire(false).unwrap();
                assert!(action.cancel_check.is_none());
                entered.send(()).unwrap();
                released.recv_timeout(Duration::from_secs(2)).unwrap();
                drop(action);
            });
            let deadline = Instant::now() + Duration::from_secs(1);
            while !cancel.load(Ordering::Acquire) {
                assert!(Instant::now() < deadline);
                thread::yield_now();
            }
            assert!(matches!(gate.acquire(true), Err(Error::Busy)));
            assert!(matches!(gate.acquire(false), Err(Error::Busy)));
            assert!(waiting.try_recv().is_err());
            drop(check);
            waiting.recv_timeout(Duration::from_secs(1)).unwrap();
            assert!(matches!(gate.acquire(true), Err(Error::Busy)));
            release.send(()).unwrap();
        });
        assert!(gate.acquire(true).is_ok());
    }

    /// Checks and actions are mutually exclusive, and actions cannot preempt actions.
    #[test]
    fn checks_and_actions_never_overlap_or_preempt_real_actions() {
        let gate = ActionGate::default();
        let check = gate.acquire(true).unwrap();
        assert!(matches!(gate.acquire(true), Err(Error::Busy)));
        assert!(!check.cancel_check.as_ref().unwrap().load(Ordering::Acquire));
        drop(check);
        let action = gate.acquire(false).unwrap();
        assert!(action.cancel_check.is_none());
        assert!(matches!(gate.acquire(false), Err(Error::Busy)));
        assert!(matches!(gate.acquire(true), Err(Error::Busy)));
        drop(action);
        assert!(gate.acquire(false).is_ok());
    }

    /// Stalled check cleanup has a finite wait and never permits overlapping work.
    #[test]
    fn stalled_check_cleanup_has_a_bounded_wait_without_overlap() {
        let gate = ActionGate::default();
        let check = gate.acquire(true).unwrap();
        let start = Instant::now();
        assert!(matches!(gate.acquire(false), Err(Error::Busy)));
        assert!(start.elapsed() >= Duration::from_secs(2));
        assert!(start.elapsed() < Duration::from_secs(3));
        assert!(check.cancel_check.as_ref().unwrap().load(Ordering::Acquire));
        assert!(matches!(gate.acquire(true), Err(Error::Busy)));
        drop(check);
        assert!(gate.acquire(false).is_ok());
    }

    /// Unwinding a permit releases action occupancy.
    #[test]
    fn unwinding_releases_action_occupancy() {
        let gate = ActionGate::default();
        let result = std::panic::catch_unwind(|| {
            let _action = gate.acquire(false).unwrap();
            panic!("synthetic action unwind");
        });
        assert!(result.is_err());
        assert!(gate.acquire(true).is_ok());
    }

    /// Readiness reflects both service lifecycle and journal availability.
    #[test]
    fn dispatch_readiness_tracks_service_and_journal_state() {
        let directory = tempfile::tempdir_in("target").unwrap();
        let service = simulation_service(directory.path(), true);
        for (id, command) in [
            (1, Command::Login { health_only: false }),
            (2, Command::Status {}),
        ] {
            let (outcome, data) = service.dispatch(&dispatch_request(id, command), 0).unwrap();
            assert_eq!(outcome, Outcome::Completed);
            assert_eq!(data["ready"], true);
            assert_eq!(data["simulation"], true);
            assert_eq!(data["journal"]["used"], 0);
        }

        service.stop.store(true, Ordering::Release);
        let (_, status) = service
            .dispatch(&dispatch_request(3, Command::Status {}), 0)
            .unwrap();
        assert_eq!(status["ready"], false);
        let (outcome, version) = service
            .dispatch(&dispatch_request(4, Command::Version {}), 0)
            .unwrap();
        assert_eq!(outcome, Outcome::Completed);
        assert_eq!(version["version"], env!("SWIFTGUARD_VERSION"));
        let (outcome, help) = service
            .dispatch(&dispatch_request(5, Command::Help {}), 0)
            .unwrap();
        assert_eq!(outcome, Outcome::Completed);
        assert_eq!(help["filevault"], false);
        assert_eq!(
            service
                .dispatch(&dispatch_request(6, Command::Logout {}), 0)
                .unwrap()
                .0,
            Outcome::Completed
        );
    }

    /// Action responses preserve privacy and accurately represent partial shredding.
    #[test]
    fn action_responses_preserve_submission_privacy_and_partial_shred_semantics() {
        assert_eq!(
            action_response(actions::ActionResult::Submitted).unwrap().0,
            Outcome::Submitted
        );
        assert_eq!(
            action_response(actions::ActionResult::Completed).unwrap().0,
            Outcome::Completed
        );
        let (outcome, privacy) =
            action_response(actions::ActionResult::Privacy("denied".into())).unwrap();
        assert_eq!(outcome, Outcome::Completed);
        assert_eq!(privacy["access"], "denied");

        let complete = crate::filesystem::ShredReport {
            completed_indices: vec![0],
            failed_indices: Vec::new(),
            failure_reasons: Vec::new(),
        };
        assert_eq!(
            action_response(actions::ActionResult::Shred(complete))
                .unwrap()
                .0,
            Outcome::Completed
        );
        let partial = crate::filesystem::ShredReport {
            completed_indices: vec![0],
            failed_indices: vec![1],
            failure_reasons: vec!["busy".into()],
        };
        let (outcome, report) = action_response(actions::ActionResult::Shred(partial)).unwrap();
        assert_eq!(outcome, Outcome::Unknown);
        assert_eq!(report["completed_indices"], serde_json::json!([0]));
        assert_eq!(report["failed_indices"], serde_json::json!([1]));
    }

    /// Login state, replay checks, reauthentication and logout follow the protocol.
    #[test]
    fn connection_lifecycle_handles_login_replay_reauthentication_and_logout() {
        let directory = tempfile::tempdir_in("target").unwrap();
        let service = Arc::new(simulation_service(directory.path(), true));
        let (mut client, server) = UnixStream::pair().unwrap();
        let connection = thread::spawn(move || service.connection(server));

        let login = exchange(
            &mut client,
            &dispatch_request(1, Command::Login { health_only: false }),
        );
        assert_eq!(login["outcome"], "completed");
        let status_request = dispatch_request(2, Command::Status {});
        let status = exchange(&mut client, &status_request);
        assert_eq!(status["outcome"], "completed");
        assert_eq!(status["data"]["ready"], true);

        let replay = exchange(&mut client, &status_request);
        assert_eq!(replay["outcome"], "unknown");
        assert_eq!(replay["code"], "duplicate_do_not_retry");

        let second_login = exchange(
            &mut client,
            &dispatch_request(3, Command::Login { health_only: false }),
        );
        assert_eq!(second_login["outcome"], "failed");
        assert_eq!(second_login["code"], "invalid");

        let version = exchange(&mut client, &dispatch_request(4, Command::Version {}));
        assert_eq!(version["data"]["version"], env!("SWIFTGUARD_VERSION"));
        let logout = exchange(&mut client, &dispatch_request(5, Command::Logout {}));
        assert_eq!(logout["outcome"], "completed");
        assert!(connection.join().unwrap().is_ok());
    }

    /// Health-only idle limits do not lengthen regular connection deadlines.
    #[test]
    fn health_idle_is_bounded_without_extending_regular_connections() {
        assert_eq!(
            connection_idle(false, None).unwrap(),
            Duration::from_secs(5)
        );
        assert_eq!(
            connection_idle(true, None).unwrap(),
            Duration::from_secs(30)
        );
        assert_eq!(
            connection_idle(true, Some(Duration::ZERO)).unwrap(),
            Duration::from_secs(90)
        );
        assert_eq!(
            connection_idle(true, Some(Duration::from_secs(580))).unwrap(),
            Duration::from_secs(20)
        );
        for elapsed in [600, 601] {
            assert!(connection_idle(true, Some(Duration::from_secs(elapsed))).is_err());
        }
    }

    /// Health sessions retain status and replay checks without permitting writes.
    #[test]
    fn health_connections_are_read_only_and_keep_fresh_status_and_replay_checks() {
        let directory = tempfile::tempdir_in("target").unwrap();
        let service = Arc::new(simulation_service(directory.path(), true));
        let worker_service = Arc::clone(&service);
        let (mut client, server) = UnixStream::pair().unwrap();
        let connection = thread::spawn(move || worker_service.connection(server));

        let login = exchange(
            &mut client,
            &dispatch_request(1, Command::Login { health_only: true }),
        );
        assert_eq!(login["outcome"], "completed");
        let status_request = dispatch_request(2, Command::Status {});
        let status = exchange(&mut client, &status_request);
        assert_eq!(status["outcome"], "completed");
        let replay = exchange(&mut client, &status_request);
        assert_eq!(replay["code"], "duplicate_do_not_retry");
        let version = exchange(&mut client, &dispatch_request(3, Command::Version {}));
        assert_eq!(version["data"]["version"], env!("SWIFTGUARD_VERSION"));
        let logout = exchange(&mut client, &dispatch_request(4, Command::Logout {}));
        assert_eq!(logout["outcome"], "completed");
        assert!(connection.join().unwrap().is_ok());
        assert_eq!(service.journal.lock().unwrap().used(), 0);
    }

    /// A restricted health session cannot dispatch actions or upgrade itself.
    #[test]
    fn health_connections_cannot_dispatch_actions_or_escalate_to_regular_login() {
        let directory = tempfile::tempdir_in("target").unwrap();
        let service = Arc::new(simulation_service(directory.path(), true));
        for command in [
            Command::Shutdown {},
            Command::Hibernate {},
            Command::Shred {
                paths: vec!["/synthetic/file".into()],
                force: true,
            },
            Command::Permissions {
                paths: vec!["/synthetic/file".into()],
            },
            Command::PrivacyAccess {},
            Command::Exit {},
            Command::Login { health_only: false },
        ] {
            let worker_service = Arc::clone(&service);
            let (mut client, server) = UnixStream::pair().unwrap();
            let connection = thread::spawn(move || worker_service.connection(server));
            let login = exchange(
                &mut client,
                &dispatch_request(1, Command::Login { health_only: true }),
            );
            assert_eq!(login["outcome"], "completed");
            protocol::write_frame(
                &mut client,
                &serde_json::to_vec(&dispatch_request(2, command)).unwrap(),
            )
            .unwrap();
            assert!(protocol::read_frame(&mut client, Duration::from_secs(2)).is_err());
            assert!(matches!(connection.join().unwrap(), Err(Error::Denied)));
            assert!(!service.stop.load(Ordering::Acquire));
            assert_eq!(service.journal.lock().unwrap().used(), 0);
        }
    }

    /// Connections cannot submit new work after shutdown begins.
    #[test]
    fn connection_refuses_new_work_after_service_stop() {
        let directory = tempfile::tempdir_in("target").unwrap();
        let service = simulation_service(directory.path(), true);
        service.stop.store(true, Ordering::Release);
        let (mut client, server) = UnixStream::pair().unwrap();
        assert!(service.connection(server).is_err());
        assert!(protocol::read_frame(&mut client, Duration::from_millis(100)).is_err());
    }

    /// Oversized frames and disconnected peers are handled as invalid input.
    #[test]
    fn connection_rejects_oversized_frames_and_clean_peer_disconnects() {
        let directory = tempfile::tempdir_in("target").unwrap();
        let service = simulation_service(directory.path(), true);

        let (mut client, server) = UnixStream::pair().unwrap();
        client
            .write_all(&((protocol::MAX_FRAME as u32) + 1).to_be_bytes())
            .unwrap();
        assert!(service.connection(server).is_err());

        let (client, server) = UnixStream::pair().unwrap();
        drop(client);
        assert!(service.connection(server).is_err());
    }

    /// Poisoning the action gate cannot make permit cleanup admit unsafe work.
    #[test]
    fn poisoned_action_gate_stays_fail_closed_during_permit_cleanup() {
        let gate = ActionGate::default();
        let permit = gate.acquire(false).unwrap();
        let poisoned = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let _state = gate.state.lock().unwrap();
            panic!("poison the action gate");
        }));
        assert!(poisoned.is_err());

        drop(permit);
        assert!(matches!(gate.acquire(false), Err(Error::Denied)));
    }

    /// Runtime setup refuses untrusted locks and linked journal files.
    #[test]
    fn runtime_rejects_untrusted_service_lock_and_linked_journal_files() {
        let directory = tempfile::tempdir_in("target").unwrap();
        let policy = simulation_policy(directory.path(), true);
        let lock_path = directory.path().join("service.lock");
        std::fs::write(&lock_path, b"unsafe permissions").unwrap();
        std::fs::set_permissions(&lock_path, Permissions::from_mode(0o644)).unwrap();
        assert!(matches!(
            runtime(directory.path(), &policy, false),
            Err(Error::Denied)
        ));
        std::fs::remove_file(lock_path).unwrap();

        let journal_path = directory.path().join("requests.journal");
        let journal_link = directory.path().join("journal-link");
        std::fs::write(&journal_path, b"").unwrap();
        std::fs::set_permissions(&journal_path, Permissions::from_mode(0o600)).unwrap();
        std::fs::hard_link(&journal_path, &journal_link).unwrap();
        assert!(matches!(
            runtime(directory.path(), &policy, false),
            Err(Error::Denied)
        ));
        assert!(journal_path.is_file());
        assert!(journal_link.is_file());
    }

    /// A socket remains in place when runtime teardown is not permitted to unlink it.
    #[test]
    fn runtime_teardown_leaves_socket_in_place_when_unlink_is_denied() {
        let directory = tempfile::tempdir_in("target").unwrap();
        let policy = simulation_policy(directory.path(), true);
        let relative = directory
            .path()
            .strip_prefix(std::env::current_dir().unwrap())
            .unwrap();
        let (runtime, listener, _) = runtime(relative, &policy, false).unwrap();
        let socket = relative.join("helper.sock");
        assert_eq!(
            std::fs::symlink_metadata(&socket).unwrap().mode() & 0o777,
            0o600
        );
        std::fs::set_permissions(directory.path(), Permissions::from_mode(0o500)).unwrap();
        drop(listener);
        drop(runtime);
        std::fs::set_permissions(directory.path(), Permissions::from_mode(0o700)).unwrap();
        assert!(socket.exists());
        std::fs::remove_file(socket).unwrap();
    }

    /// Simulation enforces policy and rejects replayed mutation requests.
    #[test]
    fn simulated_dispatch_denies_policy_violations_and_never_replays_mutations() {
        let directory = tempfile::tempdir_in("target").unwrap();
        let service = simulation_service(directory.path(), false);
        assert!(matches!(
            service.dispatch(&dispatch_request(1, Command::Shutdown {}), 0),
            Err(Error::Denied)
        ));
        let protected = Command::Shred {
            paths: vec!["/etc/passwd".into()],
            force: false,
        };
        assert!(matches!(
            service.dispatch(&dispatch_request(2, protected), 0),
            Err(Error::Denied)
        ));
        let path = directory
            .path()
            .join("fixture")
            .to_string_lossy()
            .into_owned();
        let (outcome, _) = service
            .dispatch(
                &dispatch_request(
                    3,
                    Command::Shred {
                        paths: vec![path.clone()],
                        force: false,
                    },
                ),
                0,
            )
            .unwrap();
        assert_eq!(outcome, Outcome::Simulated);
        assert!(matches!(
            service.dispatch(
                &dispatch_request(
                    3,
                    Command::Shred {
                        paths: vec![path.clone()],
                        force: false,
                    },
                ),
                0
            ),
            Err(Error::Replay)
        ));
        for (id, command) in [
            (4, Command::Hibernate {}),
            (5, Command::Permissions { paths: vec![path] }),
            (6, Command::PrivacyAccess {}),
        ] {
            let (outcome, _) = service.dispatch(&dispatch_request(id, command), 0).unwrap();
            assert_eq!(outcome, Outcome::Simulated);
        }
        assert_eq!(
            service
                .dispatch(&dispatch_request(7, Command::Exit {}), 0)
                .unwrap()
                .0,
            Outcome::Completed
        );
        assert_eq!(service.journal.lock().unwrap().used(), 3);

        service.stop.store(true, Ordering::Release);
        assert!(matches!(
            service.dispatch(&dispatch_request(8, Command::Hibernate {}), 0),
            Err(Error::Denied)
        ));
    }
}
