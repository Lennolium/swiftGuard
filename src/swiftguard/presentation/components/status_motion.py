#!/usr/bin/env python3

"""
components/status_motion.py: Optional status-indicator motion.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

from typing import TYPE_CHECKING

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QLabel

from presentation.components.window_motion import motion_enabled
from presentation.styling.icons import icon_pixmap

if TYPE_CHECKING:
    from PySide6.QtGui import QHideEvent, QPaintEvent, QShowEvent

FADE_MS = 120
PAUSE_DRAW_MS = 320
SHIELD_DRAW_MS = 650
PULSE_MS = 2400
PULSE_REST_MS = 1000


class _AnimatedIndicator(QLabel):
    """
    Repaint decoration only while the indicator is visible.
    """

    def __init__(self) -> None:
        """
        Initialize the shared animation clock.

        :return: None.
        :rtype: None
        """

        super().__init__()
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        self._motion_check = QElapsedTimer()

    def _active(self) -> bool:
        """
        Report whether optional motion is needed.

        :return: Whether to animate.
        :rtype: bool
        """

        raise NotImplementedError

    def _sync_timer(self) -> None:
        """
        Start or stop the timer according to visibility and preferences.

        :return: None.
        :rtype: None
        """

        if self.isVisible() and self._active() and motion_enabled():
            if not self._timer.isActive():
                self._clock.start()
                self._motion_check.start()
                self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def _tick(self) -> None:
        """
        Repaint and periodically recheck the motion preference.

        :return: None.
        :rtype: None
        """

        if self._motion_check.elapsed() >= 500:
            self._motion_check.restart()
            if not motion_enabled():
                self._timer.stop()
                self.update()
                return
        self.update()

    def showEvent(
        self,
        event: QShowEvent,
    ) -> None:
        """
        Start motion when the indicator becomes visible.

        :param event: Qt visibility event.
        :type event: QShowEvent
        :return: None.
        :rtype: None
        """

        super().showEvent(event)
        self._sync_timer()

    def hideEvent(
        self,
        event: QHideEvent,
    ) -> None:
        """
        Stop repaints when the indicator is hidden.

        :param event: Qt visibility event.
        :type event: QHideEvent
        :return: None.
        :rtype: None
        """

        self._timer.stop()
        super().hideEvent(event)


class HelperIndicator(_AnimatedIndicator):
    """
    Keep the dot solid while a thin ripple moves outward.
    """

    def __init__(self) -> None:
        """
        Initialize the helper indicator.

        :return: None.
        :rtype: None
        """

        super().__init__()
        self.setFixedSize(16, 16)
        self._color = QColor("#b17c13")
        self._pulse = False

    def set_status(
        self,
        color: str,
        *,
        pulse: bool,
    ) -> None:
        """
        Update the dot and its optional halo.

        :param color: Current status color.
        :type color: str
        :param pulse: Whether the halo should animate.
        :type pulse: bool
        :return: None.
        :rtype: None
        """

        self._color = QColor(color)
        self._pulse = pulse
        self.setStyleSheet(f"color: {color};")
        self._sync_timer()

    def _active(self) -> bool:
        """
        Report whether the halo should animate.

        :return: Whether the halo is enabled.
        :rtype: bool
        """

        return self._pulse

    def paintEvent(
        self,
        event: QPaintEvent,
    ) -> None:
        """
        Draw the halo and solid status dot.

        :param event: Qt paint event.
        :type event: QPaintEvent
        :return: None.
        :rtype: None
        """

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._pulse and self._timer.isActive():
            elapsed = self._clock.elapsed() % 2800
            if elapsed < 1600:
                phase = elapsed / 1600
                ripple = QColor(self._color)
                ripple.setAlphaF(0.65 * (1 - phase))
                painter.setPen(QPen(ripple, 1))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                radius = 4 + phase * 3.5
                painter.drawEllipse(QPointF(8, 8), radius, radius)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(QRectF(4, 4, 8, 8))


def _paths(symbol: str) -> list[QPainterPath]:
    """
    Reproduce the existing shield and pause icon paths.

    :param symbol: Icon name.
    :type symbol: str
    :return: Paths for progressive drawing.
    :rtype: list[QPainterPath]
    """

    if symbol == "pause":
        left, right = QPainterPath(QPointF(8, 5)), QPainterPath(QPointF(16, 5))
        left.lineTo(8, 19)
        right.lineTo(16, 19)
        return [left, right]
    shield = QPainterPath(QPointF(12, 3))
    shield.lineTo(20, 6)
    shield.lineTo(20, 12)
    shield.cubicTo(20, 17, 15, 20, 12, 22)
    shield.cubicTo(9, 20, 4, 17, 4, 12)
    shield.lineTo(4, 6)
    shield.closeSubpath()
    check = QPainterPath(QPointF(8, 12))
    check.lineTo(11, 15)
    check.lineTo(16, 9)
    return [shield, check]


class ProtectionIndicator(_AnimatedIndicator):
    """
    Fade between drawn status icons and pulse the active shield contour.
    """

    def __init__(self) -> None:
        """
        Initialize the protection indicator.

        :return: None.
        :rtype: None
        """

        super().__init__()
        self.setFixedSize(56, 56)
        self._symbol = ""
        self._color = "#000000"
        self._pulse = False
        self._drawing = False
        self._draw_clock = QElapsedTimer()
        self._outgoing: QPixmap | None = None

    def set_status(
        self,
        symbol: str,
        color: str,
        *,
        pulse: bool,
        animate: bool,
    ) -> None:
        """
        Publish the icon and update its optional animation.

        :param symbol: Current icon name.
        :type symbol: str
        :param color: Current icon color.
        :type color: str
        :param pulse: Whether to animate the surrounding shield contour.
        :type pulse: bool
        :param animate: Whether a normal icon change may be drawn.
        :type animate: bool
        :return: None.
        :rtype: None
        """

        previous = self._symbol
        changing = bool(
            {previous, symbol} == {"shield", "pause"}
            and animate
            and self.isVisible()
            and motion_enabled()
        )
        if symbol != previous:
            self._outgoing = self._icon_snapshot() if changing else None
        self._symbol = symbol
        self._color = color
        self._pulse = pulse
        if symbol != previous:
            self._drawing = changing
            if self._drawing:
                self._draw_clock.start()
        elif not animate:
            self._drawing = False
            self._outgoing = None
        self._sync_timer()

    def _icon_snapshot(self) -> QPixmap:
        """
        Capture only the visible symbol, including an interrupted fade.

        :return: Density-aware transparent icon snapshot.
        :rtype: QPixmap
        """

        ratio = self.devicePixelRatioF()
        snapshot = QPixmap(
            round(self.width() * ratio), round(self.height() * ratio)
        )
        snapshot.setDevicePixelRatio(ratio)
        snapshot.fill(Qt.GlobalColor.transparent)
        painter = QPainter(snapshot)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._paint_icon(painter)
        painter.end()
        return snapshot

    def _active(self) -> bool:
        """
        Report whether the icon or contour needs animation.

        :return: Whether optional motion is active.
        :rtype: bool
        """

        return self._pulse or self._drawing

    def _tick(self) -> None:
        """
        Finish the sequential fade and reveal before starting the pulse.

        :return: None.
        :rtype: None
        """

        duration = PAUSE_DRAW_MS if self._symbol == "pause" else SHIELD_DRAW_MS
        if self._drawing and self._draw_clock.elapsed() >= FADE_MS + duration:
            self._drawing = False
            self._outgoing = None
            self._clock.restart()
            if not self._pulse:
                self._timer.stop()
        super()._tick()
        if self._drawing and not self._timer.isActive():
            self._drawing = False
            self._outgoing = None

    def hideEvent(
        self,
        event: QHideEvent,
    ) -> None:
        """
        Finish the reveal when the indicator is hidden.

        :param event: Qt visibility event.
        :type event: QHideEvent
        :return: None.
        :rtype: None
        """

        self._drawing = False
        self._outgoing = None
        super().hideEvent(event)

    def paintEvent(
        self,
        event: QPaintEvent,
    ) -> None:
        """
        Paint the optional shield contour and current status icon.

        :param event: Qt paint event.
        :type event: QPaintEvent
        :return: None.
        :rtype: None
        """

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._symbol:
            return
        if (
            self._pulse
            and self._symbol == "shield"
            and not self._drawing
            and self._timer.isActive()
        ):
            self._paint_pulse(painter)
        self._paint_icon(painter)

    def _paint_pulse(
        self,
        painter: QPainter,
    ) -> None:
        """
        Expand only the shield outline, then leave a quiet interval.

        :param painter: Active widget painter.
        :type painter: QPainter
        :return: None.
        :rtype: None
        """

        elapsed = self._clock.elapsed() % (PULSE_MS + PULSE_REST_MS)
        if elapsed >= PULSE_MS:
            return
        phase = elapsed / PULSE_MS
        color = QColor(self._color)
        color.setAlphaF(0.75 * (1 - phase))
        painter.save()
        painter.translate(self.width() / 2, self.height() / 2)
        scale = 1 + phase * 0.54
        painter.scale(scale, scale)
        painter.translate(-19, -19)
        painter.scale(38 / 24, 38 / 24)
        pen = QPen(color, 1.5)
        pen.setCosmetic(True)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(_paths("shield")[0])
        painter.restore()

    def _paint_icon(
        self,
        painter: QPainter,
    ) -> None:
        """
        Fade the outgoing symbol before drawing the incoming symbol.

        :param painter: Active widget or snapshot painter.
        :type painter: QPainter
        :return: None.
        :rtype: None
        """

        if not self._drawing or not self._timer.isActive():
            painter.drawPixmap(
                QPointF((self.width() - 38) / 2, (self.height() - 38) / 2),
                icon_pixmap(
                    self._symbol, self._color, 38, self.devicePixelRatioF()
                ),
            )
            return
        elapsed = self._draw_clock.elapsed()
        if elapsed < FADE_MS:
            if self._outgoing is not None:
                painter.save()
                painter.setOpacity(1 - elapsed / FADE_MS)
                painter.drawPixmap(QPointF(0, 0), self._outgoing)
                painter.restore()
            return
        duration = PAUSE_DRAW_MS if self._symbol == "pause" else SHIELD_DRAW_MS
        progress = min(1.0, (elapsed - FADE_MS) / duration)
        painter.translate((self.width() - 38) / 2, (self.height() - 38) / 2)
        painter.scale(38 / 24, 38 / 24)
        pen = QPen(
            QColor(self._color), 2.4 if self._symbol == "pause" else 1.7
        )
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        for index, path in enumerate(_paths(self._symbol)):
            portion = min(1.0, max(0.0, progress * 1.5 - index * 0.5))
            if portion == 0:
                continue
            partial = QPainterPath(path.pointAtPercent(0))
            for step in range(1, 51):
                partial.lineTo(path.pointAtPercent(portion * step / 50))
            painter.drawPath(partial)
