use super::*;

/// Validate bounds before identity and scopes without relaxing any rejection.
#[test]
fn validation_phases_preserve_error_order_and_scope_rules() {
    let mut policy = test_policy();
    policy.identity = Identity::DevelopmentUser {
        acknowledge_same_user_trust: false,
    };
    policy.filesystem_roots = vec![PathBuf::from("/System")];
    policy.version = 0;
    assert!(matches!(policy.validate(), Err(Error::Invalid)));
    policy.version = 1;
    assert!(matches!(policy.validate(), Err(Error::Denied)));
    policy.identity = Identity::DevelopmentUser {
        acknowledge_same_user_trust: true,
    };
    assert!(matches!(policy.validate(), Err(Error::Denied)));
    for roots in [
        vec!["/Users/alice", "/Users/alice/Documents"],
        vec!["relative/root"],
        vec!["/Users/../alice"],
        vec!["/Library/selected"],
    ] {
        policy.filesystem_roots = roots.into_iter().map(PathBuf::from).collect();
        assert!(matches!(policy.validate(), Err(Error::Denied)));
    }
    policy.filesystem_roots = vec![PathBuf::from("/Users/alice")];
    policy.identity = Identity::PinnedCode {
        cdhash: "a".repeat(40),
        app_bundle: PathBuf::from("/Applications/swiftGuard.app"),
    };
    policy.validate().unwrap();
    policy.identity = Identity::PinnedCode {
        cdhash: "invalid".into(),
        app_bundle: PathBuf::from("/Applications/swiftGuard.app"),
    };
    assert!(matches!(policy.validate(), Err(Error::Denied)));
}

/// Load a development fixture with a representative user-home scope.
fn test_policy() -> Policy {
    let mut policy: Policy = serde_json::from_str(include_str!(
        "../../tests/fixtures/development-policy.test.json"
    ))
    .unwrap();
    policy.filesystem_roots = vec![PathBuf::from("/Users/alice")];
    policy
}

/// Configured byte, entry and time budgets cannot exceed fixed ceilings.
#[test]
fn policy_bounds_cannot_exceed_fixed_runtime_ceilings() {
    let policy = test_policy();
    assert!(policy.validate().is_ok());

    let mut excessive_bytes = policy.clone();
    excessive_bytes.max_bytes = MAX_ACTION_BYTES + 1;
    assert!(excessive_bytes.validate().is_err());

    let mut excessive_entries = policy.clone();
    excessive_entries.max_entries = MAX_ACTION_ENTRIES + 1;
    assert!(excessive_entries.validate().is_err());

    let mut excessive_timeout = policy.clone();
    excessive_timeout.action_timeout_seconds = MAX_ACTION_SECONDS + 1;
    assert!(excessive_timeout.validate().is_err());
}
