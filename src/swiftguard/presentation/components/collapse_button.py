#!/usr/bin/env python3

"""
components/collapse_button.py: Floating panel collapse control.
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

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFocusEvent, QPainter, QPaintEvent, QPen

from presentation.components.controls import FeedbackButton
from presentation.i18n import QT_TRANSLATE_NOOP, bind
from presentation.styling.graphics import paint_focus
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    from presentation.components.widgets import Box


class CollapseButton(FeedbackButton):
    """
    Compact button that hides its containing floating panel.
    """

    def __init__(
        self,
        box: Box,
    ) -> None:
        """
        Create a collapse control connected to the supplied panel.

        :param box: Window that should be closed when clicked.
        :type box: Box
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.box = box
        self._keyboard_focus = False
        self.setFixedSize(38, 26)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        bind(
            self,
            "accessibleName",
            QT_TRANSLATE_NOOP("swiftGuard", "Collapse {title}"),
            title=box.property("i18n_accessibleName"),
        )
        bind(
            self,
            "toolTip",
            QT_TRANSLATE_NOOP("swiftGuard", "Back to main window"),
        )
        if box.key == "shredding":
            bind(
                self,
                "toolTip",
                QT_TRANSLATE_NOOP("swiftGuard", "Back to responses"),
            )
            self.clicked.connect(
                lambda: box.controller.reveal_box("responses")
            )
        else:
            self.clicked.connect(box.close)

    def focusInEvent(
        self,
        event: QFocusEvent,
    ) -> None:
        """
        Show the outline for keyboard navigation, not panel activation.

        :param event: Focus event carrying the navigation reason.
        :type event: QFocusEvent
        :return: None.
        :rtype: None
        """

        self._keyboard_focus = event.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        )
        super().focusInEvent(event)

    def paintEvent(
        self,
        event: QPaintEvent,
    ) -> None:
        """
        Paint the panel's circular collapse control.

        :param event: Qt paint event for this widget.
        :type event: QPaintEvent
        :return: None.
        :rtype: None
        """

        theme = THEMES[self.box.controller.theme]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(
            QColor(
                theme.selected
                if self.underMouse()
                or self.isDown()
                or self.property("feedback")
                else theme.card
            )
        )
        p.drawRoundedRect(QRectF(self.rect()), 10, 10)
        p.setPen(
            QPen(
                QColor(theme.accent),
                1.8,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        p.drawPolyline([QPointF(13, 16), QPointF(19, 10), QPointF(25, 16)])
        if self._keyboard_focus:
            paint_focus(p, self, theme.accent)


CollapseButton.__module__ = "presentation.components.buttons"
