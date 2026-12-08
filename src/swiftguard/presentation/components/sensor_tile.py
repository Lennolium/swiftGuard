#!/usr/bin/env python3

"""
components/sensor_tile.py: Sensor monitoring control.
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

from PySide6.QtCore import QEvent, QPointF, QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QPen

from presentation.components.controls import FeedbackButton
from presentation.i18n import QT_TRANSLATE_NOOP, bind, display
from presentation.styling.graphics import paint_focus
from presentation.styling.icons import icon_pixmap
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow


class SensorTile(FeedbackButton):
    """
    Checkable sensor control showing its icon and monitoring state.
    """

    def __init__(
        self,
        controller: SwiftGuardWindow,
        sensor: str,
        symbol: str,
        description: str,
    ) -> None:
        """
        Initialize a sensor tile and bind it to the demo model.

        :param controller: Main window owning the sensor settings.
        :type controller: SwiftGuardWindow
        :param sensor: Model key for this monitored area.
        :type sensor: str
        :param symbol: Icon name representing the sensor.
        :type symbol: str
        :param description: Short explanatory text for the sensor.
        :type description: str
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.controller, self.sensor, self.symbol, self.description = (
            controller,
            sensor,
            symbol,
            description,
        )
        self.setCheckable(True)
        self.setMinimumHeight(self._minimum_height())
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        bind(
            self,
            "accessibleName",
            QT_TRANSLATE_NOOP("swiftGuard", "Monitor {sensor}"),
            sensor=sensor,
        )
        self.toggled.connect(self._request_sensor_change)

    def _request_sensor_change(self, enabled: bool) -> None:
        """
        Keep the displayed sensor state until authorization succeeds.

        :param enabled: Requested monitoring state.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        with QSignalBlocker(self):
            self.setChecked(self.controller.model.sensors[self.sensor])
        if not self.controller.authentication_active:
            self.controller.model.request_sensor_change(self.sensor, enabled)

    def _minimum_height(self) -> int:
        """
        Reserve extra vertical space for larger inherited fonts.

        :return: Minimum tile height in logical pixels.
        :rtype: int
        """

        return 112 + 3 * max(0, self.fontMetrics().height() - 18)

    def changeEvent(self, event: QEvent) -> None:
        """
        Adapt the tile height when its inherited font changes.

        :param event: Qt widget change event.
        :type event: QEvent
        :return: None.
        :rtype: None
        """

        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.setMinimumHeight(self._minimum_height())
            self.updateGeometry()

    def observation_text(self) -> str:
        """
        Describe acquisition separately from the monitoring selection.

        :return: Localized sensor health or exclusion text.
        :rtype: str
        """

        state = self.controller.model.observation_state(self.sensor)
        if state == "excluded":
            return display(QT_TRANSLATE_NOOP("swiftGuard", "○ Excluded"))
        if state == "unavailable":
            return display(QT_TRANSLATE_NOOP("swiftGuard", "Unavailable"))
        if state == "waiting":
            return display(QT_TRANSLATE_NOOP("swiftGuard", "Fetching data…"))
        return display(
            QT_TRANSLATE_NOOP("swiftGuard", "● Monitored")
            if self.controller.model.armed
            else QT_TRANSLATE_NOOP("swiftGuard", "● Ready · protection paused")
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        """
        Paint the sensor icon, title, and current checked state.

        :param event: Qt paint event for this widget.
        :type event: QPaintEvent
        :return: None.
        :rtype: None
        """

        theme = THEMES[self.controller.theme]
        active = self.isChecked()
        state = self.controller.model.observation_state(self.sensor)
        color = self._observation_color(state, active)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(
            QPen(
                QColor(
                    color
                    if self.underMouse() or state == "unavailable"
                    else theme.line
                ),
                1,
            )
        )
        p.setBrush(
            QColor(
                theme.selected
                if self.isDown() or self.property("feedback")
                else theme.card
                if active
                else theme.background
            )
        )
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 16, 16)
        p.drawPixmap(
            16,
            17,
            icon_pixmap(self.symbol, color, 24, self.devicePixelRatioF()),
        )
        font = p.font()
        font.setPixelSize(max(14, self.fontMetrics().height()))
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor(theme.ink))
        title = p.fontMetrics().elidedText(
            display(self.sensor),
            Qt.TextElideMode.ElideRight,
            max(0, self.width() - 115),
        )
        extra = max(0, self.fontMetrics().height() - 18)
        p.drawText(50, 34 + extra, title)
        font.setPixelSize(max(11, self.fontMetrics().height() - 3))
        font.setWeight(QFont.Weight.Normal)
        p.setFont(font)
        p.setPen(QColor(theme.muted))
        description = p.fontMetrics().elidedText(
            display(self.description),
            Qt.TextElideMode.ElideRight,
            max(0, self.width() - 32),
        )
        p.drawText(16, 65 + 2 * extra, description)
        p.setPen(QColor(color))
        p.drawText(
            16,
            93 + 3 * extra,
            p.fontMetrics().elidedText(
                self.observation_text(),
                Qt.TextElideMode.ElideRight,
                max(0, self.width() - 32),
            ),
        )
        switch = QRectF(self.width() - 57, 19, 40, 23)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.accent if active else "#bac2cb"))
        p.drawRoundedRect(switch, 11, 11)
        p.setBrush(QColor("white"))
        p.drawEllipse(
            QPointF(
                switch.right() - 12 if active else switch.left() + 12,
                switch.center().y(),
            ),
            8,
            8,
        )
        paint_focus(p, self, theme.accent, radius=13)

    def _observation_color(self, state: str, active: bool) -> str:
        """
        Give an unavailable or waiting observation priority over arming.

        :param state: Model observation state.
        :param active: Whether the sensor is selected.
        :return: Foreground color used for the sensor state.
        :rtype: str
        """

        theme = THEMES[self.controller.theme]
        if state == "unavailable":
            return "#f28b82" if theme.dark else "#ad3d3d"
        return theme.accent if active and state != "waiting" else theme.muted


SensorTile.__module__ = "presentation.components.buttons"
