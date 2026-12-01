//! Exercise helper service requests against an unprivileged simulation server.

mod support;

use std::io::Write;
use std::os::unix::net::UnixStream;
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};
use swiftguardhelper::protocol::{self, Outcome, Response};
use swiftguardhelper::{identity, policy::Identity};

/// Own an unprivileged simulation server and its temporary runtime directory.
struct Server {
    child: Child,
    directory: tempfile::TempDir,
}

impl Drop for Server {
    /// Terminate and reap the fixture server if it has not already exited.
    fn drop(&mut self) {
        if self.child.try_wait().ok().flatten().is_none() {
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
    }
}

impl Server {
    /// Start the fixture and wait a bounded time for its local socket.
    fn start(policy: &swiftguardhelper::policy::Policy, directory: tempfile::TempDir) -> Self {
        let config = directory.path().join("policy.json");
        let relative = directory
            .path()
            .strip_prefix(std::env::current_dir().unwrap())
            .unwrap();
        std::fs::write(&config, serde_json::to_vec(policy).unwrap()).unwrap();
        let child = Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
            .arg("--test-server")
            .arg(&config)
            .arg(relative)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::inherit())
            .spawn()
            .unwrap();
        let mut server = Self { child, directory };
        let deadline = Instant::now() + Duration::from_secs(3);
        while UnixStream::connect(server.socket()).is_err() {
            assert!(
                server.child.try_wait().unwrap().is_none(),
                "test helper exited before readiness"
            );
            assert!(Instant::now() < deadline, "test helper readiness timeout");
            std::thread::sleep(Duration::from_millis(10));
        }
        server
    }

    /// Return the short relative socket path used by the macOS fixture.
    fn socket(&self) -> std::path::PathBuf {
        self.directory
            .path()
            .strip_prefix(std::env::current_dir().unwrap())
            .unwrap()
            .join("helper.sock")
    }

    /// Stop the simulation via EXIT and retain its runtime directory for inspection.
    fn stop(mut self, stream: &mut UnixStream) -> tempfile::TempDir {
        assert_eq!(
            request(stream, 250, "EXIT", None).outcome,
            Outcome::Completed
        );
        let deadline = Instant::now() + Duration::from_secs(3);
        loop {
            if let Some(status) = self.child.try_wait().unwrap() {
                assert!(status.success());
                break;
            }
            assert!(Instant::now() < deadline);
            std::thread::sleep(Duration::from_millis(10));
        }
        std::mem::replace(&mut self.directory, tempfile::tempdir_in("target").unwrap())
    }
}

/// Send a correlated fixture request and decode its bounded response.
fn request(
    stream: &mut UnixStream,
    number: u64,
    command: &str,
    paths: Option<&[String]>,
) -> Response {
    let mut command = serde_json::json!({"name":command});
    if let Some(paths) = paths {
        command["paths"] = serde_json::json!(paths);
    }
    let body = serde_json::to_vec(
        &serde_json::json!({"protocol":2,"id":format!("{number:032x}"),"command":command}),
    )
    .unwrap();
    protocol::write_frame(stream, &body).unwrap();
    serde_json::from_slice(&protocol::read_frame(stream, Duration::from_secs(2)).unwrap()).unwrap()
}

/// Journal exhaustion blocks mutations without preventing permission checks.
#[test]
fn full_journal_blocks_actions_but_not_access_checks() {
    let data = support::temporary();
    let sentinel = data.path().join("sentinel");
    std::fs::write(&sentinel, b"simulation fixture").unwrap();
    let policy = support::policy(data.path());
    let directory = tempfile::tempdir_in("target").unwrap();
    let journal = directory.path().join("requests.journal");
    let capacity = swiftguardhelper::journal::MAX_RECORDS;
    let mut records = Vec::new();
    for id in 0..capacity {
        writeln!(&mut records, "{id:032x}").unwrap();
    }
    use std::os::unix::fs::OpenOptionsExt;
    std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&journal)
        .unwrap()
        .write_all(&records)
        .unwrap();

    let server = Server::start(&policy, directory);
    let mut stream = UnixStream::connect(server.socket()).unwrap();
    let first_id = capacity as u64;
    let login = request(&mut stream, first_id, "LOGIN", None);
    assert_eq!(login.outcome, Outcome::Completed);
    assert_eq!(login.data["ready"], false);
    let paths = [sentinel.to_str().unwrap().to_owned()];
    assert_eq!(
        request(&mut stream, first_id + 1, "PERMISSIONS", Some(&paths)).outcome,
        Outcome::Simulated
    );
    assert_eq!(
        request(&mut stream, first_id + 2, "PRIVACY_ACCESS", None).outcome,
        Outcome::Simulated
    );
    assert_eq!(
        request(&mut stream, first_id + 3, "SHUTDOWN", None).code,
        "capacity"
    );
    assert_eq!(std::fs::read(journal).unwrap(), records);
}

/// Simulated commands remain replay-protected across a service restart.
#[test]
fn all_commands_work_without_executing_protection_actions_and_replays_survive_restart() {
    let data = support::temporary();
    let sentinel = data.path().join("sentinel");
    std::fs::write(&sentinel, b"simulation must not modify this").unwrap();
    let policy = support::policy(data.path());
    let directory = tempfile::tempdir_in("target").unwrap();
    let server = Server::start(&policy, directory);
    let mut stream = UnixStream::connect(server.socket()).unwrap();
    let login = request(&mut stream, 1, "LOGIN", None);
    assert_eq!(login.outcome, Outcome::Completed);
    assert_eq!(login.data["simulation"], true);
    assert_eq!(login.data["version"], env!("SWIFTGUARD_VERSION"));
    assert_eq!(login.data["build"], env!("SWIFTGUARD_BUILD"));
    assert_eq!(login.data["capabilities"]["filevault"], false);
    assert_eq!(login.data["capabilities"]["permissions_preemption"], true);
    assert_eq!(
        login.data["journal"]["capacity"],
        swiftguardhelper::journal::MAX_RECORDS
    );
    assert_eq!(
        login.data["journal"]["remaining"],
        swiftguardhelper::journal::MAX_RECORDS
    );
    assert_eq!(login.data["journal"]["warning"], false);
    for (id, command) in [(2, "VERSION"), (3, "STATUS"), (4, "HELP")] {
        let response = request(&mut stream, id, command, None);
        assert_eq!(response.outcome, Outcome::Completed);
        if command != "HELP" {
            assert_eq!(response.data["version"], env!("SWIFTGUARD_VERSION"));
            assert_eq!(response.data["build"], env!("SWIFTGUARD_BUILD"));
        }
    }
    for (id, command) in [(5, "SHUTDOWN"), (6, "HIBERNATE")] {
        assert_eq!(
            request(&mut stream, id, command, None).outcome,
            Outcome::Simulated
        );
    }
    let paths = [sentinel.to_str().unwrap().to_owned()];
    for (id, command) in [(7, "SHRED"), (8, "PERMISSIONS")] {
        assert_eq!(
            request(&mut stream, id, command, Some(&paths)).outcome,
            Outcome::Simulated
        );
    }
    assert_eq!(
        request(&mut stream, 12, "PRIVACY_ACCESS", None).outcome,
        Outcome::Simulated
    );
    let duplicate = request(&mut stream, 7, "SHRED", Some(&paths));
    let status = request(&mut stream, 11, "STATUS", None);
    assert_eq!(status.data["capabilities"]["permissions_preemption"], true);
    assert_eq!(status.data["journal"]["used"], 3);
    assert_eq!(
        status.data["journal"]["remaining"],
        swiftguardhelper::journal::MAX_RECORDS - 3
    );
    assert_eq!(duplicate.outcome, Outcome::Unknown);
    assert_eq!(duplicate.code, "duplicate_do_not_retry");
    assert_eq!(
        request(&mut stream, 9, "LOGIN", None).outcome,
        Outcome::Failed
    );
    assert_eq!(
        std::fs::read(&sentinel).unwrap(),
        b"simulation must not modify this"
    );
    let directory = server.stop(&mut stream);
    drop(stream);

    let server = Server::start(&policy, directory);
    let mut stream = UnixStream::connect(server.socket()).unwrap();
    request(&mut stream, 10, "LOGIN", None);
    assert_eq!(
        request(&mut stream, 5, "SHUTDOWN", None).code,
        "duplicate_do_not_retry"
    );
    // EXIT also has a persistent ID; use a different ID after restarting.
    assert_eq!(
        request(&mut stream, 251, "EXIT", None).outcome,
        Outcome::Completed
    );
    drop(stream);
}

/// Authentication, strict request decoding and policy restrictions are enforced.
#[test]
fn requires_login_rejects_malformed_requests_and_respects_policy() {
    let data = support::temporary();
    let mut policy = support::policy(data.path());
    policy.allow_shutdown = false;
    let server = Server::start(&policy, tempfile::tempdir_in("target").unwrap());
    let mut unauthenticated = UnixStream::connect(server.socket()).unwrap();
    protocol::write_frame(
        &mut unauthenticated,
        br#"{"protocol":2,"id":"00000000000000000000000000000001","command":{"name":"SHUTDOWN"}}"#,
    )
    .unwrap();
    assert!(protocol::read_frame(&mut unauthenticated, Duration::from_secs(1)).is_err());
    let mut stream = UnixStream::connect(server.socket()).unwrap();
    request(&mut stream, 2, "LOGIN", None);
    assert_eq!(request(&mut stream, 3, "SHUTDOWN", None).code, "denied");
    assert_eq!(
        request(&mut stream, 4, "SHRED", Some(&["/etc/passwd".into()])).code,
        "denied"
    );
    assert_eq!(
        request(&mut stream, 5, "LOGOUT", None).outcome,
        Outcome::Completed
    );
    drop(stream);
    let mut malformed = UnixStream::connect(server.socket()).unwrap();
    malformed.write_all(&u32::MAX.to_be_bytes()).unwrap();
    assert!(protocol::read_frame(&mut malformed, Duration::from_secs(1)).is_err());
}

/// A mismatched UID and an incorrect code pin are rejected for a socket peer.
#[test]
fn kernel_peer_identity_is_checked_and_fake_code_pins_fail_closed() {
    let data = support::temporary();
    let policy = support::policy(data.path());
    let (client, server) = UnixStream::pair().unwrap();
    assert_eq!(identity::peer(&client).unwrap().uid, policy.uid);
    identity::authorize(&server, &policy).unwrap();
    let mut wrong_user = policy.clone();
    wrong_user.uid += 1;
    assert!(identity::authorize(&server, &wrong_user).is_err());
    let mut pinned = policy;
    pinned.identity = Identity::PinnedCode {
        cdhash: "0".repeat(40),
        app_bundle: "/Applications/swiftGuard.app".into(),
    };
    assert!(identity::authorize(&server, &pinned).is_err());
}

/// A pipe supplied directly by a caller is not a trusted worker channel.
#[test]
fn direct_filesystem_worker_rejects_untrusted_pipe() {
    let data = support::temporary();
    let file = data.path().join("synthetic-worker-file");
    std::fs::write(&file, b"test fixture, safe to delete").unwrap();
    let policy = support::policy(data.path());
    let work = swiftguardhelper::actions::Work {
        policy,
        command: protocol::Command::Shred {
            paths: vec![file.to_str().unwrap().into()],
            force: false,
        },
        client_pid: std::process::id(),
        scope: None,
    };
    let mut worker = Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
        .arg("--filesystem-worker")
        .stdin(Stdio::piped())
        .spawn()
        .unwrap();
    let delivery = worker
        .stdin
        .take()
        .unwrap()
        .write_all(&serde_json::to_vec(&work).unwrap());
    assert!(delivery.is_ok() || delivery.unwrap_err().kind() == std::io::ErrorKind::BrokenPipe);
    assert!(!worker.wait().unwrap().success());
    assert!(file.exists());
}

/// Same-user ownership alone cannot make a socket a trusted worker channel.
#[test]
fn filesystem_worker_rejects_a_same_user_socket() {
    use std::os::fd::OwnedFd;
    let data = support::temporary();
    let root = data.path().join("Library/Safari");
    std::fs::create_dir_all(&root).unwrap();
    let file = root.join("socket-fixture");
    std::fs::write(&file, b"unchanged").unwrap();
    let mut policy = support::policy(data.path());
    policy.filesystem_roots = vec![root];
    let work = swiftguardhelper::actions::Work {
        policy,
        command: protocol::Command::Shred {
            paths: vec![file.to_str().unwrap().into()],
            force: false,
        },
        client_pid: std::process::id(),
        scope: None,
    };
    let (mut parent, input) = UnixStream::pair().unwrap();
    let worker = Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
        .arg("--filesystem-worker")
        .stdin(Stdio::from(OwnedFd::from(input)))
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let delivery = parent.write_all(&serde_json::to_vec(&work).unwrap());
    assert!(delivery.is_ok() || delivery.unwrap_err().kind() == std::io::ErrorKind::BrokenPipe);
    drop(parent);
    let output = worker.wait_with_output().unwrap();
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
    assert_eq!(std::fs::read(file).unwrap(), b"unchanged");
}

/// Permission workers reject untrusted input without modifying fixture files.
#[test]
fn direct_permissions_worker_rejects_untrusted_pipe_without_writes() {
    use std::os::fd::AsRawFd;
    let data = support::temporary();
    let path = data.path().join("permission-fixture");
    std::fs::write(&path, b"unchanged fixture").unwrap();
    let held = std::fs::File::open(&path).unwrap();
    assert_eq!(
        // SAFETY: The descriptor is live and the advisory lock is nonblocking.
        unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
        0
    );
    let work = swiftguardhelper::actions::Work {
        policy: support::policy(data.path()),
        command: protocol::Command::Permissions {
            paths: vec![path.to_str().unwrap().into()],
        },
        client_pid: std::process::id(),
        scope: None,
    };
    for _ in 0..2 {
        let mut worker = Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
            .arg("--filesystem-worker")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let delivery = worker
            .stdin
            .take()
            .unwrap()
            .write_all(&serde_json::to_vec(&work).unwrap());
        assert!(delivery.is_ok() || delivery.unwrap_err().kind() == std::io::ErrorKind::BrokenPipe);
        let output = worker.wait_with_output().unwrap();
        assert!(!output.status.success());
        assert!(output.stdout.is_empty());
        assert_eq!(std::fs::read(&path).unwrap(), b"unchanged fixture");
        // SAFETY: The live descriptor's lock is released for the next fresh request.
        assert_eq!(unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_UN) }, 0);
    }
}

/// Privacy workers reject untrusted input without modifying fixture files.
#[test]
fn direct_privacy_worker_rejects_untrusted_pipe_without_modifying_files() {
    let data = support::temporary();
    let directory = data.path().join("Library/Safari");
    std::fs::create_dir_all(&directory).unwrap();
    let file = directory.join("unchanged");
    std::fs::write(&file, b"private fixture").unwrap();
    let work = swiftguardhelper::actions::Work {
        policy: support::policy(data.path()),
        command: protocol::Command::PrivacyAccess {},
        client_pid: std::process::id(),
        scope: None,
    };
    let mut worker = Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
        .arg("--filesystem-worker")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let delivery = worker
        .stdin
        .take()
        .unwrap()
        .write_all(&serde_json::to_vec(&work).unwrap());
    assert!(delivery.is_ok() || delivery.unwrap_err().kind() == std::io::ErrorKind::BrokenPipe);
    let output = worker.wait_with_output().unwrap();
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
    assert_eq!(std::fs::read(file).unwrap(), b"private fixture");
    let malicious = br#"{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"PRIVACY_ACCESS","paths":["/private/arbitrary"]}}"#;
    assert!(serde_json::from_slice::<protocol::Request>(malicious).is_err());
}

/// Startup never replaces an existing regular file at the socket path.
#[test]
fn existing_regular_file_at_socket_path_is_preserved_and_refused() {
    let data = support::temporary();
    let directory = tempfile::tempdir_in("target").unwrap();
    let path = directory.path().join("helper.sock");
    std::fs::write(&path, b"must not be unlinked").unwrap();
    let config = directory.path().join("policy.json");
    std::fs::write(
        &config,
        serde_json::to_vec(&support::policy(data.path())).unwrap(),
    )
    .unwrap();
    let status = Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
        .arg("--test-server")
        .arg(&config)
        .arg(directory.path())
        .status()
        .unwrap();
    assert!(!status.success());
    assert_eq!(std::fs::read(path).unwrap(), b"must not be unlinked");
}

/// Group- or world-writable runtime directories cannot host the service.
#[test]
fn runtime_refuses_a_group_or_world_writable_private_directory() {
    use std::os::unix::fs::PermissionsExt;

    let data = support::temporary();
    let directory = tempfile::tempdir_in("target").unwrap();
    let config = directory.path().join("policy.json");
    std::fs::write(
        &config,
        serde_json::to_vec(&support::policy(data.path())).unwrap(),
    )
    .unwrap();
    std::fs::set_permissions(directory.path(), std::fs::Permissions::from_mode(0o777)).unwrap();

    let output = Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
        .arg("--test-server")
        .arg(&config)
        .arg(directory.path())
        .output()
        .unwrap();
    assert!(!output.status.success());
    assert!(!directory.path().join("helper.sock").exists());
    assert!(config.is_file());
}

/// A second instance cannot remove the first instance's active socket.
#[test]
fn duplicate_instance_does_not_unlink_the_existing_service_socket() {
    let data = support::temporary();
    let policy = support::policy(data.path());
    let server = Server::start(&policy, tempfile::tempdir_in("target").unwrap());
    let status = Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
        .arg("--test-server")
        .arg(server.directory.path().join("policy.json"))
        .arg(server.directory.path())
        .status()
        .unwrap();
    assert!(!status.success());
    let mut stream = UnixStream::connect(server.socket()).unwrap();
    assert_eq!(
        request(&mut stream, 1, "LOGIN", None).outcome,
        Outcome::Completed
    );
    server.stop(&mut stream);
}

/// Shutdown leaves a replacement at the former socket path untouched.
#[test]
fn shutdown_preserves_a_replaced_socket_path() {
    let data = support::temporary();
    let policy = support::policy(data.path());
    let server = Server::start(&policy, tempfile::tempdir_in("target").unwrap());
    let mut stream = UnixStream::connect(server.socket()).unwrap();
    request(&mut stream, 1, "LOGIN", None);

    let replacement = server.socket();
    std::fs::remove_file(&replacement).unwrap();
    std::fs::write(&replacement, b"replacement must survive cleanup").unwrap();
    let directory = server.stop(&mut stream);
    assert_eq!(
        std::fs::read(directory.path().join("helper.sock")).unwrap(),
        b"replacement must survive cleanup"
    );
}

/// Service exit disconnects idle clients without waiting for their full deadline.
#[test]
fn exit_disconnects_idle_clients_instead_of_waiting_for_the_idle_deadline() {
    let data = support::temporary();
    let policy = support::policy(data.path());
    let server = Server::start(&policy, tempfile::tempdir_in("target").unwrap());
    let mut idle = UnixStream::connect(server.socket()).unwrap();
    request(&mut idle, 1, "LOGIN", None);
    let mut control = UnixStream::connect(server.socket()).unwrap();
    request(&mut control, 2, "LOGIN", None);
    let start = Instant::now();
    server.stop(&mut control);
    assert!(start.elapsed() < Duration::from_secs(2));
    assert!(protocol::read_frame(&mut idle, Duration::from_millis(100)).is_err());
}

/// Production startup refuses to proceed without a trusted signing identity.
#[test]
fn production_service_fails_closed_without_a_signed_identity_path() {
    for arguments in [vec!["--serve"], vec!["--serve", "/some/policy.json"]] {
        let output = Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
            .args(arguments)
            .output()
            .unwrap();
        assert!(!output.status.success());
        assert!(!String::from_utf8_lossy(&output.stderr).contains("policy_valid"));
    }
}

/// Production entry points do not accept caller-supplied policy paths.
#[test]
fn real_service_entry_points_reject_external_policy_arguments() {
    let output = Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
        .args(["--serve-development", "/not/a/policy.json"])
        .output()
        .unwrap();
    assert!(!output.status.success());
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(stderr.contains("Usage:"));
    assert!(!stderr.contains("I/O operation failed"));
}

/// A termination signal interrupts a client that sends an incomplete frame.
#[test]
fn service_signal_interrupts_a_partially_received_frame() {
    let data = support::temporary();
    let policy = support::policy(data.path());
    let mut server = Server::start(&policy, tempfile::tempdir_in("target").unwrap());
    let mut stream = UnixStream::connect(server.socket()).unwrap();
    request(&mut stream, 1, "LOGIN", None);
    stream.write_all(&100u32.to_be_bytes()).unwrap();
    stream.write_all(b"{").unwrap();
    let start = Instant::now();
    // SAFETY: This PID is the still-owned child process created by this test.
    let result = unsafe { libc::kill(server.child.id() as i32, libc::SIGTERM) };
    assert_eq!(result, 0);
    loop {
        if let Some(status) = server.child.try_wait().unwrap() {
            assert!(status.success());
            break;
        }
        assert!(start.elapsed() < Duration::from_secs(2));
        std::thread::sleep(Duration::from_millis(10));
    }
    assert!(!server.socket().exists());
}
