#!/usr/bin/env python3

"""
scripts/test_build_launcher.py: Verify isolated build environment setup.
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
import tempfile
import unittest
from pathlib import Path

from tests import PROJECT_ROOT

BASE_PYTHON = """#!/bin/sh
set -eu
printf 'base %s\\n' "$*" >> "$FIXTURE_LOG"
/bin/mkdir -p "$3/bin"
/bin/cp "$FIXTURE_PYTHON" "$3/bin/python"
/bin/chmod +x "$3/bin/python"
"""

VENV_PYTHON = """#!/bin/sh
set -eu
printf 'venv %s\\n' "$*" >> "$FIXTURE_LOG"
if [ "${FAIL_PIP:-0}" = 1 ] && [ "$1" = "-m" ]; then exit 7; fi
"""


class BuildLauncherTests(unittest.TestCase):
    """
    Exercise launcher setup without installing packages or building.
    """

    def setUp(self) -> None:
        """
        Prepare a temporary project and inert Python executables.

        :return: None.
        :rtype: None
        """

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.app = self.root / "src/swiftguard"
        self.app.mkdir(parents=True)
        shutil.copyfile(
            PROJECT_ROOT.parents[1] / "build.command",
            self.root / "build.command",
        )
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "dirname").symlink_to("/usr/bin/dirname")
        self.base = self.bin / "python3.15"
        self.base.write_text(BASE_PYTHON)
        self.base.chmod(0o700)
        self.venv_python = self.root / "fixture-python"
        self.venv_python.write_text(VENV_PYTHON)
        self.venv_python.chmod(0o700)
        self.log = self.root / "commands.log"

    def launch(
        self,
        *,
        fail_pip: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        """
        Run the copied launcher with an inert command path.

        :param fail_pip: Simulate an installation failure.
        :type fail_pip: bool
        :return: Captured launcher result.
        :rtype: subprocess.CompletedProcess[str]
        """

        return subprocess.run(
            [
                "/bin/sh",
                str(self.root / "build.command"),
                "--arm",
                "--no-format",
            ],
            cwd=self.root,
            env={
                **os.environ,
                "PATH": str(self.bin),
                "FIXTURE_LOG": str(self.log),
                "FIXTURE_PYTHON": str(self.venv_python),
                "FAIL_PIP": "1" if fail_pip else "0",
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def test_missing_environment_is_created_and_populated(self) -> None:
        """
        Install dependencies before forwarding the build arguments.

        :return: None.
        :rtype: None
        """

        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.log.read_text().splitlines(),
            [
                "base -m venv .venv-python315",
                "venv -m pip install -r requirements-build.txt",
                "venv -B -u -m scripts.build_production --arm --no-format",
            ],
        )

    def test_existing_environment_is_not_modified(self) -> None:
        """
        Reuse an existing interpreter without installing dependencies.

        :return: None.
        :rtype: None
        """

        target = self.app / ".venv-python315/bin"
        target.mkdir(parents=True)
        shutil.copyfile(self.venv_python, target / "python")
        (target / "python").chmod(0o700)
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.log.read_text().splitlines(),
            ["venv -B -u -m scripts.build_production --arm --no-format"],
        )

    def test_failures_stop_without_overwriting(self) -> None:
        """
        Reject missing Python, incomplete environments and pip failures.

        :return: None.
        :rtype: None
        """

        self.base.unlink()
        result = self.launch()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Python 3.15 is required", result.stderr)
        incomplete = self.app / ".venv-python315"
        incomplete.mkdir()
        (incomplete / "keep").touch()
        result = self.launch()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Incomplete build environment", result.stderr)
        self.assertTrue((incomplete / "keep").exists())
        (incomplete / "keep").unlink()
        incomplete.rmdir()
        self.base.write_text(BASE_PYTHON)
        self.base.chmod(0o700)
        result = self.launch(fail_pip=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("installation failed", result.stderr)
        self.assertNotIn("scripts.build_production", self.log.read_text())
