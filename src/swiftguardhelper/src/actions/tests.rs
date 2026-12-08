use super::*;

mod child_cancellation;
mod child_supervision;
mod deadlines;
mod worker_execution;
mod worker_fixtures;
mod worker_reports;
mod worker_validation;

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
    let (uid, gid) = (
        rustix::process::geteuid().as_raw(),
        rustix::process::getegid().as_raw(),
    );
    assert_ne!(uid, 0, "Never run action tests as root");
    let mut policy: Policy = serde_json::from_str(include_str!(
        "../../tests/fixtures/development-policy.test.json"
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
    let directory = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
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
