#!/usr/bin/env python3

"""
components/buttons.py: Themed navigation, collapse and
sensor buttons.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"


# Imports.

from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QEvent,
    QPointF,
    QRect,
    QRectF,
    QSignalBlocker,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
)

from presentation.components.controls import (
    FeedbackButton,
)
from presentation.i18n import (
    QT_TRANSLATE_NOOP,
    bind,
    display,
)
from presentation.styling.graphics import paint_focus
from presentation.styling.icons import icon_pixmap
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    from presentation.components.widgets import Box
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
            display(self.hint),
        )


class CollapseButton(FeedbackButton):
    """
    Compact button that hides its containing floating panel.
    """

    def __init__(self, box: Box) -> None:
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

    def focusInEvent(self, event: QFocusEvent) -> None:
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

    def paintEvent(self, event: QPaintEvent) -> None:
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
