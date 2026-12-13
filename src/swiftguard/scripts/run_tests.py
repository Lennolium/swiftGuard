#!/usr/bin/env python3

"""
scripts/run_tests.py: Diagnose stalled unittest tests.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.41"
__date__ = "2026-12-13"
__status__ = "Development"

import faulthandler
import unittest


class DiagnosticResult(unittest.TextTestResult):
    """
    Reset the traceback watchdog for each test, including cleanup.
    """

    def startTest(self, test: unittest.TestCase) -> None:
        """
        Print the test name before arming its diagnostic watchdog.

        :param test: Test about to run.
        :return: None.
        :rtype: None
        """

        super().startTest(test)
        faulthandler.dump_traceback_later(60, repeat=True, file=2)

    def stopTest(self, test: unittest.TestCase) -> None:
        """
        Cancel the watchdog after test cleanup.

        :param test: Completed test.
        :return: None.
        :rtype: None
        """

        faulthandler.cancel_dump_traceback_later()
        super().stopTest(test)


def main() -> None:
    """
    Run unittest discovery with diagnostic output.

    :return: None.
    :rtype: None
    """

    faulthandler.enable(file=2)

    class DiagnosticRunner(unittest.TextTestRunner):
        """
        Retain unittest command-line settings.
        """

        def _makeResult(self) -> DiagnosticResult:
            """
            Use the selected stream and verbosity.

            :return: Per-test diagnostic result.
            :rtype: DiagnosticResult
            """

            return DiagnosticResult(
                self.stream, self.descriptions, self.verbosity
            )

    try:
        unittest.main(module=None, testRunner=DiagnosticRunner)
    finally:
        faulthandler.cancel_dump_traceback_later()


if __name__ == "__main__":
    main()
