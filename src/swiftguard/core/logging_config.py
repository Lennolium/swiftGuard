#!/usr/bin/env python3

"""
core/logging_config.py: Configure bounded, private application logging.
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
import errno
import faulthandler
import logging
import os
import stat
import sys
import time
from io import TextIOWrapper
from logging.handlers import RotatingFileHandler
from pathlib import Path

MAX_LOG_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 5
MAX_FAULT_BYTES = 256 * 1024
_fault_stream: TextIOWrapper | None = None


def private_log_descriptor(path: str, flags: int) -> int:
    """
    Open each active or rotated log with private regular-file semantics.

    :param path: Path passed by the rotating handler.
    :type path: str
    :param flags: Flags selected by Python's text-file opener.
    :type flags: int
    :return: Private writable file descriptor.
    :rtype: int
    :raises OSError: If the path is unsafe or cannot be opened.
    """

    descriptor = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError("Application log file must be regular")
        os.fchmod(descriptor, 0o600)
    except OSError:
        os.close(descriptor)
        raise
    return descriptor


class PrivateRotatingFileHandler(RotatingFileHandler):
    """
    Preserve private permissions when rotation creates a new log.
    """

    def _open(self) -> TextIOWrapper:
        """
        Open the current log without following its final symlink.

        :return: Writable UTF-8 log stream.
        :rtype: io.TextIOWrapper
        :raises OSError: If the path is unsafe or cannot be written.
        """

        return open(
            self.baseFilename,
            "a",
            encoding="utf-8",
            opener=private_log_descriptor,
        )


def configure_logging(
    directory: Path,
    *,
    level: str = "INFO",
    console: bool = False,
    native_faults: bool = False,
) -> Path:
    """
    Install a rotating private log file and optional developer console.

    Python warnings are routed into the same log. With native_faults,
    interpreter crashes such as segmentation faults additionally write
    Python stacks of all threads to a private ``faults.log``.

    :param directory: Private directory reserved for application logs.
    :type directory: pathlib.Path
    :param level: Standard logging severity selected by the user.
    :type level: str
    :param console: Also write records to stderr.
    :type console: bool
    :param native_faults: Record fatal native faults for this process.
    :type native_faults: bool
    :return: Path of the active log file.
    :rtype: pathlib.Path
    :raises OSError: If the log directory or file cannot be secured.
    :raises ValueError: If the requested level is unsupported.
    """

    if level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ValueError(f"Unsupported log level: {level}")
    severity = logging.getLevelNamesMapping()[level]
    if directory.is_symlink():
        raise OSError("Application log directory must not be a symlink")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.chmod(0o700)
    path = directory / "swiftguard.log"
    root = logging.getLogger()
    formatter = logging.Formatter(
        "%(asctime)sZ %(levelname)-8s [%(threadName)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    formatter.converter = time.gmtime

    _private_backups(path)
    file_handler = _private_file_handler(root, path)
    file_handler.setFormatter(formatter)
    file_handler.setLevel(severity)
    _configure_console(root, console, severity, formatter)
    root.setLevel(severity)
    logging.captureWarnings(True)
    if native_faults:
        _enable_fault_log(directory / "faults.log")
    return path


def _private_backups(path: Path) -> None:
    """
    Restrict rotated logs that an earlier build may have left readable.

    :param path: Active log file whose numbered backups are checked.
    :type path: pathlib.Path
    :return: None.
    :rtype: None
    """

    for index in range(1, BACKUP_COUNT + 1):
        backup = Path(f"{path}.{index}")
        try:
            mode = backup.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISREG(mode) and stat.S_IMODE(mode) != 0o600:
            os.chmod(backup, 0o600, follow_symlinks=False)


def _enable_fault_log(path: Path) -> None:
    """
    Write Python stacks of all threads to a private file on a crash.

    The stream stays open for the process lifetime because the handler
    writes to its descriptor from a signal context. An oversized file is
    truncated before each session marker is appended. Native C stacks
    are disabled; Python stacks of all threads remain available.

    :param path: Private fault log inside the application log directory.
    :type path: pathlib.Path
    :return: None.
    :rtype: None
    :raises OSError: If the path is unsafe or cannot be written.
    """

    global _fault_stream
    if _fault_stream is not None and not _fault_stream.closed:
        if Path(_fault_stream.name) == path:
            return
        faulthandler.disable()
        _fault_stream.close()
    # The fault handler needs this stream until the process exits.
    stream = open(  # noqa: SIM115
        path, "a", encoding="utf-8", opener=private_log_descriptor
    )
    try:
        if os.fstat(stream.fileno()).st_size > MAX_FAULT_BYTES:
            stream.truncate(0)
        started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        stream.write(f"--- session {started} pid={os.getpid()} ---\n")
        stream.flush()
        # Native C-stack collection can fail with EPERM on macOS.
        try:
            faulthandler.enable(stream, all_threads=True, c_stack=False)
        except PermissionError as error:
            if error.errno != errno.EPERM:
                raise
            stream.write("--- native fault handler unavailable: errno=1 ---\n")
            stream.flush()
            stream.close()
            _fault_stream = None
            logging.getLogger(__name__).warning(
                "Native fault logging unavailable: PermissionError errno=1; "
                "application logging and Python exception reporting remain "
                "active"
            )
            return
    except Exception:
        stream.close()
        raise
    _fault_stream = stream
    logging.getLogger(__name__).info(
        "Fault logging enabled: all_threads=True c_stack=False"
    )


def _private_file_handler(
    root: logging.Logger, path: Path
) -> PrivateRotatingFileHandler:
    """
    Keep one private rotating handler for the selected path.

    :param root: Logger that owns the application's handlers.
    :type root: logging.Logger
    :param path: Selected private log file.
    :type path: Path
    :return: The retained or newly installed handler.
    :rtype: PrivateRotatingFileHandler
    """

    file_handler = next(
        (
            handler
            for handler in root.handlers
            if isinstance(handler, PrivateRotatingFileHandler)
            and handler.name == "swiftguard-file"
        ),
        None,
    )
    if file_handler is not None and Path(file_handler.baseFilename) != path:
        root.removeHandler(file_handler)
        file_handler.close()
        file_handler = None
    if file_handler is None:
        file_handler = PrivateRotatingFileHandler(
            path,
            maxBytes=MAX_LOG_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.set_name("swiftguard-file")
        root.addHandler(file_handler)
    return file_handler


def _configure_console(
    root: logging.Logger,
    console: bool,
    severity: int,
    formatter: logging.Formatter,
) -> None:
    """
    Configure swiftGuard's optional console handler.

    :param root: Logger that owns the application's handlers.
    :type root: logging.Logger
    :param console: Whether to enable console output.
    :type console: bool
    :param severity: Selected minimum level for enabled output.
    :type severity: int
    :param formatter: Log record formatter.
    :type formatter: logging.Formatter
    :return: None.
    :rtype: None
    """

    console_handler = next(
        (
            handler
            for handler in root.handlers
            if handler.name == "swiftguard-console"
        ),
        None,
    )
    if console and console_handler is None:
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.set_name("swiftguard-console")
        root.addHandler(console_handler)
    if console_handler is not None:
        console_handler.setLevel(severity if console else logging.CRITICAL + 1)
        console_handler.setFormatter(formatter)
