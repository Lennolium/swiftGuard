#!/usr/bin/env python3

"""
components/notice_motion.py: Height transitions for inline
notices.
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
from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QVariantAnimation
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from presentation.components.label_motion import FadingSnapshot, clear_snapshot
from presentation.components.window_motion import motion_enabled


def reveal_notice(
    label: QLabel,
    visible: bool,
) -> None:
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


class InlineReveal(QWidget):
    """
    Animate notice space without delaying label visibility or semantics.
    """

    def __init__(
        self,
        label: QLabel,
        layout: QVBoxLayout,
    ) -> None:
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

    def set_expanded(
        self,
        visible: bool,
    ) -> None:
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

    def _needs_transition(
        self,
        visible: bool,
        animate: bool,
    ) -> bool:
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


InlineReveal.__module__ = "presentation.components.motion"
