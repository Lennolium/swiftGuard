# Changelog

## [1.0.0] - 2026-12-07

_Complete rewrite of the earlier USB-only application, with a new interface, broader monitoring and a separate privileged helper; see the [installation guide](https://github.com/Lennolium/swiftGuard/blob/main/INSTALL.md) and [security whitepaper](https://github.com/Lennolium/swiftGuard/blob/main/WHITEPAPER.md) before upgrading._

### Changed

- Restrict release source downloads to HTTPS, including redirects, and fail CI and release builds on Ruff security findings
- **Breaking:** Replace the legacy application with a Python/PySide6 interface and a Rust helper for privileged responses ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776))
- **Breaking:** Replace DMG distribution with separate Apple Silicon and Intel PKG installers and require fresh setup instead of migrating legacy settings ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776))
- **Breaking:** Support macOS 26 and newer, with unverified compatibility mode on macOS 14 and 15 ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776))
- Rebuild the menu-bar interface with dedicated device, sensor, response and event views, plus light and dark appearances ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776))
- Authenticate the app and helper mutually and validate installed code identities and native library loading before privileged actions ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776), [`30676b0`](https://github.com/Lennolium/swiftGuard/commit/30676b0))
- Group identical remembered devices and allow clearing disconnected entries without deleting approvals or dead-man switches ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776))

### Added

- Add Bluetooth, Wi-Fi and power monitoring alongside USB, with independently configurable sensors ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776))
- Add dead-man switches for trusted USB and Bluetooth devices and Wi-Fi networks, triggering a response when the selected identity disconnects ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776))
- Add optional SMTP incident notifications with webcam photo attachments ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776))
- Add best-effort shredding of selected files and folders through the privileged helper, subject to path checks and execution limits ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776))
- Add Touch ID authentication options for defusing, pausing, disabling sensors, opening and quitting the app ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776), [#62](https://github.com/Lennolium/swiftGuard/pull/62))
- Add authenticated access to critical response and device settings, limited to two minutes and revoked when the window hides or another app gains focus ([#61](https://github.com/Lennolium/swiftGuard/pull/61))
- Add encrypted configuration storage backed by the macOS Keychain, including protection for saved SMTP credentials ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776))
- Add encrypted event history with expandable incident details and dated timelines, using a separate history key derived from a Keychain-held root key ([`7505862`](https://github.com/Lennolium/swiftGuard/commit/7505862))
- Add configurable hotkeys and countdown sounds with volume control ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776), [#39](https://github.com/Lennolium/swiftGuard/pull/39))
- Add optional update checks that notify about new releases without automatically downloading or installing them ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776))
- Add a guided download script, signed release checksums, first-launch permission guidance and a native maintenance tool ([`99bf776`](https://github.com/Lennolium/swiftGuard/commit/99bf776), [`cb273b6`](https://github.com/Lennolium/swiftGuard/commit/cb273b6))
- Document installation verification, accessibility and the security architecture, including self-signing, lack of notarization and shredding limitations ([`7505862`](https://github.com/Lennolium/swiftGuard/commit/7505862), [`94fbd7d`](https://github.com/Lennolium/swiftGuard/commit/94fbd7d))

### Fixed

- Detect loss of previously connected USB, Bluetooth and Wi-Fi dead-man switches during the first fresh scan after protection or sensor activation ([#71](https://github.com/Lennolium/swiftGuard/pull/71))
- Report storage initialization, write and recovery failures instead of silently treating event history as persisted ([`aaf9fdd`](https://github.com/Lennolium/swiftGuard/commit/aaf9fdd))
- Preserve countdown deadlines without displaying an extra second due to floating-point rounding ([`fe5eaff`](https://github.com/Lennolium/swiftGuard/commit/fe5eaff))
- Allow startup when macOS denies native fault-handler registration and log the loss of native crash-stack capture ([#59](https://github.com/Lennolium/swiftGuard/pull/59))
- Render Wi-Fi names as plain text to prevent crafted SSIDs from injecting rich-text markup ([#62](https://github.com/Lennolium/swiftGuard/pull/62))

## [0.0.2] - 2023-10-09

### Changed

- Reduce the application size by removing unnecessary resource files and restructuring the project

### Added

- Add a setting to enable or disable automatic startup
- Add notifications for new stable releases, checked on application startup and configurable through `check_updates`
- Add automated code analysis for security and code quality
- Add native Apple Silicon support through a separate ARM64 DMG, distributed as a later update to this release

### Fixed

- Fix bugs in the initial alpha that prevented the system from shutting down properly

## [0.0.1-alpha] - 2023-09-26

_Initial alpha release of the original USB-only application._

### Added

- Add USB device monitoring for macOS
- Add an allowlist for authorized USB devices
- Add configurable shutdown or hibernation responses with a countdown timer
- Provide offline operation and publish the application as open source

[1.0.0]: https://github.com/Lennolium/swiftGuard/releases/tag/v1.0.0
[0.0.2]: https://github.com/Lennolium/swiftGuard/releases/tag/v0.0.2
[0.0.1-alpha]: https://github.com/Lennolium/swiftGuard/releases/tag/v0.0.1-alpha
