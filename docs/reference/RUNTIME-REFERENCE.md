# Runtime and security reference

This reference describes startup, monitoring, authentication, configuration,
notifications and history. See the [app README](../../src/swiftguard/README.md) for
setup and the [whitepaper](../../WHITEPAPER.md) for the threat model.

## Startup and termination

Normal startup is macOS-only; isolated UI/model tests remain independent.
A private `QLockFile` in the rDNS data directory permits only one instance per
user, shared by normal and developer launches. Another instance or a failed
lock check stops startup before settings, monitoring and rotating logs open.
There is no process-name matching and no age-based takeover of a live lock.
The lock coordinates swiftGuard instances belonging to the same user.

An asynchronous, three-second `/usr/bin/fdesetup isactive` query checks
FileVault without requesting privileges or modifying encryption. Disabled or
unverifiable status produces a nonmodal, persistent bottom-left main-window
notice and a detailed note in Settings → Security, but does not stop monitoring.
Clicking the footer opens FileVault in macOS System Settings; swiftGuard never
changes disk encryption itself. This warning takes priority over optional update
notices; a pending update notice returns if a later check verifies FileVault.
An unknown result is labeled as unverifiable, not as disabled.
The probe runs once per app start, not periodically. Its displayed result is
a startup snapshot. FileVault protects data at rest; swiftGuard is not a
replacement and this check is not an audit of every attached disk.

No Automation permission is requested or claimed as granted at startup.
The current observation, SMTP and camera paths do not send Apple Events.

SIGINT, SIGTERM and SIGQUIT request orderly Qt-thread cleanup via a short
heartbeat. UI Quit still uses the configured authentication policy; OS process
termination cannot be prevented by that policy and does not prompt for
authentication. Cleanup cancels owned probes/camera/mail workers, stops
observers and timers, closes history and releases the instance lock. Interrupted
alarms are not recorded as successful defusals. SIGKILL and native crashes
cannot be cleaned up reliably; SIGABRT/SIGSEGV do not enter orderly shutdown.
When available, the fault handler records Python stacks for these fatal signals.
The `scripts.run_development` starter leaves terminal Ctrl+C handling to the
foreground app, waits for its cleanup and returns its exit status without a
launcher `KeyboardInterrupt` traceback. It restores its own signal handler
after the child exits or cannot be started.

The main popover anchors to the screen containing the current menu-bar icon
geometry, including secondary displays. If no valid icon geometry is available,
the existing screen-centered fallback applies.

Process-owned `sys.excepthook` and `threading.excepthook` stop monitoring on an
unhandled Python failure and show an editable, copyable crash report on the Qt
thread. Fatal shutdown does not save pending settings. The report includes
version/build, exception text, traceback locations (no source excerpts or
locals), and a bounded in-memory tail of application logs (up to 40 short
records). Persistent fatal logging still omits exception text. The report warns
about private information; users can redact it before sharing.

**Email report and quit** opens the default mail application's draft addressed to
`swiftguard@lennolium.dev`; **GitHub issue and quit** opens a prefilled issue.
Neither button automatically sends mail or publishes an issue. Long reports are
copied in full with a paste instruction instead of silently truncated in a URL.
The app exits after opening the destination or closing the report. An opener
failure keeps the report visible with an error so it can still be copied.
Hooks are restored on exit. Native crashes, SIGKILL, interpreter corruption and
failures before GUI initialization cannot reliably show this window.

Source builds accept only `--dev` and `--log-level` (plus `--help`).
Production apps reject `--dev` before GUI startup and accept only
`--log-level` and `--help`.
Log levels are `DEBUG`, `INFO`, `WARNING`, `ERROR` and `CRITICAL`,
case-insensitively; the default is `INFO` in both modes. Developer mode
additionally mirrors the selected records to stderr. Appearance is selected in
Settings; history paths are managed by the app. Screenshot capture remains an
internal test utility, not a launch option.

On a first configuration, macOS Increase Contrast selects the High contrast
appearance. Existing choices are not replaced. High contrast follows the
system light or dark color scheme. Command-comma opens Settings while the
swiftGuard window is visible and the app is active; it is not a global hotkey.

A packaged `.app` can receive its supported arguments through its executable or
Launch Services, for example:

```bash
open -a swiftGuard --args --log-level DEBUG
```

Quit an already-running instance first: startup arguments do not reconfigure
that process. `open -n` forces a new instance, but do not use it to start
concurrent writers to the same application data.

## Backend integration: all four observation adapters

Only USB is enabled by default. Existing configuration selections are
restored; use the sensor tiles to start or stop each adapter. Disabling a sensor
retires its own acquisition and rejects late results. Its last known inventory
remains visible, explicitly marked as stale. Reactivation checks connected USB/Bluetooth/WLAN identities
against saved approvals, without inventing a sequence of missed changes.
Power reactivation establishes a quiet external-power connection baseline.
USB uses IOKit notifications with periodic and fallback profiler snapshots;
the other sensors use polling.

`core/protection/observation.py` owns all four acquisition sources, their start/stop
lifecycle, disabled/late-result guards, reactivation baselines and independent
failure/recovery handling. It updates `ProtectionModel` without depending on a
window. `ProtectionSession` creates and closes this owner; the window only binds
diagnostic tooltips. It neither routes raw measurements nor resets sensor state.
Construction does not start acquisition, and shutdown rejects late signals and
further starts. Hardware-free fixture windows create no monitors.

At startup and after reactivation, enabled sensors without a first successful
reading immediately show their pending state in the sensor tiles and summary.
The main header retains **Protection active** and the selected-sensor count
for up to 800 ms, avoiding a transient loading flash on quick reacquisition.
During this presentation-only grace period the header tooltip names pending
sensors; "active" describes armed protection, not verified sensor readiness.
If acquisition remains pending, the main header shows **Loading sensor data**
with the outstanding sensor names. Repeated refreshes do not restart the grace
period. Pausing, incidents, recovery and shutdown retire its timer.
There is no delay hiding real failures: each adapter's existing
acquisition deadline still applies. An explicit error immediately shows
**Monitoring incomplete** and names the failing sensor. Initial acquisition
uses neutral text rather than the amber warning color in the main status
and sensor tiles. Sensor tiles distinguish loading, unavailable (red
border/text), ready and excluded states;
error details are available in their tooltips. Protection does not wait for
all sensors before evaluating a valid observation from an individual sensor.

USB monitoring uses recursive extraction in `core/protection/usb_inventory.py`.
On activation, USB and Bluetooth asynchronously query
`system_profiler -listDataTypes`. USB prefers `SPUSBHostDataType` when available
and otherwise uses `SPUSBDataType`; Bluetooth requires `SPBluetoothDataType`.
Discovery failure is reported rather than treated as an empty inventory.
USB host records require a vendor and product ID, but may omit location and
serial. Records with hardware type `Removable` or `Non-removable` (for example
a controller built into an external hub) are monitored, `Built-in` records are
excluded, and any other hardware type rejects the snapshot. The host value `Not Provided` is treated as an absent serial. USB
approvals compare vendor ID, product ID and serial exactly: an absent serial
does not match a present one. A serial-less approval cannot distinguish
different devices reporting the same vendor and product IDs. Names, manufacturer
and product version are used for presentation, not approval.
The inventory key retains the USB port location but excludes the transient
device number that `system_profiler` may append after a slash. The complete
reported location remains available in the device attributes. Existing
approvals and dead-man switches continue to match their saved identities.
Available data types alone cannot prove that a snapshot is complete.
The app registers IOKit first-match and termination notifications before the
initial snapshot, drains both iterators and keeps their callbacks on the Cocoa
event loop. Each registry change requests a fresh profiler snapshot. Events
arriving during a scan are retained and trigger a replacement scan before the
stale snapshot is published. Unmatched events are reported as unverified USB
changes through the normal incident policy, including possible false alarms.
A location-free profiler transition can match a registry event only when its
available identifiers agree and the correspondence is unambiguous. This weaker
correlation cannot prove that the event and snapshot represent the same
physical device. Ambiguous changes remain unverified.
A separate two-second reconciliation deadline starts with the first unresolved
registry event and is not extended by later events or replacement scans. If
changes remain unresolved, it reports an unverified USB change through the same
incident policy while inventory reconciliation continues. Alarm device labels
use plain text, so device-provided markup cannot alter their presentation.
A full snapshot is also requested every 120 seconds; after detected sleep the
native registration is rebuilt and a fresh snapshot requested. Native setup,
iterator or callback failures restore the prior two-second polling cadence and
show the fallback in Devices. Scans never overlap and retain the ten-second
deadline. Stop closes only this adapter's own process and native resources.
This safety poll cannot detect every transient change if notification delivery
fails silently, and is not a guaranteed maximum detection delay.
The first successful snapshot checks already connected devices against saved
approvals. An unapproved device can start an incident immediately when
protection is active, including after a reboot. Later connection
and disconnection changes are recorded in the bounded history and
displayed in the device and event pages.
Failures retain the last known inventory, log the error, and display unavailable
status; successful recovery clears the error tooltip.

USB diagnostics log aggregate profiler record categories, event reconciliation
counts and device-list filter/row counts. They contain no device names,
identifiers, serial numbers, search text or raw profiler data. Inventory
summaries are repeated only when the counts change or registry events are
reconciled. Counts alone cannot identify a device or establish why macOS
omitted a record; unverified changes still follow the normal incident policy.

Bluetooth acquisition and paired-device inventory use the same bounded
asynchronous profiler lifecycle. Controller-off is a valid state,
not an acquisition error. Unknown controller state, malformed reports, hidden
or invalid Bluetooth addresses are explicit failures, not empty successful
snapshots. Paired but disconnected devices remain distinct from connections.
Each sensor has its own initial reconciliation and failure status. A USB update never
disconnects Bluetooth devices or clears a Bluetooth failure, and vice versa.
Bluetooth connection events request an immediate profiler snapshot. Power
source notifications likewise request an immediate `pmset -g batt` snapshot.
When subscriptions are active, both also reconcile every 120 seconds.
Detected subscription failures are logged and shown in the sensor status;
they restore the previous five-second polling cadence. Native subscriptions
are rebuilt after detected sleep, followed by a fresh read.
To subscribe to disconnects of devices already connected at startup, the
Bluetooth adapter uses the runtime's `connectedDevices` selector, which is not
declared in the public SDK. If it is unavailable or fails, monitoring falls
back to five-second polling rather than assuming all devices are covered.

WLAN monitoring reads physical interfaces through CoreWLAN in the app process,
instead of assuming `en0` or relying on a subprocess's privacy permissions.
It does not scan nearby networks or use them as approval identities.
Wi-Fi events request an immediate read. While the subscription is active,
reconciliation runs every 120 seconds; detected subscription failures or
unavailable observations restore ten-second polling. Apple documents a
`com.apple.wifi.events` entitlement for event monitoring; registration
failures fall back rather than assuming it is available. The acquisition
deadline is twenty seconds.
Native reads run off the UI thread, with at most one outstanding read.
A timeout marks observation unavailable; it cannot forcibly interrupt an OS
call, and no replacement worker starts until that call returns.

Bluetooth, Wi-Fi and power events are hints to acquire current snapshots,
not a durable record of every transition. Coalesced changes can return to
the previous state before a read; a silent native failure may delay detection
until the next reconciliation or miss a transient change altogether. A live
registration alone does not establish coverage for all devices and systems.

Starting an enabled WLAN adapter checks Core Location authorization and asks
macOS for permission only if the choice is still undecided. This also applies
when restoring enabled WLAN monitoring at launch. New configurations enable
only USB by default; existing saved selections are preserved. Disabled WLAN
does not request or check location access. USB,
Bluetooth and power do not require this permission. The authorization is needed
to read SSIDs, not to collect coordinates: swiftGuard never starts location
updates or records geographic locations. The native request uses
`requestWhenInUseAuthorization()`; When in Use and Always are functionally
equivalent for running macOS apps, including background execution.
Both `NSLocationUsageDescription` and `NSLocationWhenInUseUsageDescription`
are required and localized in production and development bundles.
Missing descriptions block both native WLAN event registration and Core
Location status checks before native access. Event registration falls back to
fast polling; WLAN identity remains unavailable without the required metadata
and authorization.
Logs record authorization transitions and request submission, not coordinates
or SSIDs. macOS controls whether a dialog appears; an existing denial cannot
be overridden or reset by another authorization request.

Bluetooth event monitoring also requires the localized
`NSBluetoothAlwaysUsageDescription` bundle key. macOS may request Bluetooth
permission when monitoring starts, including when restoring it at launch.
Missing metadata is detected before native registration and selects the
existing fast polling fallback instead of risking a macOS privacy abort.

The native manager remains retained after authorization; status checks use that
instance rather than the deprecated class-level query. Authorization is checked
again before publishing WLAN readings, so a previous grant is not permanent.

Denied/restricted access, native failure, or a connected interface with an
unreadable/redacted SSID leaves WLAN monitoring **incomplete**, retaining stale
inventory. It neither approves an unknown network nor fabricates a network-change
alarm from missing permission. This means WLAN intrusion detection is unavailable
until access recovers; other sensors continue independently. A real network
transition while WLAN was unavailable cannot be reconstructed reliably.
After a denial, enable access for swiftGuard in **System Settings > Privacy &
Security > Location Services**; polling can recover after a manual grant.
Re-enabling WLAN checks again, without repeatedly presenting a denied OS prompt.
SSID alone is not cryptographic proof that a network is legitimate.

Power monitoring uses the lightweight, read-only `/usr/bin/pmset -g batt`
query in a fixed C locale, rather than repeatedly collecting a full power
profile. Source, charge percentage and charging/discharging status are displayed
on the device page. Desktop systems without a battery are valid.
Only transitions between battery and external power create change events.
Charging-state, percentage and AC/UPS-only changes update the display without
creating events. Unexpected/ambiguous output is an explicit acquisition error,
never a fabricated default.

Non-approved connected USB/Bluetooth/WLAN identities at startup, and subsequent
non-approved monitored changes, start one countdown
while protection is active. Further changes are recorded without extending it.
The timer ring uses one monotonic clock per incident; sensor/status refreshes
and integer countdown ticks do not restart its animation or rewind its value.
The 40 ms visual animation stops while the main window is hidden and resumes
from elapsed time on reopening. Protection timing, audio and status-item updates
remain independent and active.
The incident clock uses a monotonic deadline, not the number of QTimer callbacks.
On macOS its continuous clock includes sleep; an overdue response is requested
after the event loop resumes, not while the Mac is asleep.
Early wakeups do not consume seconds; delayed wakeups catch up immediately.
Before accepting native authentication results, the lifecycle reconciles the
deadline, so a reply received after expiry cannot defuse an overdue incident.
The timer remains event-loop driven: a blocked UI thread cannot execute actions
until it resumes; delayed timer callbacks do not extend the defusal window.
The timer settings include **Play countdown sound**, enabled on fresh setup.
The saved choice applies to later countdowns.
The editable timer ring is reachable with Tab. Arrow keys change one second,
Page Up/Down change ten, and Home/End select 0/120. Enter, Space or F2 opens
numeric entry; Enter commits and Escape cancels. Invalid or empty input shows
an inline range hint on Enter or focus loss without saving or trapping focus.
Custom checkboxes, dropdowns, navigation, sensor and collapse controls show
themed keyboard-focus outlines; pointer-only interaction retains its appearance.
When enabled before an incident, macOS plays a short Submarine tone immediately,
then at progressively shorter intervals, once per second in the final five
seconds. Disabling the option stops audio immediately; enabling it during an
incident applies to the next countdown. Zero-delay responses are silent.
Countdown playback prefers a separately addressable built-in speaker without
changing the system's default output. If it cannot identify one, it uses the
default output; wired headphones may therefore still receive the sound.
The default **Keep system volume** setting does not change volume or mute.
The other choices are 10% through 100% in ten-percent steps. An explicitly selected level temporarily changes
the chosen output's master volume and mute, affecting other audio on that output
as well. The setting is
applied at the next countdown. Controls unavailable on a device are logged and
playback continues without the override.

Audio device operations run independently of the countdown. On defusal, expiry,
opt-out or normal shutdown, swiftGuard attempts to restore values it changed,
unless those values have since changed. Hardware failures, forced termination
or a crash can prevent restoration; user changes to the exact same value cannot
be distinguished from the app's own change. Playback errors are logged;
monitoring and responses never depend on successful audio.
When the countdown expires, the selected email response is submitted; zero
seconds means immediate submission. Defusing before expiry prevents submission;
pausing only prevents new incidents and does not cancel an existing countdown.
External-power connection changes and Bluetooth radio transitions also use
this path; charging-state and battery-percentage-only updates do not trigger it.
Local responses use the installed helper and its administrator-controlled
capabilities. Acquisition errors, unavailable helper actions and stale state stay
visible; a selected action is not proof of execution.
An enabled sensor awaiting its first successful snapshot shows loading after
the 800 ms header grace period described above. An acquisition failure shows
**Monitoring incomplete** immediately.
`--dev` opens simulation tools without disabling real monitoring or generating
sample history. Synthetic rows are added only when a simulation is requested;
polls do not disconnect those rows and simulations do not disconnect real WLAN
connections. Synthetic approvals are never written to the real whitelist.
Screenshots remain isolated, in-memory and synthetic with no monitoring or
Keychain access.
Observed USB inventory uses vendor/product, serial when available, and bus
location to distinguish equal labels. Approvals match vendor/product and serial
independently of the port; a device without a serial is matched by
vendor/product alone. These attributes are not cryptographic proof of hardware
identity. Bluetooth uses the reported device address as an identity
component; it is not cryptographic authentication and may be spoofed or change.
Approvals persist as sensor-specific structured attributes, independently of
labels and event records. Dead-man switches use the same matching rules and
authenticated configuration, but are mutually exclusive with approval.
In **Devices**, the subtle broken-link icon sits to the left of approval.
Selecting it replaces approval with a **Dead-man switch** button and leaves a
clickable approval icon on the right. Clicking approval directly replaces the
switch with ordinary approval. A short width animation transitions the two
controls without changing their order. Multiple USB, Bluetooth and Wi-Fi devices
can be selected. Clicking the active switch again disables it without restoring
the previous approval.

Connecting a marked device/network is always allowed, even with an all-changes
rule. Its observed disconnect (or Wi-Fi network loss/replacement) triggers the
normal configured incident and response only while protection and that sensor
are enabled. Reactivation retains last-observed connected dead-man identities for
the first reconciliation. If a fresh reading shows one is now absent, its loss
can trigger the normal response before a new baseline is established. An
identity already observed disconnected does not become a new loss; a stale
last-connected observation can therefore produce an alarm at reactivation.
Changes during a disabled interval are not reconstructed as a sequence.
Acquisition failures retain stale state and report incomplete monitoring, not a
confirmed disconnect. A lost Wi-Fi switch still triggers if the replacement
network is approved. Enabling or disabling a switch does not itself execute a
response. These are observation-based, spoofable identity matches, not a guarantee
of theft detection or immediate notification.

USB approvals follow the device across ports. WLAN approvals use the visible
exact SSID; they are not cryptographic network authentication.

### First setup and restart behavior

A genuinely new configuration (no settings file and no configuration Keychain
entries) starts globally **paused**, with **Setup required** visible in the
main window, even when a status item is available. Sensors can acquire inventory
for review, but no identities are automatically approved. In **Devices**, review
the connected identities and explicitly approve only those you trust. Choose
the sensors and responses, then select **Finish setup and enable** and confirm.
Unknown identities may immediately start the configured alarm/response workflow.
There is no requirement to approve every device; disconnect or leave untrusted
devices unapproved instead.

The setup-completed flag and activation state are committed together in the
authenticated encrypted configuration before the model is armed. Ordinary
settings edits or approvals cannot complete setup. Cancellation or saving
failure leaves protection paused. Global shortcuts cannot bypass setup.
Authenticated configurations without a setup-completed flag retain their
saved armed/paused state and approvals.

Every later armed launch checks the first successful USB/Bluetooth/WLAN
inventory against the saved whitelist. Bluetooth counts connected devices, not
remembered disconnected pairings; WLAN counts current connections, not nearby
networks. A connected WLAN with an unreadable SSID is an observation failure,
not proof of an unapproved network change. Off/disconnected startup states are not
invented connection events. Power's first reading is always quiet. Later,
only switching between battery and external power triggers an event, labeled
as charger plugged in or unplugged in the alarm and email. Charge percentage,
charging completion, charging pauses and changes between AC and UPS power
update the status only; they do not trigger incidents.

A saved global pause survives restart. Resuming protection discards in-flight
paused acquisitions and requests fresh readings, including a new identity
check even if a device remained connected throughout the pause. Re-enabling
an individual sensor also checks its first result. Failed scans do not establish
an empty successful baseline. Pausing still does not cancel an active incident.

Missing settings with surviving Keychain entries, malformed settings, and an
empty existing configuration block normal startup rather than silently
restarting setup. This does not prove first installation against a compromised
account: deleting all configuration and credential evidence or modifying the
app can defeat a user-level marker. There is no independent root-protected
record of device-review completion. Production enrollment of the app's helper
request key is separate and does not attest that devices were reviewed.
Protection starts only once the app runs and receives
sensor results, not during boot or before login.

The response pipeline uses the asynchronous helper adapter for real incidents
and a non-executing preview for simulations unless the explicit developer live
mode was confirmed before the incident began.
The standalone Rust helper lives in [`../swiftguardhelper`](../../src/swiftguardhelper),
with a versioned Unix-socket protocol, fixed safety rules, reference client and isolated
tests; the application connects to it but never installs or updates it itself.
The **Hibernate** response uses the helper's `HIBERNATE` command and
`pmset sleepnow`; macOS determines the resulting sleep state.

## GitHub release checks

Settings include **Check for updates automatically** (off by default),
**Check now**, explicit result/error feedback and a release-page button.
Only the real application startup starts the scheduler; fixture/screenshot
windows never query GitHub automatically. If enabled, every application startup
checks asynchronously in both normal and developer mode. While running, the
app checks hourly whether seven days have elapsed since the last attempt; the encrypted
attempt time persists across restarts. Failures also consume that weekly
attempt. Manual checks bypass the interval. Disabling automatic checks
stops future scheduled requests, not a request already in flight.
The option is off by default, and the selected value is saved.

The unauthenticated HTTPS request targets
`https://api.github.com/repos/Lennolium/swiftGuard/releases/latest`.
GitHub receives the connection's IP address and a fixed browser-style
`User-Agent` header, not the installed app version, configuration, identifiers,
device data, email credentials or tokens. The version comparison is local.
The header is exactly
`Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36`.
Its platform and browser claims are fixed values, not detected system
properties. The header omits the app name. GitHub still sees the IP address
and swiftGuard API endpoint, so the request is not anonymous.
Network work has an eight-second deadline and a 256 KiB response limit.
TLS errors, redirects, malformed responses, API errors and rate limits fail
explicitly; they never change protection state or delay alarms.

Version comparisons use `tag_name`, not the editable release title, and
semantic version ordering, including prerelease precedence. Only published
stable releases are considered. `core.config.APPLICATION_VERSION` is the
shared runtime/update version; the release builder synchronizes it with
bundle metadata from `release-metadata.json`. Release notes are displayed as
bounded Markdown in a nonmodal app-themed notice. Raw HTML is not interpreted,
and embedded resources are not loaded. A clicked notes link opens only if it is
an absolute HTTPS URL without user information or a nonstandard port. The
download button opens the locally constructed repository release URL. The checker
does not download, install, execute or verify release binaries, and does not
contact or update the privileged helper. A newer release automatically opens
its notice once per version per application session. Closing the notice leaves
an **Update available** link in the main window's bottom-left footer; clicking
it reopens the notice without another request. There is no fake update in
developer mode when GitHub has no newer release.

## macOS login startup

Settings include **Start at login**, disabled until explicitly enabled.
The checkbox reads the user LaunchAgent as its source of truth rather than
duplicating system state in encrypted preferences. Enabling only saves the
entry for the next login; it never starts another app instance or loads the
job in the current session. Disabling the current entry uses asynchronous
`launchctl bootout` with a deadline before removing it. Failures restore the last
confirmed UI state and remain visible. No administrator access or privileged
helper is involved. The job starts after login, not before FileVault unlock.

The owned entry is
`~/Library/LaunchAgents/dev.lennolium.swiftguard.plist`.
Normal and developer modes share this entry; enabling remembers the current
mode. A source launch uses the current interpreter and absolute script path;
production uses `/usr/bin/open -a` to open the verified bundle and associates
the job with `dev.lennolium.swiftguard` for macOS name/icon attribution.
It does not launch `Python main.py`. Moving/removing that installation
requires disabling and re-enabling login startup from the new location.
Resetting encrypted settings does not remove this OS-level login entry;
disable it separately before moving the app. Uninstallation removes
swiftGuard's login entries and helper without changing unrelated LaunchAgents.

## Native defusal authentication

The encrypted `require_auth` preference gates model defusal, quitting during an
active countdown, and acknowledging an expired, non-defused alarm banner.
It is off on fresh setup; existing saved choices remain unchanged.
Acknowledgement only clears the banner; it does not erase event history or
record a successful defusal. An already defused banner needs no second challenge.
The independent `require_access_auth` preference combines authentication when
opening from the menu bar and when quitting (off by default). The defusal opt-in also requires native
authentication to pause future monitoring and to disable sensor monitoring.
Denial or cancellation leaves the sensor state unchanged and leaves
protection armed; a successful pause leaves an existing countdown running.
Resuming in the main window and enabling sensors do not require this authentication.
The pause is saved in encrypted settings and restored on the next launch.
Global shortcut authorization is described below. When `touch_id` is
enabled for either authentication option, macOS
LocalAuthentication offers native device-owner authentication with password
fallback. With Touch ID disabled, an in-memory Security access control requires
the system password; no Keychain item is created and no password is handled by
Python.

The Qt event loop and countdown continue while the system prompt is pending.
The window cluster does not dismiss on focus loss/outside clicks during the
native challenge or the following 1.8-second focus-recovery interval, and no
cancellation/failure notice is added to the footer.
Cancellation, repeated failures, missing bindings, unavailable authentication
and native errors deny the operation. Requests use fresh contexts without
biometric reuse and are bound to one incident identity; expiry, shutdown and
the next incident invalidate earlier callbacks. Device approvals, event actions
and window dismissal do not defuse an active incident. The optional
critical-settings authentication policy protects SMTP edits and device
approval changes from both the device list and event history. With this
policy enabled, edits are blocked during an active alarm, an unacknowledged
critical outcome or a committed response. SMTP text fields remain read-only
until authorization succeeds, preserving their undo and redo history. If access
expires while a field remains focused, the input that triggers authentication
must be repeated after authorization. Other pending changes are restored while
authentication is in progress and discarded if authorization is denied or
the relevant state changes.

Disabling an existing authentication opt-in, or enabling Touch ID under an
existing password-only policy, requires native authentication under the
previous policy. Controls retain their prior values until authorization
succeeds; cancellation, failure,
a changed policy or an intervening incident rejects the edit. Such relaxations
are blocked during an active alarm, an unacknowledged critical outcome or a
committed response; pausing cannot bypass that restriction. Shutdown invalidates
pending authorization. After an authorized opt-out, future defusal follows the
new policy.
Footer exit, window close in normal launches, and Qt/native application quit
requests use the separate access-authentication gate, even when paused. During
an active countdown, either the access or defusal opt-in requires authentication
before quitting. After expiry, while a response is still pending, either opt-in
also requires authentication; with neither opt-in, quitting is blocked until
the response finishes or times out. An authenticated exit may still interrupt
work not yet dispatched to the helper. At other times, quitting uses the
separate access preference.
The themed quit confirmation is application-modal but asynchronous: no nested
`QDialog.exec()` loop. Repeated requests reuse one prompt; rejecting it leaves
protection active, and accepting it enters the current authentication policy.
The countdown continues while the prompt is visible. Shutdown discards the
prompt and rejects late confirmations. This is an application-level boundary,
not protection against forced process termination by the operating system.
In-memory fixture windows use their checkbox preferences without reading
production settings.

### Global shortcuts

Settings offer separate, disabled-by-default global shortcuts for **defusing an
incident** and **pausing/resuming protection**. Click **Set shortcut**, then press
your own combination: at least two of **Control, Option, Shift and Command**
plus **A–Z, 0–9 or F1–F12**, for example **Control+Option+D**. Escape, a second click
or leaving the field cancels recording without changing the saved choice.
During recording, Backspace/Delete without modifiers disables that action's
shortcut. A saved shortcut also shows a red removal cross on its right;
clicking it disables that binding without entering recording mode.
Depending on keyboard settings, **Fn** may also be necessary for F-keys.
Registration uses native Carbon
hotkeys, not a focused-window shortcut or arbitrary keyboard monitoring, so the
actions remain available from other applications and with only the menu-bar icon
visible. No Accessibility permission is required for registration.

Known reserved macOS combinations are rejected. Duplicate physical choices and
native registration failures are shown in Settings; a failed
change retains the previous registered shortcut. macOS remappings and every
third-party shortcut cannot be detected, so universal collision freedom is not
guaranteed. The two choices are saved in authenticated encrypted preferences.
Recording stores the physical macOS key code with its displayed key label, so
QWERTZ and other layout differences do not register a different physical key.
Changing the keyboard layout later retains that physical key; record it again
to choose a new one. Earlier saved F-key choices remain supported. While a
recorder is focused and active, existing swiftGuard shortcuts feed that recorder
instead of invoking protection actions.

Defusing uses the existing model authentication policy. The global pause/resume
action retains the access-authentication policy in both directions. The defusal
opt-in also requires authentication for every shortcut pause, and for shortcut
resume while a countdown or committed response is active. Cancelling leaves
protection unchanged; stale replies
after a protection-state change, incident change or expiry cannot authorize a
later toggle. Pausing never defuses or cancels an already running countdown.

## Incident and helper integration

See the [helper and incident reference](HELPER-REFERENCE.md) for dispatch, authentication, maintenance and development safety.

## Encrypted configuration and explicit reset

The active file is
`~/Library/Application Support/dev.lennolium.swiftguard/settings/swiftguard.enc`.
It is shared by normal/developer launches, separately from their histories.
The app reads only its current versioned `Redesign` settings schema.
A fresh installation starts with defaults: alarm email and defusal
authentication are off, and countdown sound is on. `Preferences` in
`core/storage/preferences.py` defines editable defaults; its `rule` uses
`Rule` in `core/protection/rules.py` for reaction defaults.
The first start writes these defaults as
encrypted settings before the event history opens, because both use the same
Keychain root. Unsupported schemas and malformed settings fail explicitly
instead of being overwritten or treated as defaults.

Versions 1.0.0 and 1.0.1 both write `Redesign` schema version 1. For
schema-1 configurations, missing fields added after those releases are filled
from current defaults, including fields in the existing sensor, rule, SMTP and
shredding sections. Existing optional fields retain their compatibility
defaults; required fields and device identities remain strictly validated.
Present values are validated rather than replaced. Loading an authenticated
file alone does not rewrite it. A later successful settings edit writes the
current representation while retaining approvals, dead-man switches and
revocations. New fields still require decoder support and a safe default;
renamed fields, changed meanings, identity changes and new schema versions
require explicit migration.
Unknown top-level document sections are preserved on save, but unknown fields
inside `Redesign` are not guaranteed to survive. In particular, downgrading an
app after a future configuration change is not guaranteed to preserve settings.

The configuration Keychain entries remain:
`swiftGuard-key` and `swiftGuard-hash`, account `swiftguard@lennolium.dev`.
Existing encryption keys are never rotated automatically. A fresh key is created
only when both settings and configuration Keychain entries are absent.
Before storing it, the first start writes a pending value to `swiftGuard-hash`
that is derived from the new key. If the app stops before the settings and
their real checksum are stored, the next start finds this value, checks it
against the stored key and finishes the first start with the same key; an
existing settings file must then decrypt with that key. If the key itself
was not stored yet, the first start begins again with a new key. No further
Keychain entry is involved. A pending value that does not match the stored key, and
any other Keychain entries without the configuration, intentionally block
silent regeneration and require an explicit reset. Helper communication keys
are not read or changed.

Startup and commits verify both Keychain state and ciphertext. A separate
read-only worker checks the authoritative configuration every ten seconds
against its last authenticated in-memory anchor, without repeated Keychain
access. It rejects changed, missing, oversized, nonregular and symlinked files.
Results overtaken by an authorized save are discarded and checked again.
A failure latches a visible warning, records an event and blocks configuration
edits; monitoring and pending countdowns continue with the last verified
preferences. No keys/files are reset. In production, a confirmed ciphertext
checksum mismatch or deletion of an established configuration additionally
requests one fixed `HIBERNATE` through the authenticated helper, independently
of the unreadable configuration and configured reaction. This works at startup
and during monitoring, including verification before a settings save. It never
triggers shredding, email or camera work. Existing independent incident work is
not changed by this response. The helper calls `pmset sleepnow`.
First-run initialization, denied/locked Keychain, filesystem access errors and
other unproven verification failures do not trigger this emergency response.
Development mode and nonmonitoring fixtures cannot dispatch it.
The request is bounded, runs off the GUI thread and is never automatically
replayed, including after an uncertain result. The warning distinguishes an
accepted request from confirmed execution and reports helper/policy failures.
Dismissal cannot terminate startup while its bounded attempt is pending.
Detection requires the app to run: after quitting it, a missing configuration
can only be detected at the next launch. Deleting both configuration and its
Keychain establishment evidence is not covered by an independent root-owned
initialization marker.
Startup verification failures and the first live configuration failure also
show an app-themed warning and request one asynchronous warning tone,
independent of the countdown-sound preference. The live warning is nonmodal:
it does not pause monitoring or an active countdown. Startup remains blocked.
The warning identifies the configuration path and the actual failed check:
for example, a BLAKE2 mismatch against Keychain/the authenticated in-memory
reference, a missing/unexpected file, unsafe file type, or a read/access
failure. It does not label every error as a confirmed modification. Paths
are selectable, and recovery guidance explains Keychain/access checks.
For a packaged installation, it directs users to quit all instances, preserve
needed logs, remove the application's Application Support, Logs and Caches
folders, delete only the two configuration Keychain entries for
`swiftguard@lennolium.dev`, then reinstall from a verified PKG.
The warning states that this discards preferences, approvals, SMTP credentials,
event history and logs. Helper keys remain untouched. A successful helper
submission is described as sleep requested as a safety measure; failed or
unknown requests remain visible. Neither file contents nor keys/hashes are shown.

The Keychain BLAKE2 anchor authenticates the encrypted settings file; it does
not verify application code. Source launches have no runtime code integrity
check. If both verifier and manifest ship inside the same mutable app, a local
modifier can replace or bypass both. Production uses
root-protected installation paths and mutual kernel-bound signature checks
pinned to exact certificate-signed build CDHashes. This intentionally needs no Developer ID,
Team ID, provisioning profile or notarization. It does not provide Apple's
publisher identity or protect against an administrator replacing the root trust
boundary; unsigned PKG downloads still need a trustworthy distribution channel.

Application logs are written to `~/Library/Logs/dev.lennolium.swiftguard/`
as a private rotating `swiftguard.log` (2 MiB, five backups, UTC timestamps,
thread names). Rotated backups are forced to mode `0600` at startup. Each
start records version, build, macOS version, architecture, Python and Qt
versions. Unhandled Python exceptions are logged with source locations only;
the exception text stays in the reviewable crash report. Python warnings and
Qt diagnostics are routed into the same log instead of an unread stderr.
Native crashes such as segmentation faults write the Python stacks of all
threads to the private `faults.log` in the same directory. After successful
handler registration, an existing file exceeding 256 KiB is truncated.
The helper writes to the macOS unified log instead; see its README.
Native C-stack collection is disabled. If macOS still refuses fault-handler
registration with `EPERM`, startup continues with an explicit warning in
`swiftguard.log` without adding session or failure markers to `faults.log`.
Native-crash Python stacks are unavailable in that session; application
logging and catchable Python exception reporting remain active. Other setup
failures still stop startup rather than bypassing file-permission checks.
Early startup I/O failures record the exception class, errno and stack
locations in the application log and stderr, without exception text or
local values. If the log itself cannot be opened, stderr remains the
diagnostic channel. Older `faults.log` files may still contain session markers.
Application data uses Qt's `GenericDataLocation` plus the stable identifier
`dev.lennolium.swiftguard`; the visible app name remains `swiftGuard`.
On macOS logs use the separate `Library/Logs` directory. The app writes no cache.
The same paths apply to a bundled, nonsandboxed
`.app`: logs are never written inside the bundle or relative to its working
directory.
Developer mode
also writes records at the selected `--log-level` to stderr. Logs omit device
identifiers, SMTP credentials and captured images. Internal test captures do not
configure persistent logging. `core/exceptions.py` contains a small application
error hierarchy, including configuration integrity errors. Ordinary device
changes remain events, not exceptions; helper failures use sanitized outcome
categories.

Alarm logs include sensor, simulation flag, countdown duration, selected
response, email/webcam selection, expiry/defusal and notification outcomes.
Helper logs additionally include read-only probe start/failure categories,
verified capability booleans, authenticated incident correlation, dispatched
command/request IDs and sanitized outcome/reason pairs. Policy denial explicitly
distinguishes disabled capabilities from transport failure. Target paths and
arbitrary helper response payloads are never logged.
They explicitly distinguish a selected action from execution:
`local_action_executed=False reason=execution_not_confirmed` describes expiry;
separate correlated local-response logs carry the execution status and sanitized
reason. SMTP queueing/acceptance is not final delivery.
Captured photos, device/network identities and SMTP secrets are not logged.

To discard the application's settings, quit **all** swiftGuard instances and preview the
manual reset:

```bash
python3 scripts/reset_settings.py
```

The standalone script uses Python's standard library and macOS
`/usr/bin/security`. It accepts no arguments. It lists the settings files and
configuration Keychain entries it would remove, then asks for confirmation.
It leaves event history, helper keys and logs untouched. Unsafe paths and
Keychain failures are reported.

Reset is manual and cannot be atomic across files and Keychain. An interrupted
reset may require another run.

macOS Keychain is selected explicitly, never a plaintext backend plugin.
No decrypted secrets are written to temporary files, diagnostics or SQLite.
Writes use a private directory, a flushed 0600 encrypted temporary file,
exclusive publication for new files and atomic replacement for existing files.
App writers share a lock and verify expected file/key/anchor state before
writing. Text-field edits are coalesced; sensor/approval edits commit before the
UI accepts the change. Failed writes leave model settings unchanged, show a
persistent error and block further configuration editing. Startup verification
failures block monitoring without silently regenerating keys or defaults.
File and Keychain updates are not a single atomic transaction: interruption can
leave a mismatch that requires explicit recovery, never an automatic reset.

Protective actions require an installed helper and its independent safety
checks. Hibernate uses the helper's documented sleepnow behavior; it does
not guarantee disk-only hibernation. Device labels do not establish trusted
identities; native authentication failures deny the requested operation.
Fernet authenticates settings, but same-user compromise or root access is
not excluded; this is not independent rollback protection or a privileged
configuration authority.

## Shredding selection

### Selection and controls

Responses includes **Shred selected files** and **Choose files and folders**.
The selection panel supports multiple files, folder selection and
removing selected entries. Removing an entry only changes configuration: it
does not delete, overwrite or move the file. Cancelling a picker changes nothing;
duplicate paths are not added twice.
Numbered rows emphasize the basename without persistent selection styling.
Hovering emphasizes the grip icon or outlines the removal control, not the card
border/background. The full-path tooltip appears only over the path line;
the cross retains its separate Remove tooltip.
Drag a row by its left grip to save a new order. The right-hand red cross removes
only that target; Delete/Backspace provides a keyboard equivalent.
The list reuses the event log's per-pixel trackpad and eased wheel scrolling.
The header's back button returns to Responses. At incident start the session snapshots this
selection for safety-bounded helper execution after expiry. Editing/removing
entries itself never deletes anything; selection order is not a completion or
secure-erasure guarantee.

### Configuration and target checks

`presentation/controllers/shredding.py` owns the enabled flag, ordered paths
and selection revisions independently of widgets. Selection commits persist
synchronously before accepted state changes; the page owns dialogs, helper
submission and widget updates.
The enabled flag and complete path selection persist in the authenticated
encrypted configuration's versioned settings section.
Paths are never put in event-history records or diagnostics.
Save failures roll back selection and block further configuration edits.
New picker targets are checked asynchronously through the authenticated helper's
`PERMISSIONS` command before saving. Checks include the existing selection so
aggregate limits and overlapping paths are enforced. Valid additions are saved
silently; rejected targets remain outside the list and an inline warning names
them in its tooltip. If the helper is unavailable or its result is uncertain,
nothing is added. Each permission result consumes its pending revision once.
Changing the selection while a check runs discards its result, even if the user
subsequently restores the same paths. Revoked settings access also rejects
pending picker edits.

### Full Disk Access guidance

Before **Add files** or **Add folder** opens the picker, a themed dialog explains
manual macOS Full Disk Access for the installed helper. It provides the fixed
`/Library/PrivilegedHelperTools/swiftGuardhelper` path, a copy
icon inside the selectable path field, a draggable title, a System Settings
link and cancellation. The dialog opens centered over the shredding panel,
clamped to that display's available area; dragging can move it between displays.
Copying shows a check icon for two seconds. The instructions include the
macOS Shift (⇧) and Command (⌘) key symbols. macOS
has no reliable public API here for querying the helper's Full Disk Access.
Each explicit picker request first checks `PRIVACY_ACCESS` in the background.
Confirmed access opens selection directly without flashing guidance; denied or
unavailable results show the guidance dialog. If the app lost foreground focus
during the check, selection waits until the app becomes active again.
A ten-second, preemptible helper worker opens the fixed `Library/Safari`
directory under its root-derived user home, without enumeration or content
reads. If that test is unavailable, it tries `Library/Mail`, then
`Library/Messages`; an explicit denial stops the probe, not a fallback.
While guidance remains open, a new check starts two seconds after the previous
result, never overlapping requests. Confirmed access opens the requested
file/folder picker only when the guidance window is active. Background success
continues checking until foreground focus. Cancellation or shutdown retires timers and ignores
late callbacks. Missing directories, transport failures and unsupported helpers
remain blocked, with an explicit unavailable message.
This is a heuristic for one test access, never proof of comprehensive Full Disk
Access; actual target `PERMISSIONS` checks are still mandatory. There is no
suppression checkbox, saved bypass or manual continuation. No probe runs
at startup or outside an explicitly requested guidance dialog.

### Preflight and execution limits

The helper performs filesystem access itself; the app does not first probe
targets to elicit privacy permission. Its two-minute operation budget includes
waiting for a macOS access prompt, if macOS presents one. The panel asks users
to confirm that prompt and distinguishes file locks, timeouts, alarm-priority
interruptions, filesystem errors and specific selection limits: 1 GiB aggregate
logical size, 256 files and folders (including nested entries), depth 64,
or 32 top-level targets. Reselecting rejected
targets with **Add files** or **Add folder** starts a fresh check against the
current selection. No separate retry button or automatic retry of target
`PERMISSIONS` checks occurs. The client allows five extra seconds for termination and
response delivery, not an extended helper access deadline.
The installed helper must advertise `permissions_preemption`; missing support
is rejected with an update hint before any `PERMISSIONS` request is sent. Alarm
actions cancel running preflight, wait at most two seconds for worker cleanup
and reserve the next action slot. Preflight cannot interrupt actual shredding
or power actions. If child cleanup fails, the helper fails closed.
Removal and reordering do not invoke the helper. Preflight never shreds files or
force-closes applications; bounded metadata scans update estimates separately.
Permission checks are a point-in-time assessment, not a future deletion
guarantee: execution repeats filesystem validation against then-current targets.
Ordinary simulated alarms never execute shredding;
explicitly armed developer incidents can. Real incident
expiry can request SHRED using the original selection, subject to the helper's
independent compiled safety rules and runtime validation. Selection alone does not
grant filesystem privileges. Secure erasure cannot be guaranteed on SSDs/APFS,
snapshots or backups.

An empty shredding selection records **Shredding skipped**. The helper supplies
sanitized, per-target failure categories so missing files instead record
**Shredding incomplete** with an explicit missing-file explanation. Missing
targets are not counted as deleted. Install matching app and helper builds.
The separate power response still follows the shredding attempt.
Confirmed completion removes only selected paths included in the originating
request. Cleanup can persist without an open settings-authorization session,
but not through a configuration-failure latch. Unrelated targets added while
the response runs remain selected.

## USB device presentation

USB presentation prefixes the reported manufacturer without duplicating it,
for example **Kingston DataTraveler 3.0**. Bus location is internal observation
metadata, not a displayed event identifier or approval criterion.
Vendor/product hexadecimal prefixes are hidden; serial numbers remain literal.
Approvals match vendor/product/serial independently of port and labels.

`core/protection/usb_names.py` resolves generic
iPhone/iPad/iPod/Watch names from the optional `bcd_device` revision only for
Apple's USB vendor, using bundled `apple_mobile_models.py`,
`apple_tablet_models.py` and `apple_watch_models.py` tables in the same package.
This is descriptive metadata, not proof of device identity:
USB revisions are not a universal hardware-model standard. Unknown revisions,
specific product names and other vendors retain the reported product name.
Revision components are parsed as integers separately, never as floating point.
Model references: [iOS Ref](https://iosref.com/hardware-strings) and
[Apple hardware identifiers](https://gist.github.com/adamawolf/3048717),
consulted 2026-11-17. No runtime network lookup is performed.

## Real email notifications

SMTP connection tests authenticate without sending. **Send test email** submits
a real message. Automatic alarm emails use the rule captured at incident start
and the saved encrypted SMTP settings at expiry. Developer-window simulations
also send real emails when enabled and not defused. Ordinary simulations identify
themselves as simulations and state that no local action ran. Explicitly armed
developer incidents instead use the **Live developer test** subject/body, making
clear that the trigger is synthetic but real deletion/power actions may run.
This context comes from the matching dispatched incident request, not the current
arming toggle; disarming or changing incidents while a photo is pending cannot
rewrite it. Mail is not held for helper completion and never claims verified
execution merely because live testing was enabled. A separate file/folder
shredding row shows whether it was enabled at incident start and how many
top-level files/folders were selected, without names or paths; this is
configuration, not a deletion receipt. Webcam photos likewise show
enabled/disabled, with attached/unavailable status when enabled. SMTP test
emails show both as disabled. No response-execution disclaimer row is included.
There is one submission per incident,
not one per subsequent event. Restart never resumes an interrupted countdown.
If the incident's captured rule selects webcam photos, one image is captured
after expiry before mail submission. Missing consent/camera, capture error or
timeout produces an explicitly recorded photo failure and an email without it.

`presentation/controllers/notifications.py` coordinates expired incidents, optional photos,
template rendering, SMTP outcomes and explicit connection/test-message requests.
It consumes the shared preference writer, model and bounded mail/camera modules,
not Settings-page widgets. The page only binds controls and displays feedback.
SMTP fields, resolved language and palette are captured at expiry; later UI
edits do not change a notification already awaiting a photo. Shutdown and
configuration failures reject late capture results without a late mail send.

The text and HTML templates in `resources/templates` use an
alert/details/signature structure. The complete copy uses the application's
resolved English/German language, including system-language selection and test
messages. The visible heading has no app-name prefix; the detected
change is highlighted in bold before the details. The compact details heading
is 14 pixels. Guidance and support text follow the photo, with a
`mailto:swiftguard@lennolium.dev` contact link in HTML and the explicit address
in plain text. Both alternatives accompany the message in standard
`multipart/alternative` form, with plain text first; clients configured for
text-only display select that part rather than rendering the HTML alternative.
The swiftGuard wordmark is embedded as two transparent PNG CID parts, not remote
images. Both are rendered in memory from the SVG with the app's accent and
appearance-specific ink; no additional logo assets are stored. Clients supporting
`prefers-color-scheme` (including Apple Mail) select the light/dark variant.
Clients ignoring that media query retain the light variant; forced client-side
color inversion cannot be controlled reliably. The details and photo occupy
rows of the same single-column presentation table, sharing the same horizontal
bounds. The photo is directly inside its content cell, without a nested aligned
table that mail clients can float or expand. Before embedding, the JPEG is
proportionally resized to 632 pixels wide (680-pixel card less 24-pixel
side padding), never cropped or stretched. Its HTML width matches the actual
JPEG width. Responsive CSS can only shrink it; `height:auto !important` and
the image's intrinsic dimensions determine its height, with no competing HTML
height attribute. Both details and photo
use an 8-pixel radius; the details use an inline monospace font stack. Connection
events record the connect/disconnect direction and approval state at detection;
device descriptions are localized in outgoing notifications as well as the UI.
Device-supplied values are HTML-escaped; missing placeholders are errors, not
silently left in the message. The templates contain no remote banner images or
JavaScript, avoiding automatic third-party image loading. Optional photos use a
standard CID MIME part. The template separates the selected local response from
its execution status and identifies simulations.

The Qt camera session uses asynchronous signals without nested event loops,
file polling or permission resets. At startup, a saved webcam opt-in checks
camera permission; denied access disables the saved webcam option and displays
guidance. A previous macOS denial must be changed in System Settings. Enabling
the webcam option explicitly requests macOS consent; an alarm never prompts for
permission.
Capture prefers the built-in FaceTime/iSight camera, otherwise the OS default,
warms up for 800 ms once ready, and has a six-second absolute deadline.
Capture uses the camera's native resolution/aspect ratio, not a forced 16:9
resolution. JPEGs are proportionally scaled to fit 1280×720 and capped at 2 MiB,
then sized for the inline mail column as described above.
DEBUG logs include source/output dimensions, never image contents.
No photo files, retained
gallery, image paths or raw image data are written to event history or logs.
The camera stops immediately after capture/failure and pending capture is
cancelled on exit. A packaged macOS app needs `NSCameraUsageDescription` and the
camera entitlement when sandboxed; denied access is not reset automatically.

For camera, Bluetooth and WLAN location consent while developing, launch the
live source tree through:

```bash
.venv-python315/bin/python -B -m scripts.run_development
```

This creates an ignored `.development/swiftGuard Development.app` with its own
stable bundle identifier, `NSCameraUsageDescription`,
`NSLocationUsageDescription`, `NSLocationWhenInUseUsageDescription`
and `NSBluetoothAlwaysUsageDescription` (all also German) and an ad-hoc
signature. It copies the actual framework interpreter, not Python's launcher
trampoline, and reuses this virtualenv's libraries. Sources stay editable; the
installed Python and production bundle are untouched. macOS can then request
camera consent for **swiftGuard Development** when enabling the webcam option,
Location Services consent when starting enabled WLAN monitoring, and Bluetooth
consent when starting enabled Bluetooth monitoring.
Production bundles contain the same purpose keys. Launching bare
Python from an IDE is not equivalent: missing location purpose metadata is an
explicit error, not a reason to modify the system Python installation.
`--build-only` builds/verifies without starting the app or requesting consent.
Consent still requires the user's approval; build validation never takes a photo
or requests location access.

SMTP uses the standard-library `smtplib` and `EmailMessage`. SSL/TLS and STARTTLS use system
certificate and hostname verification. STARTTLS failure never falls back to
plaintext. Explicitly selected unencrypted SMTP sends credentials and mail in
plaintext, including to remote servers; the settings page warns of this risk.
SMTP authentication remains required. Addresses use the
shared `email-validator` normalization; SMTPUTF8-only local parts are rejected.

A private `QProcess` worker receives credentials through stdin, never arguments.
In source runs it starts `core.notifications.mail` as a module from the app
root. Compiled apps re-execute their own binary with `--smtp-worker`, using
Qt's actual application executable path rather than Nuitka's `sys.executable`,
which can name the bundled Python library instead. This private entry runs
after production path hardening but before GUI startup, configuration,
single-instance checks or monitoring. Embedded logo resources remain
importable outside the GUI process. Abnormal worker termination
is reported separately from networking failures; no raw subprocess stderr or
credentials are exposed. Worker diagnostics distinguish startup failure,
crash, invalid reply/exit and allowlisted internal exception types. Logs
include exit codes, Qt error categories and whether stderr was present,
never its contents, exception messages or SMTP replies. A startup failure
also reports whether the executable and working directory exist.
Local TLS transport coverage includes HTML and the
embedded logo, rather than testing plain-text-only delivery.
Each active request has a thirty-second execution deadline from worker launch
and ten-second socket timeouts. Time waiting in the queue is not part of that
execution deadline.
The worker allows two seconds for the local hostname lookup used for SMTP
EHLO. It uses smtplib's local FQDN or address-literal selection when available,
and falls back to `[127.0.0.1]` if the lookup fails or times out. Some servers
may reject that fallback. Mail-server name resolution still uses the system
resolver and is bounded by the overall worker deadline, not the socket timeout.
One worker runs at a time, with at most eight queued requests. Overload, partial
recipient rejection, timeout and cancellation are visible; there is no silent
drop or automatic retry. Process exit cancels outstanding mail, it does not leave
a detached sender. SMTP acceptance is reported as acceptance, not final delivery.
Transport outcomes are retained in history without credentials or addresses;
incomplete configuration is shown in Responses and logged without secrets.
No real credential or external-email validation is performed by automated tests.

With a tray available, configured startup is hidden; unfinished initial setup
shows the main window so the inactive state is explicit.
Clicking the menu icon toggles the
main window and its subordinate windows without stopping protection or countdowns.
Without a tray, a logged fallback shows the main window to keep it reachable.
Outside clicks dismiss the cluster; `--dev` restores developer tools on reopening.
Ctrl+Shift+D also opens developer tools.
In `--dev`, the status-notice selector includes **FileVault disabled (preview)**.
It previews the same clickable footer and macOS settings destination without
changing disk encryption or the real FileVault check result. Choosing a different
preview restores the real warning state; background checks do not clear an
explicitly selected preview.

## Persistent history

Normal launches use the rDNS application-data directory's `history/events.sqlite3`
(on macOS, normally
`~/Library/Application Support/dev.lennolium.swiftguard/history/events.sqlite3`).
Development launches use the separate `development/events.sqlite3` beneath that
application-data directory so requested simulations do not enter normal history.
Neither database receives sample history on ordinary startup, or is distributed
as a source or Qt resource asset. Existing retained history is not reseeded;
history is read only from the mode's managed path, without importing databases
from other locations.

The CLI does not override history locations. Tests and internal screenshot
captures explicitly request `seed_demo=True` for
sample state or `monitoring=False` for isolated windows. Neither is a runtime
CLI shortcut that disables normal monitoring.

SQLite commits each queued event and grouped edit in submission order, together
with its captured pending-incident snapshot. The live UI updates before commits;
an event shown in the UI is not evidence of durable storage. The common history
retains **30 days and at most
5,000 events**, whichever limit removes an entry first. Retention runs when
opening, reading or writing history, not on every countdown frame. Grouped edits
retain at most 256 individual changes per event. Old alarms are subject to the
same limits as other entries. This is not a permanent archive or a byte-size cap;
SQLite reuses freed pages, so the file need not shrink after pruning.
For scale, 5,000 representative snapshot events occupied about 5 MiB in a local
measurement; 5,000 groups containing 256 edits each occupied about 137 MiB.
These are examples, not file-size limits. Each stored event or pending snapshot
has a 64 KiB UTF-8 JSON budget. Older, oversized retained snapshots are reported
as unavailable, not truncated. Loading decodes one row at a time. An unexpected
row count beyond the retention limit plus one append aborts the transaction
instead of performing an unbounded cleanup. Age pruning
removes expired creation timestamps first; overflow removes the oldest inserted
rows so the latest retained history remains.

When an unresolved alarm survives an application stop, the next launch records
it once as **interrupted**, with its original trigger and protection snapshot.
It does not invent a successful defusal or a completed response, or restart the
countdown. The last transaction can still be lost during storage/power failure.
Startup verifies settings independently. If history validation, recovery or
loading fails, monitoring can still start with those verified settings. Failed
recovery rolls back rather than consuming a pending alarm or replaying it.
The writer does not open a replacement database in that session.
All subsequent history writes use a dedicated worker-owned SQLite connection.
The bounded queue holds at most 1,024 waiting jobs. Waiting and in-flight work
share a 32 MiB accounting budget, including distinct pending-incident snapshots
and an allowance for Python string and grouped-edit overhead. This is not a
limit on total process memory or on the retained live history. Raw snapshot
text exceeding 64 KiB of UTF-8 is rejected before enqueue or JSON encoding;
the live history shows a bounded diagnostic instead of retaining oversized
event text. The 64 KiB serialized limit remains independently enforced.
Storage errors or
queue overflow latch a visible **History not saved** footer warning and log a
sanitized category. At startup and during monitoring, loss of persistent history
also opens the integrity warning with a history-specific explanation. Production
requests one fixed `HIBERNATE`, independent of user rules, using the same
authenticated, bounded, no-replay path as a configuration checksum failure.
This request does not trigger shredding, email or camera use. Development and
nonmonitoring sessions do not send it. Independent protection requests continue
even when durable history is unavailable; further writes are rejected explicitly
until restart. A failed queue is not silently retried or replaced with a new DB.

Normal authorized quit allows up to two seconds of asynchronous best-effort
draining while the Qt event loop remains responsive. Forced exit, OS termination,
an exceeded drain deadline or a crash can lose queued records. A pending
incident can only be recovered if its snapshot reached disk; a response may have
been requested before its history record commits. SQLite transactions still
atomically update the event, pending state and retention for each completed job.
The worker is not joined on UI teardown, and a blocked OS file operation cannot
be forcibly cancelled safely.
The parentless history signal bridge is retained while its worker is running.
After the worker stops, queued retirement deletes the bridge on its Qt owner
thread rather than leaving native destruction to Python GC on a worker.
The database contains device/network identities and event snapshots, but no SMTP
passwords. Persistent databases use SQLCipher-compatible AES-256-CBC page
encryption with HMAC-SHA-512 page authentication through `apsw-sqlite3mc`.
Purpose-separated HKDF-SHA-256 keys for configuration and history are derived
from the existing Keychain root; no additional Keychain item is created. The
binding keeps SQLite temporary storage in memory and encrypts rollback journals.
Page authentication detects modified or corrupted pages when they are read; it
does not prevent deletion, replay of an older valid database, or establish
independent audit evidence. The periodic configuration hash monitor does not
cover the database. History is never used to reconstruct or grant device
approvals; only authenticated configuration is authoritative for authorization.
SQLite uses a local file, not a remotely authenticated database connection.
The database and existing journal files must be private `0600`, owned by the
user, regular and singly linked, in a private owned directory. An unsafe file is
rejected rather than chmodded. On macOS, SQLite opens relative to the parent
directory's volume/file ID; directory changes during the open invalidate the
connection before SQL runs. A rollback journal left by an interrupted write is
restored and removed before this directory watch starts; journal pages that do
not authenticate with the history key stop the open. The writer must reopen the
startup file identity.
Processes running as the same user and administrators can still alter or delete
the files. Page HMACs authenticate content when read, not its freshness or
completeness. Detecting deletion or rollback requires independent trusted state
or a remote copy. The [whitepaper's storage-key diagram](../../WHITEPAPER.md#storage-keys-and-database-access)
documents the root, derivation labels and separation from helper signing.

The UI initially materializes 100 newest matching rows and loads additional
batches while scrolling. Search covers all retained events, including unloaded
rows, with cached localized search text. The timeline can navigate the full
matching history and materializes an older selected row when necessary.
The bounded canonical history is loaded in memory; filtering is local to preserve
translated search, not an unbounded SQL result or a separate archive.
