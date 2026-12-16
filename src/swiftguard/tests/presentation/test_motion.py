#!/usr/bin/env python3

"""
presentation/test_motion.py: Verify bounded visual feedback transitions.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.1"
__build__ = "2026.42"
__date__ = "2026-12-16"
__status__ = "Development"

# Imports.
import os
import unittest
from typing import ClassVar
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (
    QAbstractAnimation,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QSize,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QImage, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from presentation.components import (
    device_motion,
    label_motion,
    motion,
    notice_motion,
    window_motion,
)
from presentation.components.motion import (
    FadingSnapshot,
    InlineReveal,
    TransitionLabel,
    dismiss_window,
    fade_device_row,
    finish_window_reveal,
    motion_enabled,
    retarget_window_reveal,
    reveal_notice,
    reveal_window,
    transition_label_color,
    window_dismissing,
)
from presentation.components.sensor_icon_motion import sensor_icon_reveal
from presentation.components.status_motion import (
    FADE_MS,
    PAUSE_DRAW_MS,
    PULSE_MS,
    PULSE_REST_MS,
    SHIELD_DRAW_MS,
    HelperIndicator,
    ProtectionIndicator,
)
from presentation.styling.icons import icon_pixmap


class MotionTests(unittest.TestCase):
    """
    Advance visual clocks directly without monitoring or sleeping.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse the isolated Qt application.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """
        Build a small visible host without application services.

        :return: None.
        :rtype: None
        """

        self.host = QWidget()
        self.host.resize(360, 240)
        self.body = QVBoxLayout(self.host)
        self.host.show()
        self.app.processEvents()

    def tearDown(self) -> None:
        """
        Dispose of widgets and any still-running transitions together.

        :return: None.
        :rtype: None
        """

        self.host.close()
        self.host.deleteLater()
        self.app.processEvents()

    def test_sensor_icon_reveal_follows_each_symbol(self) -> None:
        """
        Reveal the original artwork in order without a halo.

        :return: None.
        :rtype: None
        """

        cases = (
            ("wifi", QPointF(12, 17), QPointF(7, 13), QPointF(3, 9)),
            ("usb", QPointF(12, 20), QPointF(5, 13), QPointF(5, 8)),
            ("power", QPointF(14, 2), QPointF(10, 12), QPointF(10, 21)),
            ("bluetooth", QPointF(7, 7), QPointF(17, 16), QPointF(7, 17)),
        )
        for symbol, first, middle, last in cases:
            with self.subTest(symbol=symbol):
                initial = sensor_icon_reveal(symbol, 0.12)
                partial = sensor_icon_reveal(symbol, 0.65)
                complete = sensor_icon_reveal(symbol, 1.0)
                self.assertTrue(initial.contains(first))
                self.assertFalse(initial.contains(last))
                self.assertTrue(partial.contains(middle))
                self.assertTrue(complete.contains(last))

                pixmap = icon_pixmap(symbol, "#247357", 24, 2.0)
                full = QImage(QSize(48, 48), QImage.Format.Format_ARGB32)
                full.setDevicePixelRatio(2.0)
                full.fill(Qt.GlobalColor.transparent)
                masked = QImage(full)
                painter = QPainter(full)
                painter.drawPixmap(0, 0, pixmap)
                painter.end()
                painter = QPainter(masked)
                painter.setClipPath(complete)
                painter.drawPixmap(0, 0, pixmap)
                painter.end()
                self.assertEqual(full, masked)

    def test_status_indicators_follow_state_and_visibility(self) -> None:
        """
        Animate eligible states and preserve urgent updates.

        :return: None.
        :rtype: None
        """

        mark = ProtectionIndicator()
        dot = HelperIndicator()
        self.body.addWidget(mark)
        self.body.addWidget(dot)
        self.app.processEvents()
        mark.set_status("shield", "#398160", pulse=True, animate=True)
        self.assertFalse(mark._drawing)
        self.assertTrue(mark._timer.isActive())
        mark.set_status("pause", "#b17c13", pulse=False, animate=True)
        self.assertTrue(mark._drawing)
        mark.set_status("pause", "#b17c13", pulse=False, animate=True)
        self.assertTrue(mark._drawing)
        mark.set_status("shield", "#398160", pulse=True, animate=True)
        self.assertTrue(mark._drawing)
        mark.set_status("alert", "#c74747", pulse=False, animate=False)
        self.assertFalse(mark._drawing)
        self.assertFalse(mark._timer.isActive())
        dot.set_status("#398160", pulse=True)
        self.assertTrue(dot._timer.isActive())
        dot.set_status("#c74747", pulse=False)
        self.assertFalse(dot._timer.isActive())
        dot.set_status("#398160", pulse=True)
        self.host.hide()
        self.app.processEvents()
        self.assertFalse(dot._timer.isActive())
        self.host.show()
        self.app.processEvents()
        self.assertTrue(dot._timer.isActive())

    def test_status_indicators_respect_reduced_motion(self) -> None:
        """
        Show complete static icons when optional motion is disabled.

        :return: None.
        :rtype: None
        """

        mark = ProtectionIndicator()
        dot = HelperIndicator()
        self.body.addWidget(mark)
        self.body.addWidget(dot)
        self.app.processEvents()
        with patch(
            "presentation.components.status_motion.motion_enabled",
            return_value=False,
        ):
            mark.set_status("shield", "#398160", pulse=True, animate=True)
            mark.set_status("pause", "#b17c13", pulse=False, animate=True)
            dot.set_status("#398160", pulse=True)
            self.assertFalse(mark._drawing)
            self.assertFalse(mark._timer.isActive())
            self.assertFalse(dot._timer.isActive())
            self.assertFalse(mark.grab().isNull())
            self.assertFalse(dot.grab().isNull())

    def test_protection_fade_precedes_drawing_without_overlap(self) -> None:
        """
        Fade the old icon fully before drawing the faster pause symbol.

        :return: None.
        :rtype: None
        """

        mark = ProtectionIndicator()
        self.body.addWidget(mark)
        self.app.processEvents()
        mark.set_status("shield", "#398160", pulse=True, animate=True)
        mark.set_status("pause", "#b17c13", pulse=False, animate=True)
        clock = Mock()
        clock.elapsed.return_value = 0
        with patch.object(mark, "_draw_clock", clock):
            full = mark._icon_snapshot().toImage()
            clock.elapsed.return_value = FADE_MS // 2
            faded = mark._icon_snapshot().toImage()
            full_alpha = sum(
                full.pixelColor(x, y).alpha()
                for x in range(full.width())
                for y in range(full.height())
            )
            faded_alpha = sum(
                faded.pixelColor(x, y).alpha()
                for x in range(faded.width())
                for y in range(faded.height())
            )
            self.assertGreater(faded_alpha, full_alpha * 0.45)
            self.assertLess(faded_alpha, full_alpha * 0.55)
            clock.elapsed.return_value = FADE_MS
            blank = mark._icon_snapshot().toImage()
            self.assertTrue(
                all(
                    blank.pixelColor(x, y).alpha() == 0
                    for x in range(blank.width())
                    for y in range(blank.height())
                )
            )
            clock.elapsed.return_value = FADE_MS + PAUSE_DRAW_MS
            mark._tick()
            self.assertFalse(mark._drawing)
            self.assertIsNone(mark._outgoing)
            self.assertFalse(mark._timer.isActive())
        self.assertLess(PAUSE_DRAW_MS, SHIELD_DRAW_MS)
        mark.set_status("shield", "#398160", pulse=True, animate=True)
        with patch.object(mark, "_draw_clock", clock):
            clock.elapsed.return_value = FADE_MS + SHIELD_DRAW_MS - 1
            mark._tick()
            self.assertTrue(mark._drawing)
            clock.elapsed.return_value += 1
            mark._tick()
            self.assertFalse(mark._drawing)
            self.assertTrue(mark._timer.isActive())

    def test_shield_pulse_uses_only_outline_and_has_a_rest(self) -> None:
        """
        Expand the shield contour without a checkmark or circular ring.

        :return: None.
        :rtype: None
        """

        from presentation.components.status_motion import _paths

        mark = ProtectionIndicator()
        painter = Mock()
        clock = Mock()
        with patch.object(mark, "_clock", clock):
            clock.elapsed.return_value = PULSE_MS // 2
            mark._paint_pulse(painter)
            painter.drawPath.assert_called_once_with(_paths("shield")[0])
            self.assertEqual(
                painter.scale.call_args_list[0].args, (1.27, 1.27)
            )
            painter.drawEllipse.assert_not_called()
            for elapsed in (
                PULSE_MS,
                PULSE_MS + PULSE_REST_MS // 2,
                PULSE_MS + PULSE_REST_MS - 1,
            ):
                painter.reset_mock()
                clock.elapsed.return_value = elapsed
                mark._paint_pulse(painter)
                painter.drawPath.assert_not_called()
            clock.elapsed.return_value = PULSE_MS + PULSE_REST_MS
            mark._paint_pulse(painter)
            painter.drawPath.assert_called_once()

    def test_shield_wave_is_visible_outside_icon_without_clipping(
        self,
    ) -> None:
        """
        Render a visible outgoing contour with room on every edge.

        :return: None.
        :rtype: None
        """

        mark = ProtectionIndicator()
        mark.set_status("shield", "#28678f", pulse=True, animate=False)
        clock = Mock()
        icon = mark._icon_snapshot().toImage()
        for elapsed in (PULSE_MS // 2, PULSE_MS * 9 // 10):
            with self.subTest(elapsed=elapsed):
                clock.elapsed.return_value = elapsed
                pixmap = QPixmap(mark.size())
                pixmap.fill(QColor(0, 0, 0, 0))
                painter = QPainter(pixmap)
                with patch.object(mark, "_clock", clock):
                    mark._paint_pulse(painter)
                painter.end()
                wave = pixmap.toImage()
                outside = [
                    wave.pixelColor(x, y).alpha()
                    for x in range(wave.width())
                    for y in range(wave.height())
                    if icon.pixelColor(x, y).alpha() == 0
                ]
                self.assertGreater(sum(alpha > 0 for alpha in outside), 40)
                if elapsed == PULSE_MS // 2:
                    self.assertGreater(
                        sum(alpha >= 40 for alpha in outside), 40
                    )
                for x in range(wave.width()):
                    self.assertEqual(wave.pixelColor(x, 0).alpha(), 0)
                    self.assertEqual(
                        wave.pixelColor(x, wave.height() - 1).alpha(), 0
                    )
                for y in range(wave.height()):
                    self.assertEqual(wave.pixelColor(0, y).alpha(), 0)
                    self.assertEqual(
                        wave.pixelColor(wave.width() - 1, y).alpha(), 0
                    )

    def test_motion_exports_are_legacy_aliases_to_focused_modules(
        self,
    ) -> None:
        """
        Preserve identity; patch each implementation's lookup location.

        :return: None.
        :rtype: None
        """

        self.assertIs(
            motion.increased_contrast_enabled,
            window_motion.increased_contrast_enabled,
        )
        self.assertIs(motion.motion_enabled, window_motion.motion_enabled)
        self.assertIs(
            motion.finish_window_reveal, window_motion.finish_window_reveal
        )
        self.assertIs(motion.reveal_window, window_motion.reveal_window)
        self.assertIs(motion.dismiss_window, window_motion.dismiss_window)
        self.assertIs(motion.fade_device_row, device_motion.fade_device_row)
        self.assertIs(motion.FadingSnapshot, label_motion.FadingSnapshot)
        self.assertIs(motion.clear_snapshot, label_motion.clear_snapshot)
        self.assertIs(motion._set_label_color, label_motion._set_label_color)
        self.assertIs(
            motion.transition_label_color, label_motion.transition_label_color
        )
        self.assertIs(motion.TransitionLabel, label_motion.TransitionLabel)
        self.assertIs(motion.InlineReveal, notice_motion.InlineReveal)
        self.assertIs(motion.reveal_notice, notice_motion.reveal_notice)
        self.assertEqual(
            FadingSnapshot.__module__, "presentation.components.motion"
        )
        self.assertEqual(
            TransitionLabel.__module__, "presentation.components.motion"
        )
        self.assertEqual(
            InlineReveal.__module__, "presentation.components.motion"
        )

    def test_text_semantics_update_before_fade_and_skip_repeat(self) -> None:
        """
        Publish the new text immediately and fade only old decoration.

        :return: None.
        :rtype: None
        """

        label = TransitionLabel("Checking")
        self.body.addWidget(label)
        self.app.processEvents()
        label.setText("Ready")
        self.assertEqual(label.text(), "Ready")
        snapshot = label.findChild(FadingSnapshot)
        assert snapshot is not None
        snapshot.animation.setCurrentTime(80)
        self.assertGreater(snapshot.graphicsEffect().opacity(), 0)
        self.assertLess(snapshot.graphicsEffect().opacity(), 1)
        label.setText("Ready")
        self.assertEqual(snapshot.animation.currentTime(), 80)
        label.setProperty("motionImmediate", True)
        label.setText("Alarm")
        self.assertEqual(label.text(), "Alarm")
        self.assertFalse(snapshot.isVisible())
        self.assertEqual(
            snapshot.animation.state(), QAbstractAnimation.State.Stopped
        )

    def test_window_reveal_midpoint_retirement_and_reopening(self) -> None:
        """
        Fade only opacity while retaining geometry and interactivity.

        :return: None.
        :rtype: None
        """

        geometry = self.host.geometry()
        with patch(
            "presentation.components.window_motion.QApplication.platformName",
            return_value="xcb",
        ):
            reveal_window(self.host)
            animation = self.host.findChild(QPropertyAnimation, "windowReveal")
            assert animation is not None
            animation.setCurrentTime(75)
            self.assertGreater(self.host.windowOpacity(), 0)
            self.assertLess(self.host.windowOpacity(), 1)
            self.assertEqual(self.host.geometry(), geometry)
            self.assertTrue(self.host.isEnabled())
            finish_window_reveal(self.host)
            self.assertEqual(self.host.windowOpacity(), 1)
            self.assertEqual(
                animation.state(), QAbstractAnimation.State.Stopped
            )
            reveal_window(self.host)
            self.assertIs(
                self.host.findChild(QPropertyAnimation, "windowReveal"),
                animation,
            )
            animation.setCurrentTime(window_motion.REVEAL_MS)
            self.assertEqual(self.host.windowOpacity(), 1)

    def test_window_reveal_respects_urgency_and_reduced_motion(self) -> None:
        """
        Cancel active reveals instead of delaying urgent content.

        :return: None.
        :rtype: None
        """

        with patch(
            "presentation.components.window_motion.QApplication.platformName",
            return_value="xcb",
        ):
            reveal_window(self.host)
            animation = self.host.findChild(QPropertyAnimation, "windowReveal")
            assert animation is not None
            reveal_window(self.host, immediate=True)
            self.assertEqual(self.host.windowOpacity(), 1)
            self.assertEqual(
                animation.state(), QAbstractAnimation.State.Stopped
            )
            with patch(
                "presentation.components.window_motion.motion_enabled",
                return_value=False,
            ):
                reveal_window(self.host)
            self.assertEqual(
                animation.state(), QAbstractAnimation.State.Stopped
            )
            self.assertEqual(self.host.windowOpacity(), 1)

    def test_window_slide_glides_down_and_retargets(self) -> None:
        """
        Slide panels into place and follow layout moves mid-flight.

        :return: None.
        :rtype: None
        """

        origin = self.host.pos()
        with patch(
            "presentation.components.window_motion.QApplication.platformName",
            return_value="xcb",
        ):
            reveal_window(self.host, slide=True)
            glide = self.host.findChild(QPropertyAnimation, "windowSlide")
            assert glide is not None
            glide.setCurrentTime(0)
            self.assertEqual(
                self.host.pos(), origin - QPoint(0, window_motion.SLIDE_PX)
            )
            target = origin + QPoint(40, 20)
            self.assertTrue(retarget_window_reveal(self.host, target))
            self.assertEqual(glide.endValue(), target)
            finish_window_reveal(self.host)
            self.assertEqual(self.host.pos(), target)
            self.assertEqual(self.host.windowOpacity(), 1)
            self.assertEqual(glide.state(), QAbstractAnimation.State.Stopped)
            self.assertFalse(retarget_window_reveal(self.host, origin))

    def test_window_dismissal_fades_hides_and_cancels(self) -> None:
        """
        Fade panels out before hiding, restoring their resting place.

        :return: None.
        :rtype: None
        """

        origin = self.host.pos()
        with patch(
            "presentation.components.window_motion.QApplication.platformName",
            return_value="xcb",
        ):
            dismiss_window(self.host)
            self.assertTrue(window_dismissing(self.host))
            self.assertTrue(self.host.isVisible())
            fade = self.host.findChild(QPropertyAnimation, "windowReveal")
            assert fade is not None
            fade.setCurrentTime(75)
            self.assertLess(self.host.windowOpacity(), 1)
            fade.setCurrentTime(window_motion.DISMISS_MS)
            self.assertFalse(self.host.isVisible())
            self.assertFalse(window_dismissing(self.host))
            self.assertEqual(self.host.pos(), origin)
            self.assertEqual(self.host.windowOpacity(), 1)
            self.host.show()
            dismiss_window(self.host, immediate=True)
            self.assertFalse(self.host.isVisible())
            self.host.show()
            with patch(
                "presentation.components.window_motion.motion_enabled",
                return_value=False,
            ):
                dismiss_window(self.host)
            self.assertFalse(self.host.isVisible())
            self.assertFalse(window_dismissing(self.host))

    def test_hidden_and_reduced_motion_text_updates_are_immediate(
        self,
    ) -> None:
        """
        Avoid snapshots when motion cannot or must not be shown.

        :return: None.
        :rtype: None
        """

        label = TransitionLabel("Unchecked", self.host)
        label.setText("Checking")
        self.assertIsNone(label.findChild(FadingSnapshot))
        label.show()
        with patch(
            "presentation.components.label_motion.motion_enabled",
            return_value=False,
        ):
            label.setText("Ready")
        self.assertEqual(label.text(), "Ready")
        self.assertIsNone(label.findChild(FadingSnapshot))

    def test_direct_text_and_color_transition_never_overlap_glyphs(
        self,
    ) -> None:
        """
        Change wording directly and retarget only the visible color.

        :return: None.
        :rtype: None
        """

        label = TransitionLabel("Protection active")
        label.setProperty("motionTextFade", False)
        self.body.addWidget(label)
        self.app.processEvents()
        transition_label_color(label, "#204060")
        label.setText("Protection paused")
        transition_label_color(label, "#a06020")
        animation = label.findChild(QVariantAnimation, "feedbackColor")
        assert animation is not None
        self.assertEqual(label.text(), "Protection paused")
        self.assertIsNone(label.findChild(FadingSnapshot))
        animation.setCurrentTime(90)
        midpoint = label.palette().color(QPalette.ColorRole.WindowText)
        self.assertNotEqual(midpoint, QColor("#204060"))
        self.assertNotEqual(midpoint, QColor("#a06020"))
        transition_label_color(label, "#a06020")
        self.assertEqual(animation.currentTime(), 90)
        transition_label_color(label, "#204060")
        self.assertEqual(animation.startValue(), midpoint)
        self.assertEqual(
            label.palette().color(QPalette.ColorRole.WindowText), midpoint
        )
        animation.setCurrentTime(180)
        self.assertEqual(
            label.palette().color(QPalette.ColorRole.WindowText),
            QColor("#204060"),
        )
        label.setStyleSheet("color: #010203;")
        transition_label_color(label, "#204060")
        self.assertEqual(
            label.palette().color(QPalette.ColorRole.WindowText),
            QColor("#204060"),
        )

    def test_urgent_hidden_and_reduced_motion_color_updates_are_direct(
        self,
    ) -> None:
        """
        Cancel color motion for urgent or motionless states.

        :return: None.
        :rtype: None
        """

        label = QLabel("Status")
        self.body.addWidget(label)
        self.app.processEvents()
        transition_label_color(label, "#204060")
        transition_label_color(label, "#a06020")
        animation = label.findChild(QVariantAnimation, "feedbackColor")
        assert animation is not None
        animation.setCurrentTime(90)
        transition_label_color(label, "#ad3d3d", immediate=True)
        self.assertEqual(animation.state(), QAbstractAnimation.State.Stopped)
        self.assertEqual(
            label.palette().color(QPalette.ColorRole.WindowText),
            QColor("#ad3d3d"),
        )
        label.hide()
        transition_label_color(label, "#204060")
        self.assertEqual(animation.state(), QAbstractAnimation.State.Stopped)
        label.show()
        with patch(
            "presentation.components.label_motion.motion_enabled",
            return_value=False,
        ):
            transition_label_color(label, "#a06020")
        self.assertEqual(animation.state(), QAbstractAnimation.State.Stopped)
        self.assertEqual(
            label.palette().color(QPalette.ColorRole.WindowText),
            QColor("#a06020"),
        )

    def test_notice_height_midpoint_reversal_and_completion(self) -> None:
        """
        Animate actual occupied space, including interrupted collapse.

        :return: None.
        :rtype: None
        """

        label = QLabel("Sensor unavailable\nFetching data")
        label.setWordWrap(True)
        panel = InlineReveal(label, self.body)
        self.body.addStretch()
        self.app.processEvents()
        reveal_notice(label, True)
        self.assertFalse(label.isHidden())
        target = panel.animation.endValue()
        panel.animation.setCurrentTime(80)
        self.app.processEvents()
        self.assertGreater(panel.height(), 0)
        self.assertLess(panel.height(), target)
        reveal_notice(label, True)
        self.assertEqual(panel.animation.currentTime(), 80)
        reveal_notice(label, False)
        self.assertTrue(label.isHidden())
        panel.animation.setCurrentTime(80)
        self.app.processEvents()
        shrinking = panel.height()
        self.assertGreater(shrinking, 0)
        reveal_notice(label, True)
        self.assertEqual(panel.animation.startValue(), shrinking)
        panel.animation.setCurrentTime(160)
        self.app.processEvents()
        self.assertTrue(panel.isVisible())
        self.assertEqual(panel.maximumHeight(), 16777215)
        reveal_notice(label, False)
        panel.animation.setCurrentTime(160)
        self.app.processEvents()
        self.assertTrue(panel.isHidden())

    def test_notice_reduced_motion_and_hidden_parent_settle_at_once(
        self,
    ) -> None:
        """
        Do not retain hidden or accessibility-disabled animations.

        :return: None.
        :rtype: None
        """

        label = QLabel("An actionable failure")
        panel = InlineReveal(label, self.body)
        self.host.hide()
        reveal_notice(label, True)
        self.assertFalse(panel.isHidden())
        self.assertEqual(
            panel.animation.state(), QAbstractAnimation.State.Stopped
        )
        self.host.show()
        with patch(
            "presentation.components.notice_motion.motion_enabled",
            return_value=False,
        ):
            reveal_notice(label, False)
        self.assertTrue(panel.isHidden())
        self.assertTrue(label.isHidden())

    def test_notice_retargets_changed_text_and_reduce_motion(self) -> None:
        """
        Follow changed content and stop an active accessibility-disabled
        reveal.

        :return: None.
        :rtype: None
        """

        label = QLabel("One line")
        label.setWordWrap(True)
        panel = InlineReveal(label, self.body)
        self.body.addStretch()
        self.app.processEvents()
        reveal_notice(label, True)
        panel.animation.setCurrentTime(80)
        self.app.processEvents()
        midpoint = panel.height()
        original_target = panel.animation.endValue()
        label.setText("One line\nAnother line\nAn actionable failure")
        reveal_notice(label, True)
        self.assertEqual(panel.animation.startValue(), midpoint)
        self.assertGreater(panel.animation.endValue(), original_target)
        with patch(
            "presentation.components.notice_motion.motion_enabled",
            return_value=False,
        ):
            reveal_notice(label, True)
        self.app.processEvents()
        self.assertEqual(
            panel.animation.state(), QAbstractAnimation.State.Stopped
        )
        self.assertEqual(panel.height(), panel.target_height())

    def test_device_fade_keeps_live_row_and_retires_effect(self) -> None:
        """
        Preserve interactive widgets while fading their presentation.

        :return: None.
        :rtype: None
        """

        row = QLabel("Connected")
        self.body.addWidget(row)
        self.app.processEvents()
        fade_device_row(row)
        animation = row.findChild(QPropertyAnimation, "deviceConnectionFade")
        assert animation is not None
        animation.setCurrentTime(80)
        self.assertTrue(row.isEnabled())
        self.assertGreater(row.graphicsEffect().opacity(), 0.35)
        self.assertLess(row.graphicsEffect().opacity(), 1)
        animation.setCurrentTime(160)
        self.assertIsNone(row.graphicsEffect())
        with patch(
            "presentation.components.device_motion.motion_enabled",
            return_value=False,
        ):
            fade_device_row(row)
        self.assertIsNone(row.graphicsEffect())

    @unittest.skipUnless(os.sys.platform == "darwin", "macOS accessibility")
    def test_native_reduce_motion_is_authoritative(self) -> None:
        """
        Read the native preference rather than inventing an app setting.

        :return: None.
        :rtype: None
        """

        with (
            patch(
                "presentation.components.window_motion.QApplication.platformName",
                return_value="cocoa",
            ),
            patch("AppKit.NSWorkspace") as workspace,
        ):
            native = workspace.sharedWorkspace.return_value
            preference = native.accessibilityDisplayShouldReduceMotion
            preference.return_value = True
            self.assertFalse(motion_enabled())
            preference.return_value = False
            self.assertTrue(motion_enabled())
