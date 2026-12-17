#!/usr/bin/env python3

"""
storage/test_preference_writer.py: Isolate coalesced preference writes.

Use encrypted project-local fixtures and memory passwords, never the
system Keychain, hardware monitors or production configuration.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import tempfile
import unittest
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from time import monotonic
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtCore import QObject
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from core.exceptions import ConfigurationIntegrityError
from core.protection.model import Device, DeviceIdentity, ProtectionModel, Rule
from core.storage.preference_writer import PreferenceWriter
from core.storage.preferences import Preferences
from core.storage.settings import ConfigurationStore


class MemoryPasswords:
    """
    Keep isolated encryption credentials in memory, never Keychain.
    """

    def __init__(self) -> None:
        """
        Initialize empty credentials and a write audit.

        :return: None.
        :rtype: None
        """

        self.values: dict[tuple[str, str], str] = {}
        self.writes: list[tuple[str, str]] = []

    def get_password(
        self,
        service: str,
        username: str,
    ) -> str | None:
        """
        Retrieve a fixture credential without OS access.

        :param service: Credential service identifier.
        :type service: str
        :param username: Credential account identifier.
        :type username: str
        :return: Existing fixture credential, if any.
        :rtype: str or None
        """

        return self.values.get((service, username))

    def set_password(
        self,
        service: str,
        username: str,
        password: str,
    ) -> None:
        """
        Record a fixture credential write without OS access.

        :param service: Credential service identifier.
        :type service: str
        :param username: Credential account identifier.
        :type username: str
        :param password: Fixture credential to retain.
        :type password: str
        :return: None.
        :rtype: None
        """

        self.writes.append((service, username))
        self.values[service, username] = password


class PreferenceWriterTests(unittest.TestCase):
    """
    Verify trailing writes, current-store merging and failure latching.
    """

    application: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Retain a shared offscreen Qt application for timer delivery.

        :return: None.
        :rtype: None
        """

        application = QApplication.instance()
        if application is None:
            application = QApplication([])
        assert isinstance(application, QApplication)
        cls.application = application

    def setUp(self) -> None:
        """
        Create private project-local encrypted settings and a Qt writer.

        :return: None.
        :rtype: None
        """

        self.directory = tempfile.TemporaryDirectory(
            prefix=".preference-writer-", dir=Path.cwd()
        )
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "settings" / "swiftguard.enc"
        self.passwords = MemoryPasswords()
        self.store = ConfigurationStore(self.path, self.passwords)
        self.writer = PreferenceWriter(self.store)
        self.addCleanup(self.writer.close, False)

    def wait_for(
        self,
        condition: Callable[[], bool],
    ) -> None:
        """
        Process Qt events until the condition is true.

        :param condition: Predicate indicating the expected state.
        :type condition: Callable[[], bool]
        :return: None.
        :rtype: None
        """

        deadline = monotonic() + 3
        while not condition():
            self.assertLess(monotonic(), deadline)
            QTest.qWait(5)

    def test_initial_reads_idle_and_empty_edits_do_not_write(self) -> None:
        """
        Leave new settings and credentials untouched until an edit.

        :return: None.
        :rtype: None
        """

        with patch.object(self.store, "update") as update:
            self.assertEqual(
                self.writer.preferences,
                replace(Preferences(), armed=False, setup_completed=False),
            )
            self.writer.edit()
            self.assertTrue(self.writer.flush())
            QTest.qWait(550)
            self.assertFalse(self.writer.pending)
            update.assert_not_called()
        self.assertFalse(self.path.exists())
        self.assertEqual(self.passwords.writes, [])

    def test_audit_preserves_toggles_after_commit_without_private_data(
        self,
    ) -> None:
        """
        Publish every approved transition only after successful storage.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(unified_reactions=True)
        self.addCleanup(model.close)
        self.writer.audited.connect(model.record_preference)
        changes = QSignalSpy(self.writer.audited)
        initial = self.writer.preferences.countdown_sound
        self.writer.edit(countdown_sound=not initial)
        self.writer.edit(countdown_sound=initial)
        self.writer.edit(countdown_sound=not initial)
        self.writer.edit(countdown_volume=40)
        self.writer.edit(shred_enabled=True, shred_force=True)
        self.writer.edit(
            shred_paths=("/private/user/secret.txt",),
            check_updates=not self.writer.preferences.check_updates,
        )
        self.assertEqual(changes.count(), 0)
        self.assertTrue(self.writer.flush())
        self.assertEqual(changes.count(), 6)
        self.assertEqual(len(model.events), 1)
        event = model.events[0]
        self.assertEqual(event.category, "responses")
        self.assertEqual(len(event.changes), 6)
        self.assertEqual(
            [change[2] for change in event.changes[:3]],
            ["Off", "On", "Off"] if initial else ["On", "Off", "On"],
        )
        self.assertEqual(
            [change[0] for change in event.changes],
            sorted(change[0] for change in event.changes),
        )
        self.assertNotIn("secret", repr(event))
        self.assertNotIn("/private", repr(event))
        self.writer.edit(countdown_sound=not initial)
        self.assertTrue(self.writer.flush())
        self.assertEqual(changes.count(), 6)

    def test_security_audit_is_separate_and_failed_edits_are_not_logged(
        self,
    ) -> None:
        """
        Audit policy flags but never publish failed or discarded writes.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(unified_reactions=True)
        self.addCleanup(model.close)
        self.writer.audited.connect(model.record_preference)
        current = self.writer.preferences
        self.writer.edit(
            require_auth=not current.require_auth,
            require_access_auth=not current.require_access_auth,
            touch_id=not current.touch_id,
        )
        self.assertTrue(self.writer.flush())
        self.assertEqual(model.events[-1].category, "security")
        self.assertEqual(len(model.events[-1].changes), 3)
        self.writer.edit(countdown_volume=50)
        with (
            patch.object(self.store, "update", side_effect=OSError()),
            self.assertLogs("core.storage.preference_writer", level="ERROR"),
        ):
            self.assertFalse(self.writer.flush())
        self.assertEqual(len(model.events), 1)
        with self.assertRaises(ValueError):
            model.record_preference("shred_paths", (), model.events[0].time)

    def test_countdown_volume_persists_and_can_be_reset(self) -> None:
        """
        Persist an explicit volume and restore the system-volume mode.

        :return: None.
        :rtype: None
        """

        self.writer.edit(countdown_volume=70)
        self.assertTrue(self.writer.flush())
        reopened = ConfigurationStore(self.path, self.passwords)
        self.assertEqual(reopened.preferences.countdown_volume, 70)
        self.writer.edit(countdown_volume=None)
        self.assertTrue(self.writer.flush())
        reopened = ConfigurationStore(self.path, self.passwords)
        self.assertIsNone(reopened.preferences.countdown_volume)

    def test_debounce_restarts_and_coalesces_supplied_fields(self) -> None:
        """
        Commit one merged edit only after the latest trailing deadline.

        :return: None.
        :rtype: None
        """

        with patch.object(
            self.store, "update", wraps=self.store.update
        ) as update:
            self.writer.edit(appearance="dark")
            QTest.qWait(300)
            self.writer.edit(language="de")
            QTest.qWait(300)
            self.assertTrue(self.writer.pending)
            update.assert_not_called()
            self.wait_for(lambda: update.called)
            update.assert_called_once()
            self.assertFalse(self.writer.pending)
            QTest.qWait(550)
            update.assert_called_once()
        self.assertEqual(self.store.preferences.appearance, "dark")
        self.assertEqual(self.store.preferences.language, "de")
        reopened = ConfigurationStore(self.path, self.passwords)
        self.assertEqual(reopened.preferences, self.writer.preferences)

    def test_flush_is_synchronous_and_cancels_the_timer(self) -> None:
        """
        Persist before returning without a later duplicate commit.

        :return: None.
        :rtype: None
        """

        self.writer.edit(touch_id=True, countdown_sound=True)
        with patch.object(
            self.store, "update", wraps=self.store.update
        ) as update:
            self.assertTrue(self.writer.flush())
            self.assertTrue(self.path.exists())
            self.assertTrue(self.store.preferences.touch_id)
            self.assertTrue(self.store.preferences.countdown_sound)
            self.assertTrue(self.writer.flush())
            QTest.qWait(550)
            update.assert_called_once()

    def test_intervening_commits_remain_authoritative(self) -> None:
        """
        Preserve sensors, rules, approvals and shredding during edits.

        :return: None.
        :rtype: None
        """

        self.writer.edit(appearance="dark", require_access_auth=True)
        sensors = {**self.store.preferences.sensors, "USB": False}
        rule = Rule(grace_seconds=45, webcam=True)
        device = Device(
            "Fixture network",
            "Wi-Fi",
            "Approved fixture",
            True,
            DeviceIdentity("Wi-Fi", (("name", "fixture-network"),)),
        )
        self.store.update(sensors=sensors, rule=rule, approval=(device, True))
        external = replace(
            self.store.preferences,
            shred_enabled=True,
            shred_paths=("/fixture/not-deleted",),
            language="de",
        )
        self.store.update(preferences=external)
        expected = replace(
            external, appearance="dark", require_access_auth=True
        )
        self.assertEqual(self.writer.preferences, expected)
        self.assertTrue(self.writer.flush())
        self.assertEqual(self.store.preferences, expected)
        self.assertTrue(self.store.is_approved(device))
        reopened = ConfigurationStore(self.path, self.passwords)
        self.assertEqual(reopened.preferences, expected)

    def test_timestamp_edit_preserves_pending_ui_fields(self) -> None:
        """
        Merge update timestamps without replacing other queued edits.

        :return: None.
        :rtype: None
        """

        self.writer.edit(language="de", check_updates=False)
        self.writer.edit(last_update_check=123456)
        self.writer.edit(require_auth=False, touch_id=True)
        self.assertTrue(self.writer.flush())
        self.assertEqual(self.store.preferences.language, "de")
        self.assertFalse(self.store.preferences.check_updates)
        self.assertEqual(self.store.preferences.last_update_check, 123456)
        self.assertFalse(self.store.preferences.require_auth)
        self.assertTrue(self.store.preferences.touch_id)

    def test_smtp_is_snapshotted_on_input_and_view(self) -> None:
        """
        Prevent caller-owned dictionaries from changing queued secrets.

        :return: None.
        :rtype: None
        """

        smtp = {**self.store.preferences.smtp, "smtp_host": "mail.invalid"}
        self.writer.edit(smtp=smtp)
        smtp["smtp_host"] = "mutated.invalid"
        view = self.writer.preferences
        view.smtp["smtp_host"] = "view.invalid"
        self.assertEqual(
            self.writer.preferences.smtp["smtp_host"], "mail.invalid"
        )
        self.assertTrue(self.writer.flush())
        view = self.writer.preferences
        view.smtp["smtp_password"] = "not-committed"
        self.assertEqual(self.store.preferences.smtp["smtp_password"], "")
        self.assertEqual(
            self.store.preferences.smtp["smtp_host"], "mail.invalid"
        )

    def test_memory_writer_has_no_pending_external_work(self) -> None:
        """
        Maintain isolated current preferences without persistence.

        :return: None.
        :rtype: None
        """

        parent = QObject()
        self.addCleanup(parent.deleteLater)
        writer = PreferenceWriter(None, parent)
        self.addCleanup(writer.close, False)
        self.assertIs(writer.parent(), parent)
        smtp = {**writer.preferences.smtp, "smtp_password": "fixture-secret"}
        writer.edit(language="de", smtp=smtp)
        smtp["smtp_password"] = "changed"
        writer.edit(last_update_check=42, require_access_auth=True)
        self.assertFalse(writer.pending)
        self.assertTrue(writer.flush())
        self.assertEqual(writer.preferences.language, "de")
        self.assertEqual(writer.preferences.last_update_check, 42)
        self.assertTrue(writer.preferences.require_access_auth)
        self.assertEqual(
            writer.preferences.smtp["smtp_password"], "fixture-secret"
        )
        writer.preferences.smtp["smtp_password"] = "view-change"
        self.assertEqual(
            writer.preferences.smtp["smtp_password"], "fixture-secret"
        )
        self.assertTrue(writer.close())
        writer.edit(language="en")
        self.assertEqual(writer.preferences.language, "de")
        self.assertFalse(writer.flush())
        self.assertFalse(self.path.exists())
        self.assertEqual(self.passwords.writes, [])

    def test_integrity_failure_discards_edits_and_emits_once(self) -> None:
        """
        Retain authenticated state after an external ciphertext change.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_access_auth=True
            )
        )
        authoritative = self.store.preferences
        self.path.write_bytes(b"fixture-modification")
        self.writer.edit(require_auth=False, require_access_auth=False)
        failures = QSignalSpy(self.writer.failed)
        with self.assertLogs(level="ERROR") as logs:
            self.assertFalse(self.writer.flush())
            self.assertFalse(self.writer.flush())
            self.writer.edit(language="de")
            self.assertFalse(self.writer.close())
            self.assertFalse(self.writer.close())
        self.assertEqual(failures.count(), 1)
        self.assertFalse(self.writer.pending)
        self.assertTrue(self.store.failed)
        self.assertEqual(self.store.failure_reason, "hash")
        self.assertEqual(self.store.preferences, authoritative)
        self.assertEqual(self.writer.preferences, authoritative)
        self.assertNotIn("fixture-modification", "\n".join(logs.output))

    def test_oserror_latches_store_and_sanitizes_logs(self) -> None:
        """
        Classify direct I/O failures without leaking exception payloads.

        :return: None.
        :rtype: None
        """

        authoritative = self.store.preferences
        failures = QSignalSpy(self.writer.failed)
        self.writer.edit(
            require_auth=False,
            smtp={**authoritative.smtp, "smtp_password": "fixture-secret"},
        )
        with (
            patch.object(
                self.store,
                "update",
                side_effect=PermissionError("fixture-secret"),
            ) as update,
            self.assertLogs(
                "core.storage.preference_writer", level="ERROR"
            ) as logs,
        ):
            self.assertFalse(self.writer.flush())
            self.writer.edit(language="de")
            self.assertFalse(self.writer.flush())
            QTest.qWait(550)
            self.assertFalse(self.writer.close())
            update.assert_called_once()
        self.assertEqual(failures.count(), 1)
        self.assertEqual(self.store.failure_reason, "permission")
        self.assertTrue(self.store.failed)
        self.assertFalse(self.writer.pending)
        self.assertEqual(self.writer.preferences, authoritative)
        self.assertIn("reason=permission", "\n".join(logs.output))
        self.assertNotIn("fixture-secret", "\n".join(logs.output))

    def test_wrapped_io_failure_keeps_store_reason(self) -> None:
        """
        Preserve the store classifier after it wraps a filesystem error.

        :return: None.
        :rtype: None
        """

        self.writer.edit(require_auth=True)
        failures = QSignalSpy(self.writer.failed)
        with (
            patch.object(self.store, "write", side_effect=OSError("secret")),
            self.assertLogs(level="ERROR"),
        ):
            self.assertFalse(self.writer.flush())
        self.assertEqual(self.store.failure_reason, "io")
        self.assertFalse(self.store.preferences.require_auth)
        self.assertEqual(failures.count(), 1)
        self.assertFalse(self.writer.pending)

    def test_direct_transfer_failure_is_classified(self) -> None:
        """
        Latch a store that raises before setting its own failure flag.

        :return: None.
        :rtype: None
        """

        self.writer.edit(require_auth=True)
        with (
            patch.object(
                self.store,
                "update",
                side_effect=ConfigurationIntegrityError(
                    "Configuration changed externally"
                ),
            ),
            self.assertLogs("core.storage.preference_writer", level="ERROR"),
        ):
            self.assertFalse(self.writer.flush())
        self.assertTrue(self.store.failed)
        self.assertEqual(self.store.failure_reason, "hash")
        self.assertFalse(self.writer.preferences.require_auth)
        self.assertFalse(self.writer.pending)

    def test_timer_failure_discards_pending_and_never_retries(self) -> None:
        """
        Apply identical failure handling to automatic trailing writes.

        :return: None.
        :rtype: None
        """

        failures = QSignalSpy(self.writer.failed)
        with (
            patch.object(
                self.store, "update", side_effect=OSError("fixture-secret")
            ) as update,
            self.assertLogs("core.storage.preference_writer", level="ERROR"),
        ):
            self.writer.edit(require_auth=True)
            self.assertTrue(
                failures.count() or failures.wait(15000),
                "Trailing write did not report its failure",
            )
            self.assertEqual(failures.count(), 1)
            self.assertFalse(self.writer.pending)
            self.writer.edit(language="de")
            self.assertFalse(self.writer._timer.isActive())
            self.assertFalse(self.writer.pending)
            update.assert_called_once()
        self.assertTrue(self.store.failed)
        self.assertFalse(self.writer.preferences.require_auth)

    def test_external_failed_store_never_receives_updates(self) -> None:
        """
        Discard edits and emit once when another owner blocks the store.

        :return: None.
        :rtype: None
        """

        self.writer.edit(language="de")
        self.store.failed = True
        self.store.failure_reason = "keychain_changed"
        failures = QSignalSpy(self.writer.failed)
        with (
            patch.object(self.store, "update") as update,
            self.assertLogs("core.storage.preference_writer", level="ERROR"),
        ):
            self.assertFalse(self.writer.flush())
            self.writer.edit(appearance="dark")
            self.assertFalse(self.writer.close())
            update.assert_not_called()
        self.assertEqual(failures.count(), 1)
        self.assertEqual(self.store.failure_reason, "keychain_changed")
        self.assertFalse(self.writer.pending)
        self.assertEqual(self.writer.preferences.language, "system")

    def test_external_failed_store_without_edits_returns_false(self) -> None:
        """
        Check store health even when there are no pending edits.

        :return: None.
        :rtype: None
        """

        self.store.failed = True
        self.store.failure_reason = "permission"
        failures = QSignalSpy(self.writer.failed)
        with (
            patch.object(self.store, "update") as update,
            self.assertLogs("core.storage.preference_writer", level="ERROR"),
        ):
            self.assertFalse(self.writer.flush())
            self.writer.edit(language="de")
            self.assertFalse(self.writer.flush())
            update.assert_not_called()
        self.assertEqual(failures.count(), 1)
        self.assertEqual(self.store.failure_reason, "permission")

    def test_edit_observes_an_already_failed_store(self) -> None:
        """
        Reject new edits immediately after an external store failure.

        :return: None.
        :rtype: None
        """

        self.store.failed = True
        self.store.failure_reason = "keychain_missing"
        failures = QSignalSpy(self.writer.failed)
        with (
            patch.object(self.store, "update") as update,
            self.assertLogs("core.storage.preference_writer", level="ERROR"),
        ):
            self.writer.edit(require_auth=True)
            self.writer.edit(language="de")
            self.assertFalse(self.writer.flush())
            update.assert_not_called()
        self.assertFalse(self.writer.pending)
        self.assertFalse(self.writer.preferences.require_auth)
        self.assertEqual(self.store.failure_reason, "keychain_missing")
        self.assertEqual(failures.count(), 1)

    def test_normal_close_commits_and_blocks_further_edits(self) -> None:
        """
        Flush shutdown edits once and stop future timer-driven writes.

        :return: None.
        :rtype: None
        """

        failures = QSignalSpy(self.writer.failed)
        self.writer.edit(language="de")
        with patch.object(
            self.store, "update", wraps=self.store.update
        ) as update:
            self.assertTrue(self.writer.close())
            self.writer.edit(language="en")
            self.assertFalse(self.writer.flush())
            self.assertFalse(self.writer.close())
            QTest.qWait(550)
            update.assert_called_once()
        self.assertEqual(self.store.preferences.language, "de")
        self.assertFalse(self.writer.pending)
        self.assertEqual(failures.count(), 0)

    def test_fatal_close_discards_without_writing_or_failure_signal(
        self,
    ) -> None:
        """
        Never commit pending edits during fatal application shutdown.

        :return: None.
        :rtype: None
        """

        failures = QSignalSpy(self.writer.failed)
        self.writer.edit(require_auth=True, require_access_auth=True)
        with patch.object(self.store, "update") as update:
            self.assertFalse(self.writer.close(save=False))
            self.writer.edit(language="de")
            self.assertFalse(self.writer.flush())
            self.assertFalse(self.writer.close())
            QTest.qWait(550)
            update.assert_not_called()
        self.assertFalse(self.writer.preferences.require_auth)
        self.assertFalse(self.writer.preferences.require_access_auth)
        self.assertFalse(self.writer.pending)
        self.assertFalse(self.store.failed)
        self.assertFalse(self.path.exists())
        self.assertEqual(failures.count(), 0)

    def test_unexpected_programming_errors_are_not_swallowed(self) -> None:
        """
        Catch only persistence failures at the writer boundary.

        :return: None.
        :rtype: None
        """

        self.writer.edit(language="de")
        failures = QSignalSpy(self.writer.failed)
        with (
            patch.object(
                self.store,
                "update",
                side_effect=TypeError("programming error"),
            ),
            self.assertRaises(TypeError),
        ):
            self.writer.flush()
        self.assertFalse(self.store.failed)
        self.assertTrue(self.writer.pending)
        self.assertEqual(failures.count(), 0)


if __name__ == "__main__":
    unittest.main()
