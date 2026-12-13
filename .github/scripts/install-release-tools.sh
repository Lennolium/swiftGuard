#!/bin/bash

set -euo pipefail

check_gpg() {
    command -v gpg >/dev/null || return 1
    local version
    version="$(gpg --version)"
    python -c '
import sys
line = sys.argv[1].splitlines()[0]
version = tuple(map(int, line.split()[-1].split(".")))
sys.exit(0 if version == (2, 5, 21) or version >= (2, 5, 24) else 1)
' "$version"
}

install_gpg() {
    if ! check_gpg; then
        echo "Checking prebuilt GnuPG packages (minimum 2.5.24)"
        local tag dependencies dependency metadata
        local -a formulae=(gnupg)
        case "$(sw_vers -productVersion)" in
            15.*) tag=sequoia ;;
            26.*) tag=tahoe ;;
            *) echo "Unsupported runner macOS version for GnuPG bottles" >&2; return 1 ;;
        esac
        if test "$1" = arm64; then tag="arm64_$tag"; fi
        dependencies="$(HOMEBREW_NO_AUTO_UPDATE=1 brew deps gnupg)"
        while IFS= read -r dependency; do
            if test -n "$dependency"; then formulae+=("$dependency"); fi
        done <<< "$dependencies"
        metadata="$(HOMEBREW_NO_AUTO_UPDATE=1 brew info --json=v2 "${formulae[@]}")"
        python -c '
import json, sys
formulas = json.load(sys.stdin)["formulae"]
missing = [
    f["name"] for f in formulas
    if not any(tag in f.get("bottle", {}).get("stable", {}).get("files", {})
               for tag in (sys.argv[1], "all"))
]
if missing:
    sys.exit("No compatible GnuPG bottles for: " + ", ".join(missing)
             + ". Refusing source compilation.")
' "$tag" <<< "$metadata"
        HOMEBREW_NO_AUTO_UPDATE=1 brew fetch --bottle-tag="$tag" --deps gnupg
        HOMEBREW_NO_AUTO_UPDATE=1 brew install --force-bottle gnupg
        check_gpg || { echo "Installed GnuPG does not meet the minimum version" >&2; return 1; }
    fi
    gpg --version
}

install_syft() {
    local machine checksum directory archive
    case "$1" in
        arm64)
            machine=arm64
            checksum=38afbcc03a9d9afac2d7572432fd2c435e051e03930582ea90f4710ffb515224
            ;;
        x86_64)
            machine=amd64
            checksum=73c6100bc43fbcc1c99aed3428d859c6289c4076be7e296dde7e427324c15908
            ;;
        *) echo "Unsupported release architecture: $1" >&2; return 1 ;;
    esac
    directory="$(mktemp -d "$RUNNER_TEMP/swiftguard-syft.XXXXXX")"
    archive="$directory/syft.tar.gz"
    echo "Downloading and verifying official Syft 1.57.2 ($machine)"
    curl -fsSL --retry 3 --connect-timeout 20 --max-time 180 \
        "https://github.com/anchore/syft/releases/download/v1.57.2/syft_1.57.2_darwin_$machine.tar.gz" \
        -o "$archive"
    printf '%s  %s\n' "$checksum" "$archive" | shasum -a 256 -c -
    tar -xzf "$archive" -C "$directory" syft
    mkdir -p "$RUNNER_TEMP/swiftguard-tools"
    install -m 755 "$directory/syft" "$RUNNER_TEMP/swiftguard-tools/syft"
    "$RUNNER_TEMP/swiftguard-tools/syft" version
    printf '%s\n' "$RUNNER_TEMP/swiftguard-tools" >> "$GITHUB_PATH"
    rm "$archive" "$directory/syft"
    rmdir "$directory"
}

install_trivy() {
    local machine checksum directory archive
    case "$1" in
        arm64)
            machine=ARM64
            checksum=83a0ed9b360e31c07b9bdfed3dadea01136f83fbe3b7f6f57112b2aa033783c5
            ;;
        x86_64)
            machine=64bit
            checksum=80418b41b3371b2013a28d438f6051e0d430ba6619a71efb4bcb423b367fdfd7
            ;;
        *) echo "Unsupported release architecture: $1" >&2; return 1 ;;
    esac
    directory="$(mktemp -d "$RUNNER_TEMP/swiftguard-trivy.XXXXXX")"
    archive="$directory/trivy.tar.gz"
    echo "Downloading and verifying official Trivy 0.77.0 ($machine)"
    curl -fsSL --retry 3 --connect-timeout 20 --max-time 180 \
        "https://github.com/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_macOS-$machine.tar.gz" \
        -o "$archive"
    printf '%s  %s\n' "$checksum" "$archive" | shasum -a 256 -c -
    tar -xzf "$archive" -C "$directory" trivy
    mkdir -p "$RUNNER_TEMP/swiftguard-tools"
    install -m 755 "$directory/trivy" "$RUNNER_TEMP/swiftguard-tools/trivy"
    "$RUNNER_TEMP/swiftguard-tools/trivy" --version
    printf '%s\n' "$RUNNER_TEMP/swiftguard-tools" >> "$GITHUB_PATH"
    rm "$archive" "$directory/trivy"
    rmdir "$directory"
}

if test "${BASH_SOURCE[0]}" = "$0"; then
    case "${1:-}" in
        arm64|x86_64) ;;
        *) echo "Usage: $0 arm64|x86_64" >&2; exit 1 ;;
    esac
    install_gpg "$1"
    install_syft "$1"
    install_trivy "$1"
fi
