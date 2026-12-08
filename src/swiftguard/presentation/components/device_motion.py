#!/usr/bin/env python3

"""
components/device_motion.py: Bounded transitions for live device
rows.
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
from PySide6.QtCore import QEasingCurve, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

from presentation.components.window_motion import motion_enabled


def fade_device_row(widget: QWidget) -> None:
    """
    Fade a changed device into place without replacing its controls.

    :param widget: Live row after its connection and controls update.
    :type widget: QWidget
    :return: None.
    :rtype: None
    """

    if not widget.isVisible() or not motion_enabled():
        return
    animation = widget.findChild(QPropertyAnimation, "deviceConnectionFade")
    if animation is not None:
        animation.stop()
        animation.setObjectName("")
        animation.deleteLater()
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    animation = QPropertyAnimation(effect, b"opacity", widget)
    animation.setObjectName("deviceConnectionFade")
    animation.setDuration(160)
    animation.setStartValue(0.35)
    animation.setEndValue(1.0)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    # Qt accepts null for removal; PySide's stub omits that overload.
    animation.finished.connect(
        lambda: widget.setGraphicsEffect(None)  # type: ignore[arg-type]
    )
    animation.finished.connect(animation.deleteLater)
    animation.start()
