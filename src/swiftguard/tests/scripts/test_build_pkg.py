#!/usr/bin/env python3

"""
scripts/test_build_pkg.py: Test packaging without installed-path access.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import hashlib
import json
import os
import plistlib
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import build_pkg
from tests import PROJECT_ROOT


class PackageTests(unittest.TestCase):
    """
    Keep approval, payload layout and startup scripts fail-closed.
    """

    def setUp(self) -> None:
        """
        Create fixtures beneath the project build directory.

        :return: None.
        :rtype: None
        """

        parent = PROJECT_ROOT.parent.parent / "build" / "pkg-tests"
        signer = patch.object(
            build_pkg, "signing_identity", return_value="c" * 40
        )
        signer.start()
        self.addCleanup(signer.stop)
        parent.mkdir(parents=True, exist_ok=True)
        self.storage = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.storage.cleanup)
        self.root = Path(self.storage.name)
        self.release = self.root / "dist"
        self.release.mkdir()
        self.helper = self.release / "swiftguardhelper"
        self.helper.write_bytes(b"\xcf\xfa\xed\xfefixture helper")
        self.helper.chmod(0o755)
        app = self.release / "swiftGuard.app"
        app.mkdir()
        (app / "Contents").mkdir()
        (app / "Contents/Info.plist").write_bytes(
            plistlib.dumps(
                {
                    "CFBundleShortVersionString": "1.2.3",
                    "CFBundleVersion": "2026.42",
                }
            )
        )
        (app / "fixture").write_bytes(b"\xcf\xfa\xed\xfefixture app")
        self.manifest: dict[str, object] = {
            "version": 1,
            "app_profile": "certificate_pinned_v1",
            "app_bundle": "swiftGuard.app",
            "app_cdhash": "a" * 40,
            "helper_binary": "swiftguardhelper",
            "helper_cdhash": "b" * 40,
            "helper_sha256": hashlib.sha256(
                self.helper.read_bytes()
            ).hexdigest(),
        }
        self.write_manifest()

    def test_command_uses_repository_build_directory(self) -> None:
        """
        Keep the package builder's work in the repository root.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(sys, "argv", ["build_pkg", str(self.release)]),
            patch.object(build_pkg, "build_package") as build_package,
        ):
            self.assertEqual(build_pkg.main(), 0)
        build_package.assert_called_once_with(
            self.release, PROJECT_ROOT.parent.parent / "build/packages"
        )

    def write_manifest(self) -> None:
        """
        Write the current fixture manifest.

        :return: None.
        :rtype: None
        """

        (self.release / "production-manifest.json").write_text(
            json.dumps(self.manifest), encoding="utf-8"
        )

    def test_exact_manifest_bytes_and_schema(self) -> None:
        """
        Pin original bytes and reject alternate schemas.

        :return: None.
        :rtype: None
        """

        data, manifest = build_pkg.read_manifest(self.release)
        self.assertEqual(json.loads(data), manifest)
        for field, value in (
            ("version", True),
            ("app_profile", "ad_hoc_pinned_v1"),
            ("app_bundle", "../swiftGuard.app"),
            ("helper_cdhash", "A" * 40),
            ("helper_sha256", "0"),
            ("unknown", "field"),
        ):
            with self.subTest(field=field):
                original = self.manifest.copy()
                self.manifest[field] = value
                self.write_manifest()
                with self.assertRaises(ValueError):
                    build_pkg.read_manifest(self.release)
                self.manifest = original

    def test_manifest_duplicate_and_symlink_rejected(self) -> None:
        """
        Do not approve duplicate JSON fields or linked manifests.

        :return: None.
        :rtype: None
        """

        path = self.release / "production-manifest.json"
        path.write_text('{"version":1,"version":1}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            build_pkg.read_manifest(self.release)
        path.unlink()
        path.symlink_to(self.helper)
        with self.assertRaises(ValueError):
            build_pkg.read_manifest(self.release)

    def test_payload_links_rejected_and_modes_normalized(self) -> None:
        """
        Package regular code trees and readonly files only.

        :return: None.
        :rtype: None
        """

        destination = self.root / "copy"
        build_pkg._copy_artifact(self.helper, destination)
        self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o555)
        source = self.release / "swiftGuard.app"
        (source / "linked").symlink_to(self.helper)
        with self.assertRaisesRegex(ValueError, "links"):
            build_pkg._copy_artifact(source, self.root / "bad-copy")
        (source / "linked").unlink()
        os.link(self.helper, source / "hardlink")
        with self.assertRaisesRegex(ValueError, "links"):
            build_pkg._copy_artifact(source, self.root / "bad-copy")

    def test_fixed_script_has_no_runtime_developer_tools(self) -> None:
        """
        Invoke fixed native code on the startup volume only.

        :return: None.
        :rtype: None
        """

        script = self.root / "postinstall"
        target = build_pkg.BASE + "/package-staging/" + "a" * 32
        build_pkg._write_script(
            script, target + "/install-driver", "--install"
        )
        text = script.read_text()
        self.assertIn('[ "${3:-}" = "/" ]', text)
        self.assertIn("/usr/bin/env -i PATH=", text)
        self.assertIn(target + '/install-driver" --install', text)
        for forbidden in ("python", "swiftc", "xcrun", "sudo", "HOME"):
            self.assertNotIn(forbidden, text)

    def test_package_build_is_not_installation(self) -> None:
        """
        Exercise orchestration with inert tool responses only.

        :return: None.
        :rtype: None
        """

        commands: list[list[str]] = []

        def fake_run(arguments: list[str], cwd: Path) -> str:
            """
            Record tools and emulate the native compiled plan.

            :param arguments: Inert developer tool argument vector.
            :type arguments: list[str]
            :param cwd: Isolated developer work directory.
            :type cwd: pathlib.Path
            :return: Simulated native plan or empty tool output.
            :rtype: str
            """

            commands.append(arguments)
            if arguments[0] == "/usr/bin/vtool":
                minimum = (
                    "11.0"
                    if Path(arguments[-1]).name == "swiftguardhelper"
                    else "26.0"
                )
                return (
                    f"{arguments[-1]}:\nLoad command 1\n"
                    " cmd LC_BUILD_VERSION\n platform MACOS\n"
                    f" minos {minimum}\n sdk 26.0\n"
                )
            if arguments[:2] == ["/usr/bin/xcrun", "swiftc"]:
                Path(arguments[-1]).write_bytes(b"inert native fixture")
            if arguments[-1] == "--check":
                source = next(cwd.glob("Install.swift")).read_text()
                payload = source.split('let payload = "', 1)[1].split('"')[0]
                return json.dumps(
                    {
                        "manifest_sha256": hashlib.sha256(
                            (
                                self.release / "production-manifest.json"
                            ).read_bytes()
                        ).hexdigest(),
                        "payload": payload,
                    }
                )
            if arguments[0] == "/usr/bin/productbuild":
                Path(arguments[-1]).write_bytes(b"inert package fixture")
            return ""

        with (
            patch.object(build_pkg.sys, "platform", "darwin"),
            patch.object(build_pkg.os, "geteuid", return_value=501),
            patch.object(build_pkg, "_run", side_effect=fake_run),
        ):
            output = build_pkg.build_package(self.release, self.root / "work")
        self.assertTrue(output.is_file())
        self.assertEqual(
            output.name, f"swiftGuard-{build_pkg.platform.machine()}.pkg"
        )
        native = next(
            (self.root / "work").glob("pkg-*/scripts/postinstall")
        ).read_text()
        self.assertIn("install-driver", native)
        distribution = next(
            (self.root / "work").glob("pkg-*/Distribution.xml")
        ).read_text()
        self.assertEqual(build_pkg.PACKAGE_MINIMUM_OS, "14.0")
        self.assertIn('<os-version min="14.0"/>', distribution)
        self.assertNotIn('<os-version min="26.0"/>', distribution)
        self.assertIn('<license file="License.html"/>', distribution)
        self.assertIn('version="1.2.3"', distribution)
        root = next((self.root / "work").glob("pkg-*/root"))
        staging = root / build_pkg.BASE.removeprefix("/") / "package-staging"
        self.assertEqual(stat.S_IMODE(staging.stat().st_mode), 0o700)
        self.assertEqual(
            stat.S_IMODE(next(staging.iterdir()).stat().st_mode), 0o700
        )
        for command in commands:
            self.assertNotIn("/usr/sbin/installer", command)
            self.assertNotIn("/bin/launchctl", command)
            self.assertNotIn("--install", command)
        self.assertTrue(
            any(command[0] == "/usr/bin/pkgbuild" for command in commands)
        )
        package_command = next(
            command
            for command in commands
            if command[0] == "/usr/bin/pkgbuild"
        )
        self.assertEqual(
            package_command[package_command.index("--version") + 1], "1.2.3"
        )

    def test_localized_pages_use_bundle_identity_and_license(self) -> None:
        """
        Render system typography, concise copy and the original license.

        :return: None.
        :rtype: None
        """

        resources = self.root / "resources"
        build_pkg.prepare_resources(self.release, resources)
        for language in ("de", "en"):
            directory = resources / f"{language}.lproj"
            self.assertFalse((directory / "app-icon.png").exists())
            for name in ("Welcome.html", "Conclusion.html"):
                page = (directory / name).read_text()
                self.assertIn("-apple-system", page)
                self.assertNotIn("<img", page)
                self.assertIn("1.2.3", page)
                self.assertIn("2026.42", page)
                self.assertIn("<strong>System", page)
                self.assertNotIn("@VERSION@", page)
                self.assertNotIn("@BUILD@", page)
                self.assertNotIn("Xcode", page)
            welcome = (directory / "Welcome.html").read_text()
            self.assertIn("macOS 26", welcome)
            self.assertIn("macOS 14", welcome)
            self.assertNotIn("Die Installationsfreigabe", welcome)
            self.assertNotIn("Permission to install", welcome)
            self.assertIn(
                "eigene Gefahr" if language == "de" else "own risk",
                welcome,
            )
            account = (
                "Für deinen Benutzer eingerichtet"
                if language == "de"
                else "Set up for your account"
            )
            compatibility = (
                "macOS-Kompatibilität"
                if language == "de"
                else "macOS compatibility"
            )
            self.assertLess(
                welcome.index(account), welcome.index(compatibility)
            )
            license_page = (directory / "License.html").read_text()
            self.assertIn(
                build_pkg.escape(
                    (PROJECT_ROOT.parent.parent / "LICENSE").read_text()
                ),
                license_page,
            )
        info = self.release / "swiftGuard.app/Contents/Info.plist"
        info.write_bytes(plistlib.dumps({"CFBundleVersion": "1"}))
        with self.assertRaises(ValueError):
            build_pkg.prepare_resources(self.release, self.root / "invalid")

    def test_macho_minimum_platforms_and_slices(self) -> None:
        """
        Inspect all slices and reject missing or unsupported targets.

        :return: None.
        :rtype: None
        """

        modern = (
            "fixture (architecture arm64):\nLoad command 1\n"
            " cmd LC_BUILD_VERSION\n platform MACOS\n minos 26.0\n"
            " sdk 26.1\n ntools 1\n tool LD\n version 1234.5\n"
        )
        legacy = (
            "fixture (architecture x86_64):\nLoad command 2\n"
            " cmd LC_VERSION_MIN_MACOSX\n version 10.15.7\n sdk 15.0\n"
        )
        self.assertEqual(build_pkg._macho_minimum(legacy), (10, 15, 7))
        self.assertEqual(build_pkg._macho_minimum(modern + legacy), (26, 0, 0))
        for invalid in (
            "",
            "fixture:\n",
            modern.replace("MACOS", "IOS"),
            modern.replace("MACOS", "MACCATALYST"),
            modern.replace("LC_BUILD_VERSION", "LC_VERSION_MIN_IPHONEOS"),
            modern.replace(" minos 26.0\n", ""),
            modern.replace("26.0", "unknown"),
            modern + "missing-slice:\n",
        ):
            with self.subTest(output=invalid), self.assertRaises(ValueError):
                build_pkg._macho_minimum(invalid)
        with patch.object(build_pkg, "_run", return_value=legacy):
            self.assertEqual(
                build_pkg.minimum_system_version(self.release), "13.0"
            )
        self.helper.write_bytes(b"not Mach-O")
        with (
            patch.object(build_pkg, "_run", return_value=modern),
            self.assertRaises(ValueError),
        ):
            build_pkg.minimum_system_version(self.release)

    def test_native_source_transaction_order(self) -> None:
        """
        Keep validation before bootout and trust publication last.

        :return: None.
        :rtype: None
        """

        source = (PROJECT_ROOT / "deployment/pkg/Install.swift").read_text(
            encoding="utf-8"
        )
        body = source.split("func install() throws {", 1)[1]
        self.assertLess(
            body.index("--verify-production-helper"), body.index('"bootout"')
        )
        self.assertLess(
            body.index("try stopRunningApplications()"),
            body.index('"bootout"'),
        )
        self.assertLess(
            body.rindex("try stopRunningApplications()"),
            body.index('try move(appStage + "/swiftGuard.app", app)'),
        )
        self.assertIn("proc_listallpids", source)
        self.assertIn("proc_pidpath", source)
        self.assertIn("resolvingSymlinksInPath", source)
        self.assertIn("kill(pid, SIGTERM)", source)
        self.assertIn("swiftGuard did not close", source)
        self.assertLess(
            body.index('"/daemon.plist", daemon'),
            body.index('"/production-trust.json", base'),
        )
        self.assertIn('"/production-install.lock"', source)
        self.assertIn("LOCK_EX | LOCK_NB", source)
        self.assertIn("O_NOFOLLOW", source)
        self.assertIn("acl_get_fd_np", source)
        self.assertIn("enrollment-pending-", source)
        self.assertIn("No rollback is claimed", source)
        self.assertNotIn("removeItem", source)
        self.assertNotIn("SUDO_USER", source)
        self.assertIn("service state is unconfirmed", source)
        self.assertNotIn("try? run", source)
        self.assertIn("try removeStage(stage)", source)
        trust = source.split(
            'try writeNew(appStage + "/production-trust.json", json([', 1
        )[1].split("]), mode: 0o644)", 1)[0]
        self.assertIn('"version": 2', trust)
        self.assertIn('"service_uid": uid', trust)
        self.assertIn(
            '"AssociatedBundleIdentifiers": ["dev.lennolium.swiftguard"]',
            source,
        )

    def test_native_security_records_do_not_force_cast(self) -> None:
        """
        Keep malformed native records on explicit error paths.

        :return: None.
        :rtype: None
        """

        for name in (
            "deployment/pkg/Install.swift",
            "deployment/Maintenance.swift",
        ):
            with self.subTest(source=name):
                source = (PROJECT_ROOT / name).read_text(encoding="utf-8")
                self.assertNotIn("as!", source)

    @unittest.skipUnless(
        sys.platform == "darwin" and os.geteuid() != 0,
        "Native parser fixtures require a non-root macOS developer machine",
    )
    def test_native_app_stop_targets_only_selected_processes(self) -> None:
        """
        Send SIGTERM only to an owned inert child selected by app path.

        :return: None.
        :rtype: None
        """

        prefix = (
            (PROJECT_ROOT / "deployment/pkg/Install.swift")
            .read_text()
            .split("\ndo {\n    let arguments =", 1)[0]
        )
        fixture = r"""
let fixtureRoot = URL(fileURLWithPath: CommandLine.arguments[1])
let selectedBinary = fixtureRoot.appendingPathComponent("selected-sleep")
let unrelatedBinary = fixtureRoot.appendingPathComponent("unrelated-sleep")
let childBinary = fixtureRoot.appendingPathComponent("fixture-child")
try fm.copyItem(at: childBinary, to: selectedBinary)
try fm.copyItem(at: childBinary, to: unrelatedBinary)
let selected = Process()
let unrelated = Process()
let children = [(selected, selectedBinary), (unrelated, unrelatedBinary)]
for (process, binary) in children {
    process.executableURL = binary
    process.arguments = ["30"]
    try process.run()
}
defer {
    for process in [selected, unrelated] where process.isRunning {
        process.terminate()
        process.waitUntilExit()
    }
}
let paths: Set<String> = [selectedBinary.path]
let ready = Date().addingTimeInterval(5)
while try runningApplicationPIDs(paths).isEmpty {
    try require(Date() < ready, "Fixture child did not start")
    RunLoop.current.run(until: Date().addingTimeInterval(0.01))
}
try stopRunningApplications(executablePaths: paths)
selected.waitUntilExit()
try require(!selected.isRunning, "Selected process was not stopped")
try require(unrelated.isRunning, "Unrelated process was stopped")
try stopRunningApplications(executablePaths: paths)
let legacy = fixtureRoot.appendingPathComponent("legacy.app")
let legacyMacOS = legacy.appendingPathComponent("Contents/MacOS")
try fm.createDirectory(at: legacyMacOS, withIntermediateDirectories: true)
try fm.createSymbolicLink(at: legacyMacOS.appendingPathComponent("swiftGuard"),
                          withDestinationURL: unrelatedBinary)
var rejected = false
do {
    try requireLegacyApplicationStopped(legacy.path)
} catch {
    rejected = true
}
try require(rejected, "Untrusted legacy process must block installation")
try require(unrelated.isRunning,
            "Untrusted legacy path must not signal its target")
print("Exact-path stop and unrelated-process preservation verified.")
"""
        child_source = self.root / "fixture-child.c"
        child_source.write_text(
            "#include <unistd.h>\nint main(void) { sleep(30); return 0; }\n"
        )
        build_pkg._run(
            [
                "/usr/bin/xcrun",
                "clang",
                str(child_source),
                "-o",
                str(self.root / "fixture-child"),
            ],
            self.root,
        )
        source = self.root / "stop-fixture.swift"
        source.write_text(prefix + "\n" + fixture)
        driver = self.root / "stop-fixture"
        build_pkg._run(
            ["/usr/bin/xcrun", "swiftc", str(source), "-o", str(driver)],
            self.root,
        )
        result = subprocess.run(
            [str(driver), str(self.root)],
            capture_output=True,
            text=True,
            timeout=40,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("preservation verified", result.stdout)

    @unittest.skipUnless(
        sys.platform == "darwin" and os.geteuid() != 0,
        "Native parser fixtures require a non-root macOS developer machine",
    )
    def test_native_plan_and_manifest_fixtures(self) -> None:
        """
        Run native validation without installing.

        :return: None.
        :rtype: None
        """

        source = self.root / "Install.swift"
        approved = hashlib.sha256(
            (self.release / "production-manifest.json").read_bytes()
        ).hexdigest()
        source.write_text(
            (PROJECT_ROOT / "deployment/pkg/Install.swift")
            .read_text()
            .replace("@MANIFEST_SHA256@", approved)
            .replace(
                "@PAYLOAD_PATH@",
                build_pkg.BASE + "/package-staging/" + "a" * 32,
            )
        )
        driver = self.root / "driver"
        build_pkg._run(
            [
                "/usr/bin/xcrun",
                "swiftc",
                "-O",
                str(source),
                "-o",
                str(driver),
            ],
            self.root,
        )
        build_pkg._run(
            [
                "/usr/bin/codesign",
                "--force",
                "--sign",
                "-",
                "--options",
                build_pkg.SIGN_OPTIONS,
                "--timestamp=none",
                str(driver),
            ],
            self.root,
        )
        plan = json.loads(build_pkg._run([str(driver), "--check"], self.root))
        self.assertEqual(plan["manifest_sha256"], approved)
        self.assertTrue(plan["trust_committed_last"])
        self.assertEqual(plan["trust_version"], 2)
        self.assertEqual(plan["service_uid_source"], "authorized-console-user")
        native_source = source.read_text()
        self.assertIn(
            'let helper = "/Library/PrivilegedHelperTools/swiftGuardhelper"',
            native_source,
        )
        self.assertIn(
            'try move(legacyHelper, helperStage + "/previous-helper")',
            native_source,
        )
        runtime = self.root / "runtime"
        runtime.mkdir(mode=0o755)
        lock = runtime / "service.lock"
        lock.write_bytes(b"")
        lock.chmod(0o600)

        def filesystem(operation: str, path: Path) -> None:
            """
            Exercise shared native filesystem code as the fixture owner.

            :param operation: Selected native filesystem check.
            :type operation: str
            :param path: Isolated user-owned fixture directory.
            :type path: pathlib.Path
            :return: None.
            :rtype: None
            """

            build_pkg._run(
                [str(driver), "--fixture-filesystem", operation, str(path)],
                self.root,
            )

        filesystem("runtime", runtime)
        lock.chmod(0o644)
        with self.assertRaises(subprocess.CalledProcessError):
            filesystem("runtime", runtime)
        lock.chmod(0o600)
        runtime.chmod(0o775)
        with self.assertRaises(subprocess.CalledProcessError):
            filesystem("runtime", runtime)
        runtime.chmod(0o755)
        filesystem("runtime", runtime)
        lock.unlink()
        lock.symlink_to(self.helper)
        with self.assertRaises(subprocess.CalledProcessError):
            filesystem("runtime", runtime)
        stage = self.root / "stage"
        stage.mkdir(mode=0o700)
        filesystem("stage", stage)
        stage.chmod(0o755)
        with self.assertRaises(subprocess.CalledProcessError):
            filesystem("stage", stage)
        stage.chmod(0o700)
        for generation in range(3):
            previous = stage / f"previous-{generation}.app"
            previous.mkdir()
            binary = previous / "binary"
            binary.write_bytes(b"old approved artifact")
            binary.chmod(0o444)
            filesystem("cleanup", stage)
            self.assertEqual(list(stage.iterdir()), [])
        unrelated = self.root / "unrelated"
        unrelated.mkdir()
        marker = unrelated / "preserve"
        marker.write_bytes(b"must remain")
        (stage / "linked-directory").symlink_to(unrelated)
        with self.assertRaises(subprocess.CalledProcessError):
            filesystem("cleanup", stage)
        self.assertEqual(marker.read_bytes(), b"must remain")
        (stage / "linked-directory").unlink()
        os.link(marker, stage / "hardlink")
        with self.assertRaises(subprocess.CalledProcessError):
            filesystem("cleanup", stage)
        self.assertTrue(marker.exists())
        applications = self.root / "Applications"
        applications.mkdir()
        (applications / "stage").mkdir(mode=0o700)
        old = applications / "swiftGuard.app"
        old.mkdir()
        (old / "old-binary").write_bytes(b"old app, never executed")
        (old / "outside-link").symlink_to(unrelated)
        os.link(marker, old / "outside-hardlink")
        filesystem("replace-app", applications)
        self.assertTrue(old.is_symlink())
        self.assertEqual(os.readlink(old), "/fixture/swiftGuard.app")
        self.assertEqual(marker.read_bytes(), b"must remain")
        self.assertEqual(list((applications / "stage").iterdir()), [])
        filesystem("replace-app", applications)
        old.unlink()
        old.symlink_to(unrelated)
        with self.assertRaises(subprocess.CalledProcessError):
            filesystem("replace-app", applications)
        self.assertEqual(marker.read_bytes(), b"must remain")
        old.unlink()
        old.write_bytes(b"not an app directory")
        with self.assertRaises(subprocess.CalledProcessError):
            filesystem("replace-app", applications)
        self.assertEqual(old.read_bytes(), b"not an app directory")
        manifest_path = self.release / "production-manifest.json"
        build_pkg._run(
            [str(driver), "--fixture-native", str(manifest_path)], self.root
        )
        for invalid in (
            '{"version":1,"version":1}',
            json.dumps({**self.manifest, "version": True}),
            json.dumps({**self.manifest, "app_bundle": "/Applications/evil"}),
            json.dumps({**self.manifest, "helper_cdhash": "f" * 39}),
            json.dumps({**self.manifest, "app_cdhash": None}),
            json.dumps({**self.manifest, "app_cdhash": ["a" * 40]}),
            json.dumps({**self.manifest, "helper_cdhash": 1}),
            json.dumps({**self.manifest, "helper_cdhash": {"pin": "b" * 40}}),
            '{"invalid\\u": 1}',
            json.dumps(self.manifest)[:-1] + ', "\\u0076ersion": 1}',
        ):
            manifest_path.write_text(invalid)
            result = subprocess.run(
                [str(driver), "--fixture-native", str(manifest_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
