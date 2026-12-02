//! Parse helper commands and launch the selected service or worker mode.

use std::ffi::OsString;
use std::path::Path;
use swiftguardhelper::policy::Policy;
use swiftguardhelper::{Error, Result, actions, logging, server};

/// Supported service, worker, verification and simulation entry points.
enum CliCommand {
    Version,
    FilesystemWorker,
    Serve,
    #[cfg(feature = "development-service")]
    ServeDevelopment,
    VerifyProductionInstall {
        path: OsString,
        hash: OsString,
    },
    VerifyProductionHelper {
        path: OsString,
        hash: OsString,
    },
    TestServer {
        policy_path: OsString,
        directory: OsString,
    },
}

/// Match only complete, unambiguous command-line argument shapes.
fn parse_args(args: &[OsString]) -> Option<CliCommand> {
    match args {
        [flag] => parse_single_argument(flag),
        [flag, first, second] => parse_three_arguments(flag, first, second),
        _ => None,
    }
}

/// Match the exact single-argument commands, including the opt-in development mode.
fn parse_single_argument(flag: &OsString) -> Option<CliCommand> {
    match flag.to_str()? {
        "--version" => Some(CliCommand::Version),
        "--filesystem-worker" => Some(CliCommand::FilesystemWorker),
        "--serve" => Some(CliCommand::Serve),
        #[cfg(feature = "development-service")]
        "--serve-development" => Some(CliCommand::ServeDevelopment),
        _ => None,
    }
}

/// Parse exact three-argument commands without converting native path arguments.
fn parse_three_arguments(
    flag: &OsString,
    first: &OsString,
    second: &OsString,
) -> Option<CliCommand> {
    match flag.to_str()? {
        "--verify-production-install" => Some(CliCommand::VerifyProductionInstall {
            path: first.clone(),
            hash: second.clone(),
        }),
        "--verify-production-helper" => Some(CliCommand::VerifyProductionHelper {
            path: first.clone(),
            hash: second.clone(),
        }),
        "--test-server" => Some(CliCommand::TestServer {
            policy_path: first.clone(),
            directory: second.clone(),
        }),
        _ => None,
    }
}

/// Execute a parsed command after its mode-specific privilege checks.
fn run_command(command: CliCommand) -> Result<()> {
    match command {
        CliCommand::Version => print_version(),
        CliCommand::FilesystemWorker => run_filesystem_worker(),
        CliCommand::Serve => run_production_service(),
        #[cfg(feature = "development-service")]
        CliCommand::ServeDevelopment => run_development_service(),
        CliCommand::VerifyProductionInstall { path, hash } => verify_production_install(path, hash),
        CliCommand::VerifyProductionHelper { path, hash } => verify_production_helper(path, hash),
        CliCommand::TestServer {
            policy_path,
            directory,
        } => run_test_server(policy_path, directory),
    }
}

/// Print the compiled version and build number.
fn print_version() -> Result<()> {
    println!(
        "swiftguardhelper {} (build {})",
        env!("SWIFTGUARD_VERSION"),
        env!("SWIFTGUARD_BUILD")
    );
    Ok(())
}

/// Enable system logging before entering the worker mode.
fn run_filesystem_worker() -> Result<()> {
    logging::enable_system_log();
    actions::run_worker()
}

/// Enable system logging before entering the pinned production service.
fn run_production_service() -> Result<()> {
    logging::enable_system_log();
    server::serve_production()
}

/// Enable system logging before entering the explicitly feature-gated development service.
#[cfg(feature = "development-service")]
fn run_development_service() -> Result<()> {
    logging::enable_system_log();
    server::serve_development()
}

/// Require a root-owned immutable running helper before any installation verification.
fn require_root_helper_installation() -> Result<()> {
    // SAFETY: geteuid has no preconditions or side effects.
    if unsafe { libc::geteuid() } != 0 {
        return Err(Error::Denied);
    }
    swiftguardhelper::filesystem::immutable_installation(&std::env::current_exe()?)
}

/// Verify an app installation after validating the current privileged helper.
fn verify_production_install(path: OsString, hash: OsString) -> Result<()> {
    require_root_helper_installation()?;
    swiftguardhelper::identity::validate_installation(
        Path::new(&path),
        hash.to_str().ok_or(Error::Invalid)?,
    )
}

/// Verify a helper installation after validating the current privileged helper.
fn verify_production_helper(path: OsString, hash: OsString) -> Result<()> {
    require_root_helper_installation()?;
    swiftguardhelper::identity::validate_helper_installation(
        Path::new(&path),
        hash.to_str().ok_or(Error::Invalid)?,
    )
}

/// Run an unprivileged simulation only after rejecting root execution.
fn run_test_server(policy_path: OsString, directory: OsString) -> Result<()> {
    // SAFETY: geteuid has no preconditions or side effects.
    if unsafe { libc::geteuid() } == 0 {
        return Err(Error::Denied);
    }
    server::serve(
        Policy::load_simulation(Path::new(&policy_path))?,
        Path::new(&directory),
    )
}

/// Parse process arguments and dispatch the requested helper mode.
fn run() -> Result<()> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let Some(command) = parse_args(&args) else {
        eprintln!(
            "Usage: swiftguardhelper --version | --serve | --verify-production-install APP CDHASH | --verify-production-helper HELPER CDHASH | --test-server POLICY EXISTING_PRIVATE_DIRECTORY"
        );
        #[cfg(feature = "development-service")]
        eprintln!("Development build additionally accepts --serve-development");
        return Err(Error::Invalid);
    };
    run_command(command)
}

/// Report sanitized failures and return a nonzero process exit status.
fn main() -> std::process::ExitCode {
    match run() {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(error) => {
            logging::event(&format!(
                "{} phase={} {}",
                error.code(),
                error.phase().unwrap_or("unspecified"),
                error.diagnostic()
            ));
            std::process::ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::ffi::OsStringExt;

    /// Convert test arguments to the platform-native argument representation.
    fn arguments(values: &[&str]) -> Vec<OsString> {
        values.iter().map(OsString::from).collect()
    }

    /// All intended command forms parse without accepting missing or extra arguments.
    #[test]
    fn parses_every_supported_cli_shape_and_rejects_ambiguous_arguments() {
        let cases = [
            (vec!["--version"], "version"),
            (vec!["--filesystem-worker"], "worker"),
            (vec!["--serve"], "serve"),
            (
                vec!["--verify-production-install", "/app", "hash"],
                "install",
            ),
            (
                vec!["--verify-production-helper", "/helper", "hash"],
                "helper",
            ),
            (vec!["--test-server", "/policy", "/directory"], "test"),
        ];
        for (values, expected) in cases {
            let parsed = parse_args(&arguments(&values)).unwrap();
            assert!(matches!(
                (expected, parsed),
                ("version", CliCommand::Version)
                    | ("worker", CliCommand::FilesystemWorker)
                    | ("serve", CliCommand::Serve)
                    | ("install", CliCommand::VerifyProductionInstall { .. })
                    | ("helper", CliCommand::VerifyProductionHelper { .. })
                    | ("test", CliCommand::TestServer { .. })
            ));
        }
        for invalid in [
            vec![],
            vec!["--version", "extra"],
            vec!["--test-server", "/policy"],
            vec!["--unknown"],
        ] {
            assert!(parse_args(&arguments(&invalid)).is_none());
        }
    }

    /// Only explicitly enabled development builds accept the weaker service mode.
    #[test]
    fn development_service_requires_explicit_build_feature() {
        let parsed = parse_args(&arguments(&["--serve-development"]));
        #[cfg(feature = "development-service")]
        assert!(matches!(parsed, Some(CliCommand::ServeDevelopment)));
        #[cfg(not(feature = "development-service"))]
        assert!(parsed.is_none());
    }

    /// Native paths retain non-UTF-8 bytes for later filesystem validation.
    #[test]
    fn parser_preserves_non_utf8_paths_for_native_os_path_validation() {
        let path = OsString::from_vec(b"/Applications/swiftGuard\xff.app".to_vec());
        let hash = OsString::from("0000000000000000000000000000000000000000");
        let parsed = parse_args(&[
            OsString::from("--verify-production-install"),
            path.clone(),
            hash.clone(),
        ])
        .unwrap();
        assert!(matches!(
            parsed,
            CliCommand::VerifyProductionInstall {
                path: parsed_path,
                hash: parsed_hash,
            } if parsed_path == path && parsed_hash == hash
        ));
    }

    /// Service and verification commands require root even when invoked internally.
    #[test]
    fn command_execution_keeps_privileged_modes_behind_the_root_gate() {
        // SAFETY: geteuid has no preconditions or side effects.
        assert_ne!(unsafe { libc::geteuid() }, 0, "Never run tests as root");

        assert!(run_command(CliCommand::Serve).is_err());
        #[cfg(feature = "development-service")]
        assert!(run_command(CliCommand::ServeDevelopment).is_err());
        assert!(
            run_command(CliCommand::VerifyProductionInstall {
                path: OsString::from("/Applications/swiftGuard.app"),
                hash: OsString::from("0000000000000000000000000000000000000000"),
            })
            .is_err()
        );
        assert!(
            run_command(CliCommand::VerifyProductionHelper {
                path: OsString::from("/Library/PrivilegedHelperTools/swiftGuardhelper"),
                hash: OsString::from("0000000000000000000000000000000000000000"),
            })
            .is_err()
        );

        let directory = tempfile::tempdir_in("target").unwrap();
        let missing_policy = directory.path().join("missing-policy.json");
        assert!(
            run_command(CliCommand::TestServer {
                policy_path: missing_policy.into_os_string(),
                directory: directory.path().as_os_str().to_owned(),
            })
            .is_err()
        );
        assert!(!directory.path().join("helper.sock").exists());
    }
}
