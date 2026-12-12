# Helper and incident reference

This reference covers incident ownership, helper connections, response dispatch
and maintenance. See the [app README](../../src/swiftguard/README.md) for setup and
the [whitepaper](../../WHITEPAPER.md) for the threat model.

## Incident ownership and helper integration

`core/protection/incident.py` owns one incident lifetime. `IncidentLifecycle`
captures an immutable trigger event, rule, device, timestamp and simulation flag
under a fresh UUID. It owns the timer and the transitions from idle to countdown,
then expired or defused, then acknowledged. Completion and acknowledgement times
are separate. Additional observations and rule edits cannot extend the running
countdown or replace its captured context. The UUID correlates live transitions
and logs; stored history retains its existing schema and interrupted-incident
recovery rather than resuming an old countdown after restart.

Sensor disable and mail/FileVault cancellation kill their owned processes
without synchronous `waitForFinished()` calls. Discarded running children are
retained independently until exit, preventing a blocking QProcess destructor.
Re-enabling a sensor before the old child exits rejects that old snapshot and
starts a fresh acquisition after exit. The integrity monitor submits immutable
read-only work to Qt's shared thread pool; stopping the monitor prevents further
work and rejects late results without joining a thread on the UI path. It does
not forcibly interrupt an OS file read; Qt may still await shared workers at
final process teardown.

Native defusal, acknowledgement, opening and exit requests share one pending
operation bound to that identity and a fresh request token. Policy and Touch ID
preferences are read at request time. Expiry, replacement and close invalidate
pending replies; denial never pauses the timer. Closing does not manufacture a
defused or executed outcome.

`ProtectionModel` keeps observation/approval evaluation and live history.
Its alarm/countdown/outcome properties are read-only views of the
lifecycle. Accepted transitions publish immediately and submit immutable
snapshots to the serial `HistoryWriter`. Expiry, defusal, optional mail and
the response handoff never await SQLite; storage failure does not terminate
protection. Persistent history failure also displays an integrity warning and
requests one fixed `HIBERNATE` in production through the authenticated helper;
development and nonmonitoring sessions do not send it. The request does not
guarantee that the system sleeps. Queued pending history always uses the original trigger, including
intervening settings or sensor events.
Acknowledgement hides the notice without rewriting incident history.

Expiry emits one typed `ResponseRequest` containing the incident and request
time. Its explicit `execution="requested"` is not proof of execution.
`ProtectionSession` owns `ResponseCoordinator`, which accepts one request for
the current incident and hands its immutable action snapshot to an asynchronous,
cancellable adapter. The coordinator publishes separate `ResponseResult`
snapshots: **requested**, **submitted**, **executed**, **unknown**, **failed**,
**unavailable**, **skipped** or **simulated**. Only explicit completion permits
**executed**; accepted power commands retain the internal **submitted** state.
Their event text says **Sleep requested** or **Shutdown requested**, without
claiming that the system transition has already completed.
The main incident banner and event history show these states independently of
countdown expiry; historical response details retain the original rule/device.

`ProtectionSession` owns `HelperService`, using the canonical protocol-v2 client
in `core/platform/helper_client.py`. Normal macOS monitoring sessions connect to
`/Library/Application Support/dev.lennolium.swiftguard/helper-run/helper.sock`
under the root-owned helper directory. Its persistent request journal
also lives under that reverse-domain directory, separate from per-user app
settings. The development helper uses compiled safety rules, not an external
policy file. Production uses a separate root-protected, exact-build trust
record rather than accepting same-user source clients.
Regular app health polls run every 60 seconds on a dedicated health-only
connection: a fresh authenticated `LOGIN` on establishment and fresh `STATUS`
on reuse. The app sends `VERSION` only on its first successful health check per
session; every later connection still authenticates and checks the `LOGIN`
release fields against the app's own. Each request retains full app identity
and signature verification. Health transport rotates nine monotonic minutes
after connection setup begins, or after 16 probes, leaving a margin before
the helper's ten-minute session limit. It closes after 75 idle seconds; failed
exchanges are not automatically replayed. Action connections have separate
authorization.
The helper journal retains up to 300,000 IDs in the existing format
(about 9.9 MB of file content). Existing IDs are preserved; an updated helper
is required for the increased capacity. Access checks and status polling
consume no new journal slots. Older helpers reject journals exceeding their
former 32,768-record limit; never truncate the file for a downgrade.
Explicit shredding privacy checks emit `Helper privacy timing` DEBUG records
for `connect` (peer verification, signing-session setup and login),
`probe` (the complete helper request) and `total`, in monotonic milliseconds.
The total record retains `last_phase` on failure. `Shredding picker timing`
records measure the access reply and the point immediately before calling
the native dialog, including foreground-activation waiting. No selected paths
or credentials are logged. The native-call marker is not a measurement of
macOS's first visible dialog frame; if that marker is fast but the panel
appears late, investigate the native panel separately. No access results or
client identity checks are cached or relaxed. Only the redundant `STATUS`
exchange is omitted: readiness and capabilities are validated from the fresh
authenticated `LOGIN` reply on that same connection.
`Helper connection timing` separates native server authentication and signing
key loading. `Helper request timing` splits signing/envelope creation from the
socket round trip for `LOGIN`, `STATUS` and `PRIVACY_ACCESS`; the round trip
includes server work as well as transport. The helper's
`request_timing` DEBUG system-log events split signature validation, client identity
verification and dispatch. Periodic health remains a sampled snapshot and is
not used to authorize the picker; other flows retain their status requests.
Each pinned-code verification emits one aggregate `identity_timing` record.
Its process-local check number binds the timings together; `stage` distinguishes
live connection admission from full request authorization. `active_start` and
`active_end` count checks running at those instants, not a queue or peak.
`immutable_installation_ms` includes path/tree checks. `code_signatures_ms`
includes `dynamic_signature_ms`, `static_code_ms` (native static-code copy) and
`static_signature_ms`; the latter includes `static_metadata_ms` (one metadata
snapshot for flags/entitlements) and `static_validation_ms` (Apple's strict
nested validation). Subphases overlap their parents. `na` means not executed.
`static_status` retains Apple's numeric validation result when available.
Failures include `success=false` and a fixed failure phase, skip later checks
and log at NOTICE priority; successes remain DEBUG. No paths, hashes,
credentials or request data are recorded.

Production identity verification and Keychain signing each use a separate
single-operation worker. A caller waits up to five seconds for a busy worker,
subject to the enclosing connection or request deadline. A native operation
already running keeps its worker slot until it finishes, even if its caller
is cancelled. Timeouts and verification failures remain errors; waiting does
not bypass identity or signature checks.

All these timing-only app messages are DEBUG rather than INFO. Successful
helper timing events use syslog's DEBUG priority without unconditional stderr
output; failed identity checks retain one aggregate record at NOTICE priority.
Normal errors, security failures and action evidence retain their normal
logging levels.

Only explicit privacy/picker probes reuse their dedicated authenticated
connection, on one worker thread and event loop. Each use sends a fresh
`PRIVACY_ACCESS` request with the existing signature sequence and full
server-side client verification. No positive access result is reused.
Reuse expires ten monotonic seconds after login or after 16 probes, well below
the helper's 30-second idle timeout and 256-frame limit. Idle transport is
closed after ten seconds without work. Expired sessions reconnect before a
new request; failed exchanges are never retried automatically. Denied,
unavailable or malformed results retire the connection. Closing the service
wakes its idle worker and suppresses late replies without joining on the UI
thread. Health polling, permission preflight and protection actions keep
separate connections. `reused_connection=True` in the total timing record
identifies warm requests; readiness/capabilities are checked on each new
login, while access itself is checked every time.

The installed helper is `/Library/PrivilegedHelperTools/swiftGuardhelper`
(lowercase `h`), with the same explicit executable/display name in its signed
Info.plist. Its bundle identifier and launchd label remain
`dev.lennolium.swiftguardhelper`. The extensionless filename avoids macOS
hiding the final reverse-domain component in Full Disk Access.
The native production package installer stops the service, preserves
journal/enrollment and installs the matching client, trust record and daemon
before restarting. The development installer's approval and trust boundary are
described in the
[helper README](../../src/swiftguardhelper/README.md#deployment-and-service-state).
Install matching releases; do not rename a live binary manually.
Full Disk Access may require manual approval for `swiftGuardhelper`;
installers do not edit TCC or grant approvals.
The displayed name never proves actual access.
Production/development app metadata and the helper's embedded Info.plist
include `NSHumanReadableCopyright` identifying Lennart Haack and GNU GPLv3.
This human-readable notice supplements, not replaces, the shipped license.
Whether a particular macOS information panel displays it depends on that UI;
an embedded helper plist does not make the executable an app bundle.
Updates must preserve the request journal and update the binary and client
together; see the helper README.

### Helper status and controls

Sessions connect to the installed Rust root helper asynchronously. Settings,
directly above Updates, provides a compact dot/text connection status:
green means connected with all advertised action capabilities, yellow means
unchecked/checking or connected with restricted capabilities, and red means
unavailable. The tooltip lists helper capabilities. Check requests a read-only
connection check. Option-click Check starts an authenticated self-test of up to
100 rounds (login, status alongside concurrent health logins and,
when supported, permissions and shredding of app-created test files; never
power actions). During burst rounds one additional action-style connection
performs a fresh login and STATUS without dispatching an action. Its
`response_readiness` latency is not an end-to-end incident or action test.
Check then reads Stop. The test uses at most six of the
helper's eight sockets; the remaining slots are not exclusively reserved.
New incidents and alarms, or loss of confirmed helper readiness, request
cancellation, but an operation already sent to the helper may still complete.
The event log reports successful rounds out of those requested, started
rounds, the stop reason when known, and failed operations, which can exceed
failed rounds. Its notice opens the event log; passed or stopped notices disappear
after five minutes or when clicked, failures only when clicked. The adjacent
button offers Stop when the helper process is known to be running, otherwise
Start; for unknown state, Start is a recovery
option, not proof that the helper is stopped. Maintenance requires explicit
confirmation and macOS administrator approval. Background checks remain read-only.
Installation uses the PKG; complete removal is in About. An unavailable helper
is not necessarily uninstalled.
No automatic installation, safety-limit change or startup privilege prompt
occurs. Incident actions never use this maintenance path as a helper fallback.

### Logs and removal

About provides **Show logs**, opening the actual app log directory in
Finder rather than Console, and **Uninstall swiftGuard**. The nonblocking
confirmation defaults to keeping personal data; the optional checkbox removes
the current console user's settings, history, logs, caches and three owned
Keychain items. Other users' data, exported backups and any files selected for
shredding are never touched. Login startup is removed either way, including
both the current `dev.lennolium.swiftguard` LaunchAgent and its older `.login`
entry. The helper uses a system LaunchDaemon, not a user LaunchAgent. The protected
app, Applications link, daemon, helper, trust and persistent helper state
(including its replay journal) are removed only during explicit uninstallation,
not restart or upgrade.

### Privileged maintenance

The builder compiles `deployment/Maintenance.swift` with the installer's
protected-path, lock, process and bounded descriptor-relative cleanup helpers,
then signs this native executable inside the app. It has only fixed maintenance
operations, no arbitrary command/path interface for privileged callers.
The installed app/console UID are verified against root-protected trust before
changes; the same installation lock serializes changes with PKG upgrades.
Stop unloads the daemon and waits for helper shutdown; it preserves the
installation, enrollment and journal. It does not persist across a Mac restart,
when launchd normally loads the daemon again. While stopped, helper-dependent
responses cannot be performed and the app reports the helper as unavailable.
Start bootstraps an unloaded job or uses
`launchctl kickstart` without force-restarting an already running job.
Operations do not replay pending actions, and a fresh authenticated health
probe determines readiness. The app always runs as
the normal user; only explicitly approved native operations elevate privileges.
Availability uses the compiled production identity and installed protected tool,
not Nuitka's interpreter/executable path representation.

### Helper availability and startup

An unreachable helper is displayed in the main protection status with an
exclamation-mark menu icon, not the optional lower-left notification area.
At initial startup there is a ten-second connection grace period with
read-only retries every two seconds. The UI shows connection progress instead
of a helper warning during that interval; it does not grant action capabilities.
Initial readiness ends the grace period early, so subsequent failures are
reported immediately. Sensor failures and incidents are never suppressed.
Other notifications such as updates remain independent. Sensor monitoring
continues, but helper-backed actions are unavailable until connection succeeds.

### Uninstall behavior

Uninstall closes the app through its normal SIGTERM cleanup before removing
data. Per-user cleanup runs as that user, not root. The independent native tool
survives app exit and reports completion or partial failure in a macOS dialog.
Cancelled administrator approval makes no changes. Maintenance is unavailable
in source/preview sessions and uninstalled release bundles; install a newly
built PKG to obtain the native tool. This intentionally user-invoked macOS
administrator dialog is not an Apple Events Automation permission request.

### Response dispatch and development safety

Shredding enablement and paths are captured when the incident starts, not when
its countdown expires. Directory contents are not captured with them: the
helper walks each selected directory when SHRED runs. Files and subdirectories
added or edited since selection are included, subject to the same ownership,
link, mount, entry, depth, byte and time limits. Concurrent changes during
execution can produce an incomplete result.
SHRED precedes HIBERNATE/SHUTDOWN. Failed or uncertain
shredding still permits the **distinct** power request; both results are recorded
separately without target paths in history. Mutations use stable per-incident,
per-command IDs and are never automatically replayed. A reconnect after a failed
SHRED is solely for the separate power command. Log only skips the primary action
but still permits explicitly selected shredding. Lock screen is no longer
selectable. Existing saved Lock screen preferences migrate to Log only with a
warning rather than silently enabling a power action. Historical incident rules
are unchanged. New defaults select Hibernate.

`HIBERNATE` retains the helper's actual `pmset sleepnow` semantics, not guaranteed
disk-only hibernation. Filesystem work drops root credentials and is limited to
user-owned descendants of the verified home and eligible volumes. Root-only/other-user
files remain unsupported. APFS/SSD overwriting does not guarantee erasure of
snapshots, clones or backups. See the [helper README](../../src/swiftguardhelper/README.md).

Seeded/nonmonitoring fixtures disable transport by default. Simulated incidents
use a separate preview adapter even if a live adapter is injected, unless the
explicit developer live mode below applies. Ordinary simulations report
**simulated**, never real execution success, including zero-second incidents.
This does not change the explicit simulation mail/photo policy.

The `--dev` window offers **Arm real helper actions**, off at each startup and
never persisted. A warning with refusal as the default requires explicit consent.
While armed, all **new** simulated incidents use the same local helper path as
real incidents, including selected shredding and power actions. Their original
simulation identity remains intact; history labels their helper results as live
developer responses. Fixed helper safety rules are never expanded. Arming during a
countdown cannot upgrade that incident. Disarming revokes its live consent and
prevents subsequent sequential dispatch; already dispatched actions cannot be
undone. Rearming does not restore revoked consent for an existing incident.
The red warning stays visible in the developer window while armed. Default
tests/screenshot fixtures never arm live transport; regressions inject inert
clients instead.

Settings shows an orange helper dot while developer actions are not armed, even
when the connection and permissions are ready; unavailable remains red.
This indicator describes simulated developer actions, not a restriction on real
hardware incidents. Arming/disarming refreshes it immediately.

Responses offers **Close file-blocking apps** beneath **Shred selected files**, off by
default and disabled while shredding is off. Its tooltip warns that other unsaved
documents in those apps can be lost. Explicit consent is persisted in encrypted
preferences and captured at incident start. With a supporting helper, verified
same-user app holders receive SIGKILL, without a save prompt; system processes
and swiftGuard are excluded. Enumeration/closure has a shared 1.5-second budget
within the fixed 120-second worker limit, the same limit as normal
shredding. The GUI allows 125 seconds for either reply. Older installed helpers
may still cap forced workers at 20 seconds; updating the app alone does not
replace the helper. Failures do not prevent attempting
other targets or the separately selected power response. Older helpers cannot
silently downgrade a force request; the shredding result reports unsupported.
Ordinary simulations never send force or any other real action.

Confirmed shredded targets are removed from the selection UI and encrypted
configuration; partial results remove only confirmed complete top-level targets.
Failed or uncertain entries and newly added selections remain. No UI filesystem
scan, retry or inferred success is involved. A killed worker or lost reply can
therefore leave stale entries deliberately, because deletion was not confirmed.

The selection window estimates each item's logical size and overwrite/deletion
duration, plus a total, with sizes rounded to whole units. A very narrow list
can be scrolled horizontally to show complete estimates. It assumes 50 MiB/s
for overwrite and verification
and 0.05 seconds per file, not measured drive speed. An estimate above 120
seconds is flagged; even a lower estimate may fail a fixed safety check or
a per-target budget. Metadata scans are bounded and may report unavailable,
including for unsupported or inaccessible selections. Reopen the shredding
window to recalculate after files change. A blocked OS call cannot be
interrupted, although the UI reports a stalled scan and remains responsive.
Estimates are not guarantees.

For live development, the fixed-rule helper permits user-owned selected files
within the verified user's home and eligible mounted volumes under `/Volumes`,
with system/application exclusions and no permission to delete home or mount
roots. Fixed limits are 1 GiB, 120 seconds, 32 selected top-level paths and
256 aggregate entries, including nested folders and files. A selected folder
counts as one top-level path, not one path per child. These are not configurable
outside or inside the GUI. Use a dedicated disposable test directory and keep
unrelated files elsewhere. The development helper supports power actions;
the GUI's developer arming toggle controls simulated-incident consent,
not the helper's authentication boundary.
Start `python -B -m scripts.run_development`, check helper status in Settings,
explicitly select the desired response and shredding targets, then arm the
developer window **before** triggering a new simulated event. Real monitoring
continues in development mode; ordinary hardware incidents can also execute
enabled actions without developer arming. Do not test shutdown with unsaved work.

Development identity trusts processes of the service's verified non-root user,
not a particular application. Removing the external policy does not change
that limitation: malicious same-user programs can imitate requests. The
helper obtains the console user from macOS and verifies UID/GID/home against
passwd and local OpenDirectory records; the home must be directly under `/Users`.
The user binding lasts until helper restart, including across logout or fast
user switching; it does not automatically authorize the newly active user.
`.app` bundles and directories named `System`, `Library`, `Applications`,
`private`, `usr`, `bin`, `sbin` or `dev` are excluded case-insensitively at
every depth. Selecting a parent containing them fails preflight or is reported
incomplete, not successfully shredded. Known system-volume devices are excluded.
Eligible `/Volumes` roots are genuine direct local mounts, not a guarantee
of physically removable hardware. Mounts refresh per filesystem request
without a restart and are bound to device/filesystem identity in the worker;
more than 32 eligible volume roots or failed required system checks fail closed.
The helper's `--serve` production entry point requires the separately installed
root-protected trust record, sealed packaging and pinned app authentication.
Missing or invalid production trust refuses startup. Source development
uses `--serve-development`, compiled only with the opt-in Cargo feature
`development-service`. Default and production helper builds exclude that entry
point. GUI `--dev` is source-build-only and is rejected by production apps;
it is not a production authentication switch.
Installing this new binary requires explicit administrative approval and
preserving the replay journal. An older installed binary may still use its
previous external policy until replaced.

The production app also authenticates the helper **before sending LOGIN**.
Its isolated build replaces `core/platform/_production_identity.py` with
`PRODUCTION = True`, `HELPER_CDHASH = "<40 lowercase hexadecimal digits>"` and
`HELPER_PATH = "/Library/PrivilegedHelperTools/swiftGuardhelper"`.
The hash must come from the final hardened, signed helper, before compiling
the app. These values are compiled into the app; environment variables,
external trust JSON and caller flags cannot replace the expected helper pin.
Compiled builds with a missing/invalid identity fail closed. Checked-in source
defaults retain the existing development helper authentication.

For production, kernel `LOCAL_PEERTOKEN` credentials bind Security framework
dynamic-code validation to the actual connected root server, including its
process generation. The app checks its exact embedded CDHash, fixed executable
path, protected root-owned nonsymlink installation chain, hardened process
flags, absence of permissive runtime entitlements, and strict on-disk signature.
Extended ACLs on the helper binary or any ancestor are rejected, even if the
POSIX ownership/mode looks protected; unreadable ACLs also fail closed. The
entire chain's ACLs are checked again after signature validation.
It rechecks the token, flags and binary metadata before allowing LOGIN. No PID-only
lookup or `codesign` subprocess authenticates the server. Signature checks run
off the HelperService asyncio loop, with a five-second authentication wait;
timeouts close the transport without sending requests. Native validation
already running in a worker cannot be forcibly interrupted, and retains only
its own socket duplicate until it finishes. Source-only simulation fixtures
may use a different private endpoint, never the real production socket.
Compiled production clients reject simulated transports entirely, including
aliases of the real socket; normal inert app simulations do not need transport.

Production requests also require a dedicated per-user P-256 signing key.
Before issuing that challenge, the helper binds UID/GID, runtime flags, approved
path and exact dynamic CDHash to the connecting app's kernel audit token, with
a final live runtime recheck. This is challenge admission only: full immutable
bundle, static certificate flags/entitlements and strict nested verification
are deferred to the signed LOGIN and rebuilt at every subsequent request.
No native identity decision is cached. Enrollment and all command dispatch
still require the full checks. Consequently an invalid/mutable bundle with
valid pinned live code can reach the bounded envelope parser, but cannot obtain
an authorized session or enroll a key on that basis.
The first production LOGIN byte has a 25-second idle allowance, covering the
client's existing helper-authentication (5s), challenge/key setup (10s) and
signing/exchange (10s) limits. It allows longer occupancy of one of the eight
connection slots before LOGIN. The five-second frame-completion budget starts
at its first byte; unsigned initial waits, later idle/session limits and the
eight-second native verification budget remain unchanged. `login_frame`,
`request_frame` and `health_session_lifetime` distinguish transport failures.

After authenticating the helper, the app reads its fresh 32-byte challenge,
loads or creates its private key through the native classic macOS Keychain,
and signs every request, including LOGIN. This is automatic on the first
normal app connection, never performed by a root installer. The configuration
Fernet key is unchanged and is not reused or used to derive this identity.

The private key is requested as sensitive and nonexportable; the app validates
the actual key attributes rather than assuming those flags were honored.
Normal signing exports only the public key. This is a software Keychain key,
not hardware-backed Secure Enclave protection; the app does not request
Secure Enclave storage. A locked or denied Keychain is an explicit failure, not
grounds to replace the identity. macOS access controls still apply and can
require user approval, particularly after ad-hoc rebuilds.

The signed input is the exact byte concatenation
`swiftGuard/helper-request/v1\0 || challenge[32] || sequence_u64_be || payload`.
The bounded JSON envelope contains `signing=1`, a connection-local `sequence`
starting at zero, and lowercase hexadecimal `public_key` (65-byte X9.63),
`payload` (unchanged protocol-v2 JSON, at most 32,000 bytes), and DER
ECDSA/SHA-256 `signature`. Unknown/duplicate fields, altered payloads, stale
challenges, repeated counters and unsigned production frames are rejected.
Source-development and explicit simulation transports retain their separate
unsigned protocol, without downgrading compiled production clients.

Enrollment additionally requires the exact pinned app identity, the
installer-authorized console UID, and proof of private-key possession.
The helper pins the public key in root-protected state; subsequent keys cannot
silently replace it. Updates preserve existing key pins and replay records.
Losing the private key requires explicit administrator recovery, not automatic
re-pairing. Signing is additional proof of possession, not app attestation:
compromised authorized app code can still misuse its available signing key.
Helper replies remain authenticated by the pinned kernel-bound socket peer;
they are not separately signed. No message encryption is added.

The session response deadline is 205 seconds, covering authentication/status,
the 125-second SHRED exchange (120-second worker plus termination/reply margin),
optional reconnect, up to 20 seconds for the incident's notification, and the
20-second power exchange.
The standalone coordinator's default remains five seconds. A missing
reply becomes **failed / timeout**, meaning execution could not be confirmed,
not proof that an external action was undone. Adapter failures and invalid
results are sanitized and surfaced. Duplicate requests and replies after a
timeout or shutdown cannot authorize or overwrite a later result. While a
response is pending, subsequent sensor events are recorded as occurring
during an existing incident instead of cancelling its dispatch. Shutdown retires
callbacks without inventing a completion. Cancellation and cleanup never
join threads or wait for processes. Already dispatched actions cannot be
undone; retirement prevents subsequent sequential dispatch.

Default tests use inert clients and private simulated sockets, never the
installed root helper. The explicitly opted-in live GUI check authenticates and
queries only LOGIN, VERSION and STATUS in a nonmonitoring fixture:

```bash
SWIFTGUARD_LIVE_HELPER=1 QT_QPA_PLATFORM=offscreen .venv-python315/bin/python -B -m unittest tests.integration.test_helper_live -v
```

Default discovery skips this test. It does not enable capabilities or test real
Hibernate, shutdown, user-file shredding or a pinned-code packaged client.

The model also forwards optional email without awaiting the adapter callback
or SQLite commits. Camera and email start alongside the local response; before
power dispatch, the app waits up to 20 seconds for this incident's notification
to finish. Failure or timeout does not block power, and server acceptance is not
proof of delivery. Mail/camera outcomes cannot authorize local execution; email
explicitly states that it does not confirm local action execution.
Authentication, defusal and countdown audio retain their existing
policies. Acknowledging a banner only dismisses it, not response history.

The settings page queries macOS device-owner authentication capability without
attempting a password or exposing account hashes. When macOS reports it
unavailable (including missing account credentials), activation controls are
disabled with a setup tooltip. Existing verified opt-ins are retained and native
failures still deny access; they are never silently downgraded. Touch ID is
enabled separately only when enrolled and available. This capability check is
not an independent audit of account password strength.

Tests replace all interactive native challenges and never edit real Keychain
entries or ask for credentials:

```bash
QT_QPA_PLATFORM=offscreen .venv-python315/bin/python -B -m unittest \
  tests.core.platform.test_authentication -q
```
