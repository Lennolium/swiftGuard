//! Verify embedded helper metadata and command-line privilege boundaries.

/// The built binary embeds the release metadata and privacy display plist.
#[test]
fn helper_binary_contains_the_explicit_privacy_display_metadata() {
    let binary = std::fs::read(env!("CARGO_BIN_EXE_swiftguardhelper")).unwrap();
    let metadata = include_bytes!(env!("SWIFTGUARD_INFO_PLIST"));
    assert!(
        binary
            .windows(metadata.len())
            .any(|candidate| candidate == metadata),
        "helper must embed its display metadata before release signing"
    );
    let parsed = String::from_utf8(metadata.to_vec()).unwrap();
    assert!(parsed.contains(&format!(
        "<key>CFBundleShortVersionString</key>\n    <string>{}</string>",
        env!("SWIFTGUARD_VERSION")
    )));
    assert!(parsed.contains(&format!(
        "<key>CFBundleVersion</key>\n    <string>{}</string>",
        env!("SWIFTGUARD_BUILD")
    )));
    assert!(!parsed.contains("@APP_"));
    assert!(parsed.contains("<key>LSMinimumSystemVersion</key>\n    <string>14.0</string>"));
    let release: serde_json::Value = serde_json::from_slice(
        &std::fs::read(concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../swiftguard/release-metadata.json"
        ))
        .unwrap(),
    )
    .unwrap();
    assert_eq!(release["version"], env!("SWIFTGUARD_VERSION"));
    assert_eq!(release["build"], env!("SWIFTGUARD_BUILD"));
}

/// Every Mach-O deployment target declares macOS 14 as its minimum.
#[test]
fn helper_executable_targets_macos_14() {
    let output = std::process::Command::new("/usr/bin/vtool")
        .args(["-show-build", env!("CARGO_BIN_EXE_swiftguardhelper")])
        .output()
        .unwrap();
    assert!(output.status.success());
    let text = String::from_utf8(output.stdout).unwrap();
    let minimums: Vec<_> = text
        .lines()
        .filter_map(|line| line.trim().strip_prefix("minos "))
        .collect();
    assert!(!minimums.is_empty(), "Missing macOS deployment target");
    assert!(minimums.iter().all(|minimum| *minimum == "14.0"), "{text}");
}

/// The public version output matches the metadata compiled into the binary.
#[test]
fn helper_version_command_matches_the_embedded_release() {
    let output = std::process::Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
        .arg("--version")
        .output()
        .unwrap();
    assert!(output.status.success());
    assert!(output.stderr.is_empty());
    assert_eq!(
        String::from_utf8(output.stdout).unwrap(),
        format!(
            "swiftguardhelper {} (build {})\n",
            env!("SWIFTGUARD_VERSION"),
            env!("SWIFTGUARD_BUILD")
        )
    );
}

/// Privileged modes reject unprivileged callers after accepting valid CLI shapes.
#[test]
fn privileged_cli_entry_points_refuse_unprivileged_callers_before_work() {
    // SAFETY: geteuid has no preconditions or side effects.
    if unsafe { libc::geteuid() } == 0 {
        return;
    }

    let executable = env!("CARGO_BIN_EXE_swiftguardhelper");
    let arguments = [
        vec!["--serve"],
        #[cfg(feature = "development-service")]
        vec!["--serve-development"],
        vec![
            "--verify-production-install",
            "/Applications/swiftGuard.app",
            "0000000000000000000000000000000000000000",
        ],
        vec![
            "--verify-production-helper",
            "/Library/PrivilegedHelperTools/swiftGuardhelper",
            "0000000000000000000000000000000000000000",
        ],
    ];
    for args in arguments {
        let output = std::process::Command::new(executable)
            .args(&args)
            .output()
            .unwrap();
        assert!(!output.status.success(), "unexpected success for {args:?}");
        assert!(
            !String::from_utf8_lossy(&output.stderr).contains("Usage:"),
            "valid CLI shape should reach its privilege gate: {args:?}"
        );
    }
}

/// Default helper artifacts reject development mode before entering any service.
#[cfg(not(feature = "development-service"))]
#[test]
fn default_binary_excludes_the_development_service() {
    let output = std::process::Command::new(env!("CARGO_BIN_EXE_swiftguardhelper"))
        .arg("--serve-development")
        .output()
        .unwrap();
    assert!(!output.status.success());
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(stderr.contains("Usage:"));
    assert!(!stderr.contains("--serve-development"));
}
