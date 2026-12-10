# Installing swiftGuard

This guide covers the macOS PKG installation of the app and its privileged
helper.

## Contents

- [Before installing](#before-installing)
- [Download the release](#download-the-release)
- [Verify the download](#verify-the-download)
- [Install the package](#install-the-package)
- [macOS security warnings](#macos-security-warnings)
- [First launch and setup](#first-launch-and-setup)
- [Permissions and network access](#permissions-and-network-access)
- [Updating an existing installation](#updating-an-existing-installation)
- [Troubleshooting](#troubleshooting)
- [Uninstalling](#uninstalling)

## Before installing

- **Compatibility:** macOS 26 or newer is supported. Installer permits macOS
  14 and 15 at your own risk, but the app or its libraries may not launch or
  work correctly. Systems older than macOS 14 are blocked.
- **Account:** Log in as the person who will use swiftGuard. Installation
  requires administrator authorization and configures helper access for the
  eligible logged-in user, not automatically for every account.
- **Security:** Detection and responses can fail, and device identifiers
  can be spoofed. Use FileVault,
  a screen lock, backups and physical access controls independently.
- **Tools:** The package does not require Python, Rust or Xcode on the target
  Mac. The verification steps below use Terminal and GnuPG; GnuPG must already
  be available, or you can use a trusted GnuPG application.

## Download the release

1. Open [swiftGuard Releases](https://github.com/Lennolium/swiftGuard/releases).
2. Select a release that provides the app as a PKG. Expand **Assets** if necessary.
3. Check your Mac's processor in **Apple menu → About This Mac**. An Apple
   chip uses `arm64`; an Intel processor uses `x86_64`. Alternatively,
   `uname -m` in Terminal prints the architecture.
4. Download the matching `swiftGuard-arm64.pkg` or
   `swiftGuard-x86_64.pkg`, together with that same package's `SHA256SUMS`
   and `SHA256SUMS.asc`. Keep the three files together in a folder. If a
   release provides separate checksum files for each architecture, do not mix
   files from different packages.

Each file vouches for the next, so the whole chain rests on the key's
independently checked fingerprint:

```mermaid
flowchart LR
    accTitle: Release files and how they verify each other
    key["Public GPG key<br/>fingerprint checked separately"]
    subgraph release["Files from one GitHub release"]
        asc["SHA256SUMS.asc<br/>signature"]
        sums["SHA256SUMS<br/>checksum list"]
        pkg["swiftGuard-arm64.pkg<br/>or swiftGuard-x86_64.pkg"]
    end
    key -->|checks| asc
    asc -->|vouches for| sums
    sums -->|vouches for| pkg
```

## Guided download script

The repository's [`install.sh`](install.sh) automates downloading and verifying
the latest stable GitHub release. Save the script to Downloads and review it
before running:

```bash
bash ~/Downloads/install.sh
```

The script first shows an overview and asks whether to begin, before checking
dependencies or downloading files. Run it as your normal user, never with
`sudo`. It detects Apple Silicon,
including a Terminal running under Rosetta, or Intel. All three release assets
must exist in that same release; missing assets stop the script rather than
falling back to an older version. GitHub rate limits and download errors also
stop it.

The script requires GnuPG. If it is missing, the script asks before running
`brew install gnupg`; Homebrew must already be installed. It downloads the public
key from keys.openpgp.org, compares its primary fingerprint with the script's
pin, verifies the checksum signature in a separate keyring and checks the exact
architecture's package hash. Authenticate the pinned fingerprint independently:
the script and keyserver do not independently prove the maintainer's identity.

Files and verification diagnostics remain in a private `swiftGuard.*` directory
under Downloads. After successful verification, the script asks before removing
only that PKG's quarantine attribute, if present, and opening Installer.
Declining leaves the verified files without opening them. It never installs
the app, approves administrator prompts or modifies the installed app.
After opening Installer, it waits for your confirmation that installation
succeeded. It compares the installed app's version, build and bundle identifier,
both CDHash signature requirements and the helper's complete SHA-256 against
the contents of the verified PKG. Matching helper bytes also bind its embedded
release metadata. This is not a service-readiness check. Only after these checks
does it offer to launch the app, which can monitor real hardware using saved
settings. It does not remove quarantine from the installed app.
Quarantine removal is subject to the [warnings below](#optional-remove-the-downloaded-pkgs-quarantine-attribute);
verification is not a safety certification and other macOS controls may still
block installation.

To test a locally built release instead of downloading from GitHub:

```bash
bash install.sh --local "dist/<build-id>"
```

Run this command from the repository root and replace `<build-id>` with the
exact output directory. The script copies the architecture-matched PKG,
`SHA256SUMS` and `SHA256SUMS.asc` into its private Downloads directory. It leaves
the original build files untouched. The public key is still downloaded from
keys.openpgp.org, and all signature, checksum and approval gates remain active.
This mode does not establish that the build is a published or latest release.

## Verify the download

Verification is optional but strongly recommended. Without it, you cannot
establish that a download is authentic and unmodified. The steps below are
particularly important before considering a macOS security exception.

The current release build signs the checksum file with GPG. The PKG itself is
not signed with an Apple Developer ID or notarized; the app, helper and native
installer component are signed with a self-signed certificate. Neither a
self-signed certificate nor an unsigned checksum alone establishes publisher
identity.

The package's embedded driver and manifest digest do not authenticate its
installation scripts before they run. Verify the signed package checksum
before approving Installer and protect the verified file until it is consumed:
a process running as the same user can otherwise replace it after verification.
Verification of a local build also depends on the security of its build and
signing environment.

1. Obtain the release's **public GPG key** and authenticate its full fingerprint
   through an independent trusted channel. The maintainer's key is available
   [from keys.openpgp.org](https://keys.openpgp.org/vks/v1/by-fingerprint/F452A2521A91043CA02D4C065BE3C31EF9DFCEA7);
   save it as `swiftguard-release-key.asc`. Its full fingerprint is
   `F452 A252 1A91 043C A02D 4C06 5BE3 C31E F9DF CEA7`.
   This download is separate from GitHub, but the keyserver does not establish
   the owner's identity. Do not treat a key or fingerprint
   delivered alongside a download as independently authenticated. If a
   trustworthy key and fingerprint are unavailable, stop and ask the maintainer.
   The standard builder's configured key fingerprint is documented in
   [`scripts/build_production.py`](src/swiftguard/scripts/build_production.py),
   but a builder can explicitly select a different key; that source value alone
   is not proof of the identity or signing key of a particular download.
2. Import the authenticated public key using your trusted GnuPG application.
   For example, if the key and all three release files are in `~/Downloads`,
   and the verified key file is called `swiftguard-release-key.asc`, run:

   ```bash
   cd ~/Downloads
   gpg --import ~/Downloads/swiftguard-release-key.asc
   gpg --fingerprint
   gpg --verify SHA256SUMS.asc SHA256SUMS
   shasum -a 256 -c --ignore-missing SHA256SUMS
   ```

   The key filename is an example; use the actual verified file. Compare the
   full fingerprint with the one authenticated through a trusted channel.
   `cd` is important: the signed checksum file contains a relative PKG
   filename, so `shasum -c` checks the package in the current directory.
   The file may list both architectures; `--ignore-missing` permits checking
   just one downloaded package. Confirm that your selected package says `OK`,
   not merely that another package passed.
   If the files are elsewhere, change into their folder instead.
   To display the Apple Silicon package's hash separately, run
   `shasum -a 256 ~/Downloads/swiftGuard-arm64.pkg` and compare the output
   with the authenticated `SHA256SUMS`; for Intel use
   `~/Downloads/swiftGuard-x86_64.pkg`. Printing a hash alone does not verify it.
3. Confirm that GPG reports a **good signature from the authenticated release
   key**, and that the checksum result for your chosen PKG is **OK**. A good
   signature from a different or unauthenticated key is not enough. GPG may
   separately warn about its trust database even for a cryptographically good
   signature; authenticate the fingerprint independently rather than ignoring
   the warning blindly. If a command fails, a file is missing, the fingerprint
   differs or the checksum does not match, do not install.

The signature covers the checksum file; the matching checksum binds the PKG to
that file. This verification is separate from Apple's Gatekeeper and
notarization checks and does not guarantee that the software is safe.

## Install the package

1. After verification, double-click the downloaded PKG in Finder.
2. Read the welcome, compatibility and license screens. Continue only if you
   understand and accept them.
3. Follow Installer's prompts and approve the administrator authorization when
   requested. The package installs the app and its privileged helper together.
4. Wait for Installer to report completion. If it reports a failure, do not
   assume the app or helper is ready; read the error and see
   [Troubleshooting](#troubleshooting).
5. In Finder, open **Applications → swiftGuard**. The Applications entry is a
   link to the protected installed app. The helper is installed separately.

```mermaid
flowchart LR
    accTitle: From download to active protection
    subgraph verify["1 · Verify"]
        direction TB
        download["Download PKG,<br/>SHA256SUMS and .asc"] --> check["Check signature<br/>and checksum"]
        check -.->|fails| stop["Stop, do not install"]
    end
    subgraph install["2 · Install"]
        direction TB
        open["Open the PKG"] --> warning["Handle a macOS<br/>security warning, if shown"]
        warning --> admin["Approve administrator<br/>authorization"]
    end
    subgraph setup["3 · Set up"]
        direction TB
        launch["Launch swiftGuard,<br/>allow Keychain access"] --> review["Approve devices, choose<br/>sensors and responses"]
    end
    enable(["Enable protection"])
    verify -->|OK| install
    install --> setup
    setup --> enable
```

macOS dialogs and their wording differ by version and policy.

## macOS security warnings

The current package is **not Apple Developer ID signed or notarized**. macOS
can block the PKG and/or app; an organization-managed Mac may not allow a
local exception. Only consider an exception after independently authenticating
the release key and verifying the package.

If macOS reports that it cannot verify the developer or check the software
for malicious content, and you have decided to trust the verified release:

1. Attempt to open the PKG or app once and dismiss the warning.
2. Open **System Settings → Privacy & Security**, scroll to **Security**, and
   look for **Open Anyway** for the blocked item.
3. Read the warning, click **Open Anyway** if you choose to proceed, and
   confirm as requested. The button is available for a limited time after
   the blocked attempt. The app and PKG may require separate approval.

See Apple's [guidance on safely opening apps](https://support.apple.com/en-us/102445).
If macOS reports **malware**, a revoked authorization, or that software is
**damaged or modified**, stop and investigate. Do not override the warning.
Do not disable Gatekeeper or SIP globally.

### Optional: remove the downloaded PKG's quarantine attribute

The System Settings route above is preferable. If needed, a user who has
already verified and chosen to trust the exact PKG can instead remove its
quarantine attribute in Terminal:

```bash
xattr -d com.apple.quarantine "/path/to/verified/swiftGuard-arm64.pkg"
```

Replace the example path with the actual downloaded PKG (dragging that one
file into Terminal inserts its path). The command targets only that file; use
the Intel filename if applicable. If the attribute is absent, `xattr` reports
an error. Do **not** use `sudo`, `-r`, `-c`, wildcards, or remove attributes from
the installed app or system directories. Removing quarantine bypasses a
macOS download-provenance check; it does not authenticate, notarize or make
the package safe, and other macOS or organizational controls may still block
it. Do not use this workaround for malware, revoked, damaged or modified-file
warnings.

## First launch and setup

First setup starts with protection paused. Review the settings and explicitly
enable protection when ready.

1. Open swiftGuard from Applications, then use its menu-bar icon.
2. First setup starts with protection paused. Review the connected devices and
   approve only identities you trust; none are automatically approved.
3. Choose the sensors, countdown and responses appropriate for your setup.
   When protection is enabled, an unapproved connected identity can cause an
   incident immediately. Pausing prevents new incidents but does not cancel
   an already running countdown.
4. Check helper status and review the permission prompts described below.
   A configured response does not prove execution.
5. Complete setup and enable protection only when ready.

For detailed sensor behavior and failure limits, see the
[runtime reference](docs/reference/RUNTIME-REFERENCE.md). For helper status,
authentication and response outcomes, see the
[helper reference](docs/reference/HELPER-REFERENCE.md).

## Permissions and network access

macOS controls when a prompt appears; wording and available choices may vary.
You may need to unlock your login Keychain before swiftGuard can use it.

### Keychain

On first launch, and potentially again after updates, macOS may show several
Keychain dialogs for swiftGuard. Expect access associated with these three
items or purposes; the exact number, labels and timing depend on macOS and
previous access approvals:

- **`swiftGuard-key`:** The storage root from which separate encryption keys
  for configuration and event history are derived, including protection for
  sensitive settings such as SMTP credentials.
- **`swiftGuard-hash`:** The reference digest used to detect changes to the
  encrypted configuration.
- **`swiftGuard Helper Request Signing`:** A separate private signing key
  used to authenticate requests to the installed production helper. Its
  public counterpart lets the helper verify signatures; the public key
  itself is not a secret.

1. Check that the request identifies the swiftGuard app and an expected
   Keychain item. Do not approve an unfamiliar request.
2. For normal use of a trusted installation, choose **Always Allow**
   (**Immer erlauben** in German) when macOS offers it. Configuration saves
   reread the encryption key and reference digest, and update that digest;
   helper operations also need the signing identity. Choosing only **Allow**
   can therefore cause frequent repeated dialogs, not just one per launch.
   This is not a promise that every hash calculation triggers a dialog.
3. If access is denied or the Keychain is locked, configuration verification
   or helper authentication can fail. Unlock the Keychain and review access
   before retrying; do not delete keys or reset settings as a shortcut.

The option to grant persistent access is a security decision. macOS may ask
again after an update or a signing identity change.

### Wi-Fi and Location Services

Only USB monitoring is enabled on a fresh setup. Enabling Wi-Fi monitoring
requests Location Services access if permission is undecided; restoring an
enabled Wi-Fi sensor at launch also checks access. Allow swiftGuard when asked,
or enable access later in **System Settings → Privacy & Security → Location
Services**. Leaving Wi-Fi disabled avoids this request; the other sensors do
not need it.

macOS requires this authorization to read the Wi-Fi network name (SSID).
swiftGuard does not request coordinate updates, record geographic coordinates
or send a geographic location. If permission is denied or the SSID is
unavailable, Wi-Fi monitoring is incomplete and changes during the gap may
be missed. A network name is not proof of network identity.

### Optional features

- **Camera:** Enable **Attach webcam photo** only if you want incident emails
  to include a photo, then approve macOS camera access when prompted. A denied
  permission can be changed in **System Settings → Privacy & Security → Camera**.
- **Full Disk Access:** If you choose shredding for protected locations, the
  app can guide you through granting access to the installed helper in
  **Privacy & Security → Full Disk Access**. Grant it only if needed and
  understood; it does not guarantee deletion or secure erasure.
- **Email:** Configuring and testing notifications, or sending an incident
  email, connects to the SMTP server you choose. An enabled webcam photo can
  be sent with that email. Review the recipient and server settings first.

### Gmail SMTP setup

swiftGuard uses SMTP authentication, not "Sign in with Google". For Gmail,
use a Google app password instead of your normal account password:

1. Enable **2-Step Verification** in your Google Account.
2. Open [Google App passwords](https://myaccount.google.com/apppasswords),
   create an app password for swiftGuard and copy it. Google displays it only
   once; do not share it.
3. Enter these values in swiftGuard's email settings:

   | Setting | Value |
   |---------|-------|
   | SMTP server | `smtp.gmail.com` |
   | Port and encryption | `465` with `TLS`, or `587` with `STARTTLS` |
   | Username | Your full Gmail address |
   | Password | The app password, without the displayed grouping spaces |
   | Sender | The same Gmail address, or a sending alias configured in Gmail |
   | Recipient | The address that should receive notifications |

4. Use swiftGuard's email test to verify the settings.

App passwords may be unavailable for organizational accounts, accounts with
Advanced Protection, or accounts using only security keys for 2-Step
Verification. If unavailable, this Gmail setup cannot be used with swiftGuard's
current authentication method; do not disable account protections or substitute
your normal password. Google revokes app passwords when you change your account
password, so create and save a new one in swiftGuard afterward. Revoke the app
password when you no longer use it.

See Google's [app-password guidance](https://support.google.com/accounts/answer/185833?hl=en).

### Update checks

Automatic update checks are off by default. To opt in, enable **Check for
updates automatically** in Settings; to check once without enabling automatic
checks, use **Check now**. Existing saved choices are not changed.

Each check sends one HTTPS request to GitHub's release API. GitHub receives
your IP address and a fixed browser-style `User-Agent` header, but not your
installed app version, settings, device data or SMTP credentials.
The browser header does not anonymize the request; GitHub still sees the
swiftGuard release endpoint. When enabled, checks run at startup and
approximately weekly
while the app is running. Turning them off prevents future scheduled checks,
but does not cancel a request already in progress. The app does not download
or install updates automatically. Opening a release page uses your browser.

## Updating an existing installation

Verify each new PKG and its own signed checksums before installing it. A
running managed swiftGuard is closed during installation, including active
protection; the helper is stopped and replaced. Quit an older standalone
`/Applications/swiftGuard.app` before installing. If the app cannot close in
time, installation stops. Current settings, key registrations and the request
journal are intended to be preserved; legacy settings are not migrated.
Review the installer screens and release notes before proceeding.

## Troubleshooting

- **No PKG or signed checksums:** Do not bypass verification. Wait for a
  complete release or follow the
  [source-development instructions](src/swiftguard/README.md#develop-from-source).
- **GPG command not found:** Install or use a trusted GnuPG application and
  authenticate the signing key independently. Do not skip verification.
- **Signature or checksum fails:** Stop. Download the matching files again
  from the release, check the key fingerprint and contact the maintainer if
  the failure persists.
- **Open Anyway is unavailable:** Try opening the verified item once more and
  check Privacy & Security. Availability depends on macOS and local policy;
  do not circumvent an administrator's restrictions.
- **App does not start on macOS 14 or 15:** These systems are not guaranteed
  to run the bundled libraries even if installation succeeded. macOS 26 or
  later is the supported range.
- **Helper unavailable or installation failed:** Check the status shown by the
  app and the installer's error. Do not edit trust records, remove the replay
  journal or disable system protections as a workaround. See
  [helper availability](docs/reference/HELPER-REFERENCE.md#helper-availability-and-startup)
  and the [installation reference](docs/reference/BUILD-REFERENCE.md#native-macos-installer-package-no-developer-id).

When requesting support, remove passwords, tokens, private paths, device
identifiers and other personal data from logs and screenshots. Report
vulnerabilities privately via the [security policy](.github/SECURITY.md).

## Uninstalling

Choose **Uninstall swiftGuard** in About and review the confirmation before
approving administrator access. Uninstallation removes the app's login startup
entry and the helper LaunchDaemon. The optional data-removal checkbox is off
by default. See the [removal procedure](docs/reference/HELPER-REFERENCE.md#uninstall-behavior)
for its scope. Do not delete protected files, trust records or the replay
journal by hand.
