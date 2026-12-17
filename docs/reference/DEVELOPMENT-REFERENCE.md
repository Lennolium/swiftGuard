# Development and UI reference

This reference covers source layout, isolated checks, UI behavior, translations
and resource builds. Run commands from `src/swiftguard/` unless noted otherwise.
See the [app README](../../src/swiftguard/README.md) for environment setup.

## Files

| Path                                                   | Purpose                                                                                     |
|--------------------------------------------------------|---------------------------------------------------------------------------------------------|
| `main.py`                                              | Small application entry point                                                               |
| `ui.py`                                                | Compatibility imports for the UI's public entry points                                      |
| `presentation/`                                        | Window coordination, graphics, themes, widgets and history presentation                     |
| `presentation/app/`                                    | Application entry, process lifecycle and protection session                                 |
| `presentation/controllers/`                            | Preferences, shredding selections, notifications, updates and login-item bindings            |
| `presentation/components/`                             | Reusable widgets, controls, buttons and delegates                                           |
| `presentation/styling/`                                | Themes, stylesheets, icons and branding rendering                                           |
| `presentation/views/`                                  | Status/history rendering, tray and integrity warning                                        |
| `presentation/pages/`                                  | Event/device/response/settings builders and page-local updates                              |
| `core/protection/`                                     | Protection state, sensor parsing and acquisition ownership                                  |
| `core/storage/`                                        | Encrypted preferences, verified writes, integrity and history                               |
| `core/platform/`                                       | Native authentication, login items, startup, audio and updates                              |
| `core/notifications/`                                  | Bounded SMTP workers and consented camera acquisition                                       |
| `development/`                                         | Explicit opt-in fixtures and simulation commands                                            |
| `core/config.py`                                       | Shared retention limits, history and configuration paths                                    |
| `core/protection/model.py`                             | Live protection state, persistent settings and history coordination                        |
| `core/protection/devices.py`, `rules.py`, `events.py`    | Device identities, protection rules and event records                                       |
| `core/protection/incident.py`                          | Countdown ownership, authorized transitions and typed expiry handoff                        |
| `core/protection/incident_records.py`                  | Incident snapshots, operation types and response requests                                   |
| `core/protection/responses.py`                         | One-shot local response coordination and deadlines                                         |
| `core/protection/response_records.py`, `response_preview.py` | Response records, adapter contract and cancellable preview                             |
| `core/storage/event_store.py`                          | Authenticated encrypted SQLite snapshots, recovery and retention                            |
| `core/storage/event_codec.py`                          | Bounded event encoding and strict stored-event validation                                   |
| `core/storage/history_writer.py`                       | Bounded serial background persistence and best-effort drain                                 |
| `core/storage/history_snapshot.py`                     | Immutable queued writes and conservative memory accounting                                  |
| `core/protection/monitor.py`                           | Asynchronous device/WLAN/power acquisition and subscription lifecycle                        |
| `core/protection/profiler_fields.py`, `*_inventory.py`  | Shared profiler-field validation and sensor-specific snapshot parsing                        |
| `core/protection/apple_*_models.py`                    | Apple product-family display-name tables, not approval evidence                              |
| `core/protection/observation.py`                       | Window-independent acquisition ownership, baselines, failures and lifecycle                 |
| `core/storage/preferences.py`                          | Typed versioned preferences and ordered document decoding                                    |
| `core/storage/preference_values.py`, `preference_sections.py`, `device_approvals.py` | Scalar, section and device-approval record validation                |
| `core/storage/preference_writer.py`                    | Pending preference edits, debounced commits and failure latch                               |
| `core/storage/settings.py`                             | HKDF-derived configuration keys, authenticated writes and Keychain boundary                 |
| `presentation/controllers/preferences.py`              | Preference control bindings and verified-state restoration                                  |
| `core/notifications/mail.py`                           | Verified SMTP transport, bounded private worker and deadlines                               |
| `core/notifications/mail_copy.py`                      | Localized mail text and response-status labels                                              |
| `core/notifications/camera.py`                         | Consented asynchronous in-memory photo capture and deadline                                 |
| `presentation/controllers/notifications.py`            | Alarm/test mail orchestration, photo results, feedback and cancellation                     |
| `core/platform/authentication.py`                      | Native password/Touch ID policies and cancellable authentication                            |
| `core/platform/filevault.py`                           | Bounded read-only FileVault status probe                                                    |
| `core/platform/core_audio_controls.py`                 | UID-pinned native output-control reads and writes                                           |
| `presentation/app/diagnostics.py`                      | Recent-log collection and Qt diagnostic logging                                             |
| `core/platform/hotkeys.py`                             | Exclusive native global shortcut registration without keyboard monitoring                   |
| `core/platform/shortcut.py`                            | Shared physical shortcut validation and known system exclusions                             |
| `presentation/app/hotkeys.py`                          | Session-owned shortcut lifetime, verified settings and rollback                             |
| `presentation/components/shortcut.py`                  | Focused keyboard recording, cancellation and clear controls                                 |
| `presentation/pages/shredding.py`                      | Shredding dialogs, target-list rendering and selection-controller bindings                   |
| `presentation/controllers/shredding.py`                | Selection commits, revisions and helper-result admission, independent of widgets             |
| `presentation/components/controls.py`                  | Timeline, timer ring, dropdowns, checkboxes, scrolling and outside-click adapter            |
| `presentation/components/navigation_tile.py`, `collapse_button.py`, `sensor_tile.py` | Individual navigation and sensor widgets                             |
| `presentation/components/window_motion.py`, `device_motion.py`, `label_motion.py`, `notice_motion.py` | Window, device-row, label and notice animations              |
| `presentation/views/status_item.py`                    | Public AppKit status item and Qt tray fallback                                              |
| `presentation/styling/icons.py`                        | Cached, pixel-density-aware SVG icon rendering                                              |
| `presentation/i18n.py`                                 | System language resolution, Qt translators and live UI bindings                             |
| `presentation/styling/styles.py`                       | Cached QSS loading and theme token substitution                                             |
| `presentation/styling/themes.py`                       | Palettes, stored appearance normalization and system color-scheme resolution                 |
| `resources/assets/icons/*.svg`                         | Editable UI symbols using `currentColor`                                                    |
| `resources/assets/branding/banner-template.svg`        | Text-only logo with visible grayscale preview colors                                        |
| `resources/assets/branding/tray-template.png`          | Prepared monochrome tray symbol with transparent lock cutout                                |
| `resources/assets/branding/grain.png`                  | Shared precomputed transparent grain patch                                                 |
| `resources/assets/styles/*.qss`                        | Base styles and component stylesheet templates                                              |
| `resources/translations/swiftguard_*.ts`               | Editable Qt Linguist translation sources                                                    |
| `resources/translations/swiftguard_*.qm`               | Compiled catalogs loaded at runtime                                                         |
| `resources/resources.qrc`                              | Editable application resource manifest                                                      |
| `resources/resources_rc.py`                            | Generated Python module containing embedded Qt resources                                    |
| `resources/__init__.py`                                | Resource registration and UTF-8 resource reading                                            |
| `scripts/build_resources.py`                           | Catalog compilation and resource generation                                                 |
| `scripts/build_production.py`                          | Release phase ordering and artifact assembly                                                |
| `scripts/build_third_party.py`                         | Third-party preparation, source verification and release assembly                           |
| `scripts/upstream_sources.py`, `source_downloads.py`    | Pinned upstream catalog and bounded HTTPS-only downloads                                    |
| `scripts/archive_notices.py`, `source_comment_notices.py`, `distribution_notices.py`, `crate_notices.py` | Verbatim upstream license and copyright collection          |
| `scripts/release_metadata.py`, `release_headers.py`     | Release identity allocation and first-party metadata-header validation                      |
| `scripts/build_common.py`                              | Shared checked command runner and build environment                                         |
| `scripts/release_tests.py`                             | Release test and coverage phase                                                             |
| `scripts/scanner_reports.py`                           | Structured scanner report validation                                                        |
| `scripts/analysis/`                                    | Release scanner configurations and Pysa models                                              |
| `scripts/reset_settings.py`                            | Preview-first, explicitly confirmed macOS settings reset                                    |
| `scripts/helper_soak.py`                               | Repeated helper canary rounds against a test server or development helper                   |
| `tests/presentation/test_window.py`                    | UI, model and native integration regression coverage                                        |
| `tests/core/storage/test_event_store.py`               | Persistence, retention, recovery and error regressions                                      |
| `tests/core/storage/test_history_writer.py`            | Blocked/failed storage, ordering, queue limits and nonblocking shutdown                     |
| `tests/core/platform/test_hotkeys.py`                  | Native ABI fixture, registration conflicts, rollback and hidden-window routes               |
| `tests/core/protection/test_monitor.py`                | Sensor extraction, failure isolation and live UI updates                                    |
| `tests/core/protection/test_observation.py`            | Window-free sensor ownership, late-result, reactivation and cleanup regressions             |
| `tests/core/storage/test_settings.py`                  | Encrypted settings, identity, tamper and failure regressions                                |
| `tests/presentation/controllers/test_notifications.py` | Isolated notification snapshots, eligibility, outcomes and late-callback checks             |
| `tests/presentation/app/test_session.py`               | Window-free shared ownership, audio, persistence and shutdown checks                        |
| `tests/core/protection/test_incident.py`               | Window-free transitions, immutable context, fresh auth, ordered handoff and one-shot expiry |
| `tests/core/protection/test_responses.py`              | Isolated dispatch, confirmation, simulation gate, deadlines and stale callbacks             |
| `tests/scripts/test_reset_settings.py`                 | Isolated reset scope, refusal and Keychain failure checks                                   |
| `tests/core/platform/test_helper_stress.py`            | Canary confirmation, burst limits, capacity probes, failure limits and cancellation         |
| `tests/presentation/controllers/test_self_test.py`     | Option-click self-test gating, authentication, cancellation, cleanup and notice expiry      |

Packages group code by responsibility rather than by individual classes or
functions. Shared history policy lives in `core/config.py`; implementation-local
constants such as the storage schema version and rendering dimensions stay with
their owning modules. Resources remain embedded at runtime, so the editable
assets and translation sources are not required beside a deployed application.

Tests mirror the source hierarchy under `tests/core/`, `tests/presentation/`,
`tests/development/` and `tests/scripts/`; package-level behavior can span several
source files. Shared deterministic clocks live in `tests/support/`, and
`tests.PROJECT_ROOT` supplies stable fixture paths after moving modules.
For example, run incident tests with
`QT_QPA_PLATFORM=offscreen .venv-python315/bin/python -B -m unittest tests.core.protection.test_incident -q`.

### Evolving encrypted settings

The fixed schema-1 fixture in `tests/core/storage/test_settings.py` represents
the encoders shipped in v1.0.0 and v1.0.1. Keep it independent of the current
encoder and extend coverage with a fixed fixture for each new schema.
`_RELEASE_1_FIELDS` is the frozen set of fields written by those releases; do
not add later fields to it. Within the top level and the existing sensor, rule,
SMTP and shredding sections, `_add_release_defaults` supplies current encoded
defaults for missing later fields, without modifying the authenticated source.
Existing fields keep their existing validation and compatibility defaults.
Each new field still needs an encoder, typed decoder and validation; test both
missing and invalid values, an existing explicit value, and encrypted save and
reload. Keep defaults safe for existing users and preserve protection and
consent semantics; never infer a device approval, switch or destructive action
from missing data. If a new default would change existing behavior, explicitly
implement and test a different upgrade value rather than changing behavior
silently. Changes to required fields, identities, other nested structures or
meanings require deliberate migration; the decoder cannot infer them.

For incompatible changes, introduce a new schema version and explicit,
validated migration from each supported previous version. Authenticate the
existing ciphertext and anchor before decoding or migration, retain the
existing write and failure guarantees, and never replace unreadable data with
defaults. Test upgrades from every supported release schema, including an
encrypted reload after an ordinary edit, approval and revocation behavior,
invalid inputs, interrupted writes and unsupported newer versions. A new
application release by itself does not change the schema version. Do not rely on
older versions preserving unfamiliar fields inside `Redesign` on downgrade;
block incompatible versions rather than silently losing settings.

`presentation/app/session.py` owns the protection model, one shared preference
writer, observation, notifications, mail, camera and countdown audio. The window
keeps a model reference for rendering and commands, not a second owner. It binds
widgets to session/controller interfaces and closes the session once rather than
managing individual backend lifetimes. Optional audio observes model timing and
pending preferences without reading widgets. Authentication preference guards
and accepted edits live together in the preference controller; actual native
authorization remains in the protection model.

The model delegates incident timing and authorization transitions to
`IncidentLifecycle`; it does not maintain a parallel mutable incident state.

The window handles page construction, layout, themes, tray
placement, focus recovery, UI notices and rendering. UI-facing update/login-item
controllers own their network/process work and expose their own cleanup. There
are page-local settings operations in `presentation/pages/settings.py`; window
methods remain signal-compatible adapters. The public `ui.py` facade remains
available to external callers, while internal code imports package modules directly.
There is no generic event bus or dependency container. Existing import modules
re-export extracted records and widgets; implementation modules import their
leaf dependencies directly. A re-export does not redirect a callable's global
lookups: tests that replace implementation dependencies must patch the module
that owns the callable. Explicitly retained seams, such as the model clock and
worker command entry points, stay in their original modules.
Device-policy equality lives beside `DeviceIdentity` in
`core/protection/devices.py`; the storage approval codec does not import the
live protection model. Its existing storage import paths remain aliases.

The device-row selector only computes display representatives. Refresh
explicitly restores forgotten rows that reconnect or acquire a policy, before
synchronizing widgets, so display calculations alone never queue a write.

`ProtectionSession` captures a frozen `ResponseSelection` at incident start.
Disarming live developer responses replaces only its consent field; rearming
does not upgrade an existing incident.

`ShreddingSelection` owns selected paths, the response switch, selection
revisions, pending permission-check revisions and synchronous selection
commits. The page retains dialogs, helper submission and widget updates.
Window selection attributes forward to the controller for compatibility;
there is no second selection copy. Failed commits leave the accepted selection
unchanged. Permission results consume their captured revision once and reject
stale selections. Confirmed-result cleanup remains limited to request targets
and does not require an open settings authorization. Picker/access-dialog
lifetimes and foreground waits remain in the page. The controller does not
own helper workers or their deadlines.

In source runs, the SMTP worker uses
`python -B -m core.notifications.mail` from the project root; production
binaries use their private `--smtp-worker` entry. Template fallbacks and
source login commands resolve that same root despite the package nesting.

Production login startup uses Launch Services (`/usr/bin/open -a`) to open
the verified production bundle, never `Python main.py`. The private
`~/Library/LaunchAgents/dev.lennolium.swiftguard.plist` associates the job
with the app's bundle identifier so macOS can use its name and icon.
Bundle recognition also handles Nuitka reporting its bundled `Python` as
`sys.executable`. Source and development-consent bundles retain the Python
launcher. The app reads login startup state at launch and applies user changes
asynchronously. Failures remain visible. Uninstallation removes swiftGuard's
login item and system helper LaunchDaemon, but leaves unrelated jobs alone.

Preference controls submit only edited fields to a shared `PreferenceWriter`.
It coalesces edits for 500 ms and merges them into the latest authenticated
`ConfigurationStore` preferences at commit time, preserving intervening rule,
sensor and approval changes. Update checks and incident mail use the same flush
boundary without depending on the Settings page. Failed commits discard pending
edits, restore verified controls and block further writes. Normal shutdown
flushes pending edits; fatal shutdown cancels them.
Database destinations remain in application data, never in `resources/`.

Run regression tests from this directory with
`.venv-python315/bin/python -B -m unittest discover -s tests -t .`.

### Test coverage

History persistence closes asynchronously during normal UI shutdown. At
interpreter exit, it first retires Qt notifications and then waits at most its
two-second drain budget, before Qt destroys signal sources. Incomplete draining
is logged explicitly; the GUI shutdown path never joins the worker.

The local Semgrep worker-environment checks follow the split between
`worker_with_executable` and `worker_process`: direct command construction must
clear its environment, and delegation to the factory is checked alongside a
separate factory rule. These are structural checks, not interprocedural proofs.

Response and authentication preference edits join the existing 60-second
history groups only after successful persistence. Repeated switch transitions
retain their original edit times, even when persistence coalesces them into one
write. Auditing is allowlisted to countdown sound/volume, shredding enablement,
closing file-blocking apps, and the three authentication switches. Selected
paths, SMTP fields and unrelated preferences are never included in this audit.

The badge workflow publishes changed coverage and analysis counts through a
pull request after a successful CI push run on `main` with ARM coverage and
analysis. It validates that only the four generated CI marker sections in
`README.md` and `README.de.md` changed.
`BADGE_UPDATE_TOKEN` must be a fine-grained PAT restricted to this repository
with Contents and Pull requests read/write permissions. Store it as an Actions
repository secret and renew it before expiry. The token is used only for
publishing the branch and managing the PR, not persisted in Git configuration.
Unlike PRs created with `GITHUB_TOKEN`, these PRs can run checks without manual
workflow approval. Repository auto-merge must be enabled; badge PRs request a
merge commit after required checks and branch rules are satisfied. Merged
automation branches are deleted automatically.

English UI expectations
select their language explicitly; wheel animation tests advance the animation
clock rather than relying on a short real-time sleep. The native process-stop
fixture compiles its own inert child instead of copying an Apple platform
binary. The README coverage badges link to their CI measurement; use a fresh
local run when assessing changes that are not in that snapshot.

Install the existing development requirements, then measure Python line and
branch coverage with the same isolated tests (never opt into the live helper
test merely to increase coverage):

```sh
.venv-python315/bin/python -m pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen .venv-python315/bin/python -B -m coverage run -m unittest discover -s tests -t . -q
.venv-python315/bin/python -B -m coverage report
.venv-python315/bin/python -B -m coverage html
open ../../build/coverage/python/html/index.html
```

`coverage report` displays the combined score when branch measurement is enabled;
`coverage json` writes `../../build/coverage/python/coverage.json` and exposes
separate `totals.percent_statements_covered` and
`totals.percent_branches_covered` values.

The coverage settings in `pyproject.toml` measure `core`, `presentation` and `development`, including
unexecuted modules. Generated Qt resources, tests and maintenance scripts are
outside that denominator. Reports are local and git-ignored; run the report
commands even if unittest reports a failure, and never describe failing tests
as a passing coverage gate. `coverage xml` produces a CI-consumable report.
The Python report does **not** measure the Rust helper or native frameworks.
Helper tests are run separately with `cargo test --locked` in
`../swiftguardhelper`.

Coverage is evidence of execution, not correctness or security. There is no
universal safe percentage; 50% is not a suitable release assurance target for
this tool. Aim for at least 85–90% overall line coverage and strong branch
coverage, with every identified authorization, link/path, replay, timeout,
cancellation and failure-mode invariant explicitly tested. Critical security
boundaries deserve near-complete relevant branch coverage, adversarial tests
and review, regardless of the overall UI percentage.

Prepared branding assets need no runtime SVG filtering, cropping, tracing or
per-pixel tray processing. The monochrome wordmark renders
at the display's device-pixel ratio and receives its colors with an
alpha-mask fill per group: `swift` uses the theme's neutral text color (dark in
light themes, light in dark themes), while `Guard` uses its accent.
Rendered variants are cached; no custom XML preprocessing or
source SVG rewriting is involved.
The source SVG uses two opaque gray shades so it is readable in image editors
and on light or dark preview backgrounds. Those RGB values do not affect the
app: each group's alpha mask is recolored with its theme color.
The app decodes and caches the shared 420-pixel grain patch from embedded
resources instead of generating noise points on the first paint.

SMTP/TLS and MIME-message imports occur only inside the private mail worker's
entry/delivery functions, not during UI startup. QtMultimedia and address
validation remain preloaded; the countdown/alarm path does not defer those
imports or add a warm-up step.
Alarm and paused states use their
dedicated icons rather than the normal tray logo.
An expired, unacknowledged response keeps the exclamation icon even if a later
event starts another countdown. Only the incident banner's cross acknowledges an expired response;
simulation and real monitoring use the same state.
The alert SVG uses an explicit filled dot because Qt does not render a
zero-length path.

The banner is 84 logical pixels wide; its preview colors remain independent
of the rendered theme. UI icons use 24 × 24 SVG viewboxes with explicit stroke
widths and rounded joins/caps. Keep `currentColor` in editable files: the icon
loader substitutes the theme color once, caches the vector and pixel variants,
and renders at the actual target size and device-pixel ratio. Buttons request
17 logical pixels explicitly instead of scaling a 17 px image to Qt's default
16 px icon size. Custom-painted controls and native tray images also request
the screen's pixel density.
Closed dropdowns ignore wheel changes, including while focused, so wheel and
trackpad events continue to the surrounding scroll area. Open dropdowns retain
their normal list scrolling and explicit selection behavior.

## Interaction

Opening Settings normally resets its content to the top, including after
focus restoration. "Configure email" instead aligns the Email delivery
heading with the viewport's top edge and focuses the SMTP host field.

The main window fades in over 220 ms. Auxiliary panels fade in over 220 ms
while sliding down 12 pixels, and fade out over 150 ms while sliding back up.
The transitions do not delay interaction. Hiding or shutdown retires
unfinished reveals; reopening starts a fresh reveal. Alarms,
critical outcomes and configuration failures bypass or cancel reveals so
urgent information is fully visible immediately. macOS Reduce Motion
disables the effect; unsupported offscreen/minimal/Wayland platforms use
immediate presentation. Native permission dialogs and file pickers remain
under the operating system's control.

### Events and history

Events have expandable details, per-device approval actions, search and a sensor
filter. The count sits beside the header. Pixel scrolling preserves position;
mouse-wheel steps ease to their target. The compact timeline supports dragging
and Left/Right keys, with spaced markers in dense histories. Today's rows show
the time; older rows show the local date. Expanded details include dates for
individual edits. When matching history spans multiple days, the timeline
labels its visible endpoints with dates rather than times.

Sensor and response edits are grouped independently. Device approvals are
grouped per exact device with timestamped transitions. A non-settings event,
60 seconds of category inactivity or a protection-state change starts a new
group. Repeated timer steps coalesce. Device activity shows only historical
active/paused state; protection outcomes retain their response snapshots.
Triggered responses have neutral cards with red icon/text; alarm and defusal
markers retain semantic colors.

### Sensors and responses

Sensors have independent monitored/excluded controls. Global pause retains
their selections. A reserved two-line status hint keeps the main window stable
while resuming and reacquiring sensor baselines; setup guidance can still
expand. The sensor panel has a fixed two-line summary above its tiles, replacing
the introductory text while loading or showing failures. Toggling sensors
therefore does not insert transient space below the tiles or change panel
height. Compact status lines elide instead of changing window geometry; full
text remains available to accessibility and through tooltips.

Response settings take effect immediately for future incidents. The 0–120
second ring supports arc clicks, dragging and direct numeric entry. Enter
commits; Escape cancels. Zero means an immediate response. Running incidents
keep their original response snapshot.

The time ring and event timeline expose slider values through Qt accessibility;
the countdown exposes a read-only progress value. Accessible edits follow the
same preference and selection paths as other UI input.

### Devices

The device panel groups connected and remembered/absent devices and provides
search, a connection filter and approval buttons. Connection and approval are
independent. Equivalent display identities with matching approval and
dead-man-switch states share a row, favoring a connected entry. Display grouping
is separate from canonical approval equality.

The centered, muted **Clear remembered devices** text action hides
disconnected, unapproved rows without dead-man switches. This display-only
filter is saved in encrypted settings and survives app restarts. A fresh
connection, approval or dead-man-switch assignment removes the row's filter,
so later disconnections remain visible again. Save failures restore the stored
display state and show the existing configuration error. Neither operation
changes sensor observations, authorizations or event history.

### Feedback and outcomes

Device connection changes fade briefly without recreating approval controls.
Main status text changes directly, without overlapping old/new glyphs; only its
color eases over 180 ms. Acquisition is neutral, while confirmed failures retain
immediate warnings. Helper status text crossfades, and device/shredding notices
expand or collapse over 160 ms. The auto-sized sensor panel uses a stable
summary instead of a height animation. Repeated identical refreshes do not
restart transitions; filtering alone does not animate device rows. macOS Reduce
Motion disables these effects and device-action width animation.

Alarm, countdown, defusal, critical-outcome and helper-unavailable feedback
appear immediately. Leaving incident or failure feedback also changes color
immediately, so no outdated warning/success color lingers. Monitoring, access
checks and protection actions never wait for animation.

The countdown contains only the centered number; its banner names the device.
During the countdown the navigation tiles and Settings/About buttons are
disabled. The tiles show today's alert-marked event count, excluding defused
entries, the connected-device count, or a locked label. The defuse button has
an orange glow, and the colored brand text and background mist turn orange.
A critical outcome turns them red until the outcome is dismissed.
Critical outcomes persist until dismissed with X; pausing does not clear them.
Defused outcomes also clear when protection is paused or superseded by a new
incident. Beenden opens a theme-matched confirmation; Geschützt bleiben is
the default and Escape cancels.

### Settings and footer

Settings offers Light, Dark, System, swiftGuard Classic, High contrast and
additional fixed palettes. Adaptive modes follow Qt's OS color-scheme
notifications. Email fields cover SMTP host/port, encryption,
username, masked password, sender and multiple recipients. A checkmark means
the fields are formally complete, not that the connection was tested.
Connection and test-email buttons use the isolated SMTP worker. Credentials
persist encrypted, never in logs or events.

STARTTLS is the default; implicit TLS is labeled SSL/TLS. Explicitly selected
unencrypted SMTP shows a warning that credentials and mail can be intercepted.
Standard ports change between 587/465/25;
custom ports stay. `email-validator` checks address syntax, including
internationalized domains. Live field validation disables DNS/deliverability
checks: it makes no network request and valid syntax does not prove a mailbox
exists.

The Security section offers opt-in authentication to defuse an incident,
pause protection or disable sensors, a separate option for opening and quitting,
and critical-settings authentication for response, timer, shredding and
device-policy edits. Enabling sensors requires no authentication. These
preferences persist encrypted and follow language changes; see
[native defusal authentication](RUNTIME-REFERENCE.md#native-defusal-authentication)
and the [critical-settings policy](../../WHITEPAPER.md#authenticating-the-person-at-the-mac). The
subordinate Touch ID checkbox is disabled until authentication is enabled and
the native adapter reports availability and enrollment. Disabled options are
visually dimmed. LocalAuthentication owns password and biometric entry; neither
passwords nor fingerprint data belong in the app.

The footer contains an optional context notice, Settings/About and Beenden.
Notices and icons accent on hover or in an active context without background
flashes. Beenden has a neutral outline until hover/press. About includes a
GitHub repository link and a clickable `swiftguard@lennolium.dev` support
address that opens the default email client.

## Appearance and portability

Appearance defaults to System, following OS light/dark changes. Light uses
Default Light; Dark uses Default Dark with a muted blue-gray main-window spot.
The Settings selector provides System, Light, Dark, swiftGuard Classic,
Silver Mist, Coastal, Northern Light, Dune and High contrast.
System, swiftGuard Classic and High contrast resolve to light or dark palettes
from the OS color scheme and follow live changes without a restart.
Explicit Light, Dark and other fixed palettes do not follow the OS.
`normalize_appearance` and `resolve_theme` in `presentation/styling/themes.py`
provide shared normalization and palette resolution for startup, preference
restoration and live scheme changes. Saved `classic_light` and `classic_dark`
values normalize to the combined Classic mode; internal palette keys remain
available for rendering and development previews.

High contrast uses white/black surfaces in its light/dark variants, with
contrasting text, accents and control boundaries, without decorative gradients.
On first setup, macOS Increase Contrast selects it without overriding an
existing appearance choice. Its primary/muted/accent text palette meets a 7:1 contrast
ratio on normal and selected surfaces; control boundaries exceed 3:1.
Countdown and editable timer rings use a white remaining track with a dark outline
and a solid active arc, rather than adjacent dark gray and blue fills.
Both swiftGuard Classic variants use the rose accent RGB(234, 121, 135).
Their card highlights and editable timer ring use a rose, magenta and violet
gradient, independently of the main-window background spots.
Default Light retains its controls and ring
gradient, with the same localized graphite spot/grain as Silver Mist. Other
development themes use subtle main window-only spots, not tinted child windows.

Maintained Python modules have an executable shebang, an English module overview,
project metadata, typed signatures and English class/function docstrings.
Docstring descriptions start on the line after the opening quotes; a blank line
separates the closing quotes from code. Functions document results with
`:return:` and `:rtype:`, including methods returning `None`.
Use concrete types and narrow optional values before accessing them; annotations
are static contracts, not runtime input validation.
`resources/resources_rc.py` is generated by Qt and is not hand-documented or given
a custom header; rebuild it with `python -m scripts.build_resources` rather than
editing it.

Install development tooling with `python -m pip install -r requirements-dev.txt`.
Use the scoped Ruff checks in **Checks and previews** for Python layout and
double-quoted strings. Formatting without `--check` modifies files; run it only
on the specific first-party files intended for editing.
Run `python -m mypy` from this directory to check the maintained application/build
modules using `pyproject.toml`. The generated resource module is excluded. The regression
suite also checks annotation/docstring coverage in tests, which include deliberate
invalid inputs and dynamic Qt spies outside the application type-checking scope.

Qt stylesheets live in `resources/assets/styles/`: `application.qss` contains shared
styles; the other templates style labels, dropdowns, protection controls and
incident banners. `$token` placeholders receive palette or state values from
`presentation/styling/styles.py` and the UI. Templates are cached and missing files/tokens raise errors.
Run `python -m scripts.build_resources` and restart the app after editing QSS. Custom-painted rings, icons and surface
gradients remain in their painter code; they are not Qt stylesheet rules.

Surfaces are Qt-painted, not desktop blur or Apple's native Liquid Glass.
The layout and graphics are portable; Linux rendering and integration remain
unverified. Tray geometry, outside-click dismissal, system theme detection and
Wayland/X11 positioning depend on the desktop. macOS's selected status-button
background uses public AppKit APIs; other platforms use the Qt tray fallback.

## Translation contributions

Settings includes **System / Deutsch / English**, defaulting to System.
The first supported language in Qt's system UI-language preferences is used;
unsupported preferences fall back to English. Manual selection takes effect
immediately across pages, notifications, tooltips, accessible labels and existing
event history. System mode re-resolves on Qt's locale-change notification;
platforms that do not deliver it require restarting after an OS language change.
Dates use the selected locale (the system's regional locale in System mode).
The selected language mode persists in authenticated encrypted preferences.

Qt Linguist `.ts` files are UTF-8 XML and can be edited with Qt Linguist or any
text editor. English is the source language in Python, including canonical model
values; German translations remain separate from UI logic. German UI text uses
informal address ("du"), including warnings, without omitting security limits.
`.qm` files are generated assets: **do not edit them directly**.
No translation service or runtime compilation is used.

Update source references, then translate new/unfinished entries:

```bash
.venv-python315/bin/pyside6-lupdate -extensions py \
  presentation development core \
  -source-language en -ts resources/translations/swiftguard_de.ts resources/translations/swiftguard_en.ts
```

Keep the shared `swiftGuard` context. Static source strings use
`QT_TRANSLATE_NOOP("swiftGuard", "...")` and presentation bindings; dynamic
messages use `translate("swiftGuard", "...")`. Preserve named placeholders
such as `{device}` and `{seconds}`; translators may reorder them. Counted
messages use Qt's `%n` plural forms: fill every `numerusform`. Do not translate
device identities, SMTP credentials or internal enum values. Model data stays
canonical; only its presentation is translated. Keep warnings clear and accurate.
Qt's bundled widget catalogs are loaded too, where available.

Compile catalogs and rebuild the embedded resources after editing:

```bash
.venv-python315/bin/python -m scripts.build_resources
```

To add another language, add its endonym/code to `LANGUAGES` in `presentation/i18n.py`, create
`resources/translations/swiftguard_<code>.ts` with `lupdate -target-language <code>`, translate
and add its `.qm` to `resources/resources.qrc`, then rebuild resources. The settings dropdown and system-language resolver use that
registry automatically. Regression coverage checks completed entries, preserved
placeholders, plural forms and live switching without protection-state changes.

`main.py` is the entry point for running and packaging the application.
`presentation/window.py` implements `SwiftGuardWindow`; package modules
separate protection, storage, platform, notification and UI responsibilities.
The installed macOS bundle can still be named `swiftGuard.app`; `.app` is not a
Python source filename. The shared Qt translation context is `swiftGuard`.

## Resources and packaging

The application uses Qt's resource system, not working-directory paths. Logos,
QSS and compiled catalogs load from `:/swiftguard/...`.
`resources/resources.qrc` lists the application assets; `scripts/build_resources.py` also embeds
the installed Qt base widget catalogs for each supported language, then invokes
`pyside6-rcc` to generate `resources/resources_rc.py`. This build step does not run at
application startup. Keep editable source assets, the `.qrc`, `.ts`/`.qm` catalogs
and the generated module in sync. Do not edit `resources/resources_rc.py` manually.

About displays the canonical version, build and clickable license beside the
logo, bottom-aligned, from `core/config.py`, synchronized by the release builder.
The license link opens the verbatim GPLv3 text from the repository root's
`LICENSE`, embedded during resource builds and readable offline.
Support uses a mail icon; **Licenses** uses a document icon and
sits beside GitHub and Support and opens the read-only acknowledgements Markdown
panel. Maintain its content only in the repository root's
`ACKNOWLEDGEMENTS.md`.
`scripts.build_resources` embeds that document automatically as
`:/swiftguard/ACKNOWLEDGEMENTS.md`; no second text copy needs manual editing,
and installed apps do not need access to the repository. Rebuild resources
and restart after editing it. Review the dependency/license inventory against
the actual artifacts before a release.

Importing `resources` registers the embedded collection. A Python app bundler
follows that import into `resources_rc`, so these assets need no separate
data-file paths in a macOS `.app` (or Linux bundle). PySide6 libraries and the
appropriate Qt platform plugins must still be packaged by the bundler. The
production builder creates a standalone macOS app and PKG. A regression test runs
the copied Python modules without any loose asset/translation directories.
`scripts/build_resources.py` is a development/release build tool only: its subprocesses
run `lrelease` and `rcc` when invoked explicitly. Rebuild after changing assets,
QSS or translations, then run Nuitka (or `pyside6-deploy`, which uses Nuitka).
Ship the generated `resources_rc` module as part of the compiled application,
not the build script or Qt command-line tools. At startup the app only imports
and registers the embedded resource bytes; it does not spawn a conversion
process, write assets or require Python/Qt build tools on the user's machine.
Qt's bundled translations retain Qt's applicable licensing requirements when
redistributed.

## Checks and previews

Ruff and mypy are explicit development tools. Neither runs when starting the
application or automatically as part of `unittest`. The CI workflow runs
lint, format and type checks separately; source development has no watcher.

Ruff uses PEP 8's 79-character code limit and the 72-character limit for
standalone comments and docstrings. `ruff check` applies available safe fixes
by default; `ruff format` applies formatting. The formatter cannot safely wrap
every string or comment, so remaining E501/W505 diagnostics need manual edits.
Unsafe fixes are not enabled. Importable modules keep the project's shebang
convention without being required to have executable file permissions.
Function definitions with more than one parameter put each parameter on a
separate line, including `self` or `cls`. Definitions with one parameter may
remain on one line. Add a trailing comma after the final parameter so Ruff
preserves the multiline layout. This applies to maintained Python files in
both the app and helper; generated files are excluded.

```bash
.venv-python315/bin/python -B -m ruff check --no-fix core presentation development scripts tests main.py ui.py resources/__init__.py
.venv-python315/bin/python -B -m ruff format --check core presentation development scripts tests main.py ui.py resources/__init__.py
.venv-python315/bin/python -B -m mypy --no-incremental
```

These checks do not modify source files. Mypy only reports type errors.
Module docstrings start with `file.py: Description` at the project root and
`direct_parent/file.py: Description` inside packages, without ancestor paths.

Release analysis setup and scope are documented in the
[build reference](BUILD-REFERENCE.md). Ruff's security rules run separately
with `--select S --no-fix --exit-zero` during builds to collect the report;
the release gate rejects nonzero Ruff security finding counts. This does not change the
default lint configuration. Pysa uses the models in `scripts/analysis/pysa/`, with
model verification enabled, rather than the bundled generic framework models.
The read-only FileVault status probe runs once per application start with a
three-second timeout. It has no periodic polling timer and never changes disk
encryption. Its displayed status is therefore a startup snapshot.
To check the models against inert positive and negative fixtures:

```bash
SWIFTGUARD_TEST_PYSA=1 .venv-python315/bin/python -B -m unittest tests.scripts.test_pysa_models -q
```

The fixture does not execute its synthetic commands. It requires the
analysis environment and application dependencies described in the build
reference.

Hypothesis is included in the development and build requirements. Its
generated tests cover protocol validation, request correlation,
simulation/outcome policy, preference and event serialization, and countdown
expiry/defusal across delayed timer schedules, without real hardware or helper
transport.

The test package defaults Hypothesis storage to `build/hypothesis/` in the
repository root. Set `HYPOTHESIS_STORAGE_DIRECTORY` before running tests to
choose another location.

```bash
QT_QPA_PLATFORM=offscreen SWIFTGUARD_LIVE_HELPER=0 .venv-python315/bin/python -B -m unittest tests.core.platform.test_protocol_properties tests.core.protection.test_incident_properties tests.core.storage.test_roundtrip_properties -q
SWIFTGUARD_TEST_SCANNERS=1 .venv-python315/bin/python -B -m unittest tests.scripts.test_scanner_rules -q
```

The opt-in scanner fixture checks exact finding locations for all 29 local
Semgrep rules, with positive and negative examples stored as `.txt` files in
`src/swiftguard/tests/scripts/fixtures/semgrep/`. It copies them to an isolated
temporary tree and scans absolute, relative and separate-directory targets
with the same explicit project-root setting as the build. No example code is
executed. Add both `ruleid` and `ok` annotations when adding a rule; the default
suite verifies that every configured rule has both kinds of fixture.
The rules are independently authored common CWE checks plus nine narrow
project regression checks; they are not an upstream Registry ruleset.
The opt-in tests also verify Gitleaks detection/redaction using synthetic input.
They require the analysis environment plus Gitleaks. The default
suite tests scan exclusions and release-inspection boundaries without external
scanner tools. Reviewed Ruff exceptions are scoped to specific lines;
`lint.external` preserves their comments during regular lint runs that do
not enable the separate security rules.

```bash
QT_QPA_PLATFORM=cocoa SWIFTGUARD_LIVE_HELPER=0 .venv-python315/bin/python -m unittest discover -s tests -t . -q
QT_QPA_PLATFORM=offscreen SWIFTGUARD_LIVE_HELPER=0 .venv-python315/bin/python -m unittest discover -s tests -t . -q
```

### Identity timing and connection failures

The helper emits one aggregated `identity_timing` record per pinned-code
admission/request. Success remains DEBUG, but failures retain durations and
the fixed failure phase at NOTICE priority. This permits post-failure diagnosis
without a continuously running DEBUG stream. `login_frame` and `request_frame`
identify frame failures; `health_session_lifetime` identifies session expiry.

An opt-in Rust diagnostic reads the protected installed app and its approved
pin, then measures immutable-tree and native static signature checks three
times singly and in three concurrent threads. It never connects to, stops or
installs the helper, enrolls keys or dispatches actions. It uses a path-created
static code object, not a live audit-token-bound guest, so it is not proof of
production authentication or end-to-end response latency. Normal Cargo test
runs skip it.

```bash
cd ../swiftguardhelper
cargo test --release --locked --lib \
  identity::code::tests::installed_app_static_signature_timings \
  -- --ignored --nocapture
```

For installed validation, build and explicitly install the matching app/helper
PKG and confirm the installed daemon plist selects `Standard`. Run repeated
non-destructive self-tests without a live DEBUG stream, then leave the app
running for at least 30 minutes to cover multiple nine-minute health
connection rotations. Compare app outcomes with helper failure phases and
request timings.

### Helper soak, fuzz and self-test

The production build and CI test jobs run a 200-round soak against the
release-configured test server when tests are enabled. CI runs both
architectures for code-changing pull requests and manual runs, but only ARM on
pushes to `main`. Documentation-only changes skip the test steps. CI fuzzes
each parser for 60 seconds on code-changing pull requests, manual runs and
weekly scheduled runs, and uploads crashing inputs as the `fuzz-artifacts`
artifact. Scheduled CI runs do not run the soak or source analysis.
The self-test stays manual. The default unittest suite only runs a short soak
smoke test when `target/debug/swiftguardhelper` exists. For local runs, build
the test server once from `src/swiftguardhelper` with `cargo build`, then run
the soak script from `src/swiftguard`:

```bash
# Unprivileged test server in a new hidden home directory (default):
.venv-python315/bin/python -m scripts.helper_soak --rounds 200 --seed 1
# No random pauses; burst rounds still have a 0.25 s settling interval:
.venv-python315/bin/python -m scripts.helper_soak --rounds 300 --min-interval 0 --max-interval 0 --seed 2
# Installed development helper; canaries are really shredded:
.venv-python315/bin/python -m scripts.helper_soak --development
```

`--rounds` accepts 1–1000 and intervals 0–60 seconds (defaults: 100 rounds,
0.05–1.5 s). It prints its seed first; pass it with `--seed` to repeat a
run. The script prints latency percentiles per phase, failure
categories and server-side refusals, then `PASS` or `FAIL`; the exit status
is nonzero on failure. Against the test server the largest burst fills all
eight helper sockets and a ninth client must be refused. With `--development`
at most six sockets are used. Power commands are never sent.

The `cargo-fuzz` targets `frame`, `request`, `signed_request`,
`worker_input` and `worker_report` cover the helper's parsers, not
concurrency. Stable Rust needs `-s none`:

```bash
cargo install cargo-fuzz --locked
cd ../swiftguardhelper/fuzz
cargo fuzz run -s none -O frame -- -max_total_time=60 -max_len=70000
```

`Done N runs` without a crash is a pass. A crash stops the run and saves the
input under `fuzz/artifacts/`; replay it with
`cargo fuzz run -s none <target> <artifact>`. `corpus/`, `artifacts/` and
`target/` are git-ignored.

Installed releases accept only the signed app, so they are checked with the
in-app self-test: Option-click **Check** in Settings, confirm and
authenticate. It runs up to 100 rounds. During burst rounds one of up to five
additional connections uses a normal login and STATUS as a read-only
response-readiness probe; the others use health-only logins. This does not
execute or measure an incident action. The test uses at most six of the
helper's eight sockets. The remaining
capacity is not exclusively reserved: other connections can occupy it.
A new incident or alarm requests cancellation. A sent helper operation may
already be running. The result is recorded in the event log.
`Rounds: 59/100` counts successful rounds out of those requested, not rounds
attempted. `Started rounds` reports attempts separately, and a known
cancellation reason is recorded. `Failures` counts individual failed
operations, so one burst round can add several. Production connections wait up to five seconds for a
native identity or signing worker; each worker still handles only one
operation at a time. Existing connection and request deadlines can end the
wait sooner. A busy or stalled worker can still cause a connection or request
to fail. Simulation soak tests do not establish that production identity and
Keychain checks succeed under load.

Cocoa checks require macOS. Previews composite only app-owned widgets, never
desktop contents. Tests call `capture_cluster` directly with an explicit target;
no screenshot CLI argument is needed.