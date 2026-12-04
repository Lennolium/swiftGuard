#!/usr/bin/env python3

"""
storage/test_integrity.py: Verify runtime configuration change
detection.

Use temporary files and fixture keys without accessing real settings.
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
import tempfile
import unittest
from pathlib import Path
from threading import Event as ThreadEvent
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from core.exceptions import (
    ConfigurationIntegrityError,
    ConfigurationMissingError,
    SettingsTransferError,
    configuration_emergency_reason,
    configuration_failure_reason,
)
from core.protection.model import ProtectionModel
from core.storage.integrity import (
    ConfigurationIntegrityMonitor,
    verify_configuration,
)
from core.storage.settings import ConfigurationStore
from tests.core.storage.test_settings import MemoryPasswords


class IntegrityTests(unittest.TestCase):
    """
    Verify immutable baselines, asynchronous failures and save races.
    """

    app: ClassVar[QApplication]

    def test_only_confirmed_failures_are_emergency_eligible(self) -> None:
        """
        Separate proven changes from ordinary IO and access errors.

        :return: None.
        :rtype: None
        """

        for error, expected in (
            (ConfigurationMissingError("Expected configuration"), "missing"),
            (
                ConfigurationIntegrityError(
                    "Configuration changed externally"
                ),
                "hash",
            ),
            (FileNotFoundError(), None),
            (PermissionError(), None),
            (OSError(), None),
            (SettingsTransferError("Keychain read failed"), None),
            (
                ConfigurationIntegrityError(
                    "Configuration Keychain state changed"
                ),
                None,
            ),
        ):
            with self.subTest(error=type(error), expected=expected):
                self.assertEqual(
                    configuration_emergency_reason(error), expected
                )

    def test_missing_established_config_and_save_evidence(self) -> None:
        """
        Require prior Keychain/file state before escalating deletion.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.enc"
            passwords = MemoryPasswords()
            store = ConfigurationStore(path, passwords)
            self.assertIsNone(store.emergency_reason)
            store.update(sensors={**store.preferences.sensors, "USB": False})
            path.unlink()
            with self.assertRaises(ConfigurationMissingError):
                ConfigurationStore(path, passwords)
            with (
                self.assertLogs("core.storage.settings", "ERROR"),
                self.assertRaises(SettingsTransferError),
            ):
                store.update(
                    sensors={**store.preferences.sensors, "USB": True}
                )
            self.assertEqual(store.emergency_reason, "missing")

    def test_denied_stat_is_not_reported_as_missing(self) -> None:
        """
        Preserve permission errors even when Keychain entries exist.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.enc"
            passwords = MemoryPasswords()
            store = ConfigurationStore(path, passwords)
            store.update(sensors={**store.preferences.sensors, "USB": False})
            with (
                patch.object(Path, "lstat", side_effect=PermissionError()),
                self.assertRaises(PermissionError),
            ):
                ConfigurationStore(path, passwords)

    def test_stop_does_not_join_a_pending_read_only_task(self) -> None:
        """
        Leave a slow immutable read running without blocking shutdown.

        :return: None.
        :rtype: None
        """

        started = ThreadEvent()
        release = ThreadEvent()
        done = ThreadEvent()

        def verify(_: object) -> None:
            """
            Hold a fake verification until the test releases it.

            :param _: Immutable file snapshot.
            :type _: object
            :return: None.
            :rtype: None
            """

            started.set()
            release.wait(5)
            done.set()

        with tempfile.TemporaryDirectory() as temporary:
            store = ConfigurationStore(
                Path(temporary) / "settings.enc", MemoryPasswords()
            )
            monitor = ConfigurationIntegrityMonitor(store, self.app)
            failures = QSignalSpy(monitor.failed)
            try:
                with patch(
                    "core.storage.integrity.verify_configuration", verify
                ):
                    monitor.check()
                    self.assertTrue(started.wait(2))
                    with patch.object(monitor.pool, "waitForDone") as wait:
                        monitor.stop()
                        monitor.stop()
                        wait.assert_not_called()
                    self.assertTrue(monitor.closed)
                    self.assertFalse(done.is_set())
                    release.set()
                    self.assertTrue(done.wait(2))
                    self.app.processEvents()
                    self.assertFalse(store.failed)
                    self.assertEqual(failures.count(), 0)
            finally:
                release.set()
                monitor.stop()
                monitor.deleteLater()

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for queued worker delivery without real monitoring.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def test_file_changes_deletion_symlinks_and_creation_are_rejected(
        self,
    ) -> None:
        """
        Never trust new or modified bytes without an authorized save.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.enc"
            store = ConfigurationStore(path, MemoryPasswords())
            state = (path, store.source, store.anchor)
            verify_configuration(state)
            path.write_bytes(b"unexpected")
            with self.assertRaises(ConfigurationIntegrityError):
                verify_configuration(state)
            path.unlink()
            store.update(sensors={**store.preferences.sensors, "USB": False})
            state = (path, store.source, store.anchor)
            verify_configuration(state)
            original = path.read_bytes()
            path.write_bytes(original[:-1] + b"!")
            with self.assertRaises(ConfigurationIntegrityError):
                verify_configuration(state)
            path.unlink()
            with self.assertRaises(OSError):
                verify_configuration(state)
            target = Path(temporary) / "replacement.enc"
            target.write_bytes(original)
            path.symlink_to(target)
            with self.assertRaises(OSError):
                verify_configuration(state)

    def test_model_latches_failure_and_preserves_pending_incident(
        self,
    ) -> None:
        """
        Report once, reject edits, and keep the existing alarm running.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.enc"
            passwords = MemoryPasswords()
            store = ConfigurationStore(path, passwords)
            store.update(
                sensors={
                    **store.preferences.sensors,
                    "USB": False,
                    "Power": True,
                },
                armed=True,
                setup_completed=True,
            )
            model = ProtectionModel(
                unified_reactions=True, configuration_store=store
            )
            try:
                monitor = model.integrity_monitor
                assert monitor is not None
                self.assertEqual(monitor.timer.interval(), 10000)
                monitor.timer.stop()
                model.handle_change("Power changed", "Fixture", "Power")
                countdown = model.countdown
                notice = QSignalSpy(model.configuration_failed)
                writes = list(passwords.writes)
                path.write_bytes(b"modified")
                original_preferences = store.preferences
                monitor.check()
                for _ in range(100):
                    if notice.count():
                        break
                    QTest.qWait(10)
                self.assertEqual(notice.count(), 1)
                self.assertTrue(store.failed)
                self.assertEqual(store.failure_reason, "hash")
                self.assertEqual(store.emergency_reason, "hash")
                self.assertTrue(model.configuration_error)
                self.assertTrue(model.alarm)
                self.assertEqual(model.countdown, countdown)
                self.assertTrue(model.response_unacknowledged)
                self.assertEqual(store.preferences, original_preferences)
                with self.assertRaises(SettingsTransferError):
                    store.update(sensors={"USB": True})
                self.assertEqual(passwords.writes, writes)
                self.assertEqual(path.read_bytes(), b"modified")
                monitor.check()
                QTest.qWait(20)
                self.assertEqual(notice.count(), 1)
            finally:
                model.close()

    def test_superseded_failure_is_rechecked_after_legitimate_commit(
        self,
    ) -> None:
        """
        Do not flag a worker result computed against an older anchor.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            store = ConfigurationStore(
                Path(temporary) / "settings.enc", MemoryPasswords()
            )
            monitor = ConfigurationIntegrityMonitor(store, self.app)
            try:
                monitor.timer.stop()
                failures = QSignalSpy(monitor.failed)
                old_state = monitor.state()
                store.update(
                    sensors={**store.preferences.sensors, "USB": False}
                )
                monitor.completed(old_state, False)
                for _ in range(100):
                    if not monitor.pending:
                        break
                    QTest.qWait(10)
                self.assertFalse(monitor.pending)
                self.assertFalse(store.failed)
                self.assertEqual(failures.count(), 0)
                verify_configuration(monitor.state())
            finally:
                monitor.stop()

    def test_diagnostics_classify_failures_without_arbitrary_messages(
        self,
    ) -> None:
        """
        Distinguish evidence from access failures without leaking text.

        :return: None.
        :rtype: None
        """

        cases = (
            (FileNotFoundError("private path"), "missing"),
            (PermissionError("private path"), "permission"),
            (OSError("private details"), "io"),
            (
                ConfigurationIntegrityError(
                    "Configuration changed externally"
                ),
                "hash",
            ),
            (
                ConfigurationIntegrityError(
                    "Configuration integrity check failed"
                ),
                "hash",
            ),
            (
                SettingsTransferError(
                    "Configuration key or anchor is missing"
                ),
                "keychain_missing",
            ),
            (SettingsTransferError("Keychain read failed"), "keychain_access"),
            (SettingsTransferError("private secret"), "unknown"),
            (ValueError("private secret"), "unknown"),
        )
        for error, expected in cases:
            with self.subTest(category=expected):
                self.assertEqual(configuration_failure_reason(error), expected)

    def test_worker_preserves_missing_and_unexpected_file_reasons(
        self,
    ) -> None:
        """
        Transfer only sanitized categories from worker to the UI owner.

        :return: None.
        :rtype: None
        """

        from core.storage.integrity import (
            VerificationSignals,
            VerificationTask,
        )

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.enc"
            store = ConfigurationStore(path, MemoryPasswords())
            signals = VerificationSignals()
            results = QSignalSpy(signals.completed)
            path.write_bytes(b"unexpected")
            VerificationTask((path, None, None), signals).run()
            self.assertEqual(results.at(0)[1:], [False, "unexpected"])
            path.unlink()
            store.update(sensors={**store.preferences.sensors, "USB": False})
            state = (path, store.source, store.anchor)
            path.unlink()
            VerificationTask(state, signals).run()
            self.assertEqual(results.at(1)[1:], [False, "missing"])
