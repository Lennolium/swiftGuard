#!/usr/bin/env python3

"""
components/window_motion.py: Window reveal and accessibility motion
settings.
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
import sys

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt
from PySide6.QtWidgets import QApplication, QWidget

REVEAL_MS = 220
DISMISS_MS = 150
# Vertical travel of panels sliding out from under the main window.
SLIDE_PX = 12


def reveal_window(
    window: QWidget,
    *,
    immediate: bool = False,
    slide: bool = False,
) -> None:
    """
    Fade a newly shown panel in, optionally sliding it into place,
    without delaying interaction.

    :param window: Top-level panel whose show event is being delivered.
    :type window: QWidget
    :param immediate: Skip motion for alarms and other urgent feedback.
    :type immediate: bool
    :param slide: Glide down into place instead of fading in place.
    :type slide: bool
    :return: None.
    :rtype: None
    """

    finish_window_reveal(window)
    if immediate or not _animated():
        return
    fade, glide = _animations(window)
    fade.setDuration(REVEAL_MS)
    fade.setEasingCurve(QEasingCurve.Type.OutCubic)
    fade.setStartValue(0.0)
    fade.setEndValue(1.0)
    window.setWindowOpacity(0.0)
    if slide:
        origin = window.pos()
        window.setProperty("revealOrigin", origin)
        glide.setDuration(REVEAL_MS)
        glide.setEasingCurve(QEasingCurve.Type.OutCubic)
        glide.setStartValue(origin - QPoint(0, SLIDE_PX))
        glide.setEndValue(origin)
        glide.start()
    fade.start()


def dismiss_window(
    window: QWidget,
    *,
    immediate: bool = False,
) -> None:
    """
    Fade a panel out, sliding it back up, before hiding it.

    :param window: Visible top-level panel to retire.
    :type window: QWidget
    :param immediate: Hide at once for alarms and other urgent state.
    :type immediate: bool
    :return: None.
    :rtype: None
    """

    if window_dismissing(window):
        return
    finish_window_reveal(window)
    if immediate or not window.isVisible() or not _animated():
        window.hide()
        return
    fade, glide = _animations(window)
    window.setProperty("windowDismissing", True)
    fade.setDuration(DISMISS_MS)
    fade.setEasingCurve(QEasingCurve.Type.InCubic)
    fade.setStartValue(1.0)
    fade.setEndValue(0.0)
    origin = window.pos()
    window.setProperty("revealOrigin", origin)
    glide.setDuration(DISMISS_MS)
    glide.setEasingCurve(QEasingCurve.Type.InCubic)
    glide.setStartValue(origin)
    glide.setEndValue(origin - QPoint(0, SLIDE_PX))
    glide.start()
    fade.start()


def window_dismissing(window: QWidget) -> bool:
    """
    Report whether a panel is fading out and only nominally visible.

    :param window: Top-level panel to inspect.
    :type window: QWidget
    :return: Whether a dismissal animation is running.
    :rtype: bool
    """

    return bool(window.property("windowDismissing"))


def retarget_window_reveal(
    window: QWidget,
    origin: QPoint,
) -> bool:
    """
    Move a running slide to a new resting place instead of snapping.

    :param window: Top-level panel that may be sliding.
    :type window: QWidget
    :param origin: New resting position chosen by the layout.
    :type origin: QPoint
    :return: Whether a running slide adopted the new position.
    :rtype: bool
    """

    glide = window.findChild(
        QPropertyAnimation,
        "windowSlide",
        Qt.FindChildOption.FindDirectChildrenOnly,
    )
    previous = window.property("revealOrigin")
    if (
        glide is None
        or previous is None
        or glide.state() != QPropertyAnimation.State.Running
    ):
        return False
    delta = origin - previous
    glide.setStartValue(glide.startValue() + delta)
    glide.setEndValue(glide.endValue() + delta)
    window.setProperty("revealOrigin", origin)
    return True


def finish_window_reveal(window: QWidget) -> None:
    """
    Jump to the end state immediately for dismissal or urgent state.

    A running reveal leaves the panel fully opaque in place; a running
    dismissal leaves it hidden.

    :param window: Top-level panel owning its optional animations.
    :type window: QWidget
    :return: None.
    :rtype: None
    """

    for name in ("windowReveal", "windowSlide"):
        animation = window.findChild(
            QPropertyAnimation,
            name,
            Qt.FindChildOption.FindDirectChildrenOnly,
        )
        if animation is not None:
            animation.stop()
    if window_dismissing(window):
        window.setProperty("windowDismissing", False)
        window.hide()
    origin = window.property("revealOrigin")
    if origin is not None:
        window.setProperty("revealOrigin", None)
        if window.pos() != origin:
            window.move(origin)
    if window.windowOpacity() != 1.0:
        window.setWindowOpacity(1.0)


def _animated() -> bool:
    """
    Check that Reduce Motion is off and the platform composites
    per-window opacity.

    :return: Whether window transitions may run.
    :rtype: bool
    """

    return motion_enabled() and QApplication.platformName() not in (
        "offscreen",
        "minimal",
        "wayland",
    )


def _animations(
    window: QWidget,
) -> tuple[QPropertyAnimation, QPropertyAnimation]:
    """
    Create or reuse the fade and slide animations owned by a panel.

    :param window: Top-level panel to animate.
    :type window: QWidget
    :return: Opacity animation and position animation.
    :rtype: tuple[QPropertyAnimation, QPropertyAnimation]
    """

    fade = window.findChild(
        QPropertyAnimation,
        "windowReveal",
        Qt.FindChildOption.FindDirectChildrenOnly,
    )
    if fade is None:
        fade = QPropertyAnimation(window, b"windowOpacity", window)
        fade.setObjectName("windowReveal")
        fade.finished.connect(lambda: finish_window_reveal(window))
    glide = window.findChild(
        QPropertyAnimation,
        "windowSlide",
        Qt.FindChildOption.FindDirectChildrenOnly,
    )
    if glide is None:
        glide = QPropertyAnimation(window, b"pos", window)
        glide.setObjectName("windowSlide")
    return fade, glide


def motion_enabled() -> bool:
    """
    Honor macOS Reduce Motion without touching monitoring preferences.

    :return: Whether optional visual transitions may run.
    :rtype: bool
    """

    if sys.platform == "darwin" and QApplication.platformName() == "cocoa":
        from AppKit import NSWorkspace

        workspace = NSWorkspace.sharedWorkspace()
        return not bool(workspace.accessibilityDisplayShouldReduceMotion())
    return True


def increased_contrast_enabled() -> bool:
    """
    Read the supported macOS increased-contrast accessibility setting.

    :return: Whether increased contrast is requested.
    :rtype: bool
    """

    if sys.platform == "darwin" and QApplication.platformName() == "cocoa":
        from AppKit import NSWorkspace

        return bool(
            NSWorkspace.sharedWorkspace().accessibilityDisplayShouldIncreaseContrast()
        )
    return False
