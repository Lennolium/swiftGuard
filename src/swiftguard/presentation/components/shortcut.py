#!/usr/bin/env python3

"""
components/shortcut.py: Record explicit shortcuts in a focused button.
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
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QKeyEvent,
    QKeySequence,
    QPainter,
    QPaintEvent,
)
from PySide6.QtWidgets import QWidget

from core.platform.shortcut import KEY_CODES, shortcut_parts
from presentation.components.controls import FeedbackButton
from presentation.i18n import QT_TRANSLATE_NOOP, bind
from presentation.styling.graphics import paint_focus
from presentation.styling.icons import icon
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow


class ShortcutRemoveButton(FeedbackButton):
    """
    Match the shredding selection's compact red removal cross.
    """

    def __init__(
        self,
        controller: SwiftGuardWindow,
        title: str,
    ) -> None:
        """
        Create a keyboard-accessible removal control.

        :param controller: Window supplying the current theme.
        :type controller: SwiftGuardWindow
        :param title: Translatable name of the shortcut action.
        :type title: str
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.controller = controller
        self.setFixedSize(29, 29)
        self.setProperty("role", "icon")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        for attribute in ("toolTip", "accessibleName"):
            bind(
                self,
                attribute,
                QT_TRANSLATE_NOOP("swiftGuard", "Remove shortcut: {title}"),
                title=title,
            )

    def paintEvent(
        self,
        event: QPaintEvent,
    ) -> None:
        """
        Draw the themed red cross and its hover/focus outline.

        :param event: Qt paint request.
        :type event: QPaintEvent
        :return: None.
        :rtype: None
        """

        theme = THEMES[self.controller.theme]
        hovered = self.underMouse()
        color = "#d66f65" if theme.dark else "#a43c35"
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if hovered:
            painter.setPen(QColor(color))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 6, 6)
            color = "#f18a7e" if theme.dark else "#bf4539"
        icon("close", color, 17).paint(
            painter, self.rect().adjusted(6, 6, -6, -6)
        )
        paint_focus(painter, self, theme.accent, 6, inset=2)


class ShortcutRecorder(FeedbackButton):
    """
    Capture one intentional chord without observing background typing.
    """

    shortcutChanged = Signal(str)
    recordingChanged = Signal(bool)
    invalid = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
    ) -> None:
        """
        Initialize a themed keyboard-accessible capture button.

        :param parent: Optional owning settings widget.
        :type parent: QWidget or None
        :return: None.
        :rtype: None
        """

        self.shortcut_value = ""
        self.recording = False
        super().__init__()
        self.setParent(parent)
        self.setMinimumHeight(34)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.clicked.connect(self.toggle_recording)
        bind(
            self,
            "toolTip",
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Click and press your shortcut. Escape cancels; "
                "Backspace or Delete disables it.",
            ),
        )
        self.set_shortcut("")

    def set_shortcut(
        self,
        shortcut: str,
    ) -> None:
        """
        Display the saved choice without emitting an edit.

        :param shortcut: Verified choice, or empty to disable.
        :type shortcut: str
        :return: None.
        :rtype: None
        """

        self.shortcut_value = shortcut
        if self.recording:
            return
        if shortcut:
            bind(self, "text", shortcut.split("@")[0].replace("Alt", "Option"))
        else:
            bind(
                self,
                "text",
                QT_TRANSLATE_NOOP("swiftGuard", "Set shortcut"),
            )

    def toggle_recording(self) -> None:
        """
        Begin capture or cancel a second click.

        :return: None.
        :rtype: None
        """

        if self.recording:
            self.cancel_recording()
            return
        self.recording = True
        self.setChecked(True)
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self.invalid.emit("")
        bind(
            self,
            "text",
            QT_TRANSLATE_NOOP("swiftGuard", "Press shortcut…"),
        )
        self.recordingChanged.emit(True)

    def cancel_recording(self) -> None:
        """
        Retain the saved shortcut and stop intercepting local keys.

        :return: None.
        :rtype: None
        """

        if self.recording:
            self.recording = False
            self.setChecked(False)
            self.invalid.emit("")
            self.recordingChanged.emit(False)
            self.set_shortcut(self.shortcut_value)

    def accept_shortcut(
        self,
        shortcut: str,
    ) -> None:
        """
        Validate a captured or already registered chord before editing.

        :param shortcut: Candidate canonical chord or empty to disable.
        :type shortcut: str
        :return: None.
        :rtype: None
        """

        if not self.recording:
            return
        try:
            if shortcut:
                shortcut_parts(shortcut)
        except ValueError:
            self.invalid.emit(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Use at least two modifiers and A–Z, 0–9 or "
                    "F1–F12. Known system shortcuts are unavailable.",
                )
            )
            return
        self.cancel_recording()
        self.shortcutChanged.emit(shortcut)

    def event(
        self,
        event: QEvent,
    ) -> bool:
        """
        Keep application shortcuts from consuming captured keys.

        :param event: Incoming Qt event.
        :type event: QEvent
        :return: Whether this control consumed the event.
        :rtype: bool
        """

        if self.recording and event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(
        self,
        event: QKeyEvent,
    ) -> None:
        """
        Record supported physical keys using macOS modifier semantics.

        :param event: Focused keyboard input.
        :type event: QKeyEvent
        :return: None.
        :rtype: None
        """

        if not self.recording:
            super().keyPressEvent(event)
            return
        if event.isAutoRepeat():
            return
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.cancel_recording()
            return
        if key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete) and (
            event.modifiers() == Qt.KeyboardModifier.NoModifier
        ):
            self.accept_shortcut("")
            return
        if key in (
            Qt.Key.Key_Control,
            Qt.Key.Key_Meta,
            Qt.Key.Key_Alt,
            Qt.Key.Key_Shift,
            Qt.Key.Key_AltGr,
        ):
            return
        self.accept_shortcut(self._recorded_shortcut(event))
        event.accept()

    @staticmethod
    def _recorded_shortcut(event: QKeyEvent) -> str:
        """
        Encode a physical key and modifiers in the saved shortcut form.

        :param event: Non-repeated key press accepted for recording.
        :return: Shortcut including the native virtual key code.
        :rtype: str
        """

        key = event.key()
        control, command = (
            (
                Qt.KeyboardModifier.MetaModifier,
                Qt.KeyboardModifier.ControlModifier,
            )
            if sys.platform == "darwin"
            else (
                Qt.KeyboardModifier.ControlModifier,
                Qt.KeyboardModifier.MetaModifier,
            )
        )
        modifiers = [
            name
            for name, flag in (
                ("Ctrl", control),
                ("Alt", Qt.KeyboardModifier.AltModifier),
                ("Shift", Qt.KeyboardModifier.ShiftModifier),
                ("Cmd", command),
            )
            if event.modifiers() & flag
        ]
        label = (
            QKeySequence(key)
            .toString(QKeySequence.SequenceFormat.PortableText)
            .upper()
        )
        code = event.nativeVirtualKey()
        if not code and not event.spontaneous():
            code = KEY_CODES.get(label, -1)
        if label not in KEY_CODES and code in KEY_CODES.values():
            label = next(
                name for name, value in KEY_CODES.items() if value == code
            )
        return "+".join([*modifiers, label]) + f"@{code}"

    def focusOutEvent(
        self,
        event: QFocusEvent,
    ) -> None:
        """
        Cancel capture when focus leaves the recorder.

        :param event: Qt focus transition.
        :type event: QFocusEvent
        :return: None.
        :rtype: None
        """

        self.cancel_recording()
        super().focusOutEvent(event)
