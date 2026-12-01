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
        [flag] if flag == "--version" => Some(CliCommand::Version),
        [flag] if flag == "--filesystem-worker" => Some(CliCommand::FilesystemWorker),
        [flag] if flag == "--serve" => Some(CliCommand::Serve),
        #[cfg(feature = "development-service")]
        [flag] if flag == "--serve-development" => Some(CliCommand::ServeDevelopment),
        [flag, path, hash] if flag == "--verify-production-install" => {
            Some(CliCommand::VerifyProductionInstall {
                path: path.clone(),
                hash: hash.clone(),
            })
        }
        [flag, path, hash] if flag == "--verify-production-helper" => {
            Some(CliCommand::VerifyProductionHelper {
                path: path.clone(),
                hash: hash.clone(),
            })
        }
        [flag, policy_path, directory] if flag == "--test-server" => Some(CliCommand::TestServer {
            policy_path: policy_path.clone(),
            directory: directory.clone(),
        }),
        _ => None,
    }
}

/// Execute a parsed command after its mode-specific privilege checks.
fn run_command(command: CliCommand) -> Result<()> {
    match command {
        CliCommand::Version => {
            println!(
                "swiftguardhelper {} (build {})",
                env!("SWIFTGUARD_VERSION"),
                env!("SWIFTGUARD_BUILD")
            );
            Ok(())
        }
        CliCommand::FilesystemWorker => {
            logging::enable_system_log();
            actions::run_worker()
        }
        CliCommand::Serve => {
            logging::enable_system_log();
            server::serve_production()
        }
        #[cfg(feature = "development-service")]
        CliCommand::ServeDevelopment => {
            logging::enable_system_log();
            server::serve_development()
        }
        CliCommand::VerifyProductionInstall { path, hash } => {
            // SAFETY: geteuid has no preconditions or side effects.
            if unsafe { libc::geteuid() } != 0 {
                return Err(Error::Denied);
            }
            swiftguardhelper::filesystem::immutable_installation(&std::env::current_exe()?)?;
            swiftguardhelper::identity::validate_installation(
                Path::new(&path),
                hash.to_str().ok_or(Error::Invalid)?,
            )
        }
        CliCommand::VerifyProductionHelper { path, hash } => {
            // SAFETY: geteuid has no preconditions or side effects.
            if unsafe { libc::geteuid() } != 0 {
                return Err(Error::Denied);
            }
            swiftguardhelper::filesystem::immutable_installation(&std::env::current_exe()?)?;
            swiftguardhelper::identity::validate_helper_installation(
                Path::new(&path),
                hash.to_str().ok_or(Error::Invalid)?,
            )
        }
        CliCommand::TestServer {
            policy_path,
            directory,
        } => {
            // SAFETY: geteuid has no preconditions or side effects.
            if unsafe { libc::geteuid() } == 0 {
                return Err(Error::Denied);
            }
            server::serve(
                Policy::load_simulation(Path::new(&policy_path))?,
                Path::new(&directory),
            )
        }
    }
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
