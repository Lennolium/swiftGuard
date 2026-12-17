#!/usr/bin/env python3

"""
platform/filevault.py: Bounded, read-only FileVault status query.

Read FileVault with fdesetup only; never request elevated privileges.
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
from PySide6.QtCore import QObject, QProcess, Signal

FILEVAULT_EXECUTABLE = "/usr/bin/fdesetup"
FILEVAULT_TIMEOUT_MS = 3000


class FileVaultCheck(QObject):
    """
    Inspect FileVault and report enabled, disabled or unknown.
    """

    completed = Signal(str)

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Prepare a read-only process and a bounded deadline timer.

        :param parent: Optional Qt owner for the process and timer.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        # Preserve patch seams without an import-order cycle.
        from core.platform import startup

        super().__init__(parent)
        self._startup = startup
        self.process = startup.QProcess(self)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        self.timer = startup.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(startup.FILEVAULT_TIMEOUT_MS)
        self.timer.timeout.connect(self.timeout)
        self.started = False
        self.completed_once = False
        self.closed = False
        process = self.process
        self.destroyed.connect(lambda: startup.retire_process(process))

    def start(self) -> None:
        """
        Start the bounded, non-interactive FileVault status query once.

        :return: None.
        :rtype: None
        """

        if self.started or self.closed:
            return
        self.started = True
        self.timer.start()
        self.process.start(self._startup.FILEVAULT_EXECUTABLE, ["isactive"])

    def finished(
        self,
        exit_code: int,
        exit_status: QProcess.ExitStatus,
    ) -> None:
        """
        Validate exact fdesetup output and its documented exit status.

        :param exit_code: Process return code.
        :type exit_code: int
        :param exit_status: Whether the process exited normally.
        :type exit_status: QProcess.ExitStatus
        :return: None.
        :rtype: None
        """

        if self.completed_once:
            return
        if exit_status != self._startup.QProcess.ExitStatus.NormalExit:
            self._complete("unknown", "abnormal process exit")
            return
        try:
            output = (
                bytes(self.process.readAllStandardOutput().data())
                .decode("utf-8")
                .strip()
            )
        except (UnicodeDecodeError, TypeError):
            self._complete("unknown", "invalid process output")
            return
        if output == "true" and exit_code == 0:
            self._complete("enabled")
        elif output == "false" and exit_code == 1:
            self._complete("disabled")
        else:
            self._complete("unknown", "invalid process output or exit status")

    def process_error(
        self,
        error: QProcess.ProcessError,
    ) -> None:
        """
        Report a sanitized unknown result when the helper process fails.

        :param error: Qt process error category.
        :type error: QProcess.ProcessError
        :return: None.
        :rtype: None
        """

        del error
        self._complete("unknown", "process error", terminate=True)

    def timeout(self) -> None:
        """
        Stop a process that exceeds the fixed three-second deadline.

        :return: None.
        :rtype: None
        """

        self._complete("unknown", "query timed out", terminate=True)

    def stop(self) -> None:
        """
        Cancel an active query and retire its child asynchronously.

        :return: None.
        :rtype: None
        """

        self.closed = True
        self.timer.stop()
        if self.started and not self.completed_once:
            self._complete("unknown", "query cancelled", terminate=True)

    def _complete(
        self,
        result: str,
        reason: str | None = None,
        *,
        terminate: bool = False,
    ) -> None:
        """
        Emit exactly one result and optionally stop the child process.

        :param result: Public status value.
        :type result: str
        :param reason: Sanitized reason logged for an unknown result.
        :type reason: str or None
        :param terminate: Whether to retire a running child.
        :type terminate: bool
        :return: None.
        :rtype: None
        """

        if self.completed_once:
            return
        self.completed_once = True
        self.timer.stop()
        if terminate:
            self._terminate_process()
        if result == "unknown":
            self._startup.LOGGER.warning(
                "FileVault status unknown: %s", reason
            )
        else:
            self._startup.LOGGER.info("FileVault status: %s", result)
        self.completed.emit(result)

    def _terminate_process(self) -> None:
        """
        Retire a running child without blocking the Qt event loop.

        :return: None.
        :rtype: None
        """

        if (
            self.process.state()
            != self._startup.QProcess.ProcessState.NotRunning
        ):
            self._startup.retire_process(self.process)
