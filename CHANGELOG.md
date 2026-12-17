# Changelog

## [1.0.2] - 2026-12-17

This patch improves device monitoring and fixes problems with uninstalling
swiftGuard. It also makes the app easier to navigate and adds a user wiki.

### Device monitoring

- Keep USB device identities stable when macOS changes a temporary device
  number, reducing spurious changes during hub initialization.
- Monitor USB host devices reported as non-removable, including affected hub
  controllers. Thanks to [@snw7](https://github.com/snw7) for this fix.
- Group identical entries in the device list and align the connected-device
  count with the displayed groups. Disconnected remembered entries can now
  be cleared without removing approved devices or dead-man switches.

USB identifiers can be spoofed, and devices without serial numbers may not be
distinguishable. Unmatched or ambiguous changes still follow the configured
incident policy.

### Uninstall and interface

- Fix the optional removal of user data and Keychain items during uninstall.
  Missing login services no longer produce misleading warnings; other errors
  are still reported. Thanks to [@Moritz921](https://github.com/Moritz921) for
  reporting the issue.
- Show dates in event details and use dates in the event list and timeline
  when appropriate.
- Resize the Responses panel as options are expanded or collapsed, and refine
  navigation and device views.
- Improve the update dialog with formatted release notes and an automatic
  update-check setting. Checks remain optional; updates are not installed
  automatically.
- Add a [user wiki](https://github.com/Lennolium/swiftGuard/wiki) with setup
  guides, screenshots and troubleshooting.

### Upgrading and security

You do not need to uninstall swiftGuard first: verify and run the matching PKG
to replace the existing app and helper. Settings, key registrations and the
request journal are preserved. Follow the
[installation guide](https://github.com/Lennolium/swiftGuard/blob/v1.0.2/INSTALL.md)
for download verification and update instructions.

Packages contain self-signed app and helper binaries; they are not Apple
Developer ID signed or notarized. Release downloads include GPG-signed
checksums. swiftGuard is a detection and response aid, not a guarantee; keep
FileVault enabled and maintain backups.

[Full changelog](https://github.com/Lennolium/swiftGuard/compare/v1.0.1...v1.0.2)

## [1.0.1] - 2026-12-16

**We strongly recommend that everyone using macOS 26 or newer upgrade.**
This patch addresses a USB monitoring issue that can prevent devices from
appearing in swiftGuard on affected macOS versions.

### USB monitoring fix

Apple changed the USB `system_profiler` data type within the macOS 26 release
cycle. On affected systems, the previous `SPUSBDataType` can return an empty
inventory even when devices are connected. swiftGuard now discovers the
available data types and supports the newer `SPUSBHostDataType` as well as the
legacy format, including devices connected through hubs. The exact first
affected macOS version is not established.

This fixes a likely cause of missing devices and unverified USB change alerts.
Thank you to **Johannes G.** for reporting the issue and helping bring it to
our attention.

### Other improvements

- Improve sensor event monitoring, recovery, diagnostics and status feedback.
- Support macOS 15 and newer. Installation on macOS 14 remains available
  without support.
- Refine device and sensor views, event details, build feedback and
  documentation.

### Upgrading and security

The v1.0.0 settings format and installer upgrade scripts are unchanged; no
settings migration is intended for this patch. You do not need to uninstall
swiftGuard first: verify and run the new PKG installer to replace the existing
app and helper. Settings, key registrations and the request journal are
preserved.

USB approvals compare vendor ID, product ID and serial number exactly. If a
device has no serial number, devices reporting the same vendor and product IDs
cannot be distinguished. Device identifiers can also be spoofed. Unmatched or
ambiguous USB changes remain unverified and follow the configured incident
policy.

Follow the [installation guide](https://github.com/Lennolium/swiftGuard/blob/v1.0.1/INSTALL.md).
Packages contain self-signed app and helper binaries; they are not Apple
Developer ID signed or notarized. Release downloads include GPG-signed
checksums.

[Full changelog](https://github.com/Lennolium/swiftGuard/compare/v1.0.0...v1.0.1)

## [1.0.0] - 2026-12-13

swiftGuard 1.0.0 is a complete redesign of the USB-only v0.0.2 application,
with a new macOS interface and a separate privileged helper.

### What's new

- Redesigned menu-bar interface with dedicated device, sensor, response and
  event views, plus light and dark appearances.
- USB, Bluetooth, Wi-Fi and power monitoring with independent sensor settings.
  Dead-man switches trigger an incident when an approved device or network disconnects.
- Configurable incident countdowns, email notifications with optional webcam
  photos, and Hibernate, Shutdown or Log only responses.
- Optional shredding of selected files and folders, with an option to close
  apps that block access to those files.
- Touch ID or password authentication for defusal and protected controls.
  Settings and event history are encrypted using keys backed by macOS Keychain.
- A separate Rust helper for privileged responses, with mutual app/helper
  authentication and administrator-approved installation identities.

### Installation and upgrading

Apple Silicon and Intel builds are available as separate PKG installers.
They replace the DMG distribution used by v0.0.2. Upgrading from v0.0.2
requires fresh setup; its settings are not migrated.

macOS 26 and newer is supported. The installer also permits macOS 14 and newer,
but versions below 26 are unsupported.

Follow the [installation guide](https://github.com/Lennolium/swiftGuard/blob/v1.0.0/INSTALL.md)
for guided installation or manual download verification. The packages contain
self-signed app and helper binaries; they are not Apple Developer ID signed or
notarized. Release downloads include GPG-signed checksums.

### Security limits

Device identifiers can be spoofed, and file overwriting cannot ensure secure
erasure on SSDs, APFS snapshots or backups. Keep FileVault enabled and maintain
backups. The [security whitepaper](https://github.com/Lennolium/swiftGuard/blob/v1.0.0/WHITEPAPER.md)
describes the threat model and response limits.

[Full changelog](https://github.com/Lennolium/swiftGuard/compare/v0.0.2...v1.0.0)
