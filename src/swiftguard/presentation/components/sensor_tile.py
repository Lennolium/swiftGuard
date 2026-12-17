#!/usr/bin/env python3

"""
components/sensor_tile.py: Sensor monitoring control.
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
    QEasingCurve,
    QEvent,
    QPointF,
    QRectF,
    QSignalBlocker,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QPen

from presentation.components.controls import FeedbackButton
from presentation.components.sensor_icon_motion import sensor_icon_reveal
from presentation.components.window_motion import motion_enabled
from presentation.i18n import QT_TRANSLATE_NOOP, bind, display
from presentation.styling.graphics import paint_focus
from presentation.styling.icons import icon_pixmap
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    from PySide6.QtGui import QHideEvent

    from presentation.window import SwiftGuardWindow

SWITCH_MS = 200
ICON_MS = 450
STATUS_MS = 180
LOADING_DELAY_MS = 1500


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
        self._confirmed = controller.model.sensors[sensor]
        self._switch_position = float(self._confirmed)
        self._switch_start = self._switch_position
        self._icon_phase = 1.0
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setEasingCurve(QEasingCurve.Type.Linear)
        self._animation.valueChanged.connect(self._animate)
        self._status_key = self._observation_key()
        self._status_phase = 1.0
        self._status_animation = QVariantAnimation(self)
        self._status_animation.setStartValue(0.0)
        self._status_animation.setEndValue(1.0)
        self._status_animation.setDuration(STATUS_MS)
        self._status_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._status_animation.valueChanged.connect(self._animate_status)
        self._loading_visible = False
        self._loading_timer = QTimer(self)
        self._loading_timer.setSingleShot(True)
        self._loading_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._loading_timer.setInterval(LOADING_DELAY_MS)
        self._loading_timer.timeout.connect(self._show_loading)
        if self._status_key[0] == "waiting":
            self._loading_timer.start()
        bind(
            self,
            "accessibleName",
            QT_TRANSLATE_NOOP("swiftGuard", "Monitor {sensor}"),
            sensor=sensor,
        )
        self.toggled.connect(self._request_sensor_change)

    def _request_sensor_change(
        self,
        enabled: bool,
    ) -> None:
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

    def set_monitoring(
        self,
        enabled: bool,
    ) -> None:
        """
        Render a confirmed selection without requesting another change.

        :param enabled: Persisted sensor selection.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        with QSignalBlocker(self):
            self.setChecked(enabled)
        changed = enabled != self._confirmed
        self._confirmed = enabled
        if not self.isVisible() or not motion_enabled():
            self._settle_motion()
        elif changed:
            self._animation.stop()
            self._switch_start = self._switch_position
            self._icon_phase = 0.0 if enabled else 1.0
            self._animation.setDuration(ICON_MS if enabled else SWITCH_MS)
            self._animation.start()
        self._update_observation()

    def _observation_key(self) -> tuple[str, bool]:
        """
        Identify status changes without treating translations as state.

        :return: Observation state and whether a ready sensor is armed.
        :rtype: tuple[str, bool]
        """

        state = self.controller.model.observation_state(self.sensor)
        return state, state == "ready" and self.controller.model.armed

    def _update_observation(self) -> None:
        """
        Animate routine status changes without delaying failure notices.

        :return: None.
        :rtype: None
        """

        previous = self._status_key
        current = self._observation_key()
        self._status_key = current
        if current[0] != "waiting":
            self._loading_timer.stop()
            self._loading_visible = False
        elif not self._loading_visible and not self._loading_timer.isActive():
            self._loading_timer.start()
        if (
            not self.isVisible()
            or not motion_enabled()
            or "unavailable" in (previous[0], current[0])
        ):
            self._settle_status()
        elif current != previous:
            self._status_animation.stop()
            self._status_phase = 0.0
            self._status_animation.start()

    def _show_loading(self) -> None:
        """
        Reveal a sustained acquisition without affecting its real state.

        :return: None.
        :rtype: None
        """

        self._loading_timer.stop()
        if (
            getattr(self.controller, "_resources_closed", False)
            or self._observation_key()[0] != "waiting"
        ):
            return
        self._loading_visible = True
        if self.isVisible() and motion_enabled():
            self._status_animation.stop()
            self._status_phase = 0.0
            self._status_animation.start()
        else:
            self._settle_status()
        self.update()

    def _animate_status(
        self,
        value: float,
    ) -> None:
        """
        Fade in the current status without showing stale text.

        :param value: Eased animation progress.
        :type value: float
        :return: None.
        :rtype: None
        """

        if not motion_enabled():
            self._settle_status()
            return
        self._status_phase = float(value)
        self.update()

    def _settle_status(self) -> None:
        """
        Stop the decorative transition at the current status.

        :return: None.
        :rtype: None
        """

        self._status_animation.stop()
        self._status_phase = 1.0
        self.update()

    def _animate(
        self,
        value: float,
    ) -> None:
        """
        Advance the switch and the one-shot activation accent.

        :param value: Linear animation progress.
        :type value: float
        :return: None.
        :rtype: None
        """

        if not motion_enabled():
            self._settle_motion()
            return
        elapsed = float(value) * self._animation.duration()
        phase = min(1.0, elapsed / SWITCH_MS)
        eased = 1.0 - (1.0 - phase) ** 3
        target = float(self._confirmed)
        self._switch_position = (
            self._switch_start + (target - self._switch_start) * eased
        )
        self._icon_phase = float(value) if self._confirmed else 1.0
        self.update()

    def _settle_motion(self) -> None:
        """
        Stop decorative work and show the confirmed selection.

        :return: None.
        :rtype: None
        """

        self._animation.stop()
        self._switch_position = float(self._confirmed)
        self._icon_phase = 1.0
        self.update()

    def hideEvent(
        self,
        event: QHideEvent,
    ) -> None:
        """
        Settle transitions when the sensor panel is hidden.

        :param event: Qt hide event.
        :type event: QHideEvent
        :return: None.
        :rtype: None
        """

        self._settle_motion()
        self._settle_status()
        super().hideEvent(event)

    def _minimum_height(self) -> int:
        """
        Reserve extra vertical space for larger inherited fonts.

        :return: Minimum tile height in logical pixels.
        :rtype: int
        """

        return 112 + 3 * max(0, self.fontMetrics().height() - 18)

    def changeEvent(
        self,
        event: QEvent,
    ) -> None:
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

    def paintEvent(
        self,
        event: QPaintEvent,
    ) -> None:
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
        symbol = icon_pixmap(self.symbol, color, 24, self.devicePixelRatioF())
        if (
            self._icon_phase < 1.0
            and state not in ("waiting", "unavailable")
            and self.symbol in ("wifi", "bluetooth", "usb", "power")
        ):
            p.save()
            p.translate(16, 17)
            p.drawPixmap(
                0,
                0,
                icon_pixmap(
                    self.symbol, theme.muted, 24, self.devicePixelRatioF()
                ),
            )
            p.setClipPath(sensor_icon_reveal(self.symbol, self._icon_phase))
            p.drawPixmap(0, 0, symbol)
            p.restore()
        else:
            p.drawPixmap(16, 17, symbol)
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
        p.save()
        p.setOpacity(0.75 + 0.25 * self._status_phase)
        text = (
            ""
            if state == "waiting" and not self._loading_visible
            else self.observation_text()
        )
        p.drawText(
            QPointF(16, 93 + 3 * extra),
            p.fontMetrics().elidedText(
                text,
                Qt.TextElideMode.ElideRight,
                max(0, self.width() - 32),
            ),
        )
        p.restore()
        switch = QRectF(self.width() - 57, 19, 40, 23)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.accent if active else "#bac2cb"))
        p.drawRoundedRect(switch, 11, 11)
        p.setBrush(QColor("white"))
        p.drawEllipse(
            QPointF(
                switch.left() + 12 + 16 * self._switch_position,
                switch.center().y(),
            ),
            8,
            8,
        )
        paint_focus(p, self, theme.accent, radius=13)

    def _observation_color(
        self,
        state: str,
        active: bool,
    ) -> str:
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
