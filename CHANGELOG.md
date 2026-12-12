# Changelog

## Unreleased

### Changed

- Use a Python/PySide6 interface and a Rust helper for privileged responses.
- Package Apple Silicon and Intel builds as separate PKGs.
- Support macOS 26 and newer; packages also permit installation on macOS 14 and newer.
- Provide device, sensor, response and event views with light and dark appearances.
- Authenticate the app and helper mutually, and verify installed code identities before privileged actions.
- Group identical remembered devices and clear disconnected entries without removing approvals or dead-man switches.

### Added

- Monitor Bluetooth, Wi-Fi and power alongside USB, with independent sensor settings.
- Use dead-man switches for approved USB and Bluetooth devices or Wi-Fi networks.
- Send optional incident emails with webcam photo attachments.
- Shred selected files and folders through the helper, within its path and execution limits.
- Require Touch ID or password authentication for defusal and selected settings actions.
- Protect critical response settings and device approvals with authentication.
- Encrypt settings and event history, with separate keys derived from the Keychain root.
- Configure global hotkeys and countdown sounds.
- Check for updates without downloading or installing them automatically.
- Verify downloads with signed checksums and use native maintenance operations.
- Document installation, accessibility and security limits.

### Fixed

- Detect disconnected dead-man devices during the first scan after protection or sensor activation.
- Report history initialization, write and recovery failures.
- Keep countdown deadlines accurate despite floating-point rounding.
- Start when macOS denies native fault-handler registration and log the missing crash-stack capture.
- Render Wi-Fi names as plain text to prevent SSID markup injection.
