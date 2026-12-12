# swiftGuard helper (Rust)

The Rust helper authorizes and dispatches swiftGuard's bounded filesystem and
power operations as a separate macOS launchd service. The daemon runs without
a Python runtime or sudoers exception and authenticates requests without a
shared Keychain secret. Production uses locally pinned signatures rather than
Developer ID or notarization. The sibling PySide6 application connects to an
already installed service; it never installs it or changes its safety rules
automatically.

The helper is [GPL-3.0-only](../../LICENSE). Its development service trusts
same-user processes; production requires a matched, administrator-approved app
and helper. Neither mode guarantees physical erasure or continuous protection.

## Start here

- For a complete app/helper installation, use the [PKG guide](../../INSTALL.md).
- To build and test as an ordinary user, see [Build and safe checks](#build-and-safe-checks).
- To install a development service, read [Deployment and service state](#deployment-and-service-state).
- Before changing authorization or filesystem behavior, read the
  [trust boundary](#trust-boundary-and-supported-modes) and
  [whitepaper](../../WHITEPAPER.md).

Building and isolated tests do not install a daemon. Deployment commands do;
they require explicit administrator approval. Never run Cargo or tests as root.

## Release metadata and app integration

Cargo's build script renders `deployment/Info.plist` into its output directory
and embeds it in the Mach-O `__TEXT,__info_plist` section before signing.
`CFBundleShortVersionString` and `CFBundleVersion` come from the sibling app's
`release-metadata.json`, as does the inert `--version` output. The sibling app
checkout is required to build; missing or invalid metadata aborts compilation.
The release builder allocates that metadata before compiling the helper, so
app and helper share the same version and build on both architectures. Cargo
tracks metadata changes and rebuilds the embedded plist when they change.
The release allocator also synchronizes version/build/date headers in the
helper's Python client, installer scripts and tests. Existing-metadata builds
verify these headers without allocating a new identity.
The Cargo package version describes the Rust crate, not the app release.
`LOGIN`, `STATUS` and `VERSION` report the shared release `version` and `build`,
not the Cargo package version. The app rejects live connections whose LOGIN
release fields differ from its own, in addition to the binary pins.
Protocol versions and sequence numbers require exact integers, not booleans.
Python's `bool` is an `int` subclass, so replacing these exact type checks
with `isinstance(value, int)` would weaken validation.
For health polling, connection reuse and authorization details, see the
[helper integration reference](../../docs/reference/HELPER-REFERENCE.md#incident-ownership-and-helper-integration).
Its `LSMinimumSystemVersion` and native executable deployment target are
both `14.0`, matching the app's declared minimum and installer eligibility.
The helper-local `.cargo/config.toml` sets `MACOSX_DEPLOYMENT_TARGET=14.0`
for normal Cargo builds on either architecture. This does not rebuild or
lower the app's precompiled Python/Qt dependencies; the helper target alone
does not establish full app compatibility on macOS 14.

The executable and display name are `swiftGuardhelper` (lowercase `h`), installed at
`/Library/PrivilegedHelperTools/swiftGuardhelper`. Its identifier and launchd
label are `dev.lennolium.swiftguardhelper`. Build artifact and Cargo crate names
remain `swiftguardhelper`. Signed metadata changes alter the helper CDHash.
Filesystem workers are launched from this fixed installed path after checking
its root-owned, non-writable installation chain; the running executable's
discovered path is not used as the worker launch authority.
`NSHumanReadableCopyright` identifies Lennart Haack and the GNU GPLv3 license.
It supplements the license text; an embedded plist does not guarantee that
Finder displays every field for a standalone executable.

The extensionless filename keeps the full helper name visible in macOS privacy
settings. Install matching app and helper releases rather than renaming a live
binary. Full Disk Access may require manual approval; installers do not reset
TCC or automatically grant access. The displayed name does not prove access;
the real access probe is authoritative for its limited test scope.

### Request timing and privacy probes

For `LOGIN`, `STATUS` and `PRIVACY_ACCESS`, `request_timing` events separate
signature-envelope validation, native client-identity checks and dispatch.
They use monotonic milliseconds and contain only command/phase names,
durations and success flags, never paths, keys or request contents. The
signature phase includes decoding/schema validation; dispatch includes
snapshot and worker work where applicable. These events go to the helper's
system log at DEBUG priority, not stderr or the app log. Client-side signing
and round-trip timings are logged by the app.
The helper emits one aggregated `identity_timing` record per pinned-code
check, with a process-local check number, `stage=connection` or `stage=request`,
total elapsed time, success/failure and the fixed failure phase. Concurrent-check
counts at start/end are snapshots, not a measured peak or a queue length.
`immutable_installation_ms` measures path/tree checks; `code_signatures_ms`
includes `dynamic_signature_ms`, `static_code_ms` (copying the native static
code handle) and `static_signature_ms`. The last includes `static_metadata_ms`
(flags/entitlements from one signing-information snapshot) and
`static_validation_ms` (strict nested validation). These nested times overlap;
do not sum them. `na` means not run, not a zero-duration successful check.
`static_status` is Apple's numeric result, or `na` before that call returns.
There are no paths, hashes or request data. Success uses DEBUG; failures retain
their timing at NOTICE priority without needing a live DEBUG stream.
The app may retain a dedicated privacy-only connection for ten seconds after
login and at most 16 probes, with closure after ten idle seconds. Every probe
still traverses the existing signed-request and native client-identity checks;
access results are not cached. Failed exchanges are not automatically replayed.
No server authentication, replay or filesystem checks are removed.

## Trust boundary and supported modes

Default helper builds exclude the development service entirely.
The production builder explicitly uses `--no-default-features`; only an
explicit build enables the Cargo feature `development-service`.
Neither a runtime argument nor an environment variable can enable that service
in the production artifact.

The explicit, development-only `--serve-development`
root daemon trusts **every process of the active console user's UID/GID**,
not a particular app or script. That user can request the daemon's enabled
filesystem operations. No client-supplied UID/GID, environment variable, policy
file, command-line argument, or GUI arming control selects or narrows this trust.
The daemon snapshots the current user at startup and does not follow fast-user
switching; restart it after changing the active console session.

At startup the helper obtains the active identity with
`SCDynamicStoreCopyConsoleUser`, rejects missing/root/system-range identities,
and cross-checks the UID, primary GID, and home against both `getpwuid_r` and
the OpenDirectory **LocalNodes** user record. The passwd/LocalNodes home must be
a real, local directory directly under `/Users`, owned by that UID; a
network/nonlocal account or nonstandard home fails closed. It does not trust
`$HOME`, `USER`, or `LOGNAME`.
Each directory attribute must be a single, runtime-type-checked Core Foundation
string fitting the 4,096-byte UTF-8 buffer including its terminator; malformed
native values are rejected before conversion.

The runtime scope is that verified home plus genuine local mounted volumes
directly under `/Volumes`. A candidate volume must be a real directory/mount
(not a symlink or an ordinary directory on the `/Volumes` filesystem), have a
local filesystem, and not share a device with `/`, the macOS Data volume, or
known Preboot/Update/VM/iSCPreboot volumes. This excludes the common
`/Volumes/Macintosh HD` root-volume alias and similar system-volume aliases.
Only descendants of those roots may be selected; the home and volume roots
themselves are not targets. `/System`, `/Library`, `/Applications`, `/private`,
`/usr`, `/bin`, `/sbin`, and `/dev` are denied. Within an allowed root, entries
named `System`, `Library`, `Applications`, `private`, `usr`, `bin`, `sbin`, or
`dev` are protected case-insensitively at every depth, and `.app` bundles are
protected anywhere in scope. Recursive preflight applies these exclusions to
every entry. Selecting
a parent that contains a protected descendant fails preflight (or, for the
service's per-target best-effort operation, reports that target incomplete);
the protected descendant is never silently treated as successfully shredded.
This is a local-mount/device check, not an IOKit test of physically external
hardware; another local data volume mounted directly under `/Volumes` can
qualify unless it shares a known system-volume device. Startup requires a
valid initial snapshot with at most 32 eligible volume roots; if more exist,
the helper fails to start. The roots are then discovered afresh for each
filesystem request, and a request likewise fails closed rather than receiving
a partial scope if more than 32 mounts qualify. Mount discovery uses exact
`fstatfs` mount-point, local-filesystem, device and filesystem-identity checks,
and the discovered identity is bound to the worker snapshot and verified
against opened descriptors. Unmount/remount or alias substitutions therefore
do not inherit an old pathname grant. A newly mounted eligible volume can be
used without restarting the helper. The verified console-user identity and
home remain fixed at daemon startup; restart is required after logout,
fast-user switching or another console-user change.

The helper fixes filesystem limits at 1 GiB aggregate logical bytes, 120 seconds,
32 selected top-level paths, 256 total entries, and the existing depth limit of
64. Shutdown and hibernate capabilities remain enabled in the fixed
development profile; enabling these commands does not mean they are exercised
by build or test workflows. The socket
and persistent journal locations remain root-controlled and unchanged; the
socket is mode `0600`, chowned to the snapshotted console UID/GID, and each
connection is checked against kernel peer credentials. The app must still verify
that the server and socket ancestors are root-controlled.

`--serve` instead requires the fixed, administrator-approved production trust
configuration and exact immutable signed app installation described below.
It never falls back to same-user trust. Both modes derive the same fixed console
identity, filesystem scope and action ceilings; production additionally disables
client-authorized `EXIT`. No external file may widen action permissions or limits.
App and helper static profiles now reject `CS_ADHOC`. Certificate signing
does not replace any kernel-bound identity or immutable-installation check.
The live process must still be valid, hardened and not debugged, and the exact
administrator-approved CDHash, static certificate flags, entitlements and immutable
installation remain mandatory. Connection failures log fixed diagnostic phases
for peer credentials, runtime/static code validation and request signing or
enrollment without exposing keys, signatures or request contents.
`--test-server` is a separate, unprivileged simulation-only entry point: its
private policy input is not loaded by either real service mode and it never
executes actions.

Transport confidentiality/integrity against other UIDs comes from the kernel's
local Unix socket, not custom cryptography. Root compromise, a malicious
administrator, delegation of an authenticated socket, and other processes
inside the explicitly trusted development UID are outside this boundary. There
is no TCP listener or plaintext/key fallback.

### Rust implementation layout

`server.rs` owns service lifecycle, connections and request dispatch;
`session.rs` derives the console-user identity and per-request filesystem scope;
`policy.rs` validates the fixed action policy. `protocol/frame.rs` and
`protocol/wire.rs` implement bounded framing and protocol types. `actions/`
contains worker supervision, deadlines and report validation, while
`filesystem.rs` and `filesystem/quarantine.rs` contain descriptor-relative
checks and quarantine handling.
`identity.rs` validates peer and code identity; `signing.rs` handles request
signatures and per-user key enrollment; `trust.rs` loads fixed production pins.
`holders.rs` validates processes considered for optional app closure, while
`journal.rs` and `logging.rs` provide durable replay protection and sanitized
system-log events.

<a id="commands-and-deliberate-corrections"></a>

## Commands and filesystem behavior

| Command | Behavior |
| --- | --- |
| `LOGIN` | Required first; returns version, execution mode and capabilities. |
| `STATUS` | Service readiness, fixed runtime capabilities and execution mode. |
| `VERSION`, `HELP` | Version and structured command/capability information. |
| `SHUTDOWN` | `/sbin/shutdown -h now`; enabled in the fixed development runtime. |
| `HIBERNATE` | `/usr/bin/pmset sleepnow`; enabled in the fixed development runtime and does **not** promise forced disk-only hibernation. |
| `SHRED` | Bounded per-target preflight, random overwrite and deletion of explicitly permitted user-owned files/trees; optional `force: true` closes verified file-holding user apps. |
| `PERMISSIONS` | Run the same recursive, non-destructive preflight as SHRED, including read/write opens, advisory locks, writable directories and all traversal/resource limits. |
| `PRIVACY_ACCESS` | Open fixed user-home `Library/Safari`, falling back on unavailable results to `Library/Mail` and `Library/Messages`; never enumerate or read contents. Report `accessible`, `denied` or `unavailable` test access. |
| `LOGOUT` | Reply, then close only this connection. |
| `EXIT` | If enabled, stop the daemon; launchd does not restart a successful exit. |

`FILEVAULT` was an unimplemented placeholder and is not supported. There is no
separate `SLEEP` or screen-lock command. No shell is used, no user sessions are
killed, and failed shutdown is not silently replaced with a different action.
`PERMISSIONS` writes no probe files and does not create missing directory trees, truncate an existing
`.sg_perm_test`, grant macOS privacy permissions or guarantee a TCC dialog.

`STATUS` advertises `capabilities.permissions_preemption: true`. New GUI
selections require this capability before sending `PERMISSIONS`; an older
installed binary must be explicitly updated. Alarm actions (`SHRED`, `HIBERNATE`
and `SHUTDOWN`, as well as an authorized `EXIT`) preempt a running read-only
check: its worker is killed and reaped before the reserved action slot is
released to the waiting action. Cleanup waits at most two seconds; failed child
reaping stops the service rather than allowing concurrent operations. New
checks cannot steal the reserved slot, and actual actions never preempt each
other. Interrupted checks receive no success confirmation and are not retried.
The worker returns a bounded, sanitized permission report: file lock failures
are `file_busy`, expired checks are `timeout`, and denied access, filesystem
errors and safety capacity limits retain distinct categories. A missing or
malformed report never confirms access. Preflight remains bounded to the
compiled two-minute filesystem budget, including time spent awaiting macOS
privacy approval during the worker's own opens. The GUI leaves those opens to
the helper and waits with a five-second transport/cleanup margin. Selecting
targets again after failure sends a fresh request; request IDs are never
replayed and no file is deleted by these checks. A macOS privacy dialog is
controlled by macOS and cannot be guaranteed by the helper.
This preflight is a point-in-time assessment,
not a guarantee that later execution can delete a changed target.
The app stores selected paths, not a list of their children. SHRED walks each
selected directory again when it runs, so files and subdirectories added or
changed after selection are included under the same safety and resource limits.
Concurrent changes during SHRED can still leave a target incomplete.

`STATUS` also advertises `privacy_access_probe: true`. Explicit GUI picker
requests use `PRIVACY_ACCESS` while guidance remains open. The GUI waits two
seconds between completed checks and never overlaps requests. This takes no paths
or other client-controlled options, uses the root-derived home snapshot and
a privilege-dropped worker, and has a ten-second parent deadline. It shares
the preemptible check gate, never blocks an alarm for the whole probe budget,
and does not consume a durable journal slot. Unavailable Safari access tries
Mail and then Messages, all under the same fixed home. An OS denial stops
immediately rather than trying to bypass it through another directory.
Missing/unsafe targets or non-permission errors on all candidates produce
`unavailable`; an OS permission denial produces
`denied`. These results concern one test directory only and are not a reliable
Full Disk Access certificate. macOS may present its own privacy prompt.

Preflight establishes its metadata baseline after its own read/write open:
macOS can update `ctime` on that open even without writing file contents.
Identity, owner, hardlink count, size and modification time are checked across
the open; subsequent execution checks still reject changes during an operation.
No metadata snapshot from GUI selection is used to forbid ordinary edits before
a later incident. Every permission request and actual shred starts fresh.

Filesystem operations execute in a separate worker that permanently drops
supplementary groups, GID and UID **before exec**. They never operate as root.
The worker accepts its policy only through an inherited socket whose
kernel-provided peer credentials identify its root parent. A direct invocation,
pipe, or socket created by an ordinary user cannot authorize worker input.
Only paths strictly below the verified home or genuine mounted-volume roots
are accepted; root directories themselves, sensitive system/app paths, `..`, symlinks in any path component,
cross-device recursive traversal, special files, hard-linked files, other owners,
duplicate targets and overlapping selections are rejected. Traversal and writes
use no-follow descriptor-relative operations, with identity checks before removal.
Each requested target is preflighted before overwriting. Invalid/blocked targets
do not prevent attempts on the others; unsafe children inside a selected folder
are skipped and that folder is reported incomplete. The direct Rust `shred`
utility and `PERMISSIONS` retain strict whole-selection preflight. Limits are fixed at 32 requested paths, 256 total entries, depth 64, 1 GiB
aggregate logical bytes, and 120 seconds per filesystem operation.
The 256-entry ceiling bounds open descriptors, rather than silently skipping files.
Permission checks return `size_limit`, `entry_limit`, or `depth_limit` for
these respective filesystem limits. Generic `capacity` remains reserved for
other resource ceilings; the GUI enforces the 32-top-level-target limit.

For files below 100 MiB, three random passes are performed; at/above that size,
one. Writes do not truncate before overwriting and are synchronized before unlink.
After preflight, each selected top-level entry is exclusively renamed into a
random, mode-0700 `.swiftguard-quarantine-*` sibling directory on the same
filesystem. Its identity is checked again before any overwrite; deletion no
longer targets the original selectable name. A new file appearing at that
original name is left alone. On ordinary failure the remaining entry is explicitly
restored with exclusive rename, never replacing new data; recovery failures are
reported as unknown and logged without paths, with a best-effort drop fallback.
Abrupt process termination cannot guarantee recovery. Interrupted/failed restoration
can leave a quarantine directory containing `item`; recovery is manual and must
never blindly delete it or automatically retry shredding. Logs report recovery
categories without target paths. The current GUI surfaces an unknown result,
not a per-path recovery listing.

Regular files are exclusively advisory-locked. Operation-owned guards explicitly
unlock on success and error paths, so descriptors inherited by concurrent child
processes cannot prolong a finished operation's lock until exec or exit. Active
operations still reject lock conflicts immediately; no retries bypass them.
Length and modification/change
timestamps are checked across writes, and the final pass is read back and
SHA-256 compared with the bytes actually written. Detected growth or modification
fails with an unknown/possibly partial result. The permission preflight remains
advisory: it cannot guarantee future access or successful deletion.
**Overwrite is not guaranteed secure erasure on APFS/SSDs, snapshots, clones,
backups or wear-levelled storage.** Concurrent modification can fail or partially
complete an operation; deletion is not transactional. The worker's reduced
credentials limit damage even if a trusted user races its own paths. Root-only
or other-user files are deliberately not supported.
Mode 0700 and advisory locks do **not** isolate files from a malicious process of
the same UID, especially one retaining directory/file descriptors. There is no
portable atomic compare-inode-and-unlink operation. Quarantine removes the
original-name race and catches replacements before overwriting, but cannot
promise adversarial same-UID exclusion or prevent a write after final verification.

### Optional forced app closure

SHRED accepts an optional boolean `force`, default **false**. The GUI exposes it
below the shredding checkbox with a warning that other unsaved documents can be
lost. The incident captures that consent before its countdown, just like paths.
No save prompt is sent to the other app: the worker uses **SIGKILL** on individually
verified PIDs. It never uses process-name matching, process-group killing, a shell,
or root to signal another app. Root is permanently dropped before the worker
enumerates open file references with macOS libproc.

Only processes whose effective, real and saved UID match the snapshotted console user
and whose executable is inside an app bundle are candidates. System-flagged
processes, system executable locations, the GUI client, helper/worker and both
ancestries are excluded. Open references, file device/inode, UID and process
birth time are rechecked before signaling. Failure to establish the protected
process set disables killing for that request, rather than weakening checks.
Both ancestry walks must reach PID 0 or 1 within 64 parent lookups each.
A cycle, a deeper chain or a failed lookup disables process termination only;
normal file preflight and its restrictions still apply.
PID reuse cannot be made atomic with POSIX kill; privilege reduction and UID
checks bound that residual risk. System apps, command-line holders, other users'
processes and protected/unverifiable holders may remain alive.

The entire request shares a 1.5-second scan/kill budget, with at most a
100-millisecond exit poll per signaled process. There is no retry or unbounded
wait. Both forced and ordinary requests use the fixed 120-second parent
execution budget (plus at most one second of reaping); the worker
reserves one second for reporting. The scan/kill budget is part of that same
execution budget, not extra time. Remaining time is divided across requested
targets and file writes so a slow file cannot monopolize the full cooperative
budget. A stuck OS call may still require the parent's timeout kill. App
closure is best effort, not a deletion or sanitization guarantee. Older helper
installations may still apply a 20-second cap to forced requests; updating the
application alone does not replace the installed helper.

Worker stdout carries only bounded `completed_indices` / `failed_indices` arrays
referring to the original request, never file paths. The root parent validates
coverage, bounds and uniqueness. Any failure makes the overall outcome `unknown`,
while retaining confirmed complete targets; abrupt worker death returns unknown
without inventing per-target success. No operation is automatically replayed.
The GUI persistently removes confirmed targets only, preserving failed, uncertain
and newly added selections. Simulations never remove selections or close apps.
Before a following power command, the app allows up to 500 milliseconds for the
GUI to persist these removals. An unresponsive GUI cannot indefinitely delay the
power response; interruption before persistence may leave stale selections.

## Build and safe checks

Requires macOS, Xcode Command Line Tools and Rust 1.88 or newer:

```sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo build --locked --release
python3 -m unittest discover -s tests -p production_install_test.py
```

Keep `Cargo.lock`. The daemon links Apple's Security/CoreFoundation frameworks.
It uses `rustix` for descriptor-relative operations, directory stream ownership,
effective user/group IDs, specific-process signals, nonblocking flags and
advisory locks. Socket readiness polling also uses rustix; it retains the
absolute deadline, millisecond rounding and retry-on-interruption behavior.
Readiness from a hangup or error still leads to the ordinary nonblocking socket
operation rather than being treated as a successful exchange.
The listener waits for connections, termination signals and worker-completion
notifications instead of sleeping every 20 ms while idle. A one-second fallback
checks the stop flag if a wakeup fails; a recently completed worker is rechecked
at 20-ms intervals until its thread can be joined. Completion wakeup failures
are logged and stop the service. Finished workers are still joined and a panic
still fails the service; the eight-connection limit remains unchanged.
Runtime/state creation retains descriptor-relative `mkdirat`
and its existing-entry validation; socket ownership changes retain pathname
`chown` semantics within the root-controlled runtime directory. Journal flushing
uses `sync_all` followed by `rustix::fs::fcntl_fullfsync` (macOS `F_FULLFSYNC`),
not ordinary `fsync` alone. Directory
enumeration consumes a duplicate of the already-open descriptor, not a reopened
path. macOS peer credentials and audit tokens, extended ACLs, account and signing
calls still require native interfaces. Peer checks retain `getpeereid` plus the
kernel audit-token UID cross-check and token-bound runtime signing status. ACL
ownership stays scoped to one native allocation; borrowed entries and permission
sets never outlive it. Allow entries granting any write-like bit remain denied,
including on directories, and verification cancellation/deadlines remain checked
between entries. Mount identity, console-session, local account and system-log
queries also retain native calls: owned Core Foundation results are released,
passwd strings are confined to the lookup buffer, and syslog receives a fixed
format rather than interpreting event text as a format string. For signing:
owned Core Foundation Create/Copy results are released through RAII, while
borrowed values remain tied to their owner. Security framework output references
are documented as valid on success; error paths fail closed without assuming an
undocumented error output is a releasable object. Local account attributes must
convert completely, including their UTF-16 length, so embedded NULs cannot turn
an attribute into a matching prefix. The same no-follow, close-on-exec and
fail-closed checks apply.
Tests must **not** run as root. Power commands are only exercised through the
simulation server; real overwrite/deletion tests use synthetic, private temporary
files as the ordinary user. No test installs a service or modifies Keychain/TCC.

### Soak and fuzz checks

The soak script repeats fresh authenticated rounds (login, STATUS alongside a
burst of concurrent health logins every second round, PERMISSIONS and SHRED of
a private random canary) and reports p50/p95/p99 latencies, failure categories
and server-logged `connection_denied` phases. Against the test server the
largest burst fills all eight sockets, a ninth client must be refused, and the
logged `connection_capacity` count must match these probes. With
`--development` and in the app's self-test, the test holds at most six
sockets, leaving capacity for health and incident connections. Those slots
are not reserved and may be occupied by other connections. It never sends
power commands.
The app's self-test replaces one burst login with a separate action-style
login and fresh STATUS. This read-only readiness probe does not exercise an
incident or action, or establish priority over concurrent work.
From `src/swiftguard`, after `cargo build`:

```sh
.venv-python315/bin/python -m scripts.helper_soak --rounds 200 --seed 1
# Installed development helper; canaries are really shredded:
.venv-python315/bin/python -m scripts.helper_soak --development
```

The default mode starts an unprivileged `--test-server` restricted to a new
hidden home directory. The production helper accepts only the signed app, so
use the app's Option-click **Check** self-test for installed releases.

Fuzz targets check parsers, not concurrency; the socket limit is covered by
the soak script and the `server.rs` capacity test.

`fuzz/` holds `cargo-fuzz` targets for frame parsing, request decoding, the
signed-request envelope and the privileged worker's input/report decoding.
The hooks compile only under `cfg(fuzzing)`. Stable Rust needs `-s none`
(no sanitizer):

```sh
cargo install cargo-fuzz --locked
cd fuzz
cargo fuzz run -s none -O frame -- -max_total_time=60 -max_len=70000
# Other targets: request, signed_request, worker_input, worker_report
```

`Done N runs` without a crash is a pass; a crash stops the run and saves the
input under `fuzz/artifacts/`. The production build and CI run a 200-round
soak when tests are enabled. CI fuzzes each target for 60 seconds on
code-changing pull requests, manual runs and weekly scheduled runs. See the
[development reference](../../docs/reference/DEVELOPMENT-REFERENCE.md#helper-soak-fuzz-and-self-test)
for options and result interpretation.

### Test coverage

Install the coverage runner once (development tooling only):

```sh
cargo install cargo-llvm-cov --locked
# rustup toolchains also need:
rustup component add llvm-tools-preview
```

For Homebrew Rust, use Homebrew LLVM of the same major version as the LLVM
listed by `rustc -vV` (`brew install llvm` if missing). The script detects
Homebrew LLVM when neither tool override is set. Apple's Xcode LLVM tools
may not match Rust's profile format. Custom installations can explicitly set
both `LLVM_COV` and `LLVM_PROFDATA` to their compatible executables.

Run from this directory, without sudo:

```sh
sh scripts/coverage.sh
# Production builder uses the release profile:
sh scripts/coverage.sh --release
# An Intel-only build can add --target x86_64-apple-darwin.
open ../../build/coverage/rust/html/index.html
```

This clears workspace compilation artifacts that can contaminate coverage,
then instruments and runs all Rust test targets once with fresh profiles.
By default coverage uses a separate `target/coverage-isolated/` Cargo target
directory, so older ordinary build artifacts do not affect the results.
An explicitly supplied `CARGO_TARGET_DIR` remains in effect.
The script generates a per-source-file console summary and these reports:

| Report | Location |
| --- | --- |
| Annotated HTML, including unexecuted lines | `../../build/coverage/rust/html/index.html` |
| LLVM JSON with counts and percentages | `../../build/coverage/rust/coverage.json` |
| LCOV for IDE/CI integrations | `../../build/coverage/rust/lcov.info` |
| Console summary | `../../build/coverage/rust/summary.txt` |

Reports are local ignored build artifacts under the repository's `build/`.
Cargo's compiled artifacts and raw coverage data remain under `target/`.
Test-support files
under `tests/` are excluded from report totals; helper source modules, including
untested production code, are not excluded. Reported percentages cover lines,
functions and LLVM regions; regions are **not** full branch/path coverage.
Inline `#[cfg(test)]` code in source modules can also contribute to the totals.
No arbitrary pass threshold or "security percent" is imposed.

Additional isolated regressions cover worker input/report validation, credential
mismatches, bounded child supervision and cancellation, mount/device scope
binding, native identity and trust failures, quarantine recovery/replacement,
CLI parsing and service lifecycle/replay failures. Worker supervision tests use
inert fixture processes, not production power commands.
Signing regressions verify that a rejected envelope leaves the connection
sequence and key pin unchanged. Protocol fixtures check every command name
against its serialized discriminator and preserve the distinct error codes
and non-retryable classifications through nested diagnostic wrapping, including
both mutation states of I/O and JSON failures. Scope regressions reject missing,
extra, reordered or substituted policy roots.
Production execution still uses the fixed executable and native credentials;
injected worker credentials that retain the test user's identity exist only in
test builds. Protocol and CLI test seams do not replace production authorization.

Coverage proves execution, not correctness, meaningful assertions or security.
Read uncovered lines and the actual tests together, especially authorization,
failure, race, deadline and recovery cases. This safe suite does not exercise
installed-root service integration or real power actions. Killed subprocesses
may not flush coverage; workers intentionally clearing their environment do
not inherit profile output settings. These are conservative collection gaps,
not reasons to weaken the production worker's environment isolation.
No helper installation, service request or production configuration change is
part of this command. A failed test or coverage tool exits unsuccessfully;
existing reports should not be treated as the result of that failed run.

An unprivileged test server requires an existing private directory and a
simulation-only policy with your UID/GID and acknowledged development-user mode.
The checked-in fixture is for tests only; adjust its IDs if running the CLI test
server under a different account. Neither real service mode accepts this file:

```sh
mkdir -m 700 -p target/helper-test-socket
target/debug/swiftguardhelper --test-server tests/fixtures/development-policy.test.json target/helper-test-socket
python3 client.py STATUS --simulation --socket target/helper-test-socket/helper.sock
```

It always reports simulation and never executes power/filesystem actions. This
mode refuses root. `--filesystem-worker` is an internal entry point; it also
refuses root and requires its input socket to identify its root parent before
performing bounded user-level filesystem operations.

## Deployment and service state

Close swiftGuard and explicitly build and install the development helper from
this directory as your ordinary user, not with sudo:

```sh
sh scripts/install_development.sh
# Alternatively, use the macOS administrator dialog:
sh scripts/install_development.sh --gui
```

The script builds with `--no-default-features --features development-service`,
captures deployment code and the helper SHA-256 before prompting, and copies
the helper into a private transfer directory under `/Users/Shared` for macOS
TCC. After approval, an isolated system Python interpreter (`-I -S`) receives the
captured code as an argument with a cleared environment; it does not load a
checkout script. It stages the helper under root control and verifies its
approved digest before stopping the service. It generates the entire launchd
configuration itself; it never loads a user-supplied template. It uses the
shared installation and service locks, preserves and verifies the replay
journal, retires the former helper path and starts the development daemon.
Failures after stopping can leave the service stopped; inspect and explicitly
retry, never reset the journal. This is a real, same-user-trusting privileged
service, not a simulation or production authentication. For isolated tests,
use the unprivileged simulation-only server described above.

The initiating shell, checkout, build tools and helper must be trusted until
the code and digest have been captured; these steps do not authenticate a
malicious initial checkout or compromised same-user process. A change to the
captured installer file during the administrator prompt cannot change the
executed code; a changed transfer helper fails the root-stage digest check.
Apple developer tools are required; the running helper does not require
Python. Before approval, the scripts prefer Command Line Tools in
`/Library/Developer/CommandLineTools`, otherwise the selected Xcode developer
directory. A system Perl validator checks root ownership, non-writable modes,
and absence of ACLs on the toolchain ancestors and Python framework tree;
framework links must stay inside the tree. The resolved interpreter path is
captured before the prompt. Unsafe or unverifiable paths fail closed: install
or repair root-protected Command Line Tools. For example, an Xcode installation
under a group-writable `/Applications` is rejected. This relies on trusted
Apple system tools, an initially trusted checkout and no root compromise.

There are no external action-policy files or policy-validation CLI commands.
The development LaunchDaemon reference template is
`deployment/dev.lennolium.swiftguardhelper.development.plist`; it specifies
`--serve-development`, which derives and fixes the active console identity at
startup and refreshes the eligible mounted-volume scope for each filesystem
request, but is not read by the installer.
`deployment/dev.lennolium.swiftguardhelper.plist` is the production
`--serve` profile. The native installer generates its own fixed production
plist rather than trusting a release-supplied launchd template.

### Logs and diagnostics

The helper has no log file. It writes sanitized event codes through
`syslog(3)` with the identifier `swiftguardhelper`; macOS stores them in the
unified log. launchd discards the helper's stderr, and the filesystem worker
runs with stderr closed, so the unified log is the only record of a service
failure. A root daemon writing its own file would also need a root-owned log
directory, rotation and protection against symlink and disk-filling abuse.
The unified log already provides that, plus a retention quota and records
that local users cannot edit.

Recorded events include `ready` with version, build, mode and identity
profile; `stopping` and `stopped`; every mutating request with its outcome and
request ID; request failures with error code and phase; fatal startup errors;
quarantine recovery problems; and panics. A panic record names only the thread
and source location, never the panic message, because it can contain paths.
Paths, file names, payloads, keys and signatures are never logged.

Read the last day of helper events, including those from the worker:

```sh
log show --last 1d --style compact --predicate 'process == "swiftGuardhelper"'
```

Failures use error priority and panics critical priority in syslog, but
macOS currently files all of them under its `Default` type, so filter by
message text rather than `messageType`. Timing diagnostics use debug priority
and are not retained by default; watch them live with
`log stream --level debug --predicate 'process == "swiftGuardhelper"'`.

### Explicit production installation of a local pinned build

The transport remains the existing Unix socket, **not XPC**. The production
daemon accepts only the configured UID/GID plus the exact app CDHash, bound to
the kernel audit token (not a PID-only lookup). Dynamic signature/status checks,
static strict nested/all-architecture validation, the immutable full bundle,
hardened runtime, hard/kill flags and rejection of debugging/JIT/unsigned-memory/
DYLD exceptions remain required. The app and helper have separate fixed profiles:
the helper additionally requires explicit restrict/library-validation flags and
rejects all library-validation exceptions. Only the app has the narrowly
approved exception below.
Before the challenge, the daemon checks UID/GID, the full kernel audit token,
live runtime flags, the approved executable path and dynamic signature against
the exact CDHash, then rechecks runtime flags. This admits only a challenge,
not a session. The signed LOGIN and every later request rebuild the full peer,
immutable-tree, certificate-profile, entitlement and nested-signature checks;
no successful result is cached. Key enrollment and dispatch remain after full
verification. A pinned live process with an invalid/mutable bundle can therefore
reach the bounded envelope parser before being denied at LOGIN; previously the
bundle was also checked before the challenge.

The eight-second cooperative identity budget is unchanged. Expiry and service
stop are logged as `verification_deadline` and `verification_stopped` and fail
closed. The first signed LOGIN byte may wait up to 25 seconds after the challenge
to cover the app's existing 5-second helper authentication, 10-second
challenge/key setup and 10-second LOGIN signing/exchange limits. Once a byte
arrives, the entire remaining frame still has five seconds. Unsigned initial
frames retain five seconds; subsequent idle, health-lifetime and action limits
are unchanged. A dynamically admitted client can occupy a pre-LOGIN slot longer;
the eight-connection cap still applies. Read errors distinguish `login_frame`
from `request_frame`; expired health lifetime is `health_session_lifetime`.

Both installer paths use `ProcessType` `Standard`:
`Background` throttling slowed nested validation of the full bundle about
2.7-fold and caused denials during incidents. The native PKG driver's `--check`
reports the same daemon configuration that installation writes, and its fixture
compares it with the canonical production plist to prevent drift.
The release audit fails when the
app's nested `codesign` verification takes more than four seconds.
The production profiles reject ad-hoc signatures and require the dedicated
self-signed certificate profile. No Developer ID is required. This
authenticates one locally approved build, **not a publisher**,
and does not provide notarization, Gatekeeper approval or software provenance.

Production requests also require a per-user P-256 ECDSA/SHA-256 signature,
including `LOGIN` and read-only commands. This is additive to the exact kernel
audit-token/CDHash checks, never a replacement or a same-UID fallback. The app
uses a nonextractable **software** key in the user's classic macOS Keychain;
this is not a Secure Enclave guarantee. The daemon has no private key and
never accesses or mutates a user's Keychain. Responses use the already
authenticated, helper-CDHash-pinned Unix socket; they are not separately signed.
**Neither requests nor responses are encrypted by this protocol.**

**Explicit local certificate-signed app tradeoff:** Apple's
[Library Validation documentation](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.cs.disable-library-validation)
requires libraries signed by Apple or the main executable's Team ID;
self-signed certificates do not provide an Apple-authenticated Team ID.
A local CDHash pin does not replace that loader rule.
The administrator-approved `certificate_pinned_v1`
app profile therefore **requires** exactly boolean
`com.apple.security.cs.disable-library-validation=true`, a non-ad-hoc signature and
runtime/hard/kill flags. It forbids an explicit require-LV flag. Explicit
`CS_RESTRICT` is not required for the app: it prevents Nuitka's legitimate
`@executable_path` expansion. Hardened runtime still rejects DYLD environment
injection because `allow-dyld-environment-variables` remains forbidden, as do
JIT, unsigned executable memory, disabled page protection and debugging.

This is a material reduction in the **app's** loader protection, not equivalent
security under a different flag name: other app-level imports/plugin search
paths and any already-compromised app process become especially important.
The compiled app must exclude untrusted Python/Qt paths and user customization.
Root ownership and full static nested signature checks protect the installed
bundle; they do not prove which external libraries an app may choose to load.
The app signature therefore embeds a Library Load Constraint that allows only
the CDHashes of the bundled libraries and plug-ins besides macOS's own
libraries (see the [build reference](../../docs/reference/BUILD-REFERENCE.md)).
The helper does not check this constraint itself; it is part of the signed
app whose exact CDHash the helper pins.
The helper's own profile **never** accepts the app exception. The profile name
is mandatory and fixed, not a configurable permission to select other weaker
profiles. A successful static signature check alone does not establish that
the application can run. The release builder must complete its inert executable
self-test before emitting a manifest; do not install a failed build.

The production builder uses the dedicated login-Keychain identity documented
in the [build reference](../../docs/reference/BUILD-REFERENCE.md#local-production-builds-self-signed-certificate);
it pins its certificate fingerprint and has no ad-hoc
fallback. The self-asserted certificate does not grant publisher trust on
another Mac. Back up the private signing identity securely and review expiry
and rotation before depending on it for updates.

Default native identity tests sign disposable fixtures ad hoc without touching
the Keychain; the static production profiles must reject those fixtures.
An explicitly authorized certificate test can additionally exercise positive
certificate validation and runtime flags:

```bash
SWIFTGUARD_TEST_SIGNING_IDENTITY=C41DC4BFFC8BBF82286BAD901F5692E654623660 \
  cargo test --locked --release identity::code::tests
```

This signs only disposable inert fixtures and never installs a helper.

Protected ancestry is collected using the native `PROC_PIDT_SHORTBSDINFO`
query, which supplies the required PID and parent PID without requesting
the full process record. In particular, a non-root test runner may not read
full `PROC_PIDTBSDINFO` for a root-owned `login` ancestor. The returned size
and PID are checked; there is no fallback to skipping an ancestor. Actual
termination candidates still require the existing full process identity,
ownership, executable-path and revalidation checks. Both native structure
layouts are checked against the installed macOS SDK.

If the native holder tests fail with `EPERM` while collecting protected
ancestors, force termination remains disabled: an incomplete protected-process
set is never used. Tests print the failed `proc_pidinfo` PID, return value and
errno to identify the environment-specific failure, without executable paths.
Do not run the suite as root, skip these tests or grant broad permissions as
a workaround. Compare the isolated `cargo test --locked --release
holders:: -- --nocapture` result from the failing launch environment;
passing in another terminal does not establish that the original issue is fixed.

Canonical locations:

- App: `/Library/Application Support/dev.lennolium.swiftguard/swiftGuard.app`
- Helper: `/Library/PrivilegedHelperTools/swiftGuardhelper`
- Trust: `/Library/Application Support/dev.lennolium.swiftguard/production-trust.json`

`/Applications` is commonly group-admin-writable and therefore is intentionally
not the canonical trusted location. The installer does not chmod system-wide
directories or create a Finder alias. It requires protected, root-owned ancestors
and creates only its dedicated root-owned directory as necessary.

The trust file is a regular, single-link, root-owned, non-group/world-writable
file, maximum 4096 bytes, with no symlink or write-ACL bypass at any ancestor:

```json
{
  "version": 2,
  "app_profile": "certificate_pinned_v1",
  "app_bundle": "/Library/Application Support/dev.lennolium.swiftguard/swiftGuard.app",
  "app_cdhash": "0123456789abcdef0123456789abcdef01234567",
  "helper_binary": "/Library/PrivilegedHelperTools/swiftGuardhelper",
  "service_uid": 501
}
```

Unknown/duplicate fields, alternate paths, malformed hashes or policy fields
are rejected. There is no environment/path override. The helper also verifies
its own canonical executable location and immutable installation before serving.
That location comes from the kernel process table (`proc_pidpath`), not from
the path the launching process passed to `execve`.
At production startup and privileged installation verification, the helper
also reads its own live CDHash and signing status with `csops(0, ...)`.
The protected executable must satisfy that exact hash and the strict helper
signature profile; debugged, invalid and weakened running code is rejected.
This binds the disk image to the running code, not to an additional
administrator-approved helper hash in the trust file. The installer manifest
and app's helper pin still establish which build is approved.
Native path and signing queries use bounded FFI buffers behind safe Rust
functions; the calls themselves require documented `unsafe` blocks.
Trust schema v2 binds the service to the installer-approved numeric `service_uid`
(at least 501). Old v1 trust is intentionally rejected; an explicitly authorized
reinstallation is required. The release manifest remains schema v1.
Root-owned/non-writable means immutable **against unprivileged users** here,
not a `chflags` flag preventing deliberate root maintenance.

The release builder must output a dedicated directory containing
`swiftGuard.app`, the signed release binary `swiftguardhelper`, and
`production-manifest.json` with exactly these fields (hashes shown are examples):

```json
{
  "version": 1,
  "app_profile": "certificate_pinned_v1",
  "app_bundle": "swiftGuard.app",
  "app_cdhash": "0123456789abcdef0123456789abcdef01234567",
  "helper_binary": "swiftguardhelper",
  "helper_cdhash": "0123456789abcdef0123456789abcdef01234567",
  "helper_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
}
```

The compiled app must embed the exact **signed helper CDHash** for mutual
root-server verification, and its own fixed production mode must not fall back
to development. Sign the helper **before** compiling that pin into the app.
Both main executables must be single-architecture: one exact CDHash cannot match
different universal executable slices under strict all-architecture checking.
The app must declare `CFBundleIdentifier=dev.lennolium.swiftguard` and
`CFBundleExecutable=swiftGuard`. All required signing flags must be present
(helper: `codesign --options runtime,hard,kill,restrict,library --timestamp=none`;
app: `codesign --options runtime,hard,kill --timestamp=none` plus the one required
LV-disable entitlement). Do not apply the app entitlements to the helper.
Finalize resources and nested signatures before signing the app. Materialize
framework symlinks before signing: this trust boundary deliberately rejects all
bundle symlinks, hardlinks and special entries rather than weakening traversal.

For a local full release, build the native PKG as described in the
[build reference](../../docs/reference/BUILD-REFERENCE.md#native-macos-installer-package-no-developer-id),
then follow the [PKG verification and installation guide](../../INSTALL.md).
The complete build creates signed checksums; the standalone PKG builder does
not. Close the app and explicitly approve only the verified package in macOS
Installer. This installs and starts the production root service, not a
development service.

Alternatively, explicitly install a local pinned release from this helper
directory, as the ordinary user:

```sh
sh scripts/install_production.sh /absolute/path/to/dist/buildid
```

The wrapper captures the Python deployment code and manifest SHA-256 before
sudo, then passes the code to isolated system Python (`-I -S`) with a cleared
environment. Root never reads the checkout Python file. The release manifest
and artifacts must be readable by the administrator process; macOS TCC may
deny access to Documents. Direct invocation of the Python file is rejected.
The initiating shell, checkout and release must be trusted until capture;
this is not authentication against a malicious initial checkout or process.
Changes after capture to the Python file cannot change the privileged code;
manifest or artifact replacement is detected against the captured pins.

The PKG is not Apple-signed. Its self-signed driver and embedded manifest
digest do not authenticate the package or its installation scripts before
execution. Verify its signed checksums and authenticate the release key as
described in the guide; a same-user process able to replace the package after
verification remains outside that verification boundary. A locally built
package is not publisher-authenticated merely because its contents are signed.
Protect the build and package from other processes until installation.

The manifest is not a root trust authority: explicit administrator execution
authorizes the package and its embedded manifest digest and artifact pins.
The native installer checks its root-controlled payload and stages replacements
on their destination filesystems. The entire app is root-owned and
not writable by other users, including Python resources/native extensions.
After transfer, the installer verifies helper SHA-256, exact app/helper CDHashes,
strict nested signatures, immutable trees, required hardened flags and forbidden
entitlements. It uses the staged helper's read-only
`--verify-production-install APP CDHASH` entry point for the app profile and
`--verify-production-helper HELPER CDHASH` for the strict helper profile.
Only after all artifacts and destinations pass does it stop the existing job,
wait for the existing runtime lock, snapshot the replay journal and commit
atomic per-artifact renames. Trust is committed last. No journal contents or
format are reset, migrated, rotated or truncated; inode/size/content are checked
unchanged before startup. An error after stopping leaves deployment stopped,
not a fallback to development. Cross-volume artifacts are not one filesystem
transaction; inspect failures and explicitly reinstall a complete approved
release, never delete the journal to recover.

The installer resolves the actual console UID/GID using
`SCDynamicStoreCopyConsoleUser` and the system account database, not `HOME`,
`SUDO_USER`, or supplied enrollment arguments. Only an eligible console UID
at least 501 may be authorized. Under the existing root-only mode-0700
`helper-state` directory it creates a root-owned, mode-0600, regular single-link
`enrollment-permit-UID.json` containing exactly `{"version":1,"uid":UID}`.
The first request must be a valid signed `LOGIN` from the exact pinned
production app; its fresh-challenge signature proves possession of the key.
Only then may the daemon consume this explicit installer authorization.
There is **no trust-on-first-arbitrary-peer enrollment**.

Enrollment stores `request-key-UID.json` with exactly `version:1`, numeric
`uid:UID`, and `public_key` as 130 lowercase hexadecimal characters encoding an
uncompressed X9.63 P-256 point (`04 || X32 || Y32`). Updates preserve existing
keys and permits byte-for-byte, and never automatically replace or rotate a
key, even for a newly approved app build. Missing permits, different keys,
malformed/duplicate/unknown fields, unsafe ownership/modes/links/write ACLs,
or a simultaneous key and permit all fail closed. Ancestors are traversed
without symlinks. The installer validates all existing enrollment records.

Both installer permit creation and daemon key enrollment use exclusive
staging, atomic renames, file and directory synchronization including device
flushes. `enrollment-pending-UID.json` or `request-key-pending-UID.json` means
an interrupted transaction: the daemon refuses that UID and installation
refuses to proceed. No automatic cleanup/reset occurs. An administrator must
investigate and explicitly repair the enrollment transaction without deleting
the durable mutation journal or silently replacing an enrolled key. Losing
the client Keychain key similarly requires explicit administrator recovery.

Every newly signed build requires another explicit administrator-approved
installation. Pin changes do not happen automatically. There is no trusted
monotonic version counter or anti-rollback guarantee: an administrator can
deliberately approve an older signed build. Root compromise, a malicious
administrator, source/build-tool compromise, socket delegation and compromise
inside already authenticated app code remain outside this boundary.

The root service uses the existing runtime directory
`/Library/Application Support/dev.lennolium.swiftguard/helper-run` and
persistent journal directory
`/Library/Application Support/dev.lennolium.swiftguard/helper-state`.
The socket is `helper-run/helper.sock`; the journal is
`helper-state/requests.journal`. The socket path, journal format and reserved
request IDs remain unchanged. The service refuses suspicious pre-existing
entries, concurrent instances and corrupt journals. Do not delete, truncate,
rotate or replace the journal: reserved IDs represent potentially executed
actions. The helper does not install itself, modify an existing installation,
or migrate state. Never run `cargo` as root.

The runtime root process snapshots the console UID/GID and chowns the mode-0600
socket to that identity; the journal stays in the root-only state directory.
**Boot lifecycle:** `RunAtLoad=true` starts the production daemon at boot.
After verifying its fixed installation, it waits with a one-second poll for
the exact `service_uid` authorized in root-owned trust. An absent console
session or a different console UID keeps it waiting, with no socket, journal
opening or actions; waiting is logged once. SystemConfiguration query faults
are errors, not an excuse to choose another user or wait silently. When the
approved UID becomes active, the existing complete local-account, home and
filesystem validation runs; failures abort rather than being retried forever.
The resulting policy UID must match trust, and the console identity is
rechecked before service startup. `KeepAlive=false` remains unchanged.
After binding, identity never transfers on login or fast-user switching.
Installation authorizes only the actual console UID at approval time; future
console users receive no permit automatically. A crash or validation failure
still requires an explicit restart; there is no general automatic respawn.

The production plist carries
`AssociatedBundleIdentifiers=["dev.lennolium.swiftguard"]` as intended
association metadata only. Apple's documented attribution requires matching
Team IDs; the local self-signed identity has no Apple-authenticated Team ID,
so UI attribution is not guaranteed.
This metadata is never part of authentication or a substitute for audit-token
identity, fixed code pins or request signatures.
The app client still verifies the root server and protected socket ancestors.
Live diagnostics go to the macOS system log under `swiftguardhelper`; simulation
tests log only to stderr. No live installation, helper request, power action,
shred action, or production setting change is part of the build/test workflow.

## Protocol v2

Each frame is `u32 big-endian byte length || UTF-8 JSON`, 1–65,536 bytes.
Read/write loops handle fragmentation and coalescing. A frame has a five-second
absolute deadline after its first byte, writes a five-second deadline, initial
login a five-second idle limit, ordinary later requests a 30-second idle limit.
LOGIN optionally accepts `"health_only": true` (default false). Once logged
in, these sockets accept only STATUS, VERSION and LOGOUT, retain all identity,
signature and replay checks, and have a 90-second idle limit and ten-minute
lifetime. The restriction cannot be removed by another LOGIN. There are
at most eight connections and 256 requests per connection. One mutating action
runs at a time; competing actions return `busy` without being queued.

Development and simulation send the request directly (the actual wire includes
the four-byte length); production uses the signed envelope below:

```json
{"protocol":2,"id":"0123456789abcdef0123456789abcdef","command":{"name":"SHRED","paths":["/Users/alice/Documents/Protected/example.txt"]}}
```

IDs are 32 lowercase hexadecimal characters; use random UUID4 hex values.
Unknown/duplicate fields, commands and protocol versions fail closed.
Responses contain exactly `protocol`, `id`, `command`, `outcome`, `code`, `data`.
`command` is the command name; `id` must match the pending request.

### Production signing envelope v1

Only **after** authenticating the peer's kernel audit-token code identity does
the daemon send a normal framed JSON challenge with exactly these fields:

```json
{"signing":1,"challenge":"<64 lowercase hex characters>","sequence":0}
```

The 32-byte challenge comes from `SecRandomCopyBytes` independently for every
connection. Every client frame then has exactly:

```json
{"signing":1,"sequence":0,"public_key":"<130 lowercase hex characters>","payload":"<lowercase hex of exact protocol-v2 request JSON bytes>","signature":"<lowercase hex DER ECDSA signature>"}
```

The first envelope sequence is **0**, followed by exactly 1, 2, ...; no skips,
replays, negative/fractional values, counter wrap, or key changes are accepted.
The first signed payload must be `LOGIN`. The bytes signed are:

```text
b"swiftGuard/helper-request/v1\0" || challenge[32] || sequence[u64 big-endian] || payload[exact raw bytes]
```

Security.framework verifies with
`kSecKeyAlgorithmECDSASignatureMessageX962SHA256` (SHA-256 applied once to the
whole message; X9.62 DER ECDSA signature, not raw `r || s`). The raw payload
is never reserialized for verification. Maximum decoded payload is 32,000 bytes;
the complete envelope still obeys the existing 65,536-byte frame limit.
Unknown/duplicate envelope fields, malformed hex/keys/signatures, old challenges,
tampering and unsigned downgrade requests close the connection before dispatch
or journal reservation. Development/simulation retain unsigned v2 fixtures and
receive no signing challenge. Responses and durable at-most-once journal
semantics are unchanged. Inert Python `cryptography` interoperability vectors
are in `tests/fixtures/request-signing.json`; they contain no production key.

Outcomes distinguish:

- `completed`: the helper/worker finished the operation.
- `submitted`: the power command returned success, **not proof** that power-off
  or sleep occurred. A sleeping host may not deliver a reply until resume.
- `simulated`: execution was not attempted.
- `failed`: a request/policy/transport prerequisite failed.
- `unknown`: action may be partial, timed out, or the ID was previously used.

IDs for `SHUTDOWN`, `HIBERNATE`, `SHRED`, and `EXIT` are durably reserved
**before** dispatch. Reservations survive restarts. `PERMISSIONS` and
`PRIVACY_ACCESS` do not consume journal slots; authentication, signed session
replay protection in production, and preemption remain unchanged. Existing
journal records are retained. For journaled actions, a lost reply, cancellation,
duplicate ID or worker failure must never trigger automatic replay, even with
a new ID. This is at-most-once dispatch, **not** exactly-once completion: a crash
after reservation can mean the action never started. The journal stores IDs,
not file paths; this version has a fixed 300,000-slot limit. Each record is
32 hexadecimal ASCII bytes plus a newline, so the file content is bounded to
9,900,000 bytes (9.9 MB decimal, about 9.44 MiB). Filesystem allocation and the
in-memory ID set require additional space. Existing journals, including
those at the former 32,768-slot limit, are read unchanged; no IDs are removed
or rewritten. Install the updated helper explicitly to obtain the higher
limit. After more than 32,768 records have accumulated, an older helper will
reject the larger file; do not truncate it to make a downgrade work.
`LOGIN` and `STATUS`
report `journal.capacity`, `journal.used`, `journal.remaining`, and
`journal.warning`; the warning is set when at most 10% remains or the journal is
poisoned. Exhaustion blocks further journaled actions, including client-requested exit.
Read-only queries and authorized checks remain available on a running
service; a corrupt journal discovered at startup prevents startup entirely.
There is **no safe reset or rotation** in this version. Administrators should
monitor the warning and plan before exhaustion. Stop clients and service using
the normal administrative service controls, retain the original root-owned
journal and a protected, verified complete backup, and inspect its count and
integrity without changing it. Preserve all IDs when migrating to a future
compatible release that explicitly supports a larger retained-ID store; verify
the migrated store includes every ID, is durable, and rejects old IDs before
resuming. Merely exporting or archiving the journal does not free capacity.
Never restart with an empty, truncated, rotated, or older journal, including
during rollback. Until such a compatible release is available, exhaustion
requires the service to remain unavailable for mutations.
Each reservation requires `sync_all` followed by macOS `F_FULLFSYNC` before
dispatch. A write or flush failure poisons the journal until restart and prevents
further dispatch. State-directory metadata is synchronized and the journal fully
flushed at startup too. There is no weaker-flush fallback; unsupported filesystems
are rejected. This requests device-cache durability from macOS, not a guarantee
against defective hardware or dishonest storage firmware.
When updating an older installation that used
`/Library/Application Support/swiftGuard`, stop all app clients and the daemon
before migrating. Move the entire root-owned directory to
`/Library/Application Support/dev.lennolium.swiftguard` and install the matching
new binary/client together. Preserve ownership, modes and especially
`helper-state/requests.journal`; do not recreate or clear it. Verify the journal's
inode/content before and after the move and verify the service profile before
starting the new service. Rollback must restore the matching binary and
directory together, never replace the journal with an older copy. No automatic
fallback to the old socket or automatic state reset is provided.
Python interoperability checks can be run with
`python3 -B -m unittest discover -s tests -p '*_test.py'` after `cargo build`.
Real development-service filesystem operations use the fixed 120-second budget,
covering worker input delivery and execution; enabled power subprocesses have a
15-second deadline. Pipe delivery is
nonblocking and shares the same deadline, with no writer thread to join.
Timeout/service stop kills the direct child and polls for reaping for at most
one additional second. A child that cannot be reaped stops the service rather
than allowing another action. Timeout may leave partial data or quarantine.
On shutdown, connections are disconnected, active subprocesses are interrupted
and connection threads have a five-second drain budget, below launchd's
40-second ExitTimeOut. No unconditional child wait or unfinished-thread join is
used. OS calls such as device flush or process creation cannot themselves be
given a hard real-time guarantee; the service's shutdown budget still bounds
how long it waits for connection threads.

`client.py` is a workspace CLI wrapper around the canonical asyncio client in
`../swiftguard/core/platform/helper_client.py`. The daemon itself remains
standalone; only this Python wrapper/interoperability suite needs the sibling
application source. The transport provides strict response matching, kernel
server-identity checks, explicit simulation opt-in, deadlines and no replay.
Its CLI exposes **only** `STATUS`, `VERSION`, `HELP`; mutating operations require
an explicit programmatic call. The app's session-owned `HelperService` runs this
client off the Qt thread. It snapshots selected paths when an incident begins,
requests shredding before a distinct power command, and records their results
separately. Failed/uncertain shredding does not suppress the power request, but
never causes a shredding retry. Simulated incidents never reach this transport
by default. The `--dev` UI can explicitly arm real actions for new simulated
incidents after a destructive-action warning. Consent is session-only and does
not alter helper policy; disarming revokes pending consent, not actions already
sent. Default tests exercise this path only with inert clients.
Power submission is not confirmation of sleep/shutdown. Lock screen has no helper
command and is shown as unsupported, not silently mapped to another action.

The app's default tests disable real helper transport and use inert clients and
private simulated Unix sockets. Its separately opted-in GUI connection test uses
only LOGIN, VERSION and STATUS against the installed root service, with hardware
monitoring disabled; see the sibling app README. Neither test mode enables policy
capabilities or exercises real power operations or user-file shredding.
