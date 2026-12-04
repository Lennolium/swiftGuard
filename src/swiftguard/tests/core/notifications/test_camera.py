#!/usr/bin/env python3

"""
notifications/test_camera.py: Verify consented, bounded in-memory alarm
capture.

Do not access real cameras or request OS consent during automated tests.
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
from dataclasses import replace
from itertools import product
from pathlib import Path
from typing import ClassVar
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from core.notifications.camera import CameraService
from core.notifications.mail import deliver, render_templates
from core.storage.settings import ConfigurationStore
from presentation.window import SwiftGuardWindow
from tests.core.notifications.test_mail import FIELDS
from tests.core.storage.test_settings import MemoryPasswords
from tests.support.timing import Clock, advance_countdown


class CameraTests(unittest.TestCase):
    """
    Check failure paths and capture-to-email without hardware access.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse the Qt application without opening a camera.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def test_permission_failure_never_enumerates_camera(self) -> None:
        """
        Report denied consent instead of prompting during an alarm.

        :return: None.
        :rtype: None
        """

        service = CameraService(self.app)
        callback = Mock()
        try:
            with (
                patch.object(service, "permitted", return_value=False),
                patch(
                    "core.notifications.camera.QMediaDevices.videoInputs"
                ) as devices,
                self.assertLogs("core.notifications.camera", level="WARNING"),
            ):
                service.take_photo(callback)
            callback.assert_called_once_with(None, "permission")
            devices.assert_not_called()
            self.assertIsNone(service.camera)
        finally:
            service.stop()

    def test_startup_checks_only_saved_webcam_opt_in(self) -> None:
        """
        Persist denial without camera access or changing other rules.

        :return: None.
        :rtype: None
        """

        for language, (enabled, result) in product(
            ("en", "de"),
            ((False, None), (True, True), (True, False), (True, None)),
        ):
            with (
                self.subTest(
                    language=language, enabled=enabled, result=result
                ),
                tempfile.TemporaryDirectory() as directory,
            ):
                passwords = MemoryPasswords()
                path = Path(directory) / "settings.enc"
                store = ConfigurationStore(path, passwords)
                store.update(
                    preferences=replace(store.preferences, language=language),
                    rule=replace(
                        store.preferences.rule,
                        webcam=enabled,
                        email=True,
                    ),
                )

                def check(
                    service: CameraService, outcome: bool | None = result
                ) -> None:
                    """
                    Deliver an inert synthetic permission result.

                    :param service: Camera receiving the result.
                    :type service: CameraService
                    :param outcome: Synthetic authorization outcome.
                    :type outcome: bool or None
                    :return: None.
                    :rtype: None
                    """

                    if outcome is not None:
                        service.permission_changed.emit(outcome)

                with (
                    patch.object(
                        CameraService,
                        "request_permission",
                        autospec=True,
                        side_effect=check,
                    ) as request,
                    patch.object(CameraService, "take_photo") as capture,
                    patch(
                        "core.protection.observation.ObservationController.start"
                    ),
                    patch("presentation.app.session.GlobalHotkeys.start"),
                    patch(
                        "presentation.app.session.ProtectionSession._probe_helper"
                    ),
                ):
                    window = SwiftGuardWindow(
                        configuration_store=store, monitoring=True
                    )
                    try:
                        self.assertEqual(request.call_count, int(enabled))
                        window.session.start()
                        self.assertEqual(request.call_count, int(enabled))
                        capture.assert_not_called()
                        if enabled and result is None:
                            window.session.camera.permission_changed.emit(
                                False
                            )
                        expected = enabled and result is True
                        self.assertEqual(
                            window.rule_webcam.isChecked(), expected
                        )
                        self.assertEqual(window.model.rule.webcam, expected)
                        self.assertEqual(
                            store.preferences.rule.webcam, expected
                        )
                        self.assertTrue(store.preferences.rule.email)
                        if enabled and result is not True:
                            self.assertEqual(
                                window.camera_status.text(),
                                (
                                    "Camera access not granted. Enable it "
                                    "in macOS Privacy settings."
                                    if language == "en"
                                    else "Kamerazugriff nicht erlaubt. In den "
                                    "macOS-Datenschutzeinstellungen "
                                    "aktivieren."
                                ),
                            )
                    finally:
                        window.close()
                        window.deleteLater()

    def test_photo_encoding_and_capture_id_are_bounded(self) -> None:
        """
        Ignore stale captures and encode one scaled JPEG in memory.

        :return: None.
        :rtype: None
        """

        service = CameraService(self.app)
        callback = Mock()
        service.callback = callback
        service.capture_id = 7
        image = QImage(1600, 900, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.blue)
        service.captured(6, image)
        callback.assert_not_called()
        service.captured(7, image)
        photo, result = callback.call_args.args
        self.assertEqual(result, "captured")
        self.assertTrue(photo.startswith(b"\xff\xd8"))
        self.assertLessEqual(len(photo), 2 * 1024 * 1024)
        decoded = QImage.fromData(photo)
        self.assertLessEqual(decoded.width(), 1280)
        self.assertLessEqual(decoded.height(), 720)
        self.assertIsNone(service.callback)
        service.captured(7, image)
        callback.assert_called_once()
        service.stop()

    def test_native_frame_geometry_survives_jpeg_encoding(self) -> None:
        """
        Preserve square markers across native frame aspect ratios.

        :return: None.
        :rtype: None
        """

        for width, height in (
            (1600, 1200),
            (1920, 1080),
            (900, 1600),
            (800, 800),
        ):
            with self.subTest(size=(width, height)):
                source = QImage(width, height, QImage.Format.Format_RGB32)
                source.fill("white")
                painter = QPainter(source)
                painter.fillRect(
                    (width - 400) // 2,
                    (height - 400) // 2,
                    400,
                    400,
                    QColor("black"),
                )
                painter.end()
                service = CameraService(self.app)
                callback = Mock()
                service.callback = callback
                service.capture_id = 7
                service.captured(7, source)
                photo, result = callback.call_args.args
                self.assertEqual(result, "captured")
                encoded = QImage.fromData(photo)
                self.assertFalse(encoded.isNull())
                self.assertLessEqual(encoded.width(), 1280)
                self.assertLessEqual(encoded.height(), 720)
                self.assertLessEqual(
                    abs(encoded.width() * height - encoded.height() * width),
                    max(width, height),
                )
                marker_width = sum(
                    encoded.pixelColor(x, encoded.height() // 2).lightness()
                    < 80
                    for x in range(encoded.width())
                )
                marker_height = sum(
                    encoded.pixelColor(encoded.width() // 2, y).lightness()
                    < 80
                    for y in range(encoded.height())
                )
                self.assertLessEqual(abs(marker_width - marker_height), 1)
                service.stop()

    def test_capture_lifecycle_uses_memory_and_stops_camera(self) -> None:
        """
        Prefer the built-in device and release a completed Qt session.

        :return: None.
        :rtype: None
        """

        service = CameraService(self.app)
        callback = Mock()
        external = Mock()
        external.description.return_value = "USB webcam"
        built_in = Mock()
        built_in.description.return_value = "FaceTime HD Camera"
        built_in.isNull.return_value = False
        camera = Mock()
        capture = Mock()
        capture.capture.return_value = 7
        capture.isReadyForCapture.return_value = True
        session = Mock()
        try:
            with (
                patch.object(service, "permitted", return_value=True),
                patch(
                    "core.notifications.camera.QMediaDevices.videoInputs",
                    return_value=[external, built_in],
                ),
                patch(
                    "core.notifications.camera.QMediaDevices.defaultVideoInput"
                ),
                patch(
                    "core.notifications.camera.QCamera", return_value=camera
                ) as factory,
                patch(
                    "core.notifications.camera.QImageCapture",
                    return_value=capture,
                ),
                patch(
                    "core.notifications.camera.QMediaCaptureSession",
                    return_value=session,
                ),
            ):
                service.take_photo(callback)
            factory.assert_called_once_with(built_in, service)
            session.setCamera.assert_called_once_with(camera)
            session.setImageCapture.assert_called_once_with(capture)
            capture.setResolution.assert_not_called()
            camera.start.assert_called_once()
            self.assertTrue(service.deadline.isActive())
            capture.capture.assert_not_called()
            service.ready(True)
            self.assertTrue(service.warmup.isActive())
            self.assertEqual(service.warmup.interval(), 800)
            service.warmup.stop()
            service.capture()
            capture.capture.assert_called_once_with()
            capture.captureToFile.assert_not_called()
            image = QImage(16, 9, QImage.Format.Format_RGB32)
            image.fill(Qt.GlobalColor.blue)
            service.captured(7, image)
            callback.assert_called_once()
            self.assertEqual(callback.call_args.args[1], "captured")
            camera.stop.assert_called_once()
            camera.deleteLater.assert_called_once()
            session.deleteLater.assert_called_once()
            capture.deleteLater.assert_called_once()
            self.assertFalse(service.deadline.isActive())
            self.assertIsNone(service.camera)
        finally:
            service.stop()

    def test_permission_callback_reports_denial_and_ignores_exit(self) -> None:
        """
        Surface denied consent without resetting it or late UI updates.

        :return: None.
        :rtype: None
        """

        service = CameraService(self.app)
        notified = Mock()
        service.permission_changed.connect(notified)
        service.permission_pending = True
        service.permission_result(
            Mock(status=Mock(return_value=Qt.PermissionStatus.Denied))
        )
        notified.assert_called_once_with(False)
        self.assertFalse(service.permission_pending)
        service.stop()
        service.permission_result(
            Mock(status=Mock(return_value=Qt.PermissionStatus.Granted))
        )
        notified.assert_called_once_with(False)

    def test_permission_request_distinguishes_existing_and_new_consent(
        self,
    ) -> None:
        """
        Prompt only for undecided consent and report known decisions.

        :return: None.
        :rtype: None
        """

        for status in (
            Qt.PermissionStatus.Granted,
            Qt.PermissionStatus.Denied,
            Qt.PermissionStatus.Undetermined,
        ):
            with self.subTest(status=status):
                service = CameraService(self.app)
                notified = Mock()
                service.permission_changed.connect(notified)
                application = Mock()
                application.checkPermission.return_value = status
                with patch(
                    "core.notifications.camera.QCoreApplication.instance",
                    return_value=application,
                ):
                    service.request_permission()
                if status == Qt.PermissionStatus.Undetermined:
                    application.requestPermission.assert_called_once()
                    self.assertTrue(service.permission_pending)
                    notified.assert_not_called()
                    service.permission_result(
                        Mock(
                            status=Mock(
                                return_value=Qt.PermissionStatus.Granted
                            )
                        )
                    )
                    notified.assert_called_once_with(True)
                else:
                    application.requestPermission.assert_not_called()
                    notified.assert_called_once_with(
                        status == Qt.PermissionStatus.Granted
                    )
                service.stop()

    def test_timeout_busy_and_exit_do_not_keep_capture_alive(self) -> None:
        """
        Bound pending captures and suppress late results after exit.

        :return: None.
        :rtype: None
        """

        service = CameraService(self.app)
        original = Mock()
        service.callback = original
        rejected = Mock()
        with self.assertLogs("core.notifications.camera", level="ERROR"):
            service.take_photo(rejected)
            service.finish(None, "timeout")
        rejected.assert_called_once_with(None, "busy")
        original.assert_called_once_with(None, "timeout")
        self.assertFalse(service.deadline.isActive())
        self.assertFalse(service.warmup.isActive())
        original.reset_mock()
        service.callback = original
        service.stop()
        original.assert_not_called()

    def test_alarm_capture_follows_expiry_and_sends_failure_explicitly(
        self,
    ) -> None:
        """
        Do not capture on detection or defusal, but only on expiry.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(developer_mode=True, monitoring=False)
        try:
            window.languages.set_language("en")
            for name, value in FIELDS.items():
                if name != "smtp_security":
                    getattr(window, name).setText(value)
            window.model.save_rule(webcam=True, email=True, grace_seconds=1)
            window.model.incidents._clock = Clock()
            with (
                patch.object(window.session.camera, "take_photo") as capture,
                patch.object(window.session.mail, "submit") as submit,
            ):
                window.model.simulate("usb")
                window.model.incidents.tick()
                capture.assert_not_called()
                window.model.defuse()
                advance_countdown(window.model)
                capture.assert_not_called()
                window.model.simulate("usb")
                advance_countdown(window.model)
                capture.assert_called_once()
                submit.assert_not_called()
                callback = capture.call_args.args[0]
                callback(None, "permission")
                submit.assert_called_once()
                self.assertIsNone(submit.call_args.kwargs["photo"])
                self.assertIn(
                    "Webcam photo: Enabled (photo unavailable)",
                    submit.call_args.args[3],
                )
                self.assertIn(
                    "swiftGuard",
                    submit.call_args.kwargs["html"],
                )
        finally:
            window.close()
            window.deleteLater()

    def test_capture_reaches_mime_with_proportional_inline_image(self) -> None:
        """
        Pass a synthetic native frame through alarm rendering and MIME.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(developer_mode=True, monitoring=False)
        try:
            window.languages.set_language("en")
            for name, value in FIELDS.items():
                if name != "smtp_security":
                    getattr(window, name).setText(value)
            window.model.save_rule(webcam=True, email=True, grace_seconds=0)
            with (
                patch.object(window.session.camera, "take_photo") as capture,
                patch.object(window.session.mail, "submit") as submit,
            ):
                window.model.simulate("usb")
                service = CameraService(self.app)
                service.callback = capture.call_args.args[0]
                service.capture_id = 7
                image = QImage(1600, 1200, QImage.Format.Format_RGB32)
                image.fill(Qt.GlobalColor.blue)
                service.captured(7, image)
                service.stop()
                submit.assert_called_once()
                arguments = submit.call_args
                photo = arguments.kwargs["photo"]
                encoded = QImage.fromData(photo)
                self.assertEqual(
                    (encoded.width(), encoded.height()), (632, 474)
                )
                with patch("smtplib.SMTP") as factory:
                    smtp = factory.return_value.__enter__.return_value
                    smtp.send_message.return_value = {}
                    self.assertTrue(
                        deliver(
                            arguments.args[1],
                            arguments.args[2],
                            arguments.args[3],
                            connection_only=False,
                            html=arguments.kwargs["html"],
                            photo=photo,
                        )
                    )
                message = smtp.send_message.call_args.args[0]
                self.assertEqual(
                    message.get_content_type(), "multipart/alternative"
                )
                self.assertEqual(
                    message.get_body(
                        preferencelist=("plain",)
                    ).get_content_type(),
                    "text/plain",
                )
                html = message.get_body(preferencelist=("html",)).get_content()
                photo_tag = html.split('<img class="alarm-photo"', 1)[1]
                self.assertIn('width="632"', photo_tag.split(">", 1)[0])
                self.assertNotIn('height="', photo_tag.split(">", 1)[0])
                attachment = next(
                    part
                    for part in message.walk()
                    if part["Content-ID"] == "<swiftguard-photo>"
                )
                self.assertEqual(attachment.get_payload(decode=True), photo)
        finally:
            window.close()
            window.deleteLater()

    def test_invalid_photo_is_reported_without_blocking_alarm_mail(
        self,
    ) -> None:
        """
        Report preparation failure and still submit the alarm.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(developer_mode=True, monitoring=False)
        try:
            window.languages.set_language("en")
            for name, value in FIELDS.items():
                if name != "smtp_security":
                    getattr(window, name).setText(value)
            window.model.save_rule(webcam=True, email=True, grace_seconds=0)
            with (
                patch.object(window.session.camera, "take_photo") as capture,
                patch.object(window.session.mail, "submit") as submit,
            ):
                window.model.simulate("usb")
                with self.assertLogs(
                    "presentation.controllers.notifications", "ERROR"
                ):
                    capture.call_args.args[0](b"invalid", "captured")
                submit.assert_called_once()
                self.assertIsNone(submit.call_args.kwargs["photo"])
                self.assertIn(
                    "Webcam photo: Enabled (photo unavailable)",
                    submit.call_args.args[3],
                )
                self.assertTrue(
                    any(
                        event.title == "Webcam capture"
                        for event in window.model.events
                    )
                )
        finally:
            window.close()
            window.deleteLater()

    def test_templates_escape_device_text_without_remote_tracking(
        self,
    ) -> None:
        """
        Preserve legacy mail structure while escaping device HTML.

        :return: None.
        :rtype: None
        """

        values = dict.fromkeys(
            (
                "info_heading",
                "info_origin",
                "info_interface",
                "info_bold",
                "info_date",
                "info_time",
                "info_device",
                "info_action",
                "info_counter_measure",
                "info_status",
                "info_photo",
            ),
            "fixture",
        )
        values["info_device"] = '<img src="https://attacker.invalid/track">'
        plain, rich = render_templates(values, photo=True)
        self.assertIn(values["info_device"], plain)
        self.assertNotIn(values["info_device"], rich)
        self.assertIn("&lt;img", rich)
        self.assertIn("cid:swiftguard-photo", rich)
        self.assertNotIn("<script>", rich)
        self.assertNotIn("raw.githubusercontent.com", rich)
        self.assertIn("Event details", plain)
        self.assertIn('src="cid:swiftguard-logo"', rich)
        self.assertIn("Lennart", rich)


if __name__ == "__main__":
    unittest.main()
