<!-- markdownlint-disable MD033 -->
<div align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="src/swiftguard/resources/assets/branding/app-icon.svg">
    <source type="image/png" srcset="docs/branding/swiftguard-sheen-hd.png">
    <img src="src/swiftguard/resources/assets/branding/app-icon.svg" alt="" width="106" height="106" align="middle">
  </picture><picture><source media="(max-width: 480px)" srcset="docs/branding/header-spacer-mobile.svg"><img src="docs/branding/header-spacer.svg" alt="" width="1" align="middle"></picture>
  &nbsp;&nbsp;&nbsp;
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/branding/banner-dark.svg">
    <img src="docs/branding/banner-light.svg" alt="swiftGuard" width="336" align="middle">
  </picture>
  <br><br>
  <p>Physical-security monitoring for macOS</p>
  <a href="https://github.com/Lennolium/swiftGuard/commits/main"><img src="https://img.shields.io/github/last-commit/Lennolium/swiftGuard?label=Last%20Updated&amp;style=flat-square&amp;color=orange" alt="Last updated"></a>
  <a href="https://github.com/Lennolium/swiftGuard/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Lennolium/swiftGuard/ci.yml?branch=main&amp;event=push&amp;style=flat-square&amp;label=CI" alt="Main branch CI status"></a>
  <!-- ci:coverage --><a href="https://github.com/Lennolium/swiftGuard/actions/runs/50117852799"><img src="https://img.shields.io/badge/Coverage-92.4%25-brightgreen?style=flat-square" alt="ARM coverage snapshot: 92.4 percent"></a><!-- /ci:coverage -->
  <!-- build:version --><img src="https://img.shields.io/badge/Version-1.0.2-brightgreen?style=flat-square" alt="Source version 1.0.2"><!-- /build:version -->
  <br>
  <a href="INSTALL.md#before-installing"><img src="https://img.shields.io/badge/macOS-15%2B-236aa6?style=flat-square&amp;logo=apple" alt="macOS 15 and later"></a>
  <!-- build:app-size --><a href="#installation"><img src="https://img.shields.io/badge/App%20size-131.6%20MiB-yellow?style=flat-square" alt="App size: 131.6 MiB"></a><!-- /build:app-size -->
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPL--3.0-blueviolet?style=flat-square" alt="GPL-3.0-only license"></a>
</div>
<!-- markdownlint-enable MD033 -->

<!-- README-I18N:START -->

<div align="center">
  <strong>English</strong> | <a href="./README.de.md">Deutsch</a>
</div>

<!-- README-I18N:END -->

<div align="center">
  <h1></h1>
</div>

<div align="center">
  <p>swiftGuard monitors USB, Bluetooth, Wi-Fi and power changes on your Mac.
  Choose which devices and networks to trust, then configure a countdown, an
  optional email notification with a webcam photo, and a local response from
  the menu bar. You can also configure files and folders to be shredded.
  When protection is active, monitored device and network changes can trigger
  the configured response according to your sensor and approval settings.</p>
  <p>Want to understand how it works rather than take my word for it? The
  <a href="WHITEPAPER.md">WHITEPAPER</a> explains the architecture, threat
  model and limitations in detail.</p>
</div>

<div align="center">
  <a href="https://www.paypal.me/smogg"><img src="https://img.shields.io/badge/Donate-Paypal-blue?style=flat-square&amp;logo=paypal" alt="Donate with PayPal"></a>
  <a href="https://buymeacoffee.com/lennolium"><img src="https://img.shields.io/badge/Buy%20me%20a-Coffee-f5d132?style=flat-square&amp;logo=buymeacoffee" alt="Buy me a coffee"></a>
</div>

&nbsp;

## Contents

- [Features](#features)
- [Why should you care?](#why-should-you-care)
- [Screenshots](#screenshots)
- [Installation](#installation)
- [Usage](#usage)
- [Privacy and network access](#privacy-and-network-access)
- [Development](#development)
- [Roadmap](#roadmap)
- [Security and code quality](#security-and-code-quality)
- [Community](#community)
- [Credits](#credits)
- [License](#license)

&nbsp;

## Features

- **Monitoring:** Continuously observe USB, Bluetooth, Wi-Fi and power changes.
- **Whitelisting:** Approve trusted devices or networks and configure dead-man switches.
- **Mitigation:** Choose a countdown and power response like shut down or sleep, with optional email notification, webcam photo and file shredding.
- **Customizable:** Configure biometric authentication (TouchID), hotkeys and countdown sounds.
- **Lightweight:** Designed to consume minimal system resources for optimal performance and battery life.
- **Discreet:** Operates in the macOS system tray, minimizing interruptions.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/branding/readme/protection-flow-en-dark.svg">
  <img src="docs/branding/readme/protection-flow-en.svg" alt="With protection active, swiftGuard evaluates monitored changes against your settings. A triggering change starts a countdown; if not defused, the configured response is requested.">
</picture>

&nbsp;

## Why should you care?

A few reasons you might use swiftGuard:

- **Anti-forensic measures:** An unattended Mac can be vulnerable to someone
  connecting a device, including a [mouse jiggler](https://en.wikipedia.org/wiki/Mouse_jiggler)
  intended to keep a session active. swiftGuard can react to observed,
  unapproved device changes.
- **Data exfiltration:** You do not want someone adding or copying documents to or from your computer via USB.
- **Public environments:** In a library, café or another shared space, device
  and network changes may be useful signals when you cannot keep your Mac
  under constant observation. The [Silk Road laptop seizure](https://www.ccn.com/fbi-illegally-stole-ross-ulbrichts-laptop-brought-silk-road/)
  illustrates why an unlocked computer can be vulnerable in a public place.
- **Whistleblowers:** People handling confidential documents can configure
  swiftGuard to attempt to shred selected files during a police raid or other incidents.
- **A removable presence signal:** A trusted USB device can be configured as a
  dead-man switch. If it disconnects, swiftGuard starts a countdown and
  executes the selected response.
- **Managed environments:** Monitoring may complement existing physical
  security procedures, including on a Mac used as a server.

> **Tip:** Attach a USB device via a cord to yourself and configure it as a dead-man
> switch. If you are robbed or otherwise separated from your Mac, swiftGuard will issue the configured response.

&nbsp;

## Screenshots

<p align="center">
  <a href="docs/SCREENSHOTS.md#protection-overview">
    <picture>
      <source media="(max-width: 767px) and (prefers-color-scheme: dark)" srcset="docs/screenshots/01-overview-dark.png">
      <source media="(max-width: 767px)" srcset="docs/screenshots/01-overview-light.png">
      <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/01-overview-dark-desktop.png">
      <img src="docs/screenshots/readme/01-overview-light-desktop.png" alt="swiftGuard protection overview" width="100%">
    </picture>
  </a>
</p>

<p align="center">
  <a href="docs/SCREENSHOTS.md#devices-and-approvals">
    <picture>
      <source media="(max-width: 767px) and (prefers-color-scheme: dark)" srcset="docs/screenshots/readme/03-devices-dark-mobile.png">
      <source media="(max-width: 767px)" srcset="docs/screenshots/readme/03-devices-light-mobile.png">
      <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/03-devices-dark-desktop.png">
      <img src="docs/screenshots/readme/03-devices-light-desktop.png" alt="Device approvals and USB dead-man switch" width="50%"></picture></a><a href="docs/SCREENSHOTS.md#incident-countdown"><picture><source media="(max-width: 767px) and (prefers-color-scheme: dark)" srcset="docs/screenshots/readme/04-countdown-dark-mobile.png"><source media="(max-width: 767px)" srcset="docs/screenshots/readme/04-countdown-light-mobile.png"><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/04-countdown-dark-desktop.png"><img src="docs/screenshots/readme/04-countdown-light-desktop.png" alt="Incident countdown with a defuse action" width="50%">
    </picture>
  </a>
</p>

Explore more interface details in the [screenshot gallery](docs/SCREENSHOTS.md).

&nbsp;

## Installation

**Guided installation:** Copy this command into the macOS Terminal.
It downloads and runs [`install.sh`](install.sh), which selects the
right package, verifies the download and asks before opening Installer.

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/Lennolium/swiftGuard/main/install.sh)"
```

Review the [script](install.sh) before running the command. Requirements and
signing-key verification are in the [script guide](INSTALL.md#guided-download-script).

To download and verify manually:

1. **Download:** Open [GitHub Releases](https://github.com/Lennolium/swiftGuard/releases)
   and download `swiftGuard-arm64.pkg` for Apple Silicon or
   `swiftGuard-x86_64.pkg` for Intel. Check **Apple menu → About This Mac**
   if you are unsure which Mac you have.
2. **Verify (recommended):** Download the matching `SHA256SUMS` and
   `SHA256SUMS.asc` alongside the package. Download the
   [release public key from keys.openpgp.org](https://keys.openpgp.org/vks/v1/by-fingerprint/F452A2521A91043CA02D4C065BE3C31EF9DFCEA7)
   and save it as `swiftguard-release-key.asc`. Its full fingerprint is
   `F452 A252 1A91 043C A02D 4C06 5BE3 C31E F9DF CEA7`.
   This download is separate from GitHub, but a keyserver does not establish
   the owner's identity: independently authenticate the fingerprint before
   using the key. With
   GnuPG installed, and all files in Downloads, for example:

   ```bash
   cd ~/Downloads
   gpg --import ~/Downloads/swiftguard-release-key.asc
   gpg --fingerprint
   gpg --verify SHA256SUMS.asc SHA256SUMS
   shasum -a 256 -c --ignore-missing SHA256SUMS
   ```

   Check that the signature belongs to the
   independently authenticated key and that your selected package reports
   `OK`; the checksum file can list both architectures.
   If verification fails or the key cannot be authenticated, do not install.
   See the [step-by-step verification guide](INSTALL.md#verify-the-download).
3. **Install:** Log in as the person who will use swiftGuard, open the PKG and
   follow Installer's prompts, including administrator authorization. The PKG
   is not Apple Developer ID signed or notarized; the app and helper are
   self-signed. If macOS blocks the verified PKG or app, review the warning
   and look for **Open Anyway** under **System Settings → Privacy & Security**.
   The PKG and app may require separate approval. See
   [how to open it safely](INSTALL.md#macos-security-warnings).
4. **Open:** Start swiftGuard from Applications.
5. **Set up:** Follow the [first-launch guide](INSTALL.md#first-launch-and-setup).
   Review your devices, sensors and responses before enabling protection:
   an unapproved connected device can start an incident immediately.

Verification is optional but recommended; without it, you cannot establish
that a download is authentic and unmodified. See the
[INSTALL](INSTALL.md) for a full installation guide, compatibility, Keychain and
Wi-Fi permissions, updates and troubleshooting.

&nbsp;

## Usage

Open swiftGuard from the menu bar and tailor monitoring to your setup:

1. **Devices:** Review connected devices and approve only identities you trust.
   Trusted USB and Bluetooth devices or Wi-Fi networks can also act as
   dead-man switches.
2. **Sensors:** Choose which interfaces to monitor: USB, Bluetooth, Wi-Fi and power changes.
3. **Responses:** Set a countdown and choose a local power response, like shutting
   down or sleeping the Mac. Email notifications, file shredding and a webcam photo are optional.
4. **Enable protection:** If an incident starts, use the configured authentication method to defuse the
   countdown (if enabled). Pausing protection does not cancel an active countdown, but allows you
   to approve a device or network change without triggering a response.
5. **Events:** Review detected changes and reported response outcomes.

For step-by-step guides and troubleshooting, visit the
[swiftGuard wiki](https://github.com/Lennolium/swiftGuard/wiki).

A separate privileged helper runs in the background and carries out responses
such as shutdown and file and folder shredding. See the
[RUNTIME-REFERENCE](docs/reference/RUNTIME-REFERENCE.md) for details.

&nbsp;

## Privacy and network access

Automatic update checks are **off by default** and can be enabled in Settings.
A manual *Check now* also contacts GitHub. Each check sends one HTTPS request
to GitHub's release API; GitHub receives your IP address and a fixed
browser-style `User-Agent` header, not your installed app version, settings
or device data. When enabled, checks run at startup and roughly
weekly while the app remains open. Updates are not downloaded or installed
automatically. **No usage analytics** or telemetry is collected nor sent to any server. 
The app does not require an internet connection to function.

**Wi-Fi:** macOS requires Location Services permission to read the Wi-Fi
network name (SSID). swiftGuard does not request coordinates or send your
geographic location. Without permission, an enabled Wi-Fi sensor reports
incomplete monitoring; other sensors continue independently.

**Email and camera:** Email is optional and uses the SMTP server you configure.
For Gmail, see the [SMTP setup guide](INSTALL.md#gmail-smtp-setup).
If you also enable a webcam photo, the photo can be attached to a notification.
Opening a release page uses your browser. The
[INSTALL](INSTALL.md#permissions-and-network-access) explains each
permission and network connection.

&nbsp;

## Development

Keep both directories together under `src/`: the production builder and helper
build use files from their sibling directory.

- [`src/swiftguard/`](src/swiftguard/README.md): application, installation,
  development and security documentation.
- [`src/swiftguardhelper/`](src/swiftguardhelper/README.md): helper source, protocol,
  deployment and operational requirements.

Normal and `--dev` source launches monitor real hardware; they are not isolated
previews. Use the isolated tests and fixtures described in the
[DEVELOPMENT-REFERENCE](docs/reference/DEVELOPMENT-REFERENCE.md), and consult the
[CONTRIBUTING](.github/CONTRIBUTING.md) before proposing changes.

For a local release build, set up the build prerequisites and run
`./build.command` from the repository root. Missing Python build and analysis
environments are created automatically; Python 3.15 and the other system
prerequisites must already be installed. See the
[BUILD-REFERENCE](docs/reference/BUILD-REFERENCE.md) for signing requirements
and the files the build modifies. Building does not install the application, it just
creates a `.pkg` installer in the `dist/` directory.

&nbsp;

## Roadmap

| **Now** | **Next** | **Later** |
| --- | --- | --- |
| Add Linux support | Add more translations | Independent professional security review |
| Switch to post quantum encryption | Auto update/guided upgrading (currently: notifying)  | Apple Developer ID signing and notarization |
| Add Homebrew installation| Add user defined local (counter) actions   | Performance benchmarks|

&nbsp;

## Security and code quality

<a href="https://github.com/Lennolium/swiftGuard/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/Lennolium/swiftGuard/ci.yml?branch=main&amp;event=push&amp;style=flat-square&amp;label=CI%20checks" alt="Main branch CI checks status"></a> <a href="https://github.com/Lennolium/swiftGuard/actions/workflows/codeql.yml"><img src="https://img.shields.io/github/actions/workflow/status/Lennolium/swiftGuard/codeql.yml?branch=main&amp;event=push&amp;style=flat-square&amp;label=CodeQL" alt="Main branch CodeQL workflow status"></a> <!-- ci:coverage-quality --><a href="https://github.com/Lennolium/swiftGuard/actions/runs/50117852799"><img src="https://img.shields.io/badge/Coverage-92.4%25-brightgreen?style=flat-square" alt="ARM coverage snapshot: 92.4 percent"></a><!-- /ci:coverage-quality --> <a href="https://app.codacy.com/gh/Lennolium/swiftGuard/dashboard?utm_source=gh&amp;utm_medium=referral&amp;utm_content=&amp;utm_campaign=Badge_grade"><img src="https://app.codacy.com/project/badge/Grade/bf661c0886f84827a19e198e617f2206" alt="Codacy code quality grade"></a>

<!-- markdownlint-disable MD033 -->
<!-- ci:analysis -->
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50117852799"><img src="https://img.shields.io/badge/Ruff%20sec-passing-brightgreen?style=flat-square" alt="Ruff sec: 0 findings"></a>
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50117852799"><img src="https://img.shields.io/badge/Semgrep-passing-brightgreen?style=flat-square" alt="Semgrep: 0 findings"></a>
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50117852799"><img src="https://img.shields.io/badge/Gitleaks-passing-brightgreen?style=flat-square" alt="Gitleaks: 0 findings"></a>
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50117852799"><img src="https://img.shields.io/badge/Pysa-passing-brightgreen?style=flat-square" alt="Pysa: 0 findings"></a>
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50117852799"><img src="https://img.shields.io/badge/PMD%20CPD-passing-brightgreen?style=flat-square" alt="PMD CPD: 0 findings"></a>
<a href="https://github.com/Lennolium/swiftGuard/actions/runs/50117852799"><img src="https://img.shields.io/badge/Trivy-passing-brightgreen?style=flat-square" alt="Trivy: 0 findings"></a>
<!-- /ci:analysis -->
<!-- markdownlint-enable MD033 -->

<!-- ci:date -->Coverage and findings are snapshots from CI on 2026-12-17. Coverage combines Python statements and Rust lines, weighted on ARM.<!-- /ci:date -->

The [WHITEPAPER](WHITEPAPER.md) describes the threat model and design
limits. Release builds run isolated Python and Rust tests with coverage,
format Python with Ruff, and report findings from Ruff security rules, Semgrep,
Gitleaks, Pysa, PMD CPD and Trivy. Ruff security findings fail CI analysis and
release builds when source analysis is enabled; other scanner findings are
reported as warnings. Separate development checks include Ruff linting, mypy
type checking and Rust's `cargo fmt` and Clippy. See the
[DEVELOPMENT-REFERENCE](docs/reference/DEVELOPMENT-REFERENCE.md#checks-and-previews) and
helper [README](src/swiftguardhelper/README.md) for commands. As automated checks
are not a substitute for independent security review, I am open to collaboration
with security researchers and plan to engage a professional security review in
the future.

&nbsp;

## Community

Bug reports, documentation improvements, translations and code contributions
are welcome. If you would like to support the project, see
[FUNDING](.github/FUNDING.yml) for options.

- **Bug Report:** If you are experiencing an issue while using the application, please [create an issue](https://github.com/Lennolium/swiftGuard/issues/new/choose).
- **Feature Request:** Make this project better by [submitting a feature request](https://github.com/Lennolium/swiftGuard/discussions/2).
- **Documentation:** Improve our documentation by [adding a wiki page](https://github.com/Lennolium/swiftGuard/wiki).
- **Community Support:** Help others on [GitHub Discussions](https://github.com/Lennolium/swiftGuard/discussions).
- **Security Report:** Privately report critical security issues via our [template](.github/SECURITY.md).
- **Pull Request:** If you want to contribute code, please review the [contribution guide](.github/CONTRIBUTING.md), fork the repository, make your changes, and submit a pull request.

&nbsp;

### Contributors

Thank you to everyone who gives feedback, contributes features and improves
the code and project!

<a href="https://github.com/Lennolium/swiftGuard/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=Lennolium/swiftguard" alt="swiftGuard contributors">
</a>

&nbsp;

## Credits

swiftGuard was heavily inspired by [usbkill](https://github.com/hephaest0s/usbkill) by Hephaestos
and [BusKill](https://github.com/BusKill/buskill-app) by Michael Altfield.
I want to thank both and all the other great contributors of usbkill and
BusKill for their great work, inspiration and feedback. I firmly believe in the
principles of the open source community, which call for the sharing and
enhancement of one another's work. See [ACKNOWLEDGEMENTS](ACKNOWLEDGEMENTS.md) for third-party software and
license notices.

&nbsp;

## License

swiftGuard is available under the [GNU GPL-3.0-only](LICENSE) © Lennart Haack.

See [LICENSE](LICENSE) for the full text and [ACKNOWLEDGEMENTS](ACKNOWLEDGEMENTS.md)
for third-party licenses.
