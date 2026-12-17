#!/usr/bin/env python3

"""
components/delegates.py: Event-list row rendering and
sizing.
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

from PySide6.QtCore import (
    QModelIndex,
    QPersistentModelIndex,
    QRect,
    QRectF,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from core.protection.model import Event
from presentation.components.controls import (
    event_tone,
)
from presentation.i18n import QT_TRANSLATE_NOOP, event_stamp, interface_text
from presentation.styling.icons import icon_pixmap
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    from presentation.styling.themes import Theme
    from presentation.window import SwiftGuardWindow


def _event_palette(
    event: Event,
    theme: Theme,
) -> tuple[bool, str, str]:
    """
    Resolve reaction styling independently of selection and expansion.

    :param event: History entry to render.
    :param theme: Active palette.
    :return: Reaction flag, background color and foreground accent.
    :rtype: tuple[bool, str, str]
    """

    tone = event_tone(event)
    reaction = event.title.startswith("Demo response:") or event.title in (
        "Local protection response",
        "Protection response",
        "Shredding response",
        "Live developer response",
        "Live developer shredding",
    )
    if tone == "alarm":
        background = "#3b252b" if theme.dark else "#fff2f1"
        color = "#c45656"
    elif tone == "defused":
        background = "#20382f" if theme.dark else "#edf7f0"
        color = "#398160"
    else:
        background, color = theme.card, theme.accent
    return reaction, theme.card if reaction else background, color


class EventDelegate(QStyledItemDelegate):
    """
    Paint event rows with alarm states, timestamps, and expanded
    details.
    """

    def __init__(
        self,
        controller: SwiftGuardWindow,
    ) -> None:
        """
        Bind this delegate to the event list managed by a window.

        :param controller: Main window providing theme and event
            details.
        :type controller: SwiftGuardWindow
        :return: None.
        :rtype: None
        """

        super().__init__(controller.event_list)
        self.controller = controller

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        """
        Draw one event row and its optional expanded information.

        :param painter: Qt painter used for the row.
        :type painter: QPainter
        :param option: Style and geometry information for the item.
        :type option: QStyleOptionViewItem
        :param index: Model index containing the event in its user role.
        :type index: QModelIndex or QPersistentModelIndex
        :return: None.
        :rtype: None
        """

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = THEMES[self.controller.theme]
        event: Event = index.data(Qt.ItemDataRole.UserRole)
        rect = QRectF(option.rect).adjusted(1, 3, -1, -3)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if hovered:
            border, alpha, width = QColor(theme.accent), 150, 1.2
        else:
            border, alpha, width = QColor(theme.line), 180, 0.7
        border.setAlpha(alpha)
        painter.setPen(QPen(border, width))
        reaction, background, color = _event_palette(event, theme)
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(rect, 13, 13)
        symbol = {
            "USB": "usb",
            "Bluetooth": "bluetooth",
            QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi"): "wifi",
            QT_TRANSLATE_NOOP("swiftGuard", "Power"): "power",
        }.get(event.sensor, "shield")
        if event.category == "sensors":
            symbol = "devices"
        x, y = option.rect.x(), option.rect.y()
        painter.drawPixmap(
            x + 14,
            y + 22,
            icon_pixmap(
                symbol, color, 24, self.controller.devicePixelRatioF()
            ),
        )
        font = painter.font()
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(color if reaction else theme.ink))
        title_rect = QRect(
            x + 52,
            y + 13,
            option.rect.width() - (215 if event.end_time else 145),
            22,
        )
        painter.drawText(
            title_rect,
            Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(
                interface_text(event.title),
                Qt.TextElideMode.ElideRight,
                title_rect.width(),
            ),
        )
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(color if reaction else theme.muted))
        painter.drawText(
            QRect(x + 52, y + 36, option.rect.width() - 85, 20),
            Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(
                interface_text(event.result),
                Qt.TextElideMode.ElideRight,
                option.rect.width() - 85,
            ),
        )
        painter.drawText(
            QRect(option.rect.right() - 155, y + 15, 125, 18),
            Qt.AlignmentFlag.AlignRight,
            event_stamp(
                event.time, event.end_time, self.controller.languages.locale
            ),
        )
        expanded = event is self.controller.expanded_event
        painter.drawText(
            QRect(option.rect.right() - 26, y + 32, 18, 20),
            Qt.AlignmentFlag.AlignCenter,
            "−" if expanded else "+",
        )
        if expanded:
            font.setPixelSize(12)
            painter.setFont(font)
            painter.setPen(QColor(color if reaction else theme.muted))
            action_height = (
                46 if (event.device in self.controller.model.devices) else 0
            )
            painter.drawText(
                QRect(
                    x + 18,
                    y + 78,
                    option.rect.width() - 36,
                    option.rect.height() - 90 - action_height,
                ),
                Qt.TextFlag.TextWordWrap,
                self.controller.event_details(event),
            )
        painter.restore()
