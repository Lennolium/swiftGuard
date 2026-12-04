#!/usr/bin/env python3

"""
core/test_logging_config.py: Verify private, bounded log configuration.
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
import faulthandler
import io
import logging
import os
import stat
import sys
import tempfile
import unittest
import warnings
from contextlib import redirect_stderr
from logging.handlers import RotatingFileHandler
from pathlib import Path

from core import logging_config
from core.logging_config import (
    BACKUP_COUNT,
    MAX_FAULT_BYTES,
    MAX_LOG_BYTES,
    configure_logging,
)


class LoggingConfigurationTests(unittest.TestCase):
    """
    Verify private permissions, rotation limits and idempotent setup.
    """

    def test_logging_rejects_symlinked_paths(self) -> None:
        """
        Do not write through substituted directories or log files.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "original.txt"
            target.write_text("unchanged", encoding="utf-8")
            directory = root / "logs"
            directory.mkdir()
            (directory / "swiftguard.log").symlink_to(target)
            with self.assertRaises(OSError):
                configure_logging(directory)
            self.assertEqual(target.read_text("utf-8"), "unchanged")
            linked_directory = root / "linked-logs"
            linked_directory.symlink_to(directory, target_is_directory=True)
            with self.assertRaises(OSError):
                configure_logging(linked_directory)

    def test_logging_is_private_bounded_and_idempotent(self) -> None:
        """
        Write a debug record without duplicating configured handlers.

        :return: None.
        :rtype: None
        """

        root = logging.getLogger()
        previous_handlers = tuple(root.handlers)
        previous_level = root.level
        added_handlers: list[logging.Handler] = []
        try:
            with tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary) / "logs"
                with redirect_stderr(io.StringIO()):
                    path = configure_logging(
                        directory, level="DEBUG", console=True
                    )
                    configure_logging(directory, level="DEBUG", console=True)
                added_handlers = [
                    handler
                    for handler in root.handlers
                    if handler not in previous_handlers
                ]
                file_handlers = [
                    handler
                    for handler in root.handlers
                    if isinstance(handler, RotatingFileHandler)
                    and handler.name == "swiftguard-file"
                ]
                console_handlers = [
                    handler
                    for handler in root.handlers
                    if handler.name == "swiftguard-console"
                ]
                self.assertEqual(len(file_handlers), 1)
                self.assertEqual(len(console_handlers), 1)
                self.assertEqual(root.level, logging.DEBUG)
                self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(file_handlers[0].maxBytes, MAX_LOG_BYTES)
                self.assertEqual(file_handlers[0].backupCount, BACKUP_COUNT)
                with redirect_stderr(io.StringIO()):
                    logging.getLogger("swiftguard.fixture").debug(
                        "fixture event"
                    )
                file_handlers[0].flush()
                self.assertIn("fixture event", path.read_text("utf-8"))
                file_handlers[0].doRollover()
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(
                    stat.S_IMODE(Path(f"{path}.1").stat().st_mode), 0o600
                )
                configure_logging(directory, level="ERROR")
                self.assertEqual(root.level, logging.ERROR)
                self.assertEqual(file_handlers[0].level, logging.ERROR)
                self.assertGreater(console_handlers[0].level, logging.CRITICAL)
                logger = logging.getLogger("swiftguard.fixture")
                logger.warning("filtered warning")
                logger.error("visible error")
                file_handlers[0].flush()
                contents = path.read_text("utf-8")
                self.assertIn("visible error", contents)
                self.assertNotIn("filtered warning", contents)
                with self.assertRaises(ValueError):
                    configure_logging(directory, level="unsupported")
        finally:
            for handler in added_handlers:
                root.removeHandler(handler)
                handler.close()
            root.setLevel(previous_level)

    def test_diagnostics_cover_threads_warnings_backups_and_faults(
        self,
    ) -> None:
        """
        Record thread names, Python warnings and private fault stacks.

        :return: None.
        :rtype: None
        """

        root = logging.getLogger()
        previous_handlers = tuple(root.handlers)
        previous_level = root.level
        faults_enabled = faulthandler.is_enabled()
        try:
            with tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary) / "logs"
                directory.mkdir(mode=0o700)
                backup = directory / "swiftguard.log.1"
                backup.write_text("old", encoding="utf-8")
                backup.chmod(0o644)
                faults = directory / "faults.log"
                faults.write_bytes(b"x" * (MAX_FAULT_BYTES + 1))
                path = configure_logging(directory, native_faults=True)
                self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
                self.assertTrue(faulthandler.is_enabled())
                self.assertEqual(stat.S_IMODE(faults.stat().st_mode), 0o600)
                contents = faults.read_text("utf-8")
                self.assertTrue(contents.startswith("--- session "))
                self.assertIn(f"pid={os.getpid()} ---", contents)
                configure_logging(directory, native_faults=True)
                self.assertEqual(
                    faults.read_text("utf-8").count("--- session "), 1
                )
                with warnings.catch_warnings():
                    warnings.simplefilter("always")
                    warnings.warn("fixture warning", UserWarning, 2)
                logging.getLogger("swiftguard.fixture").info("thread event")
                for handler in root.handlers:
                    handler.flush()
                log = path.read_text("utf-8")
                self.assertIn("UserWarning: fixture warning", log)
                self.assertIn("[MainThread] swiftguard.fixture", log)
        finally:
            faulthandler.disable()
            stream = logging_config._fault_stream
            if stream is not None:
                stream.close()
            logging_config._fault_stream = None
            if faults_enabled:
                faulthandler.enable(file=sys.__stderr__)
            logging.captureWarnings(False)
            for handler in root.handlers[:]:
                if handler not in previous_handlers:
                    root.removeHandler(handler)
                    handler.close()
            root.setLevel(previous_level)


if __name__ == "__main__":
    unittest.main()
