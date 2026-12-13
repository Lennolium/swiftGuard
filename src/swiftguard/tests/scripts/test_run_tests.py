#!/usr/bin/env python3

"""
scripts/test_run_tests.py: Check per-test stall diagnostics.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.41"
__date__ = "2026-12-13"
__status__ = "Development"

import io
import unittest
from unittest.mock import MagicMock, patch

from scripts.run_tests import DiagnosticResult, native_watchdog


class DiagnosticTests(unittest.TestCase):
    """
    Keep watchdog setup and cancellation tied to test lifetime.
    """

    def test_native_watchdog_samples_only_active_test(self) -> None:
        """
        Sample after a timeout and exit when the parent closes input.

        :return: None.
        :rtype: None
        """

        with (
            patch(
                "scripts.run_tests.select.select",
                side_effect=[([0], [], []), ([], [], []), ([0], [], [])],
            ),
            patch(
                "scripts.run_tests.os.read",
                side_effect=[b"fixture.test\n", b""],
            ),
            patch("scripts.run_tests.subprocess.run") as sample,
            patch("scripts.run_tests.sys.stderr", io.StringIO()),
        ):
            sample.return_value.returncode = 0
            native_watchdog(123)
        sample.assert_called_once_with(
            ["/usr/bin/sample", "123", "1", "-file", "/dev/stderr"],
            timeout=15,
            check=False,
        )

    def test_native_watchdog_is_closed_after_run(self) -> None:
        """
        Keep the sampler owned by the runner and close it on completion.

        :return: None.
        :rtype: None
        """

        result = DiagnosticResult(
            unittest.runner._WritelnDecorator(io.StringIO()), True, 2
        )
        process = MagicMock()
        process.returncode = 0
        with (
            patch("scripts.run_tests.sys.platform", "darwin"),
            patch("scripts.run_tests.subprocess.Popen", return_value=process),
        ):
            result.startTestRun()
            result.stopTestRun()
        process.stdin.close.assert_called_once_with()
        process.wait.assert_called_once_with(timeout=20)
        self.assertIsNone(result._native)

    def test_watchdog_covers_test_and_cleanup(self) -> None:
        """
        Arm once and cancel only after the test completes.

        :return: None.
        :rtype: None
        """

        result = DiagnosticResult(
            unittest.runner._WritelnDecorator(io.StringIO()), True, 2
        )
        test = unittest.FunctionTestCase(lambda: None)
        with (
            patch(
                "scripts.run_tests.faulthandler.dump_traceback_later"
            ) as start,
            patch(
                "scripts.run_tests.faulthandler.cancel_dump_traceback_later"
            ) as stop,
        ):
            result.startTest(test)
            start.assert_called_once_with(60, repeat=True, file=2)
            stop.assert_not_called()
            result.stopTest(test)
            stop.assert_called_once_with()
