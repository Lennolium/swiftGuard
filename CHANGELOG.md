# Changelog

Notable changes to the redesigned application are recorded here. The
format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

## [1.0.0] - 2026-12-04

Prepared for release as build `2026.40`; not yet published. The date identifies
this prepared build, not a completed GitHub release.

### Added

- Redesigned macOS menu-bar app with USB, Bluetooth, Wi-Fi and power monitoring,
  device approvals, dead-man switches and configurable incident responses.
- Optional email notifications, webcam attachments and file shredding through
  a separate privileged helper.
- Encrypted event history using apsw-sqlite3mc. Configuration and history keys
  are derived separately from one root key in the macOS Keychain.
- Matched app/helper packages, installation verification, first-run permission
  guidance and a maintenance tool with embedded executable metadata.
- macOS CI, build progress reporting, dependency inventories and a manually
  approved workflow that builds both architectures and creates a draft release
  with signed checksums.
- Accessibility guidance, light/dark screenshots and a security whitepaper
  covering the trust boundaries and operational limits.
- App startup diagnostics, Qt and Python warning capture, thread names and
  private native-crash stack logs. Helper diagnostics include build identity,
  service shutdown and panic locations without panic payloads.

### Changed

- Require authentication for sensor deactivation, not activation, when the
  corresponding protection setting is enabled.
- Show dates on older event entries and on timelines spanning multiple days.
- Group identical remembered devices in the UI and allow removal of
  disconnected devices while retaining approvals and dead-man switches.
- Use consistent back buttons across subwindows.

### Fixed

- Handle first-run storage initialization and history write/recovery failures
  without silently reporting successful persistence.
- Preserve the configured countdown deadline without displaying an extra
  second due to floating-point rounding.
- Enforce explicit types and validate scanner report fields in build and
  installer tooling.

### Security

- Bind the running helper's kernel CDHash and runtime signing status to the
  protected installed executable, in addition to the existing approved-build
  pins and mutual app/helper authentication.
- Constrain native library loading in the signed app and retain strict
  ownership, path and signature checks at privileged boundaries.
- Tighten history failure handling, pause authentication and configuration
  integrity checks.
- Keep shredding scoped to selected paths, with current directory contents
  evaluated at execution time under the existing safety and resource limits.
- Restrict existing rotated app logs to owner-only permissions at startup.

### Known limitations

- Packages are not Apple Developer ID signed or notarized. Follow
  [INSTALL.md](INSTALL.md) to verify and install them.
- macOS 26 or newer is supported. Installation on macOS 14 and 15 is allowed
  as compatibility mode, but full operation there is unverified.
- Shredding is best-effort: APFS snapshots, backups and SSD storage can retain
  copies. See [WHITEPAPER.md](WHITEPAPER.md) for the full threat model.

## Earlier releases

The earlier DMG-based application has separate
[release notes](https://github.com/Lennolium/swiftGuard/releases).
