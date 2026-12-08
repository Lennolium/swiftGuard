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
__build__ = "2026.40"
__date__ = "2026-12-04"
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

from presentation.components.collapse_button import CollapseButton
from presentation.components.controls import FeedbackButton
from presentation.components.navigation_tile import NavigationTile
from presentation.components.sensor_tile import SensorTile
from presentation.i18n import QT_TRANSLATE_NOOP, bind, display
from presentation.styling.graphics import paint_focus
from presentation.styling.icons import icon_pixmap
from presentation.styling.themes import THEMES

__all__ = [
    "QT_TRANSLATE_NOOP",
    "THEMES",
    "TYPE_CHECKING",
    "CollapseButton",
    "FeedbackButton",
    "NavigationTile",
    "QColor",
    "QEvent",
    "QFocusEvent",
    "QFont",
    "QLinearGradient",
    "QPaintEvent",
    "QPainter",
    "QPainterPath",
    "QPen",
    "QPointF",
    "QRect",
    "QRectF",
    "QSignalBlocker",
    "Qt",
    "SensorTile",
    "annotations",
    "bind",
    "display",
    "icon_pixmap",
    "paint_focus",
]
