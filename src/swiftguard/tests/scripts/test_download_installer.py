#!/usr/bin/env python3

"""
scripts/test_download_installer.py: Isolate the guided download.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.1"
__build__ = "2026.42"
__date__ = "2026-12-16"
__status__ = "Development"

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests import PROJECT_ROOT

PIN = "F452A2521A91043CA02D4C065BE3C31EF9DFCEA7"
MOCK_TOOL = r"""#!/bin/bash
set -eu
name=${0##*/}
printf '%s\n' "$name $*" >> "$FIXTURE/log"
case "$name" in
    uname)
        if [[ "$1" == "-s" ]]; then echo Darwin; else echo "$ARCH"; fi ;;
    sysctl) echo "${TRANSLATED:-0}" ;;
    curl)
        destination=""
        while [[ $# -gt 1 ]]; do
            if [[ "$1" == "--output" ]]; then
                destination=$2; shift
            fi
            shift
        done
        case "$1" in
            */latest) source=release.json ;;
            */by-fingerprint/*) source=key.asc ;;
            *) source=${1##*/} ;;
        esac
        [[ "${DOWNLOAD_FAILURE:-0}" == "0" ]] || exit 22
        /bin/cp "$FIXTURE/$source" "$destination" ;;
    gpg)
        case " $* " in
            *" --show-keys "*)
                printf 'pub:::::::::\nfpr:::::::::%s:\n' "${KEY_PIN}" ;;
            *" --verify "*)
                [[ "${SIGNATURE_FAILURE:-0}" == "0" ]] || exit 1
                printf '[GNUPG:] VALIDSIG %s 2026-11-26 1 0 4 0 1 10 00 %s\n' \
                    "${SIGNER_PIN}" "${PRIMARY_PIN:-$SIGNER_PIN}" ;;
        esac ;;
    brew)
        /bin/cp "$FIXTURE/gpg-template" "$FIXTURE/bin/gpg" ;;
    xattr)
        if [[ "$1" != "-d" && "${QUARANTINE:-1}" == "1" ]]; then
            echo com.apple.quarantine
        fi ;;
    open) ;;
    codesign)
        [[ "${IDENTITY_FAILURE:-0}" == "0" ]] || exit 1 ;;
    pkgutil)
        /bin/mkdir -p "$3/payload/swiftGuard.app/Contents"
        /bin/cp "$FIXTURE/production-manifest.json" "$3/payload/"
        /bin/cp "$FIXTURE/Info.plist" "$3/payload/swiftGuard.app/Contents/"
        /bin/cp "$FIXTURE/swiftGuard-arm64.pkg" "$3/payload/swiftguardhelper"
        ;;
    *) exit 1 ;;
esac
"""


@unittest.skipUnless(sys.platform == "darwin", "Requires macOS plutil")
class DownloadInstallerTests(unittest.TestCase):
    """
    Replace network, key tools and macOS effects with inert fixtures.
    """

    def setUp(self) -> None:
        """
        Create a private fake release and isolated command path.

        :return: None.
        :rtype: None
        """

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.root / "Downloads").mkdir()
        for name in (
            "uname",
            "sysctl",
            "curl",
            "gpg",
            "brew",
            "xattr",
            "open",
            "codesign",
            "pkgutil",
        ):
            tool = self.bin / name
            tool.write_text(MOCK_TOOL)
            tool.chmod(0o700)
        (self.root / "gpg-template").write_text(MOCK_TOOL)
        (self.root / "gpg-template").chmod(0o700)
        script = (PROJECT_ROOT.parent.parent / "install.sh").read_text()
        for name, prefix in (
            ("uname", "/usr/bin"),
            ("sysctl", "/usr/sbin"),
            ("curl", "/usr/bin"),
            ("xattr", "/usr/bin"),
            ("open", "/usr/bin"),
            ("codesign", "/usr/bin"),
            ("pkgutil", "/usr/sbin"),
        ):
            script = script.replace(f"{prefix}/{name}", f'"{self.bin / name}"')
        script = script.replace("</dev/tty", "")
        script = script.replace(
            "/Library/Application Support/dev.lennolium.swiftguard/"
            "swiftGuard.app",
            str(self.root / "installed/swiftGuard.app"),
        ).replace(
            "/Library/PrivilegedHelperTools/swiftGuardhelper",
            str(self.root / "installed/swiftguardhelper"),
        )
        script = script.replace('[[ "$EUID" -ne 0 ]]', "[[ 1 -ne 0 ]]")
        self.script = self.root / "install.sh"
        self.script.write_text(script)
        self.environment = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(self.root),
            "FIXTURE": str(self.root),
            "ARCH": "arm64",
            "KEY_PIN": PIN,
            "SIGNER_PIN": PIN,
            "NO_COLOR": "1",
        }
        assets = []
        for name in (
            "swiftGuard-arm64.pkg",
            "swiftGuard-x86_64.pkg",
            "SHA256SUMS",
            "SHA256SUMS.asc",
        ):
            assets.append(
                {
                    "name": name,
                    "browser_download_url": (
                        "https://github.com/Lennolium/swiftGuard/"
                        f"releases/download/v1.0.0/{name}"
                    ),
                }
            )
        self.release = {
            "draft": False,
            "prerelease": False,
            "tag_name": "v1.0.0",
            "assets": assets,
        }
        for name in ("swiftGuard-arm64.pkg", "swiftGuard-x86_64.pkg"):
            (self.root / name).write_bytes(b"inert package")
        digest = hashlib.sha256(b"inert package").hexdigest()
        (self.root / "production-manifest.json").write_text(
            json.dumps(
                {
                    "app_cdhash": "a" * 40,
                    "helper_cdhash": "b" * 40,
                    "helper_sha256": digest,
                }
            )
        )
        (self.root / "Info.plist").write_text(
            json.dumps(
                {
                    "CFBundleIdentifier": "dev.lennolium.swiftguard",
                    "CFBundleShortVersionString": "1.0.0",
                    "CFBundleVersion": "2026.33",
                }
            )
        )
        installed = self.root / "installed/swiftGuard.app/Contents"
        installed.mkdir(parents=True)
        (installed / "Info.plist").write_bytes(
            (self.root / "Info.plist").read_bytes()
        )
        (self.root / "installed/swiftguardhelper").write_bytes(
            b"inert package"
        )
        (self.root / "SHA256SUMS").write_text(
            f"{digest}  swiftGuard-arm64.pkg\n"
            f"{digest}  swiftGuard-x86_64.pkg\n"
        )
        (self.root / "SHA256SUMS.asc").write_text("inert signature")
        (self.root / "key.asc").write_text("inert public key")

    def run_script(
        self,
        answers: str = "y\nn\n",
        arguments: tuple[str, ...] = (),
        start_answer: str = "y",
    ) -> subprocess.CompletedProcess[str]:
        """
        Run only substituted tools, with scripted approval input.

        :param answers: Approval responses.
        :type answers: str
        :param arguments: Explicit installer command-line options.
        :type arguments: tuple[str, ...]
        :param start_answer: Approval for starting the guided workflow.
        :type start_answer: str
        :return: Captured shell result.
        :rtype: subprocess.CompletedProcess
        """

        (self.root / "release.json").write_text(json.dumps(self.release))
        return subprocess.run(
            ["/bin/bash", str(self.script), *arguments],
            input=f"{start_answer}\n{answers}",
            text=True,
            capture_output=True,
            env=self.environment,
            timeout=10,
            check=False,
        )

    def test_architectures_and_rosetta(self) -> None:
        """
        Select the native architecture and open only verified packages.

        :return: None.
        :rtype: None
        """

        for architecture, translated, expected in (
            ("arm64", "0", "arm64"),
            ("x86_64", "0", "x86_64"),
            ("x86_64", "1", "arm64"),
        ):
            with self.subTest(architecture=architecture, rosetta=translated):
                (self.root / "log").write_text("")
                self.environment.update(
                    ARCH=architecture, TRANSLATED=translated
                )
                result = self.run_script()
                self.assertEqual(result.returncode, 0, result.stderr)
                log = (self.root / "log").read_text()
                self.assertIn("xattr -d com.apple.quarantine", log)
                opened = [
                    line
                    for line in log.splitlines()
                    if line.startswith("open ")
                ]
                self.assertEqual(len(opened), 1)
                self.assertTrue(
                    opened[0].endswith(f"/swiftGuard-{expected}.pkg")
                )

    def test_failed_verification_never_opens_or_strips(self) -> None:
        """
        Reject key, signer, signature and download failures.

        :return: None.
        :rtype: None
        """

        for variable, value in (
            ("KEY_PIN", "A" * 40),
            ("SIGNER_PIN", "B" * 40),
            ("SIGNATURE_FAILURE", "1"),
            ("DOWNLOAD_FAILURE", "1"),
        ):
            with self.subTest(variable=variable):
                (self.root / "log").write_text("")
                self.environment.update(KEY_PIN=PIN, SIGNER_PIN=PIN)
                self.environment.pop("SIGNATURE_FAILURE", None)
                self.environment.pop("DOWNLOAD_FAILURE", None)
                self.environment[variable] = value
                result = self.run_script()
                self.assertNotEqual(result.returncode, 0)
                log = (self.root / "log").read_text()
                self.assertNotIn("open ", log)
                self.assertNotIn("xattr ", log)

    def test_source_checksum_does_not_require_source_download(self) -> None:
        """
        Install without downloading optional release sources.

        :return: None.
        :rtype: None
        """

        checksums = self.root / "SHA256SUMS"
        original = checksums.read_text()
        for asset in (
            "third-party-sources.tar.gz",
            "swiftGuard-third-party-sources.tar.gz",
        ):
            with self.subTest(asset=asset):
                (self.root / "log").write_text("")
                checksums.write_text(f"{original}{'a' * 64}  {asset}\n")
                result = self.run_script()
                self.assertEqual(result.returncode, 0, result.stderr)
                log = (self.root / "log").read_text()
                self.assertNotIn(asset, log)

    def test_bad_or_duplicate_checksum_is_rejected(self) -> None:
        """
        Reject corrupted packages and ambiguous manifest entries.

        :return: None.
        :rtype: None
        """

        original = (self.root / "SHA256SUMS").read_text()
        for manifest in (
            "0" * 64 + "  swiftGuard-arm64.pkg\n",
            original + original,
        ):
            with self.subTest(manifest=manifest):
                (self.root / "log").write_text("")
                (self.root / "SHA256SUMS").write_text(manifest)
                self.assertNotEqual(self.run_script().returncode, 0)
                self.assertNotIn("xattr ", (self.root / "log").read_text())
                self.assertNotIn("open ", (self.root / "log").read_text())

    def test_missing_asset_and_prerelease_are_rejected(self) -> None:
        """
        Stop rather than select an incomplete or unstable release.

        :return: None.
        :rtype: None
        """

        self.release["prerelease"] = True
        self.assertNotEqual(self.run_script().returncode, 0)
        self.release["prerelease"] = False
        self.release["assets"] = []
        self.assertNotEqual(self.run_script().returncode, 0)
        self.assertNotIn("open ", (self.root / "log").read_text())

    def test_unsafe_or_duplicate_asset_is_rejected(self) -> None:
        """
        Reject off-repository URLs and ambiguous asset names.

        :return: None.
        :rtype: None
        """

        assets = self.release["assets"]
        original = assets[0]["browser_download_url"]
        assets[0]["browser_download_url"] = "https://example.com/file.pkg"
        self.assertNotEqual(self.run_script().returncode, 0)
        assets[0]["browser_download_url"] = original
        assets.append(assets[0].copy())
        self.assertNotEqual(self.run_script().returncode, 0)
        self.assertNotIn("open ", (self.root / "log").read_text())

    def test_signing_subkey_matches_primary_pin(self) -> None:
        """
        Accept a signing subkey bound to the pinned primary key.

        :return: None.
        :rtype: None
        """

        self.environment.update(SIGNER_PIN="C" * 40, PRIMARY_PIN=PIN)
        result = self.run_script("n\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Checksum file authenticated", result.stdout)

    def test_cancel_and_absent_quarantine(self) -> None:
        """
        Honor refusal and avoid deleting an absent attribute.

        :return: None.
        :rtype: None
        """

        result = self.run_script("n\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("xattr ", (self.root / "log").read_text())
        self.assertNotIn("open ", (self.root / "log").read_text())
        self.environment["QUARANTINE"] = "0"
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("xattr -d", (self.root / "log").read_text())
        self.assertIn("open ", (self.root / "log").read_text())

    def test_local_mode_copies_and_verifies_without_github(self) -> None:
        """
        Preserve local originals and verify copies before opening.

        :return: None.
        :rtype: None
        """

        for architecture in ("arm64", "x86_64"):
            with self.subTest(architecture=architecture):
                self.environment["ARCH"] = architecture
                (self.root / "log").write_text("")
                package = self.root / f"swiftGuard-{architecture}.pkg"
                original = package.read_bytes()
                result = self.run_script(arguments=("--local", str(self.root)))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(package.read_bytes(), original)
                log = (self.root / "log").read_text()
                self.assertNotIn("api.github.com", log)
                self.assertNotIn("releases/download", log)
                self.assertIn("by-fingerprint", log)
                self.assertIn("--verify", log)
                opened = [
                    line
                    for line in log.splitlines()
                    if line.startswith("open ")
                ]
                self.assertEqual(len(opened), 1)
                self.assertIn("/Downloads/swiftGuard.", opened[0])

    def test_local_failures_do_not_open_installer(self) -> None:
        """
        Reject missing, linked and corrupted local release files.

        :return: None.
        :rtype: None
        """

        package = self.root / "swiftGuard-arm64.pkg"
        package.unlink()
        self.assertNotEqual(
            self.run_script(arguments=("--local", str(self.root))).returncode,
            0,
        )
        package.symlink_to(self.root / "swiftGuard-x86_64.pkg")
        self.assertNotEqual(
            self.run_script(arguments=("--local", str(self.root))).returncode,
            0,
        )
        package.unlink()
        package.write_bytes(b"corrupted")
        self.assertNotEqual(
            self.run_script(arguments=("--local", str(self.root))).returncode,
            0,
        )
        log = (self.root / "log").read_text()
        self.assertNotIn("open ", log)
        self.assertNotIn("xattr ", log)

    def test_invalid_arguments_fail_before_side_effects(self) -> None:
        """
        Reject incomplete or unknown options without downloads.

        :return: None.
        :rtype: None
        """

        for arguments in (
            ("--local",),
            ("--unknown",),
            ("--local", "/missing", "extra"),
        ):
            with self.subTest(arguments=arguments):
                self.assertNotEqual(
                    self.run_script(arguments=arguments).returncode, 0
                )
        self.assertFalse((self.root / "log").exists())

    def test_start_refusal_has_no_side_effects(self) -> None:
        """
        Display the overview and stop before tools or downloads.

        :return: None.
        :rtype: None
        """

        result = self.run_script(start_answer="n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("What this script will do:", result.stdout)
        self.assertIn("Would you like to begin?", result.stdout)
        log = (self.root / "log").read_text()
        self.assertNotIn("gpg ", log)
        self.assertNotIn("curl ", log)
        self.assertNotIn("brew ", log)
        self.assertNotIn("xattr ", log)
        self.assertNotIn("open ", log)
        self.assertEqual(list((self.root / "Downloads").iterdir()), [])

    def test_verified_installation_offers_launch(self) -> None:
        """
        Launch only after completion and matching installation checks.

        :return: None.
        :rtype: None
        """

        result = self.run_script("y\ny\ny\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("both signed identities match", result.stdout)
        self.assertIn("open -a ", (self.root / "log").read_text())

    def test_mismatched_installation_is_not_launched(self) -> None:
        """
        Reject old builds and modified helpers after completion.

        :return: None.
        :rtype: None
        """

        info = self.root / "installed/swiftGuard.app/Contents/Info.plist"
        data = json.loads(info.read_text())
        data["CFBundleVersion"] = "2026.1"
        info.write_text(json.dumps(data))
        result = self.run_script("y\ny\ny\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("open -a ", (self.root / "log").read_text())
        info.write_bytes((self.root / "Info.plist").read_bytes())
        (self.root / "installed/swiftguardhelper").write_bytes(b"modified")
        result = self.run_script("y\ny\ny\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("open -a ", (self.root / "log").read_text())

    def test_gnupg_install_requires_consent(self) -> None:
        """
        Install the mocked dependency only after explicit approval.

        :return: None.
        :rtype: None
        """

        (self.bin / "gpg").unlink()
        self.assertNotEqual(self.run_script("n\n").returncode, 0)
        self.assertNotIn("brew install", (self.root / "log").read_text())
        result = self.run_script("y\nn\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("brew install gnupg", (self.root / "log").read_text())
        self.assertNotIn("open ", (self.root / "log").read_text())
