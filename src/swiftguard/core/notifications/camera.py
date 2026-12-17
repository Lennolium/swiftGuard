#!/usr/bin/env python3

"""
notifications/camera.py: Capture one consented alarm photo without
storing files.

Adapt the legacy Qt capture session, replacing nested loops and disk
polling with signals, bounded image encoding and an absolute deadline.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import logging
from collections.abc import Callable

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QCameraPermission,
    QCoreApplication,
    QIODevice,
    QObject,
    QPermission,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QImage, QImageWriter
from PySide6.QtMultimedia import (
    QCamera,
    QImageCapture,
    QMediaCaptureSession,
    QMediaDevices,
)


class CameraService(QObject):
    """
    Capture in memory only after permission and an expired incident.
    """

    permission_changed = Signal(bool)

    def __init__(
        self,
        parent: QObject,
    ) -> None:
        """
        Prepare timers without activating or enumerating a camera.

        :param parent: Owning controller.
        :type parent: QObject
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.camera: QCamera | None = None
        self.session: QMediaCaptureSession | None = None
        self.image_capture: QImageCapture | None = None
        self.callback: Callable[[bytes | None, str], None] | None = None
        self.permission_pending = False
        self.closed = False
        self.capture_id = -1
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setInterval(6000)
        self.deadline.timeout.connect(lambda: self.finish(None, "timeout"))
        self.warmup = QTimer(self)
        self.warmup.setSingleShot(True)
        self.warmup.setInterval(800)
        self.warmup.timeout.connect(self.capture)

    def permitted(self) -> bool:
        """
        Query OS camera consent without showing a permission prompt.

        :return: Whether access is explicitly granted.
        :rtype: bool
        """

        app = QCoreApplication.instance()
        if app is None:
            raise RuntimeError("Qt application unavailable for camera access")
        return (
            app.checkPermission(QCameraPermission())
            == Qt.PermissionStatus.Granted
        )

    def request_permission(self) -> None:
        """
        Check consent after opt-in or at startup, never during an alarm.

        :return: None.
        :rtype: None
        """

        if self.closed or self.permission_pending:
            return
        app = QCoreApplication.instance()
        if app is None:
            raise RuntimeError("Qt application unavailable for camera access")
        status = app.checkPermission(QCameraPermission())
        if status != Qt.PermissionStatus.Undetermined:
            self.permission_changed.emit(status == Qt.PermissionStatus.Granted)
            return
        self.permission_pending = True
        app.requestPermission(
            QCameraPermission(), self, self.permission_result
        )

    def permission_result(
        self,
        permission: QPermission,
    ) -> None:
        """
        Report consent without resetting denied OS permissions.

        :param permission: Completed OS permission request.
        :type permission: QPermission
        :return: None.
        :rtype: None
        """

        self.permission_pending = False
        if not self.closed:
            self.permission_changed.emit(
                permission.status() == Qt.PermissionStatus.Granted
            )

    def take_photo(
        self,
        callback: Callable[[bytes | None, str], None],
    ) -> None:
        """
        Warm up the built-in or default camera with bounded latency.

        :param callback: Receive JPEG bytes or an explicit failure code.
        :type callback: Callable[[bytes or None, str], None]
        :return: None.
        :rtype: None
        """

        if self.closed or self.callback is not None:
            logging.getLogger(__name__).error("Camera capture is unavailable")
            callback(None, "busy")
            return
        if not self.permitted():
            logging.getLogger(__name__).warning(
                "Camera permission not granted"
            )
            callback(None, "permission")
            return
        devices = QMediaDevices.videoInputs()
        device = next(
            (
                device
                for device in devices
                if any(
                    name in device.description().casefold()
                    for name in ("facetime", "isight")
                )
            ),
            QMediaDevices.defaultVideoInput(),
        )
        if device.isNull():
            logging.getLogger(__name__).error("No camera available")
            callback(None, "unavailable")
            return
        self.callback = callback
        logging.getLogger(__name__).info("Alarm camera capture started")
        self.capture_id = -1
        self.camera = QCamera(device, self)
        self.session = QMediaCaptureSession(self)
        self.session.setCamera(self.camera)
        self.image_capture = QImageCapture(self)
        self.session.setImageCapture(self.image_capture)
        self.image_capture.readyForCaptureChanged.connect(self.ready)
        self.image_capture.imageCaptured.connect(self.captured)
        self.image_capture.errorOccurred.connect(
            lambda *_: self.finish(None, "capture")
        )
        self.camera.errorOccurred.connect(
            lambda *_: self.finish(None, "camera")
        )
        self.deadline.start()
        self.camera.start()

    def ready(
        self,
        ready: bool,
    ) -> None:
        """
        Allow exposure warm-up once the image capture reports ready.

        :param ready: Camera capture readiness.
        :type ready: bool
        :return: None.
        :rtype: None
        """

        if (
            ready
            and self.callback
            and self.capture_id < 0
            and not self.warmup.isActive()
        ):
            self.warmup.start()

    def capture(self) -> None:
        """
        Capture one image in memory without creating a photo file.

        :return: None.
        :rtype: None
        """

        if (
            self.image_capture is not None
            and self.callback is not None
            and self.image_capture.isReadyForCapture()
        ):
            self.capture_id = self.image_capture.capture()
            if self.capture_id < 0:
                self.finish(None, "capture")

    def captured(
        self,
        identifier: int,
        image: QImage,
    ) -> None:
        """
        Encode a bounded JPEG and release camera resources immediately.

        :param identifier: Current image capture request.
        :type identifier: int
        :param image: Captured in-memory image.
        :type image: QImage
        :return: None.
        :rtype: None
        """

        if identifier != self.capture_id or self.callback is None:
            return
        encoded = QByteArray()
        buffer = QBuffer(encoded)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        scaled = image.scaled(
            1280,
            720,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        logging.getLogger(__name__).debug(
            f"Camera frame: {image.width()}x{image.height()}; "
            f"encoded image: {scaled.width()}x{scaled.height()}"
        )
        writer = QImageWriter(buffer, QByteArray(b"jpeg"))
        writer.setQuality(80)
        saved = writer.write(scaled)
        buffer.close()
        if not saved or not 0 < encoded.size() <= 2 * 1024 * 1024:
            self.finish(None, "encoding")
        else:
            self.finish(bytes(encoded.data()), "captured")

    def finish(
        self,
        photo: bytes | None,
        result: str,
    ) -> None:
        """
        Stop capture and deliver one result without retaining JPEG data.

        :param photo: Bounded JPEG bytes on success.
        :type photo: bytes or None
        :param result: Sanitized capture outcome.
        :type result: str
        :return: None.
        :rtype: None
        """

        callback = self.callback
        self.callback = None
        self.deadline.stop()
        self.warmup.stop()
        if self.camera:
            self.camera.errorOccurred.disconnect()
            self.camera.stop()
            self.camera.deleteLater()
        if self.session:
            self.session.deleteLater()
        if self.image_capture:
            self.image_capture.readyForCaptureChanged.disconnect()
            self.image_capture.imageCaptured.disconnect()
            self.image_capture.errorOccurred.disconnect()
            self.image_capture.deleteLater()
        self.camera = None
        self.session = None
        self.image_capture = None
        if callback is not None and not self.closed:
            if photo is None:
                logging.getLogger(__name__).error(
                    f"Camera capture failed: {result}"
                )
            else:
                logging.getLogger(__name__).info(
                    "Alarm camera capture completed"
                )
            callback(photo, result)

    def stop(self) -> None:
        """
        Cancel capture on application exit without sending a late email.

        :return: None.
        :rtype: None
        """

        self.closed = True
        self.finish(None, "cancelled")
