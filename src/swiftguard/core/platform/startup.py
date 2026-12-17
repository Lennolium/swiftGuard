#!/usr/bin/env python3

"""
platform/startup.py: Startup version policy and private process lock.

Re-export the bounded FileVault status query for existing callers.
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
import errno
import logging
import platform
import re
import stat
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, QProcess, QTimer, Signal  # noqa: F401

from core.platform.filevault import (  # noqa: F401
    FILEVAULT_EXECUTABLE,
    FILEVAULT_TIMEOUT_MS,
    FileVaultCheck,
)
from core.platform.processes import retire_process  # noqa: F401

LOGGER = logging.getLogger(__name__)
LOCK_FILE_NAME = "swiftguard.lock"
MINIMUM_MACOS_MAJOR = 14
SUPPORTED_MACOS_MAJOR = 15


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

    def __init__(
        self,
        data_directory: Path,
    ) -> None:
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
