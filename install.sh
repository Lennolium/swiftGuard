#!/bin/bash
set -euo pipefail
umask 077

REPOSITORY="Lennolium/swiftGuard"
FINGERPRINT="F452A2521A91043CA02D4C065BE3C31EF9DFCEA7"
KEY_URL="https://keys.openpgp.org/vks/v1/by-fingerprint/$FINGERPRINT"
DOWNLOAD_DIR=""
LOCAL_DIR=""
RESET=""
BOLD=""
STATUS=""
GREEN=""
RED=""

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
    RESET=$'\033[0m'
    BOLD=$'\033[1m'
    STATUS=$'\033[35m'
    GREEN=$'\033[32m'
    RED=$'\033[31m'
fi

step() { printf '\n%s==> %s%s\n' "$STATUS" "$*" "$RESET"; }
pass() { printf '%sOK: %s%s\n' "$GREEN" "$*" "$RESET"; }
fail() { printf '%sERROR: %s%s\n' "$RED" "$*" "$RESET" >&2; exit 1; }

on_exit() {
    local status=$?
    if [[ $status -ne 0 ]]; then
        printf '\nStopped. No automatic installation will be attempted.\n' >&2
        if [[ -n "$DOWNLOAD_DIR" ]]; then
            printf 'Downloaded files and diagnostics: %s\n' "$DOWNLOAD_DIR" >&2
        fi
    fi
}
trap on_exit EXIT

confirm() {
    local answer
    printf '\n%s%s [y/N]%s ' "$BOLD" "$1" "$RESET"
    if ! IFS= read -r answer </dev/tty; then
        fail "An interactive terminal is required for approval."
    fi
    [[ "$answer" == "y" || "$answer" == "Y" || "$answer" == "yes" || "$answer" == "Yes" || "$answer" == "YES" ]]
}

download() {
    local url=$1 destination=$2
    /usr/bin/curl --fail --show-error --location \
        --proto '=https' --proto-redir '=https' \
        --connect-timeout 15 --max-time 900 \
        --output "$destination.part" "$url"
    /bin/mv "$destination.part" "$destination"
}

asset_url() {
    local wanted=$1 index=0 name url found=""
    while name=$(/usr/bin/plutil -extract "assets.$index.name" raw \
        -o - "$DOWNLOAD_DIR/release.json" 2>/dev/null); do
        if [[ "$name" == "$wanted" ]]; then
            [[ -z "$found" ]] || fail "The release has duplicate assets named $wanted."
            url=$(/usr/bin/plutil -extract "assets.$index.browser_download_url" \
                raw -o - "$DOWNLOAD_DIR/release.json")
            case "$url" in
                "https://github.com/$REPOSITORY/releases/download/"*) found=$url ;;
                *) fail "Unexpected download location for $wanted." ;;
            esac
        fi
        index=$((index + 1))
    done
    [[ -n "$found" ]] || fail "The latest release does not provide $wanted. No older release will be used."
    printf '%s' "$found"
}

verify_installation() {
    local app="/Library/Application Support/dev.lennolium.swiftguard/swiftGuard.app"
    local helper="/Library/PrivilegedHelperTools/swiftGuardhelper"
    local field expected actual digest
    [[ -d "$app" && ! -L "$app" && -f "$helper" && ! -L "$helper" ]] ||
        fail "The installed app or helper is missing or linked unexpectedly."
    for field in CFBundleIdentifier CFBundleShortVersionString CFBundleVersion; do
        expected=$(/usr/bin/plutil -extract "$field" raw -o - "$PACKAGE_INFO")
        actual=$(/usr/bin/plutil -extract "$field" raw -o - "$app/Contents/Info.plist")
        [[ "$actual" == "$expected" ]] ||
            fail "Installed app $field does not match this package."
    done
    /usr/bin/codesign --verify --deep --strict \
        -R "=cdhash H\"$APP_PIN\"" "$app" ||
        fail "Installed app signature does not match this package."
    /usr/bin/codesign --verify --strict \
        -R "=cdhash H\"$HELPER_PIN\"" "$helper" ||
        fail "Installed helper signature does not match this package."
    digest=$(/usr/bin/shasum -a 256 "$helper")
    [[ "${digest%% *}" == "$HELPER_HASH" ]] ||
        fail "Installed helper bytes do not match this package."
    pass "Installed app version, build and both signed identities match"
    printf 'The helper matches the packaged binary, including its embedded release metadata.\n'
    printf 'This check does not prove that the helper service is running or ready.\n'
    if confirm "Start swiftGuard now? This enables real hardware monitoring according to your saved settings."; then
        /usr/bin/open -a "$app"
        pass "Requested swiftGuard launch"
    else
        printf 'App launch declined. You can open swiftGuard from Applications later.\n'
    fi
}

case "${1:-}" in
    "")
        [[ $# -eq 0 ]] || fail "Usage: bash install.sh [--local <dist/build-id>]" ;;
    --local)
        [[ $# -eq 2 && -n "$2" ]] || fail "Usage: bash install.sh --local <dist/build-id>"
        [[ -d "$2" ]] || fail "Local release directory does not exist: $2"
        LOCAL_DIR=$(cd -- "$2" && pwd -P) ;;
    --help|-h)
        printf 'Usage: bash install.sh [--local <dist/build-id>]\n'
        printf 'Local mode copies release files; signature checks and approval remain required.\n'
        exit 0 ;;
    *) fail "Usage: bash install.sh [--local <dist/build-id>]" ;;
esac

printf '%sswiftGuard - verified download%s\n' "$BOLD" "$RESET"
printf 'Downloads the latest stable release and opens macOS Installer.\n'
printf 'It does not install the app or approve administrator prompts for you.\n'
[[ "$(/usr/bin/uname -s)" == "Darwin" ]] || fail "This script requires macOS."
[[ "$EUID" -ne 0 ]] || fail "Run this script as your normal user, not with sudo."

ARCH=$(/usr/bin/uname -m)
if [[ "$ARCH" == "x86_64" ]] &&
    [[ "$(/usr/sbin/sysctl -in sysctl.proc_translated 2>/dev/null || true)" == "1" ]]; then
    ARCH="arm64"
fi
case "$ARCH" in
    arm64) printf 'Detected Mac: Apple Silicon (arm64)\n' ;;
    x86_64) printf 'Detected Mac: Intel (x86_64)\n' ;;
    *) fail "Unsupported architecture: $ARCH" ;;
esac
PACKAGE="swiftGuard-$ARCH.pkg"

printf '\n%sWhat this script will do:%s\n' "$BOLD" "$RESET"
printf '1. Check GnuPG; ask before installing it with existing Homebrew if needed.\n'
if [[ -n "$LOCAL_DIR" ]]; then
    printf '2. Copy the matching PKG and signed checksums from your local build.\n'
else
    printf '2. Download the matching PKG and signed checksums from the latest stable GitHub release.\n'
fi
printf '3. Download the public key from keys.openpgp.org and verify its fingerprint.\n'
printf '4. Verify the checksum signature and the package checksum.\n'
printf '5. Ask before removing the verified PKG quarantine and opening Installer.\n'
printf '6. After you confirm completion, check the installed app and helper and offer to start the app.\n'
printf 'You complete installation in macOS Installer; files stay in Downloads.\n'
if ! confirm "Would you like to begin?"; then
    printf '\nCancelled. No downloads or changes were made.\n'
    exit 0
fi

step "Checking GnuPG"
if ! command -v gpg >/dev/null 2>&1; then
    printf 'GnuPG is needed to authenticate the release signature.\n'
    command -v brew >/dev/null 2>&1 ||
        fail "Homebrew is not installed. Install it from https://brew.sh, then rerun this script."
    if ! confirm "Install GnuPG with Homebrew (brew install gnupg)?"; then
        fail "GnuPG installation declined."
    fi
    brew install gnupg
    command -v gpg >/dev/null 2>&1 || fail "GnuPG is still unavailable."
fi
gpg --version >/dev/null
pass "GnuPG is available"

[[ -d "$HOME/Downloads" ]] || fail "Your Downloads folder is missing."
DOWNLOAD_DIR=$(/usr/bin/mktemp -d "$HOME/Downloads/swiftGuard.XXXXXXXX")
if [[ -n "$LOCAL_DIR" ]]; then
    step "Local test mode: copying $PACKAGE and its signed checksums"
    printf 'Source: %s\n' "$LOCAL_DIR"
    printf 'GitHub is not contacted. The pinned public key is still downloaded.\n'
    for name in "$PACKAGE" "SHA256SUMS" "SHA256SUMS.asc"; do
        [[ -f "$LOCAL_DIR/$name" && ! -L "$LOCAL_DIR/$name" ]] ||
            fail "Local release needs a regular, non-symlink file: $name"
    done
    for name in "$PACKAGE" "SHA256SUMS" "SHA256SUMS.asc"; do
        /bin/cp "$LOCAL_DIR/$name" "$DOWNLOAD_DIR/$name"
    done
else
    step "Finding the latest stable GitHub release"
    download "https://api.github.com/repos/$REPOSITORY/releases/latest" \
        "$DOWNLOAD_DIR/release.json"
    [[ "$(/usr/bin/plutil -extract draft raw -o - "$DOWNLOAD_DIR/release.json")" == "false" ]] ||
        fail "GitHub returned a draft release."
    [[ "$(/usr/bin/plutil -extract prerelease raw -o - "$DOWNLOAD_DIR/release.json")" == "false" ]] ||
        fail "GitHub returned a prerelease."
    TAG=$(/usr/bin/plutil -extract tag_name raw -o - "$DOWNLOAD_DIR/release.json")
    printf 'Release: %s\n' "$TAG"
    PACKAGE_URL=$(asset_url "$PACKAGE")
    SUMS_URL=$(asset_url "SHA256SUMS")
    SIGNATURE_URL=$(asset_url "SHA256SUMS.asc")

    step "Downloading $PACKAGE and its signed checksums"
    download "$PACKAGE_URL" "$DOWNLOAD_DIR/$PACKAGE"
    download "$SUMS_URL" "$DOWNLOAD_DIR/SHA256SUMS"
    download "$SIGNATURE_URL" "$DOWNLOAD_DIR/SHA256SUMS.asc"
fi
download "$KEY_URL" "$DOWNLOAD_DIR/swiftguard-release-key.asc"
pass "Downloads complete"

step "Checking the pinned release key"
printf 'Expected fingerprint: %s\n' "$FINGERPRINT"
printf 'The pin comes from this script. A keyserver does not prove who owns a key.\n'
printf 'Authenticate this fingerprint independently before trusting this script.\n'
# Keep release verification separate from the user's personal keyring.
KEY_HOME="$DOWNLOAD_DIR/verification-keyring"
/bin/mkdir "$KEY_HOME"
gpg --batch --no-autostart --homedir "$KEY_HOME" --with-colons \
    --show-keys --fingerprint "$DOWNLOAD_DIR/swiftguard-release-key.asc" \
    >"$DOWNLOAD_DIR/key-details.txt"
KEY_FINGERPRINT=$(/usr/bin/awk -F: '
    $1 == "pub" { count++; primary = 1; next }
    $1 == "fpr" && primary { fingerprint = $10; primary = 0 }
    END { if (count == 1) print fingerprint }
' "$DOWNLOAD_DIR/key-details.txt")
[[ "$KEY_FINGERPRINT" == "$FINGERPRINT" ]] || fail "The downloaded key does not match the pinned fingerprint."
gpg --batch --no-autostart --homedir "$KEY_HOME" \
    --import "$DOWNLOAD_DIR/swiftguard-release-key.asc"
pass "Public key matches the pinned fingerprint"

step "Verifying the checksum file's GPG signature"
if ! gpg --batch --no-autostart --homedir "$KEY_HOME" --status-fd 1 \
    --verify "$DOWNLOAD_DIR/SHA256SUMS.asc" "$DOWNLOAD_DIR/SHA256SUMS" \
    >"$DOWNLOAD_DIR/signature-status.txt" 2>"$DOWNLOAD_DIR/signature-details.txt"; then
    /bin/cat "$DOWNLOAD_DIR/signature-details.txt" >&2
    fail "Signature verification failed. Do not install these files."
fi
# VALIDSIG identifies the signer and, for subkeys, its primary fingerprint.
/usr/bin/awk -v pin="$FINGERPRINT" '
    $1 == "[GNUPG:]" && $2 == "VALIDSIG" && ($3 == pin || $12 == pin) { valid = 1 }
    END { exit !valid }
' "$DOWNLOAD_DIR/signature-status.txt" ||
    fail "The signature is not from the pinned release key."
pass "Checksum file authenticated"

step "Verifying the package's SHA-256 checksum"
# Extract only the exact package entry; never follow paths from the manifest.
EXPECTED_HASH=$(/usr/bin/awk -v package="$PACKAGE" '
    NF == 2 && ($2 == package || $2 == "*" package) {
        count++; hash = $1
    }
    END { if (count == 1) print hash }
' "$DOWNLOAD_DIR/SHA256SUMS")
[[ "$EXPECTED_HASH" =~ ^[0-9a-fA-F]{64}$ ]] ||
    fail "Signed checksums must contain exactly one valid entry for $PACKAGE."
ACTUAL_HASH=$(/usr/bin/shasum -a 256 "$DOWNLOAD_DIR/$PACKAGE")
ACTUAL_HASH=${ACTUAL_HASH%% *}
[[ "$(printf '%s' "$EXPECTED_HASH" | /usr/bin/tr 'A-F' 'a-f')" == "$ACTUAL_HASH" ]] ||
    fail "Package checksum mismatch. Do not install these files."
pass "Package matches the authenticated checksum"

step "Reading expected identities from the verified package"
EXPANDED="$DOWNLOAD_DIR/expanded-package"
/usr/sbin/pkgutil --expand-full "$DOWNLOAD_DIR/$PACKAGE" "$EXPANDED"
MANIFEST=""
while IFS= read -r -d '' candidate; do
    [[ -z "$MANIFEST" ]] || fail "The package contains multiple production manifests."
    MANIFEST=$candidate
done < <(/usr/bin/find "$EXPANDED" -type f -name production-manifest.json -print0)
[[ -n "$MANIFEST" ]] || fail "The package has no production manifest."
PAYLOAD=${MANIFEST%/*}
PACKAGE_INFO="$PAYLOAD/swiftGuard.app/Contents/Info.plist"
[[ -f "$PACKAGE_INFO" && -f "$PAYLOAD/swiftguardhelper" ]] ||
    fail "The package's matched app and helper are missing."
APP_PIN=$(/usr/bin/plutil -extract app_cdhash raw -o - "$MANIFEST")
HELPER_PIN=$(/usr/bin/plutil -extract helper_cdhash raw -o - "$MANIFEST")
HELPER_HASH=$(/usr/bin/plutil -extract helper_sha256 raw -o - "$MANIFEST")
[[ "$APP_PIN" =~ ^[0-9a-f]{40}$ && "$HELPER_PIN" =~ ^[0-9a-f]{40}$ &&
    "$HELPER_HASH" =~ ^[0-9a-f]{64}$ ]] || fail "Invalid package identity fields."
/usr/bin/codesign --verify --deep --strict -R "=cdhash H\"$APP_PIN\"" \
    "$PAYLOAD/swiftGuard.app"
/usr/bin/codesign --verify --strict -R "=cdhash H\"$HELPER_PIN\"" \
    "$PAYLOAD/swiftguardhelper"
PAYLOAD_HASH=$(/usr/bin/shasum -a 256 "$PAYLOAD/swiftguardhelper")
[[ "${PAYLOAD_HASH%% *}" == "$HELPER_HASH" ]] ||
    fail "Packaged helper does not match its manifest."

step "Ready to open macOS Installer"
printf 'Verified package: %s\n' "$DOWNLOAD_DIR/$PACKAGE"
printf 'Verification does not certify the software as safe or notarized.\n'
if ! confirm "Trust this verified package, remove its quarantine if present, and open Installer?"; then
    printf '\nCancelled. Verified files remain in %s\n' "$DOWNLOAD_DIR"
    exit 0
fi
ATTRIBUTES=$(/usr/bin/xattr "$DOWNLOAD_DIR/$PACKAGE")
if printf '%s\n' "$ATTRIBUTES" | /usr/bin/grep -qx 'com.apple.quarantine'; then
    /usr/bin/xattr -d com.apple.quarantine "$DOWNLOAD_DIR/$PACKAGE"
    pass "Removed quarantine from this verified package only"
else
    pass "Package has no quarantine attribute"
fi
/usr/bin/open "$DOWNLOAD_DIR/$PACKAGE"
pass "Opening Installer. Review its prompts and approve installation only if you choose."
printf '\nComplete installation in Installer, then return to this terminal.\n'
if confirm "Has Installer reported a successful installation?"; then
    step "Checking the installed app and helper"
    verify_installation
else
    printf 'Installation check skipped. No app was started.\n'
fi
