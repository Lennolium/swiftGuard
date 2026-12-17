#!/usr/bin/env python3

"""
platform/test_startup.py: Test process locks and FileVault result
handling.

Use temporary paths and a fake process; never query host security.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

# Imports.
import gc
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar, cast
from unittest.mock import call, patch

from PySide6.QtCore import QByteArray, QLockFile, QObject, QProcess, Signal
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.platform.startup import (
    FILEVAULT_EXECUTABLE,
    FILEVAULT_TIMEOUT_MS,
    LOCK_FILE_NAME,
    FileVaultCheck,
    SingleInstance,
    check_macos_version,
)


class FakeProcess(QObject):
    """
    Stand in for QProcess without launching a host command.
    """

    errorOccurred = Signal(object)
    finished = Signal(int, object)

    ProcessState = QProcess.ProcessState
    ExitStatus = QProcess.ExitStatus
    ProcessError = QProcess.ProcessError

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Initialize an inert process fixture.

        :param parent: Qt owner supplied by the production class.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.started_with: tuple[str, list[str]] | None = None
        self.output = b""
        self.current_state = self.ProcessState.NotRunning
        self.killed = False
        self.waited_ms: int | None = None

    def start(
        self,
        executable: str,
        arguments: list[str],
    ) -> None:
        """
        Record command arguments without executing the command.

        :param executable: Requested executable path.
        :type executable: str
        :param arguments: Requested process arguments.
        :type arguments: list[str]
        :return: None.
        :rtype: None
        """

        self.started_with = (executable, arguments)
        self.current_state = self.ProcessState.Running

    def state(self) -> QProcess.ProcessState:
        """
        Return the fixture process state.

        :return: Current fake process state.
        :rtype: int
        """

        return self.current_state

    def readAllStandardOutput(self) -> QByteArray:
        """
        Return the configured fixture output.

        :return: Raw fake standard output.
        :rtype: bytes
        """

        return QByteArray(self.output)

    def finish(
        self,
        output: bytes,
        exit_code: int,
        exit_status: QProcess.ExitStatus | None = None,
    ) -> None:
        """
        Deliver a finished event with controlled output and exit values.

        :param output: Raw bytes returned by the fake process.
        :type output: bytes
        :param exit_code: Fake process exit code.
        :type exit_code: int
        :param exit_status: Optional normal or abnormal exit state.
        :type exit_status: int or None
        :return: None.
        :rtype: None
        """

        self.output = output
        self.current_state = self.ProcessState.NotRunning
        status = (
            self.ExitStatus.NormalExit if exit_status is None else exit_status
        )
        self.finished.emit(exit_code, status)

    def kill(self) -> None:
        """
        Record cancellation and mark the fixture process stopped.

        :return: None.
        :rtype: None
        """

        self.killed = True
        self.current_state = self.ProcessState.NotRunning

    def waitForFinished(
        self,
        timeout: int,
    ) -> bool:
        """
        Record the bounded wait requested by production code.

        :param timeout: Maximum wait duration in milliseconds.
        :type timeout: int
        :return: Whether the fake process has stopped.
        :rtype: bool
        """

        self.waited_ms = timeout
        return self.current_state == self.ProcessState.NotRunning


class StartupTests(unittest.TestCase):
    """
    Verify startup guards without invoking host security tools.
    """

    app: ClassVar[QApplication]

    def test_macos_version_boundaries_and_unknown_versions(self) -> None:
        """
        Reject old hosts and warn in the permitted unsupported range.

        :return: None.
        :rtype: None
        """

        for version, accepted, severity in (
            ("13.6.9", False, "ERROR"),
            ("14.0", True, "WARNING"),
            ("14.7.8", True, "WARNING"),
            ("15.0", True, "INFO"),
            ("15.8.1", True, "INFO"),
            ("26.0", True, "INFO"),
            ("26.1", True, "INFO"),
            ("27.0", True, "INFO"),
            ("", False, "ERROR"),
            ("invalid\nversion", False, "ERROR"),
        ):
            with (
                self.subTest(version=version),
                patch(
                    "core.platform.startup.platform.mac_ver",
                    return_value=(version, ("", "", ""), ""),
                ),
                self.assertLogs("core.platform.startup", level="INFO") as logs,
            ):
                self.assertEqual(check_macos_version(), accepted)
                self.assertEqual(logs.records[0].levelname, severity)
                self.assertIn("15", logs.output[0])
                if severity == "WARNING":
                    self.assertIn("own risk", logs.output[0])
                if not accepted:
                    self.assertIn("exiting", logs.output[0])

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for signal and timer behavior.

        :return: None.
        :rtype: None
        """

        instance = QApplication.instance()
        cls.app = (
            QApplication([])
            if instance is None
            else cast(QApplication, instance)
        )

    def test_single_instance_lock_is_shared_and_releasable(self) -> None:
        """
        Permit one process, then allow another after explicit release.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            data_directory = Path(temporary) / "private"
            first = SingleInstance(data_directory)
            second = SingleInstance(data_directory)
            self.assertTrue(first.acquire())
            self.assertEqual(
                stat.S_IMODE(data_directory.stat().st_mode), 0o700
            )
            assert first._lock is not None
            self.assertEqual(
                first._lock.fileName(), str(data_directory / LOCK_FILE_NAME)
            )
            self.assertFalse(second.acquire())
            first.release()
            self.assertTrue(second.acquire())
            second.release()
            second.release()

    def test_single_instance_refuses_final_symlink(self) -> None:
        """
        Never create a process lock through a symlinked data directory.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "target"
            target.mkdir()
            link = root / "linked"
            link.symlink_to(target, target_is_directory=True)
            with self.assertRaises(OSError):
                SingleInstance(link).acquire()
            self.assertEqual(list(target.iterdir()), [])

    def test_lock_permission_and_unknown_failures_raise(self) -> None:
        """
        Distinguish lock errors from a genuine already-running instance.

        :return: None.
        :rtype: None
        """

        class FakeLock:
            """
            Return a Qt lock error without touching a lock file.
            """

            LockError = QLockFile.LockError
            error_to_return: object

            def __init__(
                self,
                path: str,
            ) -> None:
                """
                Retain the selected lock error.

                :param path: Lock filename requested by production code.
                :type path: str
                :return: None.
                :rtype: None
                """

                del path
                self.selected_error = type(self).error_to_return

            def setStaleLockTime(
                self,
                timeout: int,
            ) -> None:
                """
                Accept the production stale-lock setting.

                :param timeout: Stale lock timeout.
                :type timeout: int
                :return: None.
                :rtype: None
                """

                del timeout

            def tryLock(
                self,
                timeout: int,
            ) -> bool:
                """
                Simulate an unsuccessful lock attempt.

                :param timeout: Lock timeout in milliseconds.
                :type timeout: int
                :return: Always false for the selected error.
                :rtype: bool
                """

                del timeout
                return False

            def error(self) -> object:
                """
                Return the selected Qt lock error.

                :return: Configured lock error.
                :rtype: object
                """

                return self.selected_error

        errors = (
            (QLockFile.LockError.PermissionError, PermissionError),
            (QLockFile.LockError.UnknownError, OSError),
        )
        for error, error_type in errors:
            FakeLock.error_to_return = error
            with (
                self.subTest(error=error),
                tempfile.TemporaryDirectory() as temporary,
                patch("core.platform.startup.QLockFile", FakeLock),
                self.assertRaises(error_type),
            ):
                SingleInstance(Path(temporary) / "private").acquire()

    def make_check(self) -> tuple[FileVaultCheck, FakeProcess, QSignalSpy]:
        """
        Construct a FileVault check with a process fixture.

        :return: Check, inert process and its result signal spy.
        :rtype: tuple[FileVaultCheck, FakeProcess, QSignalSpy]
        """

        process = FakeProcess()
        with patch("core.platform.startup.QProcess", return_value=process):
            check = FileVaultCheck()
        results = QSignalSpy(check.completed)
        return check, process, results

    def test_filevault_import_identity_in_both_import_orders(self) -> None:
        """
        Share the exported class regardless of the first import.

        :return: None.
        :rtype: None
        """

        for first in ("startup", "filevault"):
            with self.subTest(first=first):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        (
                            "import importlib; "
                            "importlib.import_module("
                            f"'core.platform.{first}'); "
                            "from core.platform import filevault, startup; "
                            "assert startup.FileVaultCheck is "
                            "filevault.FileVaultCheck"
                        ),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_filevault_process_exceptions_propagate(self) -> None:
        """
        Do not hide unexpected process construction or start failures.

        :return: None.
        :rtype: None
        """

        with (
            patch(
                "core.platform.startup.QProcess",
                side_effect=RuntimeError("constructor failed"),
            ),
            self.assertRaisesRegex(RuntimeError, "constructor failed"),
        ):
            FileVaultCheck()

        check, process, _ = self.make_check()
        with (
            patch.object(
                process, "start", side_effect=RuntimeError("start failed")
            ),
            self.assertRaisesRegex(RuntimeError, "start failed"),
        ):
            check.start()
        check.stop()

    def test_filevault_lazy_import_error_propagates(self) -> None:
        """
        Do not turn a failed startup dependency import into a status.

        :return: None.
        :rtype: None
        """

        with (
            self.assertRaisesRegex(ImportError, "startup unavailable"),
            patch(
                "builtins.__import__",
                side_effect=ImportError("startup unavailable"),
            ),
        ):
            FileVaultCheck()

    def test_filevault_startup_patch_seams_remain_live(self) -> None:
        """
        Resolve startup configuration and retirement at their use sites.

        :return: None.
        :rtype: None
        """

        process = FakeProcess()
        with (
            patch("core.platform.startup.QProcess", return_value=process),
            patch("core.platform.startup.FILEVAULT_TIMEOUT_MS", 42),
        ):
            check = FileVaultCheck()
        self.assertEqual(check.timer.interval(), 42)
        with patch("core.platform.startup.FILEVAULT_EXECUTABLE", "fixture"):
            check.start()
        self.assertEqual(process.started_with, ("fixture", ["isactive"]))
        with patch("core.platform.startup.retire_process") as retire:
            check.timeout()
            gc.collect()
            check.timeout()
            # Older Qt fixtures can retire during garbage collection.
            self.assertEqual(retire.call_args_list.count(call(process)), 1)

    def test_filevault_uses_read_only_command_and_parses_status(
        self,
    ) -> None:
        """
        Accept documented true/false output and exit-code combinations.

        :return: None.
        :rtype: None
        """

        for output, code, expected in (
            (b"true\n", 0, "enabled"),
            (b"false\n", 1, "disabled"),
        ):
            with self.subTest(expected=expected):
                check, process, results = self.make_check()
                check.start()
                self.assertEqual(
                    process.started_with,
                    (FILEVAULT_EXECUTABLE, ["isactive"]),
                )
                self.assertEqual(check.timer.interval(), FILEVAULT_TIMEOUT_MS)
                process.finish(output, code)
                self.assertEqual(results.count(), 1)
                self.assertEqual(results.at(0)[0], expected)
                check.stop()
                self.assertEqual(results.count(), 1)

    def test_filevault_invalid_output_and_process_errors_are_unknown(
        self,
    ) -> None:
        """
        Fail closed on malformed output and process failure.

        :return: None.
        :rtype: None
        """

        for output, code, status in (
            (b"TRUE\n", 0, FakeProcess.ExitStatus.NormalExit),
            (b"true\n", 1, FakeProcess.ExitStatus.NormalExit),
            (b"true\n", 0, FakeProcess.ExitStatus.CrashExit),
            (b"\xff", 0, FakeProcess.ExitStatus.NormalExit),
        ):
            with self.subTest(output=output, code=code, status=status):
                check, process, results = self.make_check()
                check.start()
                process.finish(output, code, status)
                self.assertEqual(results.count(), 1)
                self.assertEqual(results.at(0)[0], "unknown")
                check.stop()
        check, process, results = self.make_check()
        check.start()
        process.errorOccurred.emit(FakeProcess.ProcessError.FailedToStart)
        self.assertEqual(results.count(), 1)
        self.assertEqual(results.at(0)[0], "unknown")
        self.assertTrue(process.killed)
        self.assertLessEqual(process.waited_ms or 0, 100)

    def test_filevault_timeout_and_stop_kill_child_and_emit_once(
        self,
    ) -> None:
        """
        Reap active helpers within a bounded wait and emit one unknown.

        :return: None.
        :rtype: None
        """

        check, process, results = self.make_check()
        check.start()
        check.timeout()
        process.finish(b"true\n", 0)
        self.assertEqual(results.count(), 1)
        self.assertEqual(results.at(0)[0], "unknown")
        self.assertTrue(process.killed)
        self.assertIsNone(process.waited_ms)

        check, process, results = self.make_check()
        check.start()
        check.stop()
        check.stop()
        self.assertEqual(results.count(), 1)
        self.assertEqual(results.at(0)[0], "unknown")
        self.assertTrue(process.killed)
        self.assertIsNone(process.waited_ms)


if __name__ == "__main__":
    unittest.main()
