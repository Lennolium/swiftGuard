#!/usr/bin/env python3

"""
ui.py: Compatibility entry API for the swiftGuard presentation.

Existing launchers and UI consumers can keep importing the controller,
capture entry point, palettes and visual helpers here. Implementations
and internal dependencies live in ``presentation`` and never import this
facade.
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
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication

from presentation.app.application import capture_cluster, main
from presentation.components.buttons import (
    CollapseButton,
    NavigationTile,
    SensorTile,
)
from presentation.components.delegates import EventDelegate
from presentation.components.widgets import (
    Box,
    DragTitle,
    QuitDialog,
    Surface,
    action,
    caption,
    clamp_rect,
    horizontal,
    vertical,
)
from presentation.i18n import QT_TRANSLATE_NOOP, interface_text
from presentation.styling.graphics import (
    BRANDING,
    banner_pixmap,
    global_point,
    grain_texture,
    normal_tray_icon,
    tray_template,
)
from presentation.styling.icons import icon, icon_pixmap
from presentation.styling.themes import THEMES, Theme
from presentation.window import RuleValues, SwiftGuardWindow

__all__ = [
    "BRANDING",
    "QT_TRANSLATE_NOOP",
    "THEMES",
    "Box",
    "CollapseButton",
    "DragTitle",
    "EventDelegate",
    "NavigationTile",
    "QApplication",
    "QCursor",
    "QuitDialog",
    "RuleValues",
    "SensorTile",
    "Surface",
    "SwiftGuardWindow",
    "Theme",
    "action",
    "banner_pixmap",
    "caption",
    "capture_cluster",
    "clamp_rect",
    "global_point",
    "grain_texture",
    "horizontal",
    "icon",
    "icon_pixmap",
    "interface_text",
    "main",
    "normal_tray_icon",
    "tray_template",
    "vertical",
]
