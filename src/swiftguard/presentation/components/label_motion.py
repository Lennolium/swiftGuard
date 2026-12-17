#!/usr/bin/env python3

"""
components/label_motion.py: Text and color transitions for accessible
feedback labels.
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
from PySide6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPalette, QPixmap
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QWidget

from presentation.components.window_motion import motion_enabled
from presentation.styling.styles import style


class FadingSnapshot(QLabel):
    """
    Fade a decorative snapshot over immediately updated live content.
    """

    def __init__(
        self,
        parent: QWidget,
        image: QPixmap,
    ) -> None:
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


def _set_label_color(
    label: QLabel,
    color: QColor,
) -> None:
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
    label: QLabel,
    color: str,
    *,
    immediate: bool = False,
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

    def paintEvent(
        self,
        event: QPaintEvent,
        /,
    ) -> None:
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

    def setText(
        self,
        text: str,
        /,
    ) -> None:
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


FadingSnapshot.__module__ = "presentation.components.motion"
TransitionLabel.__module__ = "presentation.components.motion"
