#!/usr/bin/env python3

"""
controllers/notifications.py: Coordinate alarm and test
notifications.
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
import logging
from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import QObject, Signal

from core.notifications.camera import CameraService
from core.notifications.mail import (
    MailService,
    prepare_photo,
    render_templates,
    validated_smtp,
)
from core.protection.incident import Incident
from core.protection.model import Event, ProtectionModel
from core.storage.preference_writer import PreferenceWriter
from presentation.i18n import (
    QT_TRANSLATE_NOOP,
    LanguageManager,
    display,
    translate,
)
from presentation.styling.themes import Theme

LOGGER = logging.getLogger(__name__)

_ALARM_LABELS = {
    "live_test": (
        QT_TRANSLATE_NOOP("swiftGuard", "swiftGuard: Live developer test"),
        QT_TRANSLATE_NOOP(
            "swiftGuard", "Developer test · real helper actions"
        ),
    ),
    "simulation": (
        QT_TRANSLATE_NOOP("swiftGuard", "swiftGuard: Simulation alarm"),
        QT_TRANSLATE_NOOP("swiftGuard", "Developer simulation"),
    ),
    "incident": (
        QT_TRANSLATE_NOOP("swiftGuard", "swiftGuard: Protection alarm"),
        QT_TRANSLATE_NOOP("swiftGuard", "Monitored change"),
    ),
}


def _alarm_photo(
    photo: bytes | None,
    result: str,
) -> tuple[bytes | None, tuple[int, int], str]:
    """
    Prepare an optional image; mail does not depend on capture.

    :param photo: Captured image bytes, if available.
    :type photo: bytes or None
    :param result: Camera outcome before encoding.
    :type result: str
    :return: Optional attachment, template dimensions and outcome.
    :rtype: tuple[bytes | None, tuple[int, int], str]
    """

    if photo is not None:
        try:
            encoded, size = prepare_photo(photo)
            return encoded, size, result
        except ValueError:
            LOGGER.error(
                "Email photo preparation failed; sending without photo"
            )
            result = "encoding"
    return None, (1280, 720), result


class Notifications(QObject):
    """
    Own rendering, photo capture, transport outcomes and cancellation.
    """

    status_changed = Signal(str, str, object)
    alarm_finished = Signal(str)

    def __init__(
        self,
        model: ProtectionModel,
        preferences: PreferenceWriter,
        mail: MailService,
        camera: CameraService,
        languages: LanguageManager,
        theme: Callable[[], Theme],
        parent: QObject | None = None,
    ) -> None:
        """
        Connect expired incidents without depending on settings widgets.

        :param model: Incident source and event-history owner.
        :type model: ProtectionModel
        :param preferences: Shared authenticated preference writer.
        :type preferences: PreferenceWriter
        :param mail: Bounded asynchronous SMTP transport.
        :type mail: MailService
        :param camera: Consented bounded in-memory photo capture.
        :type camera: CameraService
        :param languages: Current resolved UI language.
        :type languages: LanguageManager
        :param theme: Current palette provider for embedded email logos.
        :type theme: Callable[[], Theme]
        :param parent: Optional Qt lifetime owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self._model = model
        self._preferences = preferences
        self._mail = mail
        self._camera = camera
        self._languages = languages
        self._theme = theme
        self._closed = False
        self._shred_snapshot: tuple[str, bool, int] | None = None
        model.incidents.started.connect(self._incident_started)
        model.notification_requested.connect(self.notify)
        mail.completed.connect(self._completed)
        mail.job_completed.connect(self._alarm_finished)
        camera.permission_changed.connect(self._permission_changed)

    def test(
        self,
        kind: str,
        fields: dict[str, str],
    ) -> None:
        """
        Submit an explicit SMTP test without photos or helper actions.

        :param kind: Connection-only or test-message request.
        :type kind: str
        :param fields: Editable SMTP controls, not persisted here.
        :type fields: dict[str, str]
        :return: None.
        :rtype: None
        """

        if kind not in ("connection", "test"):
            raise ValueError("Unsupported SMTP test kind")
        if self._closed:
            return
        if self._model.configuration_error:
            self._completed(kind, False, "configuration")
            return
        self.status_changed.emit(
            kind,
            QT_TRANSLATE_NOOP("swiftGuard", "Contacting SMTP server…"),
            None,
        )
        subject = translate("swiftGuard", "swiftGuard: Test email")
        stamp = datetime.now().astimezone()
        body, rich = render_templates(
            {
                "info_heading": subject,
                "info_origin": translate(
                    "swiftGuard", "This is a test email."
                ),
                "info_interface": "SMTP",
                "info_bold": translate(
                    "swiftGuard",
                    "No security incident triggered this message.",
                ),
                "info_date": stamp.strftime("%Y-%m-%d"),
                "info_time": stamp.strftime("%H:%M:%S %Z"),
                "info_device": "SMTP",
                "info_action": translate("swiftGuard", "Test connection"),
                "info_counter_measure": translate("swiftGuard", "Log only"),
            },
            language=self._languages.language or "en",
            scenario="test",
        )
        theme = self._theme()
        self._mail.submit(
            kind,
            dict(fields),
            subject,
            body,
            html=rich,
            logo_ink=theme.ink,
            logo_accent=theme.accent,
        )

    def _incident_started(
        self,
        incident: Incident,
    ) -> None:
        """
        Capture shredding enablement and count, never target paths.

        :param incident: Newly created immutable incident.
        :type incident: Incident
        :return: None.
        :rtype: None
        """

        self._shred_snapshot = (
            incident.identifier,
            self._preferences.preferences.shred_enabled,
            len(self._preferences.preferences.shred_paths),
        )

    def _shred_summary(
        self,
        incident_id: str,
    ) -> tuple[bool, int]:
        """
        Describe the shredding selection without exposing paths.

        :param incident_id: Incident owning the captured selection.
        :type incident_id: str
        :return: Captured enablement and target count, or false/zero.
        :rtype: tuple[bool, int]
        """

        snapshot = self._shred_snapshot
        if snapshot is None or snapshot[0] != incident_id:
            return False, 0
        return snapshot[1], snapshot[2]

    def _alarm_fields(
        self,
        incident_id: str,
    ) -> dict[str, str] | None:
        """
        Validate saved settings before any camera or mail work.

        :param incident_id: Notification to finish if validation fails.
        :type incident_id: str
        :return: Verified SMTP fields, or None after reporting failure.
        :rtype: dict[str, str] or None
        """

        if not self._preferences.flush() or self._model.configuration_error:
            LOGGER.error(
                "Alarm notification blocked: configuration verification failed"
            )
        else:
            fields = self._preferences.preferences.smtp
            try:
                validated_smtp(fields)
                return fields
            except (ValueError, KeyError):
                LOGGER.error(
                    "Alarm email cannot be sent: "
                    "SMTP configuration is incomplete"
                )
        self._completed("alarm", False, "configuration")
        self.alarm_finished.emit(incident_id)
        return None

    def _alarm_scenario(
        self,
        event: Event,
        incident: Incident | None,
        simulation: bool,
    ) -> str:
        """
        Match simulated live actions to their original incident.

        :param event: Event to describe in the notification.
        :type event: Event
        :param incident: Current incident, if any.
        :type incident: Incident or None
        :param simulation: Whether this was a developer-generated event.
        :type simulation: bool
        :return: Template scenario for this event.
        :rtype: str
        """

        response = self._model.local_response
        if (
            simulation
            and response is not None
            and incident is not None
            and response.request.incident.identifier == incident.identifier
            and response.request.incident.event == event
            and response.request.live_test
        ):
            return "live_test"
        return "simulation" if simulation else "incident"

    def notify(
        self,
        event: Event,
        simulation: bool,
    ) -> None:
        """
        Snapshot verified settings and send one expired incident.

        :param event: Original trigger with its immutable response rule.
        :type event: Event
        :param simulation: Explicit developer-generated incident marker.
        :type simulation: bool
        :return: None.
        :rtype: None
        """

        if self._closed:
            return
        incident = self._model.incidents.current
        incident_id = (
            incident.identifier
            if incident is not None and incident.event == event
            else ""
        )
        shred_enabled, shred_count = self._shred_summary(incident_id)
        fields = self._alarm_fields(incident_id)
        if fields is None:
            return
        scenario = self._alarm_scenario(event, incident, simulation)
        subject_key, origin_key = _ALARM_LABELS[scenario]
        subject = translate("swiftGuard", subject_key)
        self.status_changed.emit(
            "alarm",
            QT_TRANSLATE_NOOP("swiftGuard", "Alarm email queued."),
            None,
        )
        stamp = event.time.astimezone()
        language = self._languages.language or "en"
        theme = self._theme()
        values = {
            "info_heading": subject,
            "info_origin": translate("swiftGuard", origin_key),
            "info_interface": translate("swiftGuard", event.sensor),
            "info_bold": translate("swiftGuard", event.title),
            "info_date": stamp.strftime("%Y-%m-%d"),
            "info_time": stamp.strftime("%H:%M:%S %Z"),
            "info_device": display(event.detail),
            "info_action": translate("swiftGuard", event.title),
            "info_counter_measure": translate(
                "swiftGuard", event.rule.action if event.rule else "Log only"
            ),
        }
        submitted = False

        def submit_photo(
            photo: bytes | None,
            result: str,
        ) -> None:
            """
            Finish once after capture, respecting shutdown and failures.

            :param photo: In-memory JPEG or explicit capture failure.
            :type photo: bytes or None
            :param result: Sanitized camera result.
            :type result: str
            :return: None.
            :rtype: None
            """

            nonlocal submitted
            if self._closed or submitted:
                return
            submitted = True
            store = self._model.configuration_store
            if self._model.configuration_error or (
                store is not None and store.failed
            ):
                LOGGER.error(
                    "Alarm notification blocked after capture: "
                    "configuration verification failed"
                )
                self._completed("alarm", False, "configuration")
                self.alarm_finished.emit(incident_id)
                return
            photo, photo_size, result = _alarm_photo(photo, result)
            photo_status = (
                QT_TRANSLATE_NOOP("swiftGuard", "Webcam photo attached.")
                if photo
                else QT_TRANSLATE_NOOP(
                    "swiftGuard", "Webcam photo not selected."
                )
                if result == "disabled"
                else QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Webcam photo unavailable; sending email without it.",
                )
            )
            LOGGER.info(
                f"Alarm photo outcome: result={result} "
                f"attached={photo is not None} simulated={simulation}"
            )
            body, rich = render_templates(
                values,
                photo=photo is not None,
                language=language,
                scenario=scenario,
                photo_size=photo_size,
                shred_enabled=shred_enabled,
                shred_count=shred_count,
                photo_requested=bool(event.rule and event.rule.webcam),
            )
            if result not in ("captured", "disabled"):
                self._model.add_event(
                    QT_TRANSLATE_NOOP("swiftGuard", "Webcam capture"),
                    photo_status,
                    result=photo_status,
                    alert=True,
                )
            self._mail.submit(
                "alarm",
                fields,
                subject,
                body,
                html=rich,
                photo=photo,
                logo_ink=theme.ink,
                logo_accent=theme.accent,
                token=incident_id,
            )

        if event.rule is not None and event.rule.webcam:
            self._camera.take_photo(submit_photo)
        else:
            submit_photo(None, "disabled")

    def _alarm_finished(
        self,
        identifier: str,
        success: bool,
        result: str,
    ) -> None:
        """
        Release only the incident whose SMTP job is finished.

        :param identifier: Original incident identifier.
        :type identifier: str
        :param success: Whether SMTP accepted the message.
        :type success: bool
        :param result: Sanitized completion category.
        :type result: str
        :return: None.
        :rtype: None
        """

        del success, result
        if not self._closed:
            self.alarm_finished.emit(identifier)

    def stop(self) -> None:
        """
        Cancel owned work and reject late callbacks before teardown.

        :return: None.
        :rtype: None
        """

        if self._closed:
            return
        self._closed = True
        try:
            self._camera.stop()
        finally:
            self._mail.stop()

    def _permission_changed(
        self,
        granted: bool,
    ) -> None:
        """
        Report camera consent to the settings presentation.

        :param granted: Whether macOS granted access.
        :type granted: bool
        :return: None.
        :rtype: None
        """

        if self._closed:
            return
        message = (
            QT_TRANSLATE_NOOP("swiftGuard", "Camera permission granted.")
            if granted
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Camera access not granted. Enable it in macOS Privacy "
                "settings.",
            )
        )
        self.status_changed.emit("camera", message, granted)

    def _completed(
        self,
        kind: str,
        success: bool,
        result: str,
    ) -> None:
        """
        Record sanitized outcomes without promising final delivery.

        :param kind: Connection, test-message or alarm request.
        :type kind: str
        :param success: Whether SMTP accepted the complete operation.
        :type success: bool
        :param result: Credential-free transport outcome.
        :type result: str
        :return: None.
        :rtype: None
        """

        if self._closed:
            return
        message = (
            QT_TRANSLATE_NOOP("swiftGuard", "SMTP connection authenticated.")
            if success and kind == "connection"
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Email accepted by SMTP server.",
            )
            if success and kind == "test"
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Email accepted by SMTP server; delivery unconfirmed.",
            )
            if success
            else {
                "configuration": QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Email not sent: complete SMTP settings and enable TLS.",
                ),
                "queue": QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Email not queued: notification queue is full.",
                ),
                "partial": QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Some recipients were rejected; others may receive "
                    "the email.",
                ),
                "cancelled": QT_TRANSLATE_NOOP(
                    "swiftGuard", "Pending email cancelled on exit."
                ),
                "worker": QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Email worker failed; delivery may be unknown. "
                    "No automatic retry.",
                ),
            }.get(
                result,
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "SMTP failed or timed out; delivery may be unknown. "
                    "No automatic retry.",
                ),
            )
        )
        if kind == "alarm":
            LOGGER.log(
                logging.INFO if success else logging.ERROR,
                f"Alarm notification outcome: smtp_accepted={success} "
                f"result={result}; delivery_confirmed=False",
            )
        self.status_changed.emit(kind, message, success)
        if result != "configuration":
            self._model.add_event(
                QT_TRANSLATE_NOOP("swiftGuard", "Email notification"),
                message,
                result=message,
                alert=not success,
            )
