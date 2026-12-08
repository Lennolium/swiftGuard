use super::super::*;

#[link(name = "CoreFoundation", kind = "framework")]
unsafe extern "C" {
    /// Create a fixture array borrowing its elements without callbacks.
    fn CFArrayCreate(allocator: Cf, values: *const Cf, count: isize, callbacks: Cf) -> Cf;
    /// Create a fixture data object that is deliberately not a string.
    fn CFDataCreate(allocator: Cf, bytes: *const u8, count: isize) -> Cf;
    /// Create a fixture string from bytes, including embedded NUL characters.
    fn CFStringCreateWithBytes(
        allocator: Cf,
        bytes: *const u8,
        count: isize,
        encoding: u32,
        external: bool,
    ) -> Cf;
}

/// Attribute conversion rejects wrong native types and non-singleton values.
#[test]
fn local_attributes_require_one_native_string() {
    // SAFETY: The live byte slice is copied into an owned CFData.
    let data =
        CfObject::new(unsafe { CFDataCreate(std::ptr::null(), b"501".as_ptr(), 3) }).unwrap();
    assert!(matches!(local_attribute_string(&data), Err(Error::Denied)));
    // SAFETY: The NUL-terminated static UTF-8 input is copied into an owned string.
    let text = CfObject::new(unsafe {
        CFStringCreateWithCString(std::ptr::null(), c"501".as_ptr(), 0x0800_0100)
    })
    .unwrap();
    for elements in [
        vec![],
        vec![std::ptr::null()],
        vec![data.0],
        vec![text.0, text.0],
    ] {
        // SAFETY: The slice and borrowed elements stay live until the array is dropped.
        let values = CfObject::new(unsafe {
            CFArrayCreate(
                std::ptr::null(),
                elements.as_ptr(),
                elements.len() as isize,
                std::ptr::null(),
            )
        })
        .unwrap();
        assert!(matches!(
            local_attribute_string(&values),
            Err(Error::Denied)
        ));
    }
}

/// Valid UTF-8 is preserved while oversized attribute values fail closed.
#[test]
fn local_attribute_strings_preserve_utf8_and_enforce_buffer_limit() {
    for expected in [
        String::new(),
        "501".into(),
        "/Users/alice".into(),
        "user-\u{00e4}".into(),
        "user-\u{1f600}".into(),
        "a".repeat(4095),
        "a".repeat(4096),
    ] {
        let input = std::ffi::CString::new(expected.as_str()).unwrap();
        // SAFETY: The NUL-free UTF-8 string remains live while CF copies it.
        let text = CfObject::new(unsafe {
            CFStringCreateWithCString(std::ptr::null(), input.as_ptr(), 0x0800_0100)
        })
        .unwrap();
        // SAFETY: The single element remains owned by text until values is dropped.
        let values =
            CfObject::new(unsafe { CFArrayCreate(std::ptr::null(), &text.0, 1, std::ptr::null()) })
                .unwrap();
        if expected.len() < 4096 {
            assert_eq!(local_attribute_string(&values).unwrap(), expected);
        } else {
            assert!(matches!(
                local_attribute_string(&values),
                Err(Error::Denied)
            ));
        }
    }
}

/// Embedded NULs must not turn a different account attribute into a matching prefix.
#[test]
fn local_attribute_strings_reject_embedded_nul() {
    for input in [&b"501\0ignored"[..], &b"/Users/alice\0ignored"[..]] {
        // SAFETY: CF copies the live UTF-8 bytes, including their embedded NUL.
        let text = CfObject::new(unsafe {
            CFStringCreateWithBytes(
                std::ptr::null(),
                input.as_ptr(),
                input.len() as isize,
                0x0800_0100,
                false,
            )
        })
        .unwrap();
        // SAFETY: The element remains owned by text until the array is dropped.
        let values =
            CfObject::new(unsafe { CFArrayCreate(std::ptr::null(), &text.0, 1, std::ptr::null()) })
                .unwrap();
        assert!(matches!(
            local_attribute_string(&values),
            Err(Error::Denied)
        ));
    }
}

/// Passwd string pointers and their terminators must lie inside the supplied buffer.
#[test]
fn passwd_strings_are_confined_to_the_lookup_buffer() {
    let buffer = b"alice\0home";
    assert_eq!(
        passwd_string(buffer, buffer.as_ptr().cast())
            .unwrap()
            .to_bytes(),
        b"alice"
    );
    assert!(passwd_string(buffer, buffer.as_ptr().wrapping_add(6).cast()).is_err());
    assert!(passwd_string(buffer, std::ptr::null()).is_err());
    assert!(passwd_string(buffer, buffer.as_ptr().wrapping_add(buffer.len()).cast()).is_err());
}

/// Snapshotting a local console user and mounts does not modify them.
#[test]
fn local_console_identity_and_mount_snapshot_are_read_only() {
    let Some((uid, gid)) = optional_console_user().unwrap() else {
        return;
    };
    assert!(uid >= MIN_LOCAL_UID);
    assert_ne!(gid, 0);

    let (home, username) = passwd_home(uid, gid).unwrap();
    assert!(valid_home_path(&home));
    verify_local_account(&username, uid, gid, &home).unwrap();

    let identity = runtime_identity().unwrap();
    assert_eq!(identity.uid, uid);
    assert_eq!(identity.gid, gid);
    assert_eq!(identity.home, home);
    let snapshot = identity.snapshot().unwrap();
    assert_eq!(snapshot.policy.uid, uid);
    assert_eq!(snapshot.policy.gid, gid);
    assert_eq!(snapshot.policy.filesystem_roots[0], home);
    assert!(snapshot.scope.validate(&snapshot.policy).is_ok());
}

/// Invalid console identities and nonlocal homes cannot establish a session.
#[test]
fn invalid_console_users_and_nonlocal_home_paths_fail_closed() {
    for (uid, gid, home) in [
        (0, 0, "/Users/root"),
        (501, 0, "/Users/alice"),
        (499, 20, "/Users/alice"),
        (501, 20, "/Network/alice"),
        (501, 20, "/Users"),
        (501, 20, "/Users/Shared"),
    ] {
        assert!(
            build_policy(uid, gid, vec![PathBuf::from(home)]).is_err(),
            "{uid}:{gid}:{home}"
        );
    }
    assert!(passwd_home(0, 0).is_err());
}

/// A home must be a direct local user home rather than an arbitrary path.
#[test]
fn home_validation_accepts_only_direct_local_user_homes() {
    for home in ["/Users/alice", "/Users/user-501"] {
        assert!(valid_home_path(Path::new(home)), "{home}");
    }
    for home in [
        "",
        "Users/alice",
        "/Users",
        "/Users/Shared",
        "/Users/alice/Documents",
        "/Network/alice",
        "/Users/../alice",
        "/Users//alice",
        "/Users/alice/.",
    ] {
        assert!(!valid_home_path(Path::new(home)), "{home}");
    }
}

/// Compare a live console snapshot with the authenticated current user.
#[test]
#[ignore = "requires an active local console session"]
fn live_console_snapshot_matches_the_authenticated_process_user() {
    let current_uid = rustix::process::geteuid().as_raw();
    assert_ne!(current_uid, 0, "Never run session tests as root");
    let session = runtime_identity().expect("active local console identity");
    let snapshot = session.snapshot().expect("fresh mount snapshot");
    assert_eq!(snapshot.policy.uid, current_uid);
    assert!(snapshot.policy.filesystem_roots[0].starts_with("/Users"));
    assert_eq!(snapshot.policy.max_bytes, MAX_ACTION_BYTES);
    assert_eq!(snapshot.policy.max_entries, MAX_ACTION_ENTRIES);
    assert_eq!(snapshot.policy.action_timeout_seconds, MAX_ACTION_SECONDS);
}
