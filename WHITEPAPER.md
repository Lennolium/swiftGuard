<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/branding/banner-dark.svg">
  <img src="docs/branding/banner-light.svg" alt="swiftGuard" width="360">
</picture>

# Architecture and security whitepaper

> Physical-change detection is useful only when the response
> path is available and its outcome is reported honestly. swiftGuard separates
> observation, incident decisions and privileged execution; none replaces
> macOS encryption or physical access control.

This paper covers the macOS application and Rust helper in this
source tree. It describes implemented behavior
and its limits, not a security certification or
a promise that every attack will be detected or stopped.

**Audience:** Mac users assessing the protection they can expect, administrators
reviewing helper permissions, and developers maintaining the response pipeline.

**Source version:** [version `1.0.0`, build `2026.40`](src/swiftguard/release-metadata.json).
The descriptions below refer to the current source tree, not verification of
an installed release.

The [application README](src/swiftguard/README.md) introduces setup and links to the detailed
[build](docs/reference/BUILD-REFERENCE.md), [runtime](docs/reference/RUNTIME-REFERENCE.md) and
[helper and incident](docs/reference/HELPER-REFERENCE.md) references. The
[helper README](src/swiftguardhelper/README.md) describes its fixed safety rules,
deployment, protocol and operational requirements. The current helper has no
external action-policy file. Production startup requires an administrator-approved
trust record and a matching installed app and helper.

## Contents

[Executive summary](#executive-summary)

1. [Purpose and security foundations](#1-purpose-and-security-foundations)
2. [Component architecture](#2-component-architecture)
3. [Incident and response lifecycle](#3-incident-and-response-lifecycle)
4. [Notifications, camera and independent work](#4-notifications-camera-and-independent-work)
5. [Helper trust and protocol](#5-helper-trust-and-protocol)
6. [Shredding and forced app closure](#6-shredding-and-forced-app-closure)
7. [Storage, integrity and operational state](#7-storage-integrity-and-operational-state)
8. [Development mode, testing and deployment](#8-development-mode-testing-and-deployment)
9. [Operational decisions and remaining work](#9-operational-decisions-and-remaining-work)
10. [Evidence and references](#10-evidence-and-references)

For an installation decision, start with [first-run setup](#initial-setup-is-not-automatic-approval),
[result meanings](#result-meanings) and [deployment acceptance](#deployment-acceptance).
For a security review, start with the [trust boundaries](#trust-boundaries-and-data-flows),
[production authentication](#what-production-authenticates-in-order) and
[residual risk register](#stride-a-residual-risk-register).

---

## Executive summary

swiftGuard detects changes in selected USB, Bluetooth, Wi-Fi and power
observations and applies an incident-specific response rule. The GUI owns the
countdown and notification workflow; a separately administered Rust helper
authorizes and dispatches filesystem and power operations. This separation
keeps privileged permissions out of ordinary UI settings and makes partial,
failed and uncertain results explicit.

The intended use is a running Mac left under monitoring, where a later
unapproved change should trigger a response. It is not pre-boot protection or
a tamper-proof alarm: polling can miss changes, an attacker can interrupt the
app, and local identifiers can be imitated. FileVault and appropriate screen
locking remain the foundation for protecting data; shredding is an optional,
potentially destructive logical operation, not certified media sanitization.

Consider an armed Mac that reports an unknown USB stick. The report establishes
that the observed identity did not match policy, **not that an intruder is present**.
The owner may defuse the incident before expiry; after expiry, even a correctly
authenticated request may fail or leave an uncertain outcome. Before arming,
decide which sensors can observe reliably, exactly what each approval covers,
and which response would still be acceptable after a false alarm.

| Decision | Current behavior | Consequence |
| --- | --- | --- |
| Detect an incident | Check connected USB/Bluetooth/WLAN identities against saved approvals at startup and after reactivation; evaluate subsequent changes. | A device present before launch is not implicitly trusted. Detection still requires a successful observation while protection is active. |
| Run local actions | Attempt selected shredding before a separately selected power command. | A failed shred does not alone stop the power attempt; the two results remain separate. |
| Preserve notification opportunity | Start camera/email alongside local work; allow up to 20 additional seconds before power. | Notification failure or timeout does not hold power indefinitely; delivery remains unconfirmed. |
| Restrict privilege | Apply fixed helper safety rules and authenticate the client according to the service profile. | Development trusts same-user processes; production requires the approved app identity and signed requests. |
| Interpret success | Report confirmed filesystem completion separately from power submission. | A green connection indicator, email acceptance or submitted power command is not proof of protection. |

**Release boundary:** production authentication is implemented for a matched,
administrator-approved installation. It does not establish an Apple-verified
publisher, notarization or the security of an individual deployment. Section 9
lists the checks needed before relying on an installation.

## 1. Purpose and security foundations

swiftGuard observes selected physical or environmental changes while macOS and
the application are running. It can start a countdown after an unapproved
change, send an email, and request a local response from a separately installed
helper. Examples include an unfamiliar USB device, Bluetooth or Wi-Fi changes,
and power-source changes.

It is a **detection and response aid**, not a replacement for macOS security,
full-disk encryption, backups, physical access controls or user vigilance.
Polling creates detection gaps; identifiers can be spoofed; the app, network,
camera, helper or operating system may be unavailable. A response can fail or
be interrupted. No protection is provided when the necessary components are not
running or cannot observe the event.

### FileVault and data at rest

Enable FileVault and protect the login password and recovery key. FileVault
requires credentials or recovery material to unlock protected storage; Apple
documents hardware-dependent key handling and volume encryption [1].
**Locking the screen is not the same as locking the encrypted volume.** Do not
infer that active-session data is inaccessible merely because the lock screen
is visible. FileVault does not protect a session already controlled by an
attacker, prove that every external disk is encrypted, or replace backups.
swiftGuard checks `fdesetup isactive` asynchronously with a three-second
deadline and warns when the result is disabled or unverifiable. It does not
enable FileVault, verify every attached volume or change encryption settings.

The UI action called **Hibernate** currently requests `pmset sleepnow`. That is
not a guarantee of disk-only hibernation, a cleared memory image or a locked
encryption key. The actual macOS sleep behavior depends on the system. Neither
Hibernate nor shutdown is guaranteed merely because it was requested.

### Attacks and boundaries

| Situation                                       | What swiftGuard can do                                                         | Important limitation                                                                                                                      |
|-------------------------------------------------|--------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| An unfamiliar device is attached                | Observe a later snapshot change and start the configured incident flow.        | Detection is delayed and can miss transient changes; USB identifiers are not cryptographic identity.                                      |
| Bluetooth or Wi-Fi changes                      | Compare observed state with approved identities.                               | Addresses can change or be spoofed; an SSID is not proof of network authenticity. Hidden SSIDs cannot be reliably identified or approved. |
| Someone controls an unlocked user account       | Apply configured defusal/quit authentication and detect some changes.          | Same-user processes can interfere with user-owned app state; authentication does not stop forced process termination.                     |
| An administrator, root or the OS is compromised | None of the app/helper boundaries is a reliable defense. | An administrator can replace the helper or operating system, including compiled safety rules. |
| Startup, power loss or a crash occurs           | Recover a previously persisted pending incident as interrupted where possible. | Monitoring is not continuous while stopped; queued history or responses can be lost.                                                      |
| An attacker gets a copy of data                 | Attempt the selected file operations and power response.                       | Snapshots, clones, backups and previously copied data remain outside a reliable overwrite guarantee.                                      |

Threats such as hardware implants, DMA or firmware attacks, memory extraction,
pre-boot compromise and remote account compromise are not comprehensively
prevented by this tool. macOS protections, physical isolation and sound
operating practices remain essential.

### Trust assumptions

The documented boundaries assume an uncompromised macOS kernel and Security
framework, working filesystem access controls and a helper binary and launchd configuration
that an unprivileged attacker cannot replace. They also assume the
selected observation adapters and the GUI process remain running.

The development helper authenticates the user, not the application. Production
also checks the approved app's identity, but this cannot make observations
trustworthy or prevent an authorized app from requesting an allowed action.
Likewise, the replay journal prevents repeated dispatch of a recorded ID, not
malicious new requests from a trusted client.
A person standing near the Mac, a process running as the same user, a mail
recipient and a local administrator have different capabilities. A code pin
identifies an approved binary; it does not prove that the binary is bug-free
or that an individual request reflects the owner's present intent.

## 2. Component architecture

```mermaid
flowchart LR
    Hardware["USB / Bluetooth / Wi-Fi / power"] --> Observers["Observation adapters"]
    Observers --> Model["ProtectionModel<br/>approvals and event evaluation"]
    Settings["Encrypted preferences<br/>and Keychain"] --> Model
    Model --> Incident["IncidentLifecycle<br/>snapshot and deadline"]
    Incident --> UI["Qt windows and status item"]
    Incident --> Responses["ResponseCoordinator"]
    Incident --> Notify["Notification controller"]
    Model --> History["HistoryWriter → APSW<br/>authenticated encrypted SQLite"]
    Responses --> Client["HelperService and protocol client"]
    Client -->|local Unix socket| Helper["launchd root helper"]
    Helper --> Worker["Unprivileged filesystem worker"]
    Helper --> Power["macOS power command"]
    Notify --> Camera["Optional camera capture"]
    Notify --> Mail["SMTP worker → mail server"]
```

The application is a Python/PySide6 process. `ProtectionSession` owns the
long-lived monitoring and response services; windows present and edit their
state. `ProtectionModel` evaluates observations and approvals, while
`IncidentLifecycle` is the single owner of the active incident, countdown and
incident-bound authentication. The `ResponseCoordinator` owns response
requests and results. The Rust helper is a separate launchd service; it is not
installed or reconfigured automatically by the app.

The main code boundaries are `core/protection/` for observations, incidents and
responses, `core/platform/` for system and helper integration,
`core/notifications/` for camera and SMTP, `core/storage/` for settings and
history, and `presentation/` for the interface. The sibling
[Rust source tree](src/swiftguardhelper/src) implements the helper.
Device identities and approval equality live in `core/protection/devices.py`,
independently of live monitoring and storage decoding. Display grouping and
remembered-row filters do not grant approval or change dead-man-switch policy.
`ShreddingSelection` owns accepted target selections, synchronous configuration
commits and revision checks; the page owns dialogs and helper submission.

### Trust boundaries and data flows

**User session: what stays on the Mac and what can leave it.** The app evaluates sensor observations locally. It writes history itself, starts a separate worker for email, and contacts GitHub for release metadata only when an update check runs. Neither network destination can issue helper commands.

```mermaid
flowchart LR
    accTitle: User-session inputs, local storage and outbound traffic
    subgraph local["Local inputs and macOS services"]
        inputs["User choices and<br/>sensor observations"]
        auth["LocalAuthentication<br/>and privacy permissions"]
        keys["Keychain storage root<br/>and helper signing key"]
    end
    subgraph user["Logged-in user's account"]
        app["swiftGuard app"]
        prefs[("Encrypted settings")]
        history[("Authenticated encrypted<br/>SQLite history")]
        mail["SMTP worker"]
    end
    subgraph network["Network destinations"]
        smtp["Configured mail server"]
        releases["GitHub Releases API"]
    end
    inputs --> app
    auth <--> app
    keys <--> app
    app <-->|derived configuration key| prefs
    app <-->|derived history key| history
    app -->|queue email| mail
    mail -->|SMTP| smtp
    app -->|check for updates| releases
```

The GUI, observation adapters and incident logic share one process. The SMTP worker runs under the same user account; separating it does not hide mail credentials from that account. An update check fetches metadata, not an installer package.

**Production helper: who authorizes and executes a request.** The app below is the same process as above. The dotted arrow is administrator-approved provisioning, not a step repeated for every incident.

```mermaid
flowchart LR
    accTitle: Production helper trust and execution privileges
    installer["Native installer<br/>(administrator / root)"]
    trust[("Production trust record<br/>and enrollment permit<br/>(root-controlled)")]
    app["swiftGuard app<br/>(logged-in user)"]
    helper["launchd helper<br/>(root)"]
    state[("Enrolled public key<br/>and replay journal<br/>(root-controlled)")]
    power["Fixed sleep or<br/>shutdown command<br/>(root)"]
    worker["Filesystem worker<br/>(verified user credentials)"]
    files[("Eligible files")]
    installer -.->|provisions| trust
    trust -->|read and validate| helper
    app <-->|local Unix socket| helper
    helper <--> state
    helper -->|submit| power
    helper -->|drop groups, GID and UID before exec| worker
    worker -->|check or modify| files
```

The app verifies the helper; the helper verifies the app and its signed requests. Replies travel over the same socket but are not separately signed. The installer provisions trust and, when needed, a one-time enrollment permit. The helper uses that permit to enroll the public key; it reserves mutation IDs in the journal before dispatch. Power commands run from the root service. File checks and shredding run in the worker **after** it drops privileges.

### Observations and approvals

USB uses IOKit notifications and asynchronous `system_profiler` snapshots;
Bluetooth uses asynchronous `system_profiler` acquisition, Wi-Fi uses CoreWLAN
within the GUI app's authorized process, and power uses `pmset -g batt`. USB
also requests a full snapshot every 30 seconds with a ten-second deadline;
two-second polling is the visible fallback for detected native
notification failures. Wi-Fi polling is every
ten seconds with a twenty-second deadline. Acquisitions do not overlap within
an adapter. Each sensor has its own lifecycle, baseline and failure state.
Reactivation requires fresh inventory but retains the last observed connected
dead-man identities for the first reconciliation. Their loss can trigger a
response even before a new baseline is established. An identity already
observed disconnected before activation does not become a new loss; a stale
last-connected observation can therefore produce an alarm at reactivation.
The polling interval does not guarantee a maximum detection delay.
An acquisition already in progress prevents an overlapping scan; system
scheduling and profiler execution add latency. More frequent
profiling also increases CPU and energy use. USB notifications are armed
before the startup snapshot and both iterators are fully drained. Events
during an acquisition are retained until a fresh snapshot can be acquired.
Unmatched registry events trigger the configured incident policy as
unverified changes; they are not treated as approved devices. After detected
sleep the subscription is rebuilt and a new snapshot requested. A silent
notification failure can still miss a transient device between reconciliations.
USB approvals continue to match vendor ID, product ID and serial number
independently of port; location is used only for correlating registry entries.
CoreWLAN reads run on a worker
thread. A timeout retires the result, not the underlying OS call; a stuck native
call cannot create overlapping replacement workers.

Starting enabled WLAN monitoring requests macOS Core Location authorization
only while authorization is undecided. A disabled WLAN adapter does not request
or check this access. Restoring an enabled WLAN sensor at launch also starts
that flow. A fresh setup does not: **only USB is selected by default**;
Bluetooth, Wi-Fi and power are off. The development bundle supplies
the English/German `NSLocationUsageDescription`; production packaging must
preserve it. No paid signing account is required for the local development
permission flow. swiftGuard uses authorization to read network identity, never
starts coordinate updates and does not record geographic locations.

Permission denial/restriction, a failed native read, or an unreadable connected
SSID is reported as unavailable observation rather than a synthetic intrusion.
Last-known inventory is retained as stale and **Monitoring incomplete** remains
visible. Other sensors continue, but WLAN changes during this gap are not
reliably detectable. Granting access in macOS Location Services allows polling
to recover; a denied permission is not repeatedly prompted or reset by the app.
The device-view observation status renders network names and other observation
messages as plain text rather than interpreting them as markup.

| Observation | Requested polling interval | Acquisition timeout |
| --- | --- | --- |
| USB | Event-driven + 30 seconds; 2 seconds on native failure | 10 seconds |
| Bluetooth | 5 seconds | 10 seconds |
| Wi-Fi | 10 seconds | 20 seconds |
| Power | 5 seconds | 10 seconds |

These values describe the adapters, not a maximum time from physical contact
to response. The configured incident grace period starts only after the app
accepts an observation as a trigger.

At startup and after re-enabling a sensor, the first successful snapshot
checks connected USB/Bluetooth/WLAN identities against saved approvals.
Unknown connected identities can trigger the normal incident pipeline
immediately if protection is active. Bluetooth pairings that are not connected
and nearby WLAN scan results do not count as connected devices. A connected
WLAN with an unreadable SSID cannot be checked against approvals; the native
adapter reports observation failure instead of publishing an unidentified
network as a confirmed change. Disconnected/off initial states are not
fabricated transitions.

Power alone uses a **quiet first reading**: the initial source and charging
state do not trigger an incident. Later, only switching between battery and
external power triggers an incident, identifying whether the charger was
plugged in or unplugged. Percentage, charging-state and battery-presence
changes alone do not trigger incidents. AC and UPS both count as external
power; transitions between them only refresh the displayed status.

A saved global pause survives restarts. On resumption, the app discards
in-flight paused acquisitions and requests fresh readings, checking identities
again even if they remained connected. Changes during a disabled interval are
not reconstructed as a fictional event sequence. A failed acquisition retains
stale inventory and reports an error, not an empty success. Enabled sources
awaiting a first result show **Loading sensor data**, with their names, rather
than an immediate failure or a premature healthy state. A real failure or
acquisition timeout changes the status to **Monitoring incomplete** and names
the failed sensor. Sensor tiles expose loading, unavailable and ready states
with text and color. Valid readings can trigger incidents immediately, independently of slower
sensors. The loading display does not create a security grace period.

### Initial setup is not automatic approval

Without a configuration file or its Keychain entries, swiftGuard starts
globally paused and shows **Setup required** in the main window. Acquisition
remains available to review connected devices. The user explicitly chooses
approvals in Devices, checks sensors/responses, and confirms **Finish setup
and enable**. No bulk approval occurs. Unknown identities may immediately
trigger the selected response after activation.

Setup completion and activation are saved together in authenticated settings
before arming. Ordinary preference edits and approvals do not finish setup;
global shortcuts cannot bypass it. Authenticated configurations
without a completion flag retain their saved activation state.
Cancellation or a failed save does not arm protection.

Missing settings with surviving configuration Keychain entries, malformed
settings, and an empty existing document block startup rather than entering
a fresh paused setup. This is not a tamper-proof installation counter:
an attacker able to remove all configuration and credential evidence, or
modify the app, can defeat a user-level first-setup marker. There is no
root record of **device-review completion**. The production helper's
[root-protected enrollment of the app's public key](#what-production-authenticates-in-order)
is a different operation and does not attest that devices were reviewed.
Monitoring cannot protect the boot interval or an app that has not started.

```mermaid
flowchart TD
    A["Verify configuration and Keychain state"] --> B{"New or unfinished setup?"}
    B -->|yes| C["Paused: review devices, approvals and responses"]
    C --> D["Explicit finish confirmation and durable activation"]
    B -->|no| E{"Saved protection state?"}
    E -->|paused| F["Stay paused until explicitly resumed"]
    E -->|active| G["Fresh sensor readings"]
    F -->|resume| G
    D --> G
    G --> H["USB / Bluetooth / WLAN: check connected identities"]
    H --> I{"Unapproved identity?"}
    I -->|yes| J["Normal incident and configured response"]
    I -->|no| K["Continue monitoring"]
    G --> L["Power: quiet initial source and charging state"]
```

Approvals are stored separately from event history. USB matching uses observed
vendor/product and serial when available, independently of bus location.
Devices without serial numbers are matched by vendor/product only. Bluetooth
approvals match the reported name, address, vendor and product IDs, serial
number and device type. If those attributes change while a device remains
connected under the same name and address, swiftGuard reassesses the new
identity through the normal approval and incident policy; loss of a previous
dead-man-switch identity is also evaluated. Wi-Fi uses the visible exact SSID.
These reported attributes are device or network claims, not cryptographic
authentication, and can be spoofed.

**Two identical sticks illustrate the trade-off.** Different reported serial numbers permit separate approvals. With the same vendor/product identifiers and no serial, the policy intentionally covers both sticks; attaching the second need not raise an unknown-device alarm. Remembered rows are a presentation convenience, not extra grants. A dead-man switch instead designates an identity whose **loss** matters; its presence is allowed, and the configuration does not permit the same identity to be both a regular approval and a switch.

Equivalent display identities with the same approval and dead-man-switch state
share a device-panel row, preferring a connected entry.
**Clear remembered devices** hides only disconnected rows without approval or a
dead-man switch and persists that display filter. Reconnection or a policy
assignment restores visibility. Neither grouping nor clearing changes sensor
inventory, authorization or event history.

Bluetooth has no blanket “same model” rule. A normal reconnection with the same approved attributes does not become an unknown device simply because time passed. An actual dead-man disconnection is a separate event. If macOS later reports different or less complete identity attributes for the same hardware, the previous approval may no longer match. This deliberately favors re-evaluation over silently transferring trust. Conversely, identical observable attributes are not proof that the hardware is identical.

**Evidence:** [`default_sensors` and `ProtectionModel`](src/swiftguard/core/protection/model.py), [`same_approval`](src/swiftguard/core/protection/devices.py), [`decode_preferences`](src/swiftguard/core/storage/preferences.py), [acquisition and timers](src/swiftguard/core/protection/monitor.py), [USB parsing](src/swiftguard/core/protection/usb_inventory.py), [device presentation](src/swiftguard/presentation/pages/devices.py), [USB adapter](src/swiftguard/core/platform/usb_notifications.py), [CoreWLAN reader](src/swiftguard/core/platform/wifi.py), [startup](src/swiftguard/tests/core/protection/test_startup.py) and [Bluetooth replacement regressions](src/swiftguard/tests/core/protection/test_bluetooth_identity.py).

The security-relevant authorities are separate:

| Asset or decision | Authority | What is *not* authoritative |
| --- | --- | --- |
| Sensor selection, approval, dead-man switch, desired response | Authenticated user configuration and current protection model | A display row, history entry, device label or attached volume name |
| Whether this incident may still be defused; which response it requested | Incident ID, captured rule and monotonic deadline | Current preferences, a late callback or an earlier successful authentication |
| Who may speak for the installed app/helper | macOS kernel and code-signing checks, administrator-approved pins, enrolled request key | UI status light, process name, PID alone or knowledge of the protocol |
| Which files a worker may operate on | Verified account, compiled rules, fresh scope and opened filesystem objects | The path picker, a prior access probe, a runtime estimate or Full Disk Access alone |
| Whether a mutation ID has been reserved | Root-controlled journal | SQLite, an SMTP notification or the client guessing from a timeout |
| What was observed or reported | UI state and asynchronous event history | Approving devices, proving physical erasure or guaranteeing alert delivery |

## 3. Incident and response lifecycle

```mermaid
flowchart TD
    A["Observed unapproved change"] --> B["Capture incident, rule and monotonic deadline"]
    B --> H["Queue history snapshot"]
    B --> C{"Incident outcome"}
    C -->|defused before deadline| D["No expiry response"]
    C -->|deadline expires| E["Publish response requested"]
    E --> F["Request local response"]
    E --> G["Request optional notification"]
    E --> I["Queue history record"]
```

Local response and notification start concurrently; history is independent.
Before a selected power action, the app may briefly wait for that incident's
notification as described below.

1. If protection is active and no incident is already active, an unapproved change creates a UUID and immutable trigger/rule/simulation snapshot. Shredding enablement, selected paths, force option and developer-live consent are also captured for that incident.
2. The configured grace period is 0–120 seconds. The lifecycle uses a monotonic deadline, not a count of timer callbacks. Additional observations are recorded but do not reset or extend the deadline; later rule edits do not rewrite the incident snapshot.
3. Defusing before expiry prevents its response. If authentication is enabled, native authentication must succeed for that incident before the deadline; a late result cannot defuse it. Pausing prevents new incidents but does not cancel an already running countdown. The pause state is saved in encrypted settings and restored on the next launch.
4. On expiry the app publishes **requested**, then starts the local response and, independently, any configured notification. Neither waits for a SQLite commit. The Qt event loop drives expiry: if it is blocked, work cannot run until it resumes, even though elapsed time is reconciled correctly.
5. A new incident, timeout or shutdown retires outstanding tracking. Late callbacks cannot authorize a later incident or overwrite its result. Retirement prevents later sequential dispatch but cannot undo a command already sent to the helper.

The session stores the incident's file selection, force option and live consent
in a frozen `ResponseSelection`. Disarming developer live actions revokes that
snapshot's pending consent; rearming does not upgrade an existing incident.

Setting the wall clock backwards or forwards does not reset this monotonic
deadline. On macOS, the incident clock uses `mach_continuous_time`, which
includes system sleep. If the deadline expires during sleep, the app requests
the response when the event loop resumes; actions cannot run while the machine
is asleep. Process termination, a blocked event loop or a compromised OS
remain outside this timer's guarantees.

### Authenticating the person at the Mac

Opening/exiting and incident defusal have separate authentication settings; both are off on a fresh setup. The defusal setting also requires authentication to pause protection or disable sensor monitoring. Enabling sensors requires no authentication. Each challenge uses a new macOS `LAContext`. The Touch ID option allows system password fallback; with biometrics off, the app requests a passcode-bound check. An error, cancellation, result for another challenge or success after expiry cannot defuse the incident. The app never receives the password or biometric data. UI authentication does not prevent OS-level process termination.

A separate, opt-in critical-settings policy authenticates access to response
actions, email/webcam selection, SMTP settings, countdown timing and audio,
shredding and force-close switches, and device approvals or dead-man switches.
Approvals from event history use the same policy as the devices page. Opening the
file/folder selection panel requires the same authorization, not a challenge
for every edit inside it. SMTP text fields remain read-only until authorization
succeeds; an input that triggers a renewed challenge must be repeated afterward.
Other controls return to their saved values while the challenge is pending.
Denial, shutdown or changed configuration, device state
or incident state invalidates the pending edit. Success grants a fixed
two-minute settings session measured with the sleep-inclusive monotonic clock;
further edits do not extend it. Hiding the main window, leaving the application
cluster, an incident or expiry revokes access and closes the selection panel.
Late selection results cannot change the settings after revocation.
Authentication prompts and owned dialogs do not themselves revoke access.
Disabling the policy still requires a fresh authentication. The policy defaults
to off when its preference is absent.

### Local action sequencing

```mermaid
flowchart TD
    A["App connects: LOGIN and STATUS"] --> B{"Shredding selected?"}
    B -->|yes| C["Helper reserves SHRED request ID"]
    C --> D["Drop credentials and run filesystem worker"]
    D --> E["Return completed and failed target indices"]
    E --> F["App reports outcome and delivers confirmed paths to GUI"]
    C -->|failure or unknown| F
    D -->|failure or unknown| F
    F --> G["Wait at most 500 ms for GUI acknowledgement"]
    B -->|no| H{"Power action selected?"}
    G --> H
    H -->|yes| N["Wait up to 20 seconds for incident notification"]
    N --> I["Helper reserves separate power request ID"]
    I --> J["Submit macOS power command"]
    J --> K["Report submitted, failed or unknown"]
    H -->|no| L["Skip power command"]
```

When shredding is enabled it is attempted **before** the separately selected
power command. A failed or uncertain shred does not, by itself, prevent an
attempt to submit that distinct power command. If the connection is lost,
reconnection is for the separate power request, not for replaying SHRED.
Unsupported force mode is not silently downgraded. **Log only** skips the
power command but may still run explicitly selected shredding.

The 500 ms delivery wait is bounded: a busy or unresponsive GUI cannot block
the power request indefinitely. If interruption or power transition occurs
before persistence, the selection can remain stale. Only confirmed completed
top-level targets are removed from the selection; failed and unconfirmed
targets stay, including targets with an unknown outcome and no completion
evidence. No filesystem scan is used to infer success.
Cleanup is restricted to targets in the originating request that are still
selected; it cannot remove an unrelated target added during execution.
Confirmed cleanup does not require an open settings-authorization session,
but a configuration failure still blocks its save.

The app's overall local-response deadline is **205 seconds**. Its SHRED
exchange allows **125 seconds** with or without force, the optional notification
wait allows **20 seconds**, and the separate power exchange **20 seconds**.
The helper's power subprocess has a **15-second** budget. These are bounds
at different layers, not a promise of
completion; cancellation, a disconnected client, a blocked OS call or system
power transition can interrupt work.

The 205-second coordinator timeout starts with response submission, not with
the first physical change or the beginning of the grace period. It bounds
response tracking; it is not a guaranteed wall-clock deadline for the Mac to
power off. Qt must deliver timeout callbacks, and retirement cannot reverse a
command already dispatched. The incident countdown and notification wait use
the sleep-inclusive macOS clock; the response coordinator uses a separate
`time.monotonic` deadline. Do not assume all layers count sleep identically.

### Result meanings

| Result                   | Meaning                                                                                                             |
|--------------------------|---------------------------------------------------------------------------------------------------------------------|
| `requested`              | The application handed off a response; nothing is confirmed yet.                                                    |
| `executed`               | An explicit completion was reported for the relevant component. For files, read the per-target results: a failed directory can contain already modified children. |
| `submitted`              | A power command was accepted/submitted, **not** proof the Mac slept or shut down.                                   |
| `unknown`                | An action may have partially run or its outcome was lost; do not automatically retry.                               |
| `failed` / `unavailable` | The app could not complete or access the requested path; a timeout is not proof that an external action was undone. |
| `interrupted` (history)  | A persisted incident lacked a terminal result when the app reopened. This is a recovery classification, not a fresh observation of what ran. |
| `skipped` / `simulated`  | The action was deliberately skipped or previewed without real execution.                                            |

Shredding and power have separate results. A recorded event, selected action,
successful socket connection or expired countdown is not evidence that a
destructive or power action completed.

**Evidence:** [incident lifecycle](src/swiftguard/core/protection/incident.py), [native authentication](src/swiftguard/core/platform/authentication.py), [session snapshots](src/swiftguard/presentation/app/session.py), [response tracking](src/swiftguard/core/protection/responses.py), [`HelperService._execute`](src/swiftguard/core/platform/helper.py), [incident tests](src/swiftguard/tests/core/protection/test_incident.py).

## 4. Notifications, camera and independent work

If the captured rule requests email, the app snapshots SMTP settings and
presentation context at expiry. Mail is **not held until the helper finishes**:
it can describe a request or live test but cannot assert verified local
execution merely because a response was dispatched.

If the user enabled the camera option for the incident, the app attempts to
capture an image of the person in front of the Mac using an available camera,
such as the built-in FaceTime camera. The app cannot verify that the person
in the image is the attacker. Capture happens before that email is submitted.
Enabling the option can request undetermined camera permission. On normal
monitored startup, a saved webcam selection can also start that consent flow.
Alarm-time capture checks an existing grant; it does **not** open a permission
dialog. Capture has an approximately 800 ms warm-up
and a six-second deadline. Failure, denial or timeout is recorded and the email
can proceed without the photo. The image is kept in memory, scaled and encoded;
shutdown cancels pending capture and prevents a late send.

SMTP is a separate process: one job runs at a time with up to eight queued
jobs. Each active job has a 30-second execution deadline, starting when its
worker launches, and ten-second socket timeouts. Time waiting in the queue is
not included in that worker deadline. The local EHLO hostname lookup is limited
to two seconds, with a loopback address literal as fallback; some mail servers
may reject it. Mail-server DNS resolution still uses the system resolver and
the overall deadline.
Credentials are passed via stdin, not command-line arguments. TLS and STARTTLS
verify certificates and hostnames; STARTTLS does not fall back to plaintext,
and explicitly selected unencrypted SMTP sends credentials and messages in
plaintext, with a warning in settings. Authentication remains required.
Failures are surfaced without automatic retry. Server **acceptance is not final
delivery**. Even with TLS, the recipient and mail service can retain incident
details and images beyond local retention. Transport TLS is not end-to-end
mailbox encryption.

After shredding and before dispatching a selected power action, the app waits
for this incident's camera-and-email work to finish, but for at most 20
additional seconds. If it already finished, no wait is added; if email is not
selected, there is no notification wait. The wait includes any remaining
camera capture and SMTP queue/send time, uses a sleep-inclusive monotonic clock,
and does not block the GUI. Failure or timeout does not prevent power dispatch;
after the limit, power can still interrupt capture, mail or network connectivity.
Retiring the response prevents a power request that has not yet been sent.

### Understanding the additional wait

The 20 seconds is neither an extra shredding allowance nor a guaranteed SMTP
delivery window. Its timer starts when the local pipeline is ready to send
power, after any shred result handling and required reconnect. Completion is
correlated with the incident identifier; another incident's mail result cannot
release this wait. Validation errors, queue rejection and transport failures
also finish notification tracking, rather than waiting for an impossible send.

The following times are illustrative, not measurements. They assume the local
pipeline becomes ready for power at the listed time, measured from response
submission:

| Local pipeline ready for power | Notification terminal result | Behavior |
| --- | --- | --- |
| 40 s | SMTP accepted at 12 s | No notification wait; proceed at about 40 s. |
| 5 s | SMTP accepted at 14 s | Wait about 9 s, then proceed. |
| 5 s | Still queued or running at 25 s | The 20 s wait expires; proceed without confirmed notification completion. |
| 5 s | SMTP configuration failure already reported | No remaining notification wait; proceed despite failure. |

Only an email-enabled incident enters this notification workflow. The camera
option supplies an image for that email; it is not an independent photo-only
evidence recorder. **Log only** has no power dispatch to postpone, although
explicitly selected shredding and email can still run.

History writes, audio and monitoring acquisition are independent of the
local response. History persistence is asynchronous and can lag or fail;
a UI event is not proof of a durable record.

## 5. Helper trust and protocol

```mermaid
flowchart TD
    A["GUI process"] -->|verify socket path and root peer| S["Local Unix socket, mode 0600"]
    S --> K["Kernel peer UID/GID and audit token"]
    K --> P{"Service entry point"}
    P -->|development| D["Trust verified user identity; apply fixed safety rules"]
    P -->|production| V["Require approved trust, pinned app and signed requests"]
    D --> J["Reserve mutating ID in durable journal"]
    V --> J
    J --> X["Dispatch allowed action"]
    X --> F["Filesystem worker: drop groups, GID and UID before exec"]
    X --> M["Fixed macOS power program"]
```

Protocol version 2 frames strict UTF-8 JSON with a four-byte big-endian
length, up to 65,536 bytes per frame. The production signing envelope has
its own version (1) and a 32,000-byte request-payload limit. Exact integer
fields do not accept JSON booleans. The client checks the root-owned socket ancestry,
socket properties and server UID. The helper checks kernel peer credentials
and matches the service's verified user identity. In production, the app also
authenticates the pinned helper, and the helper verifies the pinned app and
signed requests. The helper repeats the full app verification for every
connection and request within an eight-second budget; an expired check is
denied, never skipped. This is a local Unix socket, not TCP or an encrypted
transport. An authenticated socket can be delegated; root and a malicious
administrator are outside this boundary. In development, other processes
trusted by the same-user identity are also outside it.

The app's Keychain holds a storage root from which separate configuration and
history keys are derived. In production, a separate nonextractable software key
is used to sign helper requests; it is not derived from the storage root.
Production uses P-256 ECDSA signatures on challenge- and sequence-bound requests.
Responses are not separately signed, and neither direction is encrypted by the
protocol. Filesystem
permissions and kernel peer credentials remain part of the transport boundary.

The app checks the helper at startup, on request and every 60 seconds while
the session is active. Checks do not overlap; the dedicated health-only
connection may be reused within the limits described below. Background checks
retain the previous indicator until a result arrives. An unavailable helper
also produces a main-window notice. A green status reflects the last completed
check, not proof that the service is reachable at this instant: a failure can
occur between checks.
Each actual response performs fresh connection and status checks and reports
failure if the helper is unavailable; that does not make up for a missed action.

There are at most eight simultaneous connections and 256 requests per
connection; mutating actions are serialized. Initial login and frame transfer
have five-second bounds, and ordinary established connections have a 30-second
idle read limit. An authenticated LOGIN may explicitly select health-only
mode: after LOGIN, that socket accepts only STATUS, VERSION and LOGOUT,
with a 90-second idle limit and ten-minute lifetime. It cannot be upgraded
to an action-capable connection. In production, full request identity and
signature checks remain mandatory. Fixed internal rules determine safety limits
and filesystem scope; GUI arming does not change these rules.

### Development and production profiles

Default and production helper builds omit the development service entry point.
It is compiled only with the explicit Cargo feature `development-service`,
which the development installer enables; production builds pass
`--no-default-features`. The installer trusts the initiating checkout until
capture; see the helper README for its approval boundary.

* **Development / `--serve-development`:** trusts the service's verified
  non-root user identity, not a particular executable. Processes of that user
  can request allowed operations. This remains a real privileged service,
  not a simulation.
* **Production / `--serve`:** requires the fixed root-protected trust record,
  verified installation and approved console user. The helper authenticates
  the pinned app and its signed requests; missing or invalid trust fails closed.
  Production never falls back to same-user development trust.

GUI configuration controls do not prove that a request came from the GUI.
A malicious same-user process can
imitate protocol requests in this development model. The helper still applies
ownership, path, resource and replay checks independently.

At startup, the helper obtains the active console user from macOS
SystemConfiguration and cross-checks UID, primary GID and home against passwd
and local OpenDirectory records. The home must be a local directory directly
under `/Users`. These values are not supplied by the GUI, a request or an
environment variable.

The user identity is fixed for that daemon instance. Logging out or switching
users does not transfer its authority or waive any production code or key
checks. In production, the root-protected trust record binds the service UID,
app CDHash, canonical app and helper paths, and signing profile. The **app**
carries the expected helper CDHash. A daemon restart rechecks the console
user against the approved UID; restarting alone does not authorize another user.

Production packaging must keep imports sealed and exclude user-writable scripts,
plugins and environment-injected code. Signing or pinning an interpreter alone
does not authenticate its mutable Python program.

### What production authenticates, in order

1. The client checks the fixed socket path and root peer. For production it binds macOS dynamic-code, runtime and on-disk signature checks to the connected helper's kernel audit token and pinned identity. A matching filename, PID or release string alone is not enough. Before offering its challenge, the helper checks the app's kernel UID/GID and audit token, runtime flags, approved executable path and exact dynamic CDHash, then rechecks runtime flags. This admits a challenge only, not a session.
2. The helper generates a fresh 32-byte challenge. The app uses a **software P-256 private key requested as sensitive and nonextractable** through Security.framework. The signature covers a protocol-specific domain, challenge, exact sequence and request payload bytes, using ECDSA/SHA-256. It is not a shared password, Secure Enclave attestation, a TLS handshake or encryption.
3. The first signed command is `LOGIN`. Before enrollment or dispatch, the helper performs the full fresh peer verification, including the immutable installation tree, static certificate flags/entitlements and strict nested signatures. Unlike the previous handshake, this disk verification is not also run before the challenge. A pinned live process whose bundle is invalid or mutable can therefore reach the bounded envelope parser, but cannot obtain a session or enroll a key without passing full verification. On first enrollment the helper additionally requires a root-controlled, per-user administrator permit before persisting the **public** key. Subsequent logins require the enrolled key; interrupted or contradictory enrollment state is not silently repaired. Enrollment is not the same as the user's first-run device review.
4. For subsequent requests the helper verifies the signed frame and sequence, rechecks native peer identity, enforces session restrictions and authorizes the command against the current policy. The app requires matching release version/build at login. Replies are validated for schema, request correlation and permitted outcomes; **they are not separately signed**. No direction is encrypted at the protocol layer. Local OS isolation remains essential.

### Replay protection and journal

Every request has a 32-character lowercase hexadecimal ID. For journaled
actions, the helper reserves it in a root-controlled journal and completes
`sync_all` plus macOS
`F_FULLFSYNC` **before dispatch**. A duplicate is rejected after restart as
well. This is **at-most-once dispatch**, not exactly-once completion: a crash
after reservation may mean the action did not start, and a lost reply does
not establish what happened. Do not retry an uncertain operation automatically,
including by inventing a new ID.

The journal retains at most **300,000 IDs**, approximately 9.9 MB of file
content in the 33-byte record format. This is a record-count limit,
not an additional independent byte limit; filesystem allocation and the
in-memory ID set require additional space. Existing IDs are preserved.
`LOGIN` and `STATUS` report
capacity, usage, remaining slots and a warning at 10% remaining or when
poisoned. Exhaustion blocks journaled actions. A write/flush failure poisons the
journal; corruption can prevent startup. There is currently **no safe reset or rotation**. Never replace it with an
empty, older or truncated journal. Monitor capacity and plan any future compatible migration
that preserves every ID. See the helper README for the administrative
inspection and backup procedure.

All requests carry an ID, and duplicates on the same connection are rejected
using an in-memory set. `LOGIN`, `VERSION` and `STATUS` are read-only and do
**not** consume persistent journal slots; the same read-only ID can therefore
be used again on a new connection. `LOGIN` opens the protocol session after the
OS-level peer check. In production its signed request also proves possession
of the enrolled key; it is not a password login.
The implemented periodic status checks therefore do not fill the journal.
Every live client connection also requires LOGIN release version and build
to match the app exactly; missing or mismatched fields close the connection
before actions. LOGIN, STATUS and VERSION carry the shared release metadata,
not the internal Cargo crate version. The app queries VERSION only on its
first successful health check per session. This diagnostic cache does not
cache native identity verification, LOGIN compatibility, capabilities or
action authorization; the exact binary pins remain mandatory.
`SHRED`, `HIBERNATE`, `SHUTDOWN` and permitted `EXIT` requests reserve IDs.
`PERMISSIONS` and `PRIVACY_ACCESS` retain authentication and connection-local
replay checks but do not consume persistent journal slots.

### Health and privacy probes: what can be reused

The filesystem worker's privacy probe attempts to open fixed protected
directories under the verified home without reading or listing their contents.
`accessible`, `denied` and `unavailable` are distinct results. A successful
probe is evidence of access to a probe location at that instant, not proof that
every selected file can be processed. Full Disk Access is a macOS privacy
permission: it does not change the worker's UID or override helper policy.

Explicit privacy checks log monotonic durations for authenticated connection
setup, the fixed privacy probe and the overall operation. The privacy flow
validates readiness and capabilities from its fresh authenticated `LOGIN`
reply instead of sending an additional `STATUS` request. It does not reuse
periodic health samples. Regular health polls run every 60 seconds on a
dedicated health-only connection owned by one worker/event loop. The first
check validates fresh authenticated LOGIN health; later checks send STATUS,
retaining full helper-side app identity verification, signed sequence checks
and fresh readiness/capability validation for every request. The client
authenticates the helper natively at each connection establishment, not by
trusting its name or PID. Transport rotates nine monotonic minutes after
connection setup begins or after 16 probes, leaving a margin before the
helper's ten-minute limit, and closes after 75 seconds without work. Failed
exchanges are not replayed; a later probe may establish a new authenticated
connection.
Closing the service wakes the worker for asynchronous cleanup. Action flows
use separate connections and retain their own fresh capability checks.
Explicit privacy probes may reuse one dedicated authenticated socket on its
owner worker/event loop for up to ten monotonic seconds after login and
16 probes, with idle closure after ten seconds. These bounds are below the
server's idle and frame limits. Every use still sends a fresh signed,
sequence-bound request and runs the full client-identity and access checks.
Only connection setup is reused, not a prior access decision. New connections
validate current login evidence; failed exchanges are not reconnected and
replayed, and denied, unavailable or invalid results retire the socket.
Service shutdown suppresses late callbacks and wakes idle retirement without
blocking the UI. Other helper operations do not share this socket.
The app's native helper-identity verification and Keychain signing each use
a separate single-operation worker. Callers wait up to five seconds for a
busy worker, subject to their enclosing deadlines. An in-flight native
operation retains its slot after cancellation until it finishes. Timeouts
remain failures; the wait does not replace or relax verification.
The picker also logs DEBUG time to receipt of the access result and to the native
dialog call, including any wait for application activation. These diagnostics
contain no selected paths, signatures or key material. The native-call marker
does not establish when macOS first paints its dialog. Timing does not bypass
identity, signature, access or fail-closed checks.
Further diagnostic stages separate client-side signing/envelope creation
from request round trips, and server-side signature/schema validation from
native client identity verification and dispatch. The round trip includes
server work. Successful timing-only helper events use the system-log DEBUG channel, not
unconditional stderr output; only fixed
command/phase names, durations and success flags are added.
Each helper `identity_timing` record aggregates one check's stage, process-local
number, total duration, concurrency snapshots and immutable/signature phases.
Static-code copying, metadata checks and Apple's strict validation are measured
separately. Subphase times overlap their parents; unexecuted phases are `na`.
The numeric static-validation status and fixed failure phase distinguish a
native rejection from a cooperative deadline after the native call returns.
Successful records are DEBUG; failures retain their timings at NOTICE priority.
They omit paths and identity material and do not cache or replace verification.

The first signed LOGIN byte may wait 25 seconds after the challenge, matching
the client's existing 5-second native authentication, 10-second challenge/key
setup and 10-second request signing/exchange limits. This extends pre-LOGIN
occupancy for a dynamically admitted client; the connection cap remains eight.
After the first byte the frame must still finish in five seconds, and every
full identity check retains its eight-second cooperative deadline. Later idle,
health lifetime, unsigned initial waits and action limits remain unchanged.
Both native PKG and alternative installers select launchd `ProcessType=Standard`;
background scheduling can otherwise push strict validation over its budget.

### Installed binary identities

Production artifacts use a dedicated self-signed Code Signing certificate,
not ad-hoc signatures (`certificate_pinned_v1`). Authorization also requires
exact app/helper CDHashes, kernel audit-token checks, root-protected
installation, runtime/hard/kill enforcement
and helper Library Validation remain required. Static profiles reject ad-hoc
signatures. The app-only library-validation exception remains explicit and is
narrowed by a Library Load Constraint in the app signature: besides macOS
system libraries, dyld loads only code whose CDHash matches a bundled library
or plug-in. A copied bundle therefore cannot load a planted library, and the
release audit checks the constraint against the bundled files.
The certificate's name is self-asserted; it provides no Apple-verified publisher,
Team ID, notarization or automatic Gatekeeper acceptance. Code-signing trust is
restricted to the build user's domain, not distributed to other users. Updates
still need an administrator-approved matched app/helper/manifest installation.

The helper resolves its own executable through the kernel's `proc_pidpath`.
At production startup and privileged installation verification, it reads its
own kernel CDHash and signing status through `csops(0, ...)` and requires the
protected disk image to match that hash and the strict helper signature
profile. Live signing status is checked before and after static validation.
This detects a mismatch between running and installed code; it does not
replace the installer manifest or the app's approved helper pin.

The helper is installed as `/Library/PrivilegedHelperTools/swiftGuardhelper`,
with executable/display name `swiftGuardhelper` in its signed Mach-O Info.plist.
Bundle identifier and launchd label are `dev.lennolium.swiftguardhelper`.
The client, trust record and daemon use this fixed path. Install matching app
and helper releases; uninstallation targets the same fixed path. Full Disk
Access may require manual approval. No TCC state is automatically changed;
neither the metadata nor its displayed name establishes access.

**Evidence:** [client transport](src/swiftguard/core/platform/helper_client.py), [peer verification](src/swiftguard/core/platform/helper_identity.py), [client signing](src/swiftguard/core/platform/helper_signing.py), Rust [trust record](src/swiftguardhelper/src/trust.rs), [identity](src/swiftguardhelper/src/identity.rs), [enrollment and signatures](src/swiftguardhelper/src/signing.rs), [server dispatch](src/swiftguardhelper/src/server.rs), [journal](src/swiftguardhelper/src/journal.rs) and [helper operations guide](src/swiftguardhelper/README.md).

## 6. Shredding and forced app closure

Shredding is optional and requires app selection and the helper's fixed checks.
The helper is root, but the filesystem worker permanently drops supplementary
groups, GID and UID **before exec** and works as the verified user.
Consequently, root-only and other-user files are deliberately unsupported.
The app stores selected paths, not directory inventories. The worker traverses
their current contents when SHRED runs, including files and subdirectories
added or edited since selection. All traversal and resource limits still
apply; changes during execution can leave a target incomplete.

Fixed limits are **32 selected top-level paths**, **256 total entries**, depth
**64**, and **1,073,741,824 bytes (1 GiB)** for the aggregate request, not per file.
A selected folder is one top-level path; its nested folders and files count
toward the 256-entry limit. More than 32 children therefore do not by themselves
exceed the path limit. The limits are compiled into the helper, not editable
through a policy file or GUI controls.

Selected paths must be within the verified user's home or eligible mounted
volumes under `/Volumes`. The helper recognizes direct local mounts, not
whether their hardware is physically removable; a mount under `/Volumes`
is not automatically approved. Known system-volume devices and root-filesystem
aliases are excluded. Home and volume roots themselves, sensitive system
directories and `.app` bundles are not permitted shredding targets.
The directory names `System`, `Library`, `Applications`, `private`, `usr`,
`bin`, `sbin` and `dev` are conservatively blocked case-insensitively at
every depth, including inside an otherwise ordinary user-selected folder.
A parent containing a protected descendant fails preflight or is reported
incomplete; it is never reported as completely shredded.

The helper refreshes eligible mounts for each filesystem request, so a newly
mounted eligible volume does not require a restart. It verifies the actual
mount point, local-filesystem flag, device and filesystem identity against
the worker's opened descriptors; an old authorized pathname alone cannot
grant access to a replacement mount. Required system-volume checks fail
closed. More than **32 eligible volume roots** also fails closed; this is
a separate bound from the 32 selected top-level paths.

Files must still belong to the user. Symlinks, special files, hard-linked files, other owners,
cross-device recursive traversal, duplicate or overlapping selections are
rejected or treated as incomplete as appropriate. Descriptor-relative,
no-follow operations, ACL checks and identity checks reduce path substitution
risks. A preflight file explicitly releases its advisory lock during cleanup,
including on failure; it need not wait for an inherited duplicate descriptor
to close. This prevents a stale lock, not concurrent activity by a malicious
process running as the same user.

```mermaid
flowchart TD
    A["Validate request, paths and budgets"] --> B["Per-target preflight: owner, access, metadata"]
    B --> C{"Force selected?"}
    C -->|yes| D["Best-effort holder scan and eligible app termination"]
    C -->|no| E["Fresh locked preflight"]
    D --> E
    E --> F["Exclusive rename to private sibling quarantine"]
    F --> G["Overwrite, synchronize and verify final pass"]
    G --> H["Unlink files; remove directories bottom-up"]
    H --> I["Report completed / failed indices"]
    F -->|failure| R["Attempt exclusive restore; report incomplete"]
    G -->|failure| R
    H -->|failure| R
```

Each selected target is handled independently. Unsafe children can be skipped
while other safe children and targets are attempted; a partially processed
folder remains incomplete. Per-target results refer to the original request by
index and are validated by both helper and app. No target is automatically
retried after uncertainty.

**Selection order is execution order for top-level targets.** The app captures
the displayed order when the incident starts and sends that ordered selection
to the worker. Reordering during an existing countdown affects future
incidents, not the current snapshot. Each target is attempted in turn; failure
can leave it incomplete while later targets are still attempted. The UI does
not specify a priority order for individual files inside a selected folder.

After preflight, a selected top-level item is exclusively moved to a random
mode-0700 `.swiftguard-quarantine-*` sibling. Identity is rechecked before
overwriting. Files below 100 MiB receive three random overwrite passes; files
at or above 100 MiB receive one. Writes are synchronized; size and timestamps
are checked, and the final pass is read back and compared using SHA-256.
Files are then unlinked and directories removed bottom-up. On ordinary failure,
the helper attempts to restore the remaining entry without replacing a new
item at the original name. Restoring a name cannot restore bytes already
overwritten. A conflict or interruption can leave an `item` inside quarantine
and requires manual recovery. Never blindly delete it.

The byte budget counts the selected file sizes, not the total bytes written
across passes. For example, a 100 MiB file consumes 100 MiB of the budget
but needs one overwrite pass and a final read-back, in addition to metadata
checks and synchronization. A smaller file needs three write passes and one
final read-back. Actual duration depends on file count, storage, permissions,
other workloads, sync costs and the per-target deadlines.

### Size and duration estimates

The selection window shows logical sizes rounded to whole units and rough
per-item and total durations. Names and estimates share a row without adding
height; very narrow lists can scroll horizontally rather than truncate the
estimate. The assumed work is:

```text
estimated seconds = overwrite-and-readback bytes / (50 × 1,048,576)
                  + regular-file count × 0.05

file below 100 MiB:   work bytes = logical size × 4
file at least 100 MiB: work bytes = logical size × 2
```

The multipliers include the overwrite passes and one final readback. The
50 MiB/s throughput and 0.05-second per-file allowance are fixed heuristics,
not measurements of the actual drive. For example, a single 100 MiB file
estimates about four seconds under these assumptions, before unmodelled
storage and synchronization delays. A total above 120 seconds
is flagged, but even a shorter estimate may exceed an individual target's share
or fail another fixed safety check. The metadata-only scan is limited to 32 paths,
256 entries, depth 64 and a cooperative three-second budget; unsupported or
inaccessible selections show an unavailable estimate rather than zero. It is
not the helper's authorization or safety validation, and filesystem changes can
make it stale: reopen the shredding window after changes to recalculate. A
five-second UI timeout reports a stalled scan, but cannot interrupt a blocked
OS call; only one scan runs at a time until that call returns.

A large regular file usually needs only a metadata lookup to obtain its size;
the estimator does not read its contents. A folder requires walking its entries,
so file count and slow filesystem calls matter more than aggregate size.
Logical size also differs from allocated disk space for sparse files and other
storage features. The GUI's best-effort metadata checks are not equivalent to
the helper's descriptor-relative execution checks. Estimates neither authorize
access nor guarantee completion or physical erasure.

### Why successful shredding is not complete media sanitization

**Traditional magnetic HDDs:** successfully overwriting the actual sectors
holding the data is an effective protection against recovery of that overwritten
data. NIST describes overwriting as typically hindering recovery even with
state-of-the-art laboratory techniques [2, section 3.1.1, p. 9]. The flash-specific
wear-levelling limitation below should not be generalized to every magnetic HDD.
However, a successful file operation alone does not prove that all original
sectors were overwritten: filesystem snapshots or copies, inaccessible remapped
sectors, and incomplete operations remain relevant. APFS snapshot and clone
limitations apply even when APFS is on a magnetic HDD. swiftGuard therefore does
not promise complete or universally unrecoverable deletion on HDDs either.

These are **best-effort logical operations**, not proof that all historical
copies have been erased. The filesystem and storage controller introduce
distinct limits:

* **SSD controller:** NIST SP 800-88 Rev. 2 explains that spare cells and wear
  levelling prevent ordinary host reads and writes from directly addressing
  every location that previously held sensitive data. Repeated overwrite
  passes do not overcome that limitation. Its discussion of sanitization scope
  also identifies risks from remapped blocks and overprovisioning when only
  part of a medium is sanitized [2, section 3.1.1, p. 9; section 4.2, p. 19].
* **APFS and backups:** Apple documents APFS cloning, snapshots and copy-on-write
  features [3]. Time Machine local snapshots can restore earlier file versions
  even when the backup disk is unavailable [4]. swiftGuard processes selected
  live paths; it does not enumerate or sanitize snapshots, clones, external
  backups or copies elsewhere. Overwriting that live path is therefore not
  evidence that those other versions disappeared.

Readback verification confirms the final overwrite through the current file
interface. It cannot inspect inaccessible flash cells or prove that no separate
copy survives. This is why the app reports logical completion rather than
"unrecoverable deletion," and why this paper makes no NIST conformity or
certified-sanitization claim. Device-level sanitization or cryptographic erase
has different scope and implementation requirements; swiftGuard's selected-file
shredding does not perform either.

Advisory locks and mode 0700 do not isolate against a
malicious process of the same UID holding descriptors; concurrent writes,
power loss or forced termination can result in partial modification.

### Force-close option: what "force shredding" means

The worker collects protected ancestor PIDs with macOS's minimal
`PROC_PIDT_SHORTBSDINFO` query, checking returned size and process identity.
This avoids requesting full records for root-owned ancestors such as `login`.
An ancestry lookup failure still disables forced termination. This does not
relax the full process-record, ownership, executable-path or revalidation
checks applied to actual termination candidates.

Force-close is off by default and captured at incident start. When enabled,
the unprivileged worker tries to identify apps holding selected files and sends
individual verified same-user app processes `SIGKILL`, **without a save
prompt**. Other unsaved documents in those apps can be lost. It excludes
system processes/locations, the GUI, helper, worker and their protected
ancestries. UID, process birth time and open file identity are rechecked.
It does not kill process groups or invoke a shell; protected, other-user,
command-line or unverifiable holders may remain. PID rechecking and `kill`
are not an atomic operation.

"Force" adds the holder scan and app termination step; it does **not** bypass
filesystem safety rules or make APFS/SSD erasure physically guaranteed. The whole
request shares a **1.5-second** cooperative scan/kill budget beginning at
worker start, including time spent before scanning. The worker polls for each
signaled process to exit for at most **100 ms**, within the remaining budget.
If time runs out or a holder cannot be safely identified, the worker continues
with its normal access and lock checks rather than waiting indefinitely.

### How the response options are presented

**Close file-blocking apps** appears beneath **Shred selected files** to identify
its scope: eligible user apps holding the selected files, not arbitrary apps
running on the Mac. The tooltip warns about forced termination without a save
prompt and possible loss of other unsaved documents. The
[response settings screenshot](docs/screenshots/05-responses-light.png)
illustrates these choices; the helper code, not the screenshot, defines
execution and permission checks.

### How the deadlines and budgets interact

These are maximum wait budgets, not estimated completion times or guaranteed
windows in which all selected files will be erased:

| Layer | Ordinary SHRED | Force SHRED |
| --- | --- | --- |
| Fixed helper limit | 120 seconds. | The same 120-second limit applies. |
| Helper parent | Starts the worker deadline before delivering its input and supervises it within the fixed limit. | The same deadline and supervision apply. |
| Worker | Reserves roughly one second for reporting, then divides remaining time between targets and files. | The same budget applies; holder checks also share the 1.5-second limit above. |
| App | Allows up to 125 seconds for the SHRED exchange. | Allows up to 125 seconds for the SHRED exchange. |

Ordinary SHRED has a parent limit of
120 seconds and an internal worker budget of about 119 seconds, both with and
without force. The GUI timeouts provide room for protocol
and termination handling; they are not extra time
granted to the worker. The parent allows up to one additional second to reap
a terminated worker. Actual startup, I/O, synchronization and scheduling reduce
usable time.

The worker recalculates a share of the remaining budget for each remaining
top-level target and, within a target, each remaining regular file. It is not
a throughput reservation or precise prediction: a large file can exceed its
share and be left incomplete even when another target succeeds. Cooperative
checks cannot interrupt an OS call already in progress. Parent termination,
disconnection or an incomplete reply can leave an unknown outcome and prevent
quarantine restoration. Neither the timeout nor a completed report proves
physical sanitization.

With three top-level targets and about 119 seconds remaining, the first target
initially receives roughly one third of that time, not the entire 119 seconds.
If it finishes early, the worker recalculates the share for the two remaining
targets. A large first target can therefore fail its share even if the rough
total estimate looks acceptable. Putting important files first affects attempt
order; it does not reserve a larger share or guarantee that they will complete.

**Evidence:** [policy limits](src/swiftguardhelper/src/policy.rs), [account and mount scope](src/swiftguardhelper/src/session.rs), [credential drop and worker supervision](src/swiftguardhelper/src/actions.rs), [preflight, overwrite and native regressions](src/swiftguardhelper/src/filesystem.rs), [quarantine](src/swiftguardhelper/src/filesystem/quarantine.rs), [file-holder checks](src/swiftguardhelper/src/holders.rs), [app-side estimate](src/swiftguard/core/protection/shred_estimate.py).

## 7. Storage, integrity and operational state

| Data | Current protection | Residual risk |
| --- | --- | --- |
| Preferences, including approvals, response settings, paths and SMTP credentials | Fernet authenticated encryption (AES-128-CBC and HMAC-SHA-256), keyed by an HKDF-SHA-256 configuration key derived from the existing `swiftGuard-key` Keychain root. `swiftGuard-hash` holds a BLAKE2b reference over the ciphertext. | Fernet rejects invalid tokens; the separate reference can also detect replacement with an older valid ciphertext **while the reference remains trustworthy**. Restoring both file and matching trust state is outside that guarantee. |
| Helper request key | Separate private signing key in the user's Keychain; signing uses a native key reference. The helper stores public enrollment material under root control. | Nonextractability is not proof that an authorized process cannot use the key. Neither enrollment nor a valid signature authenticates a peripheral. |
| Event history | Local SQLCipher-compatible SQLite file, mode `0600`; AES-256-CBC encryption and HMAC-SHA-512 authentication per database page. A separate HKDF-SHA-256 history key is derived from the existing `swiftGuard-key` Keychain root. Temporary storage stays in memory; rollback journal pages are encrypted. | Page authentication detects modification when a page is read, not deletion or replay of an older valid database. There is no independent history anchor or append-only guarantee. Identifiers, timestamps and incident details can reveal devices, networks and routines if the running app or Keychain root is compromised. SMTP passwords are not event fields. |
| Application and helper diagnostics | Private rotating user logs; the daemon uses macOS system logging for bounded diagnostics. | Operational evidence, not non-repudiation. Neither a log line nor a journal ID proves who physically caused a change. Treat exported diagnostics as potentially identifying. |

### Storage keys and database access

The existing `swiftGuard-key` Keychain item, account
`swiftguard@lennolium.dev`, stores a URL-safe base64-encoded random 32-byte
root. The app decodes and validates it, then derives two 32-byte keys using
HKDF-SHA-256. The fixed salt is `dev.lennolium.swiftguard.storage.v1`;
the distinct `info` values are `swiftGuard/configuration` and
`swiftGuard/history`. These public labels separate the uses of the root;
they are not additional secrets. The configuration key is base64-encoded
for Fernet. The history key is passed to the database codec before any
database content is accessed. Neither derived key requires another Keychain
item or is stored beside the encrypted files.

```mermaid
flowchart TB
    accTitle: Storage root, purpose-separated keys and encrypted files
    root["Keychain: swiftGuard-key<br/>random 32-byte storage root"]
    hkdf["HKDF-SHA-256<br/>salt: dev.lennolium.swiftguard.storage.v1"]
    configKey["info: swiftGuard/configuration<br/>32-byte configuration key"]
    historyKey["info: swiftGuard/history<br/>32-byte history key"]
    settings[("settings/swiftguard.enc<br/>Fernet authenticated encryption")]
    history[("history/events.sqlite3<br/>AES-256-CBC and HMAC-SHA-512 pages")]
    digest["BLAKE2b over settings ciphertext"]
    anchor["Keychain: swiftGuard-hash<br/>configuration reference only"]
    root --> hkdf
    hkdf --> configKey
    hkdf --> historyKey
    configKey --> settings
    historyKey --> history
    settings --> digest --> anchor
```

`apsw-sqlite3mc` supplies APSW with SQLite3 Multiple Ciphers; the app selects
its SQLCipher-compatible codec, requires page HMACs and configures
256,000 KDF iterations with SHA-512 for the codec's KDF and HMAC.
Temporary SQLite storage stays in RAM. The store uses DELETE-mode rollback
journals with encrypted page content, rather than a persistent WAL.
It retains the existing private-directory, file-permission and file-identity
checks. A journal left by an interrupted write is rolled back with the history
key before the directory watch starts, so that recovery is not reported as a
namespace change; journal pages that fail authentication stop the open. The startup reader and the writer's worker-owned connection use the
same derived history key; the writer still runs independently of protection
timing. Normal and development histories use separate files, not separate
Keychain roots. The production app does not import plaintext histories or
fall back to opening a database without a key.

Encryption protects the contents of a copied database from an observer
without the key; page authentication rejects modified pages when read. This
does not make the running app or a compromised user session a safe place to
hide keys or decrypted data. File sizes and filesystem metadata remain
visible, and the database has no independent deletion or rollback anchor.
The storage root is shared trust state: compromising it exposes both derived
storage keys, despite their purpose separation. The helper's signing key is
independent and does not decrypt these files.

### Integrity checks and failure handling

The configuration writer rechecks existing file and Keychain state under a nonblocking writer lock, publishes flushed ciphertext in a private directory, then updates its Keychain anchor. Disk and Keychain are **not one atomic store**. The first start writes default settings before the history opens. Before creating the storage root it puts a value derived from that root into `swiftGuard-hash`; if the start stops before the real reference is stored, the next start matches this value against the stored root and completes the first publication with it. A value that does not match the root is handled like any other inconsistent state. An interrupted commit or denied access can produce an integrity warning without a malicious edit. At runtime, a worker checks at most one snapshot at a time, nominally every ten seconds, against the last verified in-memory anchor; superseded results are discarded. It does not read the Keychain on every timer tick. Keychain dialogs at launch or after updates are macOS decisions, not a reliable count of keys or evidence of interference.

Unreadable or inconsistent settings at startup must not silently become trusted defaults. During monitoring the first current verification failure is latched: edits are blocked, and the last verified preferences remain in effect. The production emergency path for confirmed hash mismatch or loss of an established configuration attempts **one fixed sleep request**, independent of the unreadable rule. Ordinary I/O errors or denied Keychain access alone are not authorization for this action. It does not select shredding, camera or mail, and does not retry an uncertain sleep.

This mechanism protects settings, not application code. Source launches do not
enforce production code identity, and development and fixture sessions do not
run the production emergency sleep path. See the [configuration and explicit
reset reference](docs/reference/RUNTIME-REFERENCE.md#encrypted-configuration-and-explicit-reset)
for the distinction between investigating an inconsistency and deliberately
discarding configuration.

History is intentionally a different class of data. The bounded writer queue
reports a storage warning without delaying a response. If persistent history
fails at startup or during monitoring, the app also displays an integrity
warning and, in production, requests one fixed `HIBERNATE` through the
authenticated helper. That command requests `pmset sleepnow`; it does not
guarantee disk-only hibernation or a completed transition. Development and
nonmonitoring sessions do not send this request. Shutdown attempts
to drain the queue for a bounded time; a crash can lose pending writes.
Persisted unresolved incidents can be marked interrupted rather than resumed.
Editing history cannot legitimately create a device approval. FileVault
protects storage at rest; it does not give the running app an independent
tamper-evident audit trail.

**Cryptographic scope.** The current production request signature is classical ECDSA, not post-quantum; the protocol does not negotiate a session encryption key. Authenticated history encryption does not prove freshness after rollback: a separate trusted state anchor and a policy for indexes, journals, retention and recovery would be needed. The periodic configuration hash monitor covers configuration only, not the database.

**Evidence:** [key derivation](src/swiftguard/core/storage/keys.py), [settings writer and reader](src/swiftguard/core/storage/settings.py), [cipher and private-file setup](src/swiftguard/core/storage/history_file.py), [`ConfigurationIntegrityMonitor`](src/swiftguard/core/storage/integrity.py), [fixed emergency response](src/swiftguard/core/platform/integrity_response.py), [SQLite store](src/swiftguard/core/storage/event_store.py), [writer](src/swiftguard/core/storage/history_writer.py), [storage regression tests](src/swiftguard/tests/core/storage), [retention limits](src/swiftguard/core/config.py), [Keychain and permission guidance](INSTALL.md).

Application logs are private rotating files in
`~/Library/Logs/dev.lennolium.swiftguard/`, together with a private
`faults.log` for Python stacks after native crashes when fault-handler
registration succeeds. Native C-stack collection is disabled. If registration
fails with `EPERM`, startup records a warning in the application log and a
failure marker in `faults.log`; ordinary logging and Python exception reporting
remain active, but native-crash Python stacks are unavailable for that session.
Other setup errors are not silently ignored.
The helper logs sanitized categories to macOS syslog as `swiftguardhelper`
rather than writing into a
user-controlled app log directory or its own root-owned file. Helper panics
are recorded by thread and source location without the panic message.
Avoid placing credentials, encryption keys, camera data or arbitrary
external error payloads in logs.

## 8. Development mode, testing and deployment

Source builds accept `--dev`; production apps reject it before GUI startup.
In source builds, `--dev` enables developer controls **without disabling real monitoring**.
Ordinary synthetic incidents use a non-executing preview. Explicitly arming
real helper actions is session-only and affects new simulated incidents:
they can actually shred files or request power operations under the installed
fixed helper rules. Disarming revokes pending consent, not actions already sent. Real
hardware incidents can use enabled helper actions regardless of this
simulation-arming switch. The orange unarmed indicator describes developer
simulation consent, not a safety restriction on real incidents.

Tests and preview fixtures use synthetic data, inert or simulated services and
temporary files; they must not be interpreted as production authentication or
physical-erasure validation. The app does not automatically install the helper,
change fixed helper limits, or request administrator privileges. Install and update the
daemon using an explicitly authorized administrative process, preserve
the complete journal, and verify status without invoking real destructive
or power actions. During an update, protection may be temporarily unavailable.
Use disposable data for development. The launchd registration, local socket
and persistent replay journal remain separate from application settings.

The installed helper can be checked repeatedly with a **helper self-test**
(Option-click **Check** in Settings). Every run requires Touch ID or the
password, even when critical-settings authentication is off. It is refused
during active incidents, alarms, maintenance and configuration errors. A new
incident or loss of confirmed helper readiness requests cancellation of a
running test. A helper operation already sent may still complete. The test runs
up to 100 rounds of fresh authenticated
login and STATUS. Every second round runs one to five additional connections:
one action-style login and fresh STATUS without an action, with the remaining
connections using health-only logins. Its readiness latency does not measure
an actual incident or action. When the helper advertises filesystem scope,
each successful round also
shreds a 4–64 KiB random canary that the app creates with exclusive, owner-only
permissions in a new hidden home directory. A permissions check precedes
shredding when preemption is supported. A successful shred requires the helper's
confirmed reply and the canary's absence on disk. If filesystem scope is not
available, shredding is skipped and reported. Power commands are never sent.
Low journal capacity fails the round; five consecutive failures stop the test.

The helper accepts at most eight sockets, and the test holds at most six to
leave capacity for health and incident connections. Other connections can
occupy the remaining slots; they are not reserved. Cancellation does not undo
a canary operation already dispatched or guarantee an immediately available
helper action slot. Each SHRED consumes one journal record. Filling all eight
sockets and refusal of a ninth are tested against the unprivileged test server
and in the helper's Rust tests, not by the installed app's self-test. A passed
or stopped result notice disappears after five minutes or when clicked; a
failure notice stays until clicked. The notice opens the event log. The log
records counts, failure categories and latency percentiles, never paths. Its
round count is successful rounds out of requested rounds; one failed round
can contain multiple failed operations.

### Release, installation and maintenance

The [installation guide](INSTALL.md) lists macOS 26 or newer as supported; the installer also admits macOS 14 and 15, without a compatibility guarantee. Install while logged in as the intended user: administrator consent grants installation rights, not helper access to every account on the machine.

**Discovery is not installation.** A manual check or an enabled weekly check
requests stable release metadata from the project's GitHub endpoint. Automatic
weekly checks are off in fresh preferences. Opening a release link launches
the browser; it does not install a package, change production trust or grant
administrator approval. See [release validation](src/swiftguard/core/platform/updates.py)
and [update scheduling](src/swiftguard/presentation/controllers/updates.py).

Three different signatures or pins matter. **Release verification** checks package bytes against `SHA256SUMS` and its detached OpenPGP signature. The [download script](install.sh) checks the signing-key fingerprint before offering to open Installer; manual downloads require the operator to perform verification. Authenticate the fingerprint independently: a script and a fingerprint obtained only from the same untrusted source cannot authenticate each other.

**Installation verification** uses a manifest digest compiled into the native installer. Under administrator authorization it checks the approved app/helper identities, transferred helper digest, staged contents and code signatures, publishes the matched artifacts and commits trust last. The canonical app is under `/Library/Application Support/dev.lennolium.swiftguard/`; the `/Applications` entry is a link. The privileged executable is `/Library/PrivilegedHelperTools/swiftGuardhelper`. Launchd registration is verified, but a successful installation does not prove that the user's first authenticated `LOGIN`, camera permission or file-access probe has succeeded. Disruption after the old service has stopped may require administrator recovery; an update is not an uninterrupted handover.

**Runtime identity** pins the matched binaries; it does not certify the publisher. Production uses a dedicated self-signed code-signing certificate, not Apple Developer ID notarization. The GUI has an explicit Library Validation exception, limited by a CDHash Library Load Constraint to the bundled libraries; protected bundle ownership, isolated Python import paths, fixed Qt plug-in roots, `ctypes.util.find_library` restricted to system paths and checks on bundled native dependencies still matter. The helper does not inherit that app exception. Neither the entitlement nor a privacy-settings label proves effective access.

Updates preserve enrollment and the entire replay journal. An explicitly authorized **uninstall** is different: maintenance removes the system installation, including helper state. Personal data for the user is kept unless removal is explicitly selected. Reinstallation is not a way to rotate a live journal while claiming continuity. For administrator decisions use the [installation guide](INSTALL.md), [native installer](src/swiftguard/deployment/pkg/Install.swift), [maintenance implementation](src/swiftguard/deployment/Maintenance.swift), [app entitlements](src/swiftguard/deployment/app.entitlements), [runtime isolation](src/swiftguard/core/platform/production_runtime.py) and [artifact audit](src/swiftguard/scripts/release_audit.py).

## 9. Operational decisions and remaining work

### STRIDE-A: residual risk register

Read this table by prerequisite: a person near the machine, a same-user process,
an observer on a mail route and an administrator have different capabilities.
The entries describe residual risks and deployment decisions, not newly
discovered vulnerabilities or scanner severities.

| Category | Prerequisite and consequence | Control in the reviewed source | Remaining decision or verification |
| --- | --- | --- | --- |
| **S · Spoofing** | A peripheral or network presents the same observable identity as an approved one. Conversely, missing or changing attributes can make a genuine device look new. | Sensor-specific matching; first-observation reconciliation; reevaluation on changed Bluetooth attributes. | High consequence if destructive responses are armed. Review no-serial approvals and SSID-based trust; test changes first with non-destructive settings. Do not equate identifiers with device attestation. |
| **T · Tampering** | A local writer changes persisted settings or substitutes state; an interrupted write may look similar. | Fernet, separately stored ciphertext reference, private paths, writer lock and runtime checks. Independent install pins protect a different asset: code. | A file-only rollback and a rollback including Keychain do not have the same protection. Investigate blocked settings; do not normalize an unexpected mismatch by resetting state. |
| **R · Repudiation** | Someone able to edit user history disputes an event or its result; a crash loses the tail. | Correlated incident and request IDs, explicit outcomes, protected reservation for mutations. | History is not forensic proof. Distinguish observation, reservation, submission and confirmed completion; preserve uncertainty in incident reports. |
| **I · Information disclosure** | A compromised app session or storage key, an observer on an explicitly plaintext SMTP route, or a mail recipient exposes identity data or images. | Private files, authenticated encryption of preferences and history with purpose-separated keys, optional camera, verified TLS modes, bounded retention. | Encryption does not hide data from a compromised running app. Prefer TLS/STARTTLS and narrow recipients. An approved recipient can retain a copy longer than the local history window. |
| **D · Denial of service** | App, sensor permission, run loop or helper becomes unavailable; capacity or time budgets are exhausted. | Per-sensor health, bounded work, finite journal, visible failure and no destructive replay. | Treat stale observations and low journal capacity as operational faults. This architecture fails closed at authorization boundaries but cannot guarantee continuous protection. |
| **E · Elevation of privilege** | A local process attempts to use a privileged service, or protected installation state is no longer trustworthy. | Production peer verification in both directions, signed requests, administrator pins, fixed commands and worker credential drop. | Keep development service off production Macs. Administrator/OS compromise or misuse by the already authorized client is outside the identity guarantee. |
| **A · Abuse of intended behavior** | A genuine but unintended change triggers an authorized deletion, forced app closure or power operation. | Explicit setup and selections, incident snapshots, optional authenticated defusal, bounded worker scope and honest partial outcomes. | Choose a grace period and targets for which a *false positive* is tolerable. Force can destroy unrelated unsaved work; do not use irreplaceable files to test the pipeline. |

### Choose the response for the risk, not the label

**For unattended access,** enable FileVault, require suitable screen-lock
authentication, and verify that swiftGuard is actively observing the intended
sensors. Confirm device approvals deliberately; matching an identifier is
weaker than authenticating a device. Startup reconciliation checks devices
already present, but cannot undo access that occurred before the app ran
or while protection was paused.

**For notifications,** configure and explicitly test SMTP and camera permission
before relying on them. No workflow can guarantee email delivery after the
network is disconnected. Selecting email accepts a possible delay of up to
20 seconds before power, in addition to local work; that tradeoff increases
the opportunity to send evidence but also extends the powered-on interval.

**For destructive responses,** select only data for which partial modification
and loss are acceptable. Keep selected targets narrow within the helper's
fixed safety boundary. Force-close adds a risk to other unsaved documents, while
shredding before power keeps the machine active during the filesystem attempt.
Neither option eliminates previously copied data. A failed or unknown result
requires inspection, not automatic retry or blind quarantine removal.

### Implemented, incomplete and unvalidated

| Area | Current state | Remaining work or limitation |
| --- | --- | --- |
| Port-independent USB approval | Implemented using vendor/product and available serial. | Identifier spoofing remains possible; no-serial matching distinguishes models, not individual devices. |
| Persistent pause | Implemented in authenticated preferences. | Pausing does not cancel an existing incident. |
| Helper availability checks | Implemented every 60 seconds without overlapping probes. | Status is sampled; availability can change before dispatch. |
| Sleep-inclusive incident timing | Implemented for the incident countdown and notification wait. | Actions cannot run during sleep; other timeout layers use their own clocks and callbacks. |
| Shredding estimates and notification coordination | Implemented with the limits in sections 4 and 6. | Estimates are heuristics; bounded notification waiting does not guarantee delivery. |
| First-run review | Implemented as paused setup with explicit completion and individual approvals. | Not a trusted installation counter against removal of all user-level evidence. |
| Startup identity reconciliation | Implemented for USB, Bluetooth and WLAN, including resume and sensor reactivation. | Requires successful acquisition after launch; power intentionally uses a quiet initial reading. |
| Packaged production-client authentication | Implemented for the approved, pinned installation and signed requests. | Requires a matched installation and deployment validation; the self-signed certificate does not establish an Apple-verified publisher. |
| Replay-journal capacity | Bounded at 300,000 IDs. | No reset or rotation. Prior IDs remain; status and access checks consume no slots. |

The limitations are not instructions to change settings or clear state. In
particular, resetting the journal is not a remedy for capacity exhaustion.

### Deployment acceptance

For an initial observation-only trial, select **Log only**, turn **shredding
and email off separately**, and leave force-close off. Review what happens
with the devices already connected and after an ordinary disconnect/reconnect
before enabling any destructive response. A green sensor or helper indicator
is a recent observation, not an end-to-end test.

Before treating a deployment as suitable for its intended use, establish:

1. **Installed identity and safety rules:** the intended helper binary and service
   profile are installed. Validate the approved trust, matched app and helper,
   and authenticated connection on the intended installation.
2. **Observation and configuration health:** the selected sensors are acquiring
   results, pause state is intentional, preferences are verified, and helper
   status is current enough to investigate any warning.
3. **Notification readiness:** SMTP and camera permissions have been explicitly
   exercised with consent; failure handling and the 20-second tradeoff are
   understood.
4. **Action and recovery behavior:** any live filesystem or power validation is
   separately authorized and uses disposable data with no unsaved work.
   Simulation results alone do not validate physical actions.
5. **Maintenance continuity:** updates preserve the
   complete replay journal. Failed, unknown or interrupted actions remain
   distinguishable from completed work.

**After an unexpected outcome:** note whether the evidence is an observation, an authentication failure, a request, a per-target result or a power submission. Inspect failed or uncertain selections and any quarantine remnants before further action. Do not automatically replay mutations, clear the journal, or treat an absent history row as evidence that nothing happened.

The practical recommendation is to treat swiftGuard as an additional response
layer on a secured Mac, not as permission to weaken encryption, authentication
or physical controls. Validate the release installation before relying on it;
startup reconciliation does not provide protection before the app and sensors
run.

## 10. Evidence and references

This paper distinguishes three evidence types: platform documentation for
macOS security properties, source code for implemented behavior, and isolated
regression tests for specific expected results. Source and tests do not establish
the installed configuration, a detection-rate benchmark or independent security
certification. The timing examples are explanatory arithmetic; the throughput
used by the GUI is an assumption, not test data.

**Evidence and limits of this review:** the source links above identify the mechanisms; [Python tests](src/swiftguard/tests), [Rust tests](src/swiftguardhelper/tests) and inline Rust unit tests exercise specific contracts. In particular, see [hybrid USB](src/swiftguard/tests/core/protection/test_usb_hybrid.py), [request signing](src/swiftguard/tests/core/platform/test_helper_signing.py), [configuration integrity](src/swiftguard/tests/core/storage/test_integrity.py) and [installer fixtures](src/swiftguard/tests/scripts/test_build_pkg.py). The [CI definition](.github/workflows/ci.yml) and [explicit live-helper check](src/swiftguard/tests/integration/test_helper_live.py) distinguish isolated coverage from deployment validation. This paper is not a hardware detection-rate measurement, independent penetration test, proof of leak freedom, or verification of an installed release on either CPU architecture. Recheck the relevant authority and test when a release changes its defaults, limits, pins or failure semantics.

### Platform and sanitization references

[1] Apple Platform Security,
[Volume encryption with FileVault in macOS](https://support.apple.com/guide/security/volume-encryption-with-filevault-sec4c6dc1b6e/web),
consulted 14 November 2026. This describes FileVault's encryption and key
hierarchy; it does not establish the encryption state of a particular deployment
or endorse swiftGuard's response behavior.

[2] NIST, *Guidelines for Media Sanitization*, SP 800-88 Rev. 2, September 2025.
[Publication record](https://csrc.nist.gov/pubs/sp/800/88/r2/final);
[official PDF](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-88r2.pdf).
Section 3.1.1, printed p. 9 (PDF p. 18), discusses overwriting, spare cells and
wear levelling; section 4.2, printed p. 19 (PDF p. 28), discusses the risks of
partial sanitization. Consulted 14 November 2026. This guidance supports the
stated limits; it is not an assessment or certification of swiftGuard.

[3] Apple, *Apple File System Guide*,
[Features](https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/APFS_Guide/Features/Features.html),
archived developer documentation, consulted 14 November 2026. Documents APFS
cloning, snapshots and copy-on-write features; it does not validate the helper's
erasure behavior.

[4] Apple Support,
[About Time Machine local snapshots](https://support.apple.com/en-us/102154),
published 6 July 2026; consulted 14 November 2026. Describes local snapshot
retention and restoration when the backup disk is unavailable. The paper does
not assume that Time Machine or a particular snapshot is enabled on every Mac.

### Implementation references

These relative links identify the implementation reviewed for this paper.
Use the named symbols and their tests when updating a claim; line numbers
change as the source evolves.

| Claim or mechanism | Implementation | Related regression coverage |
| --- | --- | --- |
| Polling, startup reconciliation, setup and approvals | [`monitor.py`](src/swiftguard/core/protection/monitor.py); `ProtectionModel.apply_observation` in [`model.py`](src/swiftguard/core/protection/model.py) | [`test_startup.py`](src/swiftguard/tests/core/protection/test_startup.py); [`test_monitor.py`](src/swiftguard/tests/core/protection/test_monitor.py); [`test_observation.py`](src/swiftguard/tests/core/protection/test_observation.py) |
| Device approval equality and stored identity validation | [`devices.py`](src/swiftguard/core/protection/devices.py); [`device_approvals.py`](src/swiftguard/core/storage/device_approvals.py) | [`test_config.py`](src/swiftguard/tests/core/test_config.py); [`test_bluetooth_identity.py`](src/swiftguard/tests/core/protection/test_bluetooth_identity.py) |
| Incident snapshot and sleep-inclusive countdown | [`incident.py`](src/swiftguard/core/protection/incident.py); [`incident_records.py`](src/swiftguard/core/protection/incident_records.py); [`clock.py`](src/swiftguard/core/platform/clock.py) | [`test_incident.py`](src/swiftguard/tests/core/protection/test_incident.py) |
| Captured selections and response tracking | `ResponseSelection` and `ProtectionSession._begin_response` in [`session.py`](src/swiftguard/presentation/app/session.py); [`responses.py`](src/swiftguard/core/protection/responses.py); [`response_records.py`](src/swiftguard/core/protection/response_records.py) | [`test_session.py`](src/swiftguard/tests/presentation/app/test_session.py) |
| Shred-before-power and incident-bound notification wait | `HelperService._execute` in [`helper.py`](src/swiftguard/core/platform/helper.py) | [`test_helper.py`](src/swiftguard/tests/core/platform/test_helper.py) |
| Camera, SMTP queue and completion correlation | [`notifications.py`](src/swiftguard/presentation/controllers/notifications.py); [`camera.py`](src/swiftguard/core/notifications/camera.py); [`mail.py`](src/swiftguard/core/notifications/mail.py) | [`test_notifications.py`](src/swiftguard/tests/presentation/controllers/test_notifications.py); [`test_mail.py`](src/swiftguard/tests/core/notifications/test_mail.py) |
| Selection commits, stale-result admission and metadata-only estimate | [`ShreddingSelection`](src/swiftguard/presentation/controllers/shredding.py); [selection UI](src/swiftguard/presentation/pages/shredding.py); [`shred_estimate.py`](src/swiftguard/core/protection/shred_estimate.py) | [selection-controller tests](src/swiftguard/tests/presentation/controllers/test_shredding.py); [`test_shred_estimate.py`](src/swiftguard/tests/core/protection/test_shred_estimate.py); [`test_shred_estimates.py`](src/swiftguard/tests/presentation/test_shred_estimates.py); [`test_window.py`](src/swiftguard/tests/presentation/test_window.py) |
| Client protocol and helper authorization | [`helper_client.py`](src/swiftguard/core/platform/helper_client.py); [`helper source`](src/swiftguardhelper/src); [helper protocol and deployment documentation](src/swiftguardhelper/README.md) | [`test_helper_client.py`](src/swiftguard/tests/core/platform/test_helper_client.py); helper unit tests and the opt-in live connection check |
| Filesystem budgets, ordered targets and force-close | `shred_batch` in [`filesystem.rs`](src/swiftguardhelper/src/filesystem.rs); [`holders.rs`](src/swiftguardhelper/src/holders.rs) | Unit tests alongside the Rust implementation |
| Settings integrity and asynchronous history | [`settings.py`](src/swiftguard/core/storage/settings.py); [`storage modules`](src/swiftguard/core/storage) | [`storage tests`](src/swiftguard/tests/core/storage) |

### Maintaining this document

Update the affected sections whenever app/helper behavior,
security assumptions, protocol, limits or sequencing change. Resolve
disagreements against the implementation and relevant tests, keeping planned
features, submitted requests and verified outcomes distinct. Historical
installation checks must retain their date and must not be presented as
evidence of the currently running system.
Refresh the response settings screenshot when the controls or their meaning change, using an
isolated fixture without live monitoring or transport. Screenshots should
clarify an operational choice rather than serve as evidence that an action ran.
