#!/usr/bin/env python3

"""
pages/settings.py: Build and synchronize settings controls.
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
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.notifications.mail import validated_smtp
from presentation.components.controls import CheckOption, DesignComboBox
from presentation.components.shortcut import (
    ShortcutRecorder,
    ShortcutRemoveButton,
)
from presentation.components.status_motion import HelperIndicator
from presentation.components.widgets import (
    action,
    caption,
    horizontal,
    vertical,
)
from presentation.controllers.maintenance import (
    MaintenanceOperation,
    available,
)
from presentation.controllers.self_test import ROUNDS
from presentation.i18n import (
    LANGUAGES,
    QT_TRANSLATE_NOOP,
    bind,
    translate,
)
from presentation.styling.styles import style
from presentation.styling.themes import THEMES, resolve_theme

if TYPE_CHECKING:
    from core.platform.helper import HelperHealth
    from presentation.window import SwiftGuardWindow


def open_email_settings(window: SwiftGuardWindow) -> None:
    """
    Reveal the email section and focus its host field.

    :param window: Window owning the settings page.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    window.reveal_box("settings")
    window.settings_email_target = True
    window.smtp_host.setFocus(Qt.FocusReason.OtherFocusReason)
    window.align_settings_content()
    window.settings_scroll_timer.start(0)


def align_settings_content(window: SwiftGuardWindow) -> None:
    """
    Align the settings section after layout and focus restoration.

    :param window: Window owning the settings page.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    if (
        getattr(window, "_resources_closed", False)
        or not window.boxes["settings"].isVisible()
    ):
        return
    content = window.settings_scroll.widget()
    if content is None:
        raise RuntimeError("Settings content is unavailable")
    layout = content.layout()
    if layout is None:
        raise RuntimeError("Settings layout is unavailable")
    layout.activate()
    target = (
        window.email_heading.mapTo(content, QPoint()).y()
        if window.settings_email_target
        else 0
    )
    window.settings_scroll.verticalScrollBar().setValue(target)


def change_appearance(
    window: SwiftGuardWindow,
    index: int,
) -> None:
    """
    Apply the selected appearance mode.

    :param window: Window owning the settings page.
    :type window: SwiftGuardWindow
    :param index: Selected appearance index.
    :type index: int
    :return: None.
    :rtype: None
    """

    mode = window.appearance.itemData(index)
    if not isinstance(mode, str) or (
        mode not in ("system", "classic") and mode not in THEMES
    ):
        logging.getLogger(__name__).warning(
            "Ignoring invalid appearance selection at index %d", index
        )
        previous = window.appearance.findData(window.appearance_mode)
        if previous >= 0:
            with QSignalBlocker(window.appearance):
                window.appearance.setCurrentIndex(previous)
        return
    window.appearance_mode = mode
    if mode in ("system", "classic", "high_contrast"):
        window.system_appearance_changed()
    else:
        window.change_theme(list(THEMES).index(mode), preserve_mode=True)


def system_appearance_changed(window: SwiftGuardWindow) -> None:
    """
    Resolve the system color scheme for adaptive appearances.

    :param window: Window owning the settings page.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    if window.appearance_mode in ("system", "classic", "high_contrast"):
        dark = QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        key = resolve_theme(window.appearance_mode, dark=dark)
        window.change_theme(list(THEMES).index(key), preserve_mode=True)


def build_settings(window: SwiftGuardWindow) -> None:
    """
    Construct appearance, language, authentication, and email settings.

    :param window: Controller receiving the page controls and their
        signals.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    box = window.new_box(
        "settings",
        QT_TRANSLATE_NOOP("swiftGuard", "Settings"),
        QSize(365, 300),
    )
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content = QWidget()
    scroll.setWidget(content)
    layout = vertical(content, 0, 12)
    layout.setContentsMargins(0, 0, 8, 0)
    window.settings_scroll = scroll
    box.body.addWidget(scroll, 1)
    _appearance_settings(window, layout)
    _language_settings(window, layout)
    _startup_and_security_settings(window, layout)
    _shortcut_settings(window, layout)
    _email_settings(window, layout)
    _helper_and_update_settings(window, layout)
    window.refresh_email_configuration()


def _appearance_settings(
    window: SwiftGuardWindow,
    layout: QVBoxLayout,
) -> None:
    """
    Construct the appearance selector.

    :param window: Window receiving the controls.
    :type window: SwiftGuardWindow
    :param layout: Settings page layout.
    :type layout: QVBoxLayout
    :return: None.
    :rtype: None
    """

    layout.addWidget(caption("Appearance", 15, True))
    window.appearance = DesignComboBox(window)
    for title, key in (
        (QT_TRANSLATE_NOOP("swiftGuard", "System"), "system"),
        (QT_TRANSLATE_NOOP("swiftGuard", "Light"), "default_light"),
        (QT_TRANSLATE_NOOP("swiftGuard", "Dark"), "default_dark"),
        (QT_TRANSLATE_NOOP("swiftGuard", "swiftGuard Classic"), "classic"),
    ):
        window.appearance.addItem(title, key)
    for key, theme in THEMES.items():
        if key not in (
            "default_light",
            "default_dark",
            "classic_light",
            "classic_dark",
            "high_contrast_dark",
        ):
            window.appearance.addItem(theme.title, key)
    window.appearance.setCurrentIndex(
        window.appearance.findData(window.appearance_mode)
    )
    bind(
        window.appearance,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Appearance"),
    )
    window.appearance.currentIndexChanged.connect(window.change_appearance)
    QApplication.styleHints().colorSchemeChanged.connect(
        window.system_appearance_changed
    )
    layout.addWidget(window.appearance)
    layout.addSpacing(8)


def _language_settings(
    window: SwiftGuardWindow,
    layout: QVBoxLayout,
) -> None:
    """
    Construct the language selector.

    :param window: Window receiving the controls.
    :type window: SwiftGuardWindow
    :param layout: Settings page layout.
    :type layout: QVBoxLayout
    :return: None.
    :rtype: None
    """

    layout.addWidget(
        caption(QT_TRANSLATE_NOOP("swiftGuard", "Language"), 15, True)
    )
    window.language_choice = DesignComboBox(window)
    window.language_choice.addItem(
        QT_TRANSLATE_NOOP("swiftGuard", "System"), "system"
    )
    for title, code in LANGUAGES:
        window.language_choice.addItem(title, code)
    bind(
        window.language_choice,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Language"),
    )
    window.language_choice.setCurrentIndex(
        window.language_choice.findData(window.languages.mode)
    )
    window.language_choice.currentIndexChanged.connect(
        lambda index: window.languages.set_language(
            window.language_choice.itemData(index)
        )
    )
    layout.addWidget(window.language_choice)
    layout.addSpacing(8)


def _startup_and_security_settings(
    window: SwiftGuardWindow,
    layout: QVBoxLayout,
) -> None:
    """
    Construct startup and authentication controls.

    :param window: Window receiving the controls.
    :type window: SwiftGuardWindow
    :param layout: Settings page layout.
    :type layout: QVBoxLayout
    :return: None.
    :rtype: None
    """

    layout.addWidget(
        caption(QT_TRANSLATE_NOOP("swiftGuard", "Startup"), 15, True)
    )
    window.autostart = CheckOption(
        QT_TRANSLATE_NOOP("swiftGuard", "Start at login"), window
    )
    layout.addWidget(window.autostart)
    window.autostart_status = caption("", 11, muted=True)
    layout.addWidget(window.autostart_status)
    layout.addSpacing(8)
    layout.addWidget(
        caption(QT_TRANSLATE_NOOP("swiftGuard", "Security"), 15, True)
    )
    window.filevault_notice = QLabel()
    window.filevault_notice.setWordWrap(True)
    window.filevault_notice.hide()
    layout.addWidget(window.filevault_notice)
    layout.addWidget(
        caption(
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Authentication uses your macOS account password or Touch ID.",
            ),
            11,
            muted=True,
        )
    )
    window.require_defuse_auth = CheckOption(
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Require authentication to defuse, pause or disable sensors",
        ),
        window,
    )
    bind(
        window.require_defuse_auth,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Use the system password or fingerprint, when available.",
        ),
    )
    layout.addWidget(window.require_defuse_auth)
    window.require_critical_auth = CheckOption(
        QT_TRANSLATE_NOOP(
            "swiftGuard", "Authenticate changes to critical settings"
        ),
        window,
    )
    layout.addWidget(window.require_critical_auth)
    window.require_critical_auth.toggled.connect(
        window.refresh_authentication_options
    )
    window.require_access_auth = CheckOption(
        QT_TRANSLATE_NOOP(
            "swiftGuard", "Authenticate to open and quit swiftGuard"
        ),
        window,
    )
    layout.addWidget(window.require_access_auth)
    window.require_access_auth.toggled.connect(
        window.refresh_authentication_options
    )
    window.touch_id_available = None
    window.allow_touch_id = CheckOption(
        QT_TRANSLATE_NOOP("swiftGuard", "Allow Touch ID"), window
    )
    touch_id_row = horizontal()
    touch_id_row.addSpacing(28)
    touch_id_row.addWidget(window.allow_touch_id)
    layout.addLayout(touch_id_row)
    window.require_defuse_auth.toggled.connect(
        window.refresh_authentication_options
    )
    window.refresh_authentication_options()
    window.settings_context = caption("", 12, True)
    window.settings_context.hide()
    layout.addWidget(window.settings_context)
    layout.addSpacing(8)


def _shortcut_settings(
    window: SwiftGuardWindow,
    layout: QVBoxLayout,
) -> None:
    """
    Construct the global shortcut controls.

    :param window: Window receiving the controls.
    :type window: SwiftGuardWindow
    :param layout: Settings page layout.
    :type layout: QVBoxLayout
    :return: None.
    :rtype: None
    """

    layout.addWidget(
        caption(QT_TRANSLATE_NOOP("swiftGuard", "Global shortcuts"), 15, True)
    )
    layout.addWidget(
        caption(
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Choose your own shortcut with at least two modifiers "
                "(Control, Option, Shift or Command) and A–Z, 0–9 "
                "or F1–F12. Some application conflicts may not be detected.",
            ),
            11,
            muted=True,
        )
    )
    for action_name, title in (
        ("defuse", QT_TRANSLATE_NOOP("swiftGuard", "Defuse incident")),
        (
            "pause",
            QT_TRANSLATE_NOOP("swiftGuard", "Pause / resume protection"),
        ),
    ):
        layout.addWidget(caption(title, 12, True))
        choice = ShortcutRecorder(window)
        bind(choice, "accessibleName", title)
        remove = ShortcutRemoveButton(window, title)
        remove.hide()
        shortcut_row = horizontal()
        shortcut_row.addWidget(choice, 1)
        shortcut_row.addWidget(remove)
        status = caption("", 11, muted=True)
        status.setWordWrap(True)
        setattr(window, f"hotkey_{action_name}", choice)
        setattr(window, f"hotkey_{action_name}_remove", remove)
        setattr(window, f"hotkey_{action_name}_status", status)
        layout.addLayout(shortcut_row)
        layout.addWidget(status)
    layout.addSpacing(8)


def _email_settings(
    window: SwiftGuardWindow,
    layout: QVBoxLayout,
) -> None:
    """
    Construct the email configuration and test controls.

    :param window: Window receiving the controls.
    :type window: SwiftGuardWindow
    :param layout: Settings page layout.
    :type layout: QVBoxLayout
    :return: None.
    :rtype: None
    """

    window.email_heading = caption(
        QT_TRANSLATE_NOOP("swiftGuard", "Email delivery"), 15, True
    )
    layout.addWidget(window.email_heading)
    grid = QGridLayout()
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(8)
    window.smtp_host = QLineEdit()
    window.smtp_port = QLineEdit("587")
    window.smtp_port.setValidator(QIntValidator(1, 65535, window))
    window.smtp_security = DesignComboBox(window)
    window.smtp_security.addItem("STARTTLS", "STARTTLS")
    window.smtp_security.addItem("SSL/TLS", "TLS")
    window.smtp_security.addItem(
        QT_TRANSLATE_NOOP("swiftGuard", "No encryption"), "No encryption"
    )
    window.smtp_security.currentIndexChanged.connect(
        window.smtp_security_changed
    )
    window.smtp_user = QLineEdit()
    bind(window.smtp_user, "placeholderText", "name@example.org")
    bind(window.smtp_host, "placeholderText", "mail.example.org")
    bind(window.smtp_port, "placeholderText", "587")
    window.smtp_password = QLineEdit()
    window.smtp_password.setEchoMode(QLineEdit.EchoMode.Password)
    bind(
        window.smtp_password,
        "placeholderText",
        QT_TRANSLATE_NOOP("swiftGuard", "Password or app password"),
    )
    window.email_sender = QLineEdit()
    bind(window.email_sender, "placeholderText", "name@example.org")
    window.email_recipients = QLineEdit()
    bind(
        window.email_recipients,
        "placeholderText",
        "name@example.com; second@example.com",
    )
    fields = (
        (QT_TRANSLATE_NOOP("swiftGuard", "SMTP server"), window.smtp_host),
        (QT_TRANSLATE_NOOP("swiftGuard", "Port"), window.smtp_port),
        (QT_TRANSLATE_NOOP("swiftGuard", "Encryption"), window.smtp_security),
        (QT_TRANSLATE_NOOP("swiftGuard", "Username"), window.smtp_user),
        (QT_TRANSLATE_NOOP("swiftGuard", "Password"), window.smtp_password),
        (QT_TRANSLATE_NOOP("swiftGuard", "Sender"), window.email_sender),
        (
            QT_TRANSLATE_NOOP("swiftGuard", "Recipients"),
            window.email_recipients,
        ),
    )
    for row, (title, field) in enumerate(fields):
        grid.addWidget(caption(title, 12), row, 0)
        grid.addWidget(field, row, 1)
        bind(field, "accessibleName", title)
        if isinstance(field, QLineEdit):
            field.textChanged.connect(window.refresh_email_configuration)
    grid.setColumnStretch(1, 1)
    layout.addLayout(grid)
    window.email_validation = caption("", 11, muted=True)
    layout.addWidget(window.email_validation)
    window.smtp_warning = caption(
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Insecure: credentials and emails are sent in plain text "
            "and may be intercepted. Use SSL/TLS or STARTTLS when possible.",
        ),
        11,
        True,
    )
    window.smtp_warning.hide()
    layout.addWidget(window.smtp_warning)
    tests = horizontal(10)
    window.test_connection = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Test connection")
    )
    window.test_email = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Send test email")
    )
    for button in (window.test_connection, window.test_email):
        tests.addWidget(button)
    tests.addStretch()
    layout.addLayout(tests)
    window.mail_status = caption("", 11, muted=True)
    layout.addWidget(window.mail_status)
    layout.addSpacing(8)


def _helper_and_update_settings(
    window: SwiftGuardWindow,
    layout: QVBoxLayout,
) -> None:
    """
    Construct helper status and update controls.

    :param window: Window receiving the controls.
    :type window: SwiftGuardWindow
    :param layout: Settings page layout.
    :type layout: QVBoxLayout
    :return: None.
    :rtype: None
    """

    layout.addWidget(
        caption(QT_TRANSLATE_NOOP("swiftGuard", "Privileged helper"), 15, True)
    )
    helper_row = horizontal(8)
    window.helper_dot = HelperIndicator()
    helper_row.addWidget(window.helper_dot)
    window.helper_status = caption("", 11, muted=True, animated=True)
    window.helper_status.setWordWrap(True)
    helper_row.addWidget(window.helper_status, 1)
    window.helper_check = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Check"),
        window.self_test.clicked,
    )
    bind(
        window.helper_check,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Check helper connection. Option-click runs a self-test.",
        ),
    )
    helper_row.addWidget(window.helper_check)
    window.helper_toggle = action(
        "",
        lambda: window.maintenance.confirm(
            MaintenanceOperation.STOP
            if window.maintenance.running is True
            else MaintenanceOperation.START
        ),
    )
    helper_row.addWidget(window.helper_toggle)
    layout.addLayout(helper_row)
    window.maintenance.changed.connect(lambda: refresh_helper(window))
    window.self_test.changed.connect(lambda: refresh_helper(window))
    window.session.helper.changed.connect(lambda: refresh_helper(window))
    window.session.developer_arming_changed.connect(
        lambda: refresh_helper(window)
    )
    refresh_helper(window)
    layout.addSpacing(8)
    layout.addWidget(
        caption(QT_TRANSLATE_NOOP("swiftGuard", "Updates"), 15, True)
    )
    window.check_updates = CheckOption(
        QT_TRANSLATE_NOOP("swiftGuard", "Check for updates automatically"),
        window,
    )
    window.check_updates.setChecked(False)
    layout.addWidget(window.check_updates)
    layout.addWidget(
        caption(
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Queries GitHub Releases at each startup and weekly "
                "while running. "
                "GitHub receives only your IP address as personal data.",
            ),
            11,
            muted=True,
        )
    )
    window.update_button = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Check now"),
        lambda: window.updates.check(manual=True),
    )
    layout.addWidget(window.update_button)
    window.update_status = caption(
        QT_TRANSLATE_NOOP("swiftGuard", "Not checked yet"), 11, muted=True
    )
    layout.addWidget(window.update_status)
    window.release_button = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Open GitHub release"),
        lambda: window.updates.open_release(),
    )
    window.release_button.hide()
    layout.addWidget(window.release_button)


def refresh_helper(window: SwiftGuardWindow) -> None:
    """
    Show connectivity and capabilities without inferring installation.

    :param window: Settings controls owner.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    health = window.session.helper.health
    unarmed = (
        window.developer_mode and not window.session.developer_helper_armed
    )
    limited = health.state == "ready" and not all(
        (health.shutdown, health.hibernate, health.filesystem)
    )
    _render_helper_indicator(window, health, limited, unarmed)
    _render_helper_controls(window, health)
    detail = _helper_capabilities(health)
    window.helper_status.setToolTip(detail)
    window.helper_dot.setToolTip(detail)


def _render_helper_indicator(
    window: SwiftGuardWindow,
    health: HelperHealth,
    limited: bool,
    unarmed: bool,
) -> None:
    """
    Distinguish availability, partial capability and maintenance.

    :param window: Settings window displaying the indicator.
    :type window: SwiftGuardWindow
    :param health: Captured helper health sample.
    :type health: HelperHealth
    :param limited: Whether a ready helper lacks a capability.
    :type limited: bool
    :param unarmed: Whether developer actions are not armed.
    :type unarmed: bool
    :return: None.
    :rtype: None
    """

    text = {
        "unchecked": QT_TRANSLATE_NOOP("swiftGuard", "Helper not checked"),
        "checking": QT_TRANSLATE_NOOP(
            "swiftGuard", "Checking helper connection…"
        ),
        "unavailable": QT_TRANSLATE_NOOP("swiftGuard", "Helper unavailable"),
        "ready": (
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Connected · developer actions not armed"
            )
            if unarmed
            else QT_TRANSLATE_NOOP(
                "swiftGuard", "Connected · limited permissions"
            )
            if limited
            else QT_TRANSLATE_NOOP("swiftGuard", "Helper ready")
        ),
    }[health.state]
    starting = window.maintenance.startup_grace.isActive()
    if starting and health.state == "unavailable":
        text = QT_TRANSLATE_NOOP("swiftGuard", "Connecting to helper…")
    if window.maintenance.busy:
        text = QT_TRANSLATE_NOOP(
            "swiftGuard", "Waiting for administrator approval or maintenance…"
        )
    label = translate("swiftGuard", text)
    if window.self_test.running:
        report = window.self_test.progress
        label = translate(
            "swiftGuard", "Self-test running: {done} of {rounds} rounds"
        ).format(
            done=report.attempted if report else 0,
            rounds=report.rounds if report else ROUNDS,
        )
    color = (
        "#c74747"
        if health.state == "unavailable"
        and not window.maintenance.busy
        and not starting
        else "#398160"
        if (
            health.state == "ready"
            and not limited
            and not unarmed
            and not window.maintenance.busy
        )
        else "#b17c13"
    )
    window.helper_dot.set_status(
        color,
        pulse=color == "#398160" or health.state == "checking",
    )
    window.helper_dot.setAccessibleName(label)
    window.helper_status.setProperty(
        "motionImmediate", health.state == "unavailable"
    )
    window.helper_status.setText(label)


def _render_helper_controls(
    window: SwiftGuardWindow,
    health: HelperHealth,
) -> None:
    """
    Use process state, not the last health sample, for Start/Stop.

    :param window: Window owning the maintenance controls.
    :type window: SwiftGuardWindow
    :param health: Sample used for the separate check button.
    :type health: HelperHealth
    :return: None.
    :rtype: None
    """

    testing = window.self_test.running
    window.helper_check.setEnabled(
        testing
        or (
            window.session.helper.enabled
            and not window.maintenance.busy
            and health.state != "checking"
        )
    )
    bind(
        window.helper_check,
        "text",
        QT_TRANSLATE_NOOP("swiftGuard", "Stop")
        if testing
        else QT_TRANSLATE_NOOP("swiftGuard", "Check"),
    )
    window.helper_toggle.setEnabled(
        available() and not window.maintenance.busy
    )
    running = window.maintenance.running
    window.helper_toggle.setText(
        translate("swiftGuard", "Stop helper")
        if running is True
        else translate("swiftGuard", "Start helper")
    )
    window.helper_toggle.setToolTip(
        translate(
            "swiftGuard",
            "Helper process state unknown; start is available for recovery.",
        )
        if running is None
        else translate(
            "swiftGuard",
            QT_TRANSLATE_NOOP("swiftGuard", "Stop with administrator approval")
            if running
            else QT_TRANSLATE_NOOP(
                "swiftGuard", "Start with administrator approval"
            ),
        )
    )


def _helper_capabilities(health: HelperHealth) -> str:
    """
    Describe capabilities only for a ready helper sample.

    :param health: Captured helper health sample.
    :type health: HelperHealth
    :return: Localized tooltip, or an empty string when not ready.
    :rtype: str
    """

    if health.state != "ready":
        return ""
    detail = translate(
        "swiftGuard",
        "Helper capabilities: shutdown %1 · hibernate %2 · filesystem %3",
    )
    for index, enabled in enumerate(
        (health.shutdown, health.hibernate, health.filesystem), 1
    ):
        state = translate("swiftGuard", "On" if enabled else "Off")
        detail = detail.replace(f"%{index}", state)
    return detail


def refresh_authentication_options(
    window: SwiftGuardWindow,
    *_: object,
) -> None:
    """
    Enable Touch ID only when authentication and hardware allow it.

    :param window: Controller holding the authentication controls and
        capability.
    :type window: SwiftGuardWindow
    :param _: Optional Qt signal arguments, which are ignored.
    :type _: tuple[object, ...]
    :return: None.
    :rtype: None
    """

    available = window.authentication_available
    for control in (
        window.require_defuse_auth,
        window.require_critical_auth,
        window.require_access_auth,
    ):
        control.setEnabled(available and not window.model.configuration_error)
        control.setCursor(
            Qt.CursorShape.PointingHandCursor
            if control.isEnabled()
            else Qt.CursorShape.ArrowCursor
        )
        bind(
            control,
            "toolTip",
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Use the system password or fingerprint, when available.",
            )
            if available
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Set up a macOS account password to enable authentication.",
            ),
        )
    _refresh_touch_id(window, available)


def _refresh_touch_id(
    window: SwiftGuardWindow,
    available: bool,
) -> None:
    """
    Reflect the current policy and hardware capability.

    :param window: Window owning the biometric options.
    :type window: SwiftGuardWindow
    :param available: Whether system authentication is available.
    :type available: bool
    :return: None.
    :rtype: None
    """

    enabled = (
        (
            window.require_defuse_auth.isChecked()
            or window.require_critical_auth.isChecked()
            or window.require_access_auth.isChecked()
        )
        and available
        and window.touch_id_available is True
        and not window.model.configuration_error
    )
    window.allow_touch_id.setEnabled(enabled)
    window.allow_touch_id.setCursor(
        Qt.CursorShape.PointingHandCursor
        if enabled
        else Qt.CursorShape.ArrowCursor
    )
    if window.touch_id_available is not True:
        window.allow_touch_id.setChecked(False)
    if window.touch_id_available is None:
        note = QT_TRANSLATE_NOOP(
            "swiftGuard", "Use Touch ID or the system password."
        )
    elif not window.touch_id_available:
        note = QT_TRANSLATE_NOOP(
            "swiftGuard", "Touch ID is unavailable or not set up."
        )
    elif not (
        window.require_defuse_auth.isChecked()
        or window.require_critical_auth.isChecked()
        or window.require_access_auth.isChecked()
    ):
        note = QT_TRANSLATE_NOOP(
            "swiftGuard", "Enable authentication to allow Touch ID."
        )
    else:
        note = QT_TRANSLATE_NOOP(
            "swiftGuard", "Use Touch ID or the system password."
        )
    bind(window.allow_touch_id, "toolTip", note)


def smtp_security_changed(
    window: SwiftGuardWindow,
    _: int,
) -> None:
    """
    Refresh validation for the selected SMTP encryption.

    :param window: Controller holding the SMTP controls.
    :type window: SwiftGuardWindow
    :param _: Current combo-box signal index; ignored.
    :type _: int
    :return: None.
    :rtype: None
    """

    window.refresh_email_configuration()


def refresh_email_configuration(
    window: SwiftGuardWindow,
    *_: object,
) -> None:
    """
    Validate email fields and update readiness and security warnings.

    :param window: Controller holding the SMTP and response controls.
    :type window: SwiftGuardWindow
    :param _: Optional Qt signal arguments, which are ignored.
    :type _: tuple[object, ...]
    :return: None.
    :rtype: None
    """

    try:
        validated_smtp(email_fields(window))
        valid = True
    except (ValueError, KeyError):
        valid = False
    window.email_configured = valid
    window.email_status.setText(
        translate("swiftGuard", "✓ Configured")
        if valid
        else translate("swiftGuard", "Not configured")
    )
    window.email_status.setStyleSheet(
        style(
            "label",
            size=11,
            weight=400,
            color="#398160" if valid else THEMES[window.theme].muted,
        )
    )
    window.email_validation.setText(
        translate("swiftGuard", "Fields complete.")
        if valid
        else translate(
            "swiftGuard",
            "Enter SMTP credentials, a valid port, "
            "sender and valid recipients.",
        )
    )
    _refresh_mail_test_buttons(window, valid)
    window.email_status.setVisible(valid or window.rule_email.isChecked())
    insecure = window.smtp_security.currentData() == "No encryption"
    window.smtp_warning.setVisible(insecure)
    window.smtp_warning.setStyleSheet(
        style(
            "label",
            size=11,
            weight=600,
            color="#e5a89c" if THEMES[window.theme].dark else "#a84b2c",
        )
    )


def _refresh_mail_test_buttons(
    window: SwiftGuardWindow,
    valid: bool,
) -> None:
    """
    Enable explicit tests only for usable mail settings.

    :param window: Window owning the mail test buttons.
    :type window: SwiftGuardWindow
    :param valid: Whether the SMTP fields passed validation.
    :type valid: bool
    :return: None.
    :rtype: None
    """

    for button in (window.test_connection, window.test_email):
        busy = window.session.mail.busy
        enabled = valid and not busy and not window.model.configuration_error
        button.setEnabled(enabled)
        button.setCursor(
            Qt.CursorShape.PointingHandCursor
            if enabled
            else Qt.CursorShape.ArrowCursor
        )
        bind(
            button,
            "toolTip",
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Uses your SMTP server. Test emails are real messages.",
            )
            if valid
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Enter SMTP credentials, a valid port, "
                "sender and valid recipients.",
            ),
        )


def smtp_text_fields(window: SwiftGuardWindow) -> dict[str, QLineEdit]:
    """
    Return the SMTP text controls by their configuration keys.

    :param window: Window owning the SMTP controls.
    :type window: SwiftGuardWindow
    :return: Configuration keys mapped to text controls.
    :rtype: dict[str, QLineEdit]
    """

    return {
        "smtp_host": window.smtp_host,
        "smtp_port": window.smtp_port,
        "smtp_user": window.smtp_user,
        "smtp_password": window.smtp_password,
        "email_sender": window.email_sender,
        "email_recipients": window.email_recipients,
    }


def email_fields(window: SwiftGuardWindow) -> dict[str, str]:
    """
    Snapshot SMTP widgets without logging secrets or addresses.

    :param window: Controller holding SMTP fields.
    :type window: SwiftGuardWindow
    :return: Independent field snapshot.
    :rtype: dict[str, str]
    """

    return {
        **{
            name: field.text()
            for name, field in smtp_text_fields(window).items()
        },
        "smtp_security": window.smtp_security.currentData(),
    }


def show_notification_status(
    window: SwiftGuardWindow,
    kind: str,
    message: str,
    success: bool | None,
) -> None:
    """
    Bind feedback without coordinating capture or transport.

    :param window: Controller displaying mail status.
    :type window: SwiftGuardWindow
    :param kind: Connection, test-message, alarm or camera feedback.
    :type kind: str
    :param message: Localizable credential-free status message.
    :type message: str
    :param success: Outcome, or None while starting.
    :type success: bool or None
    :return: None.
    :rtype: None
    """

    if kind != "camera" and (kind != "alarm" or success is not None):
        bind(window.mail_status, "text", message)
        window.mail_status.setProperty("mail_success", success)
        refresh_mail_status_color(window)
    if kind == "camera":
        if success is False and window.rule_webcam.isChecked():
            window.rule_webcam.setChecked(False)
        bind(window.camera_status, "text", message)
        window.camera_status.setVisible(window.rule_email.isChecked())
    elif kind == "alarm":
        bind(window.notification_status, "text", message)
        window.notification_status.setVisible(success is not True)


def refresh_mail_status_color(window: SwiftGuardWindow) -> None:
    """
    Preserve semantic SMTP feedback colors across theme changes.

    :param window: Controller holding the result label.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    result = window.mail_status.property("mail_success")
    dark = THEMES[window.theme].dark
    color = (
        ("#9cc9ab" if dark else "#398160")
        if result is True
        else ("#e5a89c" if dark else "#a84b2c")
        if result is False
        else THEMES[window.theme].muted
    )
    window.mail_status.setStyleSheet(
        style("label", size=11, weight=400, color=color)
    )
