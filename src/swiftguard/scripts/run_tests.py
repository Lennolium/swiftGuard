#!/usr/bin/env python3

"""
scripts/run_tests.py: Diagnose stalled unittest tests.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import faulthandler
import os
import select
import subprocess
import sys
import unittest


def native_watchdog(pid: int) -> None:
    """
    Sample stalled macOS threads independently of the parent's GIL.

    :param pid: Test process to sample.
    :type pid: int
    :return: None.
    :rtype: None
    """

    active = ""
    pending = b""
    while True:
        ready, _, _ = select.select([0], [], [], 60 if active else None)
        if ready:
            data = os.read(0, 65536)
            if not data:
                return
            pending += data
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                active = line.decode("utf-8")
        else:
            print(
                f"Native thread stacks for stalled test: {active}",
                file=sys.stderr,
            )
            result = subprocess.run(  # nosec B603  # noqa: S603 -- Fixed macOS tool; numeric PID, no shell.
                ["/usr/bin/sample", str(pid), "1", "-file", "/dev/stderr"],
                timeout=15,
                check=False,
            )
            if result.returncode:
                print(
                    f"Native thread sampling failed: exit={result.returncode}",
                    file=sys.stderr,
                )


class DiagnosticResult(unittest.TextTestResult):
    """
    Reset the traceback watchdog for each test, including cleanup.
    """

    _native: subprocess.Popen[bytes] | None = None

    def startTestRun(self) -> None:
        """
        Start an independent native-stack watchdog on macOS.

        :return: None.
        :rtype: None
        """

        super().startTestRun()
        if sys.platform == "darwin":
            self._native = subprocess.Popen(  # nosec B603  # noqa: S603 -- Own interpreter and script; no shell.
                [
                    sys.executable,
                    "-B",
                    os.path.abspath(__file__),
                    "--native-watchdog",
                    str(os.getpid()),
                ],
                stdin=subprocess.PIPE,
                bufsize=0,
            )

    def stopTestRun(self) -> None:
        """
        Close the watchdog input and wait for its bounded sample.

        :return: None.
        :rtype: None
        """

        if self._native is not None:
            if self._native.stdin is None:
                raise RuntimeError("Native test watchdog input unavailable")
            self._native.stdin.close()
            try:
                self._native.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self._native.terminate()
                self._native.wait(timeout=5)
                raise
            if self._native.returncode:
                raise RuntimeError("Native test watchdog failed")
            self._native = None
        super().stopTestRun()

    def startTest(
        self,
        test: unittest.TestCase,
    ) -> None:
        """
        Print the test name before arming its diagnostic watchdog.

        :param test: Test about to run.
        :return: None.
        :rtype: None
        """

        super().startTest(test)
        if self._native is not None:
            if self._native.stdin is None:
                raise RuntimeError("Native test watchdog input unavailable")
            self._native.stdin.write((test.id() + "\n").encode("utf-8"))
        faulthandler.dump_traceback_later(60, repeat=True, file=2)

    def stopTest(
        self,
        test: unittest.TestCase,
    ) -> None:
        """
        Cancel the watchdog after test cleanup.

        :param test: Completed test.
        :return: None.
        :rtype: None
        """

        faulthandler.cancel_dump_traceback_later()
        if self._native is not None:
            if self._native.stdin is None:
                raise RuntimeError("Native test watchdog input unavailable")
            self._native.stdin.write(b"\n")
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
    if len(sys.argv) == 3 and sys.argv[1] == "--native-watchdog":
        native_watchdog(int(sys.argv[2]))
    else:
        main()
