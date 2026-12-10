#!/usr/bin/env python3

"""
components/motion.py: Compatibility exports for bounded visual
feedback transitions.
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
from PySide6.QtWidgets import QApplication

from presentation.components.device_motion import fade_device_row
from presentation.components.label_motion import (
    FadingSnapshot,
    TransitionLabel,
    _set_label_color,  # noqa: F401
    clear_snapshot,
    transition_label_color,
)
from presentation.components.notice_motion import (
    InlineReveal,
    reveal_notice,
)
from presentation.components.window_motion import (
    dismiss_window,
    finish_window_reveal,
    increased_contrast_enabled,
    motion_enabled,
    retarget_window_reveal,
    reveal_window,
    window_dismissing,
)

__all__ = [
    "FadingSnapshot",
    "InlineReveal",
    "QApplication",
    "TransitionLabel",
    "clear_snapshot",
    "dismiss_window",
    "fade_device_row",
    "finish_window_reveal",
    "increased_contrast_enabled",
    "motion_enabled",
    "retarget_window_reveal",
    "reveal_notice",
    "reveal_window",
    "transition_label_color",
    "window_dismissing",
]
