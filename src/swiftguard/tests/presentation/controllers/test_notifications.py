#!/usr/bin/env python3

"""
controllers/test_notifications.py: Verify notification orchestration.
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
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.notifications.camera import CameraService
from core.notifications.mail import MailService
from core.protection.model import ProtectionModel
from core.protection.monitor import PowerSnapshot
from core.storage.preference_writer import PreferenceWriter
from core.storage.settings import ConfigurationStore
from presentation.controllers.notifications import Notifications
from presentation.i18n import LanguageManager
from presentation.styling.themes import THEMES
from tests.core.notifications.test_mail import FIELDS
from tests.core.storage.test_settings import MemoryPasswords
from tests.support.timing import advance_countdown


class NotificationTests(unittest.TestCase):
    """
    Use the caller interface without widgets, network or camera access.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for signals and inert asynchronous dependencies.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Connect a real isolated model to mocked capture and submission.

        :return: None.
        :rtype: None
        """

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = ConfigurationStore(
            Path(temporary.name) / "settings.enc", MemoryPasswords()
        )
        self.store.update(armed=True, setup_completed=True)
        self.writer = PreferenceWriter(self.store)
        self.addCleanup(lambda: self.writer.close(False))
        self.writer.edit(
            smtp=FIELDS, require_auth=False, require_access_auth=False
        )
        self.writer.flush()
        self.model = ProtectionModel(
            configuration_store=self.store,
            simulation_enabled=True,
            unified_reactions=True,
        )
        self.addCleanup(self.model.close)
        self.languages = LanguageManager()
        self.languages.set_language("en")
        self.addCleanup(self.languages.dispose)
        self.theme = THEMES["default_light"]
        self.mail = MailService(self.app)
        self.camera = CameraService(self.app)
        self.notifications = Notifications(
            self.model,
            self.writer,
            self.mail,
            self.camera,
            self.languages,
            lambda: self.theme,
        )
        self.addCleanup(self.notifications.stop)
        submit = patch.object(self.mail, "submit")
        self.submit = submit.start()
        self.addCleanup(submit.stop)
        capture = patch.object(self.camera, "take_photo")
        self.capture = capture.start()
        self.addCleanup(capture.stop)
        self.status = QSignalSpy(self.notifications.status_changed)

    def expire(
        self,
        *,
        webcam: bool = True,
    ) -> None:
        """
        Trigger the same signal used by real countdown expiry.

        :param webcam: Whether this incident requests an optional photo.
        :type webcam: bool
        :return: None.
        :rtype: None
        """

        self.model.save_rule(grace_seconds=1, email=True, webcam=webcam)
        self.model.simulate("usb")
        advance_countdown(self.model)

    def test_shredding_mail_uses_incident_setting_without_paths(self) -> None:
        """
        Preserve enablement through countdown and photo capture.

        :return: None.
        :rtype: None
        """

        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                self.writer.edit(
                    shred_enabled=enabled,
                    shred_paths=("/private-do-not-email/secret-file",),
                )
                self.writer.flush()
                self.model.save_rule(grace_seconds=1, email=True, webcam=True)
                self.model.simulate("usb")
                self.writer.edit(shred_enabled=not enabled, shred_paths=())
                self.writer.flush()
                advance_countdown(self.model)
                callback = self.capture.call_args.args[0]
                callback(None, "disabled")
                arguments = self.submit.call_args
                for label, body in (
                    ("File/folder shredding:", arguments.args[3]),
                    (
                        "<strong>File/folder shredding:</strong>",
                        arguments.kwargs["html"],
                    ),
                ):
                    state = "Enabled" if enabled else "Disabled"
                    if enabled:
                        state += " (1 file/folder selected)"
                    self.assertIn(f"{label} {state}", body)
                    self.assertNotIn("secret-file", body)
                    self.assertNotIn("/private-do-not-email", body)
                    self.assertNotIn("Response execution", body)
                    self.assertNotIn("this email does not confirm", body)
                self.model.defuse()
                self.submit.reset_mock()
                self.capture.reset_mock()

    def test_power_alarm_email_names_connection_direction(self) -> None:
        """
        Preserve the actual connection event in both email formats.

        :return: None.
        :rtype: None
        """

        self.model.set_sensor("Power", True)
        self.model.enable_observation("Power")
        self.model.save_rule(grace_seconds=1, email=True, webcam=False)
        for language, connected, disconnected in (
            ("en", "Charger plugged in", "Charger unplugged"),
            ("de", "Netzteil angeschlossen", "Netzteil getrennt"),
        ):
            self.languages.set_language(language)
            self.model.apply_power_snapshot(
                PowerSnapshot("AC Power", 99, "charging")
            )
            self.model.apply_power_snapshot(
                PowerSnapshot("AC Power", 100, "charged")
            )
            self.assertFalse(self.model.alarm)
            self.submit.assert_not_called()
            for source, state, expected, other in (
                ("Battery Power", "discharging", disconnected, connected),
                ("AC Power", "not charging", connected, disconnected),
            ):
                with self.subTest(language=language, source=source):
                    self.model.apply_power_snapshot(
                        PowerSnapshot(source, 100, state)
                    )
                    self.assertTrue(self.model.alarm)
                    advance_countdown(self.model)
                    self.submit.assert_called_once()
                    arguments = self.submit.call_args
                    for body in (
                        arguments.args[3],
                        arguments.kwargs["html"],
                    ):
                        self.assertIn(expected, body)
                        self.assertNotIn(other, body)
                    self.model.defuse()
                    self.submit.reset_mock()
            self.capture.assert_not_called()

    def test_defusal_never_captures_or_sends(self) -> None:
        """
        Preserve expiry-only eligibility behind the module interface.

        :return: None.
        :rtype: None
        """

        self.model.save_rule(grace_seconds=1, email=True, webcam=True)
        self.model.simulate("usb")
        self.capture.assert_not_called()
        self.model.defuse()
        advance_countdown(self.model)
        self.capture.assert_not_called()
        self.submit.assert_not_called()
        self.assertEqual(self.status.count(), 0)

    def test_capture_keeps_original_settings_language_and_theme(self) -> None:
        """
        Avoid mixing later edits into a notification already underway.

        :return: None.
        :rtype: None
        """

        self.expire()
        callback = self.capture.call_args.args[0]
        self.writer.edit(smtp={**FIELDS, "smtp_host": "later.example.com"})
        self.writer.flush()
        self.languages.set_language("de")
        self.theme = THEMES["default_dark"]
        callback(None, "permission")
        self.submit.assert_called_once()
        arguments = self.submit.call_args
        self.assertEqual(arguments.args[1], FIELDS)
        self.assertIn("Simulation", arguments.args[2])
        self.assertIn(
            "Webcam photo: Enabled (photo unavailable)", arguments.args[3]
        )
        self.assertIn('<html lang="en">', arguments.kwargs["html"])
        self.assertEqual(
            arguments.kwargs["logo_ink"], THEMES["default_light"].ink
        )
        self.assertNotIn(FIELDS["smtp_password"], arguments.args[3])
        self.assertTrue(
            any(event.title == "Webcam capture" for event in self.model.events)
        )
        callback(None, "timeout")
        self.submit.assert_called_once()

    def test_notification_completion_follows_capture_and_mail(self) -> None:
        """
        Release the incident only after its mail job terminates.

        :return: None.
        :rtype: None
        """

        finished = QSignalSpy(self.notifications.alarm_finished)
        self.expire()
        incident = self.model.incidents.current
        self.assertIsNotNone(incident)
        assert incident is not None
        self.assertEqual(finished.count(), 0)
        self.submit.assert_not_called()
        self.capture.call_args.args[0](None, "permission")
        self.assertEqual(
            self.submit.call_args.kwargs["token"], incident.identifier
        )
        self.assertEqual(finished.count(), 0)
        self.mail.job_completed.emit(incident.identifier, False, "timeout")
        self.assertEqual(finished.at(0), [incident.identifier])

    def test_configuration_failure_during_capture_blocks_submission(
        self,
    ) -> None:
        """
        Do not send after authenticated settings become unavailable.

        :return: None.
        :rtype: None
        """

        self.expire()
        self.store.failed = True
        with self.assertLogs(
            "presentation.controllers.notifications", "ERROR"
        ):
            self.capture.call_args.args[0](None, "permission")
        self.submit.assert_not_called()
        self.assertEqual(self.status.at(self.status.count() - 1)[2], False)

    def test_save_failure_blocks_capture_and_submission(self) -> None:
        """
        Flush edits through the shared writer before touching hardware.

        :return: None.
        :rtype: None
        """

        self.model.save_rule(grace_seconds=1, email=True, webcam=True)
        self.model.simulate("usb")
        self.writer.edit(smtp={**FIELDS, "smtp_host": "pending.example.com"})
        with (
            patch.object(self.store, "update", side_effect=OSError),
            self.assertLogs(level="ERROR"),
        ):
            advance_countdown(self.model)
        self.capture.assert_not_called()
        self.submit.assert_not_called()
        self.assertTrue(self.store.failed)

    def test_incomplete_settings_fail_without_capture(self) -> None:
        """
        Explicitly report invalid settings instead of silent success.

        :return: None.
        :rtype: None
        """

        self.writer.edit(smtp={**FIELDS, "smtp_password": ""})
        with self.assertLogs(
            "presentation.controllers.notifications", "ERROR"
        ):
            self.expire()
        self.capture.assert_not_called()
        self.submit.assert_not_called()
        self.assertEqual(self.status.at(self.status.count() - 1)[2], False)

    def test_without_webcam_submits_once_and_records_transport_outcome(
        self,
    ) -> None:
        """
        Distinguish SMTP acceptance from confirmed final delivery.

        :return: None.
        :rtype: None
        """

        self.expire(webcam=False)
        self.capture.assert_not_called()
        self.submit.assert_called_once()
        self.assertIsNone(self.submit.call_args.kwargs["photo"])
        with self.assertLogs(
            "presentation.controllers.notifications", "INFO"
        ) as logs:
            self.mail.completed.emit("alarm", True, "accepted")
        self.assertIn("delivery_confirmed=False", str(logs.output))
        self.assertNotIn(FIELDS["smtp_password"], str(logs.output))
        self.assertTrue(self.status.at(self.status.count() - 1)[2])
        self.assertIn("unconfirmed", self.model.events[-1].detail)
        self.assertFalse(self.model.events[-1].alert)

    def test_shutdown_rejects_late_capture_and_completion(self) -> None:
        """
        Stop both dependencies and prevent mail or history after exit.

        :return: None.
        :rtype: None
        """

        self.expire()
        callback = self.capture.call_args.args[0]
        count = len(self.model.events)
        statuses = self.status.count()
        with (
            patch.object(self.camera, "stop") as camera_stop,
            patch.object(self.mail, "stop") as mail_stop,
        ):
            self.notifications.stop()
            self.notifications.stop()
            camera_stop.assert_called_once()
            mail_stop.assert_called_once()
        callback(None, "timeout")
        self.mail.completed.emit("alarm", True, "accepted")
        self.submit.assert_not_called()
        self.assertEqual(len(self.model.events), count)
        self.assertEqual(self.status.count(), statuses)

    def test_manual_tests_use_explicit_controls_without_camera(self) -> None:
        """
        Keep test messages and consent feedback in the same module.

        :return: None.
        :rtype: None
        """

        self.notifications.test("test", FIELDS)
        self.capture.assert_not_called()
        self.submit.assert_called_once()
        self.assertEqual(self.submit.call_args.args[0], "test")
        self.assertIn("not a security alert", self.submit.call_args.args[3])
        self.camera.permission_changed.emit(False)
        self.assertEqual(self.status.at(self.status.count() - 1)[0], "camera")
        self.assertIn(
            "Camera access not granted",
            self.status.at(self.status.count() - 1)[1],
        )
        with self.assertRaises(ValueError):
            self.notifications.test("alarm", FIELDS)

    def test_test_email_uses_short_server_confirmation(self) -> None:
        """
        Confirm SMTP acceptance without a redundant delivery disclaimer.

        :return: None.
        :rtype: None
        """

        self.mail.completed.emit("test", True, "accepted")
        self.assertEqual(
            self.status.at(self.status.count() - 1)[1],
            "Email accepted by SMTP server.",
        )
