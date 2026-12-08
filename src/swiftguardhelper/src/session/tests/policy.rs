use super::super::*;

/// Runtime policy fixes resource ceilings and excludes scope roots themselves.
#[test]
fn runtime_policy_fixes_limits_and_scopes_filesystem_roots() {
    let policy = build_policy(
        501,
        20,
        vec![
            PathBuf::from("/Users/alice"),
            PathBuf::from("/Volumes/Backup"),
        ],
    )
    .unwrap();
    assert_eq!(policy.max_bytes, 1 << 30);
    assert_eq!(policy.action_timeout_seconds, 120);
    assert_eq!(policy.max_entries, 256);
    assert_eq!(policy.filesystem_roots.len(), 2);
    assert!(policy.allow_shutdown);
    assert!(policy.allow_hibernate);
    assert!(policy.permits_path(Path::new("/Users/alice/Documents/file")));
    assert!(policy.permits_path(Path::new("/Volumes/Backup/archive/file")));
    assert!(!policy.permits_path(Path::new("/Users/alice")));
    assert!(!policy.permits_path(Path::new("/Volumes/Backup")));
}

/// External-volume scopes are bounded to the configured maximum.
#[test]
fn runtime_scope_accepts_at_most_32_external_volumes() {
    let volumes = (0..MAX_EXTERNAL_VOLUMES)
        .map(|index| PathBuf::from(format!("/Volumes/Backup-{index}")))
        .collect::<Vec<_>>();
    let mut roots = vec![PathBuf::from("/Users/alice")];
    roots.extend(volumes);
    assert!(build_policy(501, 20, roots).is_ok());

    let mut roots = vec![PathBuf::from("/Users/alice")];
    roots.extend(
        (0..=MAX_EXTERNAL_VOLUMES).map(|index| PathBuf::from(format!("/Volumes/Backup-{index}"))),
    );
    assert!(build_policy(501, 20, roots).is_err());
}

/// Refreshing a production policy cannot relax its pins or resource ceilings.
#[test]
fn refreshed_production_policy_preserves_pins_and_fixed_safety_bounds() {
    let session = RuntimeIdentity {
        uid: 501,
        gid: 20,
        home: PathBuf::from("/Users/alice"),
        home_device: 1,
        identity: Identity::DevelopmentUser {
            acknowledge_same_user_trust: true,
        },
    };
    assert!(
        session
            .policy_for_roots(vec![session.home.clone()])
            .unwrap()
            .allow_exit
    );
    assert!(
        session
            .clone()
            .with_production_identity(session.identity.clone())
            .is_err()
    );
    let session = session
        .with_production_identity(Identity::PinnedCode {
            cdhash: "a".repeat(40),
            app_bundle: PathBuf::from(crate::trust::APP),
        })
        .unwrap();
    for roots in [
        vec![session.home.clone()],
        vec![session.home.clone(), PathBuf::from("/Volumes/Backup")],
    ] {
        let policy = session.policy_for_roots(roots.clone()).unwrap();
        policy.require_production().unwrap();
        assert!(
            matches!(policy.identity, Identity::PinnedCode { ref cdhash, ref app_bundle }
            if cdhash == &"a".repeat(40) && app_bundle == Path::new(crate::trust::APP))
        );
        assert!(!policy.allow_exit);
        assert_eq!(policy.filesystem_roots, roots);
        assert_eq!(policy.uid, 501);
        assert_eq!(policy.gid, 20);
        assert_eq!(policy.max_bytes, MAX_ACTION_BYTES);
        assert_eq!(policy.max_entries, MAX_ACTION_ENTRIES);
        assert_eq!(policy.action_timeout_seconds, MAX_ACTION_SECONDS);
    }
}
