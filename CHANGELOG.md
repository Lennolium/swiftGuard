# Changelog

## Unreleased

- Support macOS 15 and newer. Installation on macOS 14 remains available
  without support.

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
