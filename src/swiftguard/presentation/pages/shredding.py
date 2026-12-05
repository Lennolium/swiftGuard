#!/usr/bin/env python3

"""
pages/shredding.py: Select and reorder future shredding targets.

Store ordered paths in encrypted configuration, never event history.
Removing a target does not alter the filesystem.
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
import logging
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from threading import Event, Thread
from time import perf_counter
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QDesktopServices,
    QDrag,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QFontMetrics,
    QHelpEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QFileDialog,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QToolTip,
)

from core.protection.responses import ResponseResult
from core.protection.shred_estimate import Estimate, scan
from core.storage.settings import SettingsTransferError
from presentation.components.controls import EventList
from presentation.components.motion import InlineReveal, reveal_notice
from presentation.components.widgets import (
    DragTitle,
    Surface,
    action,
    caption,
    clamp_rect,
    horizontal,
    vertical,
)
from presentation.i18n import QT_TRANSLATE_NOOP, bind, translate
from presentation.styling.icons import icon
from presentation.styling.styles import style, stylesheet
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow

HELPER_PATH = "/Library/PrivilegedHelperTools/swiftGuardhelper"


class FullDiskAccessDialog(QDialog):
    """
    Explain approval and poll only the helper's fixed test access.
    """

    def __init__(
        self, window: SwiftGuardWindow, state: str = "initial"
    ) -> None:
        """
        Build a retained, asynchronous, themed access guidance dialog.

        :param window: Preference and theme owner.
        :type window: SwiftGuardWindow
        :param state: Initial guidance or sanitized probe result.
        :type state: str
        :return: None.
        :rtype: None
        """

        super().__init__(
            window.boxes["shredding"],
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint,
        )
        self.setModal(True)
        self.window_owner = window
        self.access_state = state
        self.retired = False
        self.probing = False
        self.copy_timer = QTimer(self)
        self.copy_timer.setSingleShot(True)
        self.copy_timer.setInterval(2000)
        self.copy_timer.timeout.connect(self.reset_copy_icon)
        self.probe_timer = QTimer(self)
        self.probe_timer.setSingleShot(True)
        self.probe_timer.setInterval(2000)
        self.probe_timer.timeout.connect(self.poll_access)
        self.finished.connect(self.retire)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(600)
        bind(
            self,
            "windowTitle",
            QT_TRANSLATE_NOOP("swiftGuard", "Helper Full Disk Access"),
        )
        self.setStyleSheet(stylesheet(THEMES[window.theme], window.theme))
        surface = Surface(window)
        vertical(self).addWidget(surface)
        body = vertical(surface, 26, 14)
        self.title = DragTitle(
            QT_TRANSLATE_NOOP("swiftGuard", "Helper Full Disk Access"), self
        )
        self.title.setProperty("pointSize", 19)
        body.addWidget(self.title)
        body.addWidget(
            caption(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Allow the helper to delete privacy-protected files "
                    "and folders by granting Full Disk Access.",
                ),
                13,
                muted=True,
            )
        )
        body.addWidget(
            caption(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "1. Open System Settings > Privacy & Security > "
                    "Full Disk Access.",
                )
            )
        )
        self.settings_button = action(
            QT_TRANSLATE_NOOP("swiftGuard", "Open System Settings"),
            self.open_settings,
        )
        body.addWidget(self.settings_button)
        body.addWidget(
            caption(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "2. If swiftGuardhelper is already listed, "
                    "skip to step 3. Otherwise, click +, then press "
                    "Shift (⇧)-Command (⌘)-G and paste "
                    "this path to add the helper.",
                )
            )
        )
        self.path = QLineEdit(HELPER_PATH)
        self.path.setReadOnly(True)
        self.path.setCursor(Qt.CursorShape.IBeamCursor)
        bind(
            self.path,
            "accessibleName",
            QT_TRANSLATE_NOOP("swiftGuard", "Installed helper path"),
        )
        body.addWidget(self.path)
        self.copy_action = self.path.addAction(
            icon("copy", THEMES[window.theme].muted, 16),
            QLineEdit.ActionPosition.TrailingPosition,
        )
        self.copy_action.triggered.connect(self.copy_path)
        self.copy_action.setToolTip(
            translate("swiftGuard", "Copy helper path")
        )
        for button in self.path.findChildren(QToolButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            bind(
                button,
                "toolTip",
                QT_TRANSLATE_NOOP("swiftGuard", "Copy helper path"),
            )
            bind(
                button,
                "accessibleName",
                QT_TRANSLATE_NOOP("swiftGuard", "Copy helper path"),
            )
        body.addWidget(
            caption(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "3. Enable the helper's switch. If macOS requests it, "
                    "restart the helper before continuing.",
                ),
            )
        )
        self.feedback = caption("", 12)
        self.feedback.hide()
        body.addWidget(self.feedback)
        self.access_note = caption(
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Checking helper access automatically. Selection opens "
                "once access is confirmed and this window is active.",
            ),
            12,
            muted=True,
        )
        body.addWidget(self.access_note)
        buttons = horizontal()
        buttons.addWidget(
            action(
                QT_TRANSLATE_NOOP("swiftGuard", "Cancel"),
                self.reject,
            )
        )
        body.addLayout(buttons)
        theme = THEMES[window.theme]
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
        self.adjustSize()
        parent = window.boxes["shredding"]
        target = QRect(QPoint(), self.size())
        target.moveCenter(parent.geometry().center())
        screen = (
            QApplication.screenAt(parent.geometry().center())
            or parent.screen()
        )
        self.move(clamp_rect(target, screen.availableGeometry()).topLeft())

    def copy_path(self) -> None:
        """
        Copy only the fixed installed helper path.

        :return: None.
        :rtype: None
        """

        QApplication.clipboard().setText(HELPER_PATH)
        self.copy_action.setIcon(
            icon("check", THEMES[self.window_owner.theme].accent, 16)
        )
        self.copy_timer.start()

    def reset_copy_icon(self) -> None:
        """
        Restore the copy affordance after its two-second confirmation.

        :return: None.
        :rtype: None
        """

        self.copy_action.setIcon(
            icon("copy", THEMES[self.window_owner.theme].muted, 16)
        )

    def poll_access(self) -> None:
        """
        Serialize probes and open selection only in the foreground.

        :return: None.
        :rtype: None
        """

        if self.retired or self.probing:
            return
        window = self.window_owner
        if (
            getattr(window, "_resources_closed", False)
            or window.model.configuration_error
        ):
            self.reject()
            return
        self.probing = True
        window.shred_access_checking = True
        if not window.session.helper.check_privacy_access(self.access_checked):
            self.access_checked("unavailable")

    def access_checked(self, state: str) -> None:
        """
        Keep failed checks blocked without overlapping work.

        :param state: Sanitized helper test access result.
        :type state: str
        :return: None.
        :rtype: None
        """

        if self.retired:
            return
        self.probing = False
        self.window_owner.shred_access_checking = False
        self.access_state = state
        source = (
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Helper test access confirmed. Return to this window to "
                "open selection.",
            )
            if state == "accessible"
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Helper test access is denied. Enable Full Disk Access; "
                "checking continues automatically.",
            )
            if state == "denied"
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Helper test access is unavailable. Selection remains "
                "blocked; checking continues automatically.",
            )
        )
        bind(self.access_note, "text", source)
        if (
            getattr(self.window_owner, "_resources_closed", False)
            or self.window_owner.model.configuration_error
        ):
            self.reject()
        elif state == "accessible" and self.isActiveWindow():
            self.accept()
        else:
            self.probe_timer.start()

    def retire(self, result: int) -> None:
        """
        Stop dialog timers and ignore any in-flight helper callback.

        :param result: Qt dialog completion code.
        :type result: int
        :return: None.
        :rtype: None
        """

        self.retired = True
        self.copy_timer.stop()
        self.probe_timer.stop()
        self.window_owner.shred_access_checking = False

    def open_settings(self) -> None:
        """
        Open privacy settings without claiming permission was granted.

        :return: None.
        :rtype: None
        """

        if not QDesktopServices.openUrl(
            QUrl(
                "x-apple.systempreferences:"
                "com.apple.preference.security?Privacy_AllFiles"
            )
        ):
            logging.getLogger(__name__).error(
                "Could not open macOS Full Disk Access settings"
            )
            self.feedback.setText(
                translate(
                    "swiftGuard",
                    "Could not open System Settings. Open Privacy & Security "
                    "> Full Disk Access manually.",
                )
            )
            self.feedback.show()


def request_picker(
    window: SwiftGuardWindow, picker: Callable[[], None]
) -> None:
    """
    Check access before showing guidance or the requested native picker.

    :param window: Current presentation and verified preference owner.
    :type window: SwiftGuardWindow
    :param picker: Deferred native picker for this user request.
    :type picker: Callable[[], None]
    :return: None.
    :rtype: None
    """

    if (
        window.model.configuration_error
        or getattr(window, "_resources_closed", False)
        or window.shred_check_revision is not None
    ):
        return
    if not window.preferences.critical_changes_allowed():
        logging.getLogger(__name__).warning(
            "Shredding picker denied: settings access expired"
        )
        return
    if window.shred_access_prompt is not None:
        window.shred_access_prompt.raise_()
        window.shred_access_prompt.activateWindow()
        return
    if window.shred_access_checking:
        return
    window.shred_access_checking = True
    requested_at = perf_counter()
    revision = window.shred_selection_revision
    received_at: float | None = None

    def checked(state: str) -> None:
        """
        Show guidance only when access could not be confirmed.

        :param state: Sanitized helper access result.
        :type state: str
        :return: None.
        :rtype: None
        """

        nonlocal received_at

        if received_at is None:
            received_at = perf_counter()
            logging.getLogger(__name__).debug(
                "Shredding picker timing: phase=access_reply "
                f"elapsed_ms={(received_at - requested_at) * 1000:.1f}"
            )
        if (
            getattr(window, "_resources_closed", False)
            or window.model.configuration_error
            or not window.preferences.critical_changes_allowed()
            or revision != window.shred_selection_revision
        ):
            window.shred_access_checking = False
            return
        if (
            state == "accessible"
            and QApplication.applicationState()
            != Qt.ApplicationState.ApplicationActive
        ):
            QTimer.singleShot(200, window, lambda: checked(state))
            return
        window.shred_access_checking = False
        if state == "accessible":
            logging.getLogger(__name__).debug(
                "Shredding picker timing: phase=before_native_dialog "
                f"elapsed_ms={(perf_counter() - requested_at) * 1000:.1f} "
                f"foreground_wait_ms="
                f"{(perf_counter() - received_at) * 1000:.1f}"
            )
            picker()
        else:
            show_access_guidance(window, picker, state)

    if not window.session.helper.check_privacy_access(checked):
        checked("unavailable")


def show_access_guidance(
    window: SwiftGuardWindow, picker: Callable[[], None], state: str
) -> None:
    """
    Show initial or failed-test guidance, never an access certificate.

    :param window: Current presentation and preference owner.
    :type window: SwiftGuardWindow
    :param picker: Native selection requested by the user.
    :type picker: Callable[[], None]
    :param state: Initial, denied or unavailable probe result.
    :type state: str
    :return: None.
    :rtype: None
    """

    prompt = FullDiskAccessDialog(window, state)
    window.shred_access_prompt = prompt

    def finished(result: int) -> None:
        """
        Open selection only after foreground access confirmation.

        :param result: Accepted continuation or cancelled guidance.
        :type result: int
        :return: None.
        :rtype: None
        """

        window.shred_access_prompt = None
        confirmed = prompt.access_state == "accessible"
        prompt.deleteLater()
        if (
            result != QDialog.DialogCode.Accepted
            or not confirmed
            or getattr(window, "_resources_closed", False)
            or window.model.configuration_error
        ):
            return
        picker()

    prompt.finished.connect(finished)
    prompt.show()
    prompt.poll_access()


class EstimateService(QObject):
    """
    Scan targets off the Qt thread, one scan at a time.
    """

    completed = Signal(int, object)
    changed = Signal()

    def __init__(self, parent: QObject, *, enabled: bool = True) -> None:
        """
        Create an inert, coalescing metadata scanner.

        :param parent: Qt lifetime owner.
        :type parent: QObject
        :param enabled: Whether filesystem scans may run.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.paths: tuple[str, ...] = ()
        self.enabled = enabled
        self.results: dict[str, Estimate | None] = {}
        self.running = False
        self.generation = 0
        self.closed = Event()
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.setInterval(5000)
        self.timeout.timeout.connect(self._timeout)
        self.completed.connect(
            self._receive, Qt.ConnectionType.QueuedConnection
        )
        self.destroyed.connect(self.closed.set)

    def select(self, paths: tuple[str, ...]) -> None:
        """
        Queue a fresh scan when the selected paths change.

        :param paths: Ordered selected targets.
        :type paths: tuple[str, ...]
        :return: None.
        :rtype: None
        """

        if paths == self.paths:
            return
        self.paths = paths
        self.results = {}
        self.generation += 1
        if not self.enabled:
            self.results = dict.fromkeys(paths)
            return
        if not self.running and paths:
            self._start()

    def _start(self) -> None:
        """
        Start one worker and never overlap scans.

        :return: None.
        :rtype: None
        """

        self.running = True
        self.timeout.start()
        generation, paths = self.generation, self.paths

        def run() -> None:
            """
            Deliver bounded scan results unless the owner has closed.

            :return: None.
            :rtype: None
            """

            result = scan(paths)
            if not self.closed.is_set():
                try:
                    self.completed.emit(generation, result)
                except RuntimeError:
                    logging.getLogger(__name__).warning(
                        "Shredding estimate receiver no longer available"
                    )

        Thread(target=run, daemon=True).start()

    def refresh(self) -> None:
        """
        Invalidate the result and request a new metadata scan.

        :return: None.
        :rtype: None
        """

        self.results = {}
        self.generation += 1
        if not self.enabled:
            self.results = dict.fromkeys(self.paths)
        elif not self.running and self.paths:
            self._start()
        self.changed.emit()

    def _timeout(self) -> None:
        """
        Expose a stalled scan without spawning replacement work.

        :return: None.
        :rtype: None
        """

        self.results = dict.fromkeys(self.paths)
        self.changed.emit()

    def _receive(
        self, generation: int, result: dict[str, Estimate | None]
    ) -> None:
        """
        Discard stale results and start the pending selection.

        :param generation: Selection revision used by the worker.
        :type generation: int
        :param result: Per-target estimates or unavailable markers.
        :type result: dict[str, Estimate or None]
        :return: None.
        :rtype: None
        """

        self.timeout.stop()
        self.running = False
        if generation == self.generation:
            self.results = result
            self.changed.emit()
        elif self.paths:
            self._start()


def estimate_text(value: Estimate | None) -> str:
    """
    Format one estimate or explicitly show that it is unavailable.

    :param value: Completed estimate or unavailable marker.
    :type value: Estimate or None
    :return: Localized size and duration description.
    :rtype: str
    """

    if value is None:
        return translate("swiftGuard", "Size and time unavailable")
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    size = float(value.size)
    unit = units[0]
    for unit in units:
        if size < 1024 or unit == units[-1]:
            break
        size /= 1024
    seconds = max(1, round(value.seconds))
    return translate("swiftGuard", "{size} {unit} · about {seconds} s").format(
        size=str(round(size)), unit=unit, seconds=seconds
    )


class PathDelegate(QStyledItemDelegate):
    """
    Paint readable path rows with a drag handle and removal cross.
    """

    def initStyleOption(
        self,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        """
        Suppress duplicate text from the default styled row painter.

        :param option: Mutable row style.
        :type option: QStyleOptionViewItem
        :param index: Path model index.
        :type index: QModelIndex or QPersistentModelIndex
        :return: None.
        :rtype: None
        """

        super().initStyleOption(option, index)
        option.text = ""
        option.state &= ~QStyle.StateFlag.State_Selected
        option.state &= ~QStyle.StateFlag.State_MouseOver

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        """
        Render plain names and elided paths in the active palette.

        :param painter: Viewport painter.
        :type painter: QPainter
        :param option: Row geometry and selection state.
        :type option: QStyleOptionViewItem
        :param index: Path model index.
        :type index: QModelIndex or QPersistentModelIndex
        :return: None.
        :rtype: None
        """

        view = self.parent()
        if not isinstance(view, PathList):
            raise TypeError("Path list delegate has no compatible view")
        theme = THEMES[view.controller.theme]
        path = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(path, str):
            raise TypeError("Path list item has no string path")
        original = QStyleOptionViewItem(option)
        original.text = ""
        original.state &= ~QStyle.StateFlag.State_Selected
        original.state &= ~QStyle.StateFlag.State_MouseOver
        super().paint(painter, original, index)
        painter.save()
        rect = option.rect.adjusted(42, 10, -58, -8)
        font = option.font
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(theme.ink))
        rank = f"{index.row() + 1}."
        rank_width = painter.fontMetrics().horizontalAdvance(rank)
        painter.drawText(
            QRect(rect.x(), rect.y(), rank_width, 20),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            rank,
        )
        title = rect.adjusted(rank_width + 7, 0, 0, 0)
        estimate = index.data(Qt.ItemDataRole.UserRole + 1)
        font.setPixelSize(11)
        font.setBold(False)
        painter.setFont(font)
        estimate_width = (
            painter.fontMetrics().horizontalAdvance(estimate)
            if isinstance(estimate, str)
            else 0
        )
        name_width = max(0, title.width() - estimate_width - 12)
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        name = Path(path).name or path
        painter.drawText(
            QRect(title.x(), title.y(), name_width, 20),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(
                name, Qt.TextElideMode.ElideMiddle, name_width
            ),
        )
        font.setPixelSize(11)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(theme.muted))
        painter.drawText(
            QRect(rect.x(), rect.y() + 20, rect.width(), 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(
                path, Qt.TextElideMode.ElideLeft, rect.width()
            ),
        )
        if isinstance(estimate, str):
            painter.drawText(
                QRect(
                    title.right() - estimate_width + 1,
                    title.y(),
                    estimate_width,
                    20,
                ),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                estimate,
            )
        pointer = view.viewport().mapFromGlobal(QCursor.pos())
        icon(
            "drag",
            theme.accent
            if view.viewport().underMouse()
            and view.grip_rect(option.rect).contains(pointer)
            else theme.muted,
            17,
        ).paint(painter, view.grip_rect(option.rect).adjusted(6, 6, -6, -6))
        hovered = view.viewport().underMouse() and view.remove_rect(
            option.rect
        ).contains(pointer)
        if hovered:
            painter.setPen(QColor("#d66f65" if theme.dark else "#a43c35"))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                view.remove_rect(option.rect).adjusted(2, 2, -2, -2), 6, 6
            )
        icon(
            "close",
            "#f18a7e"
            if hovered and theme.dark
            else "#bf4539"
            if hovered
            else "#d66f65"
            if theme.dark
            else "#a43c35",
            17,
        ).paint(
            painter,
            view.remove_rect(option.rect).adjusted(6, 6, -6, -6),
        )
        painter.restore()


class PathList(EventList):
    """
    Reuse smooth event scrolling and restrict internal drag to the grip.
    """

    def __init__(self, window: SwiftGuardWindow) -> None:
        """
        Configure internal moves and accessible keyboard removal.

        :param window: Controller owning encrypted selection.
        :type window: SwiftGuardWindow
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.controller = window
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.grip_pressed = False
        self.drag_index = QPersistentModelIndex()
        self.drop_row: int | None = None
        self.move_pending = False
        self.estimate_refresh_pending = False
        self.setObjectName("shreddingPaths")
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDropIndicatorShown(False)
        self.setAutoScroll(True)
        self.setSpacing(4)
        self.setMouseTracking(True)
        self.setItemDelegate(PathDelegate(self))

    @staticmethod
    def grip_rect(rect: QRect) -> QRect:
        """
        Return the centered drag grip hit region.

        :param rect: Complete row rectangle.
        :type rect: QRect
        :return: Grip hit rectangle.
        :rtype: QRect
        """

        return QRect(rect.left() + 8, rect.center().y() - 14, 29, 29)

    @staticmethod
    def remove_rect(rect: QRect) -> QRect:
        """
        Keep the cross inset from the card edge and text.

        :param rect: Complete row rectangle.
        :type rect: QRect
        :return: Removal hit rectangle.
        :rtype: QRect
        """

        return QRect(rect.right() - 49, rect.center().y() - 14, 29, 29)

    def viewportEvent(self, event: QEvent) -> bool:
        """
        Use Qt's delayed tooltip event for the removal hit region.

        :param event: Viewport event.
        :type event: QEvent
        :return: Whether the tooltip was handled.
        :rtype: bool
        """

        if isinstance(event, QHelpEvent):
            item = self.itemAt(event.pos())
            if item is not None:
                row = self.visualItemRect(item)
                rect = self.remove_rect(row)
                if rect.contains(event.pos()):
                    QToolTip.showText(
                        event.globalPos(),
                        translate(
                            "swiftGuard",
                            QT_TRANSLATE_NOOP("swiftGuard", "Remove"),
                        ),
                        self.viewport(),
                        rect,
                    )
                    event.accept()
                    return True
                path_rect = QRect(
                    row.left() + 42, row.top() + 30, row.width() - 100, 18
                )
                if path_rect.contains(event.pos()):
                    QToolTip.showText(
                        event.globalPos(),
                        item.data(Qt.ItemDataRole.UserRole),
                        self.viewport(),
                        path_rect,
                    )
                    event.accept()
                    return True
                title_rect = QRect(
                    row.left() + 42, row.top() + 10, row.width() - 100, 20
                )
                if title_rect.contains(event.pos()):
                    path = item.data(Qt.ItemDataRole.UserRole)
                    estimate = item.data(Qt.ItemDataRole.UserRole + 1)
                    QToolTip.showText(
                        event.globalPos(),
                        f"{Path(path).name or path}\n{estimate}",
                        self.viewport(),
                        title_rect,
                    )
                    event.accept()
                    return True
            QToolTip.hideText()
            event.accept()
            return True
        return super().viewportEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """
        Remove on a cross click or arm a handle-only drag.

        :param event: Pointer press in viewport coordinates.
        :type event: QMouseEvent
        :return: None.
        :rtype: None
        """

        point = event.position().toPoint()
        item = self.itemAt(point)
        self.grip_pressed = False
        if item is not None and event.button() == Qt.MouseButton.LeftButton:
            rect = self.visualItemRect(item)
            if self.remove_rect(rect).contains(point):
                remove_path(
                    self.controller, item.data(Qt.ItemDataRole.UserRole)
                )
                event.accept()
                return
            self.grip_pressed = self.grip_rect(rect).contains(point)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """
        Expose grip and cross cursors without changing scrolling.

        :param event: Pointer movement.
        :type event: QMouseEvent
        :return: None.
        :rtype: None
        """

        point = event.position().toPoint()
        item = self.itemAt(point)
        cursor = Qt.CursorShape.ArrowCursor
        if item is not None:
            rect = self.visualItemRect(item)
            if self.remove_rect(rect).contains(point):
                cursor = Qt.CursorShape.PointingHandCursor
            elif self.grip_rect(rect).contains(point):
                cursor = Qt.CursorShape.OpenHandCursor
        self.viewport().setCursor(cursor)
        self.viewport().update()
        super().mouseMoveEvent(event)

    def startDrag(self, actions: Qt.DropAction) -> None:
        """
        Begin a move only from the grip in editable configuration.

        :param actions: Supported Qt drop actions.
        :type actions: Qt.DropAction
        :return: None.
        :rtype: None
        """

        item = self.currentItem()
        allowed = self.grip_pressed
        self.grip_pressed = False
        if (
            not allowed
            or item is None
            or self.controller.model.configuration_error
        ):
            return
        self.scroll_animation.stop()
        self.drag_index = QPersistentModelIndex(self.indexFromItem(item))
        drag = QDrag(self)
        drag.setMimeData(self.mimeData([item]))
        rect = self.visualItemRect(item)
        image = self.viewport().grab(rect)
        ghost = QPixmap(image.size())
        ghost.setDevicePixelRatio(image.devicePixelRatio())
        ghost.fill(Qt.GlobalColor.transparent)
        painter = QPainter(ghost)
        painter.setOpacity(0.58)
        painter.drawPixmap(0, 0, image)
        painter.end()
        drag.setPixmap(ghost)
        drag.setHotSpot(self.grip_rect(rect).center() - rect.topLeft())
        try:
            drag.exec(Qt.DropAction.MoveAction, Qt.DropAction.MoveAction)
        finally:
            self.drag_index = QPersistentModelIndex()
            self.drop_row = None
            self.viewport().update()
            # QDrag owns no source cleanup: moveRows moved the original.
            # Commit after the nested native drag loop has finished.
            if self.move_pending:
                self.move_pending = False
                self.persist_order()
            if self.estimate_refresh_pending:
                self.estimate_refresh_pending = False
                refresh_shredding(self.controller)
            drag.deleteLater()

    def refresh_estimates(self) -> None:
        """
        Defer reconstruction until the native drag has finished.

        :return: None.
        :rtype: None
        """

        if self.drag_index.isValid():
            self.estimate_refresh_pending = True
        else:
            refresh_shredding(self.controller)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """
        Accept only this view's active grip-initiated native move.

        :param event: Incoming native drag.
        :type event: QDragEnterEvent
        :return: None.
        :rtype: None
        """

        if (
            event.source() is self
            and self.drag_index.isValid()
            and not self.controller.model.configuration_error
            and event.possibleActions() & Qt.DropAction.MoveAction
        ):
            super().dragEnterEvent(event)
        else:
            event.ignore()

    def insertion_row(self, point: QPoint) -> int:
        """
        Locate the nearest row boundary for a drop position.

        :param point: Viewport pointer position.
        :type point: QPoint
        :return: Insertion boundary in the current model.
        :rtype: int
        """

        for row in range(self.count()):
            if point.y() < self.visualItemRect(self.item(row)).center().y():
                return row
        return self.count()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        """
        Retain native autoscroll while painting our own gap indicator.

        :param event: Native drag movement.
        :type event: QDragMoveEvent
        :return: None.
        :rtype: None
        """

        if (
            event.source() is not self
            or not self.drag_index.isValid()
            or self.controller.model.configuration_error
            or not event.possibleActions() & Qt.DropAction.MoveAction
        ):
            self.drop_row = None
            event.ignore()
        else:
            super().dragMoveEvent(event)
            self.drop_row = self.insertion_row(event.position().toPoint())
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        self.viewport().update()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        """
        Clear the custom indicator when a native drag leaves.

        :param event: Native drag exit.
        :type event: QDragLeaveEvent
        :return: None.
        :rtype: None
        """

        self.drop_row = None
        super().dragLeaveEvent(event)
        self.viewport().update()

    def indicator_rect(self, row: int) -> QRect:
        """
        Center a three-pixel insertion line in the inter-row gap.

        :param row: Insertion boundary.
        :type row: int
        :return: Inset indicator rectangle.
        :rtype: QRect
        """

        before = self.visualItemRect(self.item(row - 1)) if row else None
        after = (
            self.visualItemRect(self.item(row)) if row < self.count() else None
        )
        if before is not None and after is not None:
            center = (before.bottom() + 1 + after.top()) // 2
        elif after is not None:
            center = after.top() - self.spacing()
        elif before is not None:
            center = before.bottom() + 1 + self.spacing()
        else:
            return QRect()
        return QRect(12, center - 1, self.viewport().width() - 32, 3)

    def paintEvent(self, event: QPaintEvent) -> None:
        """
        Paint a rounded insertion line after the normal path rows.

        :param event: Viewport paint request.
        :type event: QPaintEvent
        :return: None.
        :rtype: None
        """

        super().paintEvent(event)
        if self.drop_row is not None:
            rect = self.indicator_rect(self.drop_row)
            painter = QPainter(self.viewport())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(THEMES[self.controller.theme].accent))
            painter.drawRoundedRect(rect, 1.5, 1.5)
            painter.end()

    def dropEvent(self, event: QDropEvent) -> None:
        """
        Move the original native model row without insert-copy cleanup.

        :param event: Internal drop.
        :type event: QDropEvent
        :return: None.
        :rtype: None
        """

        if (
            event.source() is not self
            or not self.drag_index.isValid()
            or self.controller.model.configuration_error
            or not event.possibleActions() & Qt.DropAction.MoveAction
        ):
            event.ignore()
            return
        source = self.drag_index.row()
        target = self.insertion_row(event.position().toPoint())
        moved = target in (source, source + 1) or self.model().moveRows(
            QModelIndex(), source, 1, QModelIndex(), target
        )
        self.drop_row = None
        self.viewport().update()
        if moved:
            self.move_pending = target not in (source, source + 1)
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def persist_order(self) -> None:
        """
        Commit reordered paths, rolling back on an encrypted-save error.

        :return: None.
        :rtype: None
        """

        paths = tuple(
            self.item(row).data(Qt.ItemDataRole.UserRole)
            for row in range(self.count())
        )
        if paths != self.controller.shred_paths:
            save_selection(
                self.controller,
                enabled=self.controller.shred_enabled,
                paths=paths,
            )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """
        Remove selected entries with Delete without touching files.

        :param event: Keyboard input.
        :type event: QKeyEvent
        :return: None.
        :rtype: None
        """

        if (
            event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
            and self.currentItem() is not None
        ):
            remove_path(
                self.controller,
                self.currentItem().data(Qt.ItemDataRole.UserRole),
            )
            event.accept()
        else:
            super().keyPressEvent(event)


def build_shredding(window: SwiftGuardWindow) -> None:
    """
    Build file pickers and an ordered, smooth-scrolling target list.

    :param window: Controller owning selected paths.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    preferences = window.session.preferences.preferences
    window.shred_enabled = preferences.shred_enabled
    window.shred_paths = preferences.shred_paths
    window.shred_selection_revision = 0
    window.shred_check_revision = None
    window.shred_access_prompt = None
    window.shred_access_checking = False
    window.shred_estimates = EstimateService(
        window, enabled=not window.model.seed_demo
    )
    box = window.new_box(
        "shredding",
        QT_TRANSLATE_NOOP("swiftGuard", "Shredding"),
        QSize(650, 440),
    )
    controls = horizontal()
    window.shred_add_files = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Add files"),
        lambda: request_picker(window, lambda: choose_files(window)),
    )
    window.shred_add_folder = action(
        QT_TRANSLATE_NOOP("swiftGuard", "Add folder"),
        lambda: request_picker(window, lambda: choose_folder(window)),
    )
    controls.addWidget(window.shred_add_files)
    controls.addWidget(window.shred_add_folder)
    controls.addStretch()
    box.body.addLayout(controls)
    window.shred_list = PathList(window)
    window.shred_estimates.changed.connect(window.shred_list.refresh_estimates)
    bind(
        window.shred_list,
        "accessibleName",
        QT_TRANSLATE_NOOP("swiftGuard", "Selected files and folders"),
    )
    bind(
        window.shred_list,
        "toolTip",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Drag the grip to reorder. Click the cross or press Delete "
            "to remove from selection.",
        ),
    )
    box.body.addWidget(window.shred_list, 1)
    window.shred_empty = caption(
        QT_TRANSLATE_NOOP("swiftGuard", "No files or folders selected."),
        12,
        muted=True,
    )
    box.body.addWidget(window.shred_empty)
    window.shred_estimate_summary = caption("", 11, muted=True)
    window.shred_estimate_summary.setWordWrap(True)
    box.body.addWidget(window.shred_estimate_summary)
    window.shred_check_note = caption(
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Helper is checking deletion permissions (up to 2 minutes). "
            "Confirm any macOS access request.",
        ),
        12,
        muted=True,
    )
    window.shred_check_note.hide()
    InlineReveal(window.shred_check_note, box.body)
    window.shred_error = caption("", 12, True)
    window.shred_error.setWordWrap(True)
    window.shred_error.hide()
    InlineReveal(window.shred_error, box.body)
    window.rule_shred.toggled.connect(
        lambda enabled: edit_response(window, enabled=enabled)
    )
    window.rule_shred_force.toggled.connect(
        lambda force: edit_response(
            window, enabled=window.shred_enabled, force=force
        )
    )
    window.session.helper.shred_result.connect(
        lambda result: remove_completed(window, result)
    )
    window.session.helper.permissions_result.connect(
        window.shred_permissions_received
    )
    refresh_shredding(window)


def edit_response(
    window: SwiftGuardWindow, *, enabled: bool, force: bool | None = None
) -> None:
    """
    Authenticate the response switches before committing their values.

    :param window: Controller holding the response controls.
    :type window: SwiftGuardWindow
    :param enabled: Requested shredding response state.
    :type enabled: bool
    :param force: Optional force-close response choice.
    :type force: bool or None
    :return: None.
    :rtype: None
    """

    def apply() -> None:
        """
        Save only after the controller accepts the settings access.

        :return: None.
        :rtype: None
        """

        save_selection(
            window, enabled=enabled, paths=window.shred_paths, force=force
        )

    window.preferences.request_critical_change(
        apply, lambda: refresh_shredding(window)
    )


def refresh_shredding(window: SwiftGuardWindow) -> None:
    """
    Refresh names without filesystem access, keeping scroll and focus.

    :param window: Controller holding selection controls.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    with QSignalBlocker(window.rule_shred):
        window.rule_shred.setChecked(window.shred_enabled)
    with QSignalBlocker(window.rule_shred_force):
        window.rule_shred_force.setChecked(
            window.session.preferences.preferences.shred_force
        )
    window.rule_shred_force.setEnabled(
        window.shred_enabled and not window.model.configuration_error
    )
    bar = window.shred_list.verticalScrollBar()
    position = bar.value()
    current_row = window.shred_list.currentRow()
    current_item = window.shred_list.currentItem()
    current_path = (
        current_item.data(Qt.ItemDataRole.UserRole) if current_item else None
    )
    window.shred_list.clear()
    window.shred_estimates.select(window.shred_paths)
    for number, path in enumerate(window.shred_paths, 1):
        item = QListWidgetItem(f"{number}. {Path(path).name or path}\n{path}")
        item.setData(Qt.ItemDataRole.UserRole, path)
        value = window.shred_estimates.results.get(path)
        summary = (
            estimate_text(value)
            if path in window.shred_estimates.results
            else translate("swiftGuard", "Calculating size and time…")
        )
        item.setData(Qt.ItemDataRole.UserRole + 1, summary)
        item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, summary)
        font = window.shred_list.font()
        font.setPixelSize(11)
        font.setBold(False)
        estimate_width = QFontMetrics(font).horizontalAdvance(summary)
        font.setPixelSize(12)
        font.setBold(True)
        rank_width = QFontMetrics(font).horizontalAdvance(f"{number}.")
        item.setSizeHint(
            QSize(100 + rank_width + 7 + 70 + 12 + estimate_width, 62)
        )
        window.shred_list.addItem(item)
    if current_path in window.shred_paths:
        window.shred_list.setCurrentRow(window.shred_paths.index(current_path))
    elif current_row >= 0 and window.shred_paths:
        window.shred_list.setCurrentRow(
            min(current_row, len(window.shred_paths) - 1)
        )
    bar.setValue(position)
    window.shred_empty.setVisible(not window.shred_paths)
    estimates = window.shred_estimates.results
    if not window.shred_paths:
        summary = ""
    elif len(estimates) != len(window.shred_paths):
        summary = translate("swiftGuard", "Calculating size and time…")
    elif any(value is None for value in estimates.values()):
        summary = translate("swiftGuard", "Total size and time unavailable")
    else:
        complete = [value for value in estimates.values() if value is not None]
        total = Estimate(
            sum(value.size for value in complete),
            sum(value.work for value in complete),
            sum(value.files for value in complete),
        )
        summary = translate(
            "swiftGuard", "Total (rough estimate): {estimate}"
        ).format(estimate=estimate_text(total))
        if total.seconds > 120:
            summary += "\n" + translate(
                "swiftGuard",
                "Estimated duration exceeds 120 s; shredding may not finish.",
            )
    window.shred_estimate_summary.setText(summary)
    window.shred_estimate_summary.setToolTip(
        translate(
            "swiftGuard",
            "Rough estimate using 50 MiB/s for overwrite and verification. "
            "Actual duration may differ. Fixed helper safety limits apply. "
            "Reopen this "
            "window to update after files change; even shorter estimates "
            "may exceed the 120-second deadline.",
        )
    )
    window.shred_summary.setText(
        translate("swiftGuard", "{count} selected").format(
            count=len(window.shred_paths)
        )
    )


def save_selection(
    window: SwiftGuardWindow,
    *,
    enabled: bool,
    paths: tuple[str, ...],
    force: bool | None = None,
    completed_response: bool = False,
) -> bool:
    """
    Commit selection before accepting it in the UI.

    :param window: Controller owning encrypted preferences.
    :type window: SwiftGuardWindow
    :param enabled: Future shredding response selection.
    :type enabled: bool
    :param paths: Complete ordered selection.
    :type paths: tuple[str, ...]
    :param force: Optional update to the force-close preference.
    :type force: bool or None
    :param completed_response: Remove helper-confirmed deleted targets.
    :type completed_response: bool
    :return: Whether the change was accepted.
    :rtype: bool
    """

    if window.model.configuration_error:
        refresh_shredding(window)
        return False
    if (
        not completed_response
        and not window.preferences.critical_changes_allowed()
    ):
        logging.getLogger(__name__).warning(
            "Shredding selection edit denied: settings access expired"
        )
        refresh_shredding(window)
        return False
    store = window.model.configuration_store
    selected_force = (
        window.session.preferences.preferences.shred_force
        if force is None
        else force
    )
    if store is not None:
        try:
            store.update(
                preferences=replace(
                    store.preferences,
                    shred_enabled=enabled,
                    shred_paths=paths,
                    shred_force=selected_force,
                )
            )
        except (SettingsTransferError, OSError):
            logging.getLogger(__name__).error(
                "Shredding selection could not be saved"
            )
            refresh_shredding(window)
            window.configuration_failed(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Configuration could not be saved. Restart to verify it.",
                )
            )
            return False
    else:
        window.session.preferences.edit(
            shred_enabled=enabled,
            shred_paths=paths,
            shred_force=selected_force,
        )
    window.shred_enabled = enabled
    if window.shred_paths != paths:
        window.shred_selection_revision += 1
    window.shred_paths = paths
    reveal_notice(window.shred_error, False)
    refresh_shredding(window)
    return True


def remove_completed(window: SwiftGuardWindow, result: ResponseResult) -> None:
    """
    Remove confirmed targets without scanning or dropping new entries.

    :param window: Selection controller and persistence owner.
    :type window: SwiftGuardWindow
    :param result: Incident-bound helper completion evidence.
    :type result: ResponseResult
    :return: None.
    :rtype: None
    """

    if (
        result.component != "shred"
        or result.status not in ("executed", "unknown")
        or (
            result.request.incident.simulation and not result.request.live_test
        )
    ):
        return
    completed = set(result.deleted_paths)
    if result.status == "executed" and not completed:
        completed = set(result.request.shred_paths)
    completed.intersection_update(result.request.shred_paths)
    paths = tuple(path for path in window.shred_paths if path not in completed)
    if paths != window.shred_paths:
        save_selection(
            window,
            enabled=window.shred_enabled,
            paths=paths,
            completed_response=True,
        )


def add_paths(window: SwiftGuardWindow, paths: list[str]) -> None:
    """
    Add explicit picker results without modifying selected files.

    :param window: Controller receiving selected paths.
    :type window: SwiftGuardWindow
    :param paths: Absolute paths from the native picker.
    :type paths: list[str]
    :return: None.
    :rtype: None
    """

    if (
        not paths
        or window.model.configuration_error
        or window.shred_check_revision is not None
        or getattr(window, "_resources_closed", False)
    ):
        return
    if not window.preferences.critical_changes_allowed():
        logging.getLogger(__name__).warning(
            "Shredding picker result denied: settings access expired"
        )
        return
    if not picker_paths_valid(window, paths):
        return
    candidates = tuple(
        path for path in dict.fromkeys(paths) if path not in window.shred_paths
    )
    if not candidates:
        return
    window.shred_check_revision = window.shred_selection_revision
    reveal_notice(window.shred_error, False)
    window.shred_error.setToolTip("")
    window.shred_add_files.setEnabled(False)
    window.shred_add_folder.setEnabled(False)
    bind(
        window.shred_check_note,
        "text",
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Helper is checking deletion permissions (up to 2 minutes). "
            "Confirm any macOS access request.",
        ),
    )
    reveal_notice(window.shred_check_note, True)
    if not window.session.helper.check_paths(window.shred_paths, candidates):
        permissions_received(
            window, window.shred_paths, (), candidates, "unavailable"
        )


def picker_paths_valid(window: SwiftGuardWindow, paths: list[str]) -> bool:
    """
    Reject malformed picker results before contacting the helper.

    :param window: Controller receiving validation errors.
    :type window: SwiftGuardWindow
    :param paths: Candidate paths supplied by the picker.
    :type paths: list[str]
    :return: Whether every path is absolute and contains no NUL.
    :rtype: bool
    """

    if all(Path(path).is_absolute() and "\x00" not in path for path in paths):
        return True
    logging.getLogger(__name__).error("Invalid shredding picker result")
    window.shred_error.setText(
        translate(
            "swiftGuard", "Select files or folders using an absolute path."
        )
    )
    reveal_notice(window.shred_error, True)
    return False


def permissions_received(
    window: SwiftGuardWindow,
    existing: tuple[str, ...],
    accepted: tuple[str, ...],
    rejected: tuple[str, ...],
    reason: str,
) -> None:
    """
    Admit checked additions only if the original selection is unchanged.

    :param window: Controller receiving queued helper evidence.
    :type window: SwiftGuardWindow
    :param existing: Selection captured at request time.
    :type existing: tuple[str, ...]
    :param accepted: Helper-approved additions.
    :type accepted: tuple[str, ...]
    :param rejected: Targets that were not approved.
    :type rejected: tuple[str, ...]
    :param reason: Sanitized rejection category.
    :type reason: str
    :return: None.
    :rtype: None
    """

    revision = window.shred_check_revision
    if revision is None or getattr(window, "_resources_closed", False):
        return
    window.shred_check_revision = None
    reveal_notice(window.shred_check_note, False)
    editable = not window.model.configuration_error
    window.shred_add_files.setEnabled(editable)
    window.shred_add_folder.setEnabled(editable)
    if not editable:
        return
    if (
        revision != window.shred_selection_revision
        or existing != window.shred_paths
    ):
        window.shred_error.setText(
            translate(
                "swiftGuard",
                "Selection changed during the check. Select the new "
                "targets again.",
            )
        )
        reveal_notice(window.shred_error, True)
        return
    if accepted and not save_selection(
        window,
        enabled=window.shred_enabled,
        paths=(*existing, *accepted),
    ):
        return
    if rejected:
        show_permission_rejections(window, rejected, reason)


def show_permission_rejections(
    window: SwiftGuardWindow, rejected: tuple[str, ...], reason: str
) -> None:
    """
    Present helper rejection categories without exposing raw errors.

    :param window: Controller receiving the rejection notice.
    :type window: SwiftGuardWindow
    :param rejected: Targets that were not approved.
    :type rejected: tuple[str, ...]
    :param reason: Sanitized rejection category.
    :type reason: str
    :return: None.
    :rtype: None
    """

    logging.getLogger(__name__).warning(
        f"Shredding additions rejected: count={len(rejected)} "
        f"category={reason}"
    )
    messages = {
        "timeout": QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Targets not added: {count}. The permission check timed out "
            "after 2 minutes. Confirm the macOS access request, then "
            "select the targets again.",
        ),
        "file_busy": QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Targets not added: {count}. A selected file is locked by "
            "another process. Close the file in that app, then click "
            "Add files or Add folder to select it again.",
        ),
        "busy": QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Targets not added: {count}. The helper is busy or the "
            "check was interrupted to give an alarm action priority. "
            "Select the targets again when it has finished.",
        ),
        "size_limit": QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Targets not added: {count}. The combined size of the "
            "selected files and folders exceeds 1 GiB.",
        ),
        "entry_limit": QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Targets not added: {count}. The selection contains more "
            "than 256 files and folders (including nested entries).",
        ),
        "depth_limit": QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Targets not added: {count}. A selected folder is nested "
            "more than 64 levels deep.",
        ),
        "path_limit": QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Targets not added: {count}. You can select at most "
            "32 top-level files or folders.",
        ),
        "capacity": QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Targets not added: {count}. The selection exceeds the "
            "helper's safety limits.",
        ),
        "io_error": QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Targets not added: {count}. The helper could not access "
            "the filesystem. Check that the targets are available, "
            "then select them again.",
        ),
        "unsupported": QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Nothing added: update the installed helper to support "
            "permission checks that give alarm actions priority.",
        ),
        "unavailable": QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Nothing added: the helper could not confirm deletion "
            "permissions. Check the helper connection and try again.",
        ),
    }
    text = messages.get(
        reason,
        QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Targets not added: {count}. The helper rejected the "
            "selection. Check access rights, links and safety limits.",
        ),
    )
    window.shred_error.setText(
        translate("swiftGuard", text).format(count=len(rejected))
    )
    window.shred_error.setToolTip("\n".join(rejected))
    reveal_notice(window.shred_error, True)


def choose_files(window: SwiftGuardWindow) -> None:
    """
    Open a native multiselect file picker.

    :param window: Controller receiving selected files.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    paths, _ = QFileDialog.getOpenFileNames(
        window.boxes["shredding"],
        translate("swiftGuard", "Select files"),
        str(Path.home()),
    )
    add_paths(window, paths)


def choose_folder(window: SwiftGuardWindow) -> None:
    """
    Open a folder picker without enumerating folder contents.

    :param window: Controller receiving the folder.
    :type window: SwiftGuardWindow
    :return: None.
    :rtype: None
    """

    path = QFileDialog.getExistingDirectory(
        window.boxes["shredding"],
        translate("swiftGuard", "Select folder"),
        str(Path.home()),
    )
    add_paths(window, [path] if path else [])


def remove_path(window: SwiftGuardWindow, path: str) -> None:
    """
    Remove one target from configuration, never the filesystem.

    :param window: Controller owning ordered selection.
    :type window: SwiftGuardWindow
    :param path: Exact selected target.
    :type path: str
    :return: None.
    :rtype: None
    """

    save_selection(
        window,
        enabled=window.shred_enabled,
        paths=tuple(target for target in window.shred_paths if target != path),
    )
