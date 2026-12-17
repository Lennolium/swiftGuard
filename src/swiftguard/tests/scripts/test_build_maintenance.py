#!/usr/bin/env python3

"""
scripts/test_build_maintenance.py: Compile native cleanup fixtures.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from scripts import build_production
from scripts.release_metadata import read_metadata
from tests import PROJECT_ROOT


class MaintenanceSourceTests(unittest.TestCase):
    """
    Preserve the privileged maintenance ordering and lock ownership.
    """

    def test_user_data_removal_requires_opt_in_and_keychain_success(
        self,
    ) -> None:
        """
        Keep personal files without consent or after a keychain error.

        :return: None.
        :rtype: None
        """

        source = (PROJECT_ROOT / "deployment/Maintenance.swift").read_text()
        clean = source.split("func cleanUser(", 1)[1].split("\nfunc ", 1)[0]
        self.assertLess(
            clean.index("if !removeData { return }"),
            clean.index("try removeUserData("),
        )
        data = source.split("func removeUserData(", 1)[1].split("\nfunc ", 1)[
            0
        ]
        self.assertLess(
            data.index("Cannot remove helper signing key"),
            data.index("try removeUserDataFiles("),
        )
        self.assertIn("status == errSecInvalidOwnerEdit", data)
        self.assertIn("deleteClassicPassword(service)", data)
        self.assertIn("deleteClassicKey(keyQuery)", data)
        self.assertIn('clearPreferences("dev.lennolium.swiftguard"', data)

    def test_missing_login_service_probe_remains_distinct_from_failures(
        self,
    ) -> None:
        """
        Suppress probe stderr while reporting unexpected exit statuses.

        :return: None.
        :rtype: None
        """

        source = (PROJECT_ROOT / "deployment/Maintenance.swift").read_text()
        clean = source.split("func cleanUser(", 1)[1].split("\nfunc ", 1)[0]
        self.assertIn("checked: false, quietStderr: true", clean)
        self.assertIn("status == 0 || status == 113", clean)
        self.assertIn("Cannot determine login service state", clean)
        self.assertIn(r"(exit \(status))", clean)
        self.assertIn('["bootout", "gui/\\(uid)/" + login]', clean)
        shared = (PROJECT_ROOT / "deployment/pkg/Install.swift").read_text()
        self.assertIn("quietStderr: Bool = false", shared)
        self.assertIn(
            "if quietStderr { process.standardError = FileHandle.nullDevice }",
            shared,
        )

    def test_authorization_and_service_lock_cover_mutating_phases(
        self,
    ) -> None:
        """
        Keep root and identity checks ahead of every service change.

        :return: None.
        :rtype: None
        """

        source = (PROJECT_ROOT / "deployment/Maintenance.swift").read_text()
        body = source.split("func maintain(", 1)[1].split("\nfunc ", 1)[0]
        ordered = (
            "geteuid() == 0",
            "try requireMaintenanceOperation(operation)",
            "try validateMaintenanceIdentity()",
            "production-install.lock",
            "LOCK_EX | LOCK_NB",
            'if operation == "--uninstall"',
            "try check(daemon)",
            '["print", "system/" + label]',
            '["kickstart", "system/" + label]',
            '["bootout", "system/" + label]',
            "defer { if serviceLock >= 0 { close(serviceLock) } }",
            "try waitForMaintenanceService(&serviceLock)",
            "try consoleUID() == uid",
            "try applyStoppedMaintenance(",
        )
        positions = [body.index(marker) for marker in ordered]
        self.assertEqual(positions, sorted(positions))
        stopped = source.split("func applyStoppedMaintenance(", 1)[1].split(
            "\nfunc ", 1
        )[0]
        self.assertLess(
            stopped.index("stopped == 113"), stopped.index('"--restart"')
        )
        self.assertLess(
            stopped.index("close(serviceLock); serviceLock = -1"),
            stopped.index('["enable", "system/" + label]'),
        )
        self.assertLess(
            stopped.index('["print", "system/" + label]'),
            stopped.index("try uninstallArtifacts("),
        )


@unittest.skipUnless(
    sys.platform == "darwin" and os.getuid() >= 501,
    "Native macOS tests must never run as root",
)
class NativeMaintenanceTests(unittest.TestCase):
    """
    Run only inert checks and nonprivileged cleanup fixtures.
    """

    @classmethod
    def setUpClass(cls) -> None:
        """
        Compile shared production safety helpers into a temporary tool.

        :return: None.
        :rtype: None
        """

        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)
        bundle = cls.root / "Inert.app"
        build_production.build_maintenance(bundle, cls.root)
        cls.tool = bundle / "Contents/Resources/swiftguard-maintenance"

    @classmethod
    def tearDownClass(cls) -> None:
        """
        Delete only isolated compiler output and fixture files.

        :return: None.
        :rtype: None
        """

        cls.temporary.cleanup()

    def test_native_capability_check_does_not_authorize_or_install(
        self,
    ) -> None:
        """
        Check actual native output without invoking live maintenance.

        :return: None.
        :rtype: None
        """

        result = subprocess.run(
            [str(self.tool), "--check"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        self.assertIn("fixed paths; administrator approval", result.stdout)
        self.assertIn("start, stop, restart, uninstall", result.stdout)

    def test_quiet_launchctl_probe_retains_real_exit_status(self) -> None:
        """
        Check a nonexistent fixture service without changing launchd.

        :return: None.
        :rtype: None
        """

        source = (PROJECT_ROOT / "deployment/pkg/Install.swift").read_text()
        run = source.split("@discardableResult\nfunc run(", 1)[1].split(
            "\nfunc verifyTree(", 1
        )[0]
        fixture = (
            "import Foundation\nimport Darwin\n"
            "struct Failure: Error { init(_ message: String) {} }\n"
            "func require(_ condition: Bool, _ message: String) throws { "
            "if !condition { throw Failure(message) } }\n"
            "@discardableResult\nfunc run("
            + run
            + '\nlet status = try run("/bin/launchctl", '
            '["print", "gui/\\(getuid())/'
            'dev.lennolium.swiftguard.fixture-missing"], '
            "checked: false, quietStderr: true)\n"
            "print(status)\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            swift = path / "probe.swift"
            binary = path / "probe"
            swift.write_text(fixture, encoding="utf-8")
            subprocess.run(
                ["/usr/bin/xcrun", "swiftc", str(swift), "-o", str(binary)],
                check=True,
                capture_output=True,
                timeout=60,
            )
            expected = subprocess.run(
                [
                    "/bin/launchctl",
                    "print",
                    (
                        f"gui/{os.getuid()}/"
                        "dev.lennolium.swiftguard.fixture-missing"
                    ),
                ],
                check=False,
                capture_output=True,
                timeout=10,
            )
            actual = subprocess.run(
                [str(binary)],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(actual.returncode, 0)
            self.assertEqual(int(actual.stdout), expected.returncode)
            self.assertNotEqual(expected.returncode, 0)
            self.assertEqual(actual.stderr, "")

    def test_classic_password_fallback_uses_only_the_fixture_keychain(
        self,
    ) -> None:
        """
        Delete exact matches in an isolated keychain, preserving others.

        :return: None.
        :rtype: None
        """

        source = (PROJECT_ROOT / "deployment/Maintenance.swift").read_text()
        function = source.split("func deleteClassicPassword(", 1)[1].split(
            "\nfunc ", 1
        )[0]
        fixture = (
            "import Foundation\nimport Security\n"
            "func deleteClassicPassword("
            + function
            + """
let path = CommandLine.arguments[1]
var keychain: SecKeychain?
let created = SecKeychainCreate(path, 7, "fixture", false, nil, &keychain)
guard created == errSecSuccess, let keychain else { exit(1) }
defer { SecKeychainDelete(keychain) }
let account = "swiftguard@lennolium.dev"
let other = "other@example.invalid"
let service = "swiftGuard-fixture-only"
guard SecKeychainAddGenericPassword(keychain, UInt32(service.utf8.count),
    service, UInt32(account.utf8.count), account, 1, "x", nil)
    == errSecSuccess,
    SecKeychainAddGenericPassword(keychain, UInt32(service.utf8.count),
    service, UInt32(other.utf8.count), other, 1, "y", nil) == errSecSuccess
    else { exit(2) }
guard deleteClassicPassword(service, keychains: keychain) == errSecSuccess
    else { exit(3) }
guard deleteClassicPassword(service, keychains: keychain)
    == errSecInvalidOwnerEdit
    else { exit(4) }
var item: SecKeychainItem?
guard SecKeychainFindGenericPassword(keychain, UInt32(service.utf8.count),
    service, UInt32(other.utf8.count), other, nil, nil, &item) == errSecSuccess
    else { exit(5) }
"""
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            swift = path / "keychain_fixture.swift"
            binary = path / "keychain_fixture"
            swift.write_text(fixture, encoding="utf-8")
            subprocess.run(
                ["/usr/bin/xcrun", "swiftc", str(swift), "-o", str(binary)],
                check=True,
                capture_output=True,
                timeout=60,
            )
            subprocess.run(
                [str(binary), str(path / "fixture.keychain")],
                check=True,
                capture_output=True,
                timeout=30,
            )

    def test_user_data_cleanup_removes_exact_fixture_paths(self) -> None:
        """
        Remove app data and preferences, but not neighboring data.

        :return: None.
        :rtype: None
        """

        source = (PROJECT_ROOT / "deployment/Maintenance.swift").read_text()
        remove_exact = source.split("func removeExact(", 1)[1].split(
            "\nfunc ", 1
        )[0]
        remove_files = source.split("func removeUserDataFiles(", 1)[1].split(
            "\nfunc ", 1
        )[0]
        shared = (PROJECT_ROOT / "deployment/pkg/Install.swift").read_text()
        contents = shared.split("func removeUntrustedContents(", 1)[1].split(
            "\nfunc ", 1
        )[0]
        fixture = (
            "import Foundation\nimport Darwin\n"
            "struct Failure: Error { init(_ message: String) {} }\n"
            "func require(_ condition: Bool, _ message: String) throws { "
            "if !condition { throw Failure(message) } }\n"
            "func removeUntrustedContents("
            + contents
            + "\nfunc removeExact("
            + remove_exact
            + "\nfunc removeUserDataFiles("
            + remove_files
            + "\ntry removeUserDataFiles(home: CommandLine.arguments[1], "
            "uid: getuid())\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            home = path / "home"
            library = home / "Library"
            for folder in ("Application Support", "Logs", "Caches"):
                target = library / folder / "dev.lennolium.swiftguard"
                target.mkdir(parents=True)
                (target / "fixture").write_text("data")
                (target.parent / "neighbor").write_text("keep")
            preferences = library / "Preferences"
            preferences.mkdir()
            (preferences / "dev.lennolium.swiftguard.plist").write_text("data")
            (preferences / "neighbor.plist").write_text("keep")
            swift = path / "cleanup_fixture.swift"
            binary = path / "cleanup_fixture"
            swift.write_text(fixture, encoding="utf-8")
            subprocess.run(
                ["/usr/bin/xcrun", "swiftc", str(swift), "-o", str(binary)],
                check=True,
                capture_output=True,
                timeout=60,
            )
            subprocess.run([str(binary), str(home)], check=True, timeout=30)
            for folder in ("Application Support", "Logs", "Caches"):
                parent = library / folder
                self.assertFalse(
                    (parent / "dev.lennolium.swiftguard").exists()
                )
                self.assertEqual((parent / "neighbor").read_text(), "keep")
            self.assertFalse(
                (preferences / "dev.lennolium.swiftguard.plist").exists()
            )
            self.assertEqual(
                (preferences / "neighbor.plist").read_text(), "keep"
            )

    def test_preferences_cleanup_clears_only_the_selected_domain(self) -> None:
        """
        Clear cached preferences without altering a neighboring domain.

        :return: None.
        :rtype: None
        """

        source = (PROJECT_ROOT / "deployment/Maintenance.swift").read_text()
        clear = source.split("func clearPreferences(", 1)[1].split(
            "\nfunc ", 1
        )[0]
        remove_exact = source.split("func removeExact(", 1)[1].split(
            "\nfunc ", 1
        )[0]
        shared = (PROJECT_ROOT / "deployment/pkg/Install.swift").read_text()
        contents = shared.split("func removeUntrustedContents(", 1)[1].split(
            "\nfunc ", 1
        )[0]
        fixture = (
            "import Foundation\nimport Darwin\n"
            "struct Failure: Error { init(_ message: String) {} }\n"
            "func require(_ condition: Bool, _ message: String) throws { "
            "if !condition { throw Failure(message) } }\n"
            "func removeUntrustedContents("
            + contents
            + "\nfunc removeExact("
            + remove_exact
            + "\n"
            "func clearPreferences("
            + clear
            + """
let domain = CommandLine.arguments[2] as CFString
let key = "fixture" as CFString
let user = kCFPreferencesCurrentUser
let host = kCFPreferencesAnyHost
switch CommandLine.arguments[1] {
case "write":
    CFPreferencesSetValue(key, "value" as CFString, domain, user, host)
    try require(CFPreferencesSynchronize(domain, user, host), "write")
case "clear":
    try clearPreferences(domain)
    try removeExact(NSHomeDirectory() + "/Library/Preferences/"
        + CommandLine.arguments[2] + ".plist", owner: getuid())
case "present":
    try require(CFPreferencesSynchronize(domain, user, host), "read")
    try require(CFPreferencesCopyValue(key, domain, user, host) != nil,
                "missing")
case "absent":
    try require(CFPreferencesSynchronize(domain, user, host), "read")
    try require(CFPreferencesCopyValue(key, domain, user, host) == nil,
                "present")
default:
    exit(2)
}
"""
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            swift = path / "preferences_fixture.swift"
            binary = path / "preferences_fixture"
            swift.write_text(fixture, encoding="utf-8")
            subprocess.run(
                ["/usr/bin/xcrun", "swiftc", str(swift), "-o", str(binary)],
                check=True,
                capture_output=True,
                timeout=60,
            )
            token = uuid.uuid4().hex
            domain = f"dev.lennolium.swiftguard.test-{token}"
            neighbor = f"dev.lennolium.swiftguard.test-neighbor-{token}"

            def invoke(
                action: str,
                target: str,
            ) -> None:
                """
                Run the isolated preferences fixture operation.

                :param action: Fixture operation.
                :type action: str
                :param target: Fixture preferences domain.
                :type target: str
                :return: None.
                :rtype: None
                """

                subprocess.run(
                    [str(binary), action, target],
                    check=True,
                    capture_output=True,
                    timeout=30,
                )

            try:
                invoke("write", domain)
                invoke("write", neighbor)
                invoke("clear", domain)
                invoke("absent", domain)
                time.sleep(1)
                self.assertFalse(
                    (
                        Path.home()
                        / "Library"
                        / "Preferences"
                        / f"{domain}.plist"
                    ).exists()
                )
                invoke("present", neighbor)
                invoke("clear", domain)
            finally:
                invoke("clear", domain)
                invoke("clear", neighbor)
                time.sleep(5)
                for target in (domain, neighbor):
                    (
                        Path.home()
                        / "Library"
                        / "Preferences"
                        / f"{target}.plist"
                    ).unlink(missing_ok=True)

    def test_items_created_by_another_signed_binary(self) -> None:
        """
        Exercise cross-binary deletion in a temporary classic keychain.

        :return: None.
        :rtype: None
        """

        source = (PROJECT_ROOT / "deployment/Maintenance.swift").read_text()
        function = source.split("func deleteClassicPassword(", 1)[1].split(
            "\nfunc ", 1
        )[0]
        key_function = source.split("func deleteClassicKey(", 1)[1].split(
            "\nfunc ", 1
        )[0]
        fixture = (
            "import Foundation\nimport Security\n"
            "func deleteClassicPassword("
            + function
            + "\nfunc deleteClassicKey("
            + key_function
            + """
let path = CommandLine.arguments[2]
let service = "swiftGuard-fixture-owner"
let account = "swiftguard@lennolium.dev"
let password = "fixture"
var keychain: SecKeychain?
SecKeychainSetUserInteractionAllowed(false)
if CommandLine.arguments[1] == "create" {
    guard SecKeychainCreate(path, 7, password, false, nil, &keychain)
        == errSecSuccess, let keychain else { exit(1) }
    let status = SecItemAdd([
        kSecClass: kSecClassGenericPassword,
        kSecAttrService: service, kSecAttrAccount: account,
        kSecValueData: Data("x".utf8), kSecUseKeychain: keychain
    ] as CFDictionary, nil)
    guard status == errSecSuccess else { print(status); exit(2) }
    var error: Unmanaged<CFError>?
    guard let key = SecKeyCreateRandomKey([
        kSecAttrKeyType: kSecAttrKeyTypeECSECPrimeRandom,
        kSecAttrKeySizeInBits: 256
    ] as CFDictionary, &error) else { exit(8) }
    let keyStatus = SecItemAdd([
        kSecValueRef: key, kSecUseKeychain: keychain,
        kSecAttrApplicationTag: Data("fixture-signing-key".utf8)
    ] as CFDictionary, nil)
    guard keyStatus == errSecSuccess else { print(keyStatus); exit(9) }
    guard let otherKey = SecKeyCreateRandomKey([
        kSecAttrKeyType: kSecAttrKeyTypeECSECPrimeRandom,
        kSecAttrKeySizeInBits: 256
    ] as CFDictionary, &error) else { exit(13) }
    let otherStatus = SecItemAdd([
        kSecValueRef: otherKey, kSecUseKeychain: keychain,
        kSecAttrApplicationTag: Data("fixture-signing-key-two".utf8)
    ] as CFDictionary, nil)
    guard otherStatus == errSecSuccess else { print(otherStatus); exit(14) }
} else {
    guard SecKeychainOpen(path, &keychain) == errSecSuccess,
          let keychain else { exit(3) }
    guard SecKeychainUnlock(keychain, 7, password, true) == errSecSuccess
        else { exit(4) }
    if CommandLine.arguments[1] == "delete" {
        let status = SecItemDelete([
            kSecClass: kSecClassGenericPassword,
            kSecAttrService: service, kSecAttrAccount: account,
            kSecMatchSearchList: [keychain]
        ] as CFDictionary)
        if status == errSecInvalidOwnerEdit {
            let retry = deleteClassicPassword(service, keychains: keychain)
            guard retry == errSecSuccess else { exit(5) }
        } else if status != errSecSuccess { exit(6) }
        let query: [CFString: Any] = [
            kSecClass: kSecClassKey,
            kSecAttrApplicationTag: Data("fixture-signing-key".utf8),
            kSecAttrKeyType: kSecAttrKeyTypeECSECPrimeRandom,
            kSecAttrKeyClass: kSecAttrKeyClassPrivate,
            kSecMatchSearchList: [keychain]
        ]
        let keyStatus = SecItemDelete(query as CFDictionary)
        if keyStatus == errSecInvalidOwnerEdit {
            let retry = deleteClassicKey(query)
            guard retry == errSecSuccess else { exit(10) }
        } else if keyStatus != errSecSuccess { exit(11) }
        var verify = query
        verify[kSecReturnRef] = true
        var remaining: CFTypeRef?
        guard SecItemCopyMatching(verify as CFDictionary, &remaining)
            == errSecItemNotFound else { exit(12) }
        var otherQuery = query
        otherQuery[kSecAttrApplicationTag] =
            Data("fixture-signing-key-two".utf8)
        var otherVerify = otherQuery
        otherVerify[kSecReturnRef] = true
        guard SecItemCopyMatching(otherVerify as CFDictionary, &remaining)
            == errSecSuccess else { exit(17) }
        let otherStatus = deleteClassicKey(otherQuery)
        guard otherStatus == errSecSuccess else { exit(15) }
        otherQuery[kSecReturnRef] = true
        guard SecItemCopyMatching(otherQuery as CFDictionary, &remaining)
            == errSecItemNotFound else { exit(16) }
    } else {
        guard SecKeychainDelete(keychain) == errSecSuccess else { exit(7) }
    }
}
"""
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            swift = path / "owner_fixture.swift"
            creator = path / "creator"
            remover = path / "remover"
            keychain = path / "fixture.keychain"
            swift.write_text(fixture, encoding="utf-8")
            subprocess.run(
                ["/usr/bin/xcrun", "swiftc", str(swift), "-o", str(creator)],
                check=True,
                capture_output=True,
                timeout=60,
            )
            shutil.copy2(creator, remover)
            for binary in (creator, remover):
                subprocess.run(
                    [
                        "/usr/bin/codesign",
                        "--force",
                        "--sign",
                        "-",
                        str(binary),
                    ],
                    check=True,
                    capture_output=True,
                    timeout=30,
                )
            subprocess.run(
                [str(creator), "create", str(keychain)],
                check=True,
                capture_output=True,
                timeout=30,
            )
            try:
                subprocess.run(
                    [str(remover), "delete", str(keychain)],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
            finally:
                subprocess.run(
                    [str(creator), "cleanup", str(keychain)],
                    check=True,
                    capture_output=True,
                    timeout=30,
                )

    def test_embedded_metadata_survives_signing(self) -> None:
        """
        Inspect the actual signed Mach-O without running maintenance.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            tool = Path(directory) / "swiftguard-maintenance"
            shutil.copy2(self.tool, tool)
            subprocess.run(
                ["/usr/bin/codesign", "--force", "--sign", "-", str(tool)],
                check=True,
                capture_output=True,
            )
            subprocess.run(
                ["/usr/bin/codesign", "--verify", "--strict", str(tool)],
                check=True,
                capture_output=True,
            )
            info = build_production.embedded_info(tool)
            metadata = read_metadata(PROJECT_ROOT)
            self.assertEqual(
                info,
                {
                    "CFBundleIdentifier": (
                        "dev.lennolium.swiftguard.maintenance"
                    ),
                    "CFBundleName": "swiftguard-maintenance",
                    "CFBundleDisplayName": "swiftguard-maintenance",
                    "CFBundleExecutable": "swiftguard-maintenance",
                    "CFBundleInfoDictionaryVersion": "6.0",
                    "LSMinimumSystemVersion": "14.0",
                    "CFBundleShortVersionString": metadata.version,
                    "CFBundleVersion": metadata.build,
                    "NSHumanReadableCopyright": (
                        "Copyright (c) Lennart Haack. "
                        "Licensed under the GNU General Public License v3.0 "
                        "(GPLv3)."
                    ),
                },
            )

    def test_embedded_metadata_is_required(self) -> None:
        """
        Reject executables without exactly one embedded Info.plist.

        :return: None.
        :rtype: None
        """

        with self.assertRaisesRegex(RuntimeError, "No unique embedded"):
            build_production.embedded_info(Path("/usr/bin/true"))

    def test_cleanup_never_follows_links_outside_exact_target(self) -> None:
        """
        Remove only fixture contents, including links not destinations.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sentinel = root / "outside.txt"
            sentinel.write_text("must survive")
            target = root / "target"
            target.mkdir()
            nested = target / "nested"
            nested.mkdir()
            (nested / "data").write_text("fixture")
            (nested / "link").symlink_to(sentinel)
            (target / "loop").symlink_to(target, target_is_directory=True)
            subprocess.run(
                [str(self.tool), "--fixture-remove", str(target)],
                check=True,
                timeout=10,
            )
            self.assertFalse(target.exists())
            self.assertEqual(sentinel.read_text(), "must survive")
            target.symlink_to(sentinel)
            subprocess.run(
                [str(self.tool), "--fixture-remove", str(target)],
                check=True,
                timeout=10,
            )
            self.assertFalse(target.is_symlink())
            self.assertEqual(sentinel.read_text(), "must survive")

    def test_intel_compilation_uses_a_separate_native_target(self) -> None:
        """
        Verify the native tool follows the selected app architecture.

        :return: None.
        :rtype: None
        """

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(
                build_production.platform, "machine", return_value="x86_64"
            ),
            patch.object(build_production, "run") as run,
        ):
            root = Path(directory)
            build_production.build_maintenance(root / "Inert.app", root)
            arguments = run.call_args_list[0].args[0]
            self.assertIn("x86_64-apple-macosx14.0", arguments)
            self.assertEqual(run.call_args_list[-1].args[0][-1], "--check")
