#!/usr/bin/env python3

"""
components/widgets.py: Shared layouts, surfaces, boxes and
dialogs.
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

from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

from PySide6.QtCore import (
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QHideEvent,
    QKeySequence,
    QLinearGradient,
    QMouseEvent,
    QMoveEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QRadialGradient,
    QResizeEvent,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from presentation.components.buttons import CollapseButton
from presentation.components.controls import (
    ElidedButton,
    FeedbackButton,
)
from presentation.components.motion import (
    TransitionLabel,
    dismiss_window,
    finish_window_reveal,
    reveal_window,
)
from presentation.i18n import (
    QT_TRANSLATE_NOOP,
    bind,
)
from presentation.styling.graphics import global_point, grain_texture
from presentation.styling.styles import style, stylesheet
from presentation.styling.themes import THEMES, TONE_GLOWS

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow


def vertical(
    parent: QWidget,
    margin: int = 0,
    spacing: int = 10,
) -> QVBoxLayout:
    """
    Create a vertical layout on a parent widget with uniform margins.

    :param parent: Widget that will own the layout.
    :type parent: QWidget
    :param margin: Margin applied to all four layout edges.
    :type margin: int
    :param spacing: Spacing between adjacent layout items.
    :type spacing: int
    :return: The configured vertical layout.
    :rtype: QVBoxLayout
    """

    layout = QVBoxLayout(parent)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return layout


def horizontal(spacing: int = 8) -> QHBoxLayout:
    """
    Create a horizontal layout with zero margins and chosen spacing.

    :param spacing: Spacing between adjacent layout items.
    :type spacing: int
    :return: The configured horizontal layout.
    :rtype: QHBoxLayout
    """

    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    return layout


def caption(
    value: str,
    size: int = 13,
    bold: bool = False,
    muted: bool = False,
    *,
    animated: bool = False,
) -> QLabel:
    """
    Build a translatable, word-wrapped label with style metadata.

    :param value: Text or translation source bound to the label.
    :type value: str
    :param size: Requested point size used by the shared label styler.
    :type size: int
    :param bold: Whether the label should use a heavier font weight.
    :type bold: bool
    :param muted: Whether the label should use the secondary text color.
    :type muted: bool
    :param animated: Crossfade nonurgent visible text changes.
    :type animated: bool
    :return: The configured label.
    :rtype: QLabel
    """

    widget = TransitionLabel() if animated else QLabel()
    bind(widget, "text", value)
    widget.setProperty("muted", muted)
    widget.setProperty("pointSize", size)
    widget.setProperty("boldText", bold)
    widget.setWordWrap(True)
    return widget


def action(
    value: str,
    callback: Callable[[], object] | Callable[[bool], object] | None = None,
    symbol: str | None = None,
    checkable: bool = False,
    role: str | None = None,
    elide: bool = False,
) -> FeedbackButton:
    """
    Create a styled button with optional icon, callback, and check
    state.

    :param value: Text or translation source bound to the button.
    :type value: str
    :param callback: Optional callable connected to the clicked signal.
    :type callback: Callable[[], object] or Callable[[bool], object] or
        None
    :param symbol: Optional icon name stored for the shared theme
        styler.
    :type symbol: str or None
    :param checkable: Whether the button can retain a checked state.
    :type checkable: bool
    :param role: Optional style role used by the button stylesheet.
    :type role: str or None
    :param elide: Whether long text ends in an ellipsis instead of
        widening the layout.
    :type elide: bool
    :return: The configured feedback button.
    :rtype: FeedbackButton
    """

    widget = ElidedButton() if elide else FeedbackButton()
    bind(widget, "text", value)
    widget.setProperty("symbol", symbol)
    if symbol:
        widget.setIconSize(QSize(17, 17))
    widget.setProperty("role", role)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    widget.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
    widget.setCheckable(checkable)
    widget.setMinimumHeight(34)
    if callback:
        widget.clicked.connect(callback)
    return widget


class Surface(QFrame):
    """
    Translucent rounded panel background with an optional pointer tail.
    """

    def __init__(
        self,
        controller: SwiftGuardWindow,
    ) -> None:
        """
        Create a surface that follows its controller's active theme.

        :param controller: Window that supplies palette and geometry
            state.
        :type controller: SwiftGuardWindow
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.controller = controller
        self.pointer_side: Literal["top", "bottom", "left", "right"] | None = (
            None
        )
        self.pointer_position: int = 0
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def paintEvent(
        self,
        event: QPaintEvent,
    ) -> None:
        """
        Paint the rounded panel, shadows, and optional decorative glow.

        :param event: Qt paint event for this widget.
        :type event: QPaintEvent
        :return: None.
        :rtype: None
        """

        theme = THEMES[self.controller.theme]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(13, 13, -13, -13)
        for step in range(6, 0, -1):
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(25, 35, 45, 3), step * 1.4))
            painter.drawRoundedRect(
                rect.translated(0, 2), theme.radius, theme.radius
            )
        shape = self.outline()
        fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
        fill.setColorAt(
            0,
            QColor(
                theme.background
                if self.controller.theme
                in ("high_contrast", "high_contrast_dark")
                else "#19191d"
                if theme.dark
                else "#fafbfc"
            ),
        )
        fill.setColorAt(1, QColor(theme.background))
        painter.setBrush(fill)
        painter.setPen(QPen(QColor(theme.line), 0.8))
        painter.drawPath(shape)
        if self.window() is self.controller and (
            theme.glow
            or self.controller.theme in ("default_light", "default_dark")
        ):
            painter.save()
            painter.setClipPath(shape)
            for index, value in enumerate(self._glow_colors()):
                center = QPointF(
                    rect.right() - 70 - index * 95,
                    rect.top() + 62 + index * 35,
                )
                spot = QRadialGradient(center, 185)
                color = QColor(value)
                color.setAlpha(48 if theme.dark else 34)
                spot.setColorAt(0, color)
                spot.setColorAt(
                    1, QColor(color.red(), color.green(), color.blue(), 0)
                )
                painter.fillRect(rect, spot)
            painter.drawImage(
                QPointF(rect.right() - 330, rect.top() - 125), grain_texture()
            )
            painter.restore()

    def _glow_colors(self) -> tuple[str, ...]:
        """
        Select the decorative colors for the main window surface.

        :return: Ordered glow colors for the current theme.
        :rtype: tuple[str, ...]
        """

        name = self.controller.theme
        if self.controller.brand_tone:
            return (TONE_GLOWS[self.controller.brand_tone],)
        if name == "default_light":
            return THEMES["graphite"].glow[:1]
        if name == "default_dark":
            return ("#6b8dab",)
        return THEMES[name].glow[: 1 if name == "graphite" else 2]

    def outline(self) -> QPainterPath:
        """
        Build the panel path and include a pointer tail when requested.

        :return: Rounded surface outline united with its optional
            pointer.
        :rtype: QPainterPath
        """

        rect = QRectF(self.rect()).adjusted(13, 13, -13, -13)
        theme = THEMES[self.controller.theme]
        path = QPainterPath()
        path.addRoundedRect(rect, theme.radius, theme.radius)
        side, position = self.pointer_side, self.pointer_position
        if not side:
            return path
        triangle = QPainterPath()
        if side in ("top", "bottom"):
            center = max(
                rect.left() + theme.radius + 10,
                min(position, rect.right() - theme.radius - 10),
            )
            edge, tip = (
                (rect.top() + 1, 2)
                if side == "top"
                else (rect.bottom() - 1, self.height() - 2)
            )
            triangle.moveTo(center - 10, edge)
            triangle.lineTo(center, tip)
            triangle.lineTo(center + 10, edge)
        else:
            center = max(
                rect.top() + theme.radius + 10,
                min(position, rect.bottom() - theme.radius - 10),
            )
            edge, tip = (
                (rect.left() + 1, 2)
                if side == "left"
                else (rect.right() - 1, self.width() - 2)
            )
            triangle.moveTo(edge, center - 10)
            triangle.lineTo(tip, center)
            triangle.lineTo(edge, center + 10)
        triangle.closeSubpath()
        return path.united(triangle)

    def point_toward(
        self,
        target: QPoint | None,
    ) -> None:
        """
        Aim the surface pointer toward a global point, or hide it.

        :param target: Global target point, or ``None`` to remove the
            pointer.
        :type target: QPoint or None
        :return: None.
        :rtype: None
        """

        if target is None:
            self.pointer_side = None
        else:
            local = target - global_point(self, QPoint())
            rect = self.rect().adjusted(13, 13, -13, -13)
            if local.y() < rect.top():
                self.pointer_side, self.pointer_position = "top", local.x()
            elif local.y() > rect.bottom():
                self.pointer_side, self.pointer_position = "bottom", local.x()
            elif local.x() < rect.left():
                self.pointer_side, self.pointer_position = "left", local.y()
            elif local.x() > rect.right():
                self.pointer_side, self.pointer_position = "right", local.y()
            else:
                self.pointer_side = None
        self.update()


class DragTitle(QLabel):
    """
    Title label that supports dragging non-primary floating panels.
    """

    def __init__(
        self,
        title: str,
        box: Box | QDialog,
    ) -> None:
        """
        Initialize the localized title and its draggable-window binding.

        :param title: Text bound to the label.
        :type title: str
        :param box: Window whose title is being displayed.
        :type box: Box or QDialog
        :return: None.
        :rtype: None
        """

        super().__init__()
        bind(self, "text", title)
        self.box = box
        self.movable = not isinstance(box, Box) or box.key != "main_window"
        self.offset: QPoint | None = None
        self.setProperty("pointSize", 11)
        self.setProperty("boldText", True)
        self.setCursor(
            Qt.CursorShape.ArrowCursor
            if not self.movable
            else Qt.CursorShape.SizeAllCursor
        )
        if self.movable:
            bind(
                self, "toolTip", QT_TRANSLATE_NOOP("swiftGuard", "Move window")
            )

    def mousePressEvent(
        self,
        event: QMouseEvent,
    ) -> None:
        """
        Remember the pointer offset when a movable panel is pressed.

        :param event: Mouse press delivered by Qt.
        :type event: QMouseEvent
        :return: None.
        :rtype: None
        """

        if self.movable and event.button() == Qt.MouseButton.LeftButton:
            self.offset = event.globalPosition().toPoint() - self.box.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(
        self,
        event: QMouseEvent,
    ) -> None:
        """
        Move the floating panel while keeping it inside the screen area.

        :param event: Mouse movement delivered by Qt.
        :type event: QMouseEvent
        :return: None.
        :rtype: None
        """

        if (
            self.offset is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            screen = (
                QApplication.screenAt(event.globalPosition().toPoint())
                or self.box.screen()
            )
            area = screen.availableGeometry()
            point = event.globalPosition().toPoint() - self.offset
            self.box.move(
                clamp_rect(QRect(point, self.box.size()), area).topLeft()
            )
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(
        self,
        event: QMouseEvent,
    ) -> None:
        """
        Clear the drag offset when the pointer is released.

        :param event: Mouse release delivered by Qt.
        :type event: QMouseEvent
        :return: None.
        :rtype: None
        """

        self.offset = None
        super().mouseReleaseEvent(event)


def clamp_rect(
    rect: QRect,
    area: QRect,
) -> QRect:
    """
    Fit a rectangle within an area, shrinking it if necessary.

    :param rect: Desired rectangle to constrain.
    :type rect: QRect
    :param area: Available area that must contain the result.
    :type area: QRect
    :return: A rectangle no larger than ``area`` and positioned inside
        it.
    :rtype: QRect
    """

    width, height = (
        min(rect.width(), area.width()),
        min(rect.height(), area.height()),
    )
    return QRect(
        max(area.left(), min(rect.x(), area.right() - width + 1)),
        max(area.top(), min(rect.y(), area.bottom() - height + 1)),
        width,
        height,
    )


class Box(QWidget):
    """
    Frameless top-level window hosting one main or auxiliary panel.
    """

    def __init__(
        self,
        controller: SwiftGuardWindow,
        key: str,
        title: str,
        size: QSize,
    ) -> None:
        """
        Build a panel window, its themed surface, header, and escape
        action.

        :param controller: Main window coordinating panels and their
            layout.
        :type controller: SwiftGuardWindow
        :param key: Stable panel identifier.
        :type key: str
        :param title: Localized window title and accessible label.
        :type title: str
        :param size: Initial dimensions of the panel.
        :type size: QSize
        :return: None.
        :rtype: None
        """

        flags = Qt.WindowType.FramelessWindowHint
        if key != "main_window":
            flags |= Qt.WindowType.Tool
        super().__init__(None if key == "main_window" else controller, flags)
        self.controller = controller
        self.key = key
        bind(
            self,
            "windowTitle",
            "swiftGuard" if key == "main_window" else f"swiftGuard · {title}",
        )
        bind(self, "accessibleName", title)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(size)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
        base = vertical(self)
        self.surface = Surface(controller)
        base.addWidget(self.surface)
        self.body = vertical(self.surface, 32, 14)
        header = horizontal()
        self.drag_title = DragTitle(title, self)
        header.addWidget(self.drag_title, 1)
        if key != "main_window":
            self.collapse_button = CollapseButton(self)
            header.addWidget(
                self.collapse_button, 0, Qt.AlignmentFlag.AlignTop
            )
        self.body.addLayout(header)
        QShortcut(
            QKeySequence(Qt.Key.Key_Escape),
            self,
            controller.dismiss_cluster if key == "main_window" else self.close,
        )

    def showEvent(
        self,
        event: QShowEvent,
    ) -> None:
        """
        Reveal a panel softly unless protection needs urgent attention.

        :param event: Qt visibility notification.
        :type event: QShowEvent
        :return: None.
        :rtype: None
        """

        reveal_window(
            self,
            immediate=self.controller.urgent_state(),
            slide=self.key != "main_window",
        )
        super().showEvent(event)

    def hideEvent(
        self,
        event: QHideEvent,
    ) -> None:
        """
        Retire a reveal before hiding, without delaying dismissal.

        :param event: Qt visibility notification.
        :type event: QHideEvent
        :return: None.
        :rtype: None
        """

        finish_window_reveal(self)
        super().hideEvent(event)
        if self.key != "main_window":
            # Runs after macOS reactivates the main window.
            QTimer.singleShot(0, self.controller.sync_open_buttons)

    def moveEvent(
        self,
        event: QMoveEvent,
    ) -> None:
        """
        Refresh pointer positions after this auxiliary panel moves.

        :param event: Qt move event for this window.
        :type event: QMoveEvent
        :return: None.
        :rtype: None
        """

        super().moveEvent(event)
        if (
            self.key != "main_window"
            and self.controller.boxes
            and not self.controller.positioning
        ):
            self.controller.update_pointers()

    def resizeEvent(
        self,
        event: QResizeEvent,
    ) -> None:
        """
        Reposition panel pointers after a resize.

        :param event: Qt resize event for this window.
        :type event: QResizeEvent
        :return: None.
        :rtype: None
        """

        super().resizeEvent(event)
        if self.controller.boxes and hasattr(self.controller, "event_list"):
            self.controller.update_pointers()

    def closeEvent(
        self,
        event: QCloseEvent,
    ) -> None:
        """
        Hide auxiliary panels, but permit the primary window to close.

        :param event: Qt close event, ignored for auxiliary panels.
        :type event: QCloseEvent
        :return: None.
        :rtype: None
        """

        if self.key != "main_window":
            dismiss_window(self, immediate=self.controller.urgent_state())
            self.controller.sync_open_buttons()
            self.controller.arrange()
            event.ignore()
            return
        super().closeEvent(event)


class QuitDialog(QDialog):
    """
    Modal confirmation dialog warning that quitting stops protection.
    """

    def __init__(
        self,
        controller: SwiftGuardWindow,
    ) -> None:
        """
        Construct and center the themed quit confirmation dialog.

        :param controller: Main window providing theme and screen
            geometry.
        :type controller: SwiftGuardWindow
        :return: None.
        :rtype: None
        """

        super().__init__(
            controller,
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint,
        )
        bind(
            self,
            "windowTitle",
            QT_TRANSLATE_NOOP("swiftGuard", "Quit swiftGuard?"),
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)
        self.setFixedWidth(410)
        self.setStyleSheet(
            stylesheet(THEMES[controller.theme], controller.theme)
        )
        surface = Surface(controller)
        vertical(self).addWidget(surface)
        body = vertical(surface, 30, 18)
        heading = horizontal(16)
        mark = caption("!", 48, True)
        mark.setObjectName("quitWarning")
        mark.setFixedSize(30, 62)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.addWidget(mark, 0, Qt.AlignmentFlag.AlignVCenter)
        copy = QVBoxLayout()
        copy.setSpacing(6)
        copy.addWidget(
            caption(
                QT_TRANSLATE_NOOP("swiftGuard", "Quit swiftGuard?"), 19, True
            )
        )
        copy.addWidget(
            caption(
                QT_TRANSLATE_NOOP("swiftGuard", "Quitting stops protection."),
                13,
                muted=True,
            )
        )
        heading.addLayout(copy, 1)
        body.addLayout(heading)
        buttons = horizontal(10)
        self.cancel_button = action(
            QT_TRANSLATE_NOOP("swiftGuard", "Keep protecting"), self.reject
        )
        self.confirm_button = action(
            QT_TRANSLATE_NOOP("swiftGuard", "Quit"), self.accept, role="quit"
        )
        if THEMES[controller.theme].dark:
            self.confirm_button.setStyleSheet(style("quit-dark"))
        self.cancel_button.setDefault(True)
        self.confirm_button.setAutoDefault(False)
        buttons.addWidget(self.cancel_button, 1)
        buttons.addWidget(self.confirm_button)
        body.addLayout(buttons)
        theme = THEMES[controller.theme]
        for label in self.findChildren(QLabel):
            label.setStyleSheet(
                style(
                    "label",
                    color=theme.muted
                    if label.property("muted")
                    else theme.ink,
                    size=label.property("pointSize") or 13,
                    weight=600 if label.property("boldText") else 400,
                )
            )
        mark.setStyleSheet(
            style("label", color=theme.accent, size=48, weight=600)
        )
        self.adjustSize()
        area = controller.screen().availableGeometry()
        target = QRect(QPoint(), self.size())
        target.moveCenter(controller.geometry().center())
        self.move(clamp_rect(target, area).topLeft())
        self.cancel_button.setFocus()
