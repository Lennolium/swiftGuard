#!/usr/bin/env python3

"""
presentation/test_audio_ui.py: Audio and nonblocking integrity notices.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
import argparse
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import ClassVar
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QVBoxLayout

from core.exceptions import (
    ConfigurationIntegrityError,
    ConfigurationMissingError,
)
from core.storage.preferences import (
    Preferences,
    decode_preferences,
    encode_preferences,
)
from core.storage.settings import ConfigurationStore, SettingsTransferError
from presentation.app.application import start_monitoring
from presentation.i18n import LanguageManager
from presentation.views.integrity_alert import IntegrityAlert
from presentation.window import SwiftGuardWindow
from tests.core.storage.test_settings import MemoryPasswords
from tests.support.timing import advance_countdown


class AudioInterfaceTests(unittest.TestCase):
    """
    Verify audio decisions with no actual sound or production settings.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for fixture widgets.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def test_sound_preference_round_trip_and_old_schema_default(self) -> None:
        """
        Default new settings to sound while preserving older silence.

        :return: None.
        :rtype: None
        """

        document = {"Redesign": encode_preferences(Preferences())}
        self.assertTrue(decode_preferences(document).countdown_sound)
        document["Redesign"].pop("countdown_sound")
        self.assertFalse(decode_preferences(document).countdown_sound)
        document["Redesign"]["countdown_sound"] = "true"
        with self.assertRaises((ValueError, TypeError)):
            decode_preferences(document)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.enc"
            passwords = MemoryPasswords()
            store = ConfigurationStore(path, passwords)
            window = SwiftGuardWindow(
                configuration_store=store,
                monitoring=False,
                developer_mode=True,
            )
            try:
                self.assertTrue(window.countdown_sound.isChecked())
                window.countdown_sound.setChecked(False)
                window.preferences.writer.flush()
                restored = ConfigurationStore(path, passwords)
                self.assertFalse(restored.preferences.countdown_sound)
            finally:
                window.close()
                window.deleteLater()

    def test_countdown_volume_round_trip_and_validation(self) -> None:
        """
        Default to system volume and reject invalid values.

        :return: None.
        :rtype: None
        """

        document = {"Redesign": encode_preferences(Preferences())}
        self.assertIsNone(decode_preferences(document).countdown_volume)
        document["Redesign"].pop("countdown_volume")
        self.assertIsNone(decode_preferences(document).countdown_volume)
        for value in range(10, 101, 10):
            document["Redesign"]["countdown_volume"] = value
            self.assertEqual(
                decode_preferences(document).countdown_volume, value
            )
            encoded = encode_preferences(
                replace(Preferences(), countdown_volume=value)
            )
            self.assertEqual(encoded["countdown_volume"], value)
        for value in (0, 1, 57, 99):
            document["Redesign"]["countdown_volume"] = value
            self.assertIsNone(decode_preferences(document).countdown_volume)
        for invalid in (-1, 101, True, 50.0, "50", [], {}):
            document["Redesign"]["countdown_volume"] = invalid
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                decode_preferences(document)

    def test_countdown_sound_is_optional_and_stops_without_changing_alarm(
        self,
    ) -> None:
        """
        Audio observes countdowns and never owns their completion.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False, developer_mode=True)
        try:
            window.countdown_sound.setChecked(False)
            window.model.save_rule(grace_seconds=5, email=False)
            with (
                patch.object(window.session.countdown_audio, "start") as start,
                patch.object(window.session.countdown_audio, "stop") as stop,
            ):
                window.model.simulate("usb")
                start.assert_not_called()
                window.model.defuse()
                window.countdown_sound.setChecked(True)
                window.model.simulate("usb")
                start.assert_called_once_with(5, None)
                advance_countdown(window.model)
                window.refresh_status()
                start.assert_called_once()
                window.countdown_sound.setChecked(False)
                self.assertTrue(window.model.alarm)
                self.assertEqual(window.model.countdown, 4)
                self.assertTrue(stop.called)
                advance_countdown(window.model)
                advance_countdown(window.model)
                advance_countdown(window.model)
                advance_countdown(window.model)
                self.assertFalse(window.model.alarm)
                self.assertEqual(window.model.outcome, "critical")
        finally:
            window.close()
            window.deleteLater()

    def test_integrity_warning_is_shown_once_without_stopping_countdown(
        self,
    ) -> None:
        """
        Show an app-styled warning while verified protection continues.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False, developer_mode=True)
        try:
            window.languages.set_language("en")
            window.model.save_rule(grace_seconds=5, email=False)
            window.model.simulate("usb")
            with patch(
                "presentation.views.integrity_alert.SoundPlayer.play"
            ) as play:
                window.configuration_failed("Fixture integrity failure")
                warning = window.integrity_alert
                self.assertIsNotNone(warning)
                assert warning is not None
                self.assertFalse(warning.isModal())
                self.assertTrue(warning.isVisible())
                self.assertIn("last verified", warning.detail.text())
                play.assert_called_once()
                advance_countdown(window.model)
                self.assertTrue(window.model.alarm)
                self.assertEqual(window.model.countdown, 4)
                window.configuration_failed("Repeated failure")
                play.assert_called_once()
                self.assertFalse(window.countdown_sound.isEnabled())
                warning.accept()
        finally:
            window.close()
            window.deleteLater()

    def test_history_warning_on_startup_keeps_verified_settings(self) -> None:
        """
        Show the history diagnosis without a reset or fixture dispatch.

        :return: None.
        :rtype: None
        """

        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("presentation.views.integrity_alert.SoundPlayer.play"),
            patch("presentation.views.integrity_alert.QThreadPool") as pool,
        ):
            path = Path(temporary) / "history.sqlite3"
            path.write_bytes(b"damaged history")
            path.chmod(0o600)
            store = ConfigurationStore(
                Path(temporary) / "settings.enc", MemoryPasswords()
            )
            store.prepare_storage_key()
            window = SwiftGuardWindow(
                history_path=path, monitoring=False, configuration_store=store
            )
            try:
                window.languages.set_language("de")
                alert = window.history_alert
                assert alert is not None
                self.assertTrue(alert.isVisible())
                self.assertIn("Ereignisprotokoll", alert.windowTitle())
                self.assertIn("kein Beleg", alert.diagnosis.text())
                self.assertEqual(alert.file_path.text(), str(path))
                self.assertFalse(window.model.configuration_error)
                self.assertFalse(store.failed)
                self.assertEqual(path.read_bytes(), b"damaged history")
                pool.globalInstance.assert_not_called()
            finally:
                window.close()
                window.deleteLater()

    def test_live_history_failure_requests_only_one_safety_sleep(self) -> None:
        """
        Latch one independent sleep attempt without replay on failure.

        :return: None.
        :rtype: None
        """

        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("presentation.views.integrity_alert.SoundPlayer.play"),
            patch("presentation.views.integrity_alert.QThreadPool") as pool,
        ):
            window = SwiftGuardWindow(
                history_path=Path(temporary) / "history.sqlite3",
                history_key=bytes(range(32)),
                monitoring=False,
            )
            try:
                window.session.helper.enabled = True
                window.model.history_writer.failed.emit("queue_full")
                self.app.processEvents()
                warning = window.history_alert
                assert warning is not None
                self.assertTrue(warning.sleep_pending)
                assert warning.sleep_task is not None
                warning.sleep_task.signals.finished.emit("unconfirmed")
                window.model.history_writer.failed.emit("OperationalError")
                self.app.processEvents()
                self.assertIs(window.history_alert, warning)
                pool.globalInstance.return_value.start.assert_called_once()
                self.assertFalse(window.model.configuration_error)
            finally:
                window.session.helper.enabled = False
                window.close()
                window.deleteLater()

    def test_startup_warning_reports_blocked_monitoring(self) -> None:
        """
        Start the asynchronous sound only when presenting the dialog.

        :return: None.
        :rtype: None
        """

        with patch(
            "presentation.views.integrity_alert.SoundPlayer.play"
        ) as play:
            warning = IntegrityAlert("default_dark", startup=True)
            try:
                play.assert_not_called()
                warning.present()
                play.assert_called_once()
                self.assertIn(
                    "Monitoring was not started", warning.detail.text()
                )
            finally:
                warning.accept()

    def test_startup_verification_failure_never_starts_monitoring(
        self,
    ) -> None:
        """
        Present the styled warning before returning a failed startup.

        :return: None.
        :rtype: None
        """

        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("presentation.app.application.sys.platform", "darwin"),
            patch("presentation.app.application.MacPasswords"),
            patch(
                "presentation.app.application.ConfigurationStore",
                side_effect=SettingsTransferError("Fixture failure"),
            ),
            patch("presentation.app.application.IntegrityAlert") as alert,
            patch("presentation.app.application.SwiftGuardWindow") as window,
            self.assertLogs("presentation.app.application", "ERROR"),
        ):
            result = start_monitoring(
                self.app,
                argparse.Namespace(dev=False),
                Path(temporary),
                Mock(),
                Mock(),
            )
            self.assertEqual(result, 1)
            window.assert_not_called()
            alert.return_value.present.assert_called_once()
            alert.return_value.exec.assert_called_once()
            alert.return_value.sound.stop.assert_called_once()
            self.assertEqual(alert.call_args.kwargs["reason"], "unknown")
            self.assertEqual(
                alert.call_args.kwargs["path"],
                Path(temporary) / "settings" / "swiftguard.enc",
            )

    def test_warning_shows_specific_evidence_and_safe_recovery(self) -> None:
        """
        Display paths, evidence and explicit reset consequences.

        :return: None.
        :rtype: None
        """

        warning = IntegrityAlert(
            "default_light",
            path=Path("/fixture/<settings>.enc"),
            reason="hash",
        )
        try:
            self.assertEqual(
                warning.file_path.text(), "/fixture/<settings>.enc"
            )
            self.assertEqual(
                warning.file_path.textFormat(), Qt.TextFormat.PlainText
            )
            self.assertIn("BLAKE2", warning.diagnosis.text())
            self.assertIn("Keychain", warning.diagnosis.text())
            self.assertIn("in-memory", warning.diagnosis.text())
            self.assertNotIn("reset_settings.py", warning.recovery.text())
            self.assertIn("email credentials", warning.recovery.text())
            self.assertIn("event history and logs", warning.recovery.text())
            for folder in ("Application Support", "Logs", "Caches"):
                self.assertIn(
                    f"~/Library/{folder}/dev.lennolium.swiftguard",
                    warning.recovery.text(),
                )
            self.assertIn("swiftGuard-key", warning.recovery.text())
            self.assertIn("swiftGuard-hash", warning.recovery.text())
            self.assertIn("swiftguard@lennolium.dev", warning.recovery.text())
            self.assertIn("Do not delete helper keys", warning.recovery.text())
            self.assertIn(
                "https://github.com/Lennolium/swiftGuard/releases",
                warning.recovery.text(),
            )
        finally:
            warning.close()
        for reason in ("permission", "keychain_access", "unknown"):
            warning = IntegrityAlert("default_dark", reason=reason)
            try:
                self.assertNotIn("no longer matches", warning.diagnosis.text())
            finally:
                warning.close()

    def test_failed_save_preserves_specific_integrity_diagnostic(
        self,
    ) -> None:
        """
        Carry a checksum failure through save rollback into the warning.

        :return: None.
        :rtype: None
        """

        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("presentation.views.integrity_alert.SoundPlayer.play"),
        ):
            path = Path(temporary) / "settings.enc"
            store = ConfigurationStore(path, MemoryPasswords())
            store.update(sensors={**store.preferences.sensors, "USB": False})
            window = SwiftGuardWindow(
                monitoring=False, configuration_store=store
            )
            try:
                assert window.model.integrity_monitor is not None
                window.model.integrity_monitor.timer.stop()
                path.write_bytes(b"fixture-modification")
                with self.assertLogs("core.protection.model", "ERROR"):
                    window.model.save_rule(grace_seconds=5)
                self.assertEqual(store.failure_reason, "hash")
                warning = window.integrity_alert
                assert warning is not None
                self.assertEqual(warning.file_path.text(), str(path))
                self.assertIn("BLAKE2", warning.diagnosis.text())
                self.assertTrue(store.failed)
            finally:
                window.close()
                window.deleteLater()

    def test_integrity_warning_is_localized(self) -> None:
        """
        Translate warning text into the selected application language.

        :return: None.
        :rtype: None
        """

        languages = LanguageManager(self.app)
        try:
            languages.set_language("de")
            warning = IntegrityAlert(
                "default_light", reason="hash", emergency=True
            )
            self.assertEqual(warning.windowTitle(), "Konfigurationswarnung")
            self.assertIn("zuletzt verifizierten", warning.detail.text())
            self.assertIn("Prüfsumme", warning.diagnosis.text())
            self.assertIn("Schlüsselbund", warning.diagnosis.text())
            self.assertNotIn("reset_settings.py", warning.recovery.text())
            self.assertIn("Schlüsselbundverwaltung", warning.recovery.text())
            self.assertIn("Sicherheitsmaßnahme", warning.sleep_status.text())
            warning.sleep_finished("submitted")
            self.assertIn("angefordert", warning.sleep_status.text())
            self.assertNotIn("nicht bestätigt", warning.sleep_status.text())
            warning.close()
        finally:
            languages.dispose()

    def test_emergency_dialog_submits_once_and_reports_acceptance(
        self,
    ) -> None:
        """
        Keep the startup attempt alive and never claim sleep executed.

        :return: None.
        :rtype: None
        """

        with (
            patch("presentation.views.integrity_alert.QThreadPool") as pool,
            patch("presentation.views.integrity_alert.SoundPlayer.play"),
        ):
            warning = IntegrityAlert(
                "default_light", reason="hash", emergency=True, startup=True
            )
            try:
                warning.present()
                warning.present()
                pool.globalInstance.return_value.start.assert_called_once()
                self.assertTrue(warning.sleep_pending)
                warning.accept()
                self.assertTrue(warning.isVisible())
                assert warning.sleep_task is not None
                warning.sleep_task.signals.finished.emit("submitted")
                self.assertFalse(warning.sleep_pending)
                self.assertIn("requested", warning.sleep_status.text())
                self.assertIn("safety measure", warning.sleep_status.text())
                self.assertNotIn("not confirmed", warning.sleep_status.text())
                warning.present()
                pool.globalInstance.return_value.start.assert_called_once()
                warning.accept()
                self.assertFalse(warning.isVisible())
            finally:
                warning.sleep_pending = False
                warning.close()
        for reason in ("permission", "keychain_access", "unknown"):
            with (
                patch(
                    "presentation.views.integrity_alert.QThreadPool"
                ) as pool,
                patch("presentation.views.integrity_alert.SoundPlayer.play"),
            ):
                warning = IntegrityAlert(
                    "default_light", reason=reason, emergency=True
                )
                try:
                    warning.present()
                    pool.globalInstance.assert_not_called()
                finally:
                    warning.close()

    def test_sleep_failures_remain_explicit(self) -> None:
        """
        Keep unavailable, failed and unknown outcomes distinguishable.

        :return: None.
        :rtype: None
        """

        for result, expected in (
            ("unavailable", "Sleep could not be requested"),
            ("failed", "rejected or failed"),
            ("unconfirmed", "outcome is unknown"),
            ("unexpected", "outcome is unknown"),
        ):
            with self.subTest(result=result):
                warning = IntegrityAlert(
                    "default_light", reason="hash", emergency=True
                )
                try:
                    warning.sleep_finished(result)
                    self.assertIn(expected, warning.sleep_status.text())
                    self.assertNotIn(
                        "Sleep was requested", warning.sleep_status.text()
                    )
                finally:
                    warning.close()

    def test_startup_emergency_requires_confirmed_evidence(self) -> None:
        """
        Wire eligible startup failures without loading settings.

        :return: None.
        :rtype: None
        """

        for error, developer, expected in (
            (
                ConfigurationIntegrityError(
                    "Configuration integrity check failed"
                ),
                False,
                True,
            ),
            (
                ConfigurationMissingError("Missing established file"),
                False,
                True,
            ),
            (PermissionError(), False, False),
            (FileNotFoundError(), False, False),
            (SettingsTransferError("Keychain read failed"), False, False),
            (
                ConfigurationMissingError("Missing established file"),
                True,
                False,
            ),
        ):
            with (
                self.subTest(error=type(error), developer=developer),
                tempfile.TemporaryDirectory() as temporary,
                patch("presentation.app.application.sys.platform", "darwin"),
                patch("presentation.app.application.MacPasswords"),
                patch(
                    "presentation.app.application.ConfigurationStore",
                    side_effect=error,
                ),
                patch("presentation.app.application.IntegrityAlert") as alert,
                self.assertLogs("presentation.app.application", "ERROR"),
            ):
                result = start_monitoring(
                    self.app,
                    argparse.Namespace(dev=developer),
                    Path(temporary),
                    Mock(),
                    Mock(),
                )
                self.assertEqual(result, 1)
                self.assertEqual(alert.call_args.kwargs["emergency"], expected)

    def test_runtime_emergency_is_latched_and_fixture_gated(self) -> None:
        """
        Enable one live response but never transport from fixture mode.

        :return: None.
        :rtype: None
        """

        for enabled in (False, True):
            with (
                tempfile.TemporaryDirectory() as temporary,
                patch("presentation.window.IntegrityAlert") as alert,
            ):
                store = ConfigurationStore(
                    Path(temporary) / "settings.enc", MemoryPasswords()
                )
                window = SwiftGuardWindow(
                    monitoring=False, configuration_store=store
                )
                try:
                    window.session.helper.enabled = enabled
                    store.failure_reason = "missing"
                    store.emergency_reason = "missing"
                    window.configuration_failed("Configuration error")
                    window.configuration_failed("Configuration error")
                    alert.assert_called_once()
                    self.assertEqual(
                        alert.call_args.kwargs["emergency"], enabled
                    )
                finally:
                    window.session.helper.enabled = False
                    window.close()
                    window.deleteLater()

    def test_zero_delay_and_defusing_cancel_optional_audio(self) -> None:
        """
        Keep immediate responses silent and stop audio after defusal.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False, developer_mode=True)
        try:
            window.countdown_sound.setChecked(True)
            with (
                patch("core.platform.audio_routing.RoutedSoundPlayer.begin"),
                patch(
                    "core.platform.audio_routing.RoutedSoundPlayer.play"
                ) as play,
                patch.object(window.session.countdown_audio, "stop") as stop,
            ):
                window.model.save_rule(grace_seconds=0, email=False)
                window.model.simulate("usb")
                play.assert_not_called()
                self.assertFalse(window.model.alarm)
                for _ in range(3):
                    self.app.processEvents()
                window.model.save_rule(grace_seconds=5, email=False)
                window.model.simulate("usb")
                play.assert_called_once()
                window.model.defuse()
                self.assertFalse(window.model.alarm)
                self.assertTrue(stop.called)
        finally:
            window.close()
            window.deleteLater()

    def test_countdown_sound_and_volume_alignment(self) -> None:
        """
        Center the sound group and align its two controls on the left.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False, developer_mode=True)
        try:
            checkbox = window.countdown_sound
            parent = checkbox.parentWidget()
            self.assertIsNotNone(parent)
            assert parent is not None
            layout = parent.layout()
            self.assertIsInstance(layout, QVBoxLayout)
            assert isinstance(layout, QVBoxLayout)
            self.assertTrue(
                layout.itemAt(layout.indexOf(checkbox)).alignment()
                & Qt.AlignmentFlag.AlignLeft
            )
            self.assertTrue(
                layout.itemAt(
                    layout.indexOf(window.countdown_volume)
                ).alignment()
                & Qt.AlignmentFlag.AlignLeft
            )
            outer = next(
                item
                for item in parent.parentWidget().findChildren(QVBoxLayout)
                if item.indexOf(parent) >= 0
            )
            self.assertTrue(
                outer.itemAt(outer.indexOf(parent)).alignment()
                & Qt.AlignmentFlag.AlignHCenter
            )
            window.show()
            window.reveal_box("responses")
            checkbox.setChecked(True)
            for language in ("en", "de"):
                with self.subTest(language=language):
                    window.languages.set_language(language)
                    self.app.processEvents()
                    ring = window.grace_ring
                    ring_x = ring.mapToGlobal(QPoint(0, 0)).x()
                    checkbox_x = checkbox.mapToGlobal(QPoint(0, 0)).x()
                    volume_x = window.countdown_volume.mapToGlobal(
                        QPoint(0, 0)
                    ).x()
                    self.assertLessEqual(
                        abs(
                            2 * ring_x
                            + ring.width()
                            - 2 * checkbox_x
                            - checkbox.width()
                        ),
                        2,
                    )
                    self.assertEqual(checkbox_x, volume_x)
        finally:
            window.close()
            window.model.history_writer.worker_thread.join(timeout=2)
            window.deleteLater()

    def test_countdown_volume_control_persists_and_follows_checkbox(
        self,
    ) -> None:
        """
        Persist volume choices and hide them when audio is disabled.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False, developer_mode=True)
        try:
            window.countdown_sound.setChecked(False)
            self.assertTrue(window.countdown_volume.isHidden())
            window.countdown_sound.setChecked(True)
            self.assertFalse(window.countdown_volume.isHidden())
            self.assertEqual(
                [
                    window.countdown_volume.itemData(i)
                    for i in range(window.countdown_volume.count())
                ],
                [-1, *range(10, 101, 10)],
            )
            window.countdown_volume.setCurrentIndex(
                window.countdown_volume.findData(70)
            )
            self.assertEqual(
                window.session.preferences.preferences.countdown_volume, 70
            )
            window.countdown_volume.setCurrentIndex(
                window.countdown_volume.findData(-1)
            )
            self.assertIsNone(
                window.session.preferences.preferences.countdown_volume
            )
        finally:
            window.close()
            window.deleteLater()


if __name__ == "__main__":
    unittest.main()
