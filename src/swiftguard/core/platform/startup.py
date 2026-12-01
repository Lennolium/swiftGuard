#!/usr/bin/env python3

"""
platform/startup.py: Startup lock and bounded FileVault status
query.

Keep a private app data lock. Read FileVault with fdesetup only; never
request elevated privileges.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.36"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
import errno
import logging
import platform
import re
import stat
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, QProcess, QTimer, Signal

from core.platform.processes import retire_process

LOGGER = logging.getLogger(__name__)
LOCK_FILE_NAME = "swiftguard.lock"
FILEVAULT_EXECUTABLE = "/usr/bin/fdesetup"
FILEVAULT_TIMEOUT_MS = 3000
MINIMUM_MACOS_MAJOR = 14
SUPPORTED_MACOS_MAJOR = 26


def check_macos_version() -> bool:
    """
    Log the host compatibility policy before starting observations.

    :return: Whether macOS meets the absolute application lower bound.
    :rtype: bool
    """

    version = platform.mac_ver()[0]
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", version) is None:
        LOGGER.error(
            "Cannot determine macOS version; macOS %s is the supported "
            "minimum and macOS %s is the absolute minimum. "
            "Monitoring was not started; exiting.",
            SUPPORTED_MACOS_MAJOR,
            MINIMUM_MACOS_MAJOR,
        )
        return False
    major = int(version.split(".", 1)[0])
    if major < MINIMUM_MACOS_MAJOR:
        LOGGER.error(
            "macOS %s is below the absolute minimum macOS %s. "
            "Supported minimum: macOS %s. "
            "Monitoring was not started; exiting.",
            version,
            MINIMUM_MACOS_MAJOR,
            SUPPORTED_MACOS_MAJOR,
        )
        return False
    if major < SUPPORTED_MACOS_MAJOR:
        LOGGER.warning(
            "macOS %s is unsupported. Supported minimum: macOS %s. "
            "Compatibility mode permits macOS %s or newer at your own "
            "risk; correct operation is not guaranteed.",
            version,
            SUPPORTED_MACOS_MAJOR,
            MINIMUM_MACOS_MAJOR,
        )
    else:
        LOGGER.info(
            "macOS compatibility: version=%s; supported minimum=macOS %s",
            version,
            SUPPORTED_MACOS_MAJOR,
        )
    return True


class SingleInstance:
    """
    Hold one process lock in the private application data directory.
    """

    def __init__(self, data_directory: Path) -> None:
        """
        Retain the shared path and lock for this object's lifetime.

        :param data_directory: Private directory shared by launch modes.
        :type data_directory: pathlib.Path
        :return: None.
        :rtype: None
        """

        self.data_directory = Path(data_directory)
        self._lock: QLockFile | None = None
        self._held = False

    def acquire(self) -> bool:
        """
        Acquire the lock, returning false only when another owns it.

        :return: Whether this process acquired the lock.
        :rtype: bool
        :raises OSError: If the directory or lock is inaccessible.
        """

        if self._held:
            return True
        self._prepare_directory()
        lock = QLockFile(str(self.data_directory / LOCK_FILE_NAME))
        lock.setStaleLockTime(0)
        if lock.tryLock(0):
            self._lock = lock
            self._held = True
            return True
        error = lock.error()
        if error == QLockFile.LockError.LockFailedError:
            return False
        if error == QLockFile.LockError.PermissionError:
            raise PermissionError(
                errno.EACCES, "Permission denied acquiring process lock"
            )
        raise OSError(errno.EIO, "Unable to acquire process lock")

    def _prepare_directory(self) -> None:
        """
        Restrict the data directory without following a final symlink.

        :return: None.
        :rtype: None
        :raises OSError: If the directory is unsafe or inaccessible.
        """

        self.data_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path_stat = self.data_directory.lstat()
        if stat.S_ISLNK(path_stat.st_mode):
            raise OSError(
                errno.ELOOP,
                "Application data directory must not be a symlink",
                str(self.data_directory),
            )
        if not stat.S_ISDIR(path_stat.st_mode):
            raise NotADirectoryError(
                errno.ENOTDIR,
                "Application data path is not a directory",
                str(self.data_directory),
            )
        self.data_directory.chmod(0o700)

    def release(self) -> None:
        """
        Release the retained lock, if this instance acquired it.

        :return: None.
        :rtype: None
        """

        if self._held and self._lock is not None:
            self._lock.unlock()
        self._held = False
        self._lock = None


class FileVaultCheck(QObject):
    """
    Inspect FileVault and report enabled, disabled or unknown.
    """

    completed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        """
        Prepare a read-only process and a bounded deadline timer.

        :param parent: Optional Qt owner for the process and timer.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.process = QProcess(self)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(FILEVAULT_TIMEOUT_MS)
        self.timer.timeout.connect(self.timeout)
        self.started = False
        self.completed_once = False
        self.closed = False
        process = self.process
        self.destroyed.connect(lambda: retire_process(process))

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
        self.process.start(FILEVAULT_EXECUTABLE, ["isactive"])

    def finished(
        self, exit_code: int, exit_status: QProcess.ExitStatus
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
        if exit_status != QProcess.ExitStatus.NormalExit:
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

    def process_error(self, error: QProcess.ProcessError) -> None:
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
            LOGGER.warning("FileVault status unknown: %s", reason)
        else:
            LOGGER.info("FileVault status: %s", result)
        self.completed.emit(result)

    def _terminate_process(self) -> None:
        """
        Retire a running child without blocking the Qt event loop.

        :return: None.
        :rtype: None
        """

        if self.process.state() != QProcess.ProcessState.NotRunning:
            retire_process(self.process)
