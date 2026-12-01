#!/usr/bin/env python3

"""
development/test_launcher.py: Verify camera consent bundles.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.run_development import IDENTIFIER, build_bundle


class DevelopmentLauncherTests(unittest.TestCase):
    """
    Keep bundle metadata separate from production and the interpreter.
    """

    def test_bundle_uses_live_virtualenv_and_stable_camera_identity(
        self,
    ) -> None:
        """
        Build consent metadata without modifying sources or libraries.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            environment = root / "venv"
            (environment / "lib").mkdir(parents=True)
            config = environment / "pyvenv.cfg"
            config.write_text("home = /python\n", encoding="utf-8")
            executable = root / "original-python"
            executable.write_bytes(b"interpreter fixture")
            with patch("scripts.run_development.subprocess.run") as process:
                bundled = build_bundle(root, executable, environment)
                contents = bundled.parent.parent
                info = plistlib.loads((contents / "Info.plist").read_bytes())
                self.assertEqual(info["CFBundleIdentifier"], IDENTIFIER)
                self.assertTrue(info["NSCameraUsageDescription"])
                self.assertEqual(
                    (contents / "lib").resolve(),
                    (environment / "lib").resolve(),
                )
                self.assertEqual(
                    (contents / "pyvenv.cfg").read_bytes(), config.read_bytes()
                )
                self.assertEqual(bundled.read_bytes(), executable.read_bytes())
                self.assertIn("--sign", process.call_args.args[0])
                process.reset_mock()
                self.assertEqual(
                    build_bundle(root, executable, environment), bundled
                )
                self.assertIn("--verify", process.call_args.args[0])
            self.assertEqual(executable.read_bytes(), b"interpreter fixture")
            self.assertEqual(
                config.read_text(encoding="utf-8"), "home = /python\n"
            )

    def test_missing_virtualenv_blocks_bundle_construction(self) -> None:
        """
        Do not silently substitute unrelated installed dependencies.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(RuntimeError):
                build_bundle(root, root / "python", root / "missing")


if __name__ == "__main__":
    unittest.main()
