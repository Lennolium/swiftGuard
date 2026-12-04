# swiftGuard

swiftGuard is a macOS application that monitors selected USB, Bluetooth,
Wi-Fi and power changes. An unapproved change can start an incident countdown,
send an email with an optional webcam photo, and request a configured local
response from a separately installed privileged Rust helper.

Detection and responses can fail, and device identifiers can be spoofed.
swiftGuard does not replace FileVault,
screen locking, backups or physical access controls. See the
[security whitepaper](../../WHITEPAPER.md) for the threat model and limitations.

**Platform:** macOS 26 or later is the supported range. The installer permits
macOS 14 and 15 at the user's own risk; successful installation does not
guarantee that the app or its bundled libraries will run there.

**License:** [GNU GPL-3.0-only](../../LICENSE). Third-party notices are in
[ACKNOWLEDGEMENTS.md](../../ACKNOWLEDGEMENTS.md).

## Install a packaged release

See the [step-by-step installation guide](../../INSTALL.md), including release
availability, verification, macOS approval and first setup.

The PKG installs a matched app and helper in protected locations. It is not
Apple Developer ID signed or notarized. Authenticate the GPG signing key
independently and verify the signed package checksum before approving it;
macOS or local policy may still block it.

First setup starts paused, with no automatic device approvals. Review devices,
sensors and responses before enabling protection. An unapproved connected
identity can trigger an incident immediately; selecting a response does not
prove execution. See [first setup](../../docs/reference/RUNTIME-REFERENCE.md#first-setup-and-restart-behavior)
and [helper status](../../docs/reference/HELPER-REFERENCE.md#helper-status-and-controls).

## Develop from source

The app uses Python and PySide6. The example below uses Python 3.15 and a
local virtual environment, from this project directory:

```bash
python3.15 -m venv .venv-python315
.venv-python315/bin/python -m pip install -r requirements.txt
.venv-python315/bin/python -m scripts.build_resources
.venv-python315/bin/python main.py
```

**A source launch is not a harmless preview.** Normal and `--dev` launches
monitor real hardware. Depending on saved settings and the installed development
helper, real incidents can request real responses. Source clients cannot
authenticate to the pinned production helper. For camera and Wi-Fi location
consent during development, use the
[development launcher](../../docs/reference/RUNTIME-REFERENCE.md#real-email-notifications).
Isolated tests and screenshot fixtures do not start live monitoring.

For a signed local build, `../../build.command` builds the app, helper and installer.
It requires the sibling `../swiftguardhelper` checkout, build tools and the
configured signing identities. The build does not install or start the app.
By default it formats first-party Python sources in place; use `--no-format` to
skip that step. Release metadata and version headers may still change.
See [build prerequisites, signing and packaging](../../docs/reference/BUILD-REFERENCE.md#local-production-builds-self-signed-certificate)
before running it.

## Documentation

- [Build and installation reference](../../docs/reference/BUILD-REFERENCE.md): release builds,
  signing, PKG installation and platform constraints.
- [Runtime and security reference](../../docs/reference/RUNTIME-REFERENCE.md): monitoring, incident
  behavior, settings, shredding, notifications and history.
- [Helper and incident reference](../../docs/reference/HELPER-REFERENCE.md): incident ownership,
  helper authentication, response dispatch, maintenance and development safety.
- [Development and UI reference](../../docs/reference/DEVELOPMENT-REFERENCE.md): project layout,
  isolated tests, translations, resources and interface behavior.
- [Security whitepaper](../../WHITEPAPER.md): architecture, threat model and
  operational limits.
- [Helper documentation](../swiftguardhelper/README.md): fixed safety rules,
  protocol, deployment and journal requirements.
- [Contributing and community](../../.github/CONTRIBUTING.md), including
  [private security reporting](../../.github/SECURITY.md).

Settings, approvals and SMTP credentials use authenticated encrypted
preferences. Event history uses SQLCipher-compatible page encryption and
authentication, with a separate key derived from the existing Keychain root.
Page authentication detects modified pages when read, but does not prevent
deletion or replay of an older database. Normal and developer launches do not
seed fabricated devices or history. Explicit test fixtures can supply sample
state. Ordinary simulated local responses use a non-executing preview unless a
user explicitly arms developer live actions for new simulated incidents.
