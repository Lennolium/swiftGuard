//! Authenticate local socket peers and verify production signing identities.

use crate::policy::{Identity, Policy};
use crate::{Error, Result};
use std::os::fd::AsRawFd;
use std::os::unix::net::UnixStream;
use std::sync::atomic::AtomicBool;
use std::time::Instant;

pub(crate) const LOCAL_PEERTOKEN: libc::c_int = 0x006;

#[derive(Clone, Copy)]
/// Kernel-provided socket credentials bound to an audit token.
pub struct Peer {
    /// Effective peer user ID.
    pub uid: u32,
    /// Effective peer group ID.
    pub gid: u32,
    token: [u32; 8],
}

impl Peer {
    /// Returns the PID embedded in the audit token.
    pub fn pid(&self) -> u32 {
        self.token[5]
    }
}

/// Reads and cross-checks kernel socket credentials and audit token.
///
/// # Errors
/// Returns an error when credentials cannot be obtained or do not agree.
pub fn peer(stream: &impl AsRawFd) -> Result<Peer> {
    let mut uid = 0;
    let mut gid = 0;
    // SAFETY: getpeereid writes two correctly sized output values for a live socket.
    if unsafe { libc::getpeereid(stream.as_raw_fd(), &mut uid, &mut gid) } != 0 {
        return Err(std::io::Error::last_os_error().into());
    }
    let mut token = [0u32; 8];
    let mut length = std::mem::size_of_val(&token) as libc::socklen_t;
    // SAFETY: LOCAL_PEERTOKEN (macOS sys/un.h) fills the correctly sized audit token.
    let result = unsafe {
        libc::getsockopt(
            stream.as_raw_fd(),
            0,
            LOCAL_PEERTOKEN,
            token.as_mut_ptr().cast(),
            &mut length,
        )
    };
    if result != 0 || length as usize != std::mem::size_of_val(&token) || token[1] != uid {
        return Err(Error::Denied);
    }
    Ok(Peer { uid, gid, token })
}

/// Authenticates a peer against the configured identity.
///
/// # Errors
/// Denies unverifiable peers, untrusted code, or a verification deadline.
pub fn authorize(stream: &UnixStream, policy: &Policy) -> Result<Peer> {
    authorize_with_stop(stream, policy, &AtomicBool::new(false))
}

/// Verifies the immutable on-disk app under the fixed certificate app profile.
///
/// Requires the exact administrator-approved certificate-signed CDHash.
///
/// # Errors
/// Rejects mutable installations, invalid signatures and weakened runtime settings.
pub fn validate_installation(bundle: &std::path::Path, hash: &str) -> Result<()> {
    crate::filesystem::immutable_installation(bundle)?;
    code::validate_static(bundle, hash, code::Profile::CertificateApp)
}

/// Verifies an immutable helper with strict library validation and no exceptions.
///
/// # Errors
/// Rejects invalid signatures, mutable code and any weakened helper runtime setting.
pub fn validate_helper_installation(path: &std::path::Path, hash: &str) -> Result<()> {
    crate::filesystem::immutable_installation(path)?;
    code::validate_static(path, hash, code::Profile::Helper)
}

/// Binds a protected helper installation to this process's kernel CDHash.
///
/// # Errors
/// Rejects a different path, changed code, invalid live signing state or
/// a helper signature that does not satisfy the production profile.
pub fn validate_running_helper(path: &std::path::Path) -> Result<()> {
    if crate::filesystem::running_executable()? != path {
        return Err(Error::Denied.context("helper_running_path"));
    }
    crate::filesystem::immutable_installation(path)?;
    code::validate_running_helper(path)
}

/// Bind peer credentials and code identity to the policy within a stop-aware deadline.
pub(crate) fn authorize_with_stop(
    stream: &UnixStream,
    policy: &Policy,
    stop: &AtomicBool,
) -> Result<Peer> {
    authorize_peer(stream, policy, stop, AuthenticationStage::Request)
}

/// Check live pinned code before issuing a challenge, without granting a session.
///
/// The signed LOGIN must still pass the full uncached installation verification.
pub(crate) fn admit_connection(
    stream: &UnixStream,
    policy: &Policy,
    stop: &AtomicBool,
) -> Result<Peer> {
    authorize_peer(stream, policy, stop, AuthenticationStage::Connection)
}

/// Distinguish live challenge admission from full per-request authorization.
#[derive(Clone, Copy)]
enum AuthenticationStage {
    Connection,
    Request,
}

/// Apply the same kernel credentials and deadline to either authentication stage.
fn authorize_peer(
    stream: &UnixStream,
    policy: &Policy,
    stop: &AtomicBool,
    stage: AuthenticationStage,
) -> Result<Peer> {
    let verification = crate::filesystem::Verification {
        deadline: Instant::now() + crate::filesystem::VERIFICATION_BUDGET,
        stop,
    };
    let peer = peer(stream).map_err(|error| error.context("peer_credentials"))?;
    if peer.uid != policy.uid || peer.gid != policy.gid {
        return Err(Error::Denied.context("peer_uid_gid"));
    }
    match &policy.identity {
        Identity::DevelopmentUser {
            acknowledge_same_user_trust: true,
        } => {}
        Identity::PinnedCode { cdhash, app_bundle } => match stage {
            AuthenticationStage::Connection => {
                code::validate_connection(peer.token, cdhash, app_bundle, &verification)
            }
            AuthenticationStage::Request => {
                code::validate(peer.token, cdhash, app_bundle, &verification)
            }
        }
        .map_err(|error| error.context("peer_code"))?,
        _ => return Err(Error::Denied),
    }
    verification
        .check()
        .map_err(|error| error.context("peer_verification_deadline"))?;
    Ok(peer)
}

/// Inspect audit-token-bound processes and their signed installation using macOS APIs.
mod code {
    use crate::{Error, Result};
    use std::cell::Cell;
    use std::ffi::{CString, c_void};
    use std::ptr;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::time::{Duration, Instant};

    static NEXT_CHECK: AtomicUsize = AtomicUsize::new(1);
    static ACTIVE_CHECKS: AtomicUsize = AtomicUsize::new(0);

    /// Accumulate overlapping phases locally and emit only one record per check.
    struct Timings {
        id: usize,
        stage: &'static str,
        started: Instant,
        active_start: usize,
        phases: [Cell<Option<Duration>>; 7],
        static_status: Cell<Option<i32>>,
    }

    impl Timings {
        /// Count simultaneous checks without serializing native validation.
        fn new(stage: &'static str) -> Self {
            Self {
                id: NEXT_CHECK.fetch_add(1, Ordering::Relaxed),
                stage,
                started: Instant::now(),
                active_start: ACTIVE_CHECKS.fetch_add(1, Ordering::Relaxed) + 1,
                phases: std::array::from_fn(|_| Cell::new(None)),
                static_status: Cell::new(None),
            }
        }

        /// Execute a phase exactly once, retaining its original failure.
        fn measure<T>(
            &self,
            phase: IdentityPhase,
            operation: impl FnOnce() -> Result<T>,
        ) -> Result<T> {
            let started = Instant::now();
            let result = operation();
            self.phases[phase as usize].set(Some(started.elapsed()));
            result
        }

        /// Format only fixed labels, counters, durations and sanitized error phases.
        fn message<T>(&self, result: &Result<T>) -> String {
            let mut message = format!(
                "identity_timing check={} stage={} elapsed_ms={:.1} active_start={} active_end={} success={} failure={}",
                self.id,
                self.stage,
                self.started.elapsed().as_secs_f64() * 1000.0,
                self.active_start,
                ACTIVE_CHECKS.load(Ordering::Relaxed),
                result.is_ok(),
                result
                    .as_ref()
                    .err()
                    .and_then(Error::phase)
                    .unwrap_or(if result.is_ok() {
                        "none"
                    } else {
                        "unspecified"
                    }),
            );
            for phase in [
                IdentityPhase::Installation,
                IdentityPhase::Signatures,
                IdentityPhase::DynamicSignature,
                IdentityPhase::StaticSignature,
                IdentityPhase::StaticMetadata,
                IdentityPhase::StaticValidation,
                IdentityPhase::StaticCode,
            ] {
                let elapsed = self.phases[phase as usize].get().map_or_else(
                    || "na".to_owned(),
                    |duration| format!("{:.1}", duration.as_secs_f64() * 1000.0),
                );
                message.push_str(&format!(" {}_ms={elapsed}", phase.name()));
            }
            message.push_str(&format!(
                " static_status={}",
                self.static_status
                    .get()
                    .map_or_else(|| "na".to_owned(), |value| value.to_string())
            ));
            message
        }

        /// Keep failed checks available without enabling a live DEBUG stream.
        fn record<T>(&self, result: &Result<T>) {
            let message = self.message(result);
            if result.is_ok() {
                crate::logging::debug(&message);
            } else {
                crate::logging::event(&message);
            }
        }
    }

    impl Drop for Timings {
        /// Release the diagnostic counter even during unwinding.
        fn drop(&mut self) {
            ACTIVE_CHECKS.fetch_sub(1, Ordering::Relaxed);
        }
    }

    /// Fixed, non-sensitive labels for peer verification phases.
    #[derive(Clone, Copy)]
    enum IdentityPhase {
        Installation,
        Signatures,
        DynamicSignature,
        StaticSignature,
        StaticMetadata,
        StaticValidation,
        StaticCode,
    }

    impl IdentityPhase {
        /// Return the stable system-log label for this phase.
        fn name(self) -> &'static str {
            match self {
                Self::Installation => "immutable_installation",
                Self::Signatures => "code_signatures",
                Self::DynamicSignature => "dynamic_signature",
                Self::StaticSignature => "static_signature",
                Self::StaticMetadata => "static_metadata",
                Self::StaticValidation => "static_validation",
                Self::StaticCode => "static_code",
            }
        }
    }

    /// Opaque Core Foundation handle used by the native signing APIs.
    type CF = *const c_void;
    const UTF8_ENCODING: u32 = 0x0800_0100;
    const SIGNING_INFORMATION: u32 = 1 << 1;
    const STRICT_NESTED_VALIDATION: u32 = (1 << 0) | (1 << 3) | (1 << 4);
    const CS_OPS_STATUS: u32 = 0;
    const CS_OPS_CDHASH: u32 = 5;

    #[link(name = "CoreFoundation", kind = "framework")]
    unsafe extern "C" {
        /// Copy bytes into an owned Core Foundation data object.
        fn CFDataCreate(allocator: CF, bytes: *const u8, length: isize) -> CF;
        /// Create a dictionary with the supplied keys, values and callbacks.
        fn CFDictionaryCreate(
            allocator: CF,
            keys: *const CF,
            values: *const CF,
            count: isize,
            key_callbacks: CF,
            value_callbacks: CF,
        ) -> CF;
        /// Create an owned string from NUL-terminated text.
        fn CFStringCreateWithCString(allocator: CF, text: *const i8, encoding: u32) -> CF;
        /// Borrow a dictionary value for the lifetime of the dictionary.
        fn CFDictionaryGetValue(dictionary: CF, key: CF) -> CF;
        /// Return the runtime type identifier of a Core Foundation object.
        fn CFGetTypeID(value: CF) -> usize;
        /// Return the dictionary type identifier.
        fn CFDictionaryGetTypeID() -> usize;
        /// Return the number type identifier.
        fn CFNumberGetTypeID() -> usize;
        /// Convert a Core Foundation number into a caller-provided value.
        fn CFNumberGetValue(number: CF, kind: isize, value: *mut c_void) -> bool;
        static kCFBooleanFalse: CF;
        static kCFBooleanTrue: CF;
        /// Release an owned Core Foundation reference.
        fn CFRelease(value: CF);
        /// Copy a URL's filesystem representation into the supplied buffer.
        fn CFURLGetFileSystemRepresentation(
            url: CF,
            resolve: bool,
            buffer: *mut u8,
            size: isize,
        ) -> bool;
        /// Create an owned file URL from a filesystem path.
        fn CFURLCreateFromFileSystemRepresentation(
            allocator: CF,
            bytes: *const u8,
            length: isize,
            directory: bool,
        ) -> CF;
    }

    #[link(name = "Security", kind = "framework")]
    unsafe extern "C" {
        static kSecGuestAttributeAudit: CF;
        static kSecCodeInfoEntitlementsDict: CF;
        static kSecCodeInfoFlags: CF;
        /// Copy a live code object selected by kernel-bound guest attributes.
        fn SecCodeCopyGuestWithAttributes(
            host: CF,
            attributes: CF,
            flags: u32,
            code: *mut CF,
        ) -> i32;
        /// Compile a code-signing requirement string.
        fn SecRequirementCreateWithString(text: CF, flags: u32, requirement: *mut CF) -> i32;
        /// Verify a live code object against a signing requirement.
        fn SecCodeCheckValidity(code: CF, flags: u32, requirement: CF) -> i32;
        /// Copy the static code associated with a live process.
        fn SecCodeCopyStaticCode(code: CF, flags: u32, static_code: *mut CF) -> i32;
        /// Copy the filesystem URL of a signed code object.
        fn SecCodeCopyPath(code: CF, flags: u32, path: *mut CF) -> i32;
        /// Verify static code and its nested content against a requirement.
        fn SecStaticCodeCheckValidity(code: CF, flags: u32, requirement: CF) -> i32;
        /// Copy the signing metadata dictionary for a code object.
        fn SecCodeCopySigningInformation(code: CF, flags: u32, information: *mut CF) -> i32;
        /// Create a static code object for the supplied filesystem URL.
        fn SecStaticCodeCreateWithPath(path: CF, flags: u32, code: *mut CF) -> i32;
    }

    unsafe extern "C" {
        /// Query signing information for the calling process when pid is zero.
        fn csops(pid: libc::pid_t, operation: u32, address: *mut c_void, size: usize) -> i32;
        /// Query process signing status bound to a kernel audit token.
        fn csops_audittoken(
            pid: libc::pid_t,
            operation: u32,
            address: *mut c_void,
            size: usize,
            token: *mut u32,
        ) -> i32;
    }

    /// Marker for a Core Foundation data reference.
    enum Data {}
    /// Marker for a Core Foundation dictionary reference.
    enum Dictionary {}
    /// Marker for a Core Foundation string reference.
    enum StringObject {}
    /// Marker for a live Security code reference.
    enum Code {}
    /// Marker for a static Security code reference.
    enum StaticCode {}
    /// Marker for a compiled signing requirement.
    enum Requirement {}
    /// Marker for a Core Foundation URL reference.
    enum Url {}

    /// Select the distinct runtime and entitlement requirements for each binary.
    #[derive(Clone, Copy, PartialEq, Eq)]
    pub(super) enum Profile {
        CertificateApp,
        Helper,
    }

    impl Profile {
        /// Include the live-process validity bit in the required static flags.
        fn required_runtime_flags(self) -> u32 {
            self.required_flags() | 0x1
        }

        /// Return the signing flags required for this code profile.
        fn required_flags(self) -> u32 {
            let common = 0x100 | 0x200 | 0x10000;
            match self {
                Self::CertificateApp => common,
                Self::Helper => common | 0x800 | 0x2000,
            }
        }

        /// Reject debug and inappropriate signing flags for the profile.
        fn forbidden_flags(self) -> u32 {
            0x2 | 0x4
                | if self == Self::CertificateApp {
                    0x2000
                } else {
                    0
                }
        }
    }

    /// Release a non-null owned Core Foundation reference on drop.
    struct Owned<T>(CF, std::marker::PhantomData<T>);
    impl<T> Owned<T> {
        /// Reject failed native creation before taking ownership.
        fn new(value: CF) -> Result<Self> {
            if value.is_null() {
                Err(Error::Denied)
            } else {
                Ok(Self(value, std::marker::PhantomData))
            }
        }
    }
    impl<T> Drop for Owned<T> {
        /// Release the owned Core Foundation reference.
        fn drop(&mut self) {
            // SAFETY: Owned holds a non-null +1 reference from a CoreFoundation Copy/Create function.
            unsafe {
                CFRelease(self.0);
            }
        }
    }

    /// Borrowed entitlement dictionary tied to its owning signing-information object.
    struct BorrowedDictionary<'a> {
        value: CF,
        _owner: &'a Owned<Dictionary>,
    }

    /// Require the signed code flags to satisfy the selected hardened profile.
    fn hardened_flags(information: &Owned<Dictionary>, profile: Profile) -> Result<()> {
        // SAFETY: Security returns a dictionary; the borrowed value lives with information.
        let flags = unsafe { CFDictionaryGetValue(information.0, kSecCodeInfoFlags) };
        let mut value: u32 = 0;
        if flags.is_null()
            // SAFETY: The non-null value remains owned by information.
            || unsafe { CFGetTypeID(flags) != CFNumberGetTypeID() }
            // SAFETY: Type was checked; value is a live 32-bit integer output.
            || !unsafe { CFNumberGetValue(flags, 3, (&mut value as *mut u32).cast()) }
            || value & profile.required_flags() != profile.required_flags()
            || value & profile.forbidden_flags() != 0
        {
            return Err(Error::Denied);
        }
        Ok(())
    }

    /// Read bounded signing output for this process, without a reusable foreign PID.
    fn self_signing_bytes<const N: usize>(operation: u32) -> Result<[u8; N]> {
        let mut bytes = [0u8; N];
        // SAFETY: pid 0 selects this process; bytes is writable for exactly N bytes.
        if unsafe { csops(0, operation, bytes.as_mut_ptr().cast(), bytes.len()) } != 0 {
            return Err(
                Error::from(std::io::Error::last_os_error()).context("helper_kernel_identity")
            );
        }
        Ok(bytes)
    }

    /// Obtain the CDHash of the code actually mapped into this process.
    fn self_cdhash() -> Result<String> {
        let bytes = self_signing_bytes::<20>(CS_OPS_CDHASH)?;
        if bytes == [0; 20] {
            return Err(Error::Denied.context("helper_kernel_cdhash"));
        }
        Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
    }

    /// Reject invalid, debugged or weakened signing state on the running helper.
    fn validate_self_runtime() -> Result<()> {
        let status = u32::from_ne_bytes(self_signing_bytes(CS_OPS_STATUS)?);
        let profile = Profile::Helper;
        if status & profile.required_runtime_flags() != profile.required_runtime_flags()
            || status & (profile.forbidden_flags() | 0x10000000) != 0
        {
            return Err(Error::Denied.context("helper_runtime_flags"));
        }
        Ok(())
    }

    /// Require the protected disk image to match live kernel identity and hardening.
    pub(super) fn validate_running_helper(path: &std::path::Path) -> Result<()> {
        validate_self_runtime()?;
        let hash = self_cdhash()?;
        validate_static(path, &hash, Profile::Helper)
            .map_err(|error| error.context("helper_running_signature"))?;
        validate_self_runtime()?;
        if self_cdhash()? != hash {
            return Err(Error::Denied.context("helper_kernel_cdhash"));
        }
        Ok(())
    }

    /// Check the exact CDHash, nested signature, flags and entitlements on disk.
    pub(super) fn validate_static(
        bundle: &std::path::Path,
        hash: &str,
        profile: Profile,
    ) -> Result<()> {
        let text = static_requirement_text(hash)?;
        let code = static_code(bundle)?;
        let (string, requirement) = static_requirement(&text)?;
        let _string = string;
        validate_static_profile(&code, &requirement, profile)?;
        Ok(())
    }

    /// Validate the CDHash text before performing native path or signing work.
    fn static_requirement_text(hash: &str) -> Result<CString> {
        if hash.len() != 40 || !hash.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(Error::Denied);
        }
        CString::new(format!("cdhash H\"{hash}\"")).map_err(|_| Error::Invalid)
    }

    /// Create an owned static-code reference for the exact filesystem path.
    fn static_code(bundle: &std::path::Path) -> Result<Owned<StaticCode>> {
        use std::os::unix::ffi::OsStrExt;
        let bytes = bundle.as_os_str().as_bytes();
        // SAFETY: The path bytes remain live for the call and the returned URL is +1 owned.
        let url = Owned::<Url>::new(unsafe {
            CFURLCreateFromFileSystemRepresentation(
                ptr::null(),
                bytes.as_ptr(),
                bytes.len() as isize,
                true,
            )
        })?;
        let mut raw = ptr::null();
        // SAFETY: The URL is live and raw is a correctly sized output pointer.
        if unsafe { SecStaticCodeCreateWithPath(url.0, 0, &mut raw) } != 0 {
            return Err(Error::Denied);
        }
        Owned::<StaticCode>::new(raw)
    }

    /// Keep the requirement's source string owned alongside its compiled object.
    fn static_requirement(text: &CString) -> Result<(Owned<StringObject>, Owned<Requirement>)> {
        // SAFETY: The NUL-terminated UTF-8 input is live and the Create result is +1 owned.
        let string = Owned::<StringObject>::new(unsafe {
            CFStringCreateWithCString(ptr::null(), text.as_ptr(), UTF8_ENCODING)
        })?;
        let mut raw = ptr::null();
        // SAFETY: The created string is live and raw is a correctly sized output pointer.
        if unsafe { SecRequirementCreateWithString(string.0, 0, &mut raw) } != 0 {
            return Err(Error::Denied);
        }
        Ok((string, Owned::<Requirement>::new(raw)?))
    }

    /// Preserve the required order of static flags, entitlements and signature checks.
    fn validate_static_profile(
        code: &Owned<StaticCode>,
        requirement: &Owned<Requirement>,
        profile: Profile,
    ) -> Result<()> {
        validate_static_metadata(code, None, profile)?;
        // SAFETY: The code and requirement remain live through static validation.
        let status =
            unsafe { SecStaticCodeCheckValidity(code.0, STRICT_NESTED_VALIDATION, requirement.0) };
        if status != 0 {
            return Err(Error::Denied);
        }
        Ok(())
    }

    /// Reject weakening entitlements, except the app's required library-validation exception.
    fn hardened_entitlements(
        information: &Owned<Dictionary>,
        verification: Option<&crate::filesystem::Verification<'_>>,
        profile: Profile,
    ) -> Result<()> {
        let entitlements = entitlement_dictionary(information, profile)?;
        if let Some(entitlements) = entitlements {
            verify_entitlements(&entitlements, verification, profile)?;
        }
        Ok(())
    }

    /// Validate flags and entitlements from one owned signing-information snapshot.
    fn validate_static_metadata(
        code: &Owned<StaticCode>,
        verification: Option<&crate::filesystem::Verification<'_>>,
        profile: Profile,
    ) -> Result<()> {
        let information =
            signing_information(code).map_err(|error| error.context("peer_signing_information"))?;
        hardened_flags(&information, profile)
            .map_err(|error| error.context("peer_static_flags"))?;
        hardened_entitlements(&information, verification, profile)
            .map_err(|error| error.context("peer_entitlements"))
    }

    /// Copy the signing metadata dictionary while retaining native ownership.
    fn signing_information(code: &Owned<StaticCode>) -> Result<Owned<Dictionary>> {
        let mut raw = ptr::null();
        // SAFETY: The caller owns a live static code object; the Copy result is RAII-owned.
        if unsafe { SecCodeCopySigningInformation(code.0, SIGNING_INFORMATION, &mut raw) } != 0 {
            return Err(Error::Denied);
        }
        Owned::<Dictionary>::new(raw)
    }

    /// Require entitlement metadata to be a dictionary, with the helper's absent case allowed.
    fn entitlement_dictionary(
        information: &Owned<Dictionary>,
        profile: Profile,
    ) -> Result<Option<BorrowedDictionary<'_>>> {
        // SAFETY: Signing information is a CFDictionary; the static key is provided by Security.
        let entitlements =
            unsafe { CFDictionaryGetValue(information.0, kSecCodeInfoEntitlementsDict) };
        if entitlements.is_null() {
            return match profile {
                Profile::CertificateApp => Err(Error::Denied),
                Profile::Helper => Ok(None),
            };
        }
        // SAFETY: The non-null value remains owned by information.
        if unsafe { CFGetTypeID(entitlements) != CFDictionaryGetTypeID() } {
            return Err(Error::Denied);
        }
        Ok(Some(BorrowedDictionary {
            value: entitlements,
            _owner: information,
        }))
    }

    /// Check every forbidden entitlement, preserving the profile-specific exception.
    fn verify_entitlements(
        entitlements: &BorrowedDictionary<'_>,
        verification: Option<&crate::filesystem::Verification<'_>>,
        profile: Profile,
    ) -> Result<()> {
        for entitlement in [
            c"com.apple.security.cs.disable-library-validation",
            c"com.apple.security.cs.allow-dyld-environment-variables",
            c"com.apple.security.cs.allow-unsigned-executable-memory",
            c"com.apple.security.cs.disable-executable-page-protection",
            c"com.apple.security.cs.allow-jit",
            c"com.apple.security.cs.debugger",
            c"com.apple.security.get-task-allow",
            c"get-task-allow",
        ] {
            verify_entitlement(entitlements, entitlement, verification, profile)?;
        }
        Ok(())
    }

    /// Validate one entitlement after the deadline check and native key creation.
    fn verify_entitlement(
        entitlements: &BorrowedDictionary<'_>,
        entitlement: &std::ffi::CStr,
        verification: Option<&crate::filesystem::Verification<'_>>,
        profile: Profile,
    ) -> Result<()> {
        if let Some(verification) = verification {
            verification.check()?;
        }
        // SAFETY: The entitlement name is static UTF-8 and the created key is RAII-owned.
        let key = Owned::<StringObject>::new(unsafe {
            CFStringCreateWithCString(ptr::null(), entitlement.as_ptr(), UTF8_ENCODING)
        })?;
        // SAFETY: The live entitlement dictionary and key are valid.
        let value = unsafe { CFDictionaryGetValue(entitlements.value, key.0) };
        if profile == Profile::CertificateApp
            && entitlement == c"com.apple.security.cs.disable-library-validation"
        {
            // SAFETY: kCFBooleanTrue is the exact CoreFoundation boolean singleton.
            if value != unsafe { kCFBooleanTrue } {
                return Err(Error::Denied);
            }
            return Ok(());
        }
        // SAFETY: kCFBooleanFalse is a CoreFoundation singleton.
        if !value.is_null() && value != unsafe { kCFBooleanFalse } {
            return Err(Error::Denied);
        }
        Ok(())
    }

    /// Verify live code-signing status using the kernel audit token, not PID alone.
    fn validate_runtime(mut token: [u32; 8]) -> Result<()> {
        let mut status: u32 = 0;
        // SAFETY: The audit token binds the PID; status is a correctly sized output.
        let result = unsafe {
            csops_audittoken(
                token[5] as i32,
                CS_OPS_STATUS,
                (&mut status as *mut u32).cast(),
                std::mem::size_of_val(&status),
                token.as_mut_ptr(),
            )
        };
        if result != 0 {
            return Err(Error::from(std::io::Error::last_os_error()).context("peer_runtime_status"));
        }
        let required = Profile::CertificateApp.required_runtime_flags();
        let forbidden = Profile::CertificateApp.forbidden_flags() | 0x10000000;
        if status & required != required || status & forbidden != 0 {
            return Err(Error::Denied.context("peer_runtime_flags"));
        }
        Ok(())
    }

    /// Verify the live peer and immutable pinned installation within the deadline.
    pub fn validate(
        token: [u32; 8],
        hash: &str,
        bundle: &std::path::Path,
        verification: &crate::filesystem::Verification<'_>,
    ) -> Result<()> {
        let timings = Timings::new("request");
        let result = validate_peer(token, hash, bundle, verification, &timings);
        timings.record(&result);
        result
    }

    /// Authenticate live code before a challenge, deferring all disk trust to LOGIN.
    pub(super) fn validate_connection(
        token: [u32; 8],
        hash: &str,
        bundle: &std::path::Path,
        verification: &crate::filesystem::Verification<'_>,
    ) -> Result<()> {
        let timings = Timings::new("connection");
        let result = (|| {
            verification.check()?;
            validate_runtime(token)?;
            let text = static_requirement_text(hash)?;
            let code = audit_token_code(&token)?;
            validate_code_path(&code, bundle)?;
            let requirement = runtime_requirement(&text)?;
            timings.measure(IdentityPhase::DynamicSignature, || {
                validate_dynamic_signature(&code, &requirement)
            })?;
            validate_runtime(token)?;
            verification.check()
        })();
        timings.record(&result);
        result
    }

    /// Rebuild the complete peer verification for every signed request.
    fn validate_peer(
        token: [u32; 8],
        hash: &str,
        bundle: &std::path::Path,
        verification: &crate::filesystem::Verification<'_>,
        timings: &Timings,
    ) -> Result<()> {
        verification.check()?;
        validate_runtime(token)?;
        let text = static_requirement_text(hash)?;
        let code = audit_token_code(&token)?;
        timings.measure(IdentityPhase::Installation, || {
            validate_peer_installation(&code, bundle, verification)
        })?;
        let requirement = runtime_requirement(&text)?;
        timings.measure(IdentityPhase::Signatures, || {
            validate_code_signatures(&code, &requirement, verification, timings)
        })?;
        // Recheck the audit-token-bound process after the potentially lengthy tree validation.
        validate_runtime(token)?;
        verification.check()?;
        Ok(())
    }

    /// Validate the entire app tree, including Python resources and native extensions.
    fn validate_peer_installation(
        code: &Owned<Code>,
        bundle: &std::path::Path,
        verification: &crate::filesystem::Verification<'_>,
    ) -> Result<()> {
        validate_code_path(code, bundle)?;
        crate::filesystem::immutable_installation_checked(bundle, verification)
            .map_err(|error| error.context("peer_immutable_installation"))?;
        verification.check()?;
        Ok(())
    }

    /// Resolve guest code using the full kernel audit token rather than a reusable PID.
    fn audit_token_code(token: &[u32; 8]) -> Result<Owned<Code>> {
        // SAFETY: CFData copies the live 32-byte token; all Create results are owned.
        let data =
            Owned::<Data>::new(unsafe { CFDataCreate(ptr::null(), token.as_ptr().cast(), 32) })?;
        // SAFETY: Security provides a process-lifetime attribute key.
        let key = unsafe { kSecGuestAttributeAudit };
        // SAFETY: The non-retaining dictionary borrows a live key and owned data.
        let attrs = Owned::<Dictionary>::new(unsafe {
            CFDictionaryCreate(ptr::null(), &key, &data.0, 1, ptr::null(), ptr::null())
        })?;
        let mut raw = ptr::null();
        // SAFETY: The borrowed token data outlives attrs and this Copy call.
        if unsafe { SecCodeCopyGuestWithAttributes(ptr::null(), attrs.0, 0, &mut raw) } != 0 {
            return Err(Error::Denied.context("peer_guest_code"));
        }
        Owned::<Code>::new(raw)
    }

    /// Require the audit-token-resolved executable to belong to the approved bundle.
    fn validate_code_path(code: &Owned<Code>, bundle: &std::path::Path) -> Result<()> {
        let mut raw = ptr::null();
        // SAFETY: The live code owns the identity and raw is a valid Copy output.
        if unsafe { SecCodeCopyPath(code.0, 0, &mut raw) } != 0 {
            return Err(Error::Denied.context("peer_code_path"));
        }
        let url = Owned::<Url>::new(raw)?;
        let mut path = [0u8; 4096];
        // SAFETY: The URL is live and the writable buffer has the stated length.
        if !unsafe {
            CFURLGetFileSystemRepresentation(url.0, true, path.as_mut_ptr(), path.len() as isize)
        } {
            return Err(Error::Denied.context("peer_code_path"));
        }
        let path = crate::bounded_c_string(&path)
            .map_err(|error| error.context("peer_code_path"))?
            .to_bytes();
        use std::os::unix::ffi::OsStrExt;
        let executable = std::path::Path::new(std::ffi::OsStr::from_bytes(path));
        if executable != bundle
            && (executable.parent() != Some(bundle.join("Contents/MacOS").as_path())
                || executable.file_name().is_none())
        {
            return Err(Error::Denied.context("peer_installation_path"));
        }
        Ok(())
    }

    /// Compile the exact CDHash requirement after protected-installation validation.
    fn runtime_requirement(text: &CString) -> Result<Owned<Requirement>> {
        // SAFETY: The NUL-terminated UTF-8 input is live and the Create result is owned.
        let string = Owned::<StringObject>::new(unsafe {
            CFStringCreateWithCString(ptr::null(), text.as_ptr(), UTF8_ENCODING)
        })?;
        let mut raw = ptr::null();
        // SAFETY: The live string and correctly sized output are valid.
        if unsafe { SecRequirementCreateWithString(string.0, 0, &mut raw) } != 0 {
            return Err(Error::Denied);
        }
        Owned::<Requirement>::new(raw)
    }

    /// Check the live signature before obtaining and validating its static code.
    fn validate_code_signatures(
        code: &Owned<Code>,
        requirement: &Owned<Requirement>,
        verification: &crate::filesystem::Verification<'_>,
        timings: &Timings,
    ) -> Result<()> {
        timings.measure(IdentityPhase::DynamicSignature, || {
            validate_dynamic_signature(code, requirement)
        })?;
        verification.check()?;
        let static_code = timings.measure(IdentityPhase::StaticCode, || {
            let mut raw = ptr::null();
            // SAFETY: The code is live and raw is a valid Copy output pointer.
            if unsafe { SecCodeCopyStaticCode(code.0, 0, &mut raw) } != 0 {
                return Err(Error::Denied.context("peer_static_code"));
            }
            Owned::<StaticCode>::new(raw)
        })?;
        timings.measure(IdentityPhase::StaticSignature, || {
            validate_peer_static_code(&static_code, requirement, verification, timings)
        })
    }

    /// Keep the exact dynamic requirement identical at admission and per request.
    fn validate_dynamic_signature(
        code: &Owned<Code>,
        requirement: &Owned<Requirement>,
    ) -> Result<()> {
        // SAFETY: The code and compiled requirement remain owned for this call.
        if unsafe { SecCodeCheckValidity(code.0, 0, requirement.0) } != 0 {
            return Err(Error::Denied.context("peer_dynamic_signature"));
        }
        Ok(())
    }

    /// Preserve the flag, entitlement and nested-signature checks between deadline checks.
    fn validate_peer_static_code(
        code: &Owned<StaticCode>,
        requirement: &Owned<Requirement>,
        verification: &crate::filesystem::Verification<'_>,
        timings: &Timings,
    ) -> Result<()> {
        verification.check()?;
        timings.measure(IdentityPhase::StaticMetadata, || {
            validate_static_metadata(code, Some(verification), Profile::CertificateApp)
        })?;
        verification.check()?;
        timings.measure(IdentityPhase::StaticValidation, || {
            // SAFETY: Both code and requirement remain live through strict validation.
            let status = unsafe {
                SecStaticCodeCheckValidity(code.0, STRICT_NESTED_VALIDATION, requirement.0)
            };
            timings.static_status.set(Some(status));
            if status != 0 {
                return Err(Error::Denied.context("peer_static_signature"));
            }
            Ok(())
        })?;
        verification.check()?;
        Ok(())
    }

    #[cfg(test)]
    mod tests {
        use super::*;
        use std::io::Write;
        use std::os::unix::ffi::OsStrExt;
        use std::os::unix::net::UnixListener;
        use std::process::Command;
        use std::time::{Duration, Instant};

        /// Timing must execute the check once and preserve success and failure.
        #[test]
        fn timed_identity_checks_preserve_results() {
            let timings = Timings::new("request");
            let mut calls = 0;
            let value = timings
                .measure(IdentityPhase::Installation, || {
                    calls += 1;
                    Ok(42)
                })
                .unwrap();
            assert_eq!(value, 42);
            assert_eq!(calls, 1);
            let failure = timings.measure(IdentityPhase::Signatures, || -> Result<()> {
                calls += 1;
                Err(Error::Denied.context("test_identity"))
            });
            assert!(matches!(failure, Err(Error::Context { .. })));
            assert_eq!(failure.as_ref().unwrap_err().phase(), Some("test_identity"));
            assert_eq!(calls, 2);
            assert_eq!(IdentityPhase::Installation.name(), "immutable_installation");
            assert_eq!(IdentityPhase::Signatures.name(), "code_signatures");
            assert_eq!(IdentityPhase::DynamicSignature.name(), "dynamic_signature");
            assert_eq!(IdentityPhase::StaticSignature.name(), "static_signature");
            let message = timings.message(&failure);
            assert!(message.contains("stage=request"));
            assert!(message.contains("success=false failure=test_identity"));
            assert!(!message.contains("immutable_installation_ms=na"));
            assert!(!message.contains("code_signatures_ms=na"));
            assert!(message.contains("static_validation_ms=na"));
            assert_eq!(IdentityPhase::StaticMetadata.name(), "static_metadata");
            assert_eq!(IdentityPhase::StaticValidation.name(), "static_validation");
        }

        #[link(name = "CoreFoundation", kind = "framework")]
        unsafe extern "C" {
            fn CFRetain(value: CF) -> CF;
            fn CFGetRetainCount(value: CF) -> isize;
        }

        /// Kernel identity matches the mapped image, not another valid disk signature.
        #[test]
        fn kernel_cdhash_matches_signed_image_and_rejects_substitution() {
            const FIXTURE: &str = "SWIFTGUARD_SELF_IDENTITY_FIXTURE";
            let executable = crate::filesystem::running_executable().unwrap();
            if std::env::var_os(FIXTURE).is_some() {
                let hash = self_cdhash().unwrap();
                let text = static_requirement_text(&hash).unwrap();
                let (_string, requirement) = static_requirement(&text).unwrap();
                let code = static_code(&executable).unwrap();
                // SAFETY: Both owned references remain live throughout the check.
                let result = unsafe {
                    SecStaticCodeCheckValidity(code.0, STRICT_NESTED_VALIDATION, requirement.0)
                };
                assert_eq!(result, 0);
                let other = static_code(std::path::Path::new("/usr/bin/true")).unwrap();
                // SAFETY: The different static image and requirement are owned and live.
                let result = unsafe {
                    SecStaticCodeCheckValidity(other.0, STRICT_NESTED_VALIDATION, requirement.0)
                };
                assert_ne!(result, 0);
                let different = if hash.starts_with('0') { "1" } else { "0" };
                let wrong_hash = format!("{different}{}", &hash[1..]);
                let (_string, wrong) =
                    static_requirement(&static_requirement_text(&wrong_hash).unwrap()).unwrap();
                // SAFETY: Both references remain owned through this negative check.
                let result = unsafe {
                    SecStaticCodeCheckValidity(code.0, STRICT_NESTED_VALIDATION, wrong.0)
                };
                assert_ne!(result, 0);
                // This fixture is deliberately ad-hoc, never a production helper.
                assert!(validate_self_runtime().is_err());
                assert!(validate_running_helper(&executable).is_err());
                assert!(self_signing_bytes::<20>(u32::MAX).is_err());
                return;
            }
            assert_ne!(
                rustix::process::geteuid().as_raw(),
                0,
                "Never run fixtures as root"
            );
            let directory =
                tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
            let fixture = directory.path().join("signed-identity-fixture");
            std::fs::copy(executable, &fixture).unwrap();
            let signed = Command::new("/usr/bin/codesign")
                .args(["--force", "--sign", "-", "--timestamp=none"])
                .arg(&fixture)
                .output()
                .unwrap();
            assert!(
                signed.status.success(),
                "{}",
                String::from_utf8_lossy(&signed.stderr)
            );
            let output = Command::new(fixture)
                .args([
                    "--exact",
                    "identity::code::tests::kernel_cdhash_matches_signed_image_and_rejects_substitution",
                    "--nocapture",
                ])
                .env(FIXTURE, "1")
                .output()
                .unwrap();
            assert!(
                output.status.success(),
                "{}{}",
                String::from_utf8_lossy(&output.stdout),
                String::from_utf8_lossy(&output.stderr)
            );
        }

        /// Owned references release one retain on both successful and failing paths.
        #[test]
        fn owned_cf_references_are_released_on_success_and_error() {
            let bytes = [42u8; 64];
            // SAFETY: CFData copies the live buffer and returns an owned object.
            let data = Owned::<Data>::new(unsafe {
                CFDataCreate(ptr::null(), bytes.as_ptr(), bytes.len() as isize)
            })
            .unwrap();
            // SAFETY: data keeps the CF object alive for all retain-count queries.
            let original = unsafe { CFGetRetainCount(data.0) };
            for fail in [false, true] {
                let result = (|| -> Result<()> {
                    // SAFETY: data is live; CFRetain returns a new owned reference.
                    let retained = Owned::<Data>::new(unsafe { CFRetain(data.0) })?;
                    // SAFETY: both owned references keep the object alive.
                    assert_eq!(unsafe { CFGetRetainCount(retained.0) }, original + 1);
                    if fail {
                        return Err(Error::Denied);
                    }
                    Ok(())
                })();
                assert_eq!(result.is_err(), fail);
                // SAFETY: data remains owned after the inner reference is dropped.
                assert_eq!(unsafe { CFGetRetainCount(data.0) }, original);
            }
        }

        /// Invalid native requirements fail closed and valid ones remain usable.
        #[test]
        fn native_requirement_creation_rejects_invalid_input() {
            assert!(runtime_requirement(&CString::new("not a requirement").unwrap()).is_err());
            assert!(runtime_requirement(&CString::new("anchor apple").unwrap()).is_ok());
        }

        /// Null Core Foundation handles cannot become owned references.
        #[test]
        fn null_core_foundation_handles_are_rejected() {
            assert!(Owned::<Dictionary>::new(ptr::null()).is_err());
        }

        /// Live ad-hoc signing status is not confused with static signature flags.
        #[test]
        fn native_ad_hoc_process_status_is_distinct_from_static_signature_flags() {
            assert_ne!(
                rustix::process::geteuid().as_raw(),
                0,
                "Never run fixtures as root"
            );
            let directory =
                tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
            let source = directory.path().join("client.c");
            std::fs::write(
                &source,
                r#"
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#include <string.h>
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    alarm(10);
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    struct sockaddr_un address = {0};
    address.sun_family = AF_UNIX;
    if (strlen(argv[1]) >= sizeof(address.sun_path)) return 3;
    strcpy(address.sun_path, argv[1]);
    if (connect(fd, (struct sockaddr *)&address, sizeof(address))) return 4;
    char byte;
    int result = read(fd, &byte, 1) == 1 ? 0 : 5;
    close(fd);
    return result;
}
"#,
            )
            .unwrap();
            let entitlements = directory.path().join("entitlements.plist");
            std::fs::write(
                &entitlements,
                r#"<?xml version="1.0"?><plist version="1.0"><dict>
<key>com.apple.security.cs.disable-library-validation</key><true/>
</dict></plist>"#,
            )
            .unwrap();
            let endpoint = format!("target/sg-peer-{}.sock", std::process::id());
            let listener = UnixListener::bind(&endpoint).unwrap();
            listener.set_nonblocking(true).unwrap();
            let identity = std::env::var("SWIFTGUARD_TEST_SIGNING_IDENTITY")
                .unwrap_or_else(|_| "-".to_owned());
            for (index, options, accepted) in [
                (0, "runtime,hard,kill", true),
                (1, "hard,kill", false),
                (2, "kill", false),
            ] {
                let binary = directory.path().join(format!("client-{index}"));
                assert!(
                    Command::new("/usr/bin/cc")
                        .arg(&source)
                        .arg("-o")
                        .arg(&binary)
                        .output()
                        .unwrap()
                        .status
                        .success()
                );
                assert!(
                    Command::new("/usr/bin/codesign")
                        .args([
                            "--force",
                            "--sign",
                            &identity,
                            "--timestamp=none",
                            "--options",
                            options
                        ])
                        .arg("--entitlements")
                        .arg(&entitlements)
                        .arg(&binary)
                        .output()
                        .unwrap()
                        .status
                        .success()
                );
                let mut child = Command::new(&binary).arg(&endpoint).spawn().unwrap();
                let deadline = Instant::now() + Duration::from_secs(5);
                let mut stream = loop {
                    match listener.accept() {
                        Ok((stream, _)) => break stream,
                        Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                            assert!(child.try_wait().unwrap().is_none(), "Fixture exited");
                            if Instant::now() >= deadline {
                                child.kill().unwrap();
                                child.wait().unwrap();
                                panic!("Native fixture connection timed out");
                            }
                            std::thread::sleep(Duration::from_millis(5));
                        }
                        Err(error) => panic!("Fixture accept failed: {error}"),
                    }
                };
                let credentials = crate::identity::peer(&stream).unwrap();
                let token = credentials.token;
                let signature = Command::new("/usr/bin/codesign")
                    .arg("-dvvv")
                    .arg(&binary)
                    .output()
                    .unwrap();
                assert!(signature.status.success());
                let signature = String::from_utf8(signature.stderr).unwrap();
                let hash = signature
                    .lines()
                    .find_map(|line| line.strip_prefix("CDHash="))
                    .unwrap();
                let admission_stop = std::sync::atomic::AtomicBool::new(false);
                let admission_verification = crate::filesystem::Verification {
                    deadline: Instant::now() + crate::filesystem::VERIFICATION_BUDGET,
                    stop: &admission_stop,
                };
                assert_eq!(
                    validate_connection(token, hash, &binary, &admission_verification).is_ok(),
                    accepted,
                    "{options}"
                );
                assert!(
                    validate_connection(token, &"0".repeat(40), &binary, &admission_verification)
                        .is_err()
                );
                assert!(
                    validate_connection(
                        token,
                        hash,
                        std::path::Path::new("/nonexistent/swiftGuard.app"),
                        &admission_verification
                    )
                    .is_err()
                );
                let expired = crate::filesystem::Verification {
                    deadline: Instant::now(),
                    stop: &admission_stop,
                };
                assert_eq!(
                    validate_connection(token, hash, &binary, &expired)
                        .unwrap_err()
                        .phase(),
                    Some("verification_deadline")
                );
                if accepted {
                    // Live admission must never carry disk trust into LOGIN or later requests.
                    for _ in 0..2 {
                        assert!(validate(token, hash, &binary, &admission_verification).is_err());
                    }
                }
                let policy = crate::policy::Policy {
                    version: 1,
                    uid: credentials.uid,
                    gid: credentials.gid,
                    identity: crate::policy::Identity::DevelopmentUser {
                        acknowledge_same_user_trust: true,
                    },
                    allow_shutdown: false,
                    allow_hibernate: false,
                    allow_exit: false,
                    filesystem_roots: vec![],
                    max_bytes: 1024,
                    max_entries: 10,
                    action_timeout_seconds: 5,
                };
                assert!(crate::identity::authorize(&stream, &policy).is_ok());
                let stopped_authorization = std::sync::atomic::AtomicBool::new(true);
                assert_eq!(
                    crate::identity::authorize_with_stop(&stream, &policy, &stopped_authorization)
                        .err()
                        .unwrap()
                        .phase(),
                    Some("verification_stopped")
                );
                let mut wrong_uid = policy.clone();
                wrong_uid.uid += 1;
                assert_eq!(
                    crate::identity::authorize(&stream, &wrong_uid)
                        .err()
                        .unwrap()
                        .phase(),
                    Some("peer_uid_gid")
                );
                let mut wrong_gid = policy.clone();
                wrong_gid.gid += 1;
                assert_eq!(
                    crate::identity::authorize(&stream, &wrong_gid)
                        .err()
                        .unwrap()
                        .phase(),
                    Some("peer_uid_gid")
                );
                let mut unacknowledged = policy.clone();
                unacknowledged.identity = crate::policy::Identity::DevelopmentUser {
                    acknowledge_same_user_trust: false,
                };
                assert!(crate::identity::authorize(&stream, &unacknowledged).is_err());
                let pinned = crate::policy::Policy {
                    identity: crate::policy::Identity::PinnedCode {
                        cdhash: "a".repeat(40),
                        app_bundle: std::path::PathBuf::from("/nonexistent/swiftGuard.app"),
                    },
                    ..policy
                };
                let stop = std::sync::atomic::AtomicBool::new(true);
                assert_eq!(
                    crate::identity::authorize_with_stop(&stream, &pinned, &stop)
                        .err()
                        .unwrap()
                        .phase(),
                    Some("verification_stopped")
                );
                assert_eq!(
                    crate::identity::admit_connection(&stream, &pinned, &stop)
                        .err()
                        .unwrap()
                        .phase(),
                    Some("verification_stopped")
                );
                assert_eq!(
                    crate::identity::admit_connection(&stream, &wrong_uid, &admission_stop)
                        .err()
                        .unwrap()
                        .phase(),
                    Some("peer_uid_gid")
                );
                assert_eq!(
                    crate::identity::admit_connection(&stream, &wrong_gid, &admission_stop)
                        .err()
                        .unwrap()
                        .phase(),
                    Some("peer_uid_gid")
                );
                assert!(
                    crate::identity::admit_connection(&stream, &unacknowledged, &admission_stop)
                        .is_err()
                );
                let result = validate_runtime(token);
                let validation_stop = std::sync::atomic::AtomicBool::new(false);
                let verification = crate::filesystem::Verification {
                    deadline: Instant::now() + Duration::from_secs(3),
                    stop: &validation_stop,
                };
                let error = validate(
                    token,
                    &"a".repeat(40),
                    std::path::Path::new("/nonexistent/swiftGuard.app"),
                    &verification,
                )
                .err()
                .unwrap();
                assert_eq!(
                    error.phase(),
                    Some(if accepted {
                        "peer_installation_path"
                    } else {
                        "peer_runtime_flags"
                    })
                );
                let stopped = std::sync::atomic::AtomicBool::new(true);
                let stopped_verification = crate::filesystem::Verification {
                    deadline: Instant::now() + Duration::from_secs(3),
                    stop: &stopped,
                };
                assert!(
                    validate(
                        token,
                        &"a".repeat(40),
                        std::path::Path::new("/nonexistent/swiftGuard.app"),
                        &stopped_verification,
                    )
                    .is_err()
                );
                assert_eq!(
                    validate_connection(token, hash, &binary, &stopped_verification)
                        .unwrap_err()
                        .phase(),
                    Some("verification_stopped")
                );
                stream.write_all(&[0]).unwrap();
                assert!(child.wait().unwrap().success());
                assert_eq!(result.is_ok(), accepted, "{options}: {result:?}");
                if !accepted {
                    assert_eq!(result.unwrap_err().phase(), Some("peer_runtime_flags"));
                }
            }
            drop(listener);
            std::fs::remove_file(endpoint).unwrap();

            assert_eq!(Profile::CertificateApp.required_flags() & 0x2, 0);
            assert_eq!(Profile::CertificateApp.forbidden_flags() & 0x2, 0x2);
            assert_eq!(Profile::CertificateApp.required_runtime_flags() & 0x2, 0);
            assert_eq!(Profile::CertificateApp.required_runtime_flags() & 0x1, 0x1);
        }

        /// Measure the installed app read-only, without contacting or changing its helper.
        #[test]
        #[ignore = "explicit installed-app diagnostic; runs native static checks under load"]
        fn installed_app_static_signature_timings() {
            assert_ne!(rustix::process::geteuid().as_raw(), 0, "Never run as root");
            let identity = crate::trust::Trust::load().unwrap().identity();
            let crate::policy::Identity::PinnedCode { cdhash, app_bundle } = identity else {
                panic!("Production trust must pin the app");
            };
            for concurrency in [1, 3] {
                for round in 1..=3 {
                    let barrier = std::sync::Barrier::new(concurrency);
                    std::thread::scope(|scope| {
                        let handles: Vec<_> = (0..concurrency)
                            .map(|_| {
                                scope.spawn(|| {
                                    barrier.wait();
                                    let timings = Timings::new("static_diagnostic");
                                    let stop = std::sync::atomic::AtomicBool::new(false);
                                    let verification = crate::filesystem::Verification {
                                        deadline: Instant::now()
                                            + crate::filesystem::VERIFICATION_BUDGET,
                                        stop: &stop,
                                    };
                                    let result = (|| {
                                        timings.measure(IdentityPhase::Installation, || {
                                            crate::filesystem::immutable_installation_checked(
                                                &app_bundle,
                                                &verification,
                                            )
                                        })?;
                                        let code = timings
                                            .measure(IdentityPhase::StaticCode, || {
                                                static_code(&app_bundle)
                                            })?;
                                        let (_text, requirement) =
                                            static_requirement(&static_requirement_text(&cdhash)?)?;
                                        timings.measure(IdentityPhase::StaticSignature, || {
                                            validate_peer_static_code(
                                                &code,
                                                &requirement,
                                                &verification,
                                                &timings,
                                            )
                                        })
                                    })();
                                    println!(
                                        "concurrency={concurrency} round={round} {}",
                                        timings.message(&result)
                                    );
                                    result
                                })
                            })
                            .collect();
                        for handle in handles {
                            handle.join().unwrap().unwrap();
                        }
                    });
                }
            }
        }

        /// The approved application profile does not relax helper requirements.
        #[test]
        fn approved_certificate_app_profile_is_narrow_and_never_weakens_helper() {
            assert_ne!(
                rustix::process::geteuid().as_raw(),
                0,
                "Never sign fixtures as root"
            );
            let directory =
                tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
            let binary = directory.path().join("client");
            let entitlements = directory.path().join("entitlements.plist");
            let lv = "<key>com.apple.security.cs.disable-library-validation</key>";
            let valid = format!("{lv}<true/>");
            let mut cases = vec![
                ("runtime,hard,kill", valid.clone(), true),
                ("runtime,hard,kill,restrict", valid.clone(), true),
                ("runtime,hard,kill,library", valid.clone(), false),
                ("runtime,kill", valid.clone(), false),
                ("runtime,hard", valid.clone(), false),
                ("hard,kill", valid.clone(), false),
                ("runtime,hard,kill", String::new(), false),
                ("runtime,hard,kill", format!("{lv}<false/>"), false),
                (
                    "runtime,hard,kill",
                    format!("{lv}<string>true</string>"),
                    false,
                ),
            ];
            for key in [
                "com.apple.security.cs.allow-jit",
                "com.apple.security.cs.allow-unsigned-executable-memory",
                "com.apple.security.cs.allow-dyld-environment-variables",
                "com.apple.security.cs.disable-executable-page-protection",
                "com.apple.security.cs.debugger",
                "com.apple.security.get-task-allow",
                "get-task-allow",
            ] {
                cases.push((
                    "runtime,hard,kill",
                    format!("{valid}<key>{key}</key><true/>"),
                    false,
                ));
            }
            let identity = std::env::var("SWIFTGUARD_TEST_SIGNING_IDENTITY")
                .unwrap_or_else(|_| "-".to_owned());
            for (options, values, accepted) in cases {
                let result = Command::new("/usr/bin/lipo")
                    .args([
                        "/usr/bin/true",
                        "-thin",
                        if cfg!(target_arch = "aarch64") {
                            "arm64e"
                        } else {
                            "x86_64"
                        },
                        "-output",
                    ])
                    .arg(&binary)
                    .output()
                    .unwrap();
                assert!(result.status.success());
                std::fs::write(&entitlements, format!(
                    "<?xml version=\"1.0\"?><plist version=\"1.0\"><dict>{values}</dict></plist>"
                )).unwrap();
                let result = Command::new("/usr/bin/codesign")
                    .args([
                        "--force",
                        "--sign",
                        &identity,
                        "--timestamp=none",
                        "--options",
                        options,
                        "--entitlements",
                    ])
                    .arg(&entitlements)
                    .arg(&binary)
                    .output()
                    .unwrap();
                assert!(result.status.success());
                let output = Command::new("/usr/bin/codesign")
                    .arg("-dvvv")
                    .arg(&binary)
                    .output()
                    .unwrap();
                let text = String::from_utf8(output.stderr).unwrap();
                let hash = text
                    .lines()
                    .find_map(|line| line.strip_prefix("CDHash="))
                    .unwrap();
                assert_eq!(
                    validate_static(&binary, hash, Profile::CertificateApp).is_ok(),
                    accepted && identity != "-",
                    "{options} {values}",
                );
                assert!(validate_static(&binary, hash, Profile::Helper).is_err());
            }
        }

        /// Static code requires the exact pin and every required hardened flag.
        #[test]
        fn static_pins_require_exact_hash_and_all_hardened_flags() {
            assert_ne!(
                rustix::process::geteuid().as_raw(),
                0,
                "Never sign fixtures as root"
            );
            let directory =
                tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
            let binary = directory.path().join("client");
            let identity = std::env::var("SWIFTGUARD_TEST_SIGNING_IDENTITY")
                .unwrap_or_else(|_| "-".to_owned());
            for (options, accepted) in [
                ("runtime,hard,kill,restrict,library", true),
                ("runtime", false),
                ("hard,kill,restrict,library", false),
            ] {
                let result = Command::new("/usr/bin/lipo")
                    .args([
                        "/usr/bin/true",
                        "-thin",
                        if cfg!(target_arch = "aarch64") {
                            "arm64e"
                        } else {
                            "x86_64"
                        },
                        "-output",
                    ])
                    .arg(&binary)
                    .output()
                    .unwrap();
                assert!(result.status.success());
                let result = Command::new("/usr/bin/codesign")
                    .args([
                        "--force",
                        "--sign",
                        &identity,
                        "--timestamp=none",
                        "--options",
                        options,
                    ])
                    .arg(&binary)
                    .output()
                    .unwrap();
                assert!(result.status.success());
                let output = Command::new("/usr/bin/codesign")
                    .arg("-dvvv")
                    .arg(&binary)
                    .output()
                    .unwrap();
                let text = String::from_utf8(output.stderr).unwrap();
                let hash = text
                    .lines()
                    .find_map(|line| line.strip_prefix("CDHash="))
                    .unwrap_or_else(|| panic!("Missing CDHash in codesign output: {text}"));
                assert_eq!(
                    validate_static(&binary, hash, Profile::Helper).is_ok(),
                    accepted && identity != "-",
                    "{options}"
                );
                assert!(validate_static(&binary, &"0".repeat(40), Profile::Helper).is_err());
                assert!(validate_static(&binary, "invalid", Profile::Helper).is_err());
            }
        }

        /// Production rejects signatures with runtime-weakening entitlements.
        #[test]
        fn signed_entitlements_cannot_weaken_production_runtime() {
            /// Create a static Security code reference for a signed fixture binary.
            fn static_code(binary: &std::path::Path) -> Owned<StaticCode> {
                let bytes = binary.as_os_str().as_bytes();
                // SAFETY: The filesystem bytes are live and the Create result is RAII-owned.
                let url = Owned::<Url>::new(unsafe {
                    CFURLCreateFromFileSystemRepresentation(
                        ptr::null(),
                        bytes.as_ptr(),
                        bytes.len() as isize,
                        false,
                    )
                })
                .unwrap();
                let mut raw = ptr::null();
                // SAFETY: The URL is live and raw is a correctly sized output pointer.
                let result = unsafe { SecStaticCodeCreateWithPath(url.0, 0, &mut raw) };
                assert_eq!(result, 0);
                Owned::<StaticCode>::new(raw).unwrap()
            }

            let uid = rustix::process::geteuid().as_raw();
            assert_ne!(uid, 0, "Never sign test fixtures as root");
            let directory =
                tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
            let binary = directory.path().join("client");
            let entitlements = directory.path().join("entitlements.plist");
            for (key, value, accepted) in [
                (
                    "com.apple.security.cs.disable-library-validation",
                    "<false/>",
                    true,
                ),
                (
                    "com.apple.security.cs.disable-library-validation",
                    "<true/>",
                    false,
                ),
                ("com.apple.security.cs.allow-jit", "<true/>", false),
                (
                    "com.apple.security.cs.allow-dyld-environment-variables",
                    "<true/>",
                    false,
                ),
                (
                    "com.apple.security.get-task-allow",
                    "<string>false</string>",
                    false,
                ),
            ] {
                std::fs::copy("/usr/bin/true", &binary).unwrap();
                std::fs::write(&entitlements, format!(
                    "<?xml version=\"1.0\"?><plist version=\"1.0\"><dict><key>{key}</key>{value}</dict></plist>"
                )).unwrap();
                let result = Command::new("/usr/bin/codesign")
                    .args([
                        "--force",
                        "--sign",
                        "-",
                        "--options",
                        "runtime,hard,kill,restrict,library",
                        "--entitlements",
                    ])
                    .arg(&entitlements)
                    .arg(&binary)
                    .output()
                    .unwrap();
                assert!(
                    result.status.success(),
                    "{}",
                    String::from_utf8_lossy(&result.stderr)
                );
                let code = static_code(&binary);
                assert_eq!(
                    hardened_entitlements(
                        &signing_information(&code).unwrap(),
                        None,
                        Profile::Helper
                    )
                    .is_ok(),
                    accepted,
                    "{key}"
                );
            }

            std::fs::copy("/usr/bin/true", &binary).unwrap();
            let result = Command::new("/usr/bin/codesign")
                .args([
                    "--force",
                    "--sign",
                    "-",
                    "--options",
                    "runtime,hard,kill,restrict,library",
                ])
                .arg(&binary)
                .output()
                .unwrap();
            assert!(
                result.status.success(),
                "{}",
                String::from_utf8_lossy(&result.stderr)
            );
            let code = static_code(&binary);
            let information = signing_information(&code).unwrap();
            assert!(hardened_entitlements(&information, None, Profile::Helper).is_ok());
            assert!(hardened_entitlements(&information, None, Profile::CertificateApp).is_err());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Missing app bundles cannot pass installation identity validation.
    #[test]
    fn installation_validation_rejects_missing_bundles() {
        let directory =
            tempfile::tempdir_in(concat!(env!("CARGO_MANIFEST_DIR"), "/target")).unwrap();
        let missing = directory.path().join("missing.app");
        assert!(validate_installation(&missing, &"a".repeat(40)).is_err());
        assert!(validate_helper_installation(&missing, &"a".repeat(40)).is_err());
    }
}
