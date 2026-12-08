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
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"


# Imports.
import sys

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtWidgets import QApplication, QWidget


def reveal_window(window: QWidget, *, immediate: bool = False) -> None:
    """
    Fade a newly shown panel without moving it or delaying interaction.

    :param window: Top-level panel whose show event is being delivered.
    :type window: QWidget
    :param immediate: Skip motion for alarms and other urgent feedback.
    :type immediate: bool
    :return: None.
    :rtype: None
    """

    finish_window_reveal(window)
    if (
        immediate
        or not motion_enabled()
        or QApplication.platformName() in ("offscreen", "minimal", "wayland")
    ):
        return
    animation = window.findChild(
        QPropertyAnimation,
        "windowReveal",
        Qt.FindChildOption.FindDirectChildrenOnly,
    )
    if animation is None:
        animation = QPropertyAnimation(window, b"windowOpacity", window)
        animation.setObjectName("windowReveal")
        animation.setDuration(150)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.finished.connect(lambda: finish_window_reveal(window))
    window.setWindowOpacity(0.0)
    animation.start()


def finish_window_reveal(window: QWidget) -> None:
    """
    Restore full opacity immediately for dismissal or urgent state.

    :param window: Top-level panel owning its optional reveal animation.
    :type window: QWidget
    :return: None.
    :rtype: None
    """

    animation = window.findChild(
        QPropertyAnimation,
        "windowReveal",
        Qt.FindChildOption.FindDirectChildrenOnly,
    )
    if animation is not None:
        animation.stop()
    if window.windowOpacity() != 1.0:
        window.setWindowOpacity(1.0)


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
