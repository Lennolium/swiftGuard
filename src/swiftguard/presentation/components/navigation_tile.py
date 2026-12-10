#!/usr/bin/env python3

"""
components/navigation_tile.py: Navigation panel launcher.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"


# Imports.
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QRect, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
)

from presentation.components.controls import FeedbackButton
from presentation.i18n import QT_TRANSLATE_NOOP, bind, display
from presentation.styling.icons import icon_pixmap
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow


class NavigationTile(FeedbackButton):
    """
    Checkable panel launcher showing an icon, title, and short hint.
    """

    def __init__(
        self,
        controller: SwiftGuardWindow,
        key: str,
        title: str,
        symbol: str,
        hint: str,
    ) -> None:
        """
        Initialize a navigation tile and connect it to its panel.

        :param controller: Main window that owns the tile and target
            panel.
        :type controller: SwiftGuardWindow
        :param key: Key identifying the panel in the controller's box
            map.
        :type key: str
        :param title: Panel title shown in the tile.
        :type title: str
        :param symbol: Icon name rendered beside the title.
        :type symbol: str
        :param hint: Supporting text shown below the title.
        :type hint: str
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.controller, self.key, self.title, self.symbol, self.hint = (
            controller,
            key,
            title,
            symbol,
            hint,
        )
        self.locked_hint = ""
        self.setProperty("role", "navigation")
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.setMinimumSize(118, 92)
        bind(
            self,
            "accessibleName",
            QT_TRANSLATE_NOOP(
                "swiftGuard", "{title} · opens a separate panel"
            ),
            title=title,
        )
        bind(
            self,
            "toolTip",
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Open {title} in a separate panel"
            ),
            title=title,
        )
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(lambda: controller.toggle_box(key))

    def changeEvent(self, event: QEvent) -> None:
        """
        Drop the link cursor while the tile cannot open its panel.

        :param event: Qt state-change event for this widget.
        :type event: QEvent
        :return: None.
        :rtype: None
        """

        if event.type() == QEvent.Type.EnabledChange:
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if self.isEnabled()
                else Qt.CursorShape.ArrowCursor
            )
        super().changeEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        """
        Paint the tile, including its selected accent and panel labels.

        :param event: Qt paint event for this widget.
        :type event: QPaintEvent
        :return: None.
        :rtype: None
        """

        super().paintEvent(event)
        theme = THEMES[self.controller.theme]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.4)
        if self.isChecked():
            path = QPainterPath()
            path.addRoundedRect(
                QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10
            )
            painter.save()
            painter.setClipPath(path)
            line = QLinearGradient(0, 0, self.width(), 0)
            colors = (
                theme.highlight_gradient
                or theme.glow
                or (theme.accent, theme.accent)
            )
            for index, color in enumerate(colors):
                line.setColorAt(index / max(1, len(colors) - 1), QColor(color))
            painter.fillRect(
                QRectF(0, self.height() - 3, self.width(), 3), line
            )
            painter.restore()
        painter.drawPixmap(
            13,
            12,
            icon_pixmap(
                self.symbol, theme.accent, 21, self.devicePixelRatioF()
            ),
        )
        painter.setPen(QColor(theme.ink))
        font = painter.font()
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.drawText(
            QRect(13, 40, self.width() - 24, 20),
            Qt.AlignmentFlag.AlignLeft,
            display(self.title),
        )
        font.setPixelSize(10)
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(theme.muted))
        painter.drawText(
            QRect(13, 64, self.width() - 25, 16),
            Qt.AlignmentFlag.AlignLeft,
            display(self.hint if self.isEnabled() else self.locked_hint),
        )


NavigationTile.__module__ = "presentation.components.buttons"
