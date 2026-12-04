#!/usr/bin/env python3

"""
controllers/test_preferences.py: Verify preference bindings.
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
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import ClassVar
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core.protection.model import Event, Rule
from core.storage.preferences import SMTP_FIELDS
from core.storage.settings import ConfigurationStore
from presentation.pages.settings import email_fields, smtp_text_fields
from presentation.window import SwiftGuardWindow
from tests.core.storage.test_settings import MemoryPasswords


class PreferenceInterfaceTests(unittest.TestCase):
    """
    Exercise caller-facing edits without real services or user data.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for fixture controls and debounce events.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Create private configuration and prevent login-state reads.

        :return: None.
        :rtype: None
        """

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "settings.enc"
        self.passwords = MemoryPasswords()
        self.store = ConfigurationStore(self.path, self.passwords)
        self.store.update(
            preferences=replace(self.store.preferences, countdown_sound=False)
        )
        login = patch(
            "presentation.controllers.autostart.AutostartService.enabled",
            return_value=False,
        )
        login.start()
        self.addCleanup(login.stop)
        sound = patch("presentation.views.integrity_alert.SoundPlayer.play")
        sound.start()
        self.addCleanup(sound.stop)
        authentication = patch(
            "core.platform.authentication.AuthenticationService.request"
        )
        self.authentication_request = authentication.start()
        self.addCleanup(authentication.stop)

    def window(self, *, theme: str = "system") -> SwiftGuardWindow:
        """
        Build a non-monitoring fixture with deterministic teardown.

        :param theme: Optional explicit theme selection.
        :type theme: str
        :return: Fixture window.
        :rtype: SwiftGuardWindow
        """

        window = SwiftGuardWindow(
            monitoring=False,
            developer_mode=True,
            configuration_store=self.store,
            theme=theme,
        )
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        return window

    def test_sensor_deactivation_waits_for_matching_authentication(
        self,
    ) -> None:
        """
        A denied or stale challenge never changes the sensor state.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, require_auth=True)
        )
        window = self.window()
        sensor = window.sensor_controls["USB"]
        original = window.model.sensors["USB"]
        sensor.click()
        self.assertEqual(sensor.isChecked(), original)
        self.assertEqual(window.model.sensors["USB"], original)
        token = self.authentication_request.call_args.args[0]
        window.model.authentication.completed.emit(token + 1, True)
        self.assertEqual(window.model.sensors["USB"], original)
        window.model.authentication.completed.emit(token, False)
        self.assertEqual(window.model.sensors["USB"], original)
        sensor.click()
        token = self.authentication_request.call_args.args[0]
        window.model.authentication.completed.emit(token, True)
        self.assertEqual(window.model.sensors["USB"], not original)
        self.assertEqual(sensor.isChecked(), not original)
        self.assertEqual(self.store.preferences.sensors["USB"], not original)

    def test_sensor_activation_does_not_require_authentication(self) -> None:
        """
        Enable sensors without a challenge despite the auth opt-in.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                sensors={
                    sensor: False for sensor in self.store.preferences.sensors
                },
            )
        )
        window = self.window()
        for name, control in window.sensor_controls.items():
            with self.subTest(sensor=name):
                control.click()
                self.assertTrue(window.model.sensors[name])
                self.assertTrue(control.isChecked())
                self.assertTrue(self.store.preferences.sensors[name])
                self.authentication_request.assert_not_called()
                control.click()
                self.assertTrue(window.model.sensors[name])
                self.assertTrue(control.isChecked())
                token = self.authentication_request.call_args.args[0]
                window.model.authentication.completed.emit(token, True)
                self.assertFalse(window.model.sensors[name])
                self.assertFalse(control.isChecked())
                self.assertFalse(self.store.preferences.sensors[name])
                self.authentication_request.reset_mock()

    def test_sensor_activation_does_not_mask_failed_save(self) -> None:
        """
        Leave a sensor disabled when saving its activation fails.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                sensors={**self.store.preferences.sensors, "USB": False},
            )
        )
        window = self.window()
        with patch.object(
            window.model, "commit_configuration", return_value=False
        ):
            window.sensor_controls["USB"].click()
        self.authentication_request.assert_not_called()
        self.assertFalse(window.model.sensors["USB"])
        self.assertFalse(window.sensor_controls["USB"].isChecked())
        self.assertFalse(self.store.preferences.sensors["USB"])

    def test_sensor_authentication_rejects_intervening_changes(self) -> None:
        """
        An intervening sensor edit invalidates the authorized request.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, require_auth=True)
        )
        window = self.window()
        original = window.model.sensors["USB"]
        window.sensor_controls["USB"].click()
        token = self.authentication_request.call_args.args[0]
        window.model.set_sensor("USB", not original)
        window.model.set_sensor("USB", original)
        window.model.authentication.completed.emit(token, True)
        self.assertEqual(window.model.sensors["USB"], original)

    def test_sensor_authentication_rejects_policy_change(self) -> None:
        """
        Do not use a reply after the security policy changes.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, require_auth=True)
        )
        window = self.window()
        original = window.model.sensors["USB"]
        window.sensor_controls["USB"].click()
        token = self.authentication_request.call_args.args[0]
        self.store.update(
            preferences=replace(self.store.preferences, touch_id=True)
        )
        window.model.authentication.completed.emit(token, True)
        self.assertEqual(window.model.sensors["USB"], original)

    def test_sensor_authentication_is_invalidated_by_incident(self) -> None:
        """
        An incident cannot inherit an earlier sensor authorization.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, require_auth=True)
        )
        window = self.window()
        original = window.model.sensors["USB"]
        window.sensor_controls["USB"].click()
        token = self.authentication_request.call_args.args[0]
        window.model.incidents.start(
            Event(
                datetime.now(),
                "Device connected",
                "Observed USB connection",
                "USB",
                "Defuse countdown running",
                True,
                rule=Rule(grace_seconds=120),
            ),
            simulation=True,
        )
        self.assertTrue(window.model.alarm)
        window.model.authentication.completed.emit(token, True)
        self.assertEqual(window.model.sensors["USB"], original)

    def test_sensor_authentication_does_not_mask_failed_save(self) -> None:
        """
        Restore the control when an authorized sensor save fails.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, require_auth=True)
        )
        window = self.window()
        original = window.model.sensors["USB"]
        window.sensor_controls["USB"].click()
        token = self.authentication_request.call_args.args[0]
        with patch.object(
            window.model, "commit_configuration", return_value=False
        ):
            window.model.authentication.completed.emit(token, True)
        self.assertEqual(window.model.sensors["USB"], original)
        self.assertEqual(window.sensor_controls["USB"].isChecked(), original)
        self.assertEqual(self.store.preferences.sensors["USB"], original)

    def test_first_start_selects_system_high_contrast_only_once(self) -> None:
        """
        Persist the initial choice without replacing saved choices.

        :return: None.
        :rtype: None
        """

        fresh = ConfigurationStore(
            self.path.parent / "fresh.enc", MemoryPasswords()
        )
        fresh.initialize()
        with patch(
            "presentation.window.increased_contrast_enabled", return_value=True
        ):
            window = SwiftGuardWindow(
                monitoring=False,
                developer_mode=True,
                configuration_store=fresh,
            )
            self.addCleanup(window.deleteLater)
            self.addCleanup(window.close)
            self.assertEqual(window.appearance_mode, "high_contrast")
            self.assertTrue(window.session.preferences.flush())
            self.assertEqual(fresh.preferences.appearance, "high_contrast")
            fresh.update(
                preferences=replace(fresh.preferences, appearance="system")
            )
            restored = SwiftGuardWindow(
                monitoring=False,
                developer_mode=True,
                configuration_store=fresh,
            )
            self.addCleanup(restored.deleteLater)
            self.addCleanup(restored.close)
            self.assertEqual(restored.appearance_mode, "system")

    def test_high_contrast_follows_system_color_scheme(self) -> None:
        """
        Resolve both high-contrast variants without changing the mode.

        :return: None.
        :rtype: None
        """

        window = self.window(theme="high_contrast")
        hints = MagicMock()
        with patch(
            "presentation.pages.settings.QApplication.styleHints",
            return_value=hints,
        ):
            for scheme, expected in (
                (Qt.ColorScheme.Dark, "high_contrast_dark"),
                (Qt.ColorScheme.Light, "high_contrast"),
            ):
                hints.colorScheme.return_value = scheme
                window.system_appearance_changed()
                self.assertEqual(window.theme, expected)
                self.assertEqual(window.appearance_mode, "high_contrast")

    def test_debounced_controls_preserve_intervening_model_commits(
        self,
    ) -> None:
        """
        Merge pending text and booleans over live protection updates.

        :return: None.
        :rtype: None
        """

        window = self.window()
        self.assertFalse(window.preferences.writer.pending)
        writer = window.preferences.writer
        with QSignalBlocker(writer._timer):
            window.smtp_host.setText("smtp.example.com")
            window.smtp_password.setText("fixture-secret")
            window.countdown_sound.setChecked(True)
            window.model.set_sensor("USB", False)
            window.model.save_rule(grace_seconds=5)
        self.assertTrue(writer.pending)
        with patch.object(
            self.store, "update", wraps=self.store.update
        ) as update:
            writer._timer.timeout.emit()
            update.assert_called_once()
        restored = ConfigurationStore(self.path, self.passwords).preferences
        self.assertEqual(restored.smtp["smtp_host"], "smtp.example.com")
        self.assertEqual(restored.smtp["smtp_password"], "fixture-secret")
        self.assertTrue(restored.countdown_sound)
        self.assertFalse(restored.sensors["USB"])
        self.assertEqual(restored.rule.grace_seconds, 5)

    def test_all_smtp_controls_round_trip_and_restore(self) -> None:
        """
        Persist and restore every SMTP field, including encryption mode.

        :return: None.
        :rtype: None
        """

        window = self.window()
        fields = smtp_text_fields(window)
        self.assertEqual(set(fields) | {"smtp_security"}, set(SMTP_FIELDS))
        values = {
            "smtp_host": "smtp.example.com",
            "smtp_port": "465",
            "smtp_user": "fixture-user",
            "smtp_password": "fixture-password",
            "email_sender": "sender@example.com",
            "email_recipients": "recipient@example.com",
            "smtp_security": "TLS",
        }
        for name, field in fields.items():
            field.setText(values[name])
        window.smtp_security.setCurrentIndex(
            window.smtp_security.findData(values["smtp_security"])
        )
        self.assertEqual(email_fields(window), values)
        self.assertTrue(window.preferences.writer.flush())
        self.assertEqual(self.store.preferences.smtp, values)

        for field in fields.values():
            with QSignalBlocker(field):
                field.clear()
        with QSignalBlocker(window.smtp_security):
            window.smtp_security.setCurrentIndex(
                window.smtp_security.findData("STARTTLS")
            )
        window.preferences.restore()
        self.assertEqual(email_fields(window), values)

    def test_failed_commit_restores_verified_controls_and_blocks_edits(
        self,
    ) -> None:
        """
        Roll back UI and model flags without accepting unsaved settings.

        :return: None.
        :rtype: None
        """

        window = self.window()
        window.smtp_host.setText("uncommitted.example.com")
        window.countdown_sound.setChecked(True)
        window.countdown_volume.setCurrentIndex(
            window.countdown_volume.findData(70)
        )
        window.require_defuse_auth.setChecked(
            not self.store.preferences.require_auth
        )
        window.languages.set_language("de")
        window.appearance.setCurrentIndex(
            window.appearance.findData("classic")
        )
        with (
            patch.object(self.store, "update", side_effect=OSError),
            self.assertLogs("core.storage.preference_writer", "ERROR"),
        ):
            self.assertFalse(window.preferences.writer.flush())
        self.assertTrue(window.model.configuration_error)
        self.assertTrue(self.store.failed)
        self.assertFalse(window.preferences.writer.pending)
        self.assertEqual(window.smtp_host.text(), "")
        self.assertFalse(window.countdown_sound.isChecked())
        self.assertEqual(window.countdown_volume.currentData(), -1)
        self.assertEqual(
            window.model.require_auth, self.store.preferences.require_auth
        )
        self.assertEqual(window.languages.mode, "system")
        self.assertEqual(window.appearance_mode, "system")
        window.smtp_host.setText("later.example.com")
        self.assertFalse(window.preferences.writer.pending)
        self.assertFalse(window.preferences.writer.flush())

    def test_unavailable_touch_id_keeps_verified_opt_in(self) -> None:
        """
        Do not persist a runtime-disabled checkbox as user opt-out.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_auth=True, touch_id=True
            )
        )
        with patch(
            "core.platform.authentication.AuthenticationService.touch_id_available",
            return_value=False,
        ):
            window = self.window()
        self.assertFalse(window.allow_touch_id.isEnabled())
        self.assertFalse(window.allow_touch_id.isChecked())
        window.smtp_host.setText("smtp.example.com")
        self.assertTrue(window.preferences.writer.flush())
        self.assertTrue(self.store.preferences.touch_id)

    def test_security_opt_out_requires_previous_authentication(self) -> None:
        """
        Keep the prior policy until a successful matching native reply.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                require_access_auth=True,
                touch_id=False,
            )
        )
        window = self.window()
        window.require_access_auth.setChecked(False)
        token, touch_id, _reason = self.authentication_request.call_args.args
        self.assertFalse(touch_id)
        self.assertTrue(window.require_access_auth.isChecked())
        self.assertFalse(window.preferences.writer.pending)
        window.preferences.authentication.completed.emit(token, False)
        self.assertTrue(window.model._authentication_required(True))
        window.require_access_auth.setChecked(False)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token - 1, True)
        self.assertTrue(window.require_access_auth.isChecked())
        window.preferences.authentication.completed.emit(token, True)
        self.assertFalse(window.require_access_auth.isChecked())
        self.assertTrue(window.preferences.writer.flush())
        self.assertFalse(self.store.preferences.require_access_auth)
        self.assertTrue(self.store.preferences.require_auth)

    def test_policy_prompt_preserves_overlapping_native_focus(self) -> None:
        """
        Keep the cluster pinned until both native challenges finish.

        :return: None.
        :rtype: None
        """

        window = self.window()
        window.preferences.authentication.active_changed.emit(True)
        self.assertTrue(window.authentication_active)
        window.model.authentication.active_changed.emit(True)
        window.preferences.authentication.active_changed.emit(False)
        self.assertTrue(window.authentication_active)
        window.model.authentication.active_changed.emit(False)
        self.assertFalse(window.authentication_active)

    def test_touch_id_activation_uses_previous_password_policy(self) -> None:
        """
        Authorize biometric opt-in with the prior password-only policy.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_auth=True, touch_id=False
            )
        )
        window = self.window()
        window.set_touch_id_availability(True)
        window.allow_touch_id.setChecked(True)
        token, touch_id, _reason = self.authentication_request.call_args.args
        self.assertFalse(touch_id)
        self.assertFalse(window.allow_touch_id.isChecked())
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(window.preferences.writer.flush())
        self.assertTrue(self.store.preferences.touch_id)

    def test_touch_id_cannot_relax_an_active_incident(self) -> None:
        """
        Reject biometric opt-in during a password-only incident.

        :return: None.
        :rtype: None
        """

        self.store.update(armed=True, setup_completed=True)
        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                touch_id=False,
            )
        )
        window = self.window()
        window.set_touch_id_availability(True)
        window.model.save_rule(grace_seconds=120)
        window.model.simulate("usb")
        self.assertTrue(window.model.alarm)
        window.allow_touch_id.setChecked(True)
        self.assertFalse(window.allow_touch_id.isChecked())
        self.assertFalse(window.model._touch_id_allowed())
        self.authentication_request.assert_not_called()

    def test_policy_reply_does_not_authorize_an_intervening_incident(
        self,
    ) -> None:
        """
        Revalidate the incident before committing an authenticated edit.

        :return: None.
        :rtype: None
        """

        self.store.update(armed=True, setup_completed=True)
        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                touch_id=False,
            )
        )
        window = self.window()
        window.set_touch_id_availability(True)
        window.allow_touch_id.setChecked(True)
        token, touch_id, _reason = self.authentication_request.call_args.args
        self.assertFalse(touch_id)
        self.assertFalse(window.allow_touch_id.isChecked())
        window.model.save_rule(grace_seconds=120)
        window.model.simulate("usb")
        self.assertTrue(window.model.alarm)
        window.preferences.authentication.completed.emit(token, True)
        self.assertFalse(window.model._touch_id_allowed())
        self.assertFalse(self.store.preferences.touch_id)

    def test_shutdown_invalidates_policy_authorization(self) -> None:
        """
        Ignore late native success after the settings owner shuts down.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
            )
        )
        window = self.window()
        window.require_defuse_auth.setChecked(False)
        token = self.authentication_request.call_args.args[0]
        window.shutdown_resources()
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(self.store.preferences.require_auth)

    def test_alarm_mail_flushes_pending_smtp_before_submission(self) -> None:
        """
        Share the commit boundary without a Settings-page save helper.

        :return: None.
        :rtype: None
        """

        self.store.update(armed=True, setup_completed=True)
        window = self.window()
        for field, value in (
            (window.smtp_host, "smtp.example.com"),
            (window.smtp_user, "fixture-user"),
            (window.smtp_password, "fixture-password"),
            (window.email_sender, "guard@example.com"),
            (window.email_recipients, "owner@example.com"),
        ):
            field.setText(value)
        window.model.save_rule(grace_seconds=0, email=True, webcam=False)
        with patch.object(window.session.mail, "submit") as submit:
            window.model.simulate("usb")
            submit.assert_called_once()
            self.assertEqual(
                submit.call_args.args[1], self.store.preferences.smtp
            )
        self.assertFalse(window.preferences.writer.pending)
        self.assertEqual(
            self.store.preferences.smtp["smtp_host"], "smtp.example.com"
        )

    def test_orderly_shutdown_flushes_and_rejects_late_edits(self) -> None:
        """
        Commit once before services and configuration are closed.

        :return: None.
        :rtype: None
        """

        window = self.window()
        window.smtp_host.setText("smtp.example.com")
        window.shutdown_resources()
        self.assertEqual(
            ConfigurationStore(self.path, self.passwords).preferences.smtp[
                "smtp_host"
            ],
            "smtp.example.com",
        )
        window.smtp_host.setText("late.example.com")
        self.assertFalse(window.preferences.writer.pending)

    def test_fatal_shutdown_cancels_pending_timer(self) -> None:
        """
        Never commit pending controls after a fatal exit has started.

        :return: None.
        :rtype: None
        """

        window = self.window()
        window.smtp_host.setText("uncommitted.example.com")
        with patch.object(
            self.store, "update", wraps=self.store.update
        ) as update:
            window.shutdown_resources(save_preferences=False)
            QTest.qWait(650)
            update.assert_not_called()
        self.assertFalse(window.preferences.writer.pending)
        self.assertEqual(self.store.preferences.smtp["smtp_host"], "")

    def test_system_palette_changes_do_not_become_preference_edits(
        self,
    ) -> None:
        """
        Preserve adaptive mode without saving OS-resolved palette keys.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, appearance="classic")
        )
        window = self.window()
        for scheme in (Qt.ColorScheme.Dark, Qt.ColorScheme.Light):
            with patch.object(
                QApplication.styleHints(), "colorScheme", return_value=scheme
            ):
                window.system_appearance_changed()
            self.assertEqual(window.appearance_mode, "classic")
            self.assertFalse(window.preferences.writer.pending)
        self.assertEqual(self.store.preferences.appearance, "classic")

    def test_explicit_preview_theme_is_not_overridden_or_saved(self) -> None:
        """
        Keep caller-selected palette previews separate from persistence.

        :return: None.
        :rtype: None
        """

        window = self.window(theme="classic_dark")
        self.assertEqual(window.appearance_mode, "classic")
        self.assertFalse(window.preferences.writer.pending)
        window.smtp_host.setText("smtp.example.com")
        window.preferences.writer.flush()
        self.assertEqual(self.store.preferences.appearance, "system")
