#!/usr/bin/env python3

"""
presentation/window.py: Main window coordinator for swiftGuard.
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
from collections.abc import Collection
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

from PySide6.QtCore import (
    QElapsedTimer,
    QEvent,
    QObject,
    QPoint,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QCursor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QHideEvent,
    QKeyEvent,
    QKeySequence,
    QMoveEvent,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSystemTrayIcon,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from core.config import APPLICATION_LICENSE
from core.protection.model import Event, SimulationKind
from presentation.app.session import ProtectionSession
from presentation.components.buttons import NavigationTile
from presentation.components.controls import (
    CheckOption,
    DesignComboBox,
    EventList,
    EventTimeline,
    FeedbackButton,
    OutsideClickObserver,
    TimeRing,
)
from presentation.components.motion import (
    dismiss_window,
    finish_window_reveal,
    increased_contrast_enabled,
    retarget_window_reveal,
    window_dismissing,
)
from presentation.components.status_motion import (
    HelperIndicator,
    ProtectionIndicator,
)
from presentation.components.widgets import (
    Box,
    QuitDialog,
    clamp_rect,
)
from presentation.controllers.autostart import AutostartController
from presentation.controllers.maintenance import MaintenanceController
from presentation.controllers.preferences import PreferencesController
from presentation.controllers.self_test import SelfTestController
from presentation.controllers.updates import UpdateController
from presentation.i18n import (
    QT_TRANSLATE_NOOP,
    LanguageManager,
    bind,
    display,
    interface_text,
    retranslate_widget,
    translate,
)
from presentation.pages import (
    developer,
    devices,
    events,
    main,
    responses,
    settings,
    shredding,
)
from presentation.styling.graphics import banner_pixmap, normal_tray_icon
from presentation.styling.icons import icon
from presentation.styling.styles import style, stylesheet
from presentation.styling.themes import (
    THEMES,
    normalize_appearance,
    resolve_theme,
    tone_accent,
)
from presentation.views import history, status
from presentation.views.integrity_alert import IntegrityAlert
from presentation.views.status_item import create_status_item

if TYPE_CHECKING:
    from core.storage.settings import ConfigurationStore
    from presentation.components.buttons import SensorTile
    from presentation.components.shortcut import (
        ShortcutRecorder,
        ShortcutRemoveButton,
    )
    from presentation.controllers.shredding import ShreddingSelection
    from presentation.views.status_item import MacStatusItem

LOGGER = logging.getLogger(__name__)


class RuleValues(TypedDict):
    """
    Response-control values accepted as keyword arguments by the demo
    model.
    """

    action: str
    email: bool
    grace_seconds: int
    webcam: bool


class SwiftGuardWindow(Box):
    """
    Coordinate swiftGuard's main status window and auxiliary panels.
    """

    mark: ProtectionIndicator
    status: QLabel
    note: QLabel
    pause: FeedbackButton
    countdown_ring: TimeRing
    message_box: QFrame
    alarm_message: QLabel
    brand_tone: str
    outcome_ack: FeedbackButton
    reaction_summary: QLabel
    separator: QFrame
    open_buttons: dict[str, NavigationTile]
    notification: FeedbackButton
    settings_button: FeedbackButton
    about_button: FeedbackButton
    quit_button: FeedbackButton
    sensor_controls: dict[str, SensorTile]
    simulation_controls: dict[SimulationKind, FeedbackButton]
    about_banner: QLabel
    about_version: QLabel
    about_license: QLabel
    acknowledgements_text: QTextBrowser
    license_text: QTextBrowser
    sensor_intro: QLabel
    sensor_status_note: QLabel
    theme_choice: QComboBox
    search: QLineEdit
    filter: DesignComboBox
    event_list: EventList
    empty_events: QLabel
    event_device_bar: QWidget
    event_device_name: QLabel
    event_trust: FeedbackButton
    timeline: EventTimeline
    count: QLabel
    device_search: QLineEdit
    device_scope: DesignComboBox
    device_sections: dict[bool, tuple[QWidget, QLabel, QVBoxLayout]]
    device_rows: dict[str, QFrame]
    device_diagnostic_state: tuple[int, int, int, int, int, bool, int] | None
    trust_controls: dict[str, FeedbackButton]
    dead_man_controls: dict[str, FeedbackButton]
    forget_devices: FeedbackButton
    devices_empty: QLabel
    response_content: QWidget
    response_layout_timer: QTimer
    rule_action: DesignComboBox
    rule_email: CheckOption
    email_settings: FeedbackButton
    email_status: QLabel
    rule_webcam: CheckOption
    timing_title: QLabel
    grace_ring: TimeRing
    timing_hint: QLabel
    instant_note: QLabel
    settings_scroll: QScrollArea
    appearance: DesignComboBox
    language_choice: DesignComboBox
    require_defuse_auth: CheckOption
    require_critical_auth: CheckOption
    touch_id_available: bool | None
    allow_touch_id: CheckOption
    require_access_auth: CheckOption
    hotkey_defuse: ShortcutRecorder
    hotkey_pause: ShortcutRecorder
    hotkey_defuse_remove: ShortcutRemoveButton
    hotkey_pause_remove: ShortcutRemoveButton
    hotkey_defuse_status: QLabel
    hotkey_pause_status: QLabel
    authentication_available: bool
    settings_context: QLabel
    email_heading: QLabel
    smtp_host: QLineEdit
    smtp_port: QLineEdit
    smtp_security: DesignComboBox
    smtp_user: QLineEdit
    smtp_password: QLineEdit
    email_sender: QLineEdit
    email_recipients: QLineEdit
    email_validation: QLabel
    smtp_warning: QLabel
    test_connection: FeedbackButton
    test_email: FeedbackButton
    email_configured: bool
    usb_observation_note: QLabel
    bluetooth_observation_note: QLabel
    observation_status: QLabel
    configuration_notice: QLabel
    filevault_notice: QLabel
    filevault_preview: bool
    developer_notice: DesignComboBox
    countdown_sound: CheckOption
    countdown_volume: DesignComboBox
    check_updates: CheckOption
    autostart: CheckOption
    autostart_status: QLabel
    update_button: FeedbackButton
    release_button: FeedbackButton
    update_status: QLabel
    rule_shred: CheckOption
    rule_shred_force: CheckOption
    shred_settings: FeedbackButton
    shred_summary: QLabel
    shred_estimate_summary: QLabel
    shred_estimates: shredding.EstimateService
    shredding_selection: ShreddingSelection
    shred_access_prompt: shredding.FullDiskAccessDialog | None
    shred_access_checking: bool
    shred_check_note: QLabel
    shred_add_files: FeedbackButton
    shred_add_folder: FeedbackButton
    mail_status: QLabel
    notification_status: QLabel
    camera_status: QLabel
    helper_status: QLabel
    helper_dot: HelperIndicator
    helper_toggle: FeedbackButton
    about_uninstall: FeedbackButton
    about_logs: FeedbackButton
    developer_helper_arm: CheckOption
    developer_helper_warning: QLabel
    helper_check: FeedbackButton
    shred_list: QListWidget
    shred_empty: QLabel
    shred_error: QLabel

    @property
    def shred_enabled(self) -> bool:
        """
        Read the selection controller's current response switch.

        :return: Whether shredding is selected.
        :rtype: bool
        """

        return self.shredding_selection.enabled

    @shred_enabled.setter
    def shred_enabled(
        self,
        enabled: bool,
    ) -> None:
        """
        Retain the existing window attribute without duplicating state.

        :param enabled: Selected response switch.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        self.shredding_selection.enabled = enabled

    @property
    def shred_paths(self) -> tuple[str, ...]:
        """
        Read the selection controller's ordered target paths.

        :return: Current selection without filesystem access.
        :rtype: tuple[str, ...]
        """

        return self.shredding_selection.paths

    @shred_paths.setter
    def shred_paths(
        self,
        paths: tuple[str, ...],
    ) -> None:
        """
        Retain direct window-state assignment for existing consumers.

        :param paths: Ordered selection.
        :type paths: tuple[str, ...]
        :return: None.
        :rtype: None
        """

        self.shredding_selection.paths = paths

    @property
    def shred_selection_revision(self) -> int:
        """
        Read the revision used to reject stale permission results.

        :return: Current selection revision.
        :rtype: int
        """

        return self.shredding_selection.revision

    @shred_selection_revision.setter
    def shred_selection_revision(
        self,
        revision: int,
    ) -> None:
        """
        Forward the existing revision attribute to its sole owner.

        :param revision: Selection revision.
        :type revision: int
        :return: None.
        :rtype: None
        """

        self.shredding_selection.revision = revision

    @property
    def shred_check_revision(self) -> int | None:
        """
        Read the selection revision captured for a pending check.

        :return: Captured revision, or None without a pending check.
        :rtype: int or None
        """

        return self.shredding_selection.check_revision

    @shred_check_revision.setter
    def shred_check_revision(
        self,
        revision: int | None,
    ) -> None:
        """
        Forward pending-check state without retaining a second copy.

        :param revision: Captured revision, or None to retire the check.
        :type revision: int or None
        :return: None.
        :rtype: None
        """

        self.shredding_selection.check_revision = revision

    def __init__(
        self,
        theme: str = "system",
        developer_mode: bool = False,
        history_path: Path | None = None,
        *,
        history_key: bytes | None = None,
        seed_demo: bool = False,
        monitoring: bool = True,
        configuration_store: ConfigurationStore | None = None,
    ) -> None:
        """
        Create the observation model, controls, timers and event hooks.

        :param theme: Appearance key or ``"system"`` for OS-following
            mode.
        :type theme: str
        :param developer_mode: Whether to open the simulation tools at
            startup.
        :type developer_mode: bool
        :param history_path: Persistent event database, or isolated
            in-memory history.
        :type history_path: Path or None
        :param history_key: Key for isolated persistent-history tests.
        :type history_key: bytes or None
        :param seed_demo: Seed explicit preview fixtures and enable
            simulation.
        :type seed_demo: bool
        :param monitoring: Start macOS monitors, disabled only for
            isolated tests and previews.
        :type monitoring: bool
        :param configuration_store: Verified encrypted settings service.
        :type configuration_store: ConfigurationStore or None
        :return: None.
        :rtype: None
        """

        first_contrast = (
            configuration_store is not None
            and configuration_store.created
            and theme == "system"
            and increased_contrast_enabled()
        )
        preferences = (
            configuration_store.preferences if configuration_store else None
        )
        if preferences is not None and theme == "system":
            theme = preferences.appearance
        if first_contrast:
            theme = "high_contrast"
        theme = normalize_appearance(theme)
        if theme not in ("system", "classic") and theme not in THEMES:
            raise ValueError("Unsupported configured appearance")
        self.languages = LanguageManager()
        self.languages.set_language(
            preferences.language if preferences else "system"
        )
        if theme == "high_contrast_dark":
            theme = "high_contrast"
        self.theme = (
            resolve_theme(
                theme,
                dark=QApplication.styleHints().colorScheme()
                == Qt.ColorScheme.Dark,
            )
            if theme in ("system", "classic", "high_contrast")
            else theme
        )
        self.appearance_mode = theme
        self.developer_mode = developer_mode
        self.history_path = history_path
        self.history_alert: IntegrityAlert | None = None
        self.boxes: dict[str, Box] = {}
        self.positioning = False
        self.session = ProtectionSession(
            self.languages,
            lambda: THEMES[self.theme],
            history_path=history_path,
            history_key=history_key,
            seed_demo=seed_demo,
            developer_mode=developer_mode,
            monitoring=monitoring,
            configuration_store=configuration_store,
        )
        self.model = self.session.model
        self.tray: MacStatusItem | QSystemTrayIcon | None = None
        self.selected = len(self.model.events) - 1
        self.rows: list[int] = []
        self.event_cache: tuple[int, int, str, str, int] | None = None
        self.history_limit = 100
        self.history_query: tuple[str, str] | None = None
        self.event_search_text: dict[Event, str] = {}
        self.expanded_event: Event | None = None
        self.loading_rule = False
        self.email_configured = False
        self.changing_event_trust = False
        self.tray_ready = False
        self.outside_observer: OutsideClickObserver | None = None
        self.countdown_clock = QElapsedTimer()
        self.rendered_countdown = -1
        self.exit_on_close = False
        self._quit_authorized = False
        self.quit_prompt: QuitDialog | None = None
        self.shred_access_prompt = None
        self.authentication_active = False
        self._model_authentication_active = False
        self._policy_authentication_active = False
        self.authentication_recovery = QElapsedTimer()
        self.authentication_available = self.model.authentication.available()
        super().__init__(self, "main_window", "swiftGuard", QSize(650, 310))
        self.session.setParent(self)
        self.maintenance = MaintenanceController(self)
        self.self_test = SelfTestController(self)
        self.brand_tone = ""
        self.build_main_window()
        self.build_events()
        self.event_list.verticalScrollBar().valueChanged.connect(
            self.load_more_events
        )
        self.build_sensors()
        self.build_devices()
        self.build_responses()
        self.build_developer()
        self.build_settings()
        shredding.build_shredding(self)
        self.build_about()
        self.languages.setParent(self)
        self.languages.changed.connect(self.retranslate_ui)
        self.fit_timer = QTimer(self)
        self.fit_timer.setSingleShot(True)
        self.fit_timer.timeout.connect(self.fit_main_window)
        self.settings_email_target = False
        self.settings_scroll_timer = QTimer(self)
        self.settings_scroll_timer.setSingleShot(True)
        self.settings_scroll_timer.timeout.connect(self.align_settings_content)
        self.status_loading_visible = False
        self.status_loading_timer = QTimer(self)
        self.status_loading_timer.setSingleShot(True)
        self.status_loading_timer.setInterval(800)
        self.status_loading_timer.timeout.connect(self.show_sensor_loading)
        self.sensor_note_loading_visible = False
        self.sensor_note_loading_timer = QTimer(self)
        self.sensor_note_loading_timer.setSingleShot(True)
        self.sensor_note_loading_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.sensor_note_loading_timer.setInterval(1500)
        self.sensor_note_loading_timer.timeout.connect(
            self.show_sensor_note_loading
        )
        self.model.changed.connect(self.refresh)
        self.model.countdown_changed.connect(self.refresh_countdown)
        self.model.event_added.connect(self.follow_latest)
        self.model.configuration_failed.connect(self.configuration_failed)
        self.session.helper.changed.connect(self.refresh_status)
        self.maintenance.changed.connect(self.refresh_status)
        self.model.shutdown_authorized.connect(self._finish_quit)
        self.model.incidents.shutdown_blocked.connect(
            self._show_response_in_progress
        )
        self.model.access_authorized.connect(self.open_from_tray)
        self.model.authentication.active_changed.connect(
            self.authentication_state_changed
        )
        self.session.observations.problem_changed.connect(
            self.observation_problem_changed
        )
        self.session.mail.busy_changed.connect(
            self.refresh_email_configuration
        )
        self.style_all()
        self.refresh()
        self.set_touch_id_availability(
            self.model.authentication.touch_id_available()
        )
        self.preferences = PreferencesController(
            self, self.session.preferences
        )
        if first_contrast:
            self.session.preferences.edit(appearance="high_contrast")
        self.session.notifications.status_changed.connect(
            lambda kind, message, success: settings.show_notification_status(
                self, kind, message, success
            )
        )
        self.test_connection.clicked.connect(
            lambda: self.session.notifications.test(
                "connection", settings.email_fields(self)
            )
        )
        self.test_email.clicked.connect(
            lambda: self.session.notifications.test(
                "test", settings.email_fields(self)
            )
        )
        self.rule_webcam.toggled.connect(
            lambda enabled: (
                self.session.camera.request_permission()
                if enabled
                and self.rule_webcam.isChecked()
                and not self.preferences.loading
                and not self.loading_rule
                else None
            )
        )
        area = self.screen().availableGeometry()
        self.move(area.center().x() - self.width() // 2, area.top() + 2)
        self.update_pointers()
        shortcut = QShortcut(
            QKeySequence("Ctrl+Shift+D"), self, self.show_developer
        )
        shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        settings_shortcut = QShortcut(
            QKeySequence("Ctrl+,"),
            self,
            lambda: self.reveal_box("settings") if self.isVisible() else None,
        )
        settings_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self.animation = QTimer(self)
        self.animation.setInterval(40)
        self.animation.timeout.connect(self.animate_countdown)
        self.dismiss_timer = QTimer(self)
        self.dismiss_timer.setSingleShot(True)
        self.dismiss_timer.setInterval(100)
        self.dismiss_timer.timeout.connect(self.dismiss_if_inactive)
        app = QApplication.instance()
        if app is None:
            raise RuntimeError("Qt application is unavailable")
        app.installEventFilter(self)
        self.retranslate_ui()
        self.integrity_alert: IntegrityAlert | None = None
        self.countdown_sound.toggled.connect(
            self.session.sound_preference_changed
        )
        self.updates = UpdateController(self, self.preferences.writer)
        self.autostart_controller = AutostartController(self)
        self.model.history_failed.connect(self.show_history_failure)
        if self.model.history_error:
            self.show_history_failure()
        self.session.start()

    def build_main_window(self) -> None:
        """
        Assemble status, alarm, panel navigation, and footer controls.

        :return: None.
        :rtype: None
        """

        main.build_main_window(self)

    def new_box(
        self,
        key: str,
        title: str,
        size: QSize,
    ) -> Box:
        """
        Create and register an auxiliary panel with standard width.

        :param key: Stable panel identifier.
        :type key: str
        :param title: Localized panel title.
        :type title: str
        :param size: Requested initial size; standard panels use main
            width.
        :type size: QSize
        :return: The newly registered panel.
        :rtype: Box
        """

        if key != "developer":
            size = QSize(650, size.height())
        box = Box(self, key, title, size)
        self.boxes[key] = box
        return box

    def build_events(self) -> None:
        """
        Construct the searchable event-history panel and its timeline.

        :return: None.
        :rtype: None
        """

        events.build_events(self)

    def build_sensors(self) -> None:
        """
        Construct the grid of monitored-area toggles.

        :return: None.
        :rtype: None
        """

        main.build_sensors(self)

    def build_devices(self) -> None:
        """
        Construct searchable connected/disconnected device approval
        rows.

        :return: None.
        :rtype: None
        """

        devices.build_devices(self)

    def refresh_devices(
        self,
        *_: object,
    ) -> None:
        """
        Apply device search and connection filters and refresh
        approvals.

        :param _: Optional Qt signal arguments, which are ignored.
        :type _: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        devices.refresh_devices(self, *_)

    def build_responses(self) -> None:
        """
        Construct response-rule controls and the defuse-time ring.

        :return: None.
        :rtype: None
        """

        responses.build_responses(self)

    def rule_values(self) -> RuleValues:
        """
        Return the response settings currently selected in the controls.

        :return: Model keyword values for the local action, email,
            defuse time, and webcam settings.
        :rtype: RuleValues
        """

        grace_seconds = self.grace_ring.value
        if not isinstance(grace_seconds, int):
            raise TypeError("Invalid countdown value")
        return RuleValues(
            action=self.rule_action.currentData(),
            email=self.rule_email.isChecked(),
            grace_seconds=grace_seconds,
            webcam=self.rule_webcam.isChecked(),
        )

    def rule_edited(
        self,
        *_: object,
    ) -> None:
        """
        Persist edited response settings and update dependent controls.

        :param _: Optional Qt signal arguments, which are ignored.
        :type _: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        if self.loading_rule:
            return
        values = self.rule_values()
        if hasattr(self, "preferences") and any(
            getattr(self.model.rule, key) != value
            for key, value in values.items()
        ):
            self.preferences.request_critical_change(
                lambda: self._apply_rule_edit(values), self.load_rule
            )
            return
        self._apply_rule_edit(values)

    def _apply_rule_edit(
        self,
        values: RuleValues,
    ) -> None:
        """
        Apply accepted response edits and refresh dependent controls.

        :param values: Accepted response settings.
        :type values: RuleValues
        :return: None.
        :rtype: None
        """

        self.model.save_rule(**values)
        if self.rule_values() != values:
            self.loading_rule = True
            self.rule_action.setCurrentIndex(
                self.rule_action.findData(self.model.rule.action)
            )
            self.rule_email.setChecked(self.model.rule.email)
            self.rule_webcam.setChecked(self.model.rule.webcam)
            self.grace_ring.setValue(self.model.rule.grace_seconds)
            self.loading_rule = False
            if self.model.rule.webcam:
                self.session.camera.request_permission()
        instant = self.grace_ring.value == 0
        self.instant_note.setText(
            translate("swiftGuard", "Instant response · no time to defuse")
            if instant
            else ""
        )
        self.instant_note.setVisible(instant)
        self.email_status.setVisible(
            self.email_configured or self.rule_email.isChecked()
        )
        self.rule_webcam.setVisible(self.rule_email.isChecked())
        self.camera_status.setVisible(
            self.rule_email.isChecked() and bool(self.camera_status.text())
        )
        self.instant_note.setStyleSheet(
            style(
                "label",
                size=12,
                weight=600,
                color="#ad3d3d" if instant else THEMES[self.theme].muted,
            )
        )

    def load_rule(self) -> None:
        """
        Populate response controls from the model's saved rule.

        :return: None.
        :rtype: None
        """

        self.loading_rule = True
        if self.rule_action.findData(self.model.rule.action) < 0:
            self.rule_action.addItem(
                self.model.rule.action, self.model.rule.action
            )
        self.rule_action.setCurrentIndex(
            self.rule_action.findData(self.model.rule.action)
        )
        self.rule_email.setChecked(self.model.rule.email)
        self.rule_webcam.setChecked(self.model.rule.webcam)
        self.grace_ring.setValue(self.model.rule.grace_seconds)
        self.loading_rule = False
        self.rule_edited()

    def build_developer(self) -> None:
        """
        Construct simulation buttons, theme selection, and status notice
        tools.

        :return: None.
        :rtype: None
        """

        developer.build_developer(self)

    def show_developer(self) -> None:
        """
        Show and raise the developer panel near the bottom of the
        screen.

        :return: None.
        :rtype: None
        """

        box = self.boxes["developer"]
        area = self.screen().availableGeometry().adjusted(8, 8, -8, -8)
        box.setGeometry(
            clamp_rect(
                QRect(
                    QPoint(area.left(), area.bottom() - box.height() + 1),
                    box.size(),
                ),
                area,
            )
        )
        box.show()
        box.raise_()

    def build_settings(self) -> None:
        """
        Construct appearance, language, authentication, and email
        settings.

        :return: None.
        :rtype: None
        """

        settings.build_settings(self)

    def refresh_authentication_options(
        self,
        *_: object,
    ) -> None:
        """
        Enable Touch ID only when authentication and hardware allow it.

        :param _: Optional Qt signal arguments, which are ignored.
        :type _: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        settings.refresh_authentication_options(self, *_)

    def set_touch_id_availability(
        self,
        available: bool | None,
    ) -> None:
        """
        Record Touch ID availability and refresh its related controls.

        :param available: ``True`` or ``False`` for detected
            availability, or ``None`` while the capability is unknown.
        :type available: bool or None
        :raises TypeError: If ``available`` is neither a bool nor
            ``None``.
        :return: None.
        :rtype: None
        """

        if available is not None and type(available) is not bool:
            raise TypeError("Touch ID availability must be bool or None")
        self.touch_id_available = available
        self.refresh_authentication_options()

    def open_email_settings(self) -> None:
        """
        Reveal email settings, scroll to the section, and focus its
        host.

        :return: None.
        :rtype: None
        """

        settings.open_email_settings(self)

    def align_settings_content(self) -> None:
        """
        Align the requested section after layout and focus restoration.

        :return: None.
        :rtype: None
        """

        settings.align_settings_content(self)

    def smtp_security_changed(
        self,
        _: int,
    ) -> None:
        """
        Choose the conventional SMTP port for the selected encryption.

        :param _: Current combo-box signal index; ignored.
        :type _: int
        :return: None.
        :rtype: None
        """

        settings.smtp_security_changed(self, _)

    def refresh_email_configuration(
        self,
        *_: object,
    ) -> None:
        """
        Validate email fields and update readiness and security
        warnings.

        :param _: Optional Qt signal arguments, which are ignored.
        :type _: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        settings.refresh_email_configuration(self, *_)

    def change_appearance(
        self,
        index: int,
    ) -> None:
        """
        Store the selected appearance mode and apply its resolved theme.

        :param index: Index of the selected appearance option.
        :type index: int
        :return: None.
        :rtype: None
        """

        settings.change_appearance(self, index)

    def system_appearance_changed(
        self,
        *_: object,
    ) -> None:
        """
        Resolve live system changes for native and Classic appearances.

        :param _: Optional Qt color-scheme signal arguments.
        :type _: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        settings.system_appearance_changed(self)

    def retranslate_ui(self) -> None:
        """
        Retranslate widgets and refresh text-dependent visual state.

        :return: None.
        :rtype: None
        """

        with QSignalBlocker(self.language_choice):
            self.language_choice.setCurrentIndex(
                self.language_choice.findData(self.languages.mode)
            )
        for box in (self, *self.boxes.values()):
            retranslate_widget(box)
            for widget in box.findChildren(QWidget):
                retranslate_widget(widget)
                if isinstance(widget, DesignComboBox):
                    widget.retranslate()
        self.render_brand()
        self.event_cache = None
        self.event_search_text.clear()
        self.refresh()
        self.refresh_email_configuration()
        settings.refresh_helper(self)
        self.rule_edited()
        self.grace_ring.setValue(self.grace_ring.value)
        shredding.refresh_shredding(self)
        self.arrange()

    def render_brand(self) -> None:
        """
        Tint the wordmark accent and window mist for an incident.

        :return: None.
        :rtype: None
        """

        theme = THEMES[self.theme]
        self.drag_title.setPixmap(
            banner_pixmap(
                theme,
                self.devicePixelRatioF(),
                accent=tone_accent(theme, self.brand_tone)
                if self.brand_tone
                else None,
            )
        )
        self.update()

    def build_about(self) -> None:
        """
        Construct the branding and product-summary panel.

        :return: None.
        :rtype: None
        """

        main.build_about(self)

    def dismiss_cluster(self) -> None:
        """
        Hide the main window and auxiliary panels when dismissal is
        allowed.

        :return: None.
        :rtype: None
        """

        if (
            QApplication.activeModalWidget()
            or self.authentication_active
            or (
                self.authentication_recovery.isValid()
                and self.authentication_recovery.elapsed() < 1800
            )
        ):
            return
        # Keep a way to reopen when there is no menu icon.
        if not self.tray_ready:
            for box in self.boxes.values():
                box.hide()
            self.sync_open_buttons()
            return
        for box in self.boxes.values():
            box.hide()
        self.hide()
        self.update_status_item()
        self.sync_open_buttons()

    def set_notification(
        self,
        text: str,
        context: str = "settings",
        dismissible: bool = False,
    ) -> None:
        """
        Set the status notice and its destination panel.

        :param text: Notice text; an empty string hides the notice.
        :type text: str
        :param context: Key of the panel opened by the notice.
        :type context: str
        :param dismissible: Hide the notice once its panel is opened.
        :type dismissible: bool
        :raises ValueError: If ``context`` is not a registered panel
            key.
        :return: None.
        :rtype: None
        """

        if context not in self.boxes and context != "updates":
            raise ValueError(f"Unknown notification context: {context}")
        self.notification_context = context
        self.notification_text = text
        self.notification_dismissible = dismissible
        self.refresh_notification()

    def set_filevault_warning(
        self,
        state: str,
    ) -> None:
        """
        Prioritize disk-encryption warnings over optional notices.

        :param state: Verified enabled, disabled or unknown status.
        :type state: str
        :return: None.
        :rtype: None
        """

        if state not in ("enabled", "disabled", "unknown"):
            raise ValueError("Unsupported FileVault status")
        self.filevault_state = state
        self.refresh_notification()

    def refresh_notification(self) -> None:
        """
        Restore the pending notice when disk encryption is verified.

        :return: None.
        :rtype: None
        """

        text = self.notification_text
        self.notification_target = self.notification_context
        if self.filevault_preview or self.filevault_state != "enabled":
            self.notification_target = "filevault"
            text = (
                QT_TRANSLATE_NOOP("swiftGuard", "Enable FileVault")
                if self.filevault_preview or self.filevault_state == "disabled"
                else QT_TRANSLATE_NOOP("swiftGuard", "Check FileVault status")
            )
        if self.model.history_error:
            self.notification_target = "events"
            text = QT_TRANSLATE_NOOP("swiftGuard", "History not saved")
        bind(self.notification, "text", text)
        self.notification.setVisible(bool(text))
        bind(self.notification, "accessibleName", text)
        bind(
            self.notification,
            "toolTip",
            self.model.history_error
            if self.model.history_error
            else QT_TRANSLATE_NOOP(
                "swiftGuard", "Open FileVault in macOS System Settings."
            )
            if self.notification_target == "filevault"
            else "",
        )
        self.sync_open_buttons()

    def open_notification(self) -> None:
        """
        Open the notice's target panel and reveal its settings context.

        :return: None.
        :rtype: None
        """

        if self.notification_target == "filevault":
            bind(
                self.notification,
                "toolTip",
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "Open FileVault in macOS System Settings."
                ),
            )
            if not QDesktopServices.openUrl(
                QUrl(
                    "x-apple.systempreferences:"
                    "com.apple.preference.security?FileVault"
                )
            ):
                logging.getLogger(__name__).error(
                    "Could not open macOS FileVault settings"
                )
                bind(
                    self.notification,
                    "toolTip",
                    QT_TRANSLATE_NOOP(
                        "swiftGuard",
                        "Could not open System Settings. Open Privacy & "
                        "Security > FileVault in macOS System Settings.",
                    ),
                )
            return
        if self.notification_target == "updates":
            self.updates.show_notice()
            return
        self.toggle_box(self.notification_target)
        # Keep the notice when a history warning was shown instead.
        if (
            self.notification_dismissible
            and self.notification_target == self.notification_context
            and not self.model.history_error
        ):
            self.set_notification("")
            return
        if self.notification_target == "settings":
            bind(
                self.settings_context,
                "text",
                self.notification.property("i18n_text"),
            )
            self.settings_context.show()
            self.arrange()

    def dismiss_if_inactive(self) -> None:
        """
        Dismiss the panel cluster if the application has lost focus.

        :return: None.
        :rtype: None
        """

        if (
            self.authentication_active
            or (
                self.authentication_recovery.isValid()
                and self.authentication_recovery.elapsed() < 1800
            )
            or QApplication.activeModalWidget()
            or QApplication.activePopupWidget()
        ):
            return
        active = QApplication.activeWindow()
        if (
            QApplication.applicationState()
            == Qt.ApplicationState.ApplicationActive
            and (active is self or active in self.boxes.values())
        ):
            return
        self.dismiss_from_outside()

    def dismiss_from_outside(self) -> None:
        """
        Dismiss the cluster for outside clicks, except status-item
        clicks.

        :return: None.
        :rtype: None
        """

        # Let the toggle handler process status-button clicks.
        if self.tray and self.tray.geometry().contains(QCursor.pos()):
            return
        if any(
            panel.isVisible() and panel.frameGeometry().contains(QCursor.pos())
            for panel in (self, *self.boxes.values())
        ):
            self.dismiss_timer.stop()
            return
        self.dismiss_cluster()

    def close_pages(self) -> None:
        """
        Hide all user-facing panels while keeping developer tools
        available.

        :return: None.
        :rtype: None
        """

        for key, box in self.boxes.items():
            if key != "developer":
                box.hide()
        self.sync_open_buttons()

    def request_quit(self) -> None:
        """
        Ask for confirmation before closing and stopping protection.

        :return: None.
        :rtype: None
        """

        if getattr(self, "_resources_closed", False):
            return
        if self.quit_prompt is not None:
            self.quit_prompt.raise_()
            self.quit_prompt.activateWindow()
            return
        prompt = QuitDialog(self)
        self.quit_prompt = prompt
        prompt.finished.connect(self._quit_confirmed)
        prompt.show()

    def _quit_confirmed(
        self,
        result: int,
    ) -> None:
        """
        Consume asynchronous confirmation before native authorization.

        :param result: Accepted or rejected dialog result.
        :type result: int
        :return: None.
        :rtype: None
        """

        prompt, self.quit_prompt = self.quit_prompt, None
        if prompt is None:
            return
        prompt.deleteLater()
        if getattr(self, "_resources_closed", False):
            return
        if result == QDialog.DialogCode.Accepted:
            self.model.request_shutdown()

    def _finish_quit(self) -> None:
        """
        Close after the model has authorized this shutdown request.

        :return: None.
        :rtype: None
        """

        if self._quit_authorized:
            return
        self._quit_authorized = True
        self.shutdown_resources()
        self._history_drain_clock = QElapsedTimer()
        self._history_drain_clock.start()
        self._history_drain_timer = QTimer(self)
        self._history_drain_timer.setInterval(25)
        self._history_drain_timer.timeout.connect(self._finish_history_drain)
        self._history_drain_timer.start()
        self._finish_history_drain()

    def _show_response_in_progress(self) -> None:
        """
        Explain why an unauthenticated exit cannot interrupt a response.

        :return: None.
        :rtype: None
        """

        dialog = QMessageBox(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setIcon(QMessageBox.Icon.Information)
        dialog.setWindowTitle("swiftGuard")
        dialog.setText(
            translate(
                "swiftGuard",
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "A protection response is still running. "
                    "Please wait before quitting.",
                ),
            )
        )
        dialog.open()

    def _finish_history_drain(self) -> None:
        """
        Allow a short asynchronous drain, never a thread join on exit.

        :return: None.
        :rtype: None
        """

        if (
            self.model.history_writer.finished.is_set()
            or self._history_drain_clock.elapsed() >= 2000
        ):
            self._history_drain_timer.stop()
            if not self.model.history_writer.finished.is_set():
                LOGGER.warning("Exiting before queued history became durable")
            QTimer.singleShot(0, self.close)

    def authentication_state_changed(
        self,
        active: bool,
        *,
        policy: bool = False,
    ) -> None:
        """
        Keep the panel cluster visible while macOS owns its prompt.

        :param active: Whether a native challenge is in progress.
        :type active: bool
        :param policy: Whether the settings policy owns the challenge.
        :type policy: bool
        :return: None.
        :rtype: None
        """

        if policy:
            self._policy_authentication_active = active
        else:
            self._model_authentication_active = active
        active = (
            self._model_authentication_active
            or self._policy_authentication_active
        )
        self.authentication_active = active
        self.dismiss_timer.stop()
        if active:
            self.authentication_recovery.invalidate()
            if self.isVisible():
                self.raise_()
                self.activateWindow()
                if sys.platform == "darwin":
                    from AppKit import NSApplication

                    NSApplication.sharedApplication().activateIgnoringOtherApps_(
                        True
                    )
        elif self.isVisible():
            self.authentication_recovery.start()
            self.raise_()
            self.activateWindow()
            QTimer.singleShot(1800, self.dismiss_if_inactive)

    def refresh_countdown(self) -> None:
        """
        Synchronize only countdown text and timing without restyling
        other pages.

        :return: None.
        :rtype: None
        """

        status.refresh_countdown(self)

    def animate_countdown(self) -> None:
        """
        Update the visible countdown from elapsed monotonic time.

        :return: None.
        :rtype: None
        """

        status.animate_countdown(self)

    def setup_tray(self) -> None:
        """
        Create and initialize the system status item when supported.

        :return: None.
        :rtype: None
        """

        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray_icon = normal_tray_icon(THEMES[self.theme].dark)
        self.tray = create_status_item(self)
        self.tray.setIcon(tray_icon)
        self.tray.setToolTip("swiftGuard")
        self.tray.activated.connect(
            lambda reason: (
                self.toggle_from_tray()
                if reason
                in (
                    QSystemTrayIcon.ActivationReason.Trigger,
                    QSystemTrayIcon.ActivationReason.Context,
                    QSystemTrayIcon.ActivationReason.DoubleClick,
                )
                else None
            )
        )
        self.tray.show()
        self.tray_ready = True
        self.update_status_item()
        app = QApplication.instance()
        if app is None:
            raise RuntimeError("Qt application is unavailable")
        app.installEventFilter(self)
        self.outside_observer = OutsideClickObserver(self.dismiss_from_outside)
        self.tray_anchor_timer = QTimer(self)
        self.tray_anchor_timer.setInterval(80)
        self.tray_geometry_previous = QRect()
        self.tray_geometry_attempts = 0
        self.tray_geometry_stable = 0
        self.tray_anchor_timer.timeout.connect(self.anchor_when_ready)
        self.tray_anchor_timer.start()

    def start(self) -> None:
        """
        Start tray integration or show the main window as a fallback.

        :return: None.
        :rtype: None
        """

        self.setup_tray()
        if self.model.setup_required:
            self.show()
        if not self.tray_ready:
            LOGGER.warning(
                "No tray available; showing the main window to keep the "
                "application reachable"
            )
            self.show()
            if self.developer_mode:
                self.show_developer()

    def anchor_when_ready(self) -> None:
        """
        Wait for stable tray geometry, then anchor the app window to it.

        :return: None.
        :rtype: None
        """

        if self.tray is None:
            raise RuntimeError("System tray is unavailable")
        rect = self.tray.geometry()
        self.tray_geometry_attempts += 1
        self.tray_geometry_stable = (
            self.tray_geometry_stable + 1
            if not rect.isEmpty() and rect == self.tray_geometry_previous
            else 0
        )
        self.tray_geometry_previous = rect
        if self.tray_geometry_stable >= 2:
            self.tray_anchor_timer.stop()
            if self.isVisible():
                developer_open = self.boxes["developer"].isVisible()
                self.open_from_tray()
                if developer_open:
                    self.show_developer()
        elif self.tray_geometry_attempts >= 12:
            self.tray_anchor_timer.stop()
            LOGGER.warning(
                "No stable tray geometry; "
                "keeping the screen-centered main window"
            )

    def open_from_tray(self) -> None:
        """
        Hide auxiliary panels and present the main window under the
        tray.

        :return: None.
        :rtype: None
        """

        self.dismiss_timer.stop()
        if sys.platform == "darwin" and QApplication.platformName() == "cocoa":
            from AppKit import NSApplication

            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        for box in self.boxes.values():
            box.hide()
        self.sync_open_buttons()
        if self.tray and not self.tray.geometry().isEmpty():
            target = self.tray.geometry()
            screen = QApplication.screenAt(target.center()) or self.screen()
            area = screen.availableGeometry()
            self.move(
                clamp_rect(
                    QRect(
                        QPoint(
                            target.center().x() - self.width() // 2,
                            area.top() + 2,
                        ),
                        self.size(),
                    ),
                    area,
                ).topLeft()
            )
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.arrange()
        self.refresh_status()
        if self.developer_mode:
            self.show_developer()

    def toggle_from_tray(self) -> None:
        """
        Toggle the main window in response to a status-item activation.

        :return: None.
        :rtype: None
        """

        if QApplication.activeModalWidget() or self.authentication_active:
            return
        if self.isVisible():
            self.dismiss_cluster()
        else:
            self.model.request_access()

    def update_pointers(self) -> None:
        """
        Aim the main surface at the tray or fallback anchor point.

        :return: None.
        :rtype: None
        """

        if not hasattr(self, "event_list"):
            return
        tray_rect = self.tray.geometry() if self.tray else QRect()
        target = (
            tray_rect.center()
            if not tray_rect.isEmpty()
            else QPoint(
                self.geometry().center().x(), self.geometry().top() - 12
            )
        )
        self.surface.point_toward(target)
        for box in self.boxes.values():
            box.surface.point_toward(None)
        self.event_list.viewport().update()

    def change_theme(
        self,
        index: int,
        preserve_mode: bool = False,
    ) -> None:
        """
        Apply a theme and synchronize developer and appearance
        selectors.

        :param index: Index into the ordered theme collection.
        :type index: int
        :param preserve_mode: Keep the current mode label while
            resolving a system-selected theme.
        :type preserve_mode: bool
        :return: None.
        :rtype: None
        """

        self.theme = list(THEMES)[index]
        if not preserve_mode:
            self.appearance_mode = (
                "high_contrast"
                if self.theme == "high_contrast_dark"
                else normalize_appearance(self.theme)
            )
        with QSignalBlocker(self.theme_choice):
            self.theme_choice.setCurrentIndex(index)
        with QSignalBlocker(self.appearance):
            self.appearance.setCurrentIndex(
                self.appearance.findData(self.appearance_mode)
            )
        self.style_all()

    def style_all(self) -> None:
        """
        Apply the active palette to windows, controls, and status
        surfaces.

        :return: None.
        :rtype: None
        """

        theme = THEMES[self.theme]
        self.separator.setStyleSheet(style("separator", color=theme.line))
        self.render_brand()
        font = self.about_banner.font()
        bind(
            self.about_license,
            "text",
            f'· <a href="license" style="color: {theme.muted};">'
            f"{APPLICATION_LICENSE}</a>",
        )
        font.setPixelSize(25)
        font.setWeight(QFont.Weight.DemiBold)
        self.about_banner.setPixmap(
            banner_pixmap(
                theme,
                self.devicePixelRatioF(),
                QFontMetrics(font).horizontalAdvance("swiftGuard"),
            )
        )
        for box in (self, *self.boxes.values()):
            box.setStyleSheet(stylesheet(theme, self.theme))
            for widget in box.findChildren(QLabel):
                color = theme.muted if widget.property("muted") else theme.ink
                size = widget.property("pointSize") or 13
                weight = 600 if widget.property("boldText") else 400
                widget.setStyleSheet(
                    style("label", color=color, size=size, weight=weight)
                )
            for control in box.findChildren(QPushButton):
                symbol = control.property("symbol")
                if symbol:
                    control.setIcon(icon(symbol, theme.ink, 17))
            for combo in box.findChildren(QComboBox):
                combo.setFocusPolicy(Qt.FocusPolicy.TabFocus)
                combo.setAttribute(
                    Qt.WidgetAttribute.WA_MacShowFocusRect, False
                )
            box.surface.update()
            for tile in box.findChildren(NavigationTile):
                tile.update()
        self.grace_ring.update()
        self.countdown_ring.update()
        for control in self.trust_controls.values():
            control.update()
        self.rule_edited()
        self.refresh_status()
        self.sync_open_buttons()
        self.refresh_email_configuration()
        settings.refresh_mail_status_color(self)

    def toggle_box(
        self,
        key: str,
    ) -> None:
        """
        Hide a visible panel or reveal a hidden panel by key.

        :param key: Identifier of the registered auxiliary panel.
        :type key: str
        :return: None.
        :rtype: None
        """

        box = self.boxes[key]
        if self.box_open(key):
            box.close()
        else:
            self.reveal_box(key)
        self.sync_open_buttons()

    def reveal_box(
        self,
        key: str,
    ) -> None:
        """
        Show one panel, hiding competing panels and arranging the
        cluster.

        :param key: Identifier of the panel to reveal.
        :type key: str
        :return: None.
        :rtype: None
        """

        if key == "settings" and not self.authentication_active:
            self.authentication_available = (
                self.model.authentication.available()
            )
            self.set_touch_id_availability(
                self.model.authentication.touch_id_available()
            )
        if key == "shredding" and not self.box_open(key):
            if (
                self.preferences.critical_authentication_required()
                and not self.preferences.critical_changes_allowed()
            ):
                self.preferences.request_critical_change(
                    lambda: self.reveal_box(key), lambda: None
                )
                return
            self.shred_estimates.refresh()
        if key != "developer":
            for other_key, box in self.boxes.items():
                if other_key not in (key, "developer"):
                    dismiss_window(box, immediate=self.urgent_state())
        # Cancel a fade-out still in flight so the panel reveals afresh.
        finish_window_reveal(self.boxes[key])
        self.arrange((key,))
        self.boxes[key].show()
        self.boxes[key].activateWindow()
        self.arrange()
        self.boxes[key].raise_()
        if key == "settings":
            self.settings_email_target = False
            self.settings_scroll.setFocus(Qt.FocusReason.OtherFocusReason)
            self.align_settings_content()
            self.settings_scroll_timer.start(0)
        self.sync_open_buttons()
        if key == "events":
            self.event_list.doItemsLayout()
            self.event_list.scrollToTop()

    def box_open(
        self,
        key: str,
    ) -> bool:
        """
        Report whether a panel is shown and not already fading out.

        :param key: Identifier of the registered auxiliary panel.
        :type key: str
        :return: Whether the panel counts as open.
        :rtype: bool
        """

        box = self.boxes[key]
        return box.isVisible() and not window_dismissing(box)

    def urgent_state(self) -> bool:
        """
        Report whether protection state must skip window transitions.

        :return: Whether an alarm, critical outcome or configuration
            error is pending.
        :rtype: bool
        """

        return (
            self.model.alarm
            or self.model.outcome == "critical"
            or bool(self.model.configuration_error)
        )

    def sync_open_buttons(self) -> None:
        """
        Synchronize panel launcher checks and settings/about icons.

        :return: None.
        :rtype: None
        """

        if getattr(self, "_resources_closed", False):
            return
        for launcher in self.launchers():
            self.clear_stale_hover(launcher)
        for key, control in self.open_buttons.items():
            with QSignalBlocker(control):
                control.setChecked(self.box_open(key))
            control.update()
        if hasattr(self, "settings_button"):
            for key, button in (
                ("settings", self.settings_button),
                ("about", self.about_button),
            ):
                button.setIcon(
                    icon(
                        button.property("symbol"),
                        self.corner_icon_color(key, button.underMouse()),
                        17,
                    )
                )
            self.update_notification_style()

    def launchers(self) -> list[QWidget]:
        """
        List the tiles and corner buttons that open panels.

        :return: Panel launchers built so far.
        :rtype: list[QWidget]
        """

        launchers: list[QWidget] = list(
            getattr(self, "open_buttons", {}).values()
        )
        if hasattr(self, "settings_button"):
            launchers += [self.settings_button, self.about_button]
        about = self.boxes.get("about")
        if about is not None:
            acknowledgements = about.findChild(
                QPushButton, "aboutAcknowledgements"
            )
            if acknowledgements is not None:
                launchers.append(acknowledgements)
        return launchers

    @staticmethod
    def clear_stale_hover(widget: QWidget) -> bool:
        """
        Drop hover that Qt keeps or replays for a cursor elsewhere.

        macOS skips Leave while a panel is active and replays Enter from
        the last known position when the main window regains focus.

        :param widget: Launcher to check against the real cursor.
        :type widget: QWidget
        :return: Whether a stale hover was removed.
        :rtype: bool
        """

        if not widget.underMouse() or widget.rect().contains(
            widget.mapFromGlobal(QCursor.pos())
        ):
            return False
        widget.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
        widget.update()
        return True

    def corner_icon_color(
        self,
        key: str,
        hovered: bool,
    ) -> str:
        """
        Tint the settings or about icon by panel, hover and lock state.

        :param key: Panel opened by the icon button.
        :type key: str
        :param hovered: Whether the pointer rests on the button.
        :type hovered: bool
        :return: Hex color for the icon.
        :rtype: str
        """

        theme = THEMES[self.theme]
        button = (
            self.settings_button if key == "settings" else self.about_button
        )
        if not button.isEnabled():
            # Fade toward the surface so the locked icon reads inactive.
            muted = QColor(theme.muted)
            surface = QColor(theme.background)
            return QColor(
                (muted.red() + 2 * surface.red()) // 3,
                (muted.green() + 2 * surface.green()) // 3,
                (muted.blue() + 2 * surface.blue()) // 3,
            ).name()
        return theme.accent if hovered or self.box_open(key) else theme.muted

    def update_notification_style(
        self,
        hovered: bool | None = None,
    ) -> None:
        """
        Set the notice icon emphasis from panel visibility and hover
        state.

        :param hovered: Explicit hover state, or ``None`` to query the
            widget.
        :type hovered: bool or None
        :return: None.
        :rtype: None
        """

        theme = THEMES[self.theme]
        active = (
            self.updates.dialog is not None and self.updates.dialog.isVisible()
            if self.notification_target == "updates"
            else False
            if self.notification_target == "filevault"
            else self.boxes[self.notification_target].isVisible()
        )
        hover = self.notification.underMouse() if hovered is None else hovered
        self.notification.setIcon(
            icon("info", theme.accent if active or hover else theme.muted, 17)
        )
        self.notification.setProperty("active", active)
        self.notification.setProperty("emphasized", active or hover)
        self.notification.style().unpolish(self.notification)
        self.notification.style().polish(self.notification)

    def update_status_item(self) -> None:
        """
        Update tray icon, selected state, and accessible status tooltip.

        :return: None.
        :rtype: None
        """

        if not self.tray:
            return
        symbol = (
            "alert"
            if self.model.outcome == "critical"
            or self.model.response_unacknowledged
            or self.maintenance.helper_unavailable
            else "clock"
            if self.model.alarm
            else "pause"
            if not self.model.armed
            else "brand"
        )
        cache = (symbol, THEMES[self.theme].dark)
        if getattr(self, "tray_icon_cache", None) != cache:
            image = (
                normal_tray_icon(THEMES[self.theme].dark)
                if symbol == "brand"
                else icon(
                    symbol,
                    "#edf1f5" if THEMES[self.theme].dark else "#22282f",
                    22,
                )
            )
            image.setIsMask(True)
            self.tray.setIcon(image)
            self.tray_symbol = symbol
            self.tray_icon_cache: tuple[str, bool] = cache
        if hasattr(self.tray, "set_selected"):
            self.tray.set_selected(self.isVisible())
        self.tray.setToolTip(f"swiftGuard · {self.status.text()}")

    def arrange(
        self,
        opening: Collection[str] = (),
    ) -> None:
        """
        Position visible panels below the main window within the screen.

        :param opening: Panel keys to lay out even before they are
            shown.
        :type opening: Collection[str]
        :return: None.
        :rtype: None
        """

        if self.positioning or not self.boxes:
            return
        self.positioning = True
        try:
            area = self.screen().availableGeometry().adjusted(4, 4, -4, -4)
            for key, box in self.boxes.items():
                if key == "developer":
                    continue
                if window_dismissing(box) or (
                    not box.isVisible() and key not in opening
                ):
                    continue
                top = self.geometry().bottom() + 2
                preferred_height = box.sizeHint().height()
                if key == "responses":
                    scroll = box.findChild(QScrollArea)
                    if (
                        scroll is not None
                        and (content := scroll.widget()) is not None
                    ):
                        preferred_height += (
                            content.sizeHint().height()
                            + 2 * scroll.frameWidth()
                            - scroll.sizeHint().height()
                        )
                height = min(
                    preferred_height
                    if key in ("about", "sensors", "responses")
                    else 500
                    if key in ("events", "devices")
                    else 440,
                    area.bottom() - top + 1,
                )
                rect = clamp_rect(
                    QRect(self.x(), top, self.width(), max(180, height)), area
                )
                if retarget_window_reveal(box, rect.topLeft()):
                    box.resize(rect.size())
                else:
                    box.setGeometry(rect)
        finally:
            self.positioning = False
        self.update_pointers()

    def moveEvent(
        self,
        event: QMoveEvent,
    ) -> None:
        """
        Rearrange auxiliary panels when the main window moves.

        :param event: Qt move event for the main window.
        :type event: QMoveEvent
        :return: None.
        :rtype: None
        """

        super().moveEvent(event)
        self.arrange()

    def changeEvent(
        self,
        event: QEvent,
    ) -> None:
        """
        Handle locale and minimize/restore changes for the window
        cluster.

        :param event: Qt change event describing the updated window
            state.
        :type event: QEvent
        :return: None.
        :rtype: None
        """

        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.LocaleChange
            and hasattr(self, "language_choice")
            and self.languages.mode == "system"
        ):
            self.languages.set_language("system")
        if (
            event.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
        ):
            self.restore_boxes: list[str] = [
                key for key in self.boxes if self.box_open(key)
            ]
            for box in self.boxes.values():
                box.hide()
        elif event.type() == QEvent.Type.WindowStateChange:
            for key in getattr(self, "restore_boxes", []):
                self.boxes[key].show()
            self.restore_boxes = []
            self.arrange()
        if hasattr(self, "open_buttons"):
            self.sync_open_buttons()

    def matching_rows(self) -> list[int]:
        """
        Return event indices matching the current search text and
        category.

        :return: Matching model event indices in newest-first order.
        :rtype: list[int]
        """

        return history.matching_rows(self)

    def load_more_events(
        self,
        value: int,
    ) -> None:
        """
        Materialize another page when the user reaches the loaded
        history's end.

        :param value: Current vertical scrollbar position.
        :type value: int
        :return: None.
        :rtype: None
        """

        history.load_more_events(self, value)

    def refresh_events(
        self,
        *_: object,
    ) -> None:
        """
        Reconcile visible event rows, preserve scroll, and update
        selection.

        :param _: Optional Qt signal arguments, which are ignored.
        :type _: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        history.refresh_events(self, *_)

    def select_row(
        self,
        row: int,
    ) -> None:
        """
        Record a selected visible row and synchronize its timeline
        state.

        :param row: Row index in the current event list.
        :type row: int
        :return: None.
        :rtype: None
        """

        history.select_row(self, row)

    def eventFilter(
        self,
        watched: QObject,
        event: QEvent,
    ) -> bool:
        """
        Handle cluster dismissal, hover feedback, and event-list keys.

        :param watched: Object receiving the event.
        :type watched: QObject
        :param event: Event to inspect or consume.
        :type event: QEvent
        :return: Whether the event was consumed by this filter.
        :rtype: bool
        """

        if (
            hasattr(self, "response_content")
            and watched is self.response_content
            and event.type() == QEvent.Type.LayoutRequest
            and self.boxes["responses"].isVisible()
        ):
            self.response_layout_timer.start(0)
        if hasattr(self, "preferences") and not getattr(
            self, "_resources_closed", False
        ):
            if (
                event.type() == QEvent.Type.ApplicationDeactivate
                and not self.authentication_active
            ):
                self.preferences.revoke_critical_access()
            elif event.type() == QEvent.Type.WindowDeactivate and (
                watched is self or watched in self.boxes.values()
            ):
                self.preferences.defer_window_deactivation()
        if (
            watched is QApplication.instance()
            and event.type() == QEvent.Type.Quit
            and not self._quit_authorized
        ):
            self.model.request_shutdown()
            return True
        if (
            hasattr(self, "notification")
            and watched is self.notification
            and event.type() in (QEvent.Type.Enter, QEvent.Type.Leave)
        ):
            self.update_notification_style(event.type() == QEvent.Type.Enter)
        if (
            event.type() == QEvent.Type.Enter
            and isinstance(watched, QWidget)
            and watched in self.launchers()
            and self.clear_stale_hover(watched)
        ):
            return True
        if (
            hasattr(self, "settings_button")
            and isinstance(watched, QPushButton)
            and watched in (self.settings_button, self.about_button)
            and event.type() in (QEvent.Type.Enter, QEvent.Type.Leave)
        ):
            key = "settings" if watched is self.settings_button else "about"
            watched.setIcon(
                icon(
                    watched.property("symbol"),
                    self.corner_icon_color(
                        key, event.type() == QEvent.Type.Enter
                    ),
                    17,
                )
            )
        if (
            isinstance(watched, QPushButton)
            and event.type() == QEvent.Type.Enter
        ):
            watched.setCursor(
                Qt.CursorShape.PointingHandCursor
                if watched.isEnabled()
                else Qt.CursorShape.ArrowCursor
            )
            if (
                sys.platform == "darwin"
                and QApplication.platformName() == "cocoa"
            ):
                from AppKit import NSCursor

                if watched.isEnabled():
                    NSCursor.pointingHandCursor().set()
                else:
                    NSCursor.arrowCursor().set()
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and isinstance(watched, QWidget)
            and watched.window() is self
            and not QApplication.activeModalWidget()
        ):
            self.dismiss_timer.stop()
            control: QWidget | None = watched
            while control is not None and not isinstance(control, QPushButton):
                control = control.parentWidget()
            if not isinstance(control, NavigationTile) and control not in (
                self.settings_button,
                self.about_button,
                self.notification,
            ):
                self.close_pages()
        if self.tray_ready:
            if event.type() == QEvent.Type.ApplicationActivate:
                self.dismiss_timer.stop()
            elif event.type() == QEvent.Type.ApplicationDeactivate:
                self.dismiss_timer.start()
            elif event.type() == QEvent.Type.MouseButtonPress and isinstance(
                watched, QWidget
            ):
                window = watched.window()
                if (
                    window is not self
                    and window not in self.boxes.values()
                    and not QApplication.activePopupWidget()
                    and not QApplication.activeModalWidget()
                ):
                    self.dismiss_cluster()
        if (
            watched is self.event_list
            and isinstance(event, QKeyEvent)
            and event.type() == QEvent.Type.KeyPress
            and event.key()
            in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)
        ):
            self.show_detail(toggle=True)
            return True
        if (
            watched is self.event_list
            and isinstance(event, QKeyEvent)
            and event.type() == QEvent.Type.KeyPress
            and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right)
            and self.rows
        ):
            delta = -1 if event.key() == Qt.Key.Key_Left else 1
            self.select_timeline(
                max(0, min(len(self.rows) - 1, self.timeline.current + delta))
            )
            return True
        if watched is self.event_list and event.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self.resize_event_rows)
        return super().eventFilter(watched, event)

    def select_timeline(
        self,
        index: int,
    ) -> None:
        """
        Select a chronological event and reveal its row details.

        :param index: Index into the chronologically ordered timeline.
        :type index: int
        :return: None.
        :rtype: None
        """

        history.select_timeline(self, index)

    def update_selection(self) -> None:
        """
        Synchronize the timeline, approval action, pointers, and row
        overlay.

        :return: None.
        :rtype: None
        """

        history.update_selection(self)

    def position_event_action(
        self,
        *_: object,
    ) -> None:
        """
        Place the event's approval action over its visible expanded row.

        :param _: Optional Qt scroll or layout signal arguments.
        :type _: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        history.position_event_action(self, *_)

    def toggle_event_trust(self) -> None:
        """
        Toggle approval for the device in the expanded event.

        :return: None.
        :rtype: None
        """

        history.toggle_event_trust(self)

    def event_details(
        self,
        event: Event,
    ) -> str:
        """
        Format localized detail text for an event-history row.

        :param event: Event whose snapshot and changes should be
            described.
        :type event: Event
        :return: Multiline localized detail text for the row.
        :rtype: str
        """

        return history.event_details(self, event)

    def event_height(
        self,
        event: Event,
    ) -> int:
        """
        Calculate the list-row height needed for this event's details.

        :param event: Event represented by the row.
        :type event: Event
        :return: Row height in logical pixels.
        :rtype: int
        """

        return history.event_height(self, event)

    def resize_event_rows(self) -> None:
        """
        Resize event rows to their content while preserving scroll
        position.

        :return: None.
        :rtype: None
        """

        history.resize_event_rows(self)

    def show_detail(
        self,
        toggle: bool = False,
    ) -> None:
        """
        Expand or collapse the selected event and show the history
        panel.

        :param toggle: If true, collapse the row when it is already
            expanded.
        :type toggle: bool
        :return: None.
        :rtype: None
        """

        history.show_detail(self, toggle)

    def follow_latest(self) -> None:
        """
        Select the newest matching event unless the user is browsing
        history.

        :return: None.
        :rtype: None
        """

        history.follow_latest(self)

    def refresh_status(self) -> None:
        """
        Render protection, countdown, incident, and response-rule
        status.

        :return: None.
        :rtype: None
        """

        status.refresh_status(self)

    def show_sensor_loading(self) -> None:
        """
        Reveal sustained acquisition without delaying sensor processing.

        :return: None.
        :rtype: None
        """

        self.status_loading_timer.stop()
        if getattr(self, "_resources_closed", False):
            return
        self.status_loading_visible = True
        self.refresh_status()

    def show_sensor_note_loading(self) -> None:
        """
        Reveal a sustained sensor-page acquisition.

        :return: None.
        :rtype: None
        """

        self.sensor_note_loading_timer.stop()
        if getattr(self, "_resources_closed", False):
            return
        if not any(
            self.model.observation_state(sensor) == "waiting"
            for sensor in self.model.sensors
        ):
            return
        self.sensor_note_loading_visible = True
        self.refresh_sensor_note()

    def refresh_sensor_note(self) -> None:
        """
        Delay short loading notices while showing failures immediately.

        :return: None.
        :rtype: None
        """

        waiting = any(
            self.model.observation_state(sensor) == "waiting"
            for sensor in self.model.sensors
        )
        if not waiting:
            self.sensor_note_loading_timer.stop()
            self.sensor_note_loading_visible = False
        elif (
            not self.sensor_note_loading_visible
            and not self.sensor_note_loading_timer.isActive()
        ):
            self.sensor_note_loading_timer.start()
        note = status.sensor_observation_note(
            self, include_waiting=self.sensor_note_loading_visible
        )
        self.sensor_status_note.setText(note)
        self.sensor_status_note.setToolTip(note)
        self.sensor_intro.setAccessibleDescription(
            status.sensor_observation_note(self)
        )
        for label in (self.sensor_intro, self.sensor_status_note):
            label.setFixedHeight(2 * label.fontMetrics().lineSpacing())
        self.sensor_intro.setToolTip(self.sensor_intro.text())
        self.sensor_status_note.setVisible(bool(note))
        self.sensor_intro.setVisible(not note)

    def acknowledge_outcome(self) -> None:
        """
        Clear the completed incident outcome and refresh the status
        display.

        :return: None.
        :rtype: None
        """

        status.acknowledge_outcome(self)

    def fit_main_window(self) -> None:
        """
        Resize the main window to fit its current content.

        :return: None.
        :rtype: None
        """

        self.body.invalidate()
        layout = self.layout()
        if layout is None:
            raise RuntimeError("Window layout is unavailable")
        layout.invalidate()
        layout.activate()
        self.resize(self.width(), self.sizeHint().height())
        if self.isVisible():
            self.arrange()

    def refresh(self) -> None:
        """
        Refresh status, sensor and device controls, navigation, and
        history.

        :return: None.
        :rtype: None
        """

        self.refresh_status()
        for name, control in self.sensor_controls.items():
            control.set_monitoring(self.model.sensors[name])
            health = control.observation_text()
            detail = (
                interface_text(self.model.observation_messages.get(name, ""))
                if self.model.observation_state(name) == "unavailable"
                else ""
            )
            control.setAccessibleDescription(
                f"{display(control.description)}\n{health}\n{detail}"
                if detail
                else f"{display(control.description)}\n{health}"
            )
            control.setToolTip(
                f"{display(name)}: {health}\n"
                f"{display(control.description)}\n{detail}"
                if detail
                else f"{display(name)}: {health}\n"
                f"{display(control.description)}"
            )
            control.update()
        self.refresh_sensor_note()
        self.refresh_devices()
        self.open_buttons["sensors"].hint = translate(
            "swiftGuard", "{count} of 4 selected"
        ).format(count=self.model.ready_count)
        connected = devices.connected_device_count(self)
        self.open_buttons["devices"].hint = translate(
            "swiftGuard", "%n connected", None, connected
        )
        self.open_buttons["devices"].setToolTip(
            translate(
                "swiftGuard",
                "Open devices · {connected} connected · {trusted} approved",
            ).format(connected=connected, trusted=len(self.model.trusted))
        )
        for button in self.open_buttons.values():
            button.update()
        self.refresh_events()

    def toggle_protection(self) -> None:
        """
        Defuse an active alarm or toggle armed protection.

        :return: None.
        :rtype: None
        """

        if self.model.alarm:
            self.model.defuse()
        elif self.model.setup_required:
            self.confirm_setup()
        elif not self.model.armed:
            self.model.set_armed(True)
        else:
            self.model.set_armed(False)

    def confirm_setup(self) -> None:
        """
        Request explicit review consent without a nested event loop.

        :return: None.
        :rtype: None
        """

        if (
            self.model.configuration_error
            or getattr(self, "_setup_dialog", None) is not None
        ):
            return
        dialog = QMessageBox(self)
        self._setup_dialog: QMessageBox | None = dialog
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setIcon(QMessageBox.Icon.Warning)
        bind(
            dialog,
            "windowTitle",
            QT_TRANSLATE_NOOP("swiftGuard", "Finish setup and enable?"),
        )
        bind(
            dialog,
            "text",
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Review USB, Bluetooth and Wi-Fi in Devices and approve "
                "only identities you trust. Check your selected sensors "
                "and responses. Enabling protection checks connected "
                "identities immediately and may trigger an alarm and "
                "the selected real actions. No devices are approved "
                "automatically. Power uses its first reading as a baseline.",
            ),
        )
        dialog.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        dialog.setEscapeButton(QMessageBox.StandardButton.No)

        def finished(result: int) -> None:
            """
            Commit setup only after explicit consent and healthy edits.

            :param result: Confirmation outcome, defaulting to refusal.
            :type result: int
            :return: None.
            :rtype: None
            """

            self._setup_dialog = None
            if (
                result == QMessageBox.StandardButton.Yes
                and not getattr(self, "_resources_closed", False)
                and not self.model.configuration_error
                and self.session.preferences.flush()
            ):
                self.model.complete_setup()

        dialog.finished.connect(finished)
        dialog.open()

    def show_history_failure(self) -> None:
        """
        Present one history warning without changing verified settings.

        :return: None.
        :rtype: None
        """

        self.refresh_notification()
        if self.history_alert is not None or self.history_path is None:
            return
        self.history_alert = IntegrityAlert(
            self.theme,
            parent=self,
            path=self.history_path,
            reason="history",
            emergency=(
                not self.developer_mode
                and self.session.helper.enabled
                and not (
                    self.integrity_alert and self.integrity_alert.emergency
                )
            ),
        )
        self.history_alert.present()

    def configuration_failed(
        self,
        detail: str,
    ) -> None:
        """
        Keep a persistent configuration error on the main window.

        :param detail: Nonsecret error description.
        :type detail: str
        :return: None.
        :rtype: None
        """

        self.configuration_notice.setText(translate("swiftGuard", detail))
        self.model.configuration_error = detail
        self.configuration_notice.show()
        if self.integrity_alert is None:
            store = self.model.configuration_store
            self.integrity_alert = IntegrityAlert(
                self.theme,
                parent=self,
                path=store.path if store is not None else None,
                reason=(
                    store.failure_reason if store is not None else "unknown"
                ),
                emergency=(
                    not self.developer_mode
                    and self.session.helper.enabled
                    and not (
                        self.history_alert and self.history_alert.emergency
                    )
                    and store is not None
                    and store.emergency_reason is not None
                ),
            )
            self.integrity_alert.present()
        for control in (
            *self.sensor_controls.values(),
            *self.trust_controls.values(),
            *self.dead_man_controls.values(),
            self.event_trust,
            self.rule_action,
            self.rule_email,
            self.rule_webcam,
            self.grace_ring,
            self.countdown_sound,
            self.countdown_volume,
            self.check_updates,
            self.autostart,
            self.update_button,
            self.require_defuse_auth,
            self.require_critical_auth,
            self.allow_touch_id,
            self.require_access_auth,
            self.appearance,
            self.language_choice,
            self.smtp_host,
            self.smtp_port,
            self.smtp_security,
            self.smtp_user,
            self.smtp_password,
            self.email_sender,
            self.email_recipients,
            self.rule_shred,
            self.rule_shred_force,
            self.shred_add_files,
            self.shred_add_folder,
            self.shred_list,
        ):
            control.setEnabled(False)
        self.fit_timer.start(0)
        self.load_rule()

    def observation_problem_changed(
        self,
        sensor: str,
        detail: str,
    ) -> None:
        """
        Bind acquisition diagnostics without interpreting sensor state.

        :param sensor: Sensor whose diagnostic changed.
        :type sensor: str
        :param detail: Sanitized tooltip, empty after recovery.
        :type detail: str
        :return: None.
        :rtype: None
        """

        if sensor == "USB":
            self.usb_observation_note.setToolTip(detail)
        elif sensor == "Bluetooth":
            self.bluetooth_observation_note.setToolTip(detail)

    def showEvent(
        self,
        event: QShowEvent,
    ) -> None:
        """
        Resynchronize the countdown without restarting its clock.

        :param event: Window visibility notification.
        :type event: QShowEvent
        :return: None.
        :rtype: None
        """

        super().showEvent(event)
        if hasattr(self, "animation") and not getattr(
            self, "_resources_closed", False
        ):
            self.refresh_status()

    def hideEvent(
        self,
        event: QHideEvent,
    ) -> None:
        """
        Suspend only visual animation while protection remains active.

        :param event: Window visibility notification.
        :type event: QHideEvent
        :return: None.
        :rtype: None
        """

        if hasattr(self, "animation"):
            self.animation.stop()
        if hasattr(self, "preferences"):
            self.preferences.revoke_critical_access(cancel_pending=True)
        super().hideEvent(event)

    def shred_permissions_received(
        self,
        existing: tuple[str, ...],
        accepted: tuple[str, ...],
        rejected: tuple[str, ...],
        reason: str,
    ) -> None:
        """
        Forward queued preflight results to the selection panel.

        :param existing: Previously saved selection.
        :type existing: tuple[str, ...]
        :param accepted: Approved additions.
        :type accepted: tuple[str, ...]
        :param rejected: Unapproved additions.
        :type rejected: tuple[str, ...]
        :param reason: Sanitized failure category.
        :type reason: str
        :return: None.
        :rtype: None
        """

        shredding.permissions_received(
            self, existing, accepted, rejected, reason
        )

    def closeEvent(
        self,
        event: QCloseEvent,
    ) -> None:
        """
        Stop timers and observers, hide panels, and optionally quit Qt.

        :param event: Qt close event, accepted after resources are
            released.
        :type event: QCloseEvent
        :return: None.
        :rtype: None
        """

        if self.exit_on_close and not self._quit_authorized:
            event.ignore()
            self.model.request_shutdown()
            return
        self.shutdown_resources()
        event.accept()
        if self.exit_on_close:
            app = QApplication.instance()
            if app is None:
                raise RuntimeError("Qt application is unavailable")
            app.quit()

    def shutdown_resources(
        self,
        save_preferences: bool = True,
    ) -> None:
        """
        Release owned resources once, including on OS termination.

        :param save_preferences: Flush pending edits on orderly exits.
        :type save_preferences: bool
        :return: None.
        :rtype: None
        :raises ExceptionGroup: If any cleanup step failed.
        """

        if getattr(self, "_resources_closed", False):
            return
        self._resources_closed = True
        finish_window_reveal(self)
        if self.shred_access_prompt is not None:
            self.shred_access_prompt.reject()
        if self.quit_prompt is not None:
            prompt, self.quit_prompt = self.quit_prompt, None
            prompt.reject()
            prompt.deleteLater()
        failures: list[Exception] = []
        operations = [
            self.shred_estimates.stop,
            self.preferences.stop,
            lambda: self.session.close(save_preferences),
            self.autostart_controller.stop,
            self.maintenance.stop,
            self.updates.stop,
            *(
                [self.history_alert.sound.stop, self.history_alert.close]
                if self.history_alert is not None
                else []
            ),
            *(
                [
                    self.integrity_alert.sound.stop,
                    self.integrity_alert.close,
                ]
                if self.integrity_alert is not None
                else []
            ),
        ]
        for operation in operations:
            try:
                operation()
            except Exception as error:  # noqa: BLE001
                logging.getLogger(__name__).critical(
                    f"Resource cleanup failed: {type(error).__name__}"
                )
                failures.append(error)
        self.animation.stop()
        self.dismiss_timer.stop()
        self.fit_timer.stop()
        self.settings_scroll_timer.stop()
        self.status_loading_timer.stop()
        self.sensor_note_loading_timer.stop()
        for control in self.sensor_controls.values():
            control._loading_timer.stop()
        self.languages.dispose()
        app = QApplication.instance()
        if app is None:
            raise RuntimeError("Qt application is unavailable")
        app.removeEventFilter(self)
        if self.outside_observer:
            self.outside_observer.stop()
        for box in self.boxes.values():
            box.hide()
        if self.tray:
            self.tray_anchor_timer.stop()
            self.tray.hide()
            if hasattr(self.tray, "dispose"):
                self.tray.dispose()
            self.tray_ready = False
        if failures:
            raise ExceptionGroup("Application cleanup failed", failures)
