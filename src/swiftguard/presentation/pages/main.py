#!/usr/bin/env python3

"""
pages/main.py: Main status, sensor and about page builders.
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

from PySide6.QtCore import (
    QSize,
    Qt,
    QUrl,
)
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
)

from core.config import (
    APPLICATION_BUILD,
    APPLICATION_VERSION,
)
from presentation.components.buttons import NavigationTile, SensorTile
from presentation.components.controls import (
    TimeRing,
)
from presentation.components.status_motion import ProtectionIndicator
from presentation.components.widgets import (
    action,
    caption,
    horizontal,
)
from presentation.controllers.maintenance import MaintenanceOperation
from presentation.i18n import (
    QT_TRANSLATE_NOOP,
    bind,
)
from presentation.styling.styles import style
from resources import read_text

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow


def build_main_window(window: SwiftGuardWindow) -> None:
    """
    Assemble status, alarm, panel navigation, and footer controls.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    bind(window.drag_title, "text", "")
    window.drag_title.setFixedHeight(35)
    bind(window.drag_title, "accessibleName", "swiftGuard")
    status = horizontal(15)
    # Pin title and button to the top so the taller countdown ring
    # extends the row downward instead of recentring its contents.
    status_line = horizontal(15)
    window.mark = ProtectionIndicator()
    status_line.addWidget(window.mark)
    titles = QVBoxLayout()
    titles.setSpacing(3)
    window.status = caption("", 25, True, animated=True)
    window.note = caption("", 11, muted=True, animated=True)
    for label in (window.status, window.note):
        label.setProperty("motionTextFade", False)
        label.setWordWrap(False)
        label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        label.setProperty("elide", True)
    titles.addWidget(window.status)
    titles.addWidget(window.note)
    status_line.addLayout(titles, 1)
    window.pause = action("", window.toggle_protection, "pause")
    status_line.addWidget(window.pause)
    column = QVBoxLayout()
    column.setSpacing(0)
    column.addLayout(status_line)
    column.addStretch(1)
    status.addLayout(column, 1)
    window.body.addLayout(status)
    window.configuration_notice = caption("", 12, True)
    window.configuration_notice.setWordWrap(True)
    window.configuration_notice.hide()
    window.body.addWidget(window.configuration_notice)
    window.countdown_ring = TimeRing(window, editable=False)
    status.insertWidget(0, window.countdown_ring, 0, Qt.AlignmentFlag.AlignTop)
    window.countdown_ring.hide()
    window.message_box = QFrame()
    window.message_box.setObjectName("incidentBanner")
    window.message_box.setMinimumHeight(36)
    message_layout = horizontal(8)
    message_layout.setContentsMargins(10, 4, 6, 4)
    window.message_box.setLayout(message_layout)
    window.alarm_message = caption("", 12, True)
    window.alarm_message.setTextFormat(Qt.TextFormat.PlainText)
    message_layout.addWidget(window.alarm_message, 1)
    window.outcome_ack = action(
        "", window.acknowledge_outcome, "close", role="icon"
    )
    bind(
        window.outcome_ack,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Dismiss message"),
    )
    window.outcome_ack.setFixedSize(28, 28)
    message_layout.addWidget(window.outcome_ack)
    window.body.addWidget(window.message_box)
    window.message_box.hide()
    window.outcome_ack.hide()
    window.reaction_summary = caption("", 11, muted=True)
    window.body.addWidget(window.reaction_summary)
    window.separator = QFrame()
    window.separator.setFixedHeight(1)
    window.body.addWidget(window.separator)
    controls = horizontal(6)
    window.open_buttons = {}
    for key, title, symbol, hint, tip in (
        (
            "events",
            QT_TRANSLATE_NOOP("swiftGuard", "Events"),
            "clock",
            QT_TRANSLATE_NOOP("swiftGuard", "View history"),
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Incidents, defusals and changes over time"
            ),
        ),
        (
            "sensors",
            QT_TRANSLATE_NOOP("swiftGuard", "Sensors"),
            "devices",
            "",
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Monitored interfaces and their status"
            ),
        ),
        (
            "responses",
            QT_TRANSLATE_NOOP("swiftGuard", "Responses"),
            "shield",
            QT_TRANSLATE_NOOP("swiftGuard", "Choose actions"),
            QT_TRANSLATE_NOOP("swiftGuard", "What happens during an alarm"),
        ),
        (
            "devices",
            QT_TRANSLATE_NOOP("swiftGuard", "Devices"),
            "usb",
            QT_TRANSLATE_NOOP("swiftGuard", "Connections & approvals"),
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Known devices, approvals and dead-man switches"
            ),
        ),
    ):
        control = NavigationTile(window, key, title, symbol, hint, tip)
        controls.addWidget(control, 1)
        window.open_buttons[key] = control
    window.body.addLayout(controls)
    footer = horizontal(6)
    window.notification = action(
        "", window.open_notification, "info", role="notice", elide=True
    )
    window.notification.setStyleSheet(style("notification"))
    window.notification_target = "settings"
    window.notification_context = "settings"
    window.notification_text = ""
    window.notification_dismissible = False
    window.filevault_state = "enabled"
    window.filevault_preview = False
    footer.addWidget(window.notification)
    window.notification.hide()
    footer.addStretch(1)
    window.settings_button = action(
        "", lambda: window.toggle_box("settings"), "settings", role="icon"
    )
    window.about_button = action(
        "", lambda: window.toggle_box("about"), "info", role="icon"
    )
    for button, title in (
        (window.settings_button, QT_TRANSLATE_NOOP("swiftGuard", "Settings")),
        (
            window.about_button,
            QT_TRANSLATE_NOOP("swiftGuard", "About swiftGuard"),
        ),
    ):
        bind(button, "accessibleName", title)
        bind(button, "toolTip", title)
        button.setFixedSize(34, 34)
    window.quit_button = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Quit"),
        window.request_quit,
        role="quit",
    )
    window.quit_button.setProperty("footerQuit", True)
    bind(
        window.quit_button,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Quit swiftGuard completely; the privileged helper keeps running",
        ),
    )
    footer.addWidget(window.settings_button)
    footer.addWidget(window.about_button)
    footer.addSpacing(6)
    footer.addWidget(window.quit_button)
    window.body.addLayout(footer)


def build_sensors(window: SwiftGuardWindow) -> None:
    """
    Construct the grid of monitored-area toggles.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    box = window.new_box(
        "sensors",
        QT_TRANSLATE_NOOP("swiftGuard", "Monitored areas"),
        QSize(300, 385),
    )
    summary = QGridLayout()
    summary.setContentsMargins(0, 0, 0, 0)
    window.sensor_intro = caption(
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Choose which connections and changes swiftGuard monitors.",
        ),
        12,
        muted=True,
        animated=True,
    )
    window.sensor_status_note = caption("", 12, muted=True, animated=True)
    for label in (window.sensor_intro, window.sensor_status_note):
        label.setProperty("motionTextFade", False)
        label.setWordWrap(False)
        label.setProperty("elide", True)
        policy = label.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        policy.setRetainSizeWhenHidden(True)
        label.setSizePolicy(policy)
        summary.addWidget(label, 0, 0)
    window.sensor_status_note.hide()
    box.body.addLayout(summary)
    window.sensor_controls = {}
    grid = QGridLayout()
    grid.setSpacing(12)
    for index, (sensor, symbol, description) in enumerate(
        (
            (
                "USB",
                "usb",
                QT_TRANSLATE_NOOP("swiftGuard", "Devices & accessories"),
            ),
            (
                "Bluetooth",
                "bluetooth",
                QT_TRANSLATE_NOOP("swiftGuard", "Wireless connections"),
            ),
            (
                QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi"),
                "wifi",
                QT_TRANSLATE_NOOP("swiftGuard", "Network changes"),
            ),
            (
                QT_TRANSLATE_NOOP("swiftGuard", "Power"),
                "power",
                QT_TRANSLATE_NOOP("swiftGuard", "Charger & power supply"),
            ),
        )
    ):
        control = SensorTile(window, sensor, symbol, description)
        grid.addWidget(control, index // 2, index % 2)
        window.sensor_controls[sensor] = control
    box.body.addLayout(grid)


def build_about(window: SwiftGuardWindow) -> None:
    """
    Construct the branding and product-summary panel.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    box = window.new_box(
        "about",
        QT_TRANSLATE_NOOP("swiftGuard", "About swiftGuard"),
        QSize(380, 340),
    )
    window.about_banner = QLabel()
    window.about_banner.setAccessibleName("swiftGuard")
    branding = horizontal(16)
    branding.addWidget(window.about_banner, 0, Qt.AlignmentFlag.AlignBottom)
    branding.addSpacing(12)
    window.about_version = caption("", 11, muted=True)
    window.about_version.setWordWrap(False)
    bind(
        window.about_version,
        "text",
        QT_TRANSLATE_NOOP("swiftGuard", "Version {version} · Build {build}"),
        version=APPLICATION_VERSION,
        build=APPLICATION_BUILD,
    )
    branding.addWidget(window.about_version, 0, Qt.AlignmentFlag.AlignBottom)
    window.about_license = caption("", 11, muted=True)
    window.about_license.setWordWrap(False)
    window.about_license.setTextFormat(Qt.TextFormat.RichText)
    window.about_license.setTextInteractionFlags(
        Qt.TextInteractionFlag.LinksAccessibleByMouse
        | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
    )
    window.about_license.setOpenExternalLinks(False)
    window.about_license.setCursor(Qt.CursorShape.PointingHandCursor)
    window.about_license.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    bind(
        window.about_license,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard", "Click to open swiftGuard's GNU GPLv3 license"
        ),
    )
    bind(
        window.about_license,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Open swiftGuard license"),
    )
    window.about_license.linkActivated.connect(
        lambda _: window.reveal_box("license")
    )
    branding.setSpacing(8)
    branding.addWidget(window.about_license, 0, Qt.AlignmentFlag.AlignBottom)
    branding.addStretch()
    box.body.addLayout(branding)
    box.body.addWidget(
        caption(
            QT_TRANSLATE_NOOP("swiftGuard", "Physical security, quietly."),
            13,
            muted=True,
        )
    )
    box.body.addWidget(
        caption(
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Protects your computer against "
                "unauthorized changes to devices, "
                "connections and power supply.",
            ),
            12,
        )
    )
    box.body.addWidget(
        caption(
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Device monitoring · Protection responses · Notifications",
            ),
            11,
            muted=True,
        )
    )
    links = horizontal()
    repository = action(
        "GitHub",
        lambda: open_about_link(
            window, "https://github.com/Lennolium/swiftGuard"
        ),
        "arrow",
    )
    repository.setObjectName("aboutRepository")
    repository.setToolTip("https://github.com/Lennolium/swiftGuard")
    links.addWidget(repository, 1)
    support = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Support"),
        lambda: open_about_link(window, "mailto:swiftguard@lennolium.dev"),
        "mail",
    )
    support.setObjectName("aboutSupport")
    bind(
        support,
        "toolTip",
        QT_TRANSLATE_NOOP("swiftGuard", "Open your email client for help"),
    )
    links.addWidget(support, 1)
    acknowledgements: QPushButton
    acknowledgements = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Licenses"),
        lambda: open_acknowledgements(window, acknowledgements),
        "license",
    )
    acknowledgements.setObjectName("aboutAcknowledgements")
    bind(
        acknowledgements,
        "toolTip",
        QT_TRANSLATE_NOOP("swiftGuard", "Acknowledgements & licenses"),
    )
    links.addWidget(acknowledgements, 1)
    box.body.addLayout(links)
    maintenance = horizontal(8)
    window.about_uninstall = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Uninstall swiftGuard"),
        lambda: window.maintenance.confirm(MaintenanceOperation.UNINSTALL),
    )
    window.about_uninstall.setObjectName("aboutUninstall")
    window.about_logs = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Show logs"),
        window.maintenance.open_logs,
    )
    window.about_logs.setObjectName("aboutLogs")
    maintenance.addWidget(window.about_logs, 1)
    maintenance.addWidget(window.about_uninstall, 1)
    box.body.addLayout(maintenance)
    window.maintenance.changed.connect(
        lambda: window.about_uninstall.setEnabled(not window.maintenance.busy)
    )
    acknowledgements_box = window.new_box(
        "acknowledgements",
        QT_TRANSLATE_NOOP("swiftGuard", "Acknowledgements & licenses"),
        QSize(560, 440),
    )
    window.acknowledgements_text = QTextBrowser()
    window.acknowledgements_text.setObjectName("acknowledgementsText")
    window.acknowledgements_text.setOpenLinks(False)
    window.acknowledgements_text.setOpenExternalLinks(False)
    window.acknowledgements_text.anchorClicked.connect(
        lambda url: open_acknowledgements_link(window, url)
    )
    bind(
        window.acknowledgements_text,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Third-party libraries and licenses"),
    )
    try:
        window.acknowledgements_text.setMarkdown(
            read_text(":/swiftguard/ACKNOWLEDGEMENTS.md")
        )
    except (FileNotFoundError, UnicodeDecodeError):
        logging.getLogger(__name__).error(
            "Bundled acknowledgements could not be loaded"
        )
        bind(
            window.acknowledgements_text,
            "plainText",
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Acknowledgements could not be loaded."
            ),
        )
    acknowledgements_box.body.addWidget(window.acknowledgements_text, 1)
    license_box = window.new_box(
        "license",
        QT_TRANSLATE_NOOP("swiftGuard", "swiftGuard license · GNU GPLv3"),
        QSize(560, 440),
    )
    window.license_text = QTextBrowser()
    window.license_text.setOpenLinks(False)
    window.license_text.setOpenExternalLinks(False)
    bind(
        window.license_text,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "swiftGuard license · GNU GPLv3"),
    )
    try:
        window.license_text.setPlainText(read_text(":/swiftguard/LICENSE.md"))
    except (FileNotFoundError, UnicodeDecodeError):
        logging.getLogger(__name__).error(
            "Bundled license could not be loaded"
        )
        bind(
            window.license_text,
            "plainText",
            QT_TRANSLATE_NOOP("swiftGuard", "License could not be loaded."),
        )
    license_box.body.addWidget(window.license_text, 1)


def open_acknowledgements(
    window: SwiftGuardWindow,
    button: QPushButton,
) -> None:
    """
    Open acknowledgements without retaining button focus.

    :param window: Owner of the acknowledgements view.
    :type window: SwiftGuardWindow
    :param button: Button opening the view.
    :type button: QPushButton
    :return: None.
    :rtype: None
    """

    button.clearFocus()
    window.reveal_box("acknowledgements")


def open_acknowledgements_link(
    window: SwiftGuardWindow,
    url: QUrl,
) -> None:
    """
    Open the bundled license or an allowed external link.

    :param window: Owner of the license view and notification.
    :type window: SwiftGuardWindow
    :param url: Selected acknowledgements link.
    :type url: QUrl
    :return: None.
    :rtype: None
    """

    if url.toString() == "LICENSE":
        window.reveal_box("license")
        return
    if (
        not url.isValid()
        or url.isRelative()
        or url.scheme().lower() != "https"
        or not url.host()
        or url.userInfo()
        or url.port() not in (-1, 443)
    ):
        logging.getLogger(__name__).warning("Blocked unsafe license link")
        about_link_failed(window)
        return
    open_about_link(window, url.toString())


def about_link_failed(window: SwiftGuardWindow) -> None:
    """
    Show a notification when an About link cannot be opened.

    :param window: Owner of the notification.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    window.set_notification(
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Could not open the link. Check your default browser "
            "or email application.",
        ),
        "about",
    )


def open_about_link(
    window: SwiftGuardWindow,
    url: str,
) -> None:
    """
    Open an explicit project/support destination and surface failure.

    :param window: Owner of the visible status notice.
    :type window: SwiftGuardWindow
    :param url: Fixed HTTPS or mailto destination.
    :type url: str
    :return: None.
    :rtype: None
    """

    if not QDesktopServices.openUrl(QUrl(url)):
        logging.getLogger(__name__).error("Could not open About destination")
        about_link_failed(window)
