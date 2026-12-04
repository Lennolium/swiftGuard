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
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

# Imports.
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.run_development import build_bundle, run_child
from tests import PROJECT_ROOT


class DevelopmentStarterTests(unittest.TestCase):
    """
    Verify interrupt cleanup without launching monitoring or a bundle.
    """

    def test_bundle_signing_uses_fixed_tool_and_literal_arguments(
        self,
    ) -> None:
        """
        Capture signing and verification without running either tool.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "project;$(fixture)"
            prefix = Path(directory) / "environment"
            prefix.mkdir()
            (prefix / "lib").mkdir()
            (prefix / "pyvenv.cfg").write_text("fixture configuration")
            executable = prefix / "python"
            executable.write_bytes(b"inert interpreter fixture")
            with patch("scripts.run_development.subprocess.run") as run:
                target = build_bundle(root, executable, prefix)
                arguments = run.call_args.args[0]
                self.assertEqual(
                    arguments[:4],
                    ["/usr/bin/codesign", "--force", "--sign", "-"],
                )
                self.assertEqual(arguments[-1], str(target.parents[2]))
                self.assertEqual(run.call_args.kwargs, {"check": True})
                run.reset_mock()
                self.assertEqual(
                    build_bundle(root, executable, prefix), target
                )
                run.assert_called_once_with(
                    [
                        "/usr/bin/codesign",
                        "--verify",
                        str(target.parents[2]),
                    ],
                    check=True,
                )
                executable.write_bytes(b"changed interpreter fixture")
                run.reset_mock()
                run.side_effect = subprocess.CalledProcessError(1, "codesign")
                with self.assertRaises(subprocess.CalledProcessError):
                    build_bundle(root, executable, prefix)
                self.assertEqual(run.call_args.args[0], arguments)
                self.assertEqual(target.read_bytes(), executable.read_bytes())

    def test_exit_status_and_signal_handler_restoration(self) -> None:
        """
        Restore signal handlers on normal exit and spawn failure.

        :return: None.
        :rtype: None
        """

        previous = signal.getsignal(signal.SIGINT)
        command = ["fixture-app", "$(touch fixture);", "space argument"]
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
