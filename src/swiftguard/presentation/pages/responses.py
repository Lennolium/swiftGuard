#!/usr/bin/env python3

"""
pages/responses.py: Build and synchronize response controls.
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
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from presentation.components.controls import (
    CheckOption,
    DesignComboBox,
    TimeRing,
)
from presentation.components.widgets import action, caption, horizontal
from presentation.i18n import QT_TRANSLATE_NOOP, bind

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow


def build_responses(window: SwiftGuardWindow) -> None:
    """
    Construct response-rule controls and the defuse-time ring.

    :param window: Controller receiving the page controls and their
        signals.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    box = window.new_box(
        "responses",
        QT_TRANSLATE_NOOP("swiftGuard", "Responses"),
        QSize(650, 440),
    )
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content = QWidget()
    window.response_content = content
    window.response_layout_timer = QTimer(box)
    window.response_layout_timer.setSingleShot(True)
    window.response_layout_timer.timeout.connect(window.arrange)
    content.installEventFilter(window)
    scroll.setWidget(content)
    columns = horizontal(24)
    content.setLayout(columns)
    layout = QVBoxLayout()
    layout.setSpacing(12)
    timing = QVBoxLayout()
    timing.setSpacing(6)
    columns.addLayout(layout, 1)
    columns.addLayout(timing, 1)
    window.rule_action = DesignComboBox(window)
    window.rule_action.addItems(
        [
            QT_TRANSLATE_NOOP("swiftGuard", "Hibernate"),
            QT_TRANSLATE_NOOP("swiftGuard", "Shut down"),
            QT_TRANSLATE_NOOP("swiftGuard", "Log only"),
        ]
    )
    layout.addWidget(
        caption(QT_TRANSLATE_NOOP("swiftGuard", "On this computer"), 12, True)
    )
    bind(
        window.rule_action,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Local protection response"),
    )
    bind(
        window.rule_action,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "The helper supports Hibernate and Shut down. "
            "Hibernate uses macOS sleepnow.",
        ),
    )
    layout.addWidget(window.rule_action)
    window.rule_email = CheckOption(
        QT_TRANSLATE_NOOP("swiftGuard", "Notify by email"), window
    )
    window.rule_email.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    bind(
        window.rule_email,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Send an email when a monitored change triggers an alarm.",
        ),
    )
    layout.addWidget(window.rule_email)
    window.email_settings = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Set up email")
    )
    bind(
        window.email_settings,
        "toolTip",
        QT_TRANSLATE_NOOP("swiftGuard", "Configure email account"),
    )
    window.email_settings.clicked.connect(window.open_email_settings)
    email_row = horizontal(0)
    email_row.addSpacing(28)
    email_row.addWidget(window.email_settings)
    window.email_status = caption("", 11, muted=True)
    bind(
        window.email_status,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Fields are complete; "
            "connection and delivery have not been tested.",
        ),
    )
    email_row.addSpacing(8)
    email_row.addWidget(window.email_status)
    email_row.addStretch()
    layout.addLayout(email_row)
    window.notification_status = caption("", 11, muted=True)
    window.notification_status.hide()
    layout.addWidget(window.notification_status)
    window.rule_webcam = CheckOption(
        QT_TRANSLATE_NOOP("swiftGuard", "Attach webcam photo"), window
    )
    bind(
        window.rule_webcam,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard", "A photo is only attached to an email."
        ),
    )
    layout.addWidget(window.rule_webcam)
    window.camera_status = caption("", 11, muted=True)
    window.camera_status.hide()
    layout.addWidget(window.camera_status)
    layout.addSpacing(8)
    window.rule_shred = CheckOption(
        QT_TRANSLATE_NOOP("swiftGuard", "Shred selected files"), window
    )
    layout.addWidget(window.rule_shred)
    window.rule_shred_force = CheckOption(
        QT_TRANSLATE_NOOP("swiftGuard", "Close file-blocking apps"), window
    )
    bind(
        window.rule_shred_force,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Force-quit user apps holding selected files, "
            "without a save prompt. "
            "Other unsaved documents in those apps may be lost. "
            "System processes and swiftGuard are excluded.",
        ),
    )
    force_row = horizontal(0)
    force_row.addSpacing(28)
    force_row.addWidget(window.rule_shred_force)
    layout.addLayout(force_row)
    window.shred_settings = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Choose files and folders"),
        lambda: window.reveal_box("shredding"),
    )
    layout.addWidget(window.shred_settings)
    window.shred_summary = caption("", 11, muted=True)
    layout.addWidget(window.shred_summary)
    layout.addStretch()
    window.timing_title = caption(
        QT_TRANSLATE_NOOP("swiftGuard", "Time to defuse"), 15, True
    )
    window.timing_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    timing.addWidget(window.timing_title)
    window.grace_ring = TimeRing(window)
    timing.addWidget(window.grace_ring, 0, Qt.AlignmentFlag.AlignHCenter)
    window.timing_hint = caption(
        QT_TRANSLATE_NOOP(
            "swiftGuard", "Turn or use arrow keys · 0–120 seconds"
        ),
        11,
        muted=True,
    )
    window.timing_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
    timing.addWidget(window.timing_hint)
    window.countdown_sound = CheckOption(
        QT_TRANSLATE_NOOP("swiftGuard", "Play countdown sound"), window
    )
    window.countdown_sound.setChecked(
        window.session.preferences.preferences.countdown_sound
    )
    sound_group = QWidget()
    sound_layout = QVBoxLayout(sound_group)
    sound_layout.setContentsMargins(0, 0, 0, 0)
    sound_layout.setSpacing(6)
    sound_layout.addWidget(
        window.countdown_sound, 0, Qt.AlignmentFlag.AlignLeft
    )
    window.countdown_volume = DesignComboBox(window)
    window.countdown_volume.addItem(
        QT_TRANSLATE_NOOP("swiftGuard", "Keep system volume"), -1
    )
    for level in range(10, 101, 10):
        window.countdown_volume.addItem(f"{level}%", level)
    selected = window.session.preferences.preferences.countdown_volume
    window.countdown_volume.setCurrentIndex(
        window.countdown_volume.findData(-1 if selected is None else selected)
    )
    bind(
        window.countdown_volume,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Countdown volume"),
    )
    bind(
        window.countdown_volume,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Temporarily changes the output volume and mute for all audio. "
            "Changes apply to the next countdown.",
        ),
    )
    window.countdown_volume.setVisible(window.countdown_sound.isChecked())
    window.countdown_sound.toggled.connect(window.countdown_volume.setVisible)
    sound_layout.addWidget(
        window.countdown_volume, 0, Qt.AlignmentFlag.AlignLeft
    )
    timing.addWidget(sound_group, 0, Qt.AlignmentFlag.AlignHCenter)
    window.instant_note = caption("", 12, True)
    window.instant_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
    timing.addWidget(window.instant_note)
    timing.addStretch()
    box.body.addWidget(scroll, 1)
    window.rule_action.currentTextChanged.connect(window.rule_edited)
    window.rule_email.toggled.connect(window.rule_edited)
    window.rule_webcam.toggled.connect(window.rule_edited)
    window.grace_ring.valueChanged.connect(window.rule_edited)
    window.load_rule()
