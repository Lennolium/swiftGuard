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
from unittest.mock import patch

from scripts.run_tests import DiagnosticResult


class DiagnosticTests(unittest.TestCase):
    """
    Keep watchdog setup and cancellation tied to test lifetime.
    """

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
