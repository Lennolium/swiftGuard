#!/usr/bin/env python3

"""
components/motion.py: Bounded motion for live feedback.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
import sys

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QPropertyAnimation,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPalette, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from presentation.styling.styles import style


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


class FadingSnapshot(QLabel):
    """
    Fade a decorative snapshot over immediately updated live content.
    """

    def __init__(self, parent: QWidget, image: QPixmap) -> None:
        """
        Start a short transition owned by the destination widget.

        :param parent: Widget owning the decorative snapshot.
        :type parent: QWidget
        :param image: Already captured outgoing appearance.
        :type image: QPixmap
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.setObjectName("feedbackSnapshot")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setPixmap(image)
        self.resize(image.deviceIndependentSize().toSize())
        effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(effect)
        self.animation = QPropertyAnimation(effect, b"opacity", self)
        self.animation.setDuration(160)
        self.animation.setStartValue(1.0)
        self.animation.setEndValue(0.0)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.finished.connect(self.finish)
        self.show()
        self.raise_()
        self.animation.start()

    def finish(self) -> None:
        """
        Retire decoration without changing live content or model state.

        :return: None.
        :rtype: None
        """

        self.animation.stop()
        self.hide()
        self.deleteLater()


def clear_snapshot(widget: QWidget) -> None:
    """
    Remove obsolete decoration before urgent or superseding feedback.

    :param widget: Owner of any outgoing snapshot.
    :type widget: QWidget
    :return: None.
    :rtype: None
    """

    for snapshot in widget.findChildren(
        FadingSnapshot, options=Qt.FindChildOption.FindDirectChildrenOnly
    ):
        snapshot.finish()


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


def _set_label_color(label: QLabel, color: QColor) -> None:
    """
    Apply a text color without changing shared font metadata.

    :param label: Feedback label receiving a new stylesheet color.
    :type label: QLabel
    :param color: Current rendered color.
    :type color: QColor
    :return: None.
    :rtype: None
    """

    label.setStyleSheet(
        style(
            "label",
            size=label.property("pointSize") or 13,
            weight=600 if label.property("boldText") else 400,
            color=color.name(),
        )
    )


def transition_label_color(
    label: QLabel, color: str, *, immediate: bool = False
) -> None:
    """
    Ease only the text color without blending old and new glyphs.

    :param label: Status label with shared font metadata.
    :type label: QLabel
    :param color: Authoritative target color.
    :type color: str
    :param immediate: Bypass optional motion for urgent feedback.
    :type immediate: bool
    :return: None.
    :rtype: None
    """

    animation = label.findChild(QVariantAnimation, "feedbackColor")
    initial = animation is None
    if animation is None:
        animation = QVariantAnimation(label)
        animation.setObjectName("feedbackColor")
        animation.setDuration(180)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(
            lambda value: _set_label_color(label, value)
        )
    target = QColor(color)
    if initial or immediate or not label.isVisible() or not motion_enabled():
        animation.stop()
        animation.setStartValue(target)
        animation.setEndValue(target)
        _set_label_color(label, target)
        return
    if animation.endValue() == target:
        _set_label_color(label, QColor(animation.currentValue()))
        return
    current = label.palette().color(QPalette.ColorRole.WindowText)
    animation.stop()
    animation.setStartValue(current)
    animation.setEndValue(target)
    animation.start()


class TransitionLabel(QLabel):
    """
    Crossfade visible text while updating accessibility immediately.
    """

    def paintEvent(self, event: QPaintEvent, /) -> None:
        """
        Elide compact lines while retaining complete semantic text.

        :param event: Qt paint request.
        :type event: QPaintEvent
        :return: None.
        :rtype: None
        """

        if not self.property("elide"):
            super().paintEvent(event)
            return
        area = self.contentsRect().adjusted(
            self.margin(), self.margin(), -self.margin(), -self.margin()
        )
        text = "\n".join(
            self.fontMetrics().elidedText(
                line, Qt.TextElideMode.ElideRight, area.width()
            )
            for line in self.text().split("\n")
        )
        with QPainter(self) as painter:
            self.style().drawItemText(
                painter,
                area,
                int(self.alignment()),
                self.palette(),
                self.isEnabled(),
                text,
                QPalette.ColorRole.WindowText,
            )

    def setText(self, text: str, /) -> None:
        """
        Replace text once; bypass fades for urgent or hidden labels.

        :param text: New authoritative presentation text.
        :type text: str
        :return: None.
        :rtype: None
        """

        if self.text() == text:
            if self.property("motionImmediate"):
                clear_snapshot(self)
            return
        clear_snapshot(self)
        animate = (
            self.isVisible()
            and bool(self.text())
            and bool(text)
            and self.property("motionTextFade") is not False
            and not self.property("motionImmediate")
            and motion_enabled()
        )
        image = self.grab() if animate else None
        super().setText(text)
        if image is not None:
            FadingSnapshot(self, image)


class InlineReveal(QWidget):
    """
    Animate notice space without delaying label visibility or semantics.
    """

    def __init__(self, label: QLabel, layout: QVBoxLayout) -> None:
        """
        Add a retained notice wrapper to its existing page layout.

        :param label: Inline feedback label owned by the page.
        :type label: QLabel
        :param layout: Destination vertical layout.
        :type layout: QVBoxLayout
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.label = label
        self.expanded = False
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(160)
        self.animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.animation.valueChanged.connect(
            lambda value: self.setFixedHeight(round(value))
        )
        self.animation.finished.connect(self.settle)
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(label)
        layout.addWidget(self)
        label.hide()
        self.hide()

    def set_expanded(self, visible: bool) -> None:
        """
        Expand or collapse only after the actual notice state changes.

        :param visible: Whether the live notice is relevant.
        :type visible: bool
        :return: None.
        :rtype: None
        """

        parent = self.parentWidget()
        animate = (
            parent is not None and parent.isVisible() and motion_enabled()
        )
        if not self._needs_transition(visible, animate):
            return
        clear_snapshot(self)
        image = self.label.grab() if animate and not visible else None
        old_height = self.height() if self.isVisible() else 0
        self.expanded = visible
        self.animation.stop()
        self.label.setVisible(visible)
        if not animate:
            self.settle()
            return
        self._animate_height(parent, visible, old_height, image)

    def _animate_height(
        self,
        parent: QWidget | None,
        visible: bool,
        old_height: int,
        image: QPixmap | None,
    ) -> None:
        """
        Animate from the old height after the live label has changed.

        :param parent: Original layout owner.
        :param visible: Requested expanded state.
        :param old_height: Height before changing the label.
        :param image: Snapshot to fade during collapse, if present.
        :return: None.
        :rtype: None
        """

        self.show()
        parent_layout = parent.layout() if parent is not None else None
        if parent_layout is not None:
            parent_layout.activate()
        target = self.target_height() if visible else 0
        if image is not None:
            FadingSnapshot(self, image)
        self.setFixedHeight(old_height)
        self.animation.setStartValue(old_height)
        self.animation.setEndValue(max(0, target))
        self.animation.start()

    def _needs_transition(self, visible: bool, animate: bool) -> bool:
        """
        Settle a repeated static request or retarget an expanding one.

        :param visible: Requested expanded state.
        :param animate: Whether this notice may animate now.
        :return: Whether to start a new transition.
        :rtype: bool
        """

        if self.expanded != visible:
            return True
        if not animate:
            self.animation.stop()
            self.settle()
            return False
        return (
            visible
            and self.animation.state() == QAbstractAnimation.State.Running
            and self.animation.endValue() != self.target_height()
        )

    def target_height(self) -> int:
        """
        Measure the current text at the notice's actual layout width.

        :return: Natural expanded height in logical pixels.
        :rtype: int
        """

        return (
            self.label.heightForWidth(max(1, self.width()))
            if self.label.hasHeightForWidth()
            else self.label.sizeHint().height()
        )

    def settle(self) -> None:
        """
        Release temporary constraints or remove collapsed space.

        :return: None.
        :rtype: None
        """

        clear_snapshot(self)
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        self.setVisible(self.expanded)


def reveal_notice(label: QLabel, visible: bool) -> None:
    """
    Publish inline visibility through its optional animated wrapper.

    :param label: Live notice whose semantics change immediately.
    :type label: QLabel
    :param visible: Whether the notice is relevant.
    :type visible: bool
    :return: None.
    :rtype: None
    """

    parent = label.parentWidget()
    if isinstance(parent, InlineReveal):
        parent.set_expanded(visible)
    else:
        label.setVisible(visible)
