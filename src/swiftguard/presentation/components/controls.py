#!/usr/bin/env python3

"""
components/controls.py: Themed controls and macOS outside
clicks.

Provide dropdowns, timelines, countdown rings and check options shared
by the UI. Keep input handling, themed painting and native outside-click
observation together.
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
import logging
import math
import sys
from collections.abc import Callable, Iterable
from types import ModuleType
from typing import TYPE_CHECKING, Literal

from PySide6.QtCore import (
    QDateTime,
    QEasingCurve,
    QEvent,
    QLocale,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPointF,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAccessible,
    QAccessibleValueChangeEvent,
    QAccessibleValueInterface,
    QColor,
    QFont,
    QHelpEvent,
    QHideEvent,
    QIntValidator,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QRegion,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAccessibleWidget,
    QCheckBox,
    QComboBox,
    QFrame,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QToolTip,
    QWidget,
)
from shiboken6 import Shiboken

from presentation.i18n import bind, display, translate
from presentation.styling.graphics import paint_focus
from presentation.styling.styles import style
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    QT_TRANSLATE_NOOP: Callable[[str, str], str]
    from core.protection.model import Event
    from presentation.window import SwiftGuardWindow
else:
    from PySide6.QtCore import QT_TRANSLATE_NOOP

LOGGER = logging.getLogger(__name__)


def event_tone(event: Event) -> Literal["defused", "alarm", "neutral"]:
    """
    Choose the visual tone, giving incident defusal priority over alert
    status.

    :param event: History entry with a canonical title and alert flag.
    :type event: model.Event
    :return: ``defused``, ``alarm``, or ``neutral``.
    :rtype: Literal["defused", "alarm", "neutral"]
    """

    if event.title == "Incident defused":
        return "defused"
    return "alarm" if event.alert else "neutral"


class FeedbackButton(QPushButton):
    """
    Briefly expose a feedback property after clicks on ordinary action
    buttons.
    """

    def __init__(
        self,
        text: str = "",
    ) -> None:
        """
        Create a button with a single-shot, 180-millisecond feedback
        reset.

        :param text: Initial button label.
        :type text: str
        :return: None.
        :rtype: None
        """

        super().__init__(text)
        self.feedback_timer = QTimer(self)
        self.feedback_timer.setSingleShot(True)
        self.feedback_timer.setInterval(180)
        self.feedback_timer.timeout.connect(self.clear_feedback)
        self.clicked.connect(self.show_feedback)

    def show_feedback(self) -> None:
        """
        Apply and refresh click feedback unless the role is icon or
        notice.

        :return: None.
        :rtype: None
        """

        if self.property("role") in ("icon", "notice"):
            return
        self.setProperty("feedback", True)
        self.feedback_timer.start()
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def clear_feedback(self) -> None:
        """
        Clear the feedback property, repolish the button, and schedule
        repainting.

        :return: None.
        :rtype: None
        """

        self.setProperty("feedback", False)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()


class ElidedButton(FeedbackButton):
    """
    Shorten long labels with an ellipsis so the text never sets the
    layout width, and show the full label as a tooltip.
    """

    def __init__(
        self,
        text: str = "",
    ) -> None:
        """
        Let the layout shrink the button below its full label width.

        :param text: Initial button label.
        :type text: str
        :return: None.
        :rtype: None
        """

        super().__init__(text)
        policy = self.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Preferred)
        self.setSizePolicy(policy)

    def _option(self) -> QStyleOptionButton:
        """
        Build the style option with the label elided to the free width.

        :return: Button option holding the painted label.
        :rtype: PySide6.QtWidgets.QStyleOptionButton
        """

        option = QStyleOptionButton()
        self.initStyleOption(option)
        area = self.style().subElementRect(
            QStyle.SubElement.SE_PushButtonContents, option, self
        )
        room = area.width()
        if not option.icon.isNull():
            room -= option.iconSize.width() + 4
        option.text = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, max(0, room)
        )
        return option

    def elided(self) -> bool:
        """
        Report whether the painted label is shorter than the full text.

        :return: Whether the label currently ends in an ellipsis.
        :rtype: bool
        """

        return self._option().text != self.text()

    def minimumSizeHint(self) -> QSize:
        """
        Allow shrinking to the icon and an ellipsis.

        :return: Width without the label plus one ellipsis.
        :rtype: PySide6.QtCore.QSize
        """

        hint = super().minimumSizeHint()
        metrics = self.fontMetrics()
        width = (
            hint.width()
            - metrics.horizontalAdvance(self.text())
            + metrics.horizontalAdvance("…")
        )
        return QSize(min(hint.width(), max(0, width)), hint.height())

    def paintEvent(
        self,
        event: QPaintEvent,
    ) -> None:
        """
        Paint the styled button with the elided label.

        :param event: Paint request; the complete button is repainted.
        :type event: PySide6.QtGui.QPaintEvent
        :return: None.
        :rtype: None
        """

        painter = QStylePainter(self)
        painter.drawControl(
            QStyle.ControlElement.CE_PushButton, self._option()
        )

    def event(
        self,
        event: QEvent,
    ) -> bool:
        """
        Show the full label when it is elided and no tooltip is bound.

        :param event: Widget event; tooltip requests may be answered.
        :type event: PySide6.QtCore.QEvent
        :return: Whether the event was handled.
        :rtype: bool
        """

        if (
            event.type() == QEvent.Type.ToolTip
            and isinstance(event, QHelpEvent)
            and not self.toolTip()
            and self.elided()
        ):
            QToolTip.showText(event.globalPos(), self.text(), self)
            return True
        return super().event(event)


class DesignComboBox(QComboBox):
    """
    Translate canonical choices and paint a themed control with a
    rounded popup.
    """

    SOURCE_ROLE = Qt.ItemDataRole.UserRole + 1

    # This translation-only API omits Qt's icon overload.
    def addItem(  # type: ignore[override]
        self,
        text: str,
        userData: object = None,
    ) -> None:
        """
        Append translated text while retaining its source and stable
        user data.

        :param text: Canonical item label.
        :type text: str
        :param userData: Stored item value; default to the source label
            if absent.
        :type userData: object
        :return: None.
        :rtype: None
        """

        super().addItem(display(text), text if userData is None else userData)
        self.setItemData(self.count() - 1, text, self.SOURCE_ROLE)

    def addItems(
        self,
        texts: Iterable[str],
    ) -> None:
        """
        Append canonical labels through the translation-aware
        single-item path.

        :param texts: Source labels in insertion order.
        :type texts: Iterable[str]
        :return: None.
        :rtype: None
        """

        for text in texts:
            self.addItem(text)

    def retranslate(self) -> None:
        """
        Refresh labels from stored sources while blocking selection
        signals.

        :return: None.
        :rtype: None
        """

        with QSignalBlocker(self):
            for index in range(self.count()):
                self.setItemText(
                    index, display(self.itemData(index, self.SOURCE_ROLE))
                )
        self.update()

    def __init__(
        self,
        controller: SwiftGuardWindow,
    ) -> None:
        """
        Configure keyboard focus, popup scrolling, and custom popup
        event handling.

        :param controller: Controller exposing the active theme key.
        :type controller: SwiftGuardWindow
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.controller = controller
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        view = QListView()
        view.setSpacing(3)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.setView(view)
        self.setMinimumHeight(36)
        self.setMinimumContentsLength(8)
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.popup_open = False
        self.view().window().installEventFilter(self)

    def eventFilter(
        self,
        watched: QObject,
        event: QEvent,
    ) -> bool:
        """
        Paint and round the popup window, delegating unrelated events to
        Qt.

        :param watched: Object receiving the filtered event.
        :type watched: PySide6.QtCore.QObject
        :param event: Paint, resize, show, or other Qt event.
        :type event: QEvent
        :return: Whether the event was consumed.
        :rtype: bool
        """

        if (
            watched is self.view().window()
            and event.type() == QEvent.Type.Paint
        ):
            theme = THEMES[self.controller.theme]
            painter = QPainter(watched)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(QColor(theme.card))
            painter.setPen(QPen(QColor(theme.line), 1))
            painter.drawRoundedRect(
                QRectF(watched.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12
            )
            return True
        if watched is self.view().window() and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
        ):
            path = QPainterPath()
            path.addRoundedRect(QRectF(watched.rect()), 12, 12)
            watched.setMask(QRegion(path.toFillPolygon().toPolygon()))
        return super().eventFilter(watched, event)

    def paintEvent(
        self,
        event: QPaintEvent,
    ) -> None:
        """
        Paint the themed field, elided label, and popup-direction
        chevron.

        :param event: Paint request; the complete control is repainted.
        :type event: PySide6.QtGui.QPaintEvent
        :return: None.
        :rtype: None
        """

        theme = THEMES[self.controller.theme]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = self.popup_open or self.underMouse()
        p.setBrush(QColor(theme.card))
        p.setPen(QPen(QColor(theme.accent if active else theme.line), 1))
        p.drawRoundedRect(
            QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10
        )
        p.setPen(QColor(theme.ink))
        text = p.fontMetrics().elidedText(
            self.currentText(), Qt.TextElideMode.ElideRight, self.width() - 42
        )
        p.drawText(
            self.rect().adjusted(12, 0, -32, 0),
            Qt.AlignmentFlag.AlignVCenter,
            text,
        )
        p.setPen(
            QPen(
                QColor(theme.accent if active else theme.muted),
                1.6,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        x, y = self.width() - 18, self.height() / 2
        sign = -1 if self.popup_open else 1
        p.drawPolyline(
            [
                QPointF(x - 4, y - sign * 2),
                QPointF(x, y + sign * 2),
                QPointF(x + 4, y - sign * 2),
            ]
        )
        paint_focus(p, self, theme.accent)

    def showPopup(self) -> None:
        """
        Style the frameless popup with the active theme before
        displaying it.

        :return: None.
        :rtype: None
        """

        theme = THEMES[self.controller.theme]
        popup = self.view().window()
        popup.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        popup.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
        popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        popup.setAutoFillBackground(False)
        if isinstance(popup, QFrame):
            popup.setFrameShape(QFrame.Shape.NoFrame)
        popup.setObjectName("designComboPopup")
        popup.setStyleSheet(
            style("dropdown-popup", card=theme.card, line=theme.line)
        )
        self.view().setStyleSheet(
            style("dropdown-list", ink=theme.ink, selected=theme.selected)
        )
        self.popup_open = True
        super().showPopup()
        self.update()

    def hidePopup(self) -> None:
        """
        Hide the popup and repaint the field with its closed-state
        chevron.

        :return: None.
        :rtype: None
        """

        super().hidePopup()
        self.popup_open = False
        self.update()

    def wheelEvent(
        self,
        event: QWheelEvent,
    ) -> None:
        """
        Allow wheel selection only while the popup is open.

        :param event: Wheel input to forward or ignore.
        :type event: PySide6.QtGui.QWheelEvent
        :return: None.
        :rtype: None
        """

        if self.popup_open:
            super().wheelEvent(event)
        else:
            event.ignore()


class EventList(QListWidget):
    """
    Keep row expansion and selection from scrolling the viewport
    implicitly.
    """

    def __init__(self) -> None:
        """
        Configure pixel scrolling and a short eased animation for wheel
        steps.

        :return: None.
        :rtype: None
        """

        super().__init__()
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.setAutoScroll(False)
        self.verticalScrollBar().setSingleStep(12)
        self.scroll_animation = QVariantAnimation(self)
        self.scroll_animation.setDuration(110)
        self.scroll_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.scroll_animation.valueChanged.connect(
            lambda value: self.verticalScrollBar().setValue(round(value))
        )

    def wheelEvent(
        self,
        event: QWheelEvent,
    ) -> None:
        """
        Apply trackpad pixel deltas directly or animate ordinary wheel
        steps.

        :param event: Wheel input, consumed after updating the scroll
            position.
        :type event: PySide6.QtGui.QWheelEvent
        :return: None.
        :rtype: None
        """

        bar = self.verticalScrollBar()
        if not event.pixelDelta().isNull():
            self.scroll_animation.stop()
            bar.setValue(bar.value() - event.pixelDelta().y())
        else:
            target = (
                self.scroll_animation.endValue()
                if self.scroll_animation.state()
                == QVariantAnimation.State.Running
                else bar.value()
            )
            target = max(
                bar.minimum(),
                min(bar.maximum(), target - event.angleDelta().y() * 0.5),
            )
            self.scroll_animation.stop()
            self.scroll_animation.setStartValue(float(bar.value()))
            self.scroll_animation.setEndValue(float(target))
            self.scroll_animation.start()
        event.accept()

    def scrollTo(
        self,
        index: QModelIndex | QPersistentModelIndex,
        hint: QAbstractItemView.ScrollHint = (
            QAbstractItemView.ScrollHint.EnsureVisible
        ),
    ) -> None:
        """
        Suppress implicit viewport scrolling caused by selection or row
        expansion.

        :param index: Requested model index, intentionally ignored.
        :type index: QModelIndex or QPersistentModelIndex
        :param hint: Requested scroll positioning, intentionally
            ignored.
        :type hint: QAbstractItemView.ScrollHint
        :return: None.
        :rtype: None
        """

    def reveal_index(
        self,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        """
        Explicitly scroll just enough to make a model index visible.

        :param index: Row index to reveal.
        :type index: QModelIndex or QPersistentModelIndex
        :return: None.
        :rtype: None
        """

        super().scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)

    def keyPressEvent(
        self,
        event: QKeyEvent,
    ) -> None:
        """
        Let Qt navigate, then explicitly reveal rows for navigation
        keys.

        :param event: Keyboard input passed to the list's default
            handler.
        :type event: PySide6.QtGui.QKeyEvent
        :return: None.
        :rtype: None
        """

        super().keyPressEvent(event)
        if event.key() in (
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
            Qt.Key.Key_PageUp,
            Qt.Key.Key_PageDown,
            Qt.Key.Key_Home,
            Qt.Key.Key_End,
        ):
            self.reveal_index(self.currentIndex())


class EventTimeline(QWidget):
    """
    Display a window of event markers with keyboard and edge-drag
    navigation.
    """

    selected = Signal(int)

    def __init__(
        self,
        controller: SwiftGuardWindow,
    ) -> None:
        """
        Create an empty timeline with accessible hints and edge-drag
        stepping.

        :param controller: Controller exposing the active theme key.
        :type controller: SwiftGuardWindow
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.controller = controller
        self.events: list[Event] = []
        self.current = -1
        self.start = 0
        self.dragging = False
        self.drag_x: float = 0
        self.edge_timer = QTimer(self)
        self.edge_timer.setInterval(120)
        self.edge_timer.timeout.connect(self.step_edge)
        self.setFixedHeight(46)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        bind(
            self,
            "accessibleName",
            QT_TRANSLATE_NOOP("swiftGuard", "Event timeline"),
        )
        bind(
            self,
            "toolTip",
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Drag to browse · Arrow keys: previous/next event",
            ),
        )

    def capacity(self) -> int:
        """
        Calculate how many markers fit the current width, with a minimum
        of three.

        :return: Maximum visible event count.
        :rtype: int
        """

        return max(3, (self.width() - 48) // 28 + 1)

    def visible_indices(self) -> range:
        """
        Determine the current visible slice of event indices.

        :return: Indices bounded by the event count and marker capacity.
        :rtype: range
        """

        return range(
            self.start, min(len(self.events), self.start + self.capacity())
        )

    def set_events(
        self,
        events: list[Event],
        current: int,
    ) -> None:
        """
        Replace history and selection, adjusting the window when not
        dragging.

        :param events: History entries in timeline order.
        :type events: list[model.Event]
        :param current: Selected event index, or -1 for no selection.
        :type current: int
        :return: None.
        :rtype: None
        """

        previous = self.current
        self.events, self.current = events, current
        if not self.dragging and current >= 0:
            if current < self.start:
                self.start = current
            elif current >= self.start + self.capacity():
                self.start = current - self.capacity() + 1
        self.start = max(
            0, min(self.start, max(0, len(events) - self.capacity()))
        )
        self.setAccessibleDescription(
            translate(
                "swiftGuard",
                "Event {current} of {total}. Use Left/Right to navigate.",
            ).format(current=current + 1, total=len(events))
        )
        if QAccessible.isActive() and previous != current:
            QAccessible.updateAccessibility(
                QAccessibleValueChangeEvent(self, max(0, current + 1))
            )
        self.update()

    def point(
        self,
        index: int,
    ) -> QPointF:
        """
        Map an event index to its marker's horizontal position.

        :param index: Event index, normally from the visible slice.
        :type index: int
        :return: Widget-local marker center.
        :rtype: QPointF
        """

        count = len(self.visible_indices())
        return QPointF(
            24
            + (index - self.start) * (self.width() - 48) / max(1, count - 1),
            13,
        )

    def paintEvent(
        self,
        event: QPaintEvent,
    ) -> None:
        """
        Paint visible markers, selection outlines, timestamps, and range
        text.

        :param event: Paint request; the visible timeline is redrawn.
        :type event: PySide6.QtGui.QPaintEvent
        :return: None.
        :rtype: None
        """

        theme = THEMES[self.controller.theme]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        indices = list(self.visible_indices())
        if not indices:
            return
        p.setPen(QPen(QColor(theme.line), 2))
        p.drawLine(self.point(indices[0]), self.point(indices[-1]))
        for index in indices:
            point = self.point(index)
            tone = event_tone(self.events[index])
            color = (
                "#c45656"
                if tone == "alarm"
                else "#398160"
                if tone == "defused"
                else theme.muted
            )
            selected = index == self.current
            p.setPen(QPen(QColor(color), 2 if selected else 1))
            p.setBrush(QColor(theme.card if selected else color))
            p.drawEllipse(
                point, 6 if selected else 3.5, 6 if selected else 3.5
            )
        font = p.font()
        font.setPixelSize(10)
        p.setFont(font)
        p.setPen(QColor(theme.muted))
        p.drawText(
            QRectF(0, 27, 90, 16),
            Qt.AlignmentFlag.AlignLeft,
            self.endpoint_stamp(indices[0]),
        )
        p.drawText(
            QRectF(self.width() - 90, 27, 90, 16),
            Qt.AlignmentFlag.AlignRight,
            self.endpoint_stamp(indices[-1]),
        )
        if len(self.events) > len(indices):
            p.drawText(
                QRectF(90, 27, self.width() - 180, 16),
                Qt.AlignmentFlag.AlignCenter,
                f"{indices[0] + 1}–{indices[-1] + 1} / {len(self.events)}",
            )

    def endpoint_stamp(
        self,
        index: int,
    ) -> str:
        """
        Label a visible endpoint by date for multi-day history.

        :param index: Event index of the visible endpoint.
        :type index: int
        :return: Date for multi-day history, otherwise the event time.
        :rtype: str
        """

        time = self.events[index].time
        if self.events[0].time.date() == self.events[-1].time.date():
            return f"{time:%H:%M:%S}"
        return self.controller.languages.locale.toString(
            QDateTime(time).date(), QLocale.FormatType.ShortFormat
        )

    def select_at(
        self,
        x: float,
    ) -> None:
        """
        Emit selection of the closest visible marker if it is not
        already current.

        :param x: Horizontal position in widget coordinates.
        :type x: float
        :return: None.
        :rtype: None
        """

        indices = list(self.visible_indices())
        if indices:
            index = min(indices, key=lambda i: abs(self.point(i).x() - x))
            if index != self.current:
                self.selected.emit(index)

    def mousePressEvent(
        self,
        event: QMouseEvent,
    ) -> None:
        """
        Start left-button dragging, select the nearest marker, and
        enable stepping.

        :param event: Mouse press providing the button and position.
        :type event: PySide6.QtGui.QMouseEvent
        :return: None.
        :rtype: None
        """

        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self.drag_x = event.position().x()
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.select_at(self.drag_x)
            self.edge_timer.start()
            event.accept()

    def mouseMoveEvent(
        self,
        event: QMouseEvent,
    ) -> None:
        """
        Track the drag position and select its nearest marker while
        dragging.

        :param event: Mouse movement in widget coordinates.
        :type event: PySide6.QtGui.QMouseEvent
        :return: None.
        :rtype: None
        """

        if self.dragging:
            self.drag_x = event.position().x()
            self.select_at(self.drag_x)
            event.accept()

    def mouseReleaseEvent(
        self,
        event: QMouseEvent,
    ) -> None:
        """
        End timeline dragging and stop the edge-step timer.

        :param event: Release event, accepted after clearing drag state.
        :type event: PySide6.QtGui.QMouseEvent
        :return: None.
        :rtype: None
        """

        self.dragging = False
        self.edge_timer.stop()
        event.accept()

    def step_edge(self) -> None:
        """
        Shift the visible window and selection when dragging within an
        edge margin.

        :return: None.
        :rtype: None
        """

        if not self.dragging:
            return
        direction = (
            -1
            if self.drag_x < 24
            else 1
            if self.drag_x > self.width() - 24
            else 0
        )
        if direction and self.events:
            index = max(0, min(len(self.events) - 1, self.current + direction))
            self.start = max(
                0,
                min(
                    self.start + direction,
                    max(0, len(self.events) - self.capacity()),
                ),
            )
            self.selected.emit(index)

    def keyPressEvent(
        self,
        event: QKeyEvent,
    ) -> None:
        """
        Emit bounded left/right navigation or delegate other keys to Qt.

        :param event: Key press to interpret or forward.
        :type event: PySide6.QtGui.QKeyEvent
        :return: None.
        :rtype: None
        """

        directions: dict[int, int] = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}
        delta = directions.get(event.key())
        if delta is not None and self.events:
            self.selected.emit(
                max(0, min(len(self.events) - 1, self.current + delta))
            )
            event.accept()
        else:
            super().keyPressEvent(event)

    def hideEvent(
        self,
        event: QHideEvent,
    ) -> None:
        """
        Cancel dragging and its timer when the timeline becomes hidden.

        :param event: Visibility notification forwarded to the base
            widget.
        :type event: PySide6.QtGui.QHideEvent
        :return: None.
        :rtype: None
        """

        self.dragging = False
        self.edge_timer.stop()
        super().hideEvent(event)

    def resizeEvent(
        self,
        event: QResizeEvent,
    ) -> None:
        """
        Recalculate the visible history window after a size change.

        :param event: Resize notification forwarded to the base widget.
        :type event: PySide6.QtGui.QResizeEvent
        :return: None.
        :rtype: None
        """

        super().resizeEvent(event)
        self.set_events(self.events, self.current)


class TimeRing(QWidget):
    """
    Render a draggable defuse-period editor or a compact countdown
    indicator.
    """

    valueChanged = Signal(int)
    MINIMUM = 0
    MAXIMUM = 120
    INPUT_ERROR = QT_TRANSLATE_NOOP(
        "swiftGuard", "Enter a whole number between 0 and 120."
    )

    def __init__(
        self,
        controller: SwiftGuardWindow,
        editable: bool = True,
    ) -> None:
        """
        Configure ring geometry, accessible text, and a validated inline
        editor.

        :param controller: Controller exposing the active theme key.
        :type controller: SwiftGuardWindow
        :param editable: Enable ring dragging and text editing instead
            of countdown mode.
        :type editable: bool
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.controller = controller
        self.editable = editable
        self.value: int | float = 15
        self.fraction = 1.0
        self.countdown_total = 15.0
        self.running = False
        self.completed = False
        self.drag_angle: float | None = None
        self.drag_value = float(self.value)
        self.setFixedSize(174 if editable else 88, 174 if editable else 88)
        self.setFocusPolicy(
            Qt.FocusPolicy.TabFocus if editable else Qt.FocusPolicy.NoFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        bind(
            self,
            "accessibleName",
            QT_TRANSLATE_NOOP("swiftGuard", "Defuse period in seconds")
            if editable
            else QT_TRANSLATE_NOOP("swiftGuard", "Remaining time to defuse"),
        )
        self.setCursor(
            Qt.CursorShape.PointingHandCursor
            if editable
            else Qt.CursorShape.ArrowCursor
        )
        bind(
            self,
            "toolTip",
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Turn the ring or use arrow keys · Enter to edit · "
                "0 seconds: respond instantly, "
                "without a defuse period",
            )
            if editable
            else QT_TRANSLATE_NOOP(
                "swiftGuard", "Countdown to protection response"
            ),
        )
        self.editor = QLineEdit(self)
        self.editor.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.editor.setGeometry(45, 59, 84, 49)
        self.editor.setValidator(QIntValidator(0, 120, self))
        bind(
            self.editor,
            "accessibleName",
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Enter a defuse period, 0 to 120 seconds"
            ),
        )
        self.editor.hide()
        self.editor.installEventFilter(self)
        self.input_error = QLabel(self)
        self.input_error.setProperty("pointSize", 10)
        self.input_error.setGeometry(21, 110, 132, 49)
        self.input_error.setWordWrap(True)
        self.input_error.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bind(self.input_error, "text", self.INPUT_ERROR)
        self.input_error.hide()
        self.editor.textEdited.connect(self.clear_input_error)

    def eventFilter(
        self,
        watched: QObject,
        event: QEvent,
    ) -> bool:
        """
        Handle commit, invalid focus loss and cancellation explicitly.

        :param watched: Object receiving the filtered event.
        :type watched: PySide6.QtCore.QObject
        :param event: Shortcut, key, or other Qt event.
        :type event: QEvent
        :return: Whether the editor's Escape event was consumed.
        :rtype: bool
        """

        if watched is self.editor:
            if isinstance(event, QKeyEvent) and self._handle_editor_key(event):
                return True
            if event.type() == QEvent.Type.FocusOut:
                self.commit_editor(refocus=False)
        return super().eventFilter(watched, event)

    def _handle_editor_key(
        self,
        event: QKeyEvent,
    ) -> bool:
        """
        Reserve editor shortcuts and handle their actual key presses.

        :param event: Key event sent to the inline editor.
        :return: Whether to stop forwarding the event.
        :rtype: bool
        """

        if event.type() == QEvent.Type.ShortcutOverride and event.key() in (
            Qt.Key.Key_Escape,
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
        ):
            event.accept()
            return True
        if event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.clear_input_error()
                self.editor.hide()
                self.setFocus(Qt.FocusReason.OtherFocusReason)
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.commit_editor()
                return True
        return False

    def clear_input_error(self) -> None:
        """
        Clear stale validation feedback when editing resumes or ends.

        :return: None.
        :rtype: None
        """

        self.input_error.hide()
        bind(self.editor, "toolTip", "")
        bind(self.editor, "accessibleDescription", "")
        self.update()

    def open_editor(self) -> None:
        """
        Begin numeric editing from either pointer or keyboard input.

        :return: None.
        :rtype: None
        """

        self.clear_input_error()
        self.editor.setText(str(round(self.value)))
        self.editor.show()
        self.editor.setFocus()
        self.editor.selectAll()

    def commit_editor(
        self,
        *,
        refocus: bool = True,
    ) -> None:
        """
        Commit valid visible input or keep focus and explain the allowed
        range.

        :param refocus: Restore focus only on explicit commit.
        :type refocus: bool
        :return: None.
        :rtype: None
        """

        if not self.editor.isVisible():
            return
        if self.editor.hasAcceptableInput():
            self.setValue(int(self.editor.text()))
            self.editor.hide()
            self.clear_input_error()
            if refocus:
                self.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.input_error.show()
            bind(self.editor, "toolTip", self.INPUT_ERROR)
            bind(self.editor, "accessibleDescription", self.INPUT_ERROR)
            if refocus:
                self.editor.selectAll()
                self.editor.setFocus()
            self.update()

    def keyPressEvent(
        self,
        event: QKeyEvent,
    ) -> None:
        """
        Edit the period using arrows, page steps and numeric entry.

        :param event: Keyboard input for this ring.
        :type event: QKeyEvent
        :return: None.
        :rtype: None
        """

        if self.editable:
            key = event.key()
            steps: dict[int, int] = {
                Qt.Key.Key_Left: -1,
                Qt.Key.Key_Down: -1,
                Qt.Key.Key_Right: 1,
                Qt.Key.Key_Up: 1,
                Qt.Key.Key_PageDown: -10,
                Qt.Key.Key_PageUp: 10,
            }
            if key in steps:
                self.setValue(self.value + steps[key])
            elif key in (Qt.Key.Key_Home, Qt.Key.Key_End):
                self.setValue(
                    self.MINIMUM if key == Qt.Key.Key_Home else self.MAXIMUM
                )
            elif key in (
                Qt.Key.Key_Return,
                Qt.Key.Key_Enter,
                Qt.Key.Key_Space,
                Qt.Key.Key_F2,
            ):
                self.open_editor()
            else:
                super().keyPressEvent(event)
                return
            event.accept()
            return
        super().keyPressEvent(event)

    def setValue(
        self,
        value: float,
    ) -> None:
        """
        Round and clamp a period, emit changes, and refresh
        accessibility text.

        :param value: Requested defuse period in seconds.
        :type value: int or float
        :return: None.
        :rtype: None
        """

        value = max(self.MINIMUM, min(self.MAXIMUM, round(value)))
        previous = self.value
        if self.value != value:
            self.value = value
            self.valueChanged.emit(value)
        self.setAccessibleDescription(
            translate("swiftGuard", "Instant response without a defuse period")
            if value == 0
            else translate(
                "swiftGuard", "{seconds} seconds, range 0 to 120 seconds"
            ).format(seconds=value)
        )
        if QAccessible.isActive() and previous != value:
            QAccessible.updateAccessibility(
                QAccessibleValueChangeEvent(self, value)
            )
        self.update()

    def set_countdown(
        self,
        seconds: float,
        total: float,
        completed: bool = False,
    ) -> None:
        """
        Update remaining time, bounded arc fraction, and countdown
        outcome text.

        :param seconds: Remaining seconds, clamped to zero for the
            numeric display.
        :type seconds: int or float
        :param total: Original countdown duration used to calculate the
            arc fraction.
        :type total: int or float
        :param completed: Show a critical-response indicator instead of
            remaining time.
        :type completed: bool
        :return: None.
        :rtype: None
        """

        previous = math.ceil(self.value)
        self.value = max(0, seconds)
        self.countdown_total = max(1, total, self.value)
        self.fraction = max(0, min(1, seconds / max(1, total)))
        self.running = not completed
        self.completed = completed
        self.setAccessibleDescription(
            translate(
                "swiftGuard",
                "Critical incident · protection response triggered",
            )
            if completed
            else translate(
                "swiftGuard", "%n second(s) left", None, math.ceil(seconds)
            )
        )
        if QAccessible.isActive() and previous != math.ceil(self.value):
            QAccessible.updateAccessibility(
                QAccessibleValueChangeEvent(self, math.ceil(self.value))
            )
        self.update()

    def paintEvent(
        self,
        event: QPaintEvent,
    ) -> None:
        """
        Paint the period or countdown arc, numeric label, and
        state-specific colors.

        :param event: Paint request; the full ring is rendered.
        :type event: PySide6.QtGui.QPaintEvent
        :return: None.
        :rtype: None
        """

        theme = THEMES[self.controller.theme]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(13, 13, -13, -13)
        fraction = (
            (self.value - self.MINIMUM) / (self.MAXIMUM - self.MINIMUM)
            if self.editable
            else self.fraction
        )
        color = self._ring_color(theme.accent)
        self._paint_track(p, rect, color, fraction)
        self._paint_label(p, color)
        if self.editable:
            paint_focus(p, self, theme.accent, radius=self.width() / 2)

    def _ring_color(
        self,
        accent: str,
    ) -> str:
        """
        Choose the countdown, expiry or editable period color.

        :param accent: Normal accent for the current theme.
        :return: Color shared by the arc and its value.
        :rtype: str
        """

        if self.running and not self.editable:
            return "#b04b30"
        if self.completed or (self.editable and self.value == 0):
            return "#ad3d3d"
        return accent

    def _paint_track(
        self,
        p: QPainter,
        rect: QRectF,
        color: str,
        fraction: float,
    ) -> None:
        """
        Draw the background track, progress arc and editable handle.

        :param p: Active ring painter.
        :param rect: Track bounds.
        :param color: Progress color.
        :param fraction: Portion of the track to fill.
        :return: None.
        :rtype: None
        """

        theme = THEMES[self.controller.theme]
        high_contrast = self.controller.theme in (
            "high_contrast",
            "high_contrast_dark",
        )
        if high_contrast:
            p.setPen(
                QPen(
                    QColor(theme.line),
                    9,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
            )
            p.drawArc(rect, 90 * 16, -360 * 16)
        p.setPen(
            QPen(
                QColor(theme.background if high_contrast else theme.line),
                7,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
            )
        )
        p.drawArc(rect, 90 * 16, -360 * 16)
        arc = QPen(
            QColor(color), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap
        )
        if self.editable and self.value > 0 and not high_contrast:
            gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
            colors = (
                theme.highlight_gradient
                or theme.glow
                or ("#4b98c5", "#236aa6", "#68b5c5")
            )
            for index, value in enumerate(colors):
                gradient.setColorAt(
                    index / max(1, len(colors) - 1), QColor(value)
                )
            arc.setBrush(gradient)
        p.setPen(arc)
        p.drawArc(rect, 90 * 16, -round(360 * 16 * fraction))
        if self.editable:
            angle = fraction * math.tau - math.pi / 2
            center = rect.center()
            point = QPointF(
                center.x() + rect.width() / 2 * math.cos(angle),
                center.y() + rect.height() / 2 * math.sin(angle),
            )
            p.setBrush(QColor(theme.background))
            p.setPen(QPen(QColor(color), 3))
            p.drawEllipse(point, 6, 6)

    def _paint_label(
        self,
        p: QPainter,
        color: str,
    ) -> None:
        """
        Draw the current value and its editable unit label.

        :param p: Active ring painter.
        :param color: Color used for the current value.
        :return: None.
        :rtype: None
        """

        theme = THEMES[self.controller.theme]
        font = QFont()
        font.setPixelSize(
            36 if self.editable else 38 if self.completed else 25
        )
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor(color))
        p.drawText(
            self.rect().adjusted(0, -8, 0, -8)
            if self.editable
            else self.rect(),
            Qt.AlignmentFlag.AlignCenter,
            "!" if self.completed else str(math.ceil(self.value)),
        )
        font.setPixelSize(10)
        font.setWeight(QFont.Weight.Normal)
        p.setFont(font)
        p.setPen(QColor(theme.muted))
        if self.editable and not self.input_error.isVisible():
            p.drawText(
                self.rect().adjusted(0, 40, 0, 0),
                Qt.AlignmentFlag.AlignCenter,
                translate("swiftGuard", "INSTANT")
                if self.value == 0
                else translate("swiftGuard", "Seconds"),
            )

    def angle_at(
        self,
        point: QPointF,
    ) -> float:
        """
        Measure the angle from the ring center to a widget-local point.

        :param point: Position relative to the widget.
        :type point: QPointF
        :return: Angle in radians from the positive horizontal axis.
        :rtype: float
        """

        return math.atan2(
            point.y() - self.height() / 2, point.x() - self.width() / 2
        )

    def mousePressEvent(
        self,
        event: QMouseEvent,
    ) -> None:
        """
        Open center text editing or begin a drag within the editable
        ring band.

        :param event: Mouse press supplying the button and widget-local
            position.
        :type event: PySide6.QtGui.QMouseEvent
        :return: None.
        :rtype: None
        """

        if self.editable and event.button() == Qt.MouseButton.LeftButton:
            radius = math.hypot(
                event.position().x() - self.width() / 2,
                event.position().y() - self.height() / 2,
            )
            if radius < 40:
                self.open_editor()
                event.accept()
                return
            if not 60 <= radius <= 85:
                return
            angle = (self.angle_at(event.position()) + math.pi / 2) % math.tau
            self.setValue(round(angle / math.tau * self.MAXIMUM))
            self.drag_angle = self.angle_at(event.position())
            self.drag_value = float(self.value)
        super().mousePressEvent(event)

    def mouseMoveEvent(
        self,
        event: QMouseEvent,
    ) -> None:
        """
        Accumulate wrapped angular drag deltas into a bounded period
        value.

        :param event: Mouse movement supplying position and pressed
            buttons.
        :type event: PySide6.QtGui.QMouseEvent
        :return: None.
        :rtype: None
        """

        if (
            self.editable
            and self.drag_angle is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            angle = self.angle_at(event.position())
            delta = (angle - self.drag_angle + math.pi) % math.tau - math.pi
            self.drag_value = max(
                self.MINIMUM,
                min(
                    self.MAXIMUM,
                    self.drag_value
                    + delta / math.tau * (self.MAXIMUM - self.MINIMUM),
                ),
            )
            self.drag_angle = angle
            self.setValue(self.drag_value)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(
        self,
        event: QMouseEvent,
    ) -> None:
        """
        Clear angular drag tracking and forward the release to Qt.

        :param event: Mouse release forwarded to the base widget.
        :type event: PySide6.QtGui.QMouseEvent
        :return: None.
        :rtype: None
        """

        self.drag_angle = None
        super().mouseReleaseEvent(event)


class CheckOption(QCheckBox):
    """
    Paint a translated checkbox using the controller's active theme
    palette.
    """

    def __init__(
        self,
        text: str,
        controller: SwiftGuardWindow,
    ) -> None:
        """
        Bind the label and configure pointer and keyboard interaction.

        :param text: Canonical checkbox label for translation.
        :type text: str
        :param controller: Controller exposing the active theme key.
        :type controller: SwiftGuardWindow
        :return: None.
        :rtype: None
        """

        super().__init__()
        bind(self, "text", text)
        self.controller = controller
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def paintEvent(
        self,
        event: QPaintEvent,
    ) -> None:
        """
        Paint the themed box, optional check mark, and label with
        disabled opacity.

        :param event: Paint request; the entire checkbox is redrawn.
        :type event: PySide6.QtGui.QPaintEvent
        :return: None.
        :rtype: None
        """

        theme = THEMES[self.controller.theme]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.45)
        y = (self.height() - 18) / 2
        p.setBrush(QColor(theme.card))
        p.setPen(
            QPen(
                QColor(
                    theme.accent
                    if self.isEnabled()
                    and (self.isChecked() or self.underMouse())
                    else theme.line
                ),
                1.4,
            )
        )
        p.drawRoundedRect(QRectF(1, y, 18, 18), 5, 5)
        if self.isChecked():
            p.setPen(
                QPen(
                    QColor(theme.accent),
                    2,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            p.drawPolyline(
                [QPointF(5, y + 9), QPointF(9, y + 13), QPointF(15, y + 5)]
            )
        p.setPen(QColor(theme.ink))
        p.drawText(
            self.rect().adjusted(28, 0, 0, 0),
            Qt.AlignmentFlag.AlignVCenter,
            self.text(),
        )
        paint_focus(p, self, theme.accent, radius=5, inset=1)


class OutsideClickObserver:
    """
    Global mouse events only; never records keys, screen contents, or
    input.
    """

    def __init__(
        self,
        callback: Callable[[], object],
    ) -> None:
        """
        Register a global mouse-down callback when macOS and AppKit are
        available.

        Other platforms do nothing; unavailable native monitoring leaves
        callers free to rely on Qt activation handling.

        :param callback: Zero-argument callable invoked for observed
            global mouse downs.
        :type callback: collections.abc.Callable[[], object]
        :return: None.
        :rtype: None
        """

        self.monitor: object | None = None
        self.appkit: ModuleType | None = None
        if sys.platform != "darwin":
            return
        try:
            import AppKit
        except ImportError as error:
            LOGGER.warning(
                f"Outside-click observation uses Qt activation "
                f"fallback: {error}"
            )
            return
        self.appkit = AppKit
        self.callback: Callable[[object], object] = lambda event: callback()
        mask = (
            AppKit.NSEventMaskLeftMouseDown
            | AppKit.NSEventMaskRightMouseDown
            | AppKit.NSEventMaskOtherMouseDown
        )
        self.monitor = (
            AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
                mask, self.callback
            )
        )
        if self.monitor is None:
            LOGGER.warning(
                "macOS global mouse observation unavailable; "
                "using activation fallback"
            )

    def stop(self) -> None:
        """
        Remove an installed native mouse monitor, safely ignoring
        repeated calls.

        :return: None.
        :rtype: None
        """

        if self.monitor is not None and self.appkit is not None:
            self.appkit.NSEvent.removeMonitor_(self.monitor)
            self.monitor = None


class AccessibleControl(QAccessibleWidget, QAccessibleValueInterface):
    """
    Expose custom timeline and ring values through Qt accessibility.
    """

    def __init__(
        self,
        widget: TimeRing | EventTimeline,
    ) -> None:
        """
        Bind an accessible interface to its existing visual control.

        :param widget: Control whose value and actions are exposed.
        :type widget: TimeRing or EventTimeline
        :return: None.
        :rtype: None
        """

        role = (
            QAccessible.Role.ProgressBar
            if isinstance(widget, TimeRing) and not widget.editable
            else QAccessible.Role.Slider
        )
        QAccessibleWidget.__init__(self, widget, role)
        QAccessibleValueInterface.__init__(self)

    def interface_cast(  # type: ignore[override]  # PySide stubs use int.
        self,
        kind: QAccessible.InterfaceType,
    ) -> object:
        """
        Expose the Qt value interface alongside standard widget actions.

        :param kind: Requested interface category.
        :type kind: QAccessible.InterfaceType
        :return: The value interface or the inherited interface.
        :rtype: object
        """

        if kind == QAccessible.InterfaceType.ValueInterface:
            # The second C++ base owns the value-interface vtable.
            return Shiboken.VoidPtr(Shiboken.getCppPointer(self)[1])
        result = super().interface_cast(kind)
        return result if result is not None else Shiboken.VoidPtr(0)

    def currentValue(self) -> int:
        """
        Return the current period, countdown or one-based event index.

        :return: Current displayed value.
        :rtype: int
        """

        widget = self.object()
        if isinstance(widget, TimeRing):
            return math.ceil(widget.value)
        if isinstance(widget, EventTimeline):
            return max(0, widget.current + 1)
        raise RuntimeError("Accessible control no longer exists")

    def minimumValue(self) -> int:
        """
        Return the lower value bound.

        :return: One for a selected timeline, otherwise zero.
        :rtype: int
        """

        widget = self.object()
        return (
            1
            if isinstance(widget, EventTimeline) and widget.current >= 0
            else 0
        )

    def maximumValue(self) -> int:
        """
        Return the current upper bound.

        :return: Maximum period, countdown or number of events.
        :rtype: int
        """

        widget = self.object()
        if isinstance(widget, TimeRing):
            return (
                widget.MAXIMUM
                if widget.editable
                else math.ceil(widget.countdown_total)
            )
        if isinstance(widget, EventTimeline):
            return len(widget.events)
        raise RuntimeError("Accessible control no longer exists")

    def minimumStepSize(self) -> int:
        """
        Return the smallest supported step.

        :return: One second or event.
        :rtype: int
        """

        return 1

    def setCurrentValue(
        self,
        value: object,
    ) -> None:
        """
        Forward accessible edits through the existing UI action paths.

        :param value: Requested numeric value.
        :type value: object
        :return: None.
        :rtype: None
        """

        widget = self.object()
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or (isinstance(value, float) and not math.isfinite(value))
        ):
            LOGGER.warning("Invalid accessibility value")
            return
        if isinstance(widget, TimeRing) and widget.editable:
            if widget.isEnabled():
                widget.setValue(value)
        elif isinstance(widget, EventTimeline):
            self._select_timeline_value(widget, value)

    @staticmethod
    def _select_timeline_value(
        widget: EventTimeline,
        value: float,
    ) -> None:
        """
        Translate a one-based accessible value into timeline selection.

        :param widget: Timeline receiving the selection.
        :param value: Validated numeric value.
        :return: None.
        :rtype: None
        """

        if not widget.isEnabled() or not widget.events:
            return
        position = round(value)
        if widget.current < 0 and position <= 0:
            return
        widget.selected.emit(max(0, min(len(widget.events) - 1, position - 1)))

    def text(
        self,
        kind: QAccessible.Text,
    ) -> str:
        """
        Return the numeric value or standard translated widget text.

        :param kind: Requested accessible text.
        :type kind: QAccessible.Text
        :return: Accessible text.
        :rtype: str
        """

        if kind == QAccessible.Text.Value:
            return str(self.currentValue())
        return super().text(kind)


def accessible_control_factory(
    classname: str,
    obj: QObject,
) -> QAccessibleWidget | None:
    """
    Create interfaces only for swiftGuard's custom value controls.

    :param classname: Qt class name.
    :type classname: str
    :param obj: Accessible object.
    :type obj: QObject
    :return: Custom interface or None for Qt's normal fallback.
    :rtype: QAccessibleWidget or None
    """

    if isinstance(obj, (TimeRing, EventTimeline)):
        return AccessibleControl(obj)
    return None


QAccessible.installFactory(accessible_control_factory)
