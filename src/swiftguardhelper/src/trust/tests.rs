use super::*;
use serde_json::json;
use std::os::unix::fs::{PermissionsExt, symlink};

/// Produce a valid pinned trust configuration for mutation-based tests.
fn config() -> serde_json::Value {
    json!({"version":2,"app_profile":"certificate_pinned_v1","app_bundle":APP,"app_cdhash":"a".repeat(40),"helper_binary":HELPER,"service_uid":501})
}

/// Trust pins cannot redirect executable paths or expand production policy.
#[test]
fn strict_pins_cannot_select_paths_or_widen_policy() {
    assert!(Trust::decode(&serde_json::to_vec(&config()).unwrap()).is_ok());
    let mut numeric_hash = config();
    numeric_hash["app_cdhash"] = json!("1234567890".repeat(4));
    assert!(Trust::decode(&serde_json::to_vec(&numeric_hash).unwrap()).is_ok());
    for (field, value) in [
        ("version", json!(1)),
        ("version", json!(3)),
        ("service_uid", json!(500)),
        ("service_uid", json!(true)),
        ("service_uid", json!(-1)),
        ("service_uid", json!(501.0)),
        ("service_uid", json!(u64::MAX)),
        ("app_profile", json!("helper")),
        ("app_profile", json!("ad_hoc_pinned_v1")),
        ("app_profile", json!(false)),
        ("app_bundle", json!("/Applications/swiftGuard.app")),
        ("helper_binary", json!("/usr/bin/true")),
        (
            "helper_binary",
            json!("/Library/PrivilegedHelperTools/dev.lennolium.swiftguardhelper"),
        ),
        ("app_cdhash", json!("A".repeat(40))),
        ("app_cdhash", json!("g".repeat(40))),
        ("app_cdhash", json!("a".repeat(39))),
        ("allow_exit", json!(true)),
        ("uid", json!(501)),
        ("max_bytes", json!(u64::MAX)),
        ("identity", json!({"mode":"development_user"})),
    ] {
        let mut input = config();
        input[field] = value;
        assert!(
            Trust::decode(&serde_json::to_vec(&input).unwrap()).is_err(),
            "{field}"
        );
    }
    for bytes in [
        b"{}".as_slice(),
        b"null",
        b"{\"version\":1,\"version\":1}",
        b"{}{}",
    ] {
        assert!(Trust::decode(bytes).is_err());
    }
    assert!(Trust::decode(&vec![b' '; 4097]).is_err());
    let mut old = config();
    old.as_object_mut().unwrap().remove("service_uid");
    old["version"] = json!(1);
    assert!(Trust::decode(&serde_json::to_vec(&old).unwrap()).is_err());
}

/// Decode reports capacity, syntax and pin failures in their established order.
#[test]
fn decode_preserves_capacity_parse_and_pin_error_precedence() {
    assert!(matches!(
        Trust::decode(&vec![b'{'; MAX_CONFIG_BYTES as usize + 1]),
        Err(Error::Capacity)
    ));
    assert!(matches!(Trust::decode(b"{"), Err(Error::Invalid)));
    let mut invalid_pin = config();
    invalid_pin["version"] = json!(1);
    assert!(matches!(
        Trust::decode(&serde_json::to_vec(&invalid_pin).unwrap()),
        Err(Error::Denied)
    ));
}

/// The approved service UID must agree with the production policy.
#[test]
fn approved_service_uid_must_match_production_policy() {
    let trust = Trust::decode(&serde_json::to_vec(&config()).unwrap()).unwrap();
    assert_eq!(trust.service_uid(), 501);
    let mut policy = crate::policy::Policy {
        version: 1,
        uid: 501,
        gid: 20,
        identity: trust.identity(),
        allow_shutdown: false,
        allow_hibernate: false,
        allow_exit: false,
        filesystem_roots: vec![],
        max_bytes: 1024,
        max_entries: 10,
        action_timeout_seconds: 5,
    };
    assert!(trust.verify_policy(&policy).is_ok());
    policy.uid = 502;
    assert!(trust.verify_policy(&policy).is_err());
    policy.uid = 501;
    policy.allow_exit = true;
    assert!(trust.verify_policy(&policy).is_err());
    policy.allow_exit = false;
    policy.identity = Identity::DevelopmentUser {
        acknowledge_same_user_trust: true,
    };
    assert!(trust.verify_policy(&policy).is_err());
}

/// Configuration metadata must identify a root-owned single-link regular file.
#[test]
fn config_metadata_require_root_owned_single_link_regular_file() {
    assert!(Trust::validate_metadata(true, 0, 0o600, 1, 128).is_ok());
    for metadata in [
        (false, 0, 0o600, 1, 128),
        (true, 501, 0o600, 1, 128),
        (true, 0, 0o622, 1, 128),
        (true, 0, 0o600, 2, 128),
        (true, 0, 0o600, 1, MAX_CONFIG_BYTES + 1),
    ] {
        assert!(
            Trust::validate_metadata(metadata.0, metadata.1, metadata.2, metadata.3, metadata.4)
                .is_err(),
            "{metadata:?}"
        );
    }
}

/// Bounded configuration reads propagate errors from the underlying reader.
#[test]
fn bounded_config_reads_propagate_io_failures() {
    let input = serde_json::to_vec(&config()).unwrap();
    let bytes = Trust::read_config(&mut std::io::Cursor::new(&input)).unwrap();
    assert_eq!(bytes, input);

    let too_long = vec![b' '; MAX_CONFIG_BYTES as usize + 1];
    let bytes = Trust::read_config(&mut std::io::Cursor::new(too_long)).unwrap();
    assert_eq!(bytes.len(), MAX_CONFIG_BYTES as usize + 1);
    assert!(matches!(Trust::decode(&bytes), Err(Error::Capacity)));

    /// Simulate an input source that fails before yielding configuration bytes.
    struct FailedReader;
    impl Read for FailedReader {
        /// Propagate a synthetic I/O failure to the configuration loader.
        fn read(&mut self, _: &mut [u8]) -> std::io::Result<usize> {
            Err(std::io::ErrorKind::PermissionDenied.into())
        }
    }
    assert!(Trust::read_config(&mut FailedReader).is_err());
}

/// User-owned, read-only and symlink configurations are not trusted.
#[test]
fn user_owned_read_only_and_symlink_configs_are_not_trusted() {
    // A non-root owner never becomes trusted just by removing write permissions.
    assert!(
        !rustix::process::geteuid().is_root(),
        "Never run tests as root"
    );
    let directory = tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
    let path = directory.path().join("trust.json");
    std::fs::write(&path, serde_json::to_vec(&config()).unwrap()).unwrap();
    std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o444)).unwrap();
    assert!(Trust::load_path(&path).is_err());
    let alias = directory.path().join("alias.json");
    symlink(&path, &alias).unwrap();
    assert!(Trust::load_path(&alias).is_err());
    assert!(Trust::load_path(directory.path()).is_err());
}
