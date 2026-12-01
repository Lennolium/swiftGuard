#!/usr/bin/env python3

"""
pages/events.py: Build and synchronize the events page.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.36"
__date__ = "2026-12-01"
__status__ = "Development"


# Imports.
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QWidget,
)

from presentation.components.controls import (
    DesignComboBox,
    EventList,
    EventTimeline,
)
from presentation.components.delegates import EventDelegate
from presentation.components.widgets import action, caption, horizontal
from presentation.i18n import QT_TRANSLATE_NOOP, bind

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow


def build_events(window: SwiftGuardWindow) -> None:
    """
    Construct the searchable event-history panel and its timeline.

    :param window: Controller receiving the page controls and their
        signals.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    box = window.new_box(
        "events",
        QT_TRANSLATE_NOOP("swiftGuard", "Event history"),
        QSize(650, 440),
    )
    box.body.setSpacing(8)
    controls = horizontal()
    window.search = QLineEdit()
    bind(
        window.search,
        "placeholderText",
        QT_TRANSLATE_NOOP("swiftGuard", "Search events or devices"),
    )
    bind(
        window.search,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Search events"),
    )
    window.search.setClearButtonEnabled(True)
    window.search.textChanged.connect(window.refresh_events)
    controls.addWidget(window.search, 1)
    window.filter = DesignComboBox(window)
    window.filter.addItems(
        [
            QT_TRANSLATE_NOOP("swiftGuard", "All"),
            *window.model.sensors,
            QT_TRANSLATE_NOOP("swiftGuard", "System"),
        ]
    )
    bind(
        window.filter,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Filter event category"),
    )
    window.filter.currentTextChanged.connect(window.refresh_events)
    controls.addWidget(window.filter)
    box.body.addLayout(controls)
    window.event_list = EventList()
    window.event_list.setViewportMargins(0, 0, 8, 0)
    bind(
        window.event_list,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Event list"),
    )
    window.event_list.setWordWrap(True)
    window.event_list.setMouseTracking(True)
    window.event_list.setCursor(Qt.CursorShape.PointingHandCursor)
    window.event_list.setItemDelegate(EventDelegate(window))
    window.event_list.verticalScrollBar().valueChanged.connect(
        window.position_event_action
    )
    window.event_list.installEventFilter(window)
    window.event_list.currentRowChanged.connect(window.select_row)
    window.event_list.itemClicked.connect(
        lambda _: window.show_detail(toggle=True)
    )
    box.body.addWidget(window.event_list, 1)
    window.empty_events = caption(
        QT_TRANSLATE_NOOP(
            "swiftGuard", "No matching events. Change the search or category."
        ),
        12,
        muted=True,
    )
    box.body.addWidget(window.empty_events)
    window.event_device_bar = QWidget(window.event_list.viewport())
    device_bar = horizontal(10)
    window.event_device_bar.setLayout(device_bar)
    window.event_device_name = caption("", 12, True)
    window.event_device_name.setTextFormat(Qt.TextFormat.PlainText)
    device_bar.addWidget(window.event_device_name, 1)
    window.event_trust = action("", window.toggle_event_trust)
    device_bar.addWidget(window.event_trust)
    window.event_device_bar.hide()
    window.timeline = EventTimeline(window)
    window.timeline.selected.connect(window.select_timeline)
    box.body.addWidget(window.timeline)
    window.count = caption("", 10, muted=True)
    window.count.setWordWrap(False)
    header_item = box.body.itemAt(0)
    if header_item is None:
        raise RuntimeError("Events header is missing")
    header = header_item.layout()
    if not isinstance(header, QHBoxLayout):
        raise TypeError("Events header layout is not horizontal")
    header.insertWidget(header.count() - 1, window.count)
