#!/usr/bin/env python3

"""
protection/profiler_types.py: Discover supported profiler types
asynchronously.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

from PySide6.QtCore import (
    QObject,
    QProcess,
    QProcessEnvironment,
    QTimer,
    Signal,
)

from core.platform.processes import retire_process


class ProfilerTypes(QObject):
    """
    Resolve a supported profiler type per sensor activation.
    """

    selected = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        candidates: tuple[str, ...],
        parent: QObject,
    ) -> None:
        """
        Configure one bounded discovery process.

        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.candidates = candidates
        self.process = QProcess(self)
        self.process.setProgram("/usr/sbin/system_profiler")
        self.process.setArguments(["-listDataTypes"])
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("LC_ALL", "C")
        self.process.setProcessEnvironment(environment)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        process = self.process
        self.destroyed.connect(lambda: retire_process(process))
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setInterval(10000)
        self.deadline.timeout.connect(self._timeout)
        self.active = False

    def start(self) -> None:
        """
        Start discovery if no earlier process remains.

        :return: None.
        :rtype: None
        """

        if (
            self.active
            or self.process.state() != QProcess.ProcessState.NotRunning
        ):
            return
        self.active = True
        self.deadline.start()
        self.process.start()

    def stop(self) -> None:
        """
        Cancel discovery and ignore its eventual result.

        :return: None.
        :rtype: None
        """

        self.active = False
        self.deadline.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()

    def _error(
        self,
        error: QProcess.ProcessError,
    ) -> None:
        """
        Report a process error while discovery is active.

        :return: None.
        :rtype: None
        """

        if self.active:
            self.active = False
            self.deadline.stop()
            if self.process.state() != QProcess.ProcessState.NotRunning:
                self.process.kill()
            self.failed.emit(f"Profiler type discovery failed: {error.name}")

    def _timeout(self) -> None:
        """
        Report and terminate an overdue process.

        :return: None.
        :rtype: None
        """

        if self.active:
            self.active = False
            self.deadline.stop()
            self.process.kill()
            self.failed.emit("Profiler type discovery timed out")

    def _finished(
        self,
        code: int,
        status: QProcess.ExitStatus,
    ) -> None:
        """
        Select the first supported exact data type.

        :return: None.
        :rtype: None
        """

        output = bytes(self.process.readAllStandardOutput().data())
        self.process.readAllStandardError()
        if not self.active:
            return
        self.active = False
        self.deadline.stop()
        if code != 0 or status != QProcess.ExitStatus.NormalExit:
            self.failed.emit("Profiler type discovery failed")
            return
        try:
            available = set(output.decode("ascii").split())
        except UnicodeDecodeError:
            self.failed.emit("Invalid profiler type list")
            return
        selected = next(
            (name for name in self.candidates if name in available), None
        )
        if selected is None:
            self.failed.emit("No supported profiler data type is available")
            return
        self.selected.emit(selected)
