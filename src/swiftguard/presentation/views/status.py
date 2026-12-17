#!/usr/bin/env python3

"""
views/status.py: Protection status and countdown rendering.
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

from PySide6.QtCore import QDate, QDateTime, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGraphicsDropShadowEffect

from presentation.components.controls import event_tone
from presentation.components.motion import (
    finish_window_reveal,
    transition_label_color,
)
from presentation.i18n import (
    QT_TRANSLATE_NOOP,
    display,
    interface_text,
    translate,
)
from presentation.pages.devices import connected_device_count
from presentation.styling.icons import icon
from presentation.styling.styles import style
from presentation.styling.themes import ALARM_GLOW, THEMES

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow


def sensor_observation_note(
    window: SwiftGuardWindow,
    *,
    include_waiting: bool = True,
) -> str:
    """
    Name failed and still-starting sensors without claiming readiness.

    :param window: Window providing current sensor states.
    :type window: SwiftGuardWindow
    :param include_waiting: Include sensors acquiring their baseline.
    :type include_waiting: bool
    :return: Localized acquisition summary.
    :rtype: str
    """

    messages = []
    for state, source in (
        (
            "unavailable",
            QT_TRANSLATE_NOOP("swiftGuard", "Sensor unavailable: {sensors}"),
        ),
        (
            "waiting",
            QT_TRANSLATE_NOOP("swiftGuard", "Fetching sensor data: {sensors}"),
        ),
    ):
        if state == "waiting" and not include_waiting:
            continue
        sensors = [
            display(sensor)
            for sensor in window.model.sensors
            if window.model.observation_state(sensor) == state
        ]
        if sensors:
            messages.append(
                translate("swiftGuard", source).format(
                    sensors=", ".join(sensors)
                )
            )
    return "\n".join(messages)


def refresh_countdown(window: SwiftGuardWindow) -> None:
    """
    Synchronize only countdown text and timing without restyling other
    pages.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    if not window.model.alarm:
        return
    animate_countdown(window)
    window.note.setText(
        translate(
            "swiftGuard",
            "%n second(s) left to defuse",
            None,
            window.model.countdown,
        )
    )


def animate_countdown(window: SwiftGuardWindow) -> None:
    """
    Update the visible countdown from elapsed monotonic time.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    if not window.model.alarm:
        window.animation.stop()
        return
    if window.rendered_countdown < 0:
        window.countdown_clock.start()
    window.rendered_countdown = window.model.countdown
    remaining = max(
        0,
        min(
            window.model.countdown,
            window.model.active_rule.grace_seconds
            - window.countdown_clock.elapsed() / 1000,
        ),
    )
    window.countdown_ring.set_countdown(
        remaining, window.model.active_rule.grace_seconds
    )


def refresh_status(window: SwiftGuardWindow) -> None:
    """
    Render protection, countdown, incident, and response-rule status.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    alarm = window.model.alarm
    critical = window.model.outcome == "critical"
    defused = window.model.outcome == "defused"
    helper_unavailable = window.maintenance.helper_unavailable
    unavailable = any(
        window.model.observation_state(sensor) == "unavailable"
        for sensor in window.model.sensors
    )
    pending = (
        window.model.armed
        and window.model.observation_pending
        and not (
            alarm
            or critical
            or defused
            or unavailable
            or helper_unavailable
            or window.model.setup_required
            or window.model.configuration_error
        )
    )
    if not pending:
        window.status_loading_timer.stop()
        window.status_loading_visible = False
    elif (
        not window.status_loading_visible
        and not window.status_loading_timer.isActive()
    ):
        window.status_loading_timer.start()
    brief_acquisition = pending and not window.status_loading_visible
    immediate = (
        alarm
        or critical
        or defused
        or unavailable
        or helper_unavailable
        or bool(window.model.configuration_error)
    )
    previous_immediate = bool(window.status.property("motionImmediate"))
    _render_countdown_state(window, alarm, critical)
    for label in (window.status, window.note):
        label.setProperty("motionImmediate", immediate)
    window.status.setText(
        translate("swiftGuard", "Critical incident")
        if critical
        else translate("swiftGuard", "Incident defused")
        if defused
        else translate("swiftGuard", "Helper unavailable")
        if helper_unavailable
        and not alarm
        and not window.model.configuration_error
        and not window.model.setup_required
        else translate("swiftGuard", "Protection active")
        if brief_acquisition
        else display(window.model.status)
    )
    window.status.setAccessibleDescription(
        sensor_observation_note(window) if brief_acquisition else ""
    )
    window.note.setProperty("elide", not window.model.setup_required)
    window.note.setWordWrap(window.model.setup_required)
    if window.model.setup_required:
        window.note.setMinimumHeight(0)
        window.note.setMaximumHeight(16777215)
    else:
        window.note.setFixedHeight(2 * window.note.fontMetrics().lineSpacing())
    window.note.setText(
        translate(
            "swiftGuard",
            "%n second(s) left to defuse",
            None,
            window.model.countdown,
        )
        if alarm
        else translate("swiftGuard", "Not defused · {status}").format(
            status=display(window.model.local_response_text)
        )
        if critical
        else translate("swiftGuard", "Stopped in time · no response triggered")
        if defused
        else translate(
            "swiftGuard",
            "Helper actions unavailable · "
            "check or start the helper in Settings",
        )
        if helper_unavailable
        and not window.model.configuration_error
        and not window.model.setup_required
        else translate(
            "swiftGuard",
            "Protection inactive. Review connected devices in Devices, "
            "choose approvals and responses, then finish setup. "
            "Nothing is approved automatically.",
        )
        if window.model.setup_required
        else translate(
            "swiftGuard", "Monitoring suspended · no protection responses"
        )
        if not window.model.armed
        else sensor_observation_note(window)
        if window.model.observation_pending and not brief_acquisition
        else translate("swiftGuard", "Connecting to helper…")
        if window.maintenance.startup_grace.isActive()
        else translate("swiftGuard", "{count}/4 sensors selected").format(
            count=window.model.ready_count
        )
    )
    window.note.setAccessibleDescription(window.note.text())
    window.pause.setText(
        translate("swiftGuard", "Defuse now")
        if alarm
        else translate("swiftGuard", "Finish setup and enable")
        if window.model.setup_required
        else translate("swiftGuard", "Pause protection")
        if window.model.armed
        else translate("swiftGuard", "Enable protection")
    )
    window.pause.setToolTip(
        ""
        if alarm or window.model.setup_required
        else translate(
            "swiftGuard",
            "Pause monitoring; changes will not trigger an alarm",
        )
        if window.model.armed
        else translate(
            "swiftGuard",
            "Resume monitoring the selected sensors for changes",
        )
    )
    symbol = "shield" if alarm else "pause" if window.model.armed else "play"
    color = (
        "#ad3d3d"
        if critical
        else "#2f7152"
        if defused
        else "#aa4d28"
        if alarm
        else "#9a7138"
        if not window.model.armed or unavailable or helper_unavailable
        else THEMES[window.theme].muted
        if window.model.observation_pending and not brief_acquisition
        else THEMES[window.theme].accent
        if window.model.ready_count
        else THEMES[window.theme].muted
    )
    transition_label_color(
        window.status,
        color,
        immediate=immediate or previous_immediate,
    )
    theme = THEMES[window.theme]
    emphasized = alarm or not window.model.armed
    background = (
        "#aa4d28" if alarm else theme.accent if emphasized else theme.card
    )
    window.pause.setStyleSheet(
        style(
            "protection-button",
            background=background,
            ink="white" if emphasized else theme.ink,
            # A border in the fill color keeps the height steady across
            # states so the button never shifts within its row.
            border=f"1px solid {background}"
            if emphasized
            else f"1px solid {theme.line}",
            # Keep the defuse button orange: lighter on hover, deeper
            # while held, never the neutral selection tint.
            hover="#b85a31" if alarm else background,
            hover_border="#b85a31" if alarm else theme.accent,
            pressed="#8f3f20" if alarm else theme.selected,
            pressed_ink="white" if alarm else theme.ink,
            pressed_border=f"1px solid {'#8f3f20' if alarm else theme.accent}",
        )
    )
    _render_defuse_glow(window, alarm)
    window.pause.setIcon(
        icon(
            symbol,
            "white"
            if alarm or not window.model.armed
            else THEMES[window.theme].ink,
            17,
        )
    )
    mark_symbol = (
        "alert"
        if helper_unavailable
        else "pause"
        if not window.model.armed
        else "shield"
    )
    window.mark.set_status(
        mark_symbol,
        color,
        pulse=bool(
            window.model.armed
            and window.model.ready_count
            and not (
                immediate
                or pending
                or window.model.setup_required
                or window.model.configuration_error
            )
        ),
        animate=not immediate and not previous_immediate,
    )
    _render_incident(window, alarm, critical, defused)
    _render_navigation_lock(window, alarm)
    tone = "alarm" if alarm else "critical" if critical else ""
    if window.brand_tone != tone:
        window.brand_tone = tone
        window.render_brand()
    _render_rule_summary(window)
    window.fit_timer.start(0)
    window.update_status_item()


def _render_defuse_glow(
    window: SwiftGuardWindow,
    alarm: bool,
) -> None:
    """
    Surround the countdown's defuse button with a soft orange glow.

    :param window: Window owning the protection button.
    :type window: SwiftGuardWindow
    :param alarm: Whether an incident countdown is active.
    :type alarm: bool
    :return: None.
    :rtype: None
    """

    if not alarm:
        if window.pause.graphicsEffect() is not None:
            window.pause.setGraphicsEffect(None)  # type: ignore[arg-type]
        return
    if window.pause.graphicsEffect() is None:
        glow = QGraphicsDropShadowEffect(window.pause)
        color = QColor(ALARM_GLOW)
        color.setAlpha(150)
        glow.setColor(color)
        glow.setBlurRadius(26)
        glow.setOffset(0, 3)
        window.pause.setGraphicsEffect(glow)


def _render_navigation_lock(
    window: SwiftGuardWindow,
    alarm: bool,
) -> None:
    """
    Dim and disable panel tiles and the settings and about icons while
    a countdown runs.

    :param window: Window owning the navigation tiles.
    :type window: SwiftGuardWindow
    :param alarm: Whether an incident countdown is active.
    :type alarm: bool
    :return: None.
    :rtype: None
    """

    if alarm:
        today = QDate.currentDate()
        critical = sum(
            event_tone(event) == "alarm"
            and QDateTime(event.time).date() == today
            for event in window.model.events
        )
        connected = connected_device_count(window)
        locked = translate("swiftGuard", "Locked")
        hints = {
            "events": translate("swiftGuard", "%n critical", None, critical),
            "sensors": locked,
            "responses": locked,
            "devices": translate(
                "swiftGuard", "%n connected", None, connected
            ),
        }
        for key, control in window.open_buttons.items():
            control.locked_hint = hints[key]
    for control in window.open_buttons.values():
        if control.isEnabled() == alarm:
            control.setEnabled(not alarm)
        control.update()
    corners = (window.settings_button, window.about_button)
    if any(button.isEnabled() == alarm for button in corners):
        for button in corners:
            button.setEnabled(not alarm)
            button.setCursor(
                Qt.CursorShape.ArrowCursor
                if alarm
                else Qt.CursorShape.PointingHandCursor
            )
        window.sync_open_buttons()


def _render_countdown_state(
    window: SwiftGuardWindow,
    alarm: bool,
    critical: bool,
) -> None:
    """
    Keep incident visibility independent of cosmetic animations.

    :param window: Window owning the countdown controls.
    :type window: SwiftGuardWindow
    :param alarm: Whether an active countdown is being displayed.
    :type alarm: bool
    :param critical: Whether to show the completed critical countdown.
    :type critical: bool
    :return: None.
    :rtype: None
    """

    if alarm or critical or window.model.configuration_error:
        for panel in (window, *window.boxes.values()):
            finish_window_reveal(panel)
    if alarm:
        if (
            window.isVisible()
            and hasattr(window, "animation")
            and not window.animation.isActive()
        ):
            window.animation.start()
        animate_countdown(window)
    else:
        window.rendered_countdown = -1
        if hasattr(window, "animation"):
            window.animation.stop()
    window.countdown_ring.setVisible(alarm or critical)
    window.mark.setVisible(not alarm and not critical)
    if critical:
        window.countdown_ring.set_countdown(0, 1, completed=True)


def _render_incident(
    window: SwiftGuardWindow,
    alarm: bool,
    critical: bool,
    defused: bool,
) -> None:
    """
    Render the incident message and acknowledgement controls.

    :param window: Window providing incident controls.
    :type window: SwiftGuardWindow
    :param alarm: Whether an incident countdown is active.
    :type alarm: bool
    :param critical: Whether the incident expired.
    :type critical: bool
    :param defused: Whether the incident was defused.
    :type defused: bool
    :return: None.
    :rtype: None
    """

    window.message_box.setVisible(
        alarm or critical or defused or window.model.response_unacknowledged
    )
    _render_incident_message(window, alarm, critical)
    background, border, message_color = (
        ("#f9e6db", "#efcdba", "#8e4027")
        if alarm
        else ("#f9e5e5", "#eec8c8", "#9c3333")
        if critical
        else ("#e6f1e9", "#c8ded0", "#2f6150")
    )
    window.message_box.setStyleSheet(
        style("incident-banner", background=background, border=border)
    )
    window.alarm_message.setStyleSheet(
        style("incident-message", color=message_color)
    )
    window.outcome_ack.setIcon(icon("close", message_color, 15))
    window.outcome_ack.setVisible(
        critical or defused or window.model.response_unacknowledged
    )


def _render_incident_message(
    window: SwiftGuardWindow,
    alarm: bool,
    critical: bool,
) -> None:
    """
    Show the trigger, expired response or defused outcome.

    :param window: Window displaying the incident.
    :param alarm: Whether the countdown is active.
    :param critical: Whether to include the local response outcome.
    :return: None.
    :rtype: None
    """

    device_name = interface_text(
        window.model.active_device or window.model.active_rule.sensor
    )
    window.alarm_message.setText(
        translate("swiftGuard", window.model.active_rule.trigger)
        if alarm and window.model.active_rule.sensor == "Power"
        else translate(
            "swiftGuard", "{device} · Unverified change detected."
        ).format(device=device_name)
        if alarm
        else translate(
            "swiftGuard",
            "{reason} · {action} · {problem}."
            if window.model.local_response_problem
            else "{reason} · {action}.",
        ).format(
            reason=display(
                translate("swiftGuard", "Instant response without delay")
                if window.model.active_rule.grace_seconds == 0
                else translate("swiftGuard", "Defuse deadline expired")
            ),
            action=display(window.model.active_rule.action),
            problem=display(window.model.local_response_text),
        )
        if critical
        else translate(
            "swiftGuard", "Defused · the planned response was prevented."
        )
    )


def _render_rule_summary(window: SwiftGuardWindow) -> None:
    """
    Render the current or active incident's response rule.

    :param window: Window providing the rule and summary control.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    rule = (
        window.model.active_rule if window.model.alarm else window.model.rule
    )
    duration = (
        display(
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Instant response · no defuse period"
            )
        )
        if (rule.grace_seconds == 0)
        else translate("swiftGuard", "{seconds} s to defuse").format(
            seconds=rule.grace_seconds
        )
    )
    window.reaction_summary.setText(
        translate("swiftGuard", "{action}  ·  {duration}  ·  {email}").format(
            action=display(rule.action),
            duration=duration,
            email=display(
                translate("swiftGuard", "Email enabled")
                if rule.email
                else translate("swiftGuard", "Email off")
            ),
        )
    )


def acknowledge_outcome(window: SwiftGuardWindow) -> None:
    """
    Clear the completed incident outcome and refresh the status display.

    :param window: Window providing the page controls and presentation
        state.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    window.model.acknowledge_outcome()
