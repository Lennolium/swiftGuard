#!/usr/bin/env python3

"""
scripts/test_run_development.py: Isolate development starter interrupts.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-29"
__status__ = "Development"

# Imports.
import os
import signal
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from scripts.run_development import run_child
from tests import PROJECT_ROOT


class DevelopmentStarterTests(unittest.TestCase):
    """
    Verify interrupt cleanup without launching monitoring or a bundle.
    """

    def test_exit_status_and_signal_handler_restoration(self) -> None:
        """
        Restore signal handlers on normal exit and spawn failure.

        :return: None.
        :rtype: None
        """

        previous = signal.getsignal(signal.SIGINT)
        command = ["fixture-app"]
        with patch(
            "scripts.run_development.subprocess.run",
            return_value=Mock(returncode=7),
        ) as run:
            self.assertEqual(run_child(command, PROJECT_ROOT, {}), 7)
            run.assert_called_once_with(
                command, cwd=PROJECT_ROOT, env={}, check=False
            )
        self.assertEqual(signal.getsignal(signal.SIGINT), previous)
        with (
            patch(
                "scripts.run_development.subprocess.run",
                side_effect=FileNotFoundError("fixture"),
            ),
            self.assertRaises(FileNotFoundError),
        ):
            run_child(command, PROJECT_ROOT, {})
        self.assertEqual(signal.getsignal(signal.SIGINT), previous)

    def test_real_interrupt_waits_for_child_cleanup_without_traceback(
        self,
    ) -> None:
        """
        Interrupt isolated processes and confirm cleanup completes.

        :return: None.
        :rtype: None
        """

        child = (
            "import os, signal;"
            "signal.signal(signal.SIGINT, lambda *_: None);"
            "os.kill(os.getppid(), signal.SIGINT);"
            "os.kill(os.getpid(), signal.SIGINT);"
            "print('child cleanup completed', flush=True)"
        )
        starter = (
            "import os, sys;"
            "from pathlib import Path;"
            "from scripts.run_development import run_child;"
            f"sys.exit(run_child([sys.executable, '-c', {child!r}],"
            "Path.cwd(), dict(os.environ)))"
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", starter],
            cwd=PROJECT_ROOT,
            env=dict(os.environ),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "child cleanup completed")
        self.assertEqual(result.stderr, "")
