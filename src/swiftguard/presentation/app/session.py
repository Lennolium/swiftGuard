#!/usr/bin/env python3

"""
app/session.py: Own application work independently of
windows.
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
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from core.notifications.camera import CameraService
from core.notifications.mail import MailService
from core.platform.audio import CountdownSound
from core.platform.audio_routing import RoutedSoundPlayer
from core.platform.helper import HelperService
from core.protection.incident import Incident, ResponseRequest
from core.protection.model import ProtectionModel
from core.protection.observation import ObservationController
from core.protection.responses import ResponseCoordinator
from core.storage.preference_writer import PreferenceWriter
from core.storage.settings import ConfigurationStore
from presentation.app.hotkeys import GlobalHotkeys
from presentation.controllers.notifications import Notifications
from presentation.i18n import LanguageManager
from presentation.styling.themes import Theme

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResponseSelection:
    """
    Bind the original file selection and live consent to an incident.

    :param incident_id: Incident owning this immutable selection.
    :type incident_id: str
    :param shred_enabled: Captured shredding response switch.
    :type shred_enabled: bool
    :param shred_paths: Original ordered file selection.
    :type shred_paths: tuple[str, ...]
    :param live_test: Live consent captured before countdown expiry.
    :type live_test: bool
    :param shred_force: Captured force-close consent.
    :type shred_force: bool
    """

    incident_id: str
    shred_enabled: bool
    shred_paths: tuple[str, ...]
    live_test: bool
    shred_force: bool


class ProtectionSession(QObject):
    """
    Own protection dependencies, optional work and ordered shutdown.
    """

    developer_arming_changed = Signal()

    def __init__(
        self,
        languages: LanguageManager,
        theme: Callable[[], Theme],
        *,
        history_path: Path | None = None,
        history_key: bytes | None = None,
        configuration_store: ConfigurationStore | None = None,
        developer_mode: bool = False,
        seed_demo: bool = False,
        monitoring: bool = True,
        helper_enabled: bool | None = None,
    ) -> None:
        """
        Prepare application work without starting hardware acquisition.

        :param languages: Resolved presentation language for messages.
        :type languages: LanguageManager
        :param theme: Current palette provider for mail logos.
        :type theme: Callable[[], Theme]
        :param history_path: Event history, in memory if absent.
        :type history_path: Path or None
        :param history_key: Key for isolated persistent-history tests.
        :type history_key: bytes or None
        :param configuration_store: Verified configuration authority.
        :type configuration_store: ConfigurationStore or None
        :param developer_mode: Permit explicit simulated incidents.
        :type developer_mode: bool
        :param seed_demo: Use seeded isolated preview fixtures.
        :type seed_demo: bool
        :param monitoring: Permit macOS hardware acquisition.
        :type monitoring: bool
        :param helper_enabled: Transport gate for isolated tests.
        :type helper_enabled: bool or None
        :return: None.
        :rtype: None
        """

        super().__init__()
        self._closed = False
        self._developer_mode = developer_mode
        self._startup_camera_check = monitoring and not seed_demo
        self.developer_helper_armed = False
        self._audio_alarm_active = False
        self.model = ProtectionModel(
            unified_reactions=True,
            database_path=history_path,
            history_key=history_key,
            seed_demo=seed_demo,
            simulation_enabled=developer_mode,
            configuration_store=configuration_store,
        )
        self.model.setParent(self)
        self.preferences = PreferenceWriter(configuration_store, self)
        self.preferences.audited.connect(self.model.record_preference)
        self.helper = HelperService(
            self,
            enabled=(
                monitoring and not seed_demo and sys.platform == "darwin"
                if helper_enabled is None
                else helper_enabled
            ),
        )
        self._helper_timer = QTimer(self)
        self._helper_timer.setInterval(60_000)
        self._helper_timer.timeout.connect(self._poll_helper)
        self._shred_snapshot: ResponseSelection | None = None
        self.responses = ResponseCoordinator(
            self, adapter=self.helper, timeout_ms=205_000
        )
        self.model.incidents.response_in_progress = lambda: (
            self.responses.in_progress
        )
        self.model.incidents.started.connect(self._begin_response)
        self.model.local_response_requested.connect(self._submit_response)
        self.responses.changed.connect(self.model.record_local_response)
        self.helper.shred_result.connect(self.model.record_local_response)
        self.hotkeys = GlobalHotkeys(
            self.preferences,
            self.model.defuse,
            self.model.request_hotkey_toggle,
            self,
        )
        self.observations = ObservationController(
            self.model,
            enabled=monitoring and not seed_demo and sys.platform == "darwin",
        )
        self.mail = MailService(self)
        self.camera = CameraService(self)
        self.notifications = Notifications(
            self.model,
            self.preferences,
            self.mail,
            self.camera,
            languages,
            theme,
            self,
        )
        self.notifications.alarm_finished.connect(
            self.helper.notification_finished
        )
        self.sound_player = RoutedSoundPlayer(self)
        self.countdown_audio = CountdownSound(self.sound_player, self)
        self.model.changed.connect(self._sync_audio)
        self.model.countdown_changed.connect(self._sync_audio)

    def start(self) -> None:
        """
        Start owned acquisition only after presentation is connected.

        :return: None.
        :rtype: None
        """

        if not self._closed:
            if self._startup_camera_check:
                self._startup_camera_check = False
                if self.model.rule.webcam:
                    self.camera.request_permission()
            self._probe_helper()
            if self.helper.enabled:
                self._helper_timer.start()
            self.hotkeys.start()
            self.observations.start()

    def _probe_helper(self) -> None:
        """
        Schedule a bounded read-only helper readiness check.

        :return: None.
        :rtype: None
        """

        self.helper.probe()

    def _poll_helper(self) -> None:
        """
        Refresh helper readiness without hiding a previous failure.

        :return: None.
        :rtype: None
        """

        self.helper.probe(background=True)

    def sound_preference_changed(
        self,
        enabled: bool,
    ) -> None:
        """
        Stop audio immediately on opt-out without restarting an alarm.

        :param enabled: Accepted countdown sound preference.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        if not enabled:
            self.countdown_audio.stop()

    def close(
        self,
        save_preferences: bool = True,
    ) -> None:
        """
        Commit or discard edits, then retire all work before the model.

        :param save_preferences: Commit pending edits on orderly exits.
        :type save_preferences: bool
        :return: None.
        :rtype: None
        :raises ExceptionGroup: If any owned cleanup operation failed.
        """

        if self._closed:
            return
        self._closed = True
        self._helper_timer.stop()
        self.developer_helper_armed = False
        failures: list[Exception] = []
        for operation in (
            self.hotkeys.close,
            self.responses.close,
            self.helper.close,
            lambda: self.preferences.close(save=save_preferences),
            self.countdown_audio.stop,
            self.sound_player.close,
            self.notifications.stop,
            self.observations.stop,
            self.model.close,
        ):
            try:
                operation()
            except Exception as error:  # noqa: BLE001
                LOGGER.critical(
                    f"Session cleanup failed: {type(error).__name__}"
                )
                failures.append(error)
        if failures:
            raise ExceptionGroup("Protection session cleanup failed", failures)

    def _begin_response(
        self,
        incident: Incident,
    ) -> None:
        """
        Capture verified selections before later countdown edits.

        :param incident: Fresh original trigger.
        :type incident: Incident
        :return: None.
        :rtype: None
        """

        preferences = self.preferences.preferences
        self.helper.prepare_notification(
            incident.identifier, incident.rule.email
        )
        self._shred_snapshot = ResponseSelection(
            incident_id=incident.identifier,
            shred_enabled=preferences.shred_enabled,
            shred_paths=preferences.shred_paths,
            live_test=self.developer_helper_armed and incident.simulation,
            shred_force=preferences.shred_force,
        )
        self.responses.begin(incident)

    def _submit_response(
        self,
        request: ResponseRequest,
    ) -> None:
        """
        Attach only the matching incident's immutable file selection.

        :param request: Expiry handoff.
        :type request: ResponseRequest
        :return: None.
        :rtype: None
        """

        snapshot = self._shred_snapshot
        if (
            snapshot is None
            or snapshot.incident_id != request.incident.identifier
        ):
            LOGGER.error("Response snapshot missing; dispatch rejected")
            return
        self.responses.submit(
            replace(
                request,
                shred_enabled=snapshot.shred_enabled,
                shred_paths=snapshot.shred_paths,
                live_test=snapshot.live_test and self.developer_helper_armed,
                shred_force=snapshot.shred_force,
            )
        )

    def set_developer_helper_armed(
        self,
        armed: bool,
    ) -> None:
        """
        Gate real developer actions without persisting session consent.

        :param armed: Confirmed developer consent, false to retire it.
        :type armed: bool
        :return: None.
        :rtype: None
        :raises ValueError: If real developer transport is unavailable.
        """

        if armed and (
            self._closed or not self._developer_mode or not self.helper.enabled
        ):
            LOGGER.error(
                "Developer helper arming rejected: session unavailable"
            )
            raise ValueError("Live developer helper transport unavailable")
        self.developer_helper_armed = armed
        if not armed:
            if self._shred_snapshot is not None:
                self._shred_snapshot = replace(
                    self._shred_snapshot, live_test=False
                )
            self.responses.retire_live_test()
        self.developer_arming_changed.emit()
        LOGGER.warning(
            f"Developer helper live actions: armed={armed}; "
            "fixed helper safety limits remain authoritative"
        )

    def _sync_audio(self) -> None:
        """
        Observe model timing without allowing optional audio to own it.

        :return: None.
        :rtype: None
        """

        if self._closed:
            return
        if not self.model.alarm:
            self._audio_alarm_active = False
            self.countdown_audio.stop()
            return
        if self._audio_alarm_active:
            return
        self._audio_alarm_active = True
        if self.preferences.preferences.countdown_sound:
            self.countdown_audio.start(
                self.model.active_rule.grace_seconds,
                self.preferences.preferences.countdown_volume,
            )
