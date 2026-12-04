#!/usr/bin/env python3

"""
scripts/test_build_maintenance.py: Compile native cleanup fixtures.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import build_production
from scripts.release_metadata import read_metadata
from tests import PROJECT_ROOT


class MaintenanceSourceTests(unittest.TestCase):
    """
    Preserve the privileged maintenance ordering and lock ownership.
    """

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
            result = subprocess.run(
                ["/usr/bin/otool", "-l", str(tool)],
                check=True,
                capture_output=True,
                text=True,
            )
            sections = re.findall(
                r"sectname __info_plist\s+segname __TEXT\s+"
                r"addr 0x[0-9a-fA-F]+\s+size (0x[0-9a-fA-F]+)\s+"
                r"offset ([0-9]+)",
                result.stdout,
            )
            self.assertEqual(len(sections), 1)
            size, offset = sections[0]
            with tool.open("rb") as stream:
                stream.seek(int(offset))
                info = plistlib.loads(stream.read(int(size, 16)))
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
