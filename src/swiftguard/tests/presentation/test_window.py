#!/usr/bin/env python3

"""
presentation/test_window.py: Verify UI behavior, rendering and
localization.

Exercise the swiftGuard interface, its interactive behavior, theme
rendering, and translated UI content.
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
import ast
import hashlib
import os
import plistlib
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from tests import PROJECT_ROOT

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import (
    QByteArray,
    QCoreApplication,
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QAccessible,
    QColor,
    QEnterEvent,
    QFocusEvent,
    QHelpEvent,
    QImage,
    QMouseEvent,
    QPainter,
    QPalette,
    QTextDocument,
    QWheelEvent,
)
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QLabel,
    QListView,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStyle,
    QStyleOptionViewItem,
    QSystemTrayIcon,
)
from shiboken6 import isValid

from core.platform.helper import HelperService
from core.protection.model import Device, ProtectionModel, Rule
from core.protection.usb_inventory import usb_devices
from core.storage.event_store import EventStore
from presentation.components.controls import (
    DesignComboBox,
    FeedbackButton,
    event_tone,
)
from presentation.i18n import LanguageManager, retranslate_widget, translate
from presentation.pages.devices import device_representatives
from presentation.styling.icons import icon, icon_pixmap
from presentation.styling.styles import STYLES, style, stylesheet, template
from resources import read_text
from tests.support.timing import advance_countdown
from ui import (
    BRANDING,
    THEMES,
    QuitDialog,
    SwiftGuardWindow,
    banner_pixmap,
    capture_cluster,
    clamp_rect,
    interface_text,
    tray_template,
)


def assert_parameter_layout(
    case: unittest.TestCase,
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    location: str,
) -> None:
    """
    Require a separate line for each of multiple parameters.

    :param case: Test case used to report the violation.
    :type case: unittest.TestCase
    :param node: Function definition to inspect.
    :type node: ast.FunctionDef | ast.AsyncFunctionDef
    :param location: File and definition for diagnostics.
    :type location: str
    :return: None.
    :rtype: None
    """

    arguments = [
        *node.args.posonlyargs,
        *node.args.args,
        *node.args.kwonlyargs,
        *[arg for arg in (node.args.vararg, node.args.kwarg) if arg],
    ]
    if len(arguments) > 1:
        lines = [argument.lineno for argument in arguments]
        case.assertGreater(min(lines), node.lineno, location)
        case.assertEqual(len(lines), len(set(lines)), location)


class ParameterLayoutTests(unittest.TestCase):
    """
    Verify the maintained Python signature convention.
    """

    def test_multiple_parameters_require_separate_lines(self) -> None:
        """
        Include receivers, positional-only and variadic parameters.

        :return: None.
        :rtype: None
        """

        valid = (
            "def f(self): pass",
            "def f(\n self,\n x,\n /,\n *args,\n y,\n **kwargs,\n): pass",
        )
        invalid = (
            "def f(self, x): pass",
            "def f(self,\n x,\n): pass",
            "def f(\n self, x,\n): pass",
            "async def f(\n x, /, y,\n): pass",
        )
        for source in valid:
            with self.subTest(source=source):
                node = ast.parse(source).body[0]
                assert isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef)
                )
                assert_parameter_layout(self, node, source)
        for source in invalid:
            with (
                self.subTest(source=source),
                self.assertRaises(AssertionError),
            ):
                node = ast.parse(source).body[0]
                assert isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef)
                )
                assert_parameter_layout(self, node, source)


def approve_picker_paths(
    helper: HelperService,
    existing: tuple[str, ...],
    candidates: tuple[str, ...],
) -> bool:
    """
    Deliver explicit inert approval for selection presentation tests.

    :param helper: Fixture service, without transport.
    :type helper: HelperService
    :param existing: Original ordered selection.
    :type existing: tuple[str, ...]
    :param candidates: Synthetic picker paths.
    :type candidates: tuple[str, ...]
    :return: Successful fixture submission.
    :rtype: bool
    """

    helper.permissions_result.emit(existing, candidates, (), "")
    return True


class SwiftGuardWindowTests(unittest.TestCase):
    """
    Verify the swiftGuard interface and its interactive states.
    """

    app: ClassVar[QApplication]
    controller: SwiftGuardWindow

    def test_device_diagnostics_omit_search_and_device_names(self) -> None:
        """
        Record filter state without logging search or device text.

        :return: None.
        :rtype: None
        """

        window = self.controller
        window.model.devices = {
            "private-device": Device("private-device", "USB", "", True)
        }
        with self.assertLogs("presentation.pages.devices", "INFO") as logs:
            window.device_search.setText("private-search")
        output = "\n".join(logs.output)
        self.assertIn("usb_total=1 usb_connected=1", output)
        self.assertIn("visible_connected=0", output)
        self.assertIn("search_active=True", output)
        self.assertNotIn("private", output)

    def test_device_row_selection_does_not_edit_preferences(self) -> None:
        """
        Persist restored rows during refresh, never during calculation.

        :return: None.
        :rtype: None
        """

        window = self.controller
        window.model.devices = {"fixture": Device("fixture", "USB", "", True)}
        writer = window.session.preferences
        writer.edit(forgotten_device_rows=("fixture", "still-forgotten"))
        with patch.object(writer, "edit", wraps=writer.edit) as edit:
            self.assertEqual(set(device_representatives(window)), {"fixture"})
            edit.assert_not_called()
            self.assertEqual(
                writer.preferences.forgotten_device_rows,
                ("fixture", "still-forgotten"),
            )
            window.refresh_devices()
            edit.assert_called_once_with(
                forgotten_device_rows=("still-forgotten",)
            )

    @classmethod
    def setUpClass(cls) -> None:
        """
        Create the shared offscreen Qt application for the test class.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        cls.app.setStyle("Fusion")

    def setUp(self) -> None:
        """
        Create a fresh English-language window for each test.

        :return: None.
        :rtype: None
        """

        self.system_language = patch(
            "presentation.i18n.LanguageManager.system_language",
            return_value="en",
        )
        self.system_language.start()
        self.controller = SwiftGuardWindow("default_light", seed_demo=True)
        self.controller.model.sensors.update(
            dict.fromkeys(self.controller.model.sensors, True)
        )
        self.controller.model.changed.emit()
        self.controller.show()
        self.app.processEvents()
        self.system_language.stop()

    def tearDown(self) -> None:
        """
        Close and dispose of the test window after each test.

        :return: None.
        :rtype: None
        """

        self.controller.close()
        self.controller.deleteLater()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertFalse(isValid(self.controller))

    def test_helper_controls_are_localized_and_inert_in_fixtures(
        self,
    ) -> None:
        """
        Show capabilities without contacting the installed helper.

        :return: None.
        :rtype: None
        """

        from core.platform.helper import HelperHealth
        from presentation.pages.shredding import save_selection

        window = self.controller
        helper = window.session.helper
        self.assertFalse(helper.enabled)
        self.assertEqual(
            [
                window.rule_action.itemData(index)
                for index in range(window.rule_action.count())
            ],
            ["Hibernate", "Shut down", "Log only"],
        )
        self.assertTrue(
            window.settings_scroll.isAncestorOf(window.helper_status)
        )
        self.assertFalse(
            window.boxes["responses"].isAncestorOf(window.helper_status)
        )
        helper.probe()
        self.assertEqual(helper.health.state, "unavailable")
        self.assertIn("#c74747", window.helper_dot.styleSheet())
        self.assertFalse(hasattr(window, "helper_install"))
        helper.health = HelperHealth("checking")
        helper.changed.emit()
        self.assertFalse(window.helper_toggle.isEnabled())
        helper.health = HelperHealth("ready", hibernate=True)
        helper.changed.emit()
        self.assertIn("Helper capabilities:", window.helper_status.toolTip())
        self.assertIn(
            "Fixed helper safety limits",
            window.developer_helper_arm.toolTip(),
        )
        self.assertIn("shutdown Off", window.helper_status.toolTip())
        self.assertIn("hibernate On", window.helper_status.toolTip())
        self.assertIn("#b17c13", window.helper_dot.styleSheet())
        self.assertFalse(window.helper_toggle.isEnabled())
        self.assertFalse(hasattr(window, "helper_uninstall"))
        window.languages.set_language("de")
        self.assertEqual(window.helper_toggle.text(), "Helper stoppen")
        self.assertIn("Verbunden", window.helper_status.text())
        self.assertIn("Helper-Freigaben:", window.helper_status.toolTip())
        self.assertIn(
            "festen Sicherheitsgrenzen",
            window.developer_helper_arm.toolTip(),
        )
        self.assertFalse(window.helper_toggle.isEnabled())
        helper.health = HelperHealth(
            "ready", shutdown=True, hibernate=True, filesystem=True
        )
        helper.changed.emit()
        self.assertIn("#398160", window.helper_dot.styleSheet())
        self.assertFalse(window.helper_toggle.isHidden())
        self.assertTrue(
            save_selection(window, enabled=True, paths=("/synthetic/fixture",))
        )
        self.assertEqual(
            window.session.preferences.preferences.shred_paths,
            ("/synthetic/fixture",),
        )
        self.assertTrue(window.session.preferences.preferences.shred_enabled)

    def test_status_motion_follows_protection_and_helper_states(self) -> None:
        """
        Bind optional motion to real status without delaying failures.

        :return: None.
        :rtype: None
        """

        from core.platform.helper import HelperHealth

        window = self.controller
        window.model.observation_baselines.update(window.model.sensors)
        window.model.observation_failures.clear()
        window.model.changed.emit()
        self.assertTrue(window.mark._pulse)
        window.model.set_armed(False)
        self.assertEqual(window.mark._symbol, "pause")
        self.assertFalse(window.mark._pulse)
        self.assertTrue(window.mark._drawing)
        window.model.set_armed(True)
        self.assertEqual(window.mark._symbol, "shield")
        self.assertTrue(window.mark._drawing)
        window.session.helper.enabled = True
        window.session.helper.health = HelperHealth("unavailable")
        window.session.helper.changed.emit()
        self.assertEqual(window.mark._symbol, "alert")
        self.assertFalse(window.mark._drawing)
        self.assertFalse(window.mark._pulse)
        self.assertFalse(window.helper_dot._pulse)
        window.session.helper.health = HelperHealth("checking")
        window.session.helper.changed.emit()
        self.assertTrue(window.helper_dot._pulse)
        window.session.helper.health = HelperHealth("ready", True, True, True)
        window.session.helper.changed.emit()
        self.assertTrue(window.helper_dot._pulse)

    def test_unavailable_helper_has_a_main_window_notice(self) -> None:
        """
        Surface a live helper failure without disturbing other notices.

        :return: None.
        :rtype: None
        """

        from core.platform.helper import HelperHealth

        window = self.controller
        helper = window.session.helper
        with patch.object(
            QSystemTrayIcon, "isSystemTrayAvailable", return_value=True
        ):
            window.setup_tray()
        window.tray_anchor_timer.stop()
        helper.enabled = True
        helper.health = HelperHealth("unavailable")
        helper.changed.emit()
        window.set_notification("Update available", "updates")
        self.assertEqual(window.status.text(), "Helper unavailable")
        self.assertIn("Helper actions unavailable", window.note.text())
        self.assertEqual(window.notification.text(), "Update available")
        self.assertEqual(window.notification_target, "updates")
        self.assertEqual(window.tray_symbol, "alert")
        helper.health = HelperHealth("checking")
        helper.changed.emit()
        self.assertEqual(window.status.text(), "Helper unavailable")
        self.assertEqual(window.tray_symbol, "alert")
        window.languages.set_language("de")
        self.assertEqual(window.status.text(), "Helper nicht erreichbar")
        window.languages.set_language("en")
        helper.health = HelperHealth("ready", True, True, True)
        helper.changed.emit()
        self.assertNotEqual(window.status.text(), "Helper unavailable")
        self.assertEqual(window.notification.text(), "Update available")
        self.assertEqual(window.tray_symbol, "brand")
        helper.enabled = False

    def test_unarmed_developer_helper_is_orange_even_when_connected(
        self,
    ) -> None:
        """
        Refresh the status immediately on session consent changes.

        :return: None.
        :rtype: None
        """

        from core.platform.helper import HelperHealth
        from presentation.pages.settings import refresh_helper

        window = self.controller
        window.developer_mode = True
        window.session._developer_mode = True
        window.session.helper.enabled = True
        window.session.helper.health = HelperHealth("ready", True, True, True)
        refresh_helper(window)
        self.assertIn("#b17c13", window.helper_dot.styleSheet())
        self.assertIn("not armed", window.helper_status.text())
        window.session.set_developer_helper_armed(True)
        self.assertIn("#398160", window.helper_dot.styleSheet())
        window.session.set_developer_helper_armed(False)
        self.assertIn("#b17c13", window.helper_dot.styleSheet())
        window.session.helper.health = HelperHealth("unavailable")
        window.session.helper.changed.emit()
        self.assertIn("#c74747", window.helper_dot.styleSheet())
        window.session.helper.enabled = False

    def test_shred_completion_removes_only_confirmed_persisted_targets(
        self,
    ) -> None:
        """
        Keep new and failed selections while saving confirmed removals.

        :return: None.
        :rtype: None
        """

        import tempfile
        from dataclasses import replace
        from datetime import datetime

        from core.protection.incident import Incident, ResponseRequest
        from core.protection.model import Event
        from core.protection.responses import ResponseResult
        from core.storage.settings import ConfigurationStore
        from presentation.pages.shredding import save_selection
        from tests.core.storage.test_settings import MemoryPasswords

        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as directory:
            path = Path(directory) / "settings.enc"
            passwords = MemoryPasswords()
            store = ConfigurationStore(path, passwords)
            window = SwiftGuardWindow(
                seed_demo=True, monitoring=False, configuration_store=store
            )
            try:
                window.languages.set_language("en")
                self.assertFalse(window.rule_shred_force.isEnabled())
                self.assertFalse(window.rule_shred_force.isChecked())
                save_selection(
                    window,
                    enabled=True,
                    paths=("/synthetic/first", "/synthetic/folder"),
                )
                window.rule_shred_force.click()
                self.assertTrue(store.preferences.shred_force)
                self.assertIn("unsaved", window.rule_shred_force.toolTip())
                stamp = datetime.now()
                rule = Rule(action="Log only", email=False)
                event = Event(stamp, "Fixture", "", "USB", "", rule=rule)
                request = ResponseRequest(
                    Incident("shred-fixture", event, rule, True),
                    stamp,
                    shred_paths=window.shred_paths,
                    shred_enabled=True,
                )
                window.session.helper.shred_result.emit(
                    ResponseResult(
                        request, "simulated", "simulation", component="shred"
                    )
                )
                self.assertEqual(len(window.shred_paths), 2)
                save_selection(
                    window,
                    enabled=True,
                    paths=(*window.shred_paths, "/synthetic/new"),
                )
                live = replace(request, live_test=True)
                window.session.helper.shred_result.emit(
                    ResponseResult(
                        live,
                        "unknown",
                        "uncertain",
                        component="shred",
                        deleted_paths=("/synthetic/first",),
                    )
                )
                self.assertEqual(
                    window.shred_paths, ("/synthetic/folder", "/synthetic/new")
                )
                self.assertEqual(window.shred_list.count(), 2)
                self.assertEqual(
                    ConfigurationStore(
                        path, passwords
                    ).preferences.shred_paths,
                    window.shred_paths,
                )
                window.session.helper.shred_result.emit(
                    ResponseResult(
                        live, "executed", "confirmed", component="shred"
                    )
                )
                self.assertEqual(window.shred_paths, ("/synthetic/new",))
                self.assertTrue(window.shred_enabled)
                self.assertTrue(store.preferences.shred_force)
            finally:
                window.close()
                window.deleteLater()

    def test_developer_live_actions_require_confirmation_and_can_be_disarmed(
        self,
    ) -> None:
        """
        Exercise consent controls without dispatching any incident.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(
            developer_mode=True, monitoring=False, seed_demo=True
        )
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.session.close)
        self.addCleanup(window.languages.dispose)
        self.addCleanup(window.close)
        window.session.helper.enabled = True
        control = window.developer_helper_arm
        control.setEnabled(True)
        control.setChecked(True)
        dialog = window.findChild(QMessageBox)
        self.assertIsNotNone(dialog)
        self.assertFalse(window.session.developer_helper_armed)
        self.assertEqual(
            dialog.defaultButton(),
            dialog.button(QMessageBox.StandardButton.No),
        )
        dialog.done(QMessageBox.StandardButton.No)
        self.app.processEvents()
        self.assertFalse(control.isChecked())
        control.setChecked(True)
        dialog = window.findChild(QMessageBox)
        self.assertIsNotNone(dialog)
        dialog.done(QMessageBox.StandardButton.Yes)
        self.assertTrue(window.session.developer_helper_armed)
        self.assertTrue(control.isChecked())
        control.setChecked(False)
        self.assertFalse(window.session.developer_helper_armed)
        window.session.helper.enabled = False

    def test_one_page_at_a_time_in_consistent_position(self) -> None:
        """
        Only one non-modal page is visible at a time, in a consistent
        position.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertTrue(all(not box.isVisible() for box in s.boxes.values()))
        positions = []
        for key in (
            "events",
            "sensors",
            "responses",
            "devices",
            "settings",
            "about",
        ):
            fallback = (
                s.settings_button if key == "settings" else s.about_button
            )
            button = s.open_buttons.get(key, fallback)
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            self.app.processEvents()
            box = s.boxes[key]
            self.assertTrue(box.isVisible())
            self.assertFalse(box.isModal())
            self.assertEqual(box.width(), s.width())
            self.assertGreater(box.y(), s.geometry().bottom())
            self.assertEqual(box.x(), s.x())
            self.assertEqual(
                [name for name, page in s.boxes.items() if page.isVisible()],
                [key],
            )
            positions.append(box.pos())
        self.assertTrue(all(point == positions[0] for point in positions))
        s.toggle_box("about")
        self.assertFalse(s.boxes["about"].isVisible())

    def test_inline_details_toggle_and_historical_snapshot(self) -> None:
        """
        Expanded event details toggle inline while preserving the
        event's recorded rule.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertNotIn("detail", s.boxes)
        s.model.simulate("usb")
        for _ in range(s.model.countdown - 1):
            advance_countdown(s.model)
        advance_countdown(s.model)
        event = s.model.events[-1]
        s.rule_action.setCurrentText("Shut down")
        s.selected = s.model.events.index(event)
        s.refresh_events()
        s.reveal_box("events")
        s.event_list.reveal_index(s.event_list.currentIndex())
        self.app.processEvents()
        item = s.event_list.currentItem()
        original_height = item.sizeHint().height()
        QTest.mouseClick(
            s.event_list.viewport(),
            Qt.MouseButton.LeftButton,
            pos=s.event_list.visualItemRect(item).topLeft() + QPoint(40, 20),
        )
        self.assertIs(s.expanded_event, event)
        self.assertGreater(item.sizeHint().height(), original_height)
        self.assertIn("Hibernate", s.event_details(event))
        self.assertNotIn("Shut down", s.event_details(event))
        self.assertEqual(
            [key for key, box in s.boxes.items() if box.isVisible()],
            ["events"],
        )
        QTest.keyClick(s.event_list, Qt.Key.Key_Return)
        self.assertIsNone(s.expanded_event)
        self.assertEqual(item.sizeHint().height(), 70)
        QTest.keyClick(s.event_list, Qt.Key.Key_Space)
        self.assertIs(s.expanded_event, event)
        s.resize_event_rows()
        self.assertGreater(item.sizeHint().height(), 140)

    def test_search_filter_timeline_and_empty_state(self) -> None:
        """
        Search and category filters constrain selection, while unmatched
        queries show the empty state.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("events")
        s.filter.setCurrentText("Bluetooth")
        self.assertEqual(len(s.rows), 1)
        s.select_timeline(0)
        self.assertIn("Keyboard", s.expanded_event.title)
        s.search.setText("not present")
        self.assertEqual(s.selected, -1)
        self.assertTrue(s.empty_events.isVisible())
        s.model.simulate("usb")
        self.assertEqual(s.search.text(), "not present")
        self.assertEqual(s.filter.currentText(), "Bluetooth")
        s.search.clear()
        s.filter.setCurrentText("All")
        s.event_list.setFocus()
        QTest.keyClick(s.event_list, Qt.Key.Key_Down)
        self.assertIn(s.selected, s.rows)
        QTest.keyClick(s.event_list, Qt.Key.Key_Return)
        self.assertIs(s.expanded_event, s.model.events[s.selected])

    def test_settings_apply_immediately_without_confirmation(self) -> None:
        """
        Response settings update the model immediately without
        confirmation dialogs.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertFalse(hasattr(s, "apply"))
        self.assertFalse(hasattr(s, "discard"))
        self.assertFalse(hasattr(s, "rule_condition"))
        s.reveal_box("responses")
        with patch.object(QMessageBox, "question") as question:
            s.rule_action.setCurrentText("Hibernate")
            s.rule_email.setChecked(False)
            s.grace_ring.setValue(42)
            self.assertEqual(s.model.rule.action, "Hibernate")
            self.assertFalse(s.model.rule.email)
            self.assertEqual(s.model.rule.grace_seconds, 42)
            s.boxes["responses"].close()
            s.close()
            question.assert_not_called()
        self.assertFalse(s.model.timer.isActive())

    def test_rotary_supports_pointer_and_keyboard_without_mouse_focus(
        self,
    ) -> None:
        """
        Preserve pointer dragging while enabling keyboard use.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("responses")
        self.app.processEvents()
        ring = s.grace_ring
        QTest.mouseClick(
            ring,
            Qt.MouseButton.LeftButton,
            pos=QPoint(ring.width() // 2 + 70, ring.height() // 2),
        )
        self.assertEqual(ring.value, 30)
        self.assertEqual(s.model.rule.grace_seconds, 30)
        self.assertEqual(ring.focusPolicy(), Qt.FocusPolicy.TabFocus)
        self.assertFalse(ring.hasFocus())
        QTest.mousePress(
            ring,
            Qt.MouseButton.LeftButton,
            pos=QPoint(ring.width() // 2 + 70, ring.height() // 2),
        )
        QTest.mouseMove(
            ring, QPoint(ring.width() // 2, ring.height() // 2 + 70)
        )
        QTest.mouseRelease(ring, Qt.MouseButton.LeftButton)
        self.assertEqual(ring.value, 60)
        ring.setFocus(Qt.FocusReason.TabFocusReason)
        QTest.keyClick(ring, Qt.Key.Key_Right)
        self.assertEqual(ring.value, 61)
        QTest.keyClick(ring, Qt.Key.Key_Down)
        QTest.keyClick(ring, Qt.Key.Key_PageDown)
        self.assertEqual(ring.value, 50)
        QTest.keyClick(ring, Qt.Key.Key_End)
        QTest.keyClick(ring, Qt.Key.Key_Up)
        self.assertEqual(ring.value, 120)
        QTest.keyClick(ring, Qt.Key.Key_Home)
        QTest.keyClick(ring, Qt.Key.Key_Left)
        self.assertEqual(ring.value, 0)
        self.assertEqual(s.model.rule.grace_seconds, 0)
        QTest.keyClick(ring, Qt.Key.Key_Return)
        self.assertTrue(ring.editor.isVisible())
        QTest.keyClicks(ring.editor, "42")
        QTest.keyClick(ring.editor, Qt.Key.Key_Return)
        self.assertEqual(s.model.rule.grace_seconds, 42)
        self.assertTrue(ring.hasFocus())
        ring.setValue(119)
        QTest.mousePress(
            ring,
            Qt.MouseButton.LeftButton,
            pos=QPoint(ring.width() // 2 - 1, 10),
        )
        QTest.mouseMove(ring, QPoint(ring.width() // 2 + 1, 10))
        QTest.mouseRelease(ring, Qt.MouseButton.LeftButton)
        self.assertGreaterEqual(ring.value, 119)

    def test_countdown_refreshes_never_rewind_ring_or_number(self) -> None:
        """
        Share one incident clock across animation, ticks and refreshes.

        :return: None.
        :rtype: None
        """

        import math
        from unittest.mock import Mock

        s = self.controller
        s.model.save_rule(grace_seconds=5, email=False)
        clock = Mock()
        clock.elapsed.return_value = 0
        with patch.object(s, "countdown_clock", clock):
            s.model.simulate("usb")
            s.model.timer.stop()
            s.animation.stop()
            self.assertEqual(s.countdown_ring.value, 5)
            for tick, elapsed in enumerate((1100, 2100, 3100, 4100), 1):
                clock.elapsed.return_value = elapsed
                s.animate_countdown()
                before = s.countdown_ring.value
                self.assertAlmostEqual(before, 5 - elapsed / 1000)
                self.assertEqual(math.ceil(before), 5 - tick)
                s.refresh_status()
                self.assertEqual(s.countdown_ring.value, before)
                s.model.add_event("Fixture", "Sensor update", "USB")
                self.assertEqual(s.countdown_ring.value, before)
                advance_countdown(s.model)
                self.assertEqual(s.countdown_ring.value, before)
                self.assertAlmostEqual(s.countdown_ring.fraction, before / 5)
            clock.start.assert_called_once()
            s.model.defuse()
            clock.elapsed.return_value = 0
            s.model.simulate("usb")
            self.assertEqual(s.countdown_ring.value, 5)
            self.assertEqual(clock.start.call_count, 2)

    def test_zero_seconds_triggers_immediately_and_is_visibly_critical(
        self,
    ) -> None:
        """
        A zero-second grace period triggers an immediate critical
        response with visible status.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.grace_ring.setValue(0)
        self.assertEqual(s.model.rule.grace_seconds, 0)
        self.assertIn("no time", s.instant_note.text())
        self.assertIn("Instant response", s.reaction_summary.text())
        s.model.simulate("usb")
        self.assertFalse(s.model.alarm)
        self.assertFalse(s.model.timer.isActive())
        self.assertEqual(s.model.countdown, 0)
        self.assertEqual(s.model.outcome, "critical")
        self.assertIn("Critical", s.status.text())
        self.assertIn("Instant response", s.alarm_message.text())
        self.assertIn("· Hibernate.", s.alarm_message.text())
        self.assertNotIn("Selected response", s.alarm_message.text())
        self.assertNotIn("Local response", s.alarm_message.text())
        self.assertNotIn("simuliert", s.alarm_message.text())
        self.assertEqual(s.model.events[-1].rule.grace_seconds, 0)
        self.assertTrue(s.model.events[-1].alert)

    def test_countdown_snapshot_and_persistent_outcome(self) -> None:
        """
        An active countdown keeps its incident rule and critical outcome
        until acknowledged.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.grace_ring.setValue(35)
        s.model.simulate("usb")
        self.assertEqual(s.model.countdown, 35)
        self.assertEqual(s.pause.text(), "Defuse now")
        s.grace_ring.setValue(0)
        s.rule_action.setCurrentText("Hibernate")
        self.assertEqual(s.model.countdown, 35)
        self.assertEqual(s.model.active_rule.grace_seconds, 35)
        for _ in range(35):
            advance_countdown(s.model)
        self.assertEqual(s.model.outcome, "critical")
        self.assertTrue(s.countdown_ring.completed)
        self.assertIn("Defuse deadline expired", s.alarm_message.text())
        self.assertIn("Hibernate", s.alarm_message.text())
        self.assertIn("#ad3d3d", s.status.styleSheet())
        self.assertEqual(s.brand_tone, "critical")
        self.assertEqual(s.surface._glow_colors(), ("#dc4f4f",))
        s.model.set_sensor("Wi-Fi", False)
        s.appearance.setCurrentIndex(2)
        self.assertEqual(s.model.outcome, "critical")
        self.assertIn("Critical", s.status.text())
        before = len(s.model.events)
        advance_countdown(s.model)
        self.assertEqual(len(s.model.events), before)
        QTest.mouseClick(s.outcome_ack, Qt.MouseButton.LeftButton)
        self.assertIsNone(s.model.outcome)
        self.assertEqual(s.status.text(), "Protection active")
        self.assertEqual(s.brand_tone, "")

    def test_countdown_locks_tiles_and_tints_brand(self) -> None:
        """
        A running countdown dims and locks the panel tiles, adds the
        defuse glow and restores everything after defusal.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.grace_ring.setValue(35)
        s.layout().activate()
        resting = [
            (widget.mapTo(s, QPoint()).y(), widget.height())
            for widget in (s.status, s.note, s.pause)
        ]
        s.model.simulate("usb")
        s.layout().activate()
        self.assertTrue(s.model.alarm)
        self.assertEqual(
            [
                (widget.mapTo(s, QPoint()).y(), widget.height())
                for widget in (s.status, s.note, s.pause)
            ],
            resting,
        )
        self.assertIn("#8f3f20", s.pause.styleSheet())
        self.assertNotIn(THEMES[s.theme].selected, s.pause.styleSheet())
        for button in (s.settings_button, s.about_button):
            self.assertFalse(button.isEnabled())
        QTest.mouseClick(s.settings_button, Qt.MouseButton.LeftButton)
        self.assertFalse(s.boxes["settings"].isVisible())
        self.assertEqual(s.brand_tone, "alarm")
        self.assertIsNotNone(s.pause.graphicsEffect())
        self.assertIn("border: 1px solid", s.message_box.styleSheet())
        for key, control in s.open_buttons.items():
            self.assertFalse(control.isEnabled(), key)
            self.assertEqual(
                control.cursor().shape(), Qt.CursorShape.ArrowCursor
            )
        connected = sum(
            device.connected for device in device_representatives(s).values()
        )
        self.assertEqual(s.open_buttons["sensors"].locked_hint, "Locked")
        self.assertEqual(s.open_buttons["responses"].locked_hint, "Locked")
        self.assertEqual(
            s.open_buttons["devices"].locked_hint, f"{connected} connected"
        )
        self.assertRegex(
            s.open_buttons["events"].locked_hint, r"^[1-9]\d* critical$"
        )
        QTest.mouseClick(s.open_buttons["events"], Qt.MouseButton.LeftButton)
        self.assertFalse(s.boxes["events"].isVisible())
        s.pause.click()
        self.assertFalse(s.model.alarm)
        self.assertEqual(s.brand_tone, "")
        self.assertIsNone(s.pause.graphicsEffect())
        for button in (s.settings_button, s.about_button):
            self.assertTrue(button.isEnabled())
        for control in s.open_buttons.values():
            self.assertTrue(control.isEnabled())
            self.assertEqual(
                control.cursor().shape(), Qt.CursorShape.PointingHandCursor
            )

    def test_defused_is_positive_and_pause_is_immediate(self) -> None:
        """
        Defusing reports a positive outcome, and pausing protection
        takes effect without confirmation.

        :return: None.
        :rtype: None
        """

        s = self.controller
        compact_height = s.height()
        s.model.simulate("usb")
        self.app.processEvents()
        self.assertGreater(s.height(), compact_height)
        with patch.object(QMessageBox, "question") as question:
            s.toggle_protection()
            self.assertFalse(s.model.alarm)
            self.assertEqual(s.model.outcome, "defused")
            self.assertIn("defused", s.status.text())
            self.assertIn("prevented", s.alarm_message.text())
            self.assertIn("#2f7152", s.status.styleSheet())
            s.acknowledge_outcome()
            self.app.processEvents()
            self.assertEqual(s.height(), compact_height)
            s.toggle_protection()
            self.assertFalse(s.model.armed)
            self.assertIn("paused", s.status.text())
            s.toggle_protection()
            self.assertTrue(s.model.armed)
            question.assert_not_called()

    def test_device_groups_are_compact_searchable_and_independent_of_approval(
        self,
    ) -> None:
        """
        Device grouping and search reflect connection state
        independently of approval.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("devices")
        self.assertGreaterEqual(len(s.device_rows), 10)
        for name, device in s.model.devices.items():
            self.assertEqual(s.device_rows[name].height(), 62)
            self.assertIs(
                s.device_rows[name].parentWidget(),
                s.device_sections[device.connected][0],
            )
            self.assertEqual(
                s.trust_controls[name].isChecked(), name in s.model.trusted
            )
        self.assertFalse(s.model.devices["Backup SSD"].connected)
        self.assertIn("Backup SSD", s.model.trusted)
        self.assertTrue(s.model.devices["Office"].connected)
        self.assertNotIn("Office", s.model.trusted)
        control = s.trust_controls["DataTraveler"]
        self.assertEqual(control.text(), "Approved")
        self.assertFalse(control.icon().isNull())
        self.assertEqual(
            control.icon().pixmap(17, 17).toImage(),
            icon("check", THEMES[s.theme].muted, 17).pixmap(17, 17).toImage(),
        )
        QTest.mouseClick(control, Qt.MouseButton.LeftButton)
        self.assertNotIn("DataTraveler", s.model.trusted)
        self.assertTrue(control.icon().isNull())
        self.assertTrue(s.model.devices["DataTraveler"].connected)
        self.assertIn("Not approved", control.accessibleDescription())
        s.device_scope.setCurrentIndex(2)
        self.assertTrue(
            all(
                not s.model.devices[name].connected
                for name, row in s.device_rows.items()
                if not row.isHidden()
            )
        )
        self.assertIn("Disconnected", s.device_scope.currentText())
        s.device_scope.setCurrentIndex(0)
        s.device_search.setText("backup")
        self.assertEqual(
            [
                name
                for name, row in s.device_rows.items()
                if not row.isHidden()
            ],
            ["Backup SSD"],
        )
        s.device_search.setText("no match")
        self.assertTrue(s.devices_empty.isVisible())

    def test_connections_move_between_groups_and_freigaben_apply_to_all_types(
        self,
    ) -> None:
        """
        Connection changes move devices between groups and apply
        permissions across device types.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for kind, name in (
            ("usb", "Demo Device"),
            ("bluetooth", "Demo Headphones"),
            ("wifi", "Demo Network"),
        ):
            s.model.set_trusted(name, True)
            s.model.simulate(kind)
            self.assertFalse(s.model.alarm)
            self.assertTrue(s.model.devices[name].connected)
            self.assertIs(
                s.device_rows[name].parentWidget(), s.device_sections[True][0]
            )
        self.assertFalse(s.model.devices["Office"].connected)
        s.model.set_trusted("Demo Device", False)
        s.model.simulate("usb")
        self.assertTrue(s.model.alarm)

    def test_all_sensor_reactions_and_disabled_sensor(self) -> None:
        """
        Each enabled sensor triggers its configured reaction, while a
        disabled sensor does not.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for kind, sensor in (
            ("usb", "USB"),
            ("bluetooth", "Bluetooth"),
            ("wifi", "Wi-Fi"),
            ("power", "Power"),
        ):
            s.model.simulate(kind)
            self.assertTrue(s.model.alarm)
            self.assertEqual(s.model.active_rule.sensor, sensor)
            s.model.defuse()
        s.model.set_sensor("USB", False)
        s.model.simulate("usb")
        self.assertFalse(s.model.alarm)
        self.assertEqual(s.model.events[-1].result, "Recorded only · paused")

    def test_themes_are_neutral_with_subtle_accents_and_preserve_state(
        self,
    ) -> None:
        """
        Theme changes retain application state while using neutral
        surfaces and restrained accents.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertNotIn("neo", THEMES)
        self.assertNotIn("minimal", THEMES)
        self.assertNotIn("tidal", THEMES)
        s.grace_ring.setValue(42)
        s.show_detail()
        with tempfile.TemporaryDirectory() as directory:
            for index, name in enumerate(THEMES):
                if name in (
                    "classic_light",
                    "classic_dark",
                    "high_contrast_dark",
                ):
                    continue
                s.appearance.setCurrentIndex(s.appearance.findData(name))
                self.app.processEvents()
                self.assertEqual(s.theme, name)
                self.assertEqual(
                    s.appearance.currentData(),
                    list(THEMES)[s.theme_choice.currentIndex()],
                )
                self.assertEqual(
                    THEMES[name].dark, name in ("classic_dark", "default_dark")
                )
                self.assertEqual(s.model.rule.grace_seconds, 42)
                target = Path(directory) / f"{name}.png"
                capture_cluster(s, target)
                self.assertGreater(target.stat().st_size, 10000)

    def test_preferences_shortcut_requires_visible_app(self) -> None:
        """
        Open settings with the local shortcut only while visible.

        :return: None.
        :rtype: None
        """

        window = self.controller
        window.activateWindow()
        self.app.processEvents()
        QTest.keyClick(
            window, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier
        )
        self.app.processEvents()
        self.assertTrue(window.boxes["settings"].isVisible())
        window.boxes["settings"].hide()
        window.hide()
        self.app.processEvents()
        QTest.keyClick(
            window, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier
        )
        self.app.processEvents()
        self.assertFalse(window.boxes["settings"].isVisible())

    def test_buttons_mouse_focus_icons_and_no_close_controls(self) -> None:
        """
        Interactive buttons expose the expected pointer, focus, and icon
        behavior without close controls.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertEqual(s.settings_button.text(), "")
        self.assertEqual(s.about_button.text(), "")
        self.assertFalse(s.settings_button.icon().isNull())
        self.assertFalse(s.about_button.icon().isNull())
        self.assertEqual(s.settings_button.accessibleName(), "Settings")
        for box in (s, *s.boxes.values()):
            for button in box.findChildren(QPushButton):
                self.assertFalse(
                    button.focusPolicy() & Qt.FocusPolicy.ClickFocus
                )
                if button is not s.outcome_ack:
                    self.assertNotEqual(button.property("symbol"), "close")
        QTest.mouseClick(s.open_buttons["sensors"], Qt.MouseButton.LeftButton)
        self.assertFalse(s.open_buttons["sensors"].hasFocus())

    def test_button_exports_preserve_class_identity(self) -> None:
        """
        Keep legacy and extracted imports identical to live widgets.

        :return: None.
        :rtype: None
        """

        import ui
        from presentation.components import buttons
        from presentation.components.collapse_button import CollapseButton
        from presentation.components.navigation_tile import NavigationTile
        from presentation.components.sensor_tile import SensorTile

        window = self.controller
        for cls, instance in (
            (NavigationTile, window.open_buttons["sensors"]),
            (CollapseButton, window.boxes["events"].collapse_button),
            (SensorTile, window.sensor_controls["USB"]),
        ):
            with self.subTest(widget=cls.__name__):
                self.assertIs(getattr(buttons, cls.__name__), cls)
                self.assertIs(getattr(ui, cls.__name__), cls)
                self.assertIs(type(instance), cls)
                self.assertEqual(
                    cls.__module__, "presentation.components.buttons"
                )
                self.assertEqual(
                    instance.metaObject().className(), cls.__name__
                )

    def test_about_links_open_browser_and_support_email(self) -> None:
        """
        Open fixed public destinations only on explicit user action.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("about")
        repository = s.boxes["about"].findChild(QPushButton, "aboutRepository")
        support = s.boxes["about"].findChild(QPushButton, "aboutSupport")
        assert repository is not None and support is not None
        self.assertEqual(repository.y(), support.y())
        self.assertLess(repository.x(), support.x())
        self.assertNotEqual(repository.property("role"), "quiet")
        self.assertNotEqual(support.property("role"), "quiet")
        self.assertEqual(repository.text(), "GitHub")
        self.assertEqual(support.text(), "Support")
        with patch(
            "presentation.pages.main.QDesktopServices.openUrl",
            return_value=True,
        ) as opened:
            QTest.mouseClick(repository, Qt.MouseButton.LeftButton)
            self.assertEqual(
                opened.call_args.args[0].toString(),
                "https://github.com/Lennolium/swiftGuard",
            )
            QTest.mouseClick(support, Qt.MouseButton.LeftButton)
            self.assertEqual(
                opened.call_args.args[0].toString(),
                "mailto:swiftguard@lennolium.dev",
            )
        with (
            patch(
                "presentation.pages.main.QDesktopServices.openUrl",
                return_value=False,
            ),
            self.assertLogs("presentation.pages.main", level="ERROR"),
        ):
            QTest.mouseClick(support, Qt.MouseButton.LeftButton)
        self.assertIn("Could not open", s.notification_text)

    def test_about_metadata_and_bundled_acknowledgements(self) -> None:
        """
        Show canonical metadata and the single-source license document.

        :return: None.
        :rtype: None
        """

        from core.config import (
            APPLICATION_BUILD,
            APPLICATION_LICENSE,
            APPLICATION_VERSION,
        )
        from tests import PROJECT_ROOT

        s = self.controller
        self.assertIn(APPLICATION_VERSION, s.about_version.text())
        self.assertIn(APPLICATION_BUILD, s.about_version.text())
        self.assertIn(APPLICATION_LICENSE, s.about_license.text())
        source = (
            PROJECT_ROOT.parent.parent / "ACKNOWLEDGEMENTS.md"
        ).read_text()
        self.assertEqual(read_text(":/swiftguard/ACKNOWLEDGEMENTS.md"), source)
        self.assertNotIn("complete list of dependencies", source)
        acknowledgements = s.acknowledgements_text.toPlainText()
        for item in (
            "PySide6",
            "cryptography",
            "OpenSSL 4",
            "Cargo.lock",
            "Development-only Python dependencies",
        ):
            self.assertIn(item, acknowledgements)
        self.assertTrue(s.acknowledgements_text.isReadOnly())
        self.assertFalse(s.acknowledgements_text.openExternalLinks())
        s.reveal_box("about")
        button = s.boxes["about"].findChild(
            QPushButton, "aboutAcknowledgements"
        )
        assert button is not None
        repository = s.boxes["about"].findChild(QPushButton, "aboutRepository")
        support = s.boxes["about"].findChild(QPushButton, "aboutSupport")
        assert repository is not None and support is not None
        for language, title in (("en", "Licenses"), ("de", "Lizenzen")):
            s.languages.set_language(language)
            self.app.processEvents()
            self.assertEqual(button.text(), title)
            self.assertNotEqual(button.property("role"), "quiet")
            self.assertEqual(repository.y(), button.y())
            self.assertEqual(support.y(), button.y())
            self.assertLess(support.geometry().right(), button.x())
            self.assertLess(
                s.about_banner.geometry().right(), s.about_version.x()
            )
            self.assertLessEqual(
                abs(
                    s.about_banner.geometry().bottom()
                    - s.about_version.geometry().bottom()
                ),
                1,
            )
        s.languages.set_language("en")
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertTrue(s.boxes["acknowledgements"].isVisible())
        self.assertFalse(s.boxes["about"].isVisible())
        s.languages.set_language("de")
        self.assertIn("GNU GPLv3", s.about_license.text())
        self.assertNotIn("Lizenz:", s.about_license.text())
        self.assertIn("Lizenz", s.about_license.toolTip())
        self.assertEqual(
            s.acknowledgements_text.accessibleName(),
            "Drittanbieter-Bibliotheken und Lizenzen",
        )

    def test_acknowledgements_horizontal_scrollbar_matches_vertical(
        self,
    ) -> None:
        """
        Keep long notices scrollable with the themed narrow scrollbar.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("acknowledgements")
        browser = s.acknowledgements_text
        browser.setHtml("<pre>" + ("wide text " * 200) + "</pre>")
        for appearance in ("default_light", "default_dark"):
            with self.subTest(appearance=appearance):
                index = s.appearance.findData(appearance)
                self.assertGreaterEqual(index, 0)
                s.appearance.setCurrentIndex(index)
                self.assertEqual(s.theme, appearance)
                self.app.processEvents()
                horizontal = browser.horizontalScrollBar()
                vertical = browser.verticalScrollBar()
                self.assertEqual(
                    browser.horizontalScrollBarPolicy(),
                    Qt.ScrollBarPolicy.ScrollBarAsNeeded,
                )
                self.assertGreater(horizontal.maximum(), 0)
                self.assertEqual(horizontal.sizeHint().height(), 6)
                self.assertEqual(vertical.sizeHint().width(), 6)
                horizontal.setValue(horizontal.maximum())
                self.assertEqual(horizontal.value(), horizontal.maximum())
                self.assertIn(
                    "QTextBrowser#acknowledgementsText::corner",
                    s.boxes["acknowledgements"].styleSheet(),
                )

    def test_acknowledgements_links_and_license_navigation(self) -> None:
        """
        Open approved links and the license, rejecting unsafe URLs.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("acknowledgements")
        browser = s.acknowledgements_text
        browser.scrollToAnchor("")
        cursor = browser.document().find("@aleksandr-vin")
        self.assertFalse(cursor.isNull())
        cursor.setPosition(cursor.selectionStart() + 2)
        position = browser.cursorRect(cursor).center()
        with patch(
            "presentation.pages.main.QDesktopServices.openUrl",
            return_value=True,
        ) as opened:
            QTest.mouseClick(
                browser.viewport(), Qt.MouseButton.LeftButton, pos=position
            )
            self.assertEqual(
                opened.call_args.args[0].toString(),
                "https://github.com/aleksandr-vin",
            )
            opened.reset_mock()
            for url in (
                "file:///etc/passwd",
                "javascript:alert(1)",
                "https://user@example.com/",
                "https://example.com:444/",
                "../LICENSE",
            ):
                browser.anchorClicked.emit(QUrl(url))
            opened.assert_not_called()
            self.assertIn("Could not open", s.notification_text)
            browser.anchorClicked.emit(QUrl("LICENSE"))
            self.assertTrue(s.boxes["license"].isVisible())
            opened.assert_not_called()
        with patch(
            "presentation.pages.main.QDesktopServices.openUrl",
            return_value=False,
        ):
            browser.anchorClicked.emit(QUrl("https://example.com/"))
            self.assertIn("Could not open", s.notification_text)

    def test_licenses_button_resets_after_navigation_and_hiding(self) -> None:
        """
        Clear the license button state after navigation and hiding.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("about")
        button = s.boxes["about"].findChild(
            QPushButton, "aboutAcknowledgements"
        )
        assert button is not None
        button.setFocus()
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertFalse(button.hasFocus())
        s.boxes["acknowledgements"].close()
        s.reveal_box("about")
        button.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
        with patch(
            "presentation.window.QCursor.pos",
            return_value=button.mapToGlobal(QPoint(-100, -100)),
        ):
            s.sync_open_buttons()
        self.assertFalse(button.underMouse())
        self.assertFalse(button.isDown())
        s.hide()
        s.show()
        s.reveal_box("about")
        QTest.qWait(250)
        self.assertFalse(button.isDown())
        self.assertFalse(button.property("feedback"))

    def test_about_license_link_opens_bundled_full_text(self) -> None:
        """
        Open the local license through an accessible inline link.

        :return: None.
        :rtype: None
        """

        from tests import PROJECT_ROOT

        s = self.controller
        s.reveal_box("about")
        self.app.processEvents()
        license_link = s.about_license
        self.assertEqual(
            license_link.cursor().shape(), Qt.CursorShape.PointingHandCursor
        )
        self.assertIn(
            Qt.TextInteractionFlag.LinksAccessibleByKeyboard,
            license_link.textInteractionFlags(),
        )
        self.assertIn("Click to open", license_link.toolTip())
        self.assertEqual(
            license_link.geometry().bottom(),
            s.about_version.geometry().bottom(),
        )
        support = s.boxes["about"].findChild(QPushButton, "aboutSupport")
        credits = s.boxes["about"].findChild(
            QPushButton, "aboutAcknowledgements"
        )
        assert support is not None and credits is not None
        self.assertEqual(support.property("symbol"), "mail")
        self.assertEqual(credits.property("symbol"), "license")
        self.assertFalse(support.icon().isNull())
        self.assertFalse(credits.icon().isNull())
        source = (PROJECT_ROOT.parent.parent / "LICENSE").read_text()
        self.assertEqual(read_text(":/swiftguard/LICENSE.md"), source)
        self.assertIn("GNU GENERAL PUBLIC LICENSE", source)
        self.assertIn("END OF TERMS AND CONDITIONS", source)
        self.assertEqual(s.license_text.toPlainText(), source)
        self.assertTrue(s.license_text.isReadOnly())
        self.assertFalse(s.license_text.openExternalLinks())
        s.change_theme(list(THEMES).index("default_dark"))
        self.assertIn(THEMES["default_dark"].muted, license_link.text())
        s.languages.set_language("de")
        self.assertIn(THEMES["default_dark"].muted, license_link.text())
        self.assertIn("Lizenz", license_link.toolTip())
        QTest.mouseClick(license_link, Qt.MouseButton.LeftButton)
        self.assertTrue(s.boxes["license"].isVisible())
        self.assertFalse(s.boxes["about"].isVisible())

    def test_sensor_tiles_distinguish_loading_failure_and_recovery(
        self,
    ) -> None:
        """
        Never show a selected sensor as healthy before its first result.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.observed_sensors.update(s.model.sensors)
        s.model.observation_baselines.clear()
        s.model.observation_failures.clear()
        s.model.changed.emit()
        self.assertEqual(s.model.status, "Loading sensor data")
        s.status_loading_timer.timeout.emit()
        self.assertIn("Fetching sensor data", s.note.text())
        s.sensor_note_loading_timer.timeout.emit()
        self.assertIn("Wi-Fi", s.sensor_status_note.text())
        wifi = s.sensor_controls["Wi-Fi"]
        self.assertEqual(wifi.observation_text(), "Fetching data…")
        s.model.observation_failures.add("Wi-Fi")
        s.model.observation_messages["Wi-Fi"] = (
            "Wi-Fi monitoring needs Location Services."
        )
        s.model.changed.emit()
        self.assertEqual(s.model.status, "Monitoring incomplete")
        self.assertIn("Sensor unavailable: Wi-Fi", s.note.text())
        self.assertEqual(wifi.observation_text(), "Unavailable")
        self.assertIn("Location Services", wifi.toolTip())
        self.assertIn("Unavailable", wifi.accessibleDescription())
        self.assertIn("Sensor unavailable: Wi-Fi", s.sensor_status_note.text())
        s.model.observation_failures.clear()
        s.model.observation_baselines.update(s.model.sensors)
        s.model.changed.emit()
        self.assertEqual(s.model.status, "Protection active")
        self.assertFalse(s.sensor_status_note.isVisible())
        self.assertEqual(wifi.observation_text(), "● Monitored")
        self.assertNotIn("Location Services", wifi.toolTip())
        s.model.set_sensor("Wi-Fi", False)
        self.assertEqual(wifi.observation_text(), "○ Excluded")

    def test_sensor_page_delays_loading_but_not_failures(self) -> None:
        """
        Avoid brief loading flashes while exposing failures immediately.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.observed_sensors.update(s.model.sensors)
        s.model.observation_baselines.update(s.model.sensors)
        s.model.observation_failures.clear()
        s.model.changed.emit()
        s.model.observation_baselines.discard("Wi-Fi")
        s.model.changed.emit()
        self.assertTrue(s.sensor_note_loading_timer.isActive())
        self.assertEqual(s.sensor_note_loading_timer.interval(), 1500)
        self.assertFalse(s.sensor_note_loading_visible)
        self.assertEqual(s.sensor_status_note.text(), "")
        self.assertIn("Wi-Fi", s.sensor_intro.accessibleDescription())
        s.model.observation_baselines.add("Wi-Fi")
        s.model.changed.emit()
        self.assertFalse(s.sensor_note_loading_timer.isActive())
        s.sensor_note_loading_timer.timeout.emit()
        self.assertEqual(s.sensor_status_note.text(), "")

        s.model.observation_baselines.discard("Wi-Fi")
        s.model.changed.emit()
        s.sensor_note_loading_timer.timeout.emit()
        self.assertIn(
            "Fetching sensor data: Wi-Fi", s.sensor_status_note.text()
        )
        s.model.observation_failures.add("USB")
        s.model.observation_baselines.discard("USB")
        s.model.changed.emit()
        self.assertIn("Sensor unavailable: USB", s.sensor_status_note.text())
        s.model.observation_baselines.add("Wi-Fi")
        s.model.changed.emit()
        self.assertNotIn("Fetching sensor data", s.sensor_status_note.text())

        s.model.observation_failures.clear()
        s.model.observation_baselines.add("USB")
        s.model.observation_baselines.discard("Wi-Fi")
        s.model.changed.emit()
        s.model.observation_failures.add("USB")
        s.model.observation_baselines.discard("USB")
        s.model.changed.emit()
        self.assertIn("Sensor unavailable: USB", s.sensor_status_note.text())
        self.assertNotIn("Fetching sensor data", s.sensor_status_note.text())

    def test_sensor_page_loading_delay_uses_elapsed_time(self) -> None:
        """
        Show sustained loading only after the configured delay.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.observed_sensors.update(s.model.sensors)
        s.model.observation_baselines.update(s.model.sensors)
        s.model.observation_failures.clear()
        s.model.observation_baselines.discard("Wi-Fi")
        s.model.changed.emit()
        QTest.qWait(1100)
        self.assertEqual(s.sensor_status_note.text(), "")
        QTest.qWait(600)
        self.assertIn(
            "Fetching sensor data: Wi-Fi", s.sensor_status_note.text()
        )

    def test_local_response_outcomes_do_not_claim_preview_execution(
        self,
    ) -> None:
        """
        Show simulation and unavailable states in UI and event history.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.save_rule(grace_seconds=0, email=False)
        s.model.simulate("usb")
        for _ in range(3):
            self.app.processEvents()
        self.assertIn("Simulation", s.note.text())
        self.assertNotIn("no local action executed", s.alarm_message.text())
        self.assertEqual(
            s.model.events[-1].result,
            "Simulation · no local action executed",
        )
        details = s.event_details(s.model.events[-1])
        self.assertIn("Protection at the time", details)
        self.assertNotIn("Settings at the time", details)
        trigger = s.model.incidents.current
        assert trigger is not None
        s.model.incidents.start(trigger.event, simulation=False)
        for _ in range(3):
            self.app.processEvents()
        self.assertIn("Local response unavailable", s.note.text())
        self.assertIn("· Local response unavailable.", s.alarm_message.text())
        self.assertEqual(
            s.model.events[-1].result, "Local response unavailable"
        )
        self.assertFalse(
            any(
                event.result == "Local response executed"
                for event in s.model.events
            )
        )

    def test_history_failure_notice_survives_other_footer_updates(
        self,
    ) -> None:
        """
        Keep storage loss visible without changing live protection.

        :return: None.
        :rtype: None
        """

        s = self.controller
        with self.assertLogs("core.protection.model", level="ERROR"):
            s.model._history_failed("OperationalError")
        s.set_notification("Saved", "settings")
        s.set_filevault_warning("disabled")
        self.assertEqual(s.notification_target, "events")
        self.assertEqual(s.notification.text(), "History not saved")
        self.assertIn("History could not be saved", s.notification.toolTip())
        self.assertTrue(s.model.armed)
        QTest.mouseClick(s.notification, Qt.MouseButton.LeftButton)
        self.assertTrue(s.boxes["events"].isVisible())

    def test_custom_controls_render_focus_and_ring_is_tab_reachable(
        self,
    ) -> None:
        """
        Expose keyboard focus in light, dark and high-contrast palettes.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for theme in ("default_light", "default_dark", "high_contrast"):
            s.change_theme(list(THEMES).index(theme))
            for page, controls in (
                (
                    "responses",
                    (
                        s.grace_ring,
                        s.rule_email,
                        s.rule_action,
                        s.boxes["responses"].collapse_button,
                    ),
                ),
                ("sensors", (s.sensor_controls["USB"],)),
            ):
                s.reveal_box(page)
                self.app.processEvents()
                for control in controls:
                    with self.subTest(theme=theme, control=type(control)):
                        control.clearFocus()
                        unfocused = control.grab().toImage()
                        control.setFocus(Qt.FocusReason.TabFocusReason)
                        self.assertTrue(control.hasFocus())
                        focused = control.grab().toImage()
                        self.assertNotEqual(focused, unfocused)
        s.reveal_box("responses")
        self.app.processEvents()
        s.rule_action.setFocus(Qt.FocusReason.TabFocusReason)
        for _ in range(20):
            focused_widget = self.app.focusWidget()
            assert focused_widget is not None
            QTest.keyClick(focused_widget, Qt.Key.Key_Tab)
            if s.grace_ring.hasFocus():
                break
        self.assertTrue(s.grace_ring.hasFocus())
        self.assertEqual(
            s.countdown_ring.focusPolicy(), Qt.FocusPolicy.NoFocus
        )

    def test_response_preferences_join_history_without_selected_paths(
        self,
    ) -> None:
        """
        Connect response controls to grouped, privacy-safe history.

        :return: None.
        :rtype: None
        """

        s = self.controller
        initial = len(s.model.events)
        sound = s.countdown_sound.isChecked()
        for enabled in (not sound, sound, not sound):
            s.countdown_sound.setChecked(enabled)
        s.rule_shred.setChecked(not s.rule_shred.isChecked())
        s.rule_shred_force.setChecked(not s.rule_shred_force.isChecked())
        self.assertTrue(s.session.preferences.flush())
        self.assertEqual(len(s.model.events), initial + 1)
        event = s.model.events[-1]
        self.assertEqual(event.category, "responses")
        self.assertEqual(
            [field for _, field, _ in event.changes[:3]],
            ["Play countdown sound"] * 3,
        )
        self.assertIn("Shred selected files", repr(event.changes))
        self.assertIn("Close file-blocking apps", repr(event.changes))
        details = s.event_details(event)
        self.assertTrue(details)
        self.assertNotIn("shred_paths", details)

    def test_grouped_settings_keep_categories_history_and_time_range(
        self,
    ) -> None:
        """
        Grouped settings preserve category selection, history, and the
        selected time range.

        :return: None.
        :rtype: None
        """

        s = self.controller
        initial = len(s.model.events)
        start = datetime(2026, 5, 1, 10, 0)
        with patch("core.protection.model.datetime") as clock:
            clock.now.return_value = start
            s.model.save_rule(action="Shut down")
            for value in (16, 17, 18, 19, 20):
                clock.now.return_value += timedelta(seconds=1)
                s.model.save_rule(grace_seconds=value)
            s.model.set_sensor("USB", False)
            s.model.save_rule(action="Log only")
            s.model.set_sensor("Bluetooth", False)
        self.assertEqual(len(s.model.events), initial + 2)
        responses, sensors = s.model.events[-2:]
        self.assertEqual(responses.category, "responses")
        self.assertEqual(sensors.category, "sensors")
        self.assertEqual(responses.time, start)
        self.assertEqual(responses.end_time, start + timedelta(seconds=5))
        self.assertEqual(len(responses.changes), 3)
        self.assertIn("20 s", s.event_details(responses))
        self.assertIn("Shut down", s.event_details(responses))
        self.assertIn("Log only", s.event_details(responses))
        self.assertEqual(len(sensors.changes), 2)
        s.model.add_event("Sicherheitsereignis", "Neue Sitzung")
        s.model.save_rule(grace_seconds=21)
        self.assertEqual(len(s.model.events), initial + 4)
        self.assertEqual(len(s.model.events[-1].changes), 1)

    def test_setting_burst_expires_after_inactivity(self) -> None:
        """
        A burst of grouped-setting changes expires after the configured
        inactivity interval.

        :return: None.
        :rtype: None
        """

        model = self.controller.model
        model.save_rule(grace_seconds=20)
        event = model.events[-1]
        model.events[-1] = replace(
            event, end_time=event.time - timedelta(seconds=61)
        )
        model.save_rule(grace_seconds=21)
        self.assertEqual(model.events[-2].category, "responses")
        self.assertEqual(model.events[-1].category, "responses")
        self.assertEqual(len(model.events[-1].changes), 1)

    def test_group_replacement_updates_expanded_row_and_search(self) -> None:
        """
        Replacing a group refreshes its expanded row and search results.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.save_rule(grace_seconds=20)
        s.reveal_box("events")
        s.expanded_event = s.model.events[-1]
        s.resize_event_rows()
        count = s.event_list.count()
        s.model.save_rule(grace_seconds=25)
        self.assertEqual(s.event_list.count(), count)
        self.assertIs(s.expanded_event, s.model.events[-1])
        self.assertIn("25 s", s.event_details(s.expanded_event))
        self.assertIn(
            "25 s", s.event_list.item(0).data(Qt.ItemDataRole.UserRole).result
        )
        s.search.setText("Defuse period")
        self.assertEqual(len(s.rows), 1)

    def test_event_details_distinguishes_group_and_response_snapshots(
        self,
    ) -> None:
        """
        Preserve grouped approval and response snapshot formatting.

        :return: None.
        :rtype: None
        """

        s = self.controller
        source = s.model.events[0]
        approval = replace(
            source,
            category="approvals",
            device="unknown device",
            changes=(),
            armed=False,
        )
        details = s.event_details(approval)
        self.assertIn("unknown device", details)
        self.assertIn("Protection at the time: paused", details)
        with self.assertRaisesRegex(
            ValueError, "Approval event has no device"
        ):
            s.event_details(replace(approval, device=None))
        incident = replace(
            source,
            category=None,
            device=None,
            title="Protection response",
            rule=Rule(grace_seconds=0, email=True, webcam=True),
        )
        details = s.event_details(incident)
        for text in ("Instant response", "Email enabled", "Webcam photo"):
            self.assertIn(text, details)
        self.assertTrue(
            details.endswith("Instant response · Email enabled · Webcam photo")
        )
        self.assertNotIn("Settings at the time", details)
        self.assertIn(
            "No response snapshot",
            s.event_details(replace(incident, rule=None)),
        )

    def test_unapproved_usb_connection_identity(self) -> None:
        """
        Show the identity without relying on the current inventory.

        :return: None.
        :rtype: None
        """

        s = self.controller
        event = replace(
            s.model.events[0],
            category=None,
            title="Device connected",
            detail="Kingston DataTraveler 3.0 · Not approved",
            sensor="USB",
            device="DataTraveler 3.0 · 0x0951:0x1666:ABC123:0x00100000 / 1",
        )
        details = s.event_details(event)
        for value in (
            "Kingston",
            "DataTraveler",
            "VID: 0951",
            "PID: 1666",
            "ABC123",
        ):
            self.assertIn(value, details)
        self.assertNotIn("0x0951", details)
        self.assertNotIn("0x1666", details)
        self.assertIn(
            "VID: 0951 · PID: 1666 · S/N: 0xABC123",
            s.event_details(
                replace(
                    event,
                    device="Drive · 0X0951:1666:0xABC123:0x00100000 / 1",
                )
            ),
        )
        store = EventStore(enforce_age=False)
        try:
            store.save(event, None)
            saved_event = store.load()[0][1]
            self.assertEqual(s.event_details(saved_event), details)
        finally:
            store.close()
        without_serial = replace(
            event, device="DataTraveler 3.0 · 0x0951:0x1666::0x00100000 / 1"
        )
        self.assertNotIn("S/N:", s.event_details(without_serial))
        for other in (
            replace(event, detail="DataTraveler · Approved"),
            replace(event, title="Device disconnected"),
            replace(event, sensor="Bluetooth"),
            replace(event, device=None),
            replace(event, device="unknown"),
        ):
            self.assertNotIn("VID:", s.event_details(other))

    def test_usb_observation_incident_shows_device_identifiers(self) -> None:
        """
        Carry profiler metadata into a real incident's details.

        :return: None.
        :rtype: None
        """

        report = plistlib.dumps(
            [
                {
                    "_dataType": "SPUSBDataType",
                    "_items": [
                        {
                            "_name": "DataTraveler 3.0",
                            "manufacturer": "Kingston",
                            "vendor_id": "0x0951",
                            "product_id": "0x1666",
                            "serial_num": "ABC123",
                            "location_id": "0x00100000 / 1",
                        }
                    ],
                }
            ]
        )
        model = ProtectionModel()
        try:
            model.enable_usb_observation()
            model.apply_usb_snapshot(usb_devices(report))
            event = model.events[-1]
            self.assertTrue(event.alert)
            details = self.controller.event_details(event)
            for value in (
                "Kingston",
                "DataTraveler",
                "VID: 0951",
                "PID: 1666",
                "ABC123",
            ):
                self.assertIn(value, details)
            model.apply_usb_snapshot(())
            apple_report = (
                report.replace(b"DataTraveler 3.0", b"iPhone")
                .replace(b"Kingston", b"Apple Inc.")
                .replace(b"0x0951", b"0x05ac")
            )
            model.apply_usb_snapshot(usb_devices(apple_report))
            apple_details = self.controller.event_details(model.events[-1])
            self.assertIn("Apple Inc. iPhone", apple_details)
        finally:
            model.close()

    def test_custom_controls_expose_accessible_values(self) -> None:
        """
        Expose values and forward edits without changing the countdown.

        :return: None.
        :rtype: None
        """

        from core.protection.model import Event

        s = self.controller
        sensor = s.sensor_controls["USB"]
        sensor_interface = QAccessible.queryAccessibleInterface(sensor)
        self.assertTrue(sensor_interface.text(QAccessible.Text.Name))
        self.assertTrue(sensor_interface.state().checkable)
        self.assertEqual(sensor_interface.state().checked, sensor.isChecked())
        ring = s.grace_ring
        for control in (ring, s.countdown_ring, s.timeline):
            with self.subTest(control=type(control).__name__):
                native = QAccessible.queryAccessibleInterface(control)
                self.assertIsNotNone(native.actionInterface())
                self.assertIsNone(native.textInterface())
                self.assertIsNone(native.editableTextInterface())
                self.assertIsNotNone(native.valueInterface())
        interface = QAccessible.queryAccessibleInterface(ring)
        self.assertEqual(interface.role(), QAccessible.Role.Slider)
        value = interface.valueInterface()
        self.assertIsNotNone(value)
        self.assertEqual(
            (value.minimumValue(), value.maximumValue()), (0, 120)
        )
        value.setCurrentValue(42)
        self.assertEqual(ring.value, 42)
        self.assertEqual(interface.text(QAccessible.Text.Value), "42")
        self.assertEqual(s.model.rule.grace_seconds, 42)
        ring.setEnabled(False)
        value.setCurrentValue(17)
        self.assertEqual(ring.value, 42)
        ring.setEnabled(True)
        value.setCurrentValue(1000)
        self.assertEqual(ring.value, 120)
        value.setCurrentValue(-1)
        self.assertEqual(ring.value, 0)
        with self.assertLogs(level="WARNING"):
            value.setCurrentValue(float("nan"))
        self.assertEqual(ring.value, 0)

        countdown = s.countdown_ring
        countdown.set_countdown(12.2, 30)
        countdown_interface = QAccessible.queryAccessibleInterface(countdown)
        self.assertEqual(
            countdown_interface.role(), QAccessible.Role.ProgressBar
        )
        countdown_value = countdown_interface.valueInterface()
        self.assertIsNotNone(countdown_value)
        self.assertEqual(countdown_value.currentValue(), 13)
        self.assertEqual(countdown_value.maximumValue(), 30)
        countdown_value.setCurrentValue(1)
        self.assertEqual(countdown.value, 12.2)

        timeline = s.timeline
        timeline.set_events(
            [
                Event(datetime.now(), "A", "", "USB", ""),
                Event(datetime.now(), "B", "", "USB", ""),
            ],
            0,
        )
        timeline_interface = QAccessible.queryAccessibleInterface(timeline)
        self.assertEqual(timeline_interface.role(), QAccessible.Role.Slider)
        timeline_value = timeline_interface.valueInterface()
        self.assertIsNotNone(timeline_value)
        self.assertEqual(timeline_value.currentValue(), 1)
        self.assertEqual(timeline_value.maximumValue(), 2)
        selected = QSignalSpy(timeline.selected)
        timeline_value.setCurrentValue(2)
        self.assertEqual(selected.count(), 1)
        self.assertEqual(selected.at(0), [1])
        timeline.setEnabled(False)
        timeline_value.setCurrentValue(1)
        self.assertEqual(selected.count(), 1)
        timeline.setEnabled(True)
        timeline.set_events([Event(datetime.now(), "A", "", "USB", "")], -1)
        self.assertEqual(timeline_value.currentValue(), 0)
        self.assertEqual(timeline_value.minimumValue(), 0)
        self.assertEqual(timeline_value.maximumValue(), 1)
        timeline_value.setCurrentValue(0)
        self.assertEqual(selected.count(), 1)
        timeline.set_events([], -1)
        self.assertEqual(timeline_value.currentValue(), 0)
        self.assertEqual(timeline_value.minimumValue(), 0)
        self.assertEqual(timeline_value.maximumValue(), 0)
        timeline_value.setCurrentValue(1)
        self.assertEqual(selected.count(), 1)

    def test_ring_numeric_entry_bounds_cancel_and_commit(self) -> None:
        """
        Numeric ring entry enforces bounds, supports cancellation, and
        commits valid values.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("responses")
        ring = s.grace_ring
        QTest.mouseClick(
            ring, Qt.MouseButton.LeftButton, pos=ring.rect().center()
        )
        self.assertTrue(ring.editor.isVisible())
        QTest.keyClicks(ring.editor, "0")
        QTest.keyClick(ring.editor, Qt.Key.Key_Return)
        self.assertEqual(s.model.rule.grace_seconds, 0)
        self.assertFalse(ring.editor.isVisible())
        QTest.mouseClick(
            ring, Qt.MouseButton.LeftButton, pos=ring.rect().center()
        )
        QTest.keyClicks(ring.editor, "121")
        QTest.keyClick(ring.editor, Qt.Key.Key_Return)
        self.assertEqual(ring.value, 0)
        self.assertTrue(ring.editor.isVisible())
        self.assertTrue(ring.input_error.isVisible())
        self.assertIn("0 and 120", ring.editor.accessibleDescription())
        s.languages.set_language("de")
        self.assertIn("zwischen 0 und 120", ring.input_error.text())
        self.assertEqual(
            ring.editor.accessibleDescription(), ring.input_error.text()
        )
        self.assertEqual(ring.editor.toolTip(), ring.input_error.text())
        s.languages.set_language("en")
        QTest.keyClicks(ring.editor, "120")
        self.assertFalse(ring.input_error.isVisible())
        s.languages.set_language("de")
        self.assertEqual(ring.editor.accessibleDescription(), "")
        self.assertEqual(ring.editor.toolTip(), "")
        s.languages.set_language("en")
        QTest.keyClick(ring.editor, Qt.Key.Key_Return)
        self.assertEqual(ring.value, 120)
        QTest.mouseClick(
            ring, Qt.MouseButton.LeftButton, pos=ring.rect().center()
        )
        ring.editor.setText("42")
        QTest.keyClick(ring.editor, Qt.Key.Key_Escape)
        self.assertEqual(ring.value, 120)
        self.assertFalse(ring.editor.isVisible())

    def test_ring_invalid_focus_loss_does_not_save_or_trap_focus(self) -> None:
        """
        Explain invalid input on blur without stealing another control.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("responses")
        self.app.processEvents()
        ring = s.grace_ring
        original = ring.value
        ring.open_editor()
        QTest.keyClicks(ring.editor, "121")
        s.rule_email.setFocus(Qt.FocusReason.TabFocusReason)
        self.app.processEvents()
        self.assertTrue(ring.input_error.isVisible())
        self.assertTrue(ring.editor.isVisible())
        self.assertFalse(ring.editor.hasFocus())
        self.assertTrue(s.rule_email.hasFocus())
        self.assertEqual(ring.value, original)
        self.assertEqual(s.model.rule.grace_seconds, original)
        ring.editor.setFocus()
        ring.editor.selectAll()
        QTest.keyClick(ring.editor, Qt.Key.Key_Backspace)
        QTest.keyClick(ring.editor, Qt.Key.Key_Return)
        self.assertTrue(ring.input_error.isVisible())
        QTest.keyClick(ring.editor, Qt.Key.Key_Escape)
        self.assertFalse(ring.input_error.isVisible())
        self.assertFalse(ring.editor.isVisible())
        self.assertEqual(ring.value, original)

    def test_hidden_countdown_stops_only_visual_timer(self) -> None:
        """
        Keep expiry and rendering time correct across hide and reopen.

        :return: None.
        :rtype: None
        """

        from unittest.mock import Mock

        s = self.controller
        s.model.save_rule(grace_seconds=5, email=False)
        clock = Mock()
        clock.elapsed.return_value = 0
        with patch.object(s, "countdown_clock", clock):
            s.model.simulate("usb")
            self.assertTrue(s.animation.isActive())
            s.hide()
            self.assertFalse(s.animation.isActive())
            self.assertTrue(s.model.timer.isActive())
            advance_countdown(s.model, 2)
            self.assertFalse(s.animation.isActive())
            clock.elapsed.return_value = 2100
            s.show()
            self.assertTrue(s.animation.isActive())
            self.assertAlmostEqual(s.countdown_ring.value, 2.9)
            clock.start.assert_called_once()
            s.hide()
            advance_countdown(s.model, 3)
            self.assertEqual(s.model.outcome, "critical")
            self.assertFalse(s.animation.isActive())
            s.show()
            self.assertFalse(s.animation.isActive())
            self.assertTrue(s.countdown_ring.completed)

    def test_email_dependent_controls_and_photo_snapshot(self) -> None:
        """
        Email-dependent controls follow the email setting, and event
        photos retain their snapshot.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("responses")
        s.rule_email.setChecked(False)
        self.assertTrue(s.email_settings.isVisible())
        self.assertFalse(s.rule_webcam.isVisible())
        s.rule_email.setChecked(True)
        self.assertTrue(s.email_settings.isVisible())
        self.assertTrue(s.rule_webcam.isVisible())
        with patch.object(s.session.camera, "request_permission"):
            s.rule_webcam.setChecked(True)
        self.assertTrue(s.model.rule.webcam)
        s.model.simulate("usb")
        snapshot = s.model.active_rule
        s.rule_webcam.setChecked(False)
        self.assertTrue(snapshot.webcam)
        self.assertFalse(s.model.rule.webcam)

    def test_outcome_close_and_pause_restore_semantic_state(self) -> None:
        """
        Closing an outcome or pausing protection restores the
        corresponding semantic state.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for outcome in ("critical", "defused"):
            for _ in range(3):
                QApplication.processEvents()
            s.model.simulate("usb")
            if outcome == "critical":
                for _ in range(s.model.countdown):
                    advance_countdown(s.model)
            else:
                s.model.defuse()
            s.refresh_status()
            self.assertTrue(s.message_box.isVisible())
            self.assertEqual(s.outcome_ack.text(), "")
            self.assertEqual(s.outcome_ack.property("symbol"), "close")
            QTest.mouseClick(s.outcome_ack, Qt.MouseButton.LeftButton)
            self.assertIsNone(s.model.outcome)
            self.assertFalse(s.message_box.isVisible())
            for _ in range(3):
                QApplication.processEvents()
            s.model.simulate("usb")
            if outcome == "critical":
                for _ in range(s.model.countdown):
                    advance_countdown(s.model)
            else:
                s.model.defuse()
            s.model.set_armed(False)
            if outcome == "critical":
                self.assertEqual(s.model.outcome, "critical")
                self.assertIn("Critical", s.status.text())
                s.acknowledge_outcome()
            else:
                self.assertNotIn("#ad3d3d", s.status.styleSheet())
                self.assertNotIn("#2f7152", s.status.styleSheet())
                self.assertIn("paused", s.status.text())
            s.model.set_armed(True)
        for _ in range(3):
            QApplication.processEvents()
        s.model.simulate("usb")
        self.assertIn("USB Storage", s.alarm_message.text())

    def test_alarm_device_names_are_always_plain_text(self) -> None:
        """
        Preserve warning text when a device name contains HTML markup.

        :return: None.
        :rtype: None
        """

        window = self.controller
        window.model.simulate("usb")
        from unittest.mock import PropertyMock

        with patch.object(
            type(window.model),
            "active_device",
            new_callable=PropertyMock,
            return_value="<b>Trusted device</b><!--",
        ):
            window.refresh()
        self.assertEqual(
            window.alarm_message.textFormat(), Qt.TextFormat.PlainText
        )
        self.assertIn("<b>Trusted device</b><!--", window.alarm_message.text())
        self.assertIn(
            "Unverified change detected", window.alarm_message.text()
        )

    def test_context_notice_and_icon_only_selected_state(self) -> None:
        """
        Context notices and selected controls communicate state without
        redundant text labels.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertFalse(s.notification.isVisible())
        s.set_notification("Helper unavailable", "settings")
        self.assertTrue(s.notification.isVisible())
        QTest.mouseClick(s.notification, Qt.MouseButton.LeftButton)
        self.assertTrue(s.boxes["settings"].isVisible())
        self.assertEqual(s.settings_context.text(), "Helper unavailable")
        active = s.settings_button.icon().pixmap(17, 17).toImage()
        QTest.mouseClick(s.settings_button, Qt.MouseButton.LeftButton)
        inactive = s.settings_button.icon().pixmap(17, 17).toImage()
        self.assertNotEqual(active, inactive)
        self.assertFalse(s.settings_button.property("feedback"))
        self.assertTrue(s.quit_button.icon().isNull())
        s.set_notification("")
        self.assertFalse(s.notification.isVisible())

    def test_long_notice_is_elided_without_widening_the_window(
        self,
    ) -> None:
        """
        Long notices keep the window width, end in an ellipsis, and
        expose the full text as a tooltip.

        :return: None.
        :rtype: None
        """

        s = self.controller
        width = s.width()
        text = "Helper self-test interrupted " * 6
        s.set_notification(text, "events")
        s.fit_main_window()
        self.app.processEvents()

        self.assertEqual(s.width(), width)
        self.assertEqual(s.notification.text(), text)
        self.assertTrue(s.notification.elided())
        self.assertTrue(s.notification._option().text.endswith("…"))
        position = s.notification.mapToGlobal(QPoint(4, 4))
        with patch(
            "presentation.components.controls.QToolTip.showText"
        ) as show:
            QApplication.sendEvent(
                s.notification,
                QHelpEvent(QEvent.Type.ToolTip, QPoint(4, 4), position),
            )
        show.assert_called_once_with(position, text, s.notification)
        s.set_notification("Saved", "settings")
        self.app.processEvents()
        self.assertFalse(s.notification.elided())

    def test_footer_icons_tint_on_hover_and_remain_tinted_while_open(
        self,
    ) -> None:
        """
        Footer icons tint on hover and retain their active tint while
        their page is open.

        :return: None.
        :rtype: None
        """

        s = self.controller
        theme = THEMES[s.theme]
        for key, button in (
            ("settings", s.settings_button),
            ("about", s.about_button),
        ):
            active = (
                icon(button.property("symbol"), theme.accent, 17)
                .pixmap(17, 17)
                .toImage()
            )
            inactive = (
                icon(button.property("symbol"), theme.muted, 17)
                .pixmap(17, 17)
                .toImage()
            )
            QApplication.sendEvent(button, QEvent(QEvent.Type.Enter))
            self.assertEqual(button.icon().pixmap(17, 17).toImage(), active)
            QApplication.sendEvent(button, QEvent(QEvent.Type.Leave))
            self.assertEqual(button.icon().pixmap(17, 17).toImage(), inactive)
            s.reveal_box(key)
            QApplication.sendEvent(button, QEvent(QEvent.Type.Leave))
            self.assertEqual(button.icon().pixmap(17, 17).toImage(), active)
            s.boxes[key].close()

    def test_popup_has_transparent_corners_and_one_painted_surface(
        self,
    ) -> None:
        """
        The popup has transparent corners and paints its surface only
        once.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("responses")
        for index in (0, list(THEMES).index("classic_dark")):
            s.change_theme(index)
            s.rule_action.showPopup()
            self.app.processEvents()
            popup = s.rule_action.view().window()
            self.assertTrue(
                popup.testAttribute(
                    Qt.WidgetAttribute.WA_TranslucentBackground
                )
            )
            self.assertFalse(popup.mask().contains(QPoint(0, 0)))
            image = popup.grab().toImage()
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
            self.assertEqual(
                image.pixelColor(popup.width() // 2, 3),
                QColor(THEMES[s.theme].card),
            )
            s.rule_action.hidePopup()

    def test_sensor_change_uses_navigation_monitor_icon(self) -> None:
        """
        Changing a sensor displays the navigation-monitor icon for the
        sensor status.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.set_sensor("USB", False)
        row = s.rows.index(len(s.model.events) - 1)
        option = QStyleOptionViewItem()
        option.rect = QRect(0, 0, 560, 70)
        option.state = QStyle.StateFlag.State_Enabled
        image = QImage(560, 70, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor("transparent"))
        painter = QPainter(image)
        try:
            with patch(
                "presentation.components.delegates.icon_pixmap",
                wraps=icon_pixmap,
            ) as draw_icon:
                s.event_list.itemDelegate().paint(
                    painter, option, s.event_list.model().index(row, 0)
                )
                self.assertEqual(draw_icon.call_args.args[0], "devices")
        finally:
            painter.end()

    def test_dev_mode_restores_tools_on_every_menu_click(self) -> None:
        """
        Developer tools remain available after each menu interaction in
        developer mode.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for enabled in (False, True):
            s.developer_mode = enabled
            s.boxes["developer"].hide()
            s.open_from_tray()
            self.assertEqual(s.boxes["developer"].isVisible(), enabled)
            s.boxes["developer"].hide()
            s.open_from_tray()
            self.assertEqual(s.boxes["developer"].isVisible(), enabled)
        s.model.simulate("usb")
        self.assertNotIn("Defuse now", s.alarm_message.text())

    def test_device_approval_groups_are_per_device_and_preserve_transitions(
        self,
    ) -> None:
        """
        Approval groups belong to individual devices and survive
        connection transitions.

        :return: None.
        :rtype: None
        """

        s = self.controller
        initial = len(s.model.events)
        now = datetime(2026, 11, 4, 19, 0)
        with patch("core.protection.model.datetime") as clock:
            clock.now.return_value = now
            s.model.set_trusted("DataTraveler", False)
            s.model.set_trusted("Magic Keyboard", False)
            clock.now.return_value += timedelta(seconds=5)
            s.model.set_trusted("DataTraveler", True)
            s.model.set_trusted("Magic Keyboard", True)
        self.assertEqual(len(s.model.events), initial + 2)
        for event, device in zip(
            s.model.events[-2:],
            ("DataTraveler", "Magic Keyboard"),
            strict=True,
        ):
            self.assertEqual(event.category, "approvals")
            self.assertEqual(event.device, device)
            self.assertEqual(event.time, now)
            self.assertEqual(event.end_time, now + timedelta(seconds=5))
            self.assertEqual(
                [value for _, _, value in event.changes],
                ["Approval revoked", "Approved"],
            )
            details = s.event_details(event)
            self.assertIn(device, details)
            self.assertIn("Protection at the time: active", details)
            self.assertNotIn("Lock screen", details)
            self.assertNotIn("Defuse period", details)
            self.assertIsNone(event.rule)
        s.model.set_armed(False)
        s.model.set_trusted("DataTraveler", False)
        self.assertEqual(len(s.model.events), initial + 4)
        self.assertIn(
            "Protection at the time: paused",
            s.event_details(s.model.events[-1]),
        )
        self.assertEqual(len(s.model.events[-1].changes), 1)

    def test_approval_group_keeps_expansion_and_distinct_device_rows(
        self,
    ) -> None:
        """
        Replacing approval groups preserves expansion and distinct rows
        for each device.

        :return: None.
        :rtype: None
        """

        s = self.controller
        now = datetime(2026, 11, 4, 19, 0)
        with patch("core.protection.model.datetime") as clock:
            clock.now.return_value = now
            s.model.set_trusted("DataTraveler", False)
            s.model.set_trusted("Magic Keyboard", False)
            s.reveal_box("events")
            s.selected = len(s.model.events) - 2
            s.refresh_events()
            s.show_detail()
            item = s.event_list.currentItem()
            s.model.set_trusted("DataTraveler", True)
        self.assertIs(s.event_list.currentItem(), item)
        self.assertIs(s.expanded_event, s.model.events[-2])
        self.assertEqual(s.event_list.count(), len(s.model.events))
        self.assertEqual(
            {
                s.event_list.item(row).data(Qt.ItemDataRole.UserRole).device
                for row in (0, 1)
            },
            {"Magic Keyboard", "DataTraveler"},
        )
        self.assertIn("Approved", s.event_details(s.expanded_event))

    def test_device_activity_details_are_compact_and_profiles_are_absent(
        self,
    ) -> None:
        """
        Device activity details stay compact and do not expose device
        profiles.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertNotIn("Profil", s.event_details(s.model.events[0]))
        self.assertNotIn("Unterwegs", s.note.text())
        for armed in (True, False):
            s.model.set_armed(armed)
            s.model.simulate("trusted_usb")
            details = s.event_details(s.model.events[-1])
            self.assertIn(
                f"Protection at the time: {'active' if armed else 'paused'}",
                details,
            )
            for value in (
                "Lock screen",
                "Defuse period",
                "Email",
                "Einstellungen zum",
            ):
                self.assertNotIn(value, details)
        s.model.set_armed(True)
        s.model.simulate("usb")
        self.assertTrue(s.model.events[-1].alert)
        self.assertIn(
            "Protection at the time: active",
            s.event_details(s.model.events[-1]),
        )
        self.assertNotIn("Lock screen", s.event_details(s.model.events[-1]))

    def test_pause_keeps_main_window_height_and_content_origin_stable(
        self,
    ) -> None:
        """
        Pausing protection leaves the main-window height and content
        origin unchanged.

        :return: None.
        :rtype: None
        """

        s = self.controller
        QTest.qWait(30)
        geometry = (
            s.height(),
            s.drag_title.y(),
            s.status.y(),
            s.reaction_summary.y(),
        )
        note_height = s.note.sizeHint().height()
        for _ in range(3):
            QTest.mouseClick(s.pause, Qt.MouseButton.LeftButton)
            QTest.qWait(30)
            self.assertEqual(
                (
                    s.height(),
                    s.drag_title.y(),
                    s.status.y(),
                    s.reaction_summary.y(),
                ),
                geometry,
            )
            self.assertEqual(s.note.sizeHint().height(), note_height)

    def test_resume_sensor_acquisition_keeps_main_geometry_stable(
        self,
    ) -> None:
        """
        Keep real geometry stable through transient sensor states.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for language in ("en", "de"):
            s.languages.set_language(language)
            s.model.observed_sensors.update(s.model.sensors)
            s.model.observation_baselines.update(s.model.sensors)
            s.model.observation_failures.clear()
            s.model.set_armed(False)
            self.app.processEvents()
            s.fit_main_window()
            expected = (
                s.size(),
                s.status.mapTo(s, QPoint()),
                s.note.mapTo(s, QPoint()),
                s.reaction_summary.mapTo(s, QPoint()),
            )
            s.pause.click()
            s.model.observation_baselines.clear()
            s.model.observation_failures.add("Wi-Fi")
            for ready in (False, True):
                if ready:
                    s.model.observation_failures.clear()
                    s.model.observation_baselines.update(s.model.sensors)
                s.model.changed.emit()
                self.app.processEvents()
                s.fit_main_window()
                self.assertEqual(
                    (
                        s.size(),
                        s.status.mapTo(s, QPoint()),
                        s.note.mapTo(s, QPoint()),
                        s.reaction_summary.mapTo(s, QPoint()),
                    ),
                    expected,
                )
                self.assertEqual(
                    s.note.height(), 2 * s.note.fontMetrics().lineSpacing()
                )
                self.assertEqual(s.note.toolTip(), "")

    def test_initial_setup_hint_can_expand_without_eliding(self) -> None:
        """
        Keep the full first-run instructions outside the compact limit.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            window.model.setup_required = True
            window.model.set_armed(False)
            window.show()
            for language in ("en", "de"):
                window.languages.set_language(language)
                self.app.processEvents()
                window.fit_main_window()
                self.assertTrue(window.model.setup_required)
                self.assertTrue(window.note.wordWrap())
                self.assertFalse(window.note.property("elide"))
                self.assertEqual(window.note.maximumHeight(), 16777215)
                self.assertGreaterEqual(
                    window.note.height(),
                    window.note.heightForWidth(window.note.width()),
                )
        finally:
            window.close()
            window.deleteLater()

    def test_sensor_motion_follows_confirmed_changes_and_retargets(
        self,
    ) -> None:
        """
        Animate only committed sensor states and preserve interruption.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QAbstractAnimation

        s = self.controller
        s.reveal_box("sensors")
        self.app.processEvents()
        tile = s.sensor_controls["USB"]
        with patch(
            "presentation.components.sensor_tile.motion_enabled",
            return_value=True,
        ):
            with patch.object(s.model, "request_sensor_change") as request:
                tile.click()
            request.assert_called_once_with("USB", False)
            self.assertTrue(tile.isChecked())
            self.assertEqual(tile._switch_position, 1.0)
            self.assertEqual(
                tile._animation.state(), QAbstractAnimation.State.Stopped
            )
            s.model.set_sensor("USB", False)
            self.assertFalse(tile.isChecked())
            self.assertEqual(tile._switch_position, 1.0)
            tile._animation.setCurrentTime(100)
            middle = tile._switch_position
            self.assertGreater(middle, 0.0)
            self.assertLess(middle, 1.0)
            s.refresh()
            self.assertEqual(tile._switch_position, middle)
            s.model.set_sensor("USB", True)
            self.assertTrue(tile.isChecked())
            self.assertEqual(tile._switch_start, middle)
            self.assertEqual(tile._icon_phase, 0.0)
            tile._animation.setCurrentTime(100)
            self.assertGreater(tile._switch_position, middle)
            self.assertGreater(tile._icon_phase, 0.0)
            self.assertLess(tile._icon_phase, 1.0)
            animated = tile.grab().toImage()
            tile._animation.setCurrentTime(tile._animation.duration())
            self.assertEqual(tile._switch_position, 1.0)
            self.assertEqual(tile._icon_phase, 1.0)
            self.assertNotEqual(animated, tile.grab().toImage())

    def test_sensor_motion_respects_visibility_and_reduce_motion(
        self,
    ) -> None:
        """
        Settle animations when hidden or motion is disabled.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QAbstractAnimation

        s = self.controller
        s.reveal_box("sensors")
        self.app.processEvents()
        tile = s.sensor_controls["USB"]
        with patch(
            "presentation.components.sensor_tile.motion_enabled",
            return_value=True,
        ) as motion:
            s.model.set_sensor("USB", False)
            self.assertEqual(
                tile._animation.state(), QAbstractAnimation.State.Running
            )
            motion.return_value = False
            tile._animation.setCurrentTime(50)
            self.assertEqual(tile._switch_position, 0.0)
            self.assertEqual(
                tile._animation.state(), QAbstractAnimation.State.Stopped
            )
            s.model.set_sensor("USB", True)
            self.assertEqual(tile._switch_position, 1.0)
            self.assertEqual(tile._icon_phase, 1.0)
            motion.return_value = True
            s.model.set_sensor("USB", False)
            s.boxes["sensors"].hide()
            self.assertEqual(tile._switch_position, 0.0)
            self.assertEqual(
                tile._animation.state(), QAbstractAnimation.State.Stopped
            )
            s.model.set_sensor("USB", True)
            self.assertEqual(tile._switch_position, 1.0)
            self.assertEqual(tile._icon_phase, 1.0)
            self.assertEqual(
                tile._animation.state(), QAbstractAnimation.State.Stopped
            )

    def test_each_sensor_icon_animates_only_after_activation(self) -> None:
        """
        Render distinct icon frames and stop them on deactivation.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("sensors")
        self.app.processEvents()
        with patch(
            "presentation.components.sensor_tile.motion_enabled",
            return_value=True,
        ):
            for sensor in ("USB", "Bluetooth", "Wi-Fi", "Power"):
                with self.subTest(sensor=sensor):
                    tile = s.sensor_controls[sensor]
                    s.model.set_sensor(sensor, False)
                    self.assertEqual(tile._icon_phase, 1.0)
                    s.model.set_sensor(sensor, True)
                    self.assertEqual(tile._icon_phase, 0.0)
                    frames = []
                    for fraction in (0.22, 0.7, 1.0):
                        tile._animation.setCurrentTime(
                            round(tile._animation.duration() * fraction)
                        )
                        frames.append(
                            tile.grab().toImage().copy(16, 17, 24, 24)
                        )
                    self.assertNotEqual(frames[0], frames[1])
                    self.assertNotEqual(frames[1], frames[2])
                    s.model.set_sensor(sensor, False)
                    s.model.set_sensor(sensor, True)
                    tile._animation.setCurrentTime(100)
                    self.assertLess(tile._icon_phase, 1.0)
                    s.model.set_sensor(sensor, False)
                    self.assertEqual(tile._icon_phase, 1.0)

    def test_sensor_icon_reveal_starts_with_inactive_color(self) -> None:
        """
        Preserve the inactive icon color until the accent reveals it.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("sensors")
        self.app.processEvents()
        with (
            patch(
                "presentation.components.sensor_tile.motion_enabled",
                return_value=True,
            ),
            patch.object(s.model, "observation_state", return_value="ready"),
        ):
            for theme in ("default_light", "default_dark"):
                s.change_theme(list(THEMES).index(theme))
                for sensor in ("USB", "Bluetooth", "Wi-Fi", "Power"):
                    with self.subTest(theme=theme, sensor=sensor):
                        tile = s.sensor_controls[sensor]
                        s.model.set_sensor(sensor, False)
                        s.model.set_sensor(sensor, True)
                        tile._animation.setCurrentTime(0)
                        start = tile.grab().toImage().copy(16, 17, 24, 24)
                        tile._animation.setCurrentTime(
                            tile._animation.duration()
                        )
                        with patch.object(
                            tile,
                            "_observation_color",
                            return_value=THEMES[theme].muted,
                        ):
                            inactive_color = (
                                tile.grab().toImage().copy(16, 17, 24, 24)
                            )
                        self.assertEqual(start, inactive_color)
                        self.assertNotEqual(
                            start, tile.grab().toImage().copy(16, 17, 24, 24)
                        )

    def test_sensor_icon_motion_preserves_observation_warning_colors(
        self,
    ) -> None:
        """
        Keep waiting and unavailable colors visible during activation.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("sensors")
        self.app.processEvents()
        tile = s.sensor_controls["USB"]
        with patch(
            "presentation.components.sensor_tile.motion_enabled",
            return_value=True,
        ):
            for state in ("waiting", "unavailable"):
                with (
                    self.subTest(state=state),
                    patch.object(
                        s.model, "observation_state", return_value=state
                    ),
                ):
                    s.model.set_sensor("USB", False)
                    s.model.set_sensor("USB", True)
                    tile._animation.setCurrentTime(0)
                    start = tile.grab().toImage().copy(16, 17, 24, 24)
                    tile._animation.setCurrentTime(tile._animation.duration())
                    self.assertEqual(
                        start, tile.grab().toImage().copy(16, 17, 24, 24)
                    )

    def test_sensor_status_motion_tracks_live_state_without_stale_text(
        self,
    ) -> None:
        """
        Animate routine status updates while exposing current semantics.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QAbstractAnimation

        s = self.controller
        s.reveal_box("sensors")
        self.app.processEvents()
        tile = s.sensor_controls["USB"]
        with patch(
            "presentation.components.sensor_tile.motion_enabled",
            return_value=True,
        ):
            s.model.observed_sensors.add("USB")
            s.model.observation_baselines.discard("USB")
            s.model.changed.emit()
            self.assertEqual(tile.observation_text(), "Fetching data…")
            self.assertIn("Fetching data", tile.accessibleDescription())
            self.assertTrue(tile._loading_timer.isActive())
            tile._loading_timer.timeout.emit()
            self.assertEqual(tile._status_phase, 0.0)
            start = tile.grab().toImage().copy(16, 75, 180, 25)
            tile._status_animation.setCurrentTime(60)
            phase = tile._status_phase
            self.assertGreater(phase, 0)
            self.assertLess(phase, 1)
            self.assertNotEqual(
                start, tile.grab().toImage().copy(16, 75, 180, 25)
            )
            s.refresh()
            self.assertEqual(tile._status_phase, phase)

            s.model.observation_baselines.add("USB")
            s.model.changed.emit()
            self.assertEqual(tile.observation_text(), "● Monitored")
            self.assertIn("Monitored", tile.accessibleDescription())
            self.assertEqual(tile._status_phase, 0.0)
            tile._status_animation.setCurrentTime(60)
            s.model.set_sensor("USB", False)
            self.assertEqual(tile.observation_text(), "○ Excluded")
            self.assertIn("Excluded", tile.accessibleDescription())
            self.assertEqual(tile._status_phase, 0.0)
            tile._status_animation.setCurrentTime(
                tile._status_animation.duration()
            )
            self.assertEqual(tile._status_phase, 1.0)
            self.assertEqual(
                tile._status_animation.state(),
                QAbstractAnimation.State.Stopped,
            )
            s.model.set_sensor("USB", True)
            s.model.observation_failures.add("USB")
            s.model.changed.emit()
            self.assertEqual(tile.observation_text(), "Unavailable")
            self.assertIn("Unavailable", tile.accessibleDescription())
            self.assertEqual(tile._status_phase, 1.0)
            self.assertEqual(
                tile._status_animation.state(),
                QAbstractAnimation.State.Stopped,
            )
            s.model.observation_failures.discard("USB")
            s.model.changed.emit()
            self.assertEqual(tile._status_phase, 1.0)

    def test_sensor_tiles_delay_loading_independently(self) -> None:
        """
        Delay only visible loading text, not failure or accessibility.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("sensors")
        s.model.observed_sensors.update(s.model.sensors)
        s.model.observation_baselines.update(s.model.sensors)
        s.model.observation_failures.clear()
        s.model.changed.emit()
        usb = s.sensor_controls["USB"]
        wifi = s.sensor_controls["Wi-Fi"]
        s.model.observation_baselines.discard("USB")
        s.model.changed.emit()
        self.assertTrue(usb._loading_timer.isActive())
        self.assertEqual(usb._loading_timer.interval(), 1500)
        self.assertFalse(usb._loading_visible)
        self.assertIn("Fetching data", usb.accessibleDescription())
        self.assertFalse(wifi._loading_timer.isActive())
        s.model.observation_baselines.add("USB")
        s.model.changed.emit()
        self.assertFalse(usb._loading_timer.isActive())
        usb._loading_timer.timeout.emit()
        self.assertFalse(usb._loading_visible)

    def test_sensor_tile_loading_delay_uses_independent_elapsed_time(
        self,
    ) -> None:
        """
        Show each loading label only after its own delay.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("sensors")
        s.model.observed_sensors.update(s.model.sensors)
        s.model.observation_baselines.update(s.model.sensors)
        s.model.observation_failures.clear()
        s.model.changed.emit()
        usb = s.sensor_controls["USB"]
        wifi = s.sensor_controls["Wi-Fi"]
        with patch(
            "presentation.components.sensor_tile.motion_enabled",
            return_value=False,
        ):
            s.model.observation_baselines.discard("USB")
            s.model.changed.emit()
            blank = usb.grab().toImage().copy(16, 75, 180, 25)
            QTest.qWait(1100)
            self.assertFalse(usb._loading_visible)
            s.model.observation_baselines.discard("Wi-Fi")
            s.model.changed.emit()
            QTest.qWait(600)
            self.assertTrue(usb._loading_visible)
            self.assertFalse(wifi._loading_visible)
            self.assertNotEqual(
                blank, usb.grab().toImage().copy(16, 75, 180, 25)
            )
            QTest.qWait(1100)
            self.assertTrue(wifi._loading_visible)

        s.model.observation_baselines.discard("USB")
        s.model.changed.emit()
        usb._loading_timer.timeout.emit()
        self.assertTrue(usb._loading_visible)
        s.model.observation_failures.add("USB")
        s.model.changed.emit()
        self.assertEqual(usb.observation_text(), "Unavailable")
        self.assertFalse(usb._loading_visible)
        self.assertFalse(usb._loading_timer.isActive())
        s.model.observation_failures.clear()
        s.model.changed.emit()
        self.assertTrue(usb._loading_timer.isActive())
        s.model.set_sensor("USB", False)
        self.assertEqual(usb.observation_text(), "○ Excluded")
        self.assertFalse(usb._loading_timer.isActive())
        usb._loading_timer.timeout.emit()
        self.assertFalse(usb._loading_visible)

    def test_sensor_status_motion_respects_visibility_language_and_settings(
        self,
    ) -> None:
        """
        Stop decorative work when hidden or reduced motion is enabled.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QAbstractAnimation

        s = self.controller
        s.reveal_box("sensors")
        self.app.processEvents()
        tile = s.sensor_controls["USB"]
        with patch(
            "presentation.components.sensor_tile.motion_enabled",
            return_value=True,
        ) as motion:
            s.model.set_sensor("USB", False)
            tile._status_animation.setCurrentTime(50)
            phase = tile._status_phase
            s.languages.set_language("de")
            self.assertEqual(tile._status_phase, phase)
            self.assertIn("Ausgenommen", tile.accessibleDescription())
            motion.return_value = False
            tile._status_animation.setCurrentTime(80)
            self.assertEqual(tile._status_phase, 1.0)
            self.assertEqual(
                tile._status_animation.state(),
                QAbstractAnimation.State.Stopped,
            )
            s.model.set_sensor("USB", True)
            self.assertEqual(tile._status_phase, 1.0)
            motion.return_value = True
            s.model.set_sensor("USB", False)
            self.assertEqual(
                tile._status_animation.state(),
                QAbstractAnimation.State.Running,
            )
            s.boxes["sensors"].hide()
            self.assertEqual(tile._status_phase, 1.0)
            self.assertEqual(
                tile._status_animation.state(),
                QAbstractAnimation.State.Stopped,
            )
            s.model.set_sensor("USB", True)
            self.assertEqual(tile._status_phase, 1.0)

    def test_sensor_status_fades_without_moving_glyphs(self) -> None:
        """
        Blend status pixels in place while keeping text visible.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("sensors")
        self.app.processEvents()
        tile = s.sensor_controls["USB"]
        for theme in ("default_light", "default_dark"):
            with self.subTest(theme=theme):
                s.change_theme(list(THEMES).index(theme))
                tile._status_phase = 0.0
                faded = tile.grab().toImage().copy(16, 75, 180, 25)
                tile._status_phase = 1.0
                full = tile.grab().toImage().copy(16, 75, 180, 25)
                background = full.pixelColor(179, 24)
                changed = 0
                for y in range(full.height()):
                    for x in range(full.width()):
                        before = faded.pixelColor(x, y)
                        after = full.pixelColor(x, y)
                        if before != after:
                            changed += 1
                        for start, end, surface in zip(
                            before.getRgb()[:3],
                            after.getRgb()[:3],
                            background.getRgb()[:3],
                        ):
                            self.assertLessEqual(
                                abs(start - (0.75 * end + 0.25 * surface)),
                                3,
                            )
                self.assertGreater(changed, 0)

    def test_sensor_panel_geometry_survives_toggle_and_reacquisition(
        self,
    ) -> None:
        """
        Keep panel bounds, tile positions and bottom gap stable.

        :return: None.
        :rtype: None
        """

        s = self.controller
        panel = s.boxes["sensors"]
        s.model.observed_sensors.update(s.model.sensors)
        s.model.observation_baselines.update(s.model.sensors)
        for language in ("en", "de"):
            s.languages.set_language(language)
            for failed in (False, True):
                with self.subTest(language=language, failed=failed):
                    s.model.observation_failures.clear()
                    if failed:
                        s.model.observation_failures.add("Wi-Fi")
                    s.model.changed.emit()
                    s.reveal_box("sensors")
                    self.app.processEvents()
                    s.fit_main_window()
                    self.app.processEvents()
                    expected_size = panel.size()
                    expected_tiles = {
                        name: tile.mapTo(panel, QPoint())
                        for name, tile in s.sensor_controls.items()
                    }
                    power = s.sensor_controls["Power"]
                    expected_gap = (
                        panel.height()
                        - power.mapTo(panel, QPoint(0, power.height())).y()
                    )
                    for phase in ("excluded", "waiting", "ready"):
                        if phase == "ready":
                            s.model.observation_baselines.add("Power")
                            s.model.changed.emit()
                        else:
                            power.click()
                        self.assertEqual(
                            s.model.observation_state("Power"), phase
                        )
                        for _ in range(3):
                            self.app.processEvents()
                            s.fit_main_window()
                            self.app.processEvents()
                            self.assertEqual(panel.size(), expected_size)
                            self.assertEqual(
                                {
                                    name: tile.mapTo(panel, QPoint())
                                    for name, tile in s.sensor_controls.items()
                                },
                                expected_tiles,
                            )
                            self.assertEqual(
                                panel.height()
                                - power.mapTo(
                                    panel, QPoint(0, power.height())
                                ).y(),
                                expected_gap,
                            )
                    self.assertLess(
                        s.sensor_status_note.mapTo(panel, QPoint()).y(),
                        min(point.y() for point in expected_tiles.values()),
                    )

    def test_sensor_tile_elides_long_text_and_grows_with_font(self) -> None:
        """
        Preserve full tooltip details while bounding painted text.

        :return: None.
        :rtype: None
        """

        from PySide6.QtGui import QFontMetrics

        window = self.controller
        tile = window.sensor_controls["USB"]
        tile.description = "A deliberately very long sensor description " * 4
        window.refresh()
        self.assertIn(tile.description, tile.toolTip())
        self.assertIn(tile.description, tile.accessibleDescription())
        tile.setStyleSheet("font-size: 30pt;")
        self.assertGreater(tile.minimumHeight(), 112)
        tile.resize(180, tile.minimumHeight())
        calls: list[tuple[str, int, str]] = []
        original_elide = QFontMetrics.elidedText

        def elide(
            metrics: QFontMetrics,
            text: str,
            mode: Qt.TextElideMode,
            width: int,
        ) -> str:
            """
            Record rendered text and its available width.

            :param metrics: Painter font metrics.
            :type metrics: QFontMetrics
            :param text: Unabridged text.
            :type text: str
            :param mode: Elision direction.
            :type mode: Qt.TextElideMode
            :param width: Available logical width.
            :type width: int
            :return: Elided text.
            :rtype: str
            """

            result = original_elide(metrics, text, mode, width)
            calls.append((text, width, result))
            return result

        with patch.object(QFontMetrics, "elidedText", elide):
            tile.grab()
        self.assertGreaterEqual(len(calls), 3)
        self.assertTrue(
            any(
                text == tile.description and result != text
                for text, _, result in calls
            )
        )

    def test_device_row_handles_long_labels_and_larger_font(self) -> None:
        """
        Keep full device details accessible without forcing row width.

        :return: None.
        :rtype: None
        """

        from PySide6.QtWidgets import QSizePolicy

        from core.protection.model import Device
        from presentation.i18n import plain_tooltip
        from presentation.pages.devices import add_device_row

        window = self.controller
        name = "Synthetic device with a very long name " * 8
        description = "Long device description " * 8
        add_device_row(window, name, Device(name, "USB", description, True))
        row = window.device_rows[name]
        labels = [
            label
            for label in row.findChildren(QLabel)
            if label.property("elide")
        ]
        self.assertEqual(len(labels), 2)
        self.assertEqual(labels[0].toolTip(), plain_tooltip(name))
        self.assertEqual(
            labels[1].toolTip(), plain_tooltip(f"USB · {description}")
        )
        self.assertEqual(labels[0].accessibleDescription(), name)
        for label in labels:
            label.setStyleSheet("font-size: 28pt;")
        row.layout().activate()
        self.assertGreater(row.sizeHint().height(), 62)
        self.assertEqual(
            labels[0].sizePolicy().horizontalPolicy(),
            QSizePolicy.Policy.Ignored,
        )

    def test_sensor_loading_is_neutral_but_failure_is_immediate(
        self,
    ) -> None:
        """
        Distinguish ordinary acquisition from confirmed unavailability.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QAbstractAnimation, QVariantAnimation

        from presentation.components.motion import FadingSnapshot

        s = self.controller
        s.model.observed_sensors.update(s.model.sensors)
        s.model.observation_baselines.update(s.model.sensors)
        s.model.set_sensor("Power", False)
        s.model.set_sensor("Power", True)
        self.assertEqual(s.model.status, "Loading sensor data")
        self.assertEqual(s.status.text(), "Protection active")
        s.status_loading_timer.timeout.emit()
        self.assertEqual(s.status.text(), "Loading sensor data")
        self.assertIn("Fetching sensor data: Power", s.note.text())
        self.assertEqual(
            s.sensor_controls["Power"].observation_text(), "Fetching data…"
        )
        animation = s.status.findChild(QVariantAnimation, "feedbackColor")
        assert animation is not None
        self.assertEqual(animation.endValue(), QColor(THEMES[s.theme].muted))
        for label in (s.status, s.note):
            self.assertIsNone(label.findChild(FadingSnapshot))
        s.model.observation_failures.add("Power")
        s.model.changed.emit()
        self.assertEqual(s.status.text(), "Monitoring incomplete")
        self.assertIn("Sensor unavailable: Power", s.note.text())
        self.assertEqual(animation.state(), QAbstractAnimation.State.Stopped)
        self.assertEqual(
            s.status.palette().color(QPalette.ColorRole.WindowText),
            QColor("#9a7138"),
        )
        s.model.observation_failures.clear()
        s.model.changed.emit()
        s.status_loading_timer.timeout.emit()
        self.assertEqual(s.status.text(), "Loading sensor data")
        animation.setCurrentTime(180)
        self.assertEqual(
            s.status.palette().color(QPalette.ColorRole.WindowText),
            QColor(THEMES[s.theme].muted),
        )
        s.model.observation_baselines.add("Power")
        s.model.changed.emit()
        animation.setCurrentTime(180)
        self.assertEqual(s.status.text(), "Protection active")
        self.assertEqual(
            s.status.palette().color(QPalette.ColorRole.WindowText),
            QColor(THEMES[s.theme].accent),
        )

    def test_panel_transitions_and_alarm_cancels_fade(
        self,
    ) -> None:
        """
        Slide panels in and out without delaying alarm visibility.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QAbstractAnimation, QPropertyAnimation

        s = self.controller
        with patch(
            "presentation.components.motion.QApplication.platformName",
            return_value="xcb",
        ):
            s.hide()
            s.show()
            main = s.findChild(QPropertyAnimation, "windowReveal")
            assert main is not None
            s.reveal_box("sensors")
            panel = s.boxes["sensors"]
            animation = panel.findChild(QPropertyAnimation, "windowReveal")
            assert animation is not None
            animation.setCurrentTime(75)
            panel.close()
            origin = panel.pos()
            self.assertEqual(panel.windowOpacity(), 1)
            self.assertTrue(panel.isVisible())
            self.assertFalse(s.box_open("sensors"))
            self.assertFalse(s.open_buttons["sensors"].isChecked())
            animation.setCurrentTime(animation.duration())
            self.assertFalse(panel.isVisible())
            self.assertEqual(panel.windowOpacity(), 1)
            self.assertEqual(panel.pos(), origin)
            self.assertEqual(
                animation.state(), QAbstractAnimation.State.Stopped
            )
            s.reveal_box("sensors")
            s.reveal_box("devices")
            self.assertTrue(panel.isVisible())
            s.reveal_box("sensors")
            self.assertTrue(s.box_open("sensors"))
            s.model.simulate("usb")
            for widget, fade in ((s, main), (panel, animation)):
                self.assertEqual(widget.windowOpacity(), 1)
                self.assertEqual(
                    fade.state(), QAbstractAnimation.State.Stopped
                )
            s.reveal_box("devices")
            self.assertEqual(s.boxes["devices"].windowOpacity(), 1)
            for fade in s.boxes["devices"].findChildren(QPropertyAnimation):
                self.assertEqual(
                    fade.state(), QAbstractAnimation.State.Stopped
                )

    def test_quick_resume_has_no_intermediate_main_status(self) -> None:
        """
        Keep normal armed text and color through brief reacquisition.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QVariantAnimation

        s = self.controller
        s.model.observed_sensors.update(s.model.sensors)
        s.model.observation_baselines.update(s.model.sensors)
        for language in ("en", "de"):
            s.languages.set_language(language)
            s.model.changed.emit()
            expected_title = s.status.text()
            expected_note = s.note.text()
            s.model.set_armed(False)
            s.pause.click()
            self.assertTrue(s.model.observation_pending)
            self.assertEqual(s.status.text(), expected_title)
            self.assertEqual(s.note.text(), expected_note)
            self.assertEqual(s.status.toolTip(), "")
            self.assertIn("USB", s.status.accessibleDescription())
            self.assertEqual(
                s.sensor_controls["USB"].observation_text(),
                translate("swiftGuard", "Fetching data…"),
            )
            self.assertTrue(s.status_loading_timer.isActive())
            self.assertEqual(s.status_loading_timer.interval(), 800)
            color = s.status.findChild(QVariantAnimation, "feedbackColor")
            assert color is not None
            self.assertEqual(color.endValue(), QColor(THEMES[s.theme].accent))
            for _ in range(3):
                s.refresh_status()
            self.assertFalse(s.status_loading_visible)
            s.model.observation_baselines.update(s.model.sensors)
            s.model.changed.emit()
            self.assertFalse(s.status_loading_timer.isActive())
            self.assertEqual(s.status.text(), expected_title)
            self.assertEqual(s.note.text(), expected_note)

    def test_sustained_loading_and_failures_bypass_brief_grace(self) -> None:
        """
        Reveal sustained loading once and failures without delay.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.observed_sensors.update(s.model.sensors)
        s.model.observation_baselines.clear()
        s.model.changed.emit()
        self.assertEqual(s.status.text(), "Protection active")
        s.status_loading_timer.timeout.emit()
        self.assertEqual(s.status.text(), "Loading sensor data")
        self.assertIn("Fetching sensor data", s.note.text())
        self.assertFalse(s.status_loading_timer.isActive())
        s.refresh_status()
        self.assertTrue(s.status_loading_visible)
        self.assertFalse(s.status_loading_timer.isActive())
        s.model.set_armed(False)
        self.assertFalse(s.status_loading_visible)
        s.model.set_armed(True)
        self.assertEqual(s.status.text(), "Protection active")
        s.model.observation_failures.add("USB")
        s.model.changed.emit()
        self.assertEqual(s.status.text(), "Monitoring incomplete")
        self.assertIn("Sensor unavailable: USB", s.note.text())
        self.assertFalse(s.status_loading_timer.isActive())
        self.assertFalse(s.status_loading_visible)

    def test_protection_tooltip_tracks_action_and_language(self) -> None:
        """
        Explain pausing and resuming without mislabeling other actions.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for language, pause_tip, resume_tip in (
            (
                "en",
                "Pause monitoring; changes will not trigger an alarm",
                "Resume monitoring the selected sensors for changes",
            ),
            (
                "de",
                "Überwachung pausieren; Änderungen lösen keinen Alarm aus",
                "Ausgewählte Sensoren wieder auf Änderungen überwachen",
            ),
        ):
            s.languages.set_language(language)
            self.assertEqual(s.pause.toolTip(), pause_tip)
            s.model.set_armed(False)
            self.assertEqual(s.pause.toolTip(), resume_tip)
            s.model.set_armed(True)
            s.model.simulate("usb")
            self.assertEqual(s.pause.toolTip(), "")
            s.model.defuse()
            s.acknowledge_outcome()
        s.model.set_armed(False)
        s.languages.set_language("en")
        self.assertEqual(
            s.pause.toolTip(),
            "Resume monitoring the selected sensors for changes",
        )
        s.languages.set_language("de")
        self.assertEqual(
            s.pause.toolTip(),
            "Ausgewählte Sensoren wieder auf Änderungen überwachen",
        )
        s.model.setup_required = True
        s.refresh_status()
        self.assertEqual(s.pause.toolTip(), "")

    def test_loading_grace_retires_on_pause_alarm_and_shutdown(self) -> None:
        """
        Never let a retired loading callback replace current state.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.observed_sensors.update(s.model.sensors)
        s.model.observation_baselines.clear()
        s.model.changed.emit()
        s.model.set_armed(False)
        self.assertFalse(s.status_loading_timer.isActive())
        s.status_loading_timer.timeout.emit()
        self.assertEqual(s.status.text(), "Protection paused")
        self.assertFalse(s.status_loading_visible)
        s.model.set_armed(True)
        s.model.simulate("usb")
        self.assertFalse(s.status_loading_timer.isActive())
        s.status_loading_timer.timeout.emit()
        self.assertEqual(s.status.text(), "Incident detected")
        self.assertFalse(s.status_loading_visible)
        s.model.defuse()
        s.acknowledge_outcome()
        self.assertTrue(s.status_loading_timer.isActive())
        s.shutdown_resources()
        self.assertFalse(s.status_loading_timer.isActive())
        with patch.object(s, "refresh_status") as refresh:
            s.status_loading_timer.timeout.emit()
        refresh.assert_not_called()

    def test_device_connection_fades_but_filtering_does_not(self) -> None:
        """
        Animate connection moves without replacing focused controls.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QPropertyAnimation

        s = self.controller
        s.reveal_box("devices")
        self.app.processEvents()
        name = "DataTraveler"
        row = s.device_rows[name]
        control = s.trust_controls[name]
        with patch("presentation.pages.devices.fade_device_row") as fade:
            s.device_search.setText(name)
            s.device_search.clear()
            s.refresh_devices()
            fade.assert_not_called()
        original = s.model.devices[name]
        s.model.devices[name] = replace(
            original, connected=not original.connected
        )
        s.model.changed.emit()
        self.app.processEvents()
        animation = row.findChild(QPropertyAnimation, "deviceConnectionFade")
        assert animation is not None
        animation.setCurrentTime(80)
        s.refresh_devices()
        self.assertEqual(animation.currentTime(), 80)
        self.assertIs(s.device_rows[name], row)
        self.assertIs(s.trust_controls[name], control)
        self.assertIs(
            row.parentWidget(),
            s.device_sections[not original.connected][0],
        )
        animation.setCurrentTime(160)
        self.assertIsNone(row.graphicsEffect())

    def test_alarm_text_bypasses_pending_status_fades(self) -> None:
        """
        Display alarms and countdown changes without stale decoration.

        :return: None.
        :rtype: None
        """

        from presentation.components.motion import FadingSnapshot

        s = self.controller
        s.model.set_armed(False)
        s.model.set_armed(True)
        s.model.simulate("usb")
        self.assertTrue(s.model.alarm)
        for label in (s.status, s.note):
            self.assertTrue(label.property("motionImmediate"))
            self.assertFalse(
                any(
                    snapshot.isVisible()
                    for snapshot in label.findChildren(FadingSnapshot)
                )
            )
        advance_countdown(s.model)
        self.assertIn(str(s.model.countdown), s.note.text())

    def test_notice_uses_icon_only_feedback_and_toggles_its_context(
        self,
    ) -> None:
        """
        Notice feedback uses an icon alone and toggles the notice's
        contextual content.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.set_notification("Update available", "settings")
        theme = THEMES[s.theme]
        active = icon("info", theme.accent, 17).pixmap(17, 17).toImage()
        inactive = icon("info", theme.muted, 17).pixmap(17, 17).toImage()
        QApplication.sendEvent(s.notification, QEvent(QEvent.Type.Enter))
        self.assertEqual(
            s.notification.icon().pixmap(17, 17).toImage(), active
        )
        self.assertEqual(
            s.notification.palette().color(QPalette.ColorRole.ButtonText),
            QColor(theme.accent),
        )
        QApplication.sendEvent(s.notification, QEvent(QEvent.Type.Leave))
        self.assertEqual(
            s.notification.icon().pixmap(17, 17).toImage(), inactive
        )
        self.assertEqual(
            s.notification.palette().color(QPalette.ColorRole.ButtonText),
            QColor(theme.muted),
        )
        QTest.mouseClick(s.notification, Qt.MouseButton.LeftButton)
        self.assertTrue(s.boxes["settings"].isVisible())
        self.assertTrue(s.notification.property("active"))
        self.assertFalse(s.notification.property("feedback"))
        QApplication.sendEvent(s.notification, QEvent(QEvent.Type.Leave))
        self.assertEqual(
            s.notification.icon().pixmap(17, 17).toImage(), active
        )
        QTest.mouseClick(s.notification, Qt.MouseButton.LeftButton)
        self.assertFalse(s.boxes["settings"].isVisible())
        self.assertFalse(s.notification.property("active"))

    def test_tray_toggle_hides_without_stopping_alarm_and_restores_developer(
        self,
    ) -> None:
        """
        Hiding the window from the tray preserves the alarm and restores
        the developer page.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.developer_mode = True
        with patch.object(
            QSystemTrayIcon, "isSystemTrayAvailable", return_value=True
        ):
            s.setup_tray()
        s.tray_anchor_timer.stop()
        s.model.simulate("usb")
        s.reveal_box("events")
        s.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
        self.assertFalse(s.isVisible())
        self.assertFalse(any(page.isVisible() for page in s.boxes.values()))
        self.assertTrue(s.model.timer.isActive())
        s.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
        self.assertTrue(s.isVisible())
        self.assertTrue(s.boxes["developer"].isVisible())
        self.assertFalse(s.boxes["events"].isVisible())
        self.assertTrue(s.model.timer.isActive())
        with (
            patch.object(
                s.tray, "geometry", return_value=QRect(100, 0, 25, 25)
            ),
            patch(
                "presentation.window.QCursor.pos", return_value=QPoint(110, 10)
            ),
        ):
            s.dismiss_from_outside()
            self.assertTrue(s.isVisible())

    def test_trackpad_scroll_uses_exact_pixel_delta(self) -> None:
        """
        Trackpad scrolling applies the exact pixel delta to the event
        list.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("events")
        for index in range(25):
            s.model.add_event(f"Ereignis {index}", "Details")
        self.app.processEvents()
        bar = s.event_list.verticalScrollBar()
        bar.setValue(70)
        event = QWheelEvent(
            QPointF(30, 30),
            QPointF(30, 30),
            QPoint(0, -7),
            QPoint(),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.ScrollUpdate,
            False,
        )
        QApplication.sendEvent(s.event_list.viewport(), event)
        self.assertEqual(bar.value(), 77)
        wheel = QWheelEvent(
            QPointF(30, 30),
            QPointF(30, 30),
            QPoint(),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(s.event_list.viewport(), wheel)
        animation = s.event_list.scroll_animation
        self.assertEqual(animation.endValue(), 137)
        animation.setCurrentTime(animation.duration())
        self.assertEqual(bar.value(), 137)

    def test_native_inside_click_does_not_dismiss_newly_opened_window(
        self,
    ) -> None:
        """
        Ignore global-monitor events inside a just-activated panel.

        :return: None.
        :rtype: None
        """

        window = self.controller
        window.show()
        window.dismiss_timer.start()
        with patch(
            "presentation.window.QCursor.pos",
            return_value=window.frameGeometry().center(),
        ):
            window.dismiss_from_outside()
        self.assertTrue(window.isVisible())
        self.assertFalse(window.dismiss_timer.isActive())
        window.dismiss_timer.start()
        window.open_from_tray()
        self.assertFalse(window.dismiss_timer.isActive())
        with patch(
            "presentation.window.QCursor.pos",
            return_value=QPoint(-10000, -10000),
        ):
            window.dismiss_from_outside()
        self.assertTrue(window.isVisible())  # No tray: preserve reachability.

    def test_dynamic_tray_states_and_native_highlight(self) -> None:
        """
        Tray imagery tracks protection states and preserves the native
        highlight.

        :return: None.
        :rtype: None
        """

        s = self.controller
        with patch.object(
            QSystemTrayIcon, "isSystemTrayAvailable", return_value=True
        ):
            s.setup_tray()
        s.tray_anchor_timer.stop()
        self.assertEqual(s.tray_symbol, "brand")
        s.model.simulate("usb")
        self.assertEqual(s.tray_symbol, "clock")
        countdown_image = (
            bytes(s.tray.item.button().image().TIFFRepresentation())
            if hasattr(s.tray, "item")
            else None
        )
        for _ in range(s.model.countdown - 1):
            advance_countdown(s.model)
        advance_countdown(s.model)
        self.assertEqual(s.tray_symbol, "alert")
        if countdown_image is not None:
            self.assertNotEqual(
                countdown_image,
                bytes(s.tray.item.button().image().TIFFRepresentation()),
            )
        from presentation.styling.icons import icon

        alert_image = icon("alert").pixmap(QSize(36, 36), 1.0).toImage()
        self.assertGreater(alert_image.pixelColor(18, 25).alpha(), 0)
        for _ in range(3):
            QApplication.processEvents()
        s.model.simulate("power")
        self.assertTrue(s.model.alarm)
        self.assertEqual(s.tray_symbol, "alert")
        s.model.defuse()
        self.assertEqual(s.tray_symbol, "alert")
        s.acknowledge_outcome()
        s.model.simulate("usb")
        self.assertEqual(s.tray_symbol, "clock")
        s.model.defuse()
        s.toggle_protection()
        self.assertEqual(s.tray_symbol, "pause")
        if hasattr(s.tray, "selected"):
            self.assertTrue(s.tray.selected)
            self.assertEqual(s.tray.item.button().state(), 1)
            s.tray.item.button().performClick_(None)
            QTest.qWait(20)
            self.assertEqual(s.tray.item.button().state(), 0)
            self.assertFalse(s.isVisible())
            s.tray.item.button().performClick_(None)
            QTest.qWait(20)
            self.assertTrue(s.isVisible())
            self.assertEqual(s.tray.item.button().state(), 1)
        s.dismiss_cluster()
        if hasattr(s.tray, "selected"):
            self.assertFalse(s.tray.selected)
            self.assertEqual(s.tray.item.button().state(), 0)

    def test_main_window_buttons_keep_hand_cursor_with_active_page(
        self,
    ) -> None:
        """
        Main-window buttons retain the hand cursor while a page is
        active.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("devices")
        for control in (
            s.pause,
            s.settings_button,
            s.about_button,
            *s.open_buttons.values(),
        ):
            QTest.mouseMove(control, control.rect().center())
            self.app.processEvents()
            self.assertEqual(
                control.cursor().shape(), Qt.CursorShape.PointingHandCursor
            )

    def test_menu_icon_has_no_context_menu_and_opens_only_main_window(
        self,
    ) -> None:
        """
        The menu icon has no context menu and opens only the main
        window.

        :return: None.
        :rtype: None
        """

        s = self.controller
        with patch.object(
            QSystemTrayIcon, "isSystemTrayAvailable", return_value=True
        ):
            s.setup_tray()
        self.assertIsNone(s.tray.contextMenu())
        s.tray_anchor_timer.stop()
        s.dismiss_cluster()
        s.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
        self.assertTrue(s.isVisible())
        self.assertTrue(all(not box.isVisible() for box in s.boxes.values()))
        s.reveal_box("events")
        s.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
        self.assertFalse(s.isVisible())
        self.assertTrue(all(not box.isVisible() for box in s.boxes.values()))
        s.dismiss_cluster()
        s.tray.activated.emit(QSystemTrayIcon.ActivationReason.Context)
        self.assertTrue(s.isVisible())
        s.close()
        self.assertFalse(s.tray.isVisible())
        self.assertIsNone(s.outside_observer.monitor)

    def test_main_window_pointer_only_and_page_follows_movement(self) -> None:
        """
        The main window is pointer-only and its page follows its
        movement.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertEqual(s.surface.pointer_side, "top")
        self.assertTrue(
            s.surface.outline().contains(QPointF(s.surface.width() / 2, 4))
        )
        s.reveal_box("events")
        with patch.object(s, "screen") as screen:
            screen.return_value.availableGeometry.return_value = QRect(
                -1400, -40, 1400, 1100
            )
            s.move(-1200, 0)
            s.arrange()
            box = s.boxes["events"]
            self.assertTrue(
                screen.return_value.availableGeometry().contains(
                    box.geometry()
                )
            )
            self.assertEqual(box.x(), s.x())
            s.move(-1100, 10)
            self.app.processEvents()
            self.assertEqual(box.x(), s.x())
        self.assertTrue(
            all(box.surface.pointer_side is None for box in s.boxes.values())
        )
        area = QRect(-600, 40, 600, 420)
        self.assertTrue(
            area.contains(clamp_rect(QRect(-800, -200, 700, 500), area))
        )

    def test_responses_resize_with_visible_options(self) -> None:
        """
        Resize for option changes without showing a scrollbar.

        :return: None.
        :rtype: None
        """

        s = self.controller
        with patch.object(s, "screen") as screen:
            screen.return_value.availableGeometry.return_value = QRect(
                0, 0, 1440, 1200
            )
            s.move(50, 50)
            s.rule_email.setChecked(False)
            s.countdown_sound.setChecked(False)
            s.reveal_box("responses")
            box = s.boxes["responses"]
            scroll = box.findChild(QScrollArea)
            self.assertIsNotNone(scroll)
            assert scroll is not None
            heights = {}
            initial_height = None
            for email, sound in (
                (False, False),
                (True, False),
                (True, True),
                (False, True),
                (False, False),
            ):
                s.rule_email.setChecked(email)
                s.countdown_sound.setChecked(sound)
                for _ in range(5):
                    self.app.processEvents()
                    self.assertEqual(
                        scroll.verticalScrollBarPolicy(),
                        Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
                    )
                    self.assertFalse(scroll.verticalScrollBar().isVisible())
                QTest.qWait(20)
                self.assertEqual(scroll.verticalScrollBar().maximum(), 0)
                if initial_height is None:
                    initial_height = box.height()
                heights[email, sound] = box.height()
            self.assertEqual(box.height(), initial_height)
            self.assertGreater(heights[True, False], heights[False, False])
            self.assertGreater(heights[False, True], heights[False, False])
            self.assertGreaterEqual(heights[True, True], heights[True, False])
            self.assertLess(heights[False, False], 440)

    def test_responses_fit_content_and_scroll_on_small_screens(self) -> None:
        """
        Fit response controls and retain scrolling on small screens.

        :return: None.
        :rtype: None
        """

        s = self.controller
        with patch.object(s, "screen") as screen:
            screen.return_value.availableGeometry.return_value = QRect(
                0, 0, 1440, 1200
            )
            s.move(50, 50)
            s.reveal_box("responses")
            box = s.boxes["responses"]
            scroll = box.findChild(QScrollArea)
            self.assertIsNotNone(scroll)
            assert scroll is not None
            for language in ("en", "de"):
                s.languages.set_language(language)
                for sound in (False, True):
                    with self.subTest(language=language, sound=sound):
                        s.countdown_sound.setChecked(sound)
                        s.camera_status.setText("Camera access granted")
                        s.camera_status.show()
                        s.notification_status.setText(
                            "Notification permission granted\n"
                            "System notification settings"
                        )
                        s.notification_status.show()
                        self.app.processEvents()
                        s.arrange()
                        self.app.processEvents()
                        self.assertEqual(
                            scroll.verticalScrollBar().maximum(), 0
                        )
            screen.return_value.availableGeometry.return_value = QRect(
                0, 0, 800, 600
            )
            s.arrange()
            self.app.processEvents()
            self.assertTrue(
                screen.return_value.availableGeometry().contains(
                    box.geometry()
                )
            )
            scrollbar = scroll.verticalScrollBar()
            self.assertGreater(scrollbar.maximum(), 0)
            self.assertFalse(scrollbar.isVisible())
            wheel = QWheelEvent(
                QPointF(30, 30),
                QPointF(30, 30),
                QPoint(),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            QApplication.sendEvent(scroll.viewport(), wheel)
            self.assertGreater(scrollbar.value(), 0)
            scrollbar.setValue(0)
            s.rule_action.setFocus()
            for _ in range(12):
                if s.shred_settings.hasFocus():
                    break
                QTest.keyClick(self.app.focusWidget(), Qt.Key.Key_Tab)
            self.assertTrue(s.shred_settings.hasFocus())
            self.assertGreater(scrollbar.value(), 0)
            target = QRect(
                s.shred_settings.mapTo(scroll.viewport(), QPoint()),
                s.shred_settings.size(),
            )
            self.assertTrue(scroll.viewport().rect().contains(target))

    def test_dismiss_preserves_live_settings_countdown_and_reopens_compact(
        self,
    ) -> None:
        """
        Dismissing and reopening the window preserves live settings and
        countdown in compact form.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("responses")
        s.rule_action.setCurrentText("Hibernate")
        s.model.simulate("usb")
        s.tray_ready = True
        s.dismiss_cluster()
        self.assertFalse(s.isVisible())
        self.assertTrue(all(not box.isVisible() for box in s.boxes.values()))
        self.assertTrue(s.model.timer.isActive())
        self.assertEqual(s.model.active_rule.action, "Hibernate")
        s.tray_ready = False
        s.open_from_tray()
        self.assertTrue(s.isVisible())
        self.assertTrue(all(not box.isVisible() for box in s.boxes.values()))
        s.reveal_box("events")
        s.dismiss_cluster()
        self.assertTrue(s.isVisible())
        self.assertFalse(s.boxes["events"].isVisible())

    def test_developer_controls_are_separate(self) -> None:
        """
        Developer controls remain separate from the ordinary protection
        controls.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertFalse(s.boxes["developer"].isVisible())
        s.show_developer()
        s.reveal_box("sensors")
        self.assertTrue(s.boxes["developer"].isVisible())
        self.assertTrue(s.boxes["developer"].isAncestorOf(s.theme_choice))
        QTest.mouseClick(
            s.simulation_controls["wifi"], Qt.MouseButton.LeftButton
        )
        self.assertTrue(s.model.alarm)
        self.assertFalse(s.boxes["events"].isVisible())

    def test_outside_click_filter_and_internal_clicks(self) -> None:
        """
        Outside clicks dismiss the transient page, while internal clicks
        do not.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.tray_ready = True
        self.app.installEventFilter(s)
        outside = QPushButton("Unrelated test window")
        try:
            s.reveal_box("sensors")
            QTest.mouseClick(
                s.sensor_controls["USB"], Qt.MouseButton.LeftButton
            )
            self.assertTrue(s.isVisible())
            self.assertFalse(s.model.sensors["USB"])
            outside.show()
            QTest.mouseClick(outside, Qt.MouseButton.LeftButton)
            self.assertFalse(s.isVisible())
            self.assertTrue(
                all(not box.isVisible() for box in s.boxes.values())
            )
        finally:
            self.app.removeEventFilter(s)
            s.tray_ready = False
            outside.close()
            outside.deleteLater()

    def test_timer_bounds(self) -> None:
        """
        Timer configuration clamps values to the supported minimum and
        maximum.

        :return: None.
        :rtype: None
        """

        for value in (-1, 121, True, 15.5):
            with self.assertRaises(ValueError):
                Rule(grace_seconds=value)
        for value in (0, 1, 5, 120):
            self.assertEqual(Rule(grace_seconds=value).grace_seconds, value)

    def test_event_approval_keeps_identity_selection_and_alarm(
        self,
    ) -> None:
        """
        Approving an event uses its identity, preserves selection, and
        does not defuse the incident.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.simulate("usb")
        event = s.model.events[-1]
        self.assertEqual(event.device, "Demo Device")
        s.show_detail()
        self.app.processEvents()
        item = s.event_list.currentItem()
        bar = s.event_list.verticalScrollBar()
        bar.setValue(
            bar.value()
            + s.event_list.visualItemRect(item).bottom()
            - s.event_list.viewport().height()
        )
        s.position_event_action()
        self.assertTrue(s.event_device_bar.isVisible())
        self.assertEqual(s.event_trust.text(), "Approve device")
        QTest.mouseClick(s.event_trust, Qt.MouseButton.LeftButton)
        self.assertIn("Demo Device", s.model.trusted)
        self.assertTrue(s.model.alarm)
        self.assertIs(s.model.events[s.selected], event)
        self.assertIs(s.expanded_event, event)
        self.assertEqual(s.event_trust.text(), "Revoke approval")
        self.assertTrue(s.trust_controls["Demo Device"].isChecked())
        s.model.defuse()
        s.model.simulate("usb")
        self.assertFalse(s.model.alarm)
        self.assertEqual(s.model.events[-1].result, "Allowed")
        s.selected = s.model.events.index(event)
        s.refresh_events()
        QTest.mouseClick(s.event_trust, Qt.MouseButton.LeftButton)
        self.assertNotIn("Demo Device", s.model.trusted)
        s.model.simulate("usb")
        self.assertTrue(s.model.alarm)
        s.model.add_event("Demo Device", "Demo Device", "USB")
        s.selected = len(s.model.events) - 1
        s.show_detail()
        self.assertIsNone(s.model.events[-1].device)
        self.assertTrue(s.event_device_bar.isHidden())
        s.selected = 1
        s.refresh_events()
        s.show_detail()
        self.assertEqual(s.model.events[s.selected].device, "Magic Keyboard")
        self.assertEqual(s.event_trust.text(), "Revoke approval")

    def test_timeline_scrubbing_keys_and_sensor_tiles_expose_clear_status(
        self,
    ) -> None:
        """
        Timeline scrubbing and keyboard navigation work while sensor
        tiles expose clear status.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("events")
        self.assertLessEqual(s.timeline.height(), 46)
        current = s.timeline.current
        QTest.keyClick(s.timeline, Qt.Key.Key_Left)
        self.assertEqual(s.timeline.current, max(0, current - 1))
        QTest.mouseClick(
            s.timeline,
            Qt.MouseButton.LeftButton,
            pos=s.timeline.point(0).toPoint(),
        )
        self.assertEqual(s.selected, 0)
        s.reveal_box("sensors")
        for sensor, control in s.sensor_controls.items():
            self.assertTrue(control.isChecked())
            self.assertIn("Monitored", control.accessibleDescription())
            QTest.mouseClick(control, Qt.MouseButton.LeftButton)
            self.assertFalse(s.model.sensors[sensor])
            self.assertIn("Excluded", control.accessibleDescription())
            QTest.mouseClick(control, Qt.MouseButton.LeftButton)
            self.assertTrue(s.model.sensors[sensor])

    def test_page_collapse_and_main_window_click(self) -> None:
        """
        Collapsing a page and clicking the main window leave only the
        intended interface visible.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for key in (
            "events",
            "devices",
            "sensors",
            "responses",
            "settings",
            "about",
        ):
            s.reveal_box(key)
            button = s.boxes[key].collapse_button
            self.assertIn("Collapse", button.accessibleName())
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            self.assertFalse(s.boxes[key].isVisible())
            self.assertTrue(s.isVisible())
        s.reveal_box("devices")
        QTest.mouseClick(s.status, Qt.MouseButton.LeftButton)
        self.assertFalse(s.boxes["devices"].isVisible())
        s.reveal_box("devices")
        QTest.mouseClick(s.open_buttons["sensors"], Qt.MouseButton.LeftButton)
        self.assertTrue(s.boxes["sensors"].isVisible())
        self.assertFalse(s.boxes["devices"].isVisible())
        QTest.mouseClick(s.open_buttons["sensors"], Qt.MouseButton.LeftButton)
        self.assertFalse(s.boxes["sensors"].isVisible())

    def test_collapse_clears_launcher_hover_left_behind(self) -> None:
        """
        Drop hover macOS never ended once the pointer reached a panel.

        :return: None.
        :rtype: None
        """

        s = self.controller
        theme = THEMES[s.theme]
        for key, launcher in (
            ("events", s.open_buttons["events"]),
            ("settings", s.settings_button),
        ):
            with self.subTest(key=key):
                s.reveal_box(key)
                launcher.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
                outside = launcher.mapToGlobal(QPoint(-50, -50))
                with patch(
                    "presentation.window.QCursor.pos", return_value=outside
                ):
                    QTest.mouseClick(
                        s.boxes[key].collapse_button,
                        Qt.MouseButton.LeftButton,
                    )
                self.assertFalse(launcher.underMouse())
                self.assertFalse(launcher.isChecked())
                if key == "settings":
                    self.assertEqual(
                        s.corner_icon_color(key, launcher.underMouse()),
                        theme.muted,
                    )
                launcher.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
                with patch(
                    "presentation.window.QCursor.pos",
                    return_value=launcher.mapToGlobal(QPoint(5, 5)),
                ):
                    s.sync_open_buttons()
                self.assertTrue(launcher.underMouse())
                launcher.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)

    def test_replayed_enter_outside_launcher_keeps_it_plain(self) -> None:
        """
        Ignore Enter replayed from a stale cursor after a panel hides.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for key, launcher in (
            ("events", s.open_buttons["events"]),
            ("about", s.about_button),
        ):
            with self.subTest(key=key):
                s.reveal_box(key)
                s.boxes[key].close()
                launcher.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
                local = QPointF(5, 5)
                with patch(
                    "presentation.window.QCursor.pos",
                    return_value=launcher.mapToGlobal(QPoint(-50, -50)),
                ):
                    QApplication.sendEvent(
                        launcher,
                        QEnterEvent(
                            local,
                            local,
                            launcher.mapToGlobal(local),
                        ),
                    )
                self.assertFalse(launcher.underMouse())
                self.assertFalse(launcher.isChecked())

    def test_quit_confirmation_no_preserves_alarm_yes_exits(self) -> None:
        """
        Rejecting quit preserves the alarm, while confirming quit exits
        the application.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.simulate("usb")
        QTest.mouseClick(s.quit_button, Qt.MouseButton.LeftButton)
        prompt = s.quit_prompt
        self.assertIsNotNone(prompt)
        assert prompt is not None
        prompt.reject()
        self.assertTrue(s.isVisible())
        self.assertTrue(s.model.timer.isActive())
        QTest.mouseClick(s.quit_button, Qt.MouseButton.LeftButton)
        assert s.quit_prompt is not None
        s.quit_prompt.accept()
        for _ in range(100):
            if not s.isVisible():
                break
            QTest.qWait(10)
        self.assertFalse(s.isVisible())
        self.assertFalse(s.model.timer.isActive())

    def test_dev_survives_initial_tray_anchoring(self) -> None:
        """
        Initial tray anchoring does not hide an open developer page.

        :return: None.
        :rtype: None
        """

        s = self.controller
        with patch.object(
            QSystemTrayIcon, "isSystemTrayAvailable", return_value=True
        ):
            s.setup_tray()
        s.tray_anchor_timer.stop()
        s.show_developer()
        rect = QRect(800, 0, 30, 30)
        with patch.object(s.tray, "geometry", return_value=rect):
            s.tray_geometry_previous = rect
            s.tray_geometry_stable = 1
            s.anchor_when_ready()
        self.assertTrue(s.boxes["developer"].isVisible())
        self.assertTrue(s.isVisible())

    def test_async_quit_keeps_one_prompt_and_rejects_late_confirmation(
        self,
    ) -> None:
        """
        Prevent nested prompts and authorization after shutdown.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.simulate("usb")
        with patch.object(QuitDialog, "exec", side_effect=AssertionError):
            s.request_quit()
            prompt = s.quit_prompt
            assert prompt is not None
            s.request_quit()
            self.assertIs(s.quit_prompt, prompt)
            advance_countdown(s.model, 20)
            self.assertEqual(s.model.outcome, "critical")
            self.assertTrue(prompt.isVisible())
            with patch.object(s.model, "request_shutdown") as authorize:
                s.shutdown_resources()
                prompt.accept()
                authorize.assert_not_called()
        self.assertIsNone(s.quit_prompt)

    def test_event_hover_only_changes_border_not_fill(self) -> None:
        """
        Hovering an event changes its border color without changing its
        fill.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("events")
        index = s.event_list.model().index(0, 0)
        colors = []
        for state in (
            QStyle.StateFlag.State_Enabled,
            QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_MouseOver,
        ):
            option = QStyleOptionViewItem()
            option.rect = QRect(0, 0, 560, 70)
            option.state = state
            image = QImage(560, 70, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(QColor("transparent"))
            painter = QPainter(image)
            s.event_list.itemDelegate().paint(painter, option, index)
            painter.end()
            self.assertEqual(image.pixelColor(300, 30), QColor("#ffffff"))
            colors.append(image.pixelColor(1, 35))
        self.assertNotEqual(colors[0], colors[1])

    def test_real_quit_modal_defaults_to_no_and_protects_cluster(self) -> None:
        """
        The real quit dialog defaults to cancel and leaves active
        protection running.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.simulate("usb")
        observed = []

        def cancel() -> None:
            """
            Cancel the quit prompt and verify that the protected window
            remains open.

            :return: None.
            :rtype: None
            """

            prompt = self.app.activeModalWidget()
            try:
                self.assertIsInstance(prompt, QuitDialog)
                self.assertIn(
                    "stops protection",
                    " ".join(
                        label.text() for label in prompt.findChildren(QLabel)
                    ),
                )
                self.assertTrue(prompt.cancel_button.isDefault())
                self.assertFalse(prompt.confirm_button.isDefault())
                self.assertTrue(
                    prompt.windowFlags() & Qt.WindowType.FramelessWindowHint
                )
                s.dismiss_cluster()
                self.assertTrue(s.isVisible())
                observed.append(True)
            finally:
                if prompt:
                    QTest.keyClick(prompt, Qt.Key.Key_Escape)

        QTimer.singleShot(0, cancel)
        s.request_quit()
        self.app.processEvents()
        self.assertEqual(observed, [True])
        self.assertTrue(s.model.timer.isActive())
        self.assertTrue(s.isVisible())

    def test_default_light_preserves_native_palette_and_adds_spot_colors(
        self,
    ) -> None:
        """
        The native-glow theme preserves its neutral palette and uses the
        expected accent colors.

        :return: None.
        :rtype: None
        """

        self.assertNotIn("native", THEMES)
        glow = THEMES["default_light"]
        self.assertEqual(glow.background, "#f5f6f8")
        self.assertEqual(glow.accent, "#236aa6")
        self.assertFalse(glow.glow)

    def test_email_addresses_use_offline_syntax_validation(self) -> None:
        """
        Reject malformed addresses and support internationalized domains
        without DNS.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for field, value in (
            (s.smtp_host, "smtp.example.com"),
            (s.smtp_user, "user"),
            (s.smtp_password, "example-password"),
            (s.email_sender, "guard@example.com"),
        ):
            field.setText(value)
        with patch(
            "dns.resolver.resolve",
            side_effect=AssertionError("Unexpected DNS query"),
        ):
            for value in (
                "one..two@example.com",
                ".one@example.com",
                "one@-example.com",
                "one@example..com",
                "one@example.com;",
                "one@example.com\r\nBcc: other@example.com",
            ):
                with self.subTest(invalid=value):
                    s.email_recipients.setText(value)
                    self.assertFalse(s.email_configured)
                    self.assertFalse(s.test_email.isEnabled())
            for value in (
                "one+tag@example.com",
                "one@bücher.de",
                "one@example.com, two@example.org; three@example.net",
            ):
                with self.subTest(valid=value):
                    s.email_recipients.setText(value)
                    self.assertTrue(s.email_configured)
            s.email_sender.setText("bad..sender@example.com")
            self.assertFalse(s.email_configured)

    def test_email_setup_opens_settings_and_validates_without_network(
        self,
    ) -> None:
        """
        Email setup opens the relevant settings and validates input
        without network activity.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("responses")
        s.rule_email.setChecked(False)
        self.assertTrue(s.email_settings.isVisible())
        self.assertTrue(s.email_settings.isEnabled())
        QTest.mouseClick(s.email_settings, Qt.MouseButton.LeftButton)
        self.assertTrue(s.boxes["settings"].isVisible())
        self.assertFalse(s.boxes["responses"].isVisible())
        self.assertFalse(s.rule_email.isChecked())
        self.assertEqual(
            s.smtp_password.echoMode(), s.smtp_password.EchoMode.Password
        )
        self.assertFalse(s.email_configured)
        self.assertFalse(s.test_connection.isEnabled())
        for button in (s.test_connection, s.test_email):
            s.eventFilter(button, QEvent(QEvent.Type.Enter))
            self.assertEqual(
                button.cursor().shape(), Qt.CursorShape.ArrowCursor
            )
            self.assertIn("Enter SMTP credentials", button.toolTip())
        for field, value in (
            (s.smtp_host, "smtp.example.com"),
            (s.smtp_user, "user"),
            (s.smtp_password, "example-app-password"),
            (s.email_sender, "guard@example.com"),
            (s.email_recipients, "one@example.com; two@example.com"),
        ):
            field.setText(value)
        self.assertTrue(s.email_configured)
        self.assertIn("✓", s.email_status.text())
        self.assertFalse(s.email_status.isHidden())
        s.rule_email.setChecked(True)
        s.rule_email.setChecked(False)
        self.assertFalse(s.email_status.isHidden())
        self.assertIn("#398160", s.email_status.styleSheet())
        self.assertTrue(s.test_connection.isEnabled())
        self.assertTrue(s.test_email.isEnabled())
        for button in (s.test_connection, s.test_email):
            self.assertEqual(
                button.cursor().shape(), Qt.CursorShape.PointingHandCursor
            )
        count = len(s.model.events)
        with patch.object(s.session.mail, "submit") as submit:
            QTest.mouseClick(s.test_connection, Qt.MouseButton.LeftButton)
            QTest.mouseClick(s.test_email, Qt.MouseButton.LeftButton)
        self.assertEqual(submit.call_count, 2)
        self.assertEqual(submit.call_args_list[0].args[0], "connection")
        self.assertEqual(submit.call_args_list[1].args[0], "test")
        self.assertEqual(len(s.model.events), count)
        self.assertEqual(s.email_validation.text(), "Fields complete.")
        s.email_recipients.setText("one@example.com; invalid")
        self.assertFalse(s.email_configured)
        self.assertTrue(s.email_status.isHidden())
        for button in (s.test_connection, s.test_email):
            self.assertEqual(
                button.cursor().shape(), Qt.CursorShape.ArrowCursor
            )
            self.assertIn("valid recipients", button.toolTip())
        s.email_recipients.setText("one@example.com")
        s.smtp_port.setText("0")
        self.assertFalse(s.email_configured)
        s.smtp_port.setText("587")
        s.smtp_security.setCurrentText("SSL/TLS")
        self.assertEqual(s.smtp_security.currentData(), "TLS")
        self.assertEqual(s.smtp_port.text(), "465")
        self.assertTrue(s.email_configured)

    def test_settings_opening_resets_scroll_and_email_aligns_heading(
        self,
    ) -> None:
        """
        Reset normal navigation and align email after focus restoration.

        :return: None.
        :rtype: None
        """

        s = self.controller
        bar = s.settings_scroll.verticalScrollBar()
        for language in ("en", "de"):
            s.languages.set_language(language)
            for _ in range(2):
                s.open_email_settings()
                for _ in range(3):
                    self.app.processEvents()
                viewport = s.settings_scroll.viewport()
                self.assertEqual(
                    s.email_heading.mapTo(viewport, QPoint()).y(), 0
                )
                bar.setValue(bar.maximum())
                s.settings_button.click()
                self.assertFalse(s.boxes["settings"].isVisible())
                s.settings_button.click()
                for _ in range(3):
                    self.app.processEvents()
                self.assertEqual(bar.value(), 0)
                self.assertIs(
                    s.boxes["settings"].focusWidget(), s.settings_scroll
                )
                self.assertEqual(
                    s.appearance.focusPolicy(), Qt.FocusPolicy.TabFocus
                )
                s.boxes["settings"].close()

    def test_unencrypted_smtp_has_persistent_warning_and_default_port(
        self,
    ) -> None:
        """
        Unencrypted SMTP displays a persistent warning and selects the
        default port.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.open_email_settings()
        self.assertEqual(s.smtp_security.currentText(), "STARTTLS")
        self.assertFalse(s.smtp_warning.isVisible())
        s.smtp_security.setCurrentText("No encryption")
        self.assertEqual(s.smtp_port.text(), "25")
        self.assertTrue(s.smtp_warning.isVisible())
        self.assertIn("plain text", s.smtp_warning.text().lower())
        self.assertIn("credentials", s.smtp_warning.text().lower())
        self.assertIn("emails", s.smtp_warning.text().lower())
        s.smtp_host.setText("smtp.example.com")
        s.smtp_user.setText("guard@example.com")
        s.smtp_password.setText("fixture-only-password")
        s.email_sender.setText("guard@example.com")
        s.email_recipients.setText("one@example.com")
        self.assertTrue(s.email_configured)
        self.assertTrue(s.test_connection.isEnabled())
        self.assertTrue(s.test_email.isEnabled())
        s.languages.set_language("de")
        self.assertIn("Unsicher", s.smtp_warning.text())
        self.assertIn("Zugangsdaten", s.smtp_warning.text())
        s.languages.set_language("en")
        s.smtp_security.setCurrentText("STARTTLS")
        self.assertEqual(s.smtp_port.text(), "587")
        self.assertFalse(s.smtp_warning.isVisible())
        s.smtp_port.setText("2525")
        s.smtp_security.setCurrentText("No encryption")
        self.assertEqual(s.smtp_port.text(), "2525")

    def test_supplied_banner_is_blue_and_changes_for_light_dark(self) -> None:
        """
        The supplied banner uses blue styling that adapts to light and
        dark themes.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertEqual(s.drag_title.text(), "")
        self.assertFalse(s.drag_title.pixmap().isNull())
        import xml.etree.ElementTree as ET

        for key in (
            "default_light",
            "default_dark",
            "forest",
            "classic_dark",
            "high_contrast",
        ):
            theme = THEMES[key]
            root = ET.fromstring(read_text(f"{BRANDING}/banner-template.svg"))
            self.assertEqual(
                {group.attrib["id"] for group in root}, {"swift", "guard"}
            )
            self.assertEqual(
                {
                    path.attrib["id"]
                    for path in root.iter()
                    if path.tag.endswith("path")
                },
                set("swiftguard"),
            )
            for path in (
                path for path in root.iter() if path.tag.endswith("path")
            ):
                self.assertEqual(
                    path.attrib["fill"],
                    "#454545" if path.attrib["id"] in "swift" else "#858585",
                )
            self.assertGreater(float(root.attrib["viewBox"].split()[0]), 440)
            pixmap = banner_pixmap(theme, 2)
            self.assertEqual(pixmap.devicePixelRatio(), 2)
            self.assertEqual(pixmap.width(), 168)
            colors = pixmap.toImage()
            opaque = [
                colors.pixelColor(x, y)
                for x in range(colors.width())
                for y in range(colors.height())
                if colors.pixelColor(x, y).alpha() == 255
            ]
            self.assertTrue(opaque)
            self.assertEqual(
                {color.name() for color in opaque}, {theme.ink, theme.accent}
            )
            bounds = root.attrib["viewBox"].split()
            from PySide6.QtSvg import QSvgRenderer

            renderer = QSvgRenderer(f"{BRANDING}/banner-template.svg")
            split = round(
                (renderer.boundsOnElement("guard").left() - float(bounds[0]))
                / float(bounds[2])
                * colors.width()
            )
            for left, right, expected in (
                (0, split, theme.ink),
                (split, colors.width(), theme.accent),
            ):
                region_colors = {
                    colors.pixelColor(x, y).name()
                    for x in range(left, right)
                    for y in range(colors.height())
                    if colors.pixelColor(x, y).alpha() == 255
                }
                self.assertEqual(region_colors, {expected})
        light = s.drag_title.pixmap().toImage()
        s.change_theme(list(THEMES).index("default_dark"))
        self.assertNotEqual(light, s.drag_title.pixmap().toImage())
        tray = tray_template()
        self.assertEqual(tray.pixelColor(0, 0).alpha(), 0)
        self.assertTrue(
            any(
                tray.pixelColor(x, y).alpha() == 255
                for x in range(tray.width())
                for y in range(tray.height())
            )
        )

    def test_light_dark_system_modes_and_developer_themes_share_dropdown(
        self,
    ) -> None:
        """
        System appearance modes and developer themes share one dropdown
        without losing the selected mode.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertEqual(
            [s.appearance.itemText(i) for i in range(3)],
            ["System", "Light", "Dark"],
        )
        s.appearance.setCurrentIndex(2)
        self.assertEqual(s.theme, "default_dark")
        s.appearance.setCurrentIndex(0)
        self.assertEqual(s.appearance_mode, "system")
        expected = (
            "default_dark"
            if self.app.styleHints().colorScheme() == Qt.ColorScheme.Dark
            else "default_light"
        )
        self.assertEqual(s.theme, expected)
        s.system_appearance_changed()
        self.assertEqual(s.appearance.currentData(), "system")
        s.change_theme(list(THEMES).index("default_light"))
        self.assertEqual(s.appearance.currentData(), "default_light")
        s.appearance.setCurrentIndex(1)
        self.assertEqual(s.theme, "default_light")

    def test_default_system_appearance_and_classic_dark_variants(self) -> None:
        """
        System appearance selects the matching native theme and
        classic_dark variants keep their intended polarity.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            self.assertEqual(window.appearance_mode, "system")
            self.assertEqual(window.appearance.currentData(), "system")
            expected = (
                "default_dark"
                if self.app.styleHints().colorScheme() == Qt.ColorScheme.Dark
                else "default_light"
            )
            self.assertEqual(window.theme, expected)
            for key in ("classic_dark", "classic_light"):
                self.assertEqual(
                    QColor(THEMES[key].accent).getRgb()[:3], (234, 121, 135)
                )
                self.assertEqual(
                    THEMES[key].highlight_gradient,
                    ("#ea7987", "#ce65a8", "#8964c5"),
                )
                self.assertEqual(
                    THEMES[key].glow,
                    ("#ea7987", "#514998", "#c89370"),
                )
            self.assertFalse(THEMES["classic_light"].dark)
            self.assertTrue(THEMES["classic_dark"].dark)
        finally:
            window.deleteLater()

    def test_classic_and_system_follow_live_os_changes(self) -> None:
        """
        Resolve both families on live Qt signals without changing state.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        hints = self.app.styleHints()
        try:
            window.grace_ring.setValue(42)
            self.assertEqual(window.appearance.findData("classic_dark"), -1)
            self.assertEqual(window.appearance.findData("classic_light"), -1)
            for mode, family in (
                ("classic", "classic"),
                ("system", "default"),
            ):
                window.appearance.setCurrentIndex(
                    window.appearance.findData(mode)
                )
                for scheme, suffix in (
                    (Qt.ColorScheme.Dark, "dark"),
                    (Qt.ColorScheme.Light, "light"),
                    (Qt.ColorScheme.Dark, "dark"),
                ):
                    with patch.object(
                        type(hints), "colorScheme", return_value=scheme
                    ):
                        hints.colorSchemeChanged.emit(scheme)
                    self.assertEqual(window.theme, f"{family}_{suffix}")
                    self.assertEqual(window.appearance_mode, mode)
                    self.assertEqual(window.appearance.currentData(), mode)
                    self.assertEqual(window.model.rule.grace_seconds, 42)
            window.appearance.setCurrentIndex(
                window.appearance.findData("default_light")
            )
            with patch.object(
                type(hints), "colorScheme", return_value=Qt.ColorScheme.Dark
            ):
                hints.colorSchemeChanged.emit(Qt.ColorScheme.Dark)
            self.assertEqual(window.theme, "default_light")
        finally:
            window.close()
            window.deleteLater()

    def test_old_classic_selections_resolve_to_adaptive_classic(self) -> None:
        """
        Keep saved Classic choices usable under the combined selector.

        :return: None.
        :rtype: None
        """

        for key in ("classic_dark", "classic_light", "classic"):
            window = SwiftGuardWindow(key, monitoring=False)
            try:
                self.assertEqual(window.appearance_mode, "classic")
                self.assertEqual(window.appearance.currentData(), "classic")
                self.assertEqual(
                    window.theme,
                    "classic_dark"
                    if self.app.styleHints().colorScheme()
                    == Qt.ColorScheme.Dark
                    else "classic_light",
                )
            finally:
                window.close()
                window.deleteLater()

    def test_high_contrast_palette_meets_text_and_boundary_targets(
        self,
    ) -> None:
        """
        Check strong text and control-boundary contrast on all palette
        surfaces.

        :return: None.
        :rtype: None
        """

        def luminance(value: str) -> float:
            """
            Calculate WCAG relative luminance for a hexadecimal sRGB
            color.

            :param value: Hexadecimal color accepted by QColor.
            :type value: str
            :return: Relative luminance between zero and one.
            :rtype: float
            """

            channels = QColor(value).getRgbF()[:3]
            linear = [
                part / 12.92
                if part <= 0.04045
                else ((part + 0.055) / 1.055) ** 2.4
                for part in channels
            ]
            return sum(
                part * weight
                for part, weight in zip(linear, (0.2126, 0.7152, 0.0722))
            )

        def contrast(
            first: str,
            second: str,
        ) -> float:
            """
            Calculate the WCAG contrast ratio between two sRGB colors.

            :param first: First hexadecimal color.
            :type first: str
            :param second: Second hexadecimal color.
            :type second: str
            :return: Contrast ratio between one and twenty-one.
            :rtype: float
            """

            light, dark = sorted(
                (luminance(first), luminance(second)), reverse=True
            )
            return (light + 0.05) / (dark + 0.05)

        theme = THEMES["high_contrast"]
        self.assertFalse(theme.glow)
        for background in (theme.background, theme.card, theme.selected):
            for foreground in (theme.ink, theme.muted, theme.accent):
                self.assertGreaterEqual(contrast(foreground, background), 7)
            self.assertGreaterEqual(contrast(theme.line, background), 3)
        s = self.controller
        s.appearance.setCurrentIndex(s.appearance.findData("high_contrast"))
        self.assertEqual(s.theme, "high_contrast")
        self.assertNotEqual(s.appearance.findData("high_contrast"), -1)

    def test_high_contrast_ring_separates_active_arc_from_remaining_track(
        self,
    ) -> None:
        """
        Distinguish the active arc from a white remaining track with a
        dark outline.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.change_theme(list(THEMES).index("high_contrast"))
        for ring in (s.grace_ring, s.countdown_ring):
            ring.value = 60 if ring.editable else 15
            ring.fraction = 0.5
            ring.running = False
            ring.completed = False
            image = QImage(
                ring.size(), QImage.Format.Format_ARGB32_Premultiplied
            )
            image.fill(Qt.GlobalColor.transparent)
            ring.render(image)
            y = ring.height() // 2
            self.assertEqual(image.pixelColor(13, y), QColor("#ffffff"))
            self.assertEqual(
                image.pixelColor(ring.width() - 13, y),
                QColor(THEMES[s.theme].accent),
            )
            outline = image.pixelColor(9, y)
            self.assertEqual(outline.alpha(), 255)
            self.assertLess(outline.lightnessF(), 0.7)
            self.assertEqual(outline.red(), outline.blue())

    def test_helper_python_modules_have_docstrings(self) -> None:
        """
        Require documentation for helper Python modules and definitions.

        :return: None.
        :rtype: None
        """

        import ast

        helper = PROJECT_ROOT.parent / "swiftguardhelper"
        paths = (
            helper / "client.py",
            *helper.glob("scripts/**/*.py"),
            *helper.glob("tests/**/*.py"),
        )
        for path in paths:
            with self.subTest(module=str(path.relative_to(helper))):
                source = path.read_text(encoding="utf-8")
                lines = source.splitlines()
                self.assertTrue(lines[0].startswith("#!/usr/bin/"))
                tree = ast.parse(source)
                self.assertTrue(ast.get_docstring(tree), str(path))
                metadata = {
                    node.targets[0].id
                    for node in tree.body
                    if isinstance(node, ast.Assign)
                    and isinstance(node.targets[0], ast.Name)
                }
                self.assertTrue(
                    {
                        "__author__",
                        "__email__",
                        "__license__",
                        "__version__",
                        "__build__",
                        "__date__",
                        "__status__",
                    }.issubset(metadata)
                )
                for node in ast.walk(tree):
                    if isinstance(
                        node,
                        (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
                    ):
                        location = f"{path.name}:{node.lineno} {node.name}"
                        docstring = ast.get_docstring(node)
                        self.assertTrue(docstring, location)
                        doc = node.body[0]
                        self.assertEqual(lines[doc.lineno - 1].strip(), '"""')
                        self.assertEqual(
                            lines[doc.end_lineno - 1].strip(), '"""'
                        )
                        if isinstance(
                            node, (ast.FunctionDef, ast.AsyncFunctionDef)
                        ):
                            assert_parameter_layout(self, node, location)
                            self.assertIn(":return:", docstring, location)
                            self.assertIn(":rtype:", docstring, location)
                            arguments = [
                                *node.args.posonlyargs,
                                *node.args.args,
                                *node.args.kwonlyargs,
                            ]
                            arguments.extend(
                                arg
                                for arg in (node.args.vararg, node.args.kwarg)
                                if arg is not None
                            )
                            for argument in arguments:
                                if argument.arg not in ("self", "cls"):
                                    self.assertIn(
                                        f":param {argument.arg}:",
                                        docstring,
                                        location,
                                    )
                                    self.assertIn(
                                        f":type {argument.arg}:",
                                        docstring,
                                        location,
                                    )

    def test_maintained_python_modules_have_headers_and_docstrings(
        self,
    ) -> None:
        """
        Require documentation for every maintained module, class and
        function.

        :return: None.
        :rtype: None
        """

        import ast

        root = PROJECT_ROOT
        paths = [
            *root.glob("*.py"),
            *root.glob("presentation/**/*.py"),
            *root.glob("development/**/*.py"),
            *root.glob("core/**/*.py"),
            *root.glob("resources/**/*.py"),
            *root.glob("scripts/**/*.py"),
            *root.glob("tests/**/*.py"),
        ]
        for path in paths:
            if path.name == "resources_rc.py":
                continue
            with self.subTest(module=path.name):
                source = path.read_text(encoding="utf-8")
                self.assertTrue(
                    source.startswith('#!/usr/bin/env python3\n\n"""\n')
                )
                tree = ast.parse(source)
                module_docstring = ast.get_docstring(tree)
                self.assertIsNotNone(module_docstring)
                relative = path.relative_to(root)
                label = (
                    relative.as_posix()
                    if relative.parent == Path(".")
                    else f"{relative.parent.name}/{relative.name}"
                )
                self.assertTrue(
                    module_docstring
                    and module_docstring.startswith(f"{label}: ")
                )
                metadata = {
                    node.targets[0].id
                    for node in tree.body
                    if isinstance(node, ast.Assign)
                    and isinstance(node.targets[0], ast.Name)
                }
                self.assertTrue(
                    {
                        "__author__",
                        "__email__",
                        "__license__",
                        "__version__",
                        "__build__",
                        "__date__",
                        "__status__",
                    }.issubset(metadata)
                )
                for node in ast.walk(tree):
                    if isinstance(
                        node,
                        (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
                    ):
                        location = f"{path.name}:{node.lineno} {node.name}"
                        docstring = ast.get_docstring(node)
                        self.assertTrue(
                            docstring, f"{location} lacks a docstring"
                        )
                        doc = node.body[0]
                        lines = source.splitlines()
                        self.assertEqual(
                            lines[doc.lineno - 1].strip(), '"""', location
                        )
                        self.assertEqual(
                            lines[doc.end_lineno - 1].strip(), '"""', location
                        )
                        self.assertEqual(
                            lines[doc.end_lineno].strip()
                            if doc.end_lineno < len(lines)
                            else "",
                            "",
                            location,
                        )
                        if isinstance(
                            node, (ast.FunctionDef, ast.AsyncFunctionDef)
                        ):
                            assert_parameter_layout(self, node, location)
                            self.assertIsNotNone(node.returns, location)
                            self.assertIn(":return:", docstring, location)
                            self.assertIn(":rtype:", docstring, location)
                            arguments = [
                                *node.args.posonlyargs,
                                *node.args.args,
                                *node.args.kwonlyargs,
                            ]
                            arguments.extend(
                                arg
                                for arg in (node.args.vararg, node.args.kwarg)
                                if arg is not None
                            )
                            for argument in arguments:
                                if argument.arg not in ("self", "cls"):
                                    self.assertIsNotNone(
                                        argument.annotation,
                                        f"{location}: {argument.arg}",
                                    )

    def test_cli_exposes_only_developer_and_logging_options(self) -> None:
        """
        Accept explicit log levels and reject retired UI/test options.

        :return: None.
        :rtype: None
        """

        from contextlib import redirect_stderr
        from io import StringIO

        from presentation.app.application import argument_parser

        parser = argument_parser()
        defaults = parser.parse_args([])
        self.assertEqual(vars(defaults), {"dev": False, "log_level": "INFO"})
        for level in ("debug", "info", "warning", "error", "critical"):
            args = parser.parse_args(["--dev", "--log-level", level])
            self.assertTrue(args.dev)
            self.assertEqual(args.log_level, level.upper())
        for arguments in (
            ["--style", "cobalt"],
            ["--history", "fixture.sqlite3"],
            ["--screenshots", "fixtures"],
            ["--log-level", "unsupported"],
        ):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                parser.parse_args(arguments)

    def test_production_cli_rejects_developer_mode(self) -> None:
        """
        Reject developer flags before production startup.

        :return: None.
        :rtype: None
        """

        from contextlib import redirect_stderr
        from io import StringIO

        from presentation.app.application import argument_parser

        with patch("core.platform._production_identity.PRODUCTION", True):
            parser = argument_parser()
        self.assertFalse(parser.parse_args([]).dev)
        self.assertNotIn("--dev", parser.format_help())
        self.assertEqual(
            parser.parse_args(["--log-level", "debug"]).log_level, "DEBUG"
        )
        for flag in ("--dev", "--de"):
            error = StringIO()
            with (
                redirect_stderr(error),
                self.assertRaises(SystemExit) as result,
            ):
                parser.parse_args([flag])
            self.assertEqual(result.exception.code, 2)
            self.assertIn("unrecognized arguments", error.getvalue())

    def test_cli_developer_start_with_default_system_theme(self) -> None:
        """
        The developer CLI starts with the system-selected theme by
        default.

        :return: None.
        :rtype: None
        """

        import subprocess
        import sys

        script = """
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication
from tests.core.storage.test_settings import MemoryPasswords
import ui
def checked_exec(self):
    window = next(
        w for w in self.topLevelWidgets()
        if isinstance(w, ui.SwiftGuardWindow)
    )
    assert not window.model.events and not window.model.devices
    assert window.model.simulation_enabled
    assert window.model.ready_count == 1
    assert window.session.observations.usb is not None
    print("event loop reached", flush=True)
    return 0
QApplication.exec = checked_exec
with tempfile.TemporaryDirectory() as directory:
    sys.argv = ["main.py", "--dev", "--log-level", "debug"]
    with (
        patch.object(
            QStandardPaths, "writableLocation", return_value=directory
        ),
        patch("presentation.app.application.application_log_directory",
              return_value=Path(directory) / "logs"),
        patch("presentation.app.application.MacPasswords", MemoryPasswords),
        patch("core.protection.monitor.ProfilerMonitor.start"),
        patch("core.protection.monitor.WiFiMonitor.start"),
        patch("presentation.app.application.FileVaultCheck.start"),
    ):
        result = ui.main()
    assert not (Path(directory) / "events.sqlite3").exists()
    data = Path(directory) / "dev.lennolium.swiftguard"
    assert (data / "development" / "events.sqlite3").is_file()
    assert (Path(directory) / "logs" / "swiftguard.log").is_file()
    raise SystemExit(result)
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", script],
            cwd=PROJECT_ROOT,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("swiftGuard ready", result.stdout)
        self.assertIn("event loop reached", result.stdout)

    def test_normal_cli_leaves_legacy_history_untouched_and_starts_empty(
        self,
    ) -> None:
        """
        Open a fresh normal history without importing or altering legacy
        sample data.

        :return: None.
        :rtype: None
        """

        import subprocess
        import sys

        script = """
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication
from tests.core.storage.test_settings import MemoryPasswords
import ui
def checked_exec(self):
    window = next(
        w for w in self.topLevelWidgets()
        if isinstance(w, ui.SwiftGuardWindow)
    )
    assert not window.developer_mode
    assert not window.model.events
    assert not window.model.devices
    assert not window.model.trusted
    return 0
QApplication.exec = checked_exec
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    legacy = root / "events.sqlite3"
    legacy.write_bytes(b"untouched earlier prototype")
    sys.argv = ["main.py"]
    with     patch.object(
        QStandardPaths, "writableLocation", return_value=directory
    ), patch("presentation.app.application.application_log_directory",
             return_value=root / "logs"), patch(
        "presentation.app.application.MacPasswords", MemoryPasswords
    ), patch(
        "core.protection.monitor.ProfilerMonitor.start"
    ), patch(
        "core.protection.monitor.WiFiMonitor.start"
    ), patch(
        "presentation.app.application.FileVaultCheck.start"
    ):
        result = ui.main()
    assert legacy.read_bytes() == b"untouched earlier prototype"
    data = root / "dev.lennolium.swiftguard"
    assert (data / "history" / "events.sqlite3").is_file()
    assert not (data / "development").exists()
    raise SystemExit(result)
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", script],
            cwd=PROJECT_ROOT,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_start_stays_hidden_until_tray_click_including_developer_mode(
        self,
    ) -> None:
        """
        Startup remains hidden until a tray click, including when
        developer mode is enabled.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.hide()
        s.developer_mode = True
        with patch.object(
            QSystemTrayIcon, "isSystemTrayAvailable", return_value=True
        ):
            s.start()
        s.tray_anchor_timer.stop()
        with patch.object(
            s.tray, "geometry", return_value=QRect(800, 0, 30, 30)
        ):
            for _ in range(3):
                s.anchor_when_ready()
        self.assertFalse(s.isVisible())
        self.assertFalse(any(page.isVisible() for page in s.boxes.values()))
        self.assertTrue(s.tray.isVisible())
        s.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
        self.assertTrue(s.isVisible())
        self.assertTrue(s.boxes["developer"].isVisible())

    def test_start_without_tray_keeps_app_reachable(self) -> None:
        """
        Without a system tray, startup keeps the application reachable.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.hide()
        with (
            patch.object(
                QSystemTrayIcon, "isSystemTrayAvailable", return_value=False
            ),
            self.assertLogs("presentation", level="WARNING"),
        ):
            s.start()
        self.assertTrue(s.isVisible())

    def test_event_count_is_in_header_and_device_footer_is_removed(
        self,
    ) -> None:
        """
        The event count appears in the page header and the obsolete
        device footer is absent.

        :return: None.
        :rtype: None
        """

        s = self.controller
        header = s.boxes["events"].body.itemAt(0).layout()
        self.assertIs(header.itemAt(1).widget(), s.count)
        self.assertIs(
            header.itemAt(2).widget(), s.boxes["events"].collapse_button
        )
        self.assertFalse(
            any(
                "Freigaben bleiben auch" in label.text()
                for label in s.boxes["devices"].findChildren(QLabel)
            )
        )
        self.assertTrue(s.quit_button.property("footerQuit"))
        self.assertEqual(
            s.quit_button.palette().color(QPalette.ColorRole.ButtonText),
            QColor(THEMES[s.theme].muted),
        )

    def test_auxiliary_back_buttons_share_the_header_control(self) -> None:
        """
        Use the standard header back control, returning from Shredding.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("events")
        self.app.processEvents()
        standard = s.boxes["events"].collapse_button
        for key in ("about", "sensors", "shredding"):
            s.reveal_box(key)
            self.app.processEvents()
            box = s.boxes[key]
            button = box.collapse_button
            header = box.body.itemAt(0).layout()
            self.assertIs(header.itemAt(header.count() - 1).widget(), button)
            self.assertIs(type(button), type(standard))
            self.assertEqual(button.geometry(), standard.geometry())
            button.click()
            self.assertFalse(box.isVisible())
            self.assertEqual(
                s.boxes["responses"].isVisible(), key == "shredding"
            )

    def test_back_outline_requires_keyboard_focus(self) -> None:
        """
        Paint no focus border merely because a panel was activated.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for key, box in s.boxes.items():
            with self.subTest(panel=key):
                s.reveal_box(key)
                self.app.processEvents()
                button = box.collapse_button
                button.setFocus(Qt.FocusReason.OtherFocusReason)
                self.assertTrue(button.hasFocus())
                button.focusInEvent(
                    QFocusEvent(
                        QEvent.Type.FocusIn,
                        Qt.FocusReason.ActiveWindowFocusReason,
                    )
                )
                unfocused = button.grab().toImage()
                button.focusInEvent(
                    QFocusEvent(
                        QEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason
                    )
                )
                self.assertEqual(button.grab().toImage(), unfocused)
                button.focusInEvent(
                    QFocusEvent(
                        QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason
                    )
                )
                self.assertNotEqual(button.grab().toImage(), unfocused)

    def test_event_dates_in_rows_details_and_timeline(self) -> None:
        """
        Show clocks only on today's rows and date multi-day history.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QDateTime, QLocale

        from core.protection.model import Event

        s = self.controller
        today = datetime.now().replace(hour=12, minute=34, second=56)
        yesterday = today - timedelta(days=1)
        current = Event(today, "Current", "", "USB", "")
        older = Event(
            yesterday,
            "Older",
            "",
            "System",
            "",
            category="responses",
            end_time=today,
            changes=((yesterday, "First", "1"), (today, "Second", "2")),
        )
        locale = s.languages.locale
        older_date, today_date = (
            locale.toString(QDateTime(moment).date(), QLocale.ShortFormat)
            for moment in (yesterday, today)
        )
        s.model.events[:] = [older, current]
        s.refresh_events()
        self.assertTrue(s.event_list.item(0).text().startswith("12:34   "))
        self.assertTrue(s.event_list.item(1).text().startswith(older_date))
        self.assertNotIn("12:34", s.event_list.item(1).text())
        first, second = s.event_details(older).splitlines()
        self.assertTrue(first.startswith(older_date))
        self.assertTrue(second.startswith(today_date))
        self.assertEqual(s.timeline.endpoint_stamp(0), older_date)
        self.assertEqual(s.timeline.endpoint_stamp(1), today_date)
        s.timeline.set_events([current], 0)
        self.assertEqual(s.timeline.endpoint_stamp(0), "12:34:56")

    def test_device_list_merges_ports_and_clears_only_unprotected_rows(
        self,
    ) -> None:
        """
        Group USB observations without forgetting protected inventory.

        :return: None.
        :rtype: None
        """

        from core.protection.model import Device, DeviceIdentity

        s = self.controller
        first = Device(
            "Drive on port A",
            "USB",
            "",
            False,
            DeviceIdentity(
                "USB",
                (
                    ("vendor_id", "1234"),
                    ("product_id", "5678"),
                    ("serial_num", "abc"),
                    ("location", "A"),
                ),
            ),
        )
        assert first.identity is not None
        attributes = dict(first.identity.attributes)
        second = replace(
            first,
            name="Drive on port B",
            connected=True,
            identity=DeviceIdentity(
                "USB", tuple((attributes | {"location": "B"}).items())
            ),
        )
        approved = Device("Approved", "USB", "", False)
        switch = Device("Tether", "USB", "", False)
        untrusted = Device("Forget", "Bluetooth", "", False)
        s.model.devices = {
            entry.name: entry
            for entry in (first, second, approved, switch, untrusted)
        }
        s.model.trusted = {approved.name}
        s.model.dead_man_switches = {switch.name}
        s.reveal_box("devices")
        s.refresh_devices()
        self.assertNotIn(first.name, s.device_rows)
        self.assertIn(second.name, s.device_rows)
        history_before = list(s.model.events)
        self.assertEqual(s.forget_devices.property("role"), "notice")
        parent_layout = s.forget_devices.parentWidget().layout()
        self.assertEqual(
            parent_layout.itemAt(
                parent_layout.indexOf(s.forget_devices)
            ).alignment(),
            Qt.AlignmentFlag.AlignHCenter,
        )
        s.forget_devices.click()
        s.refresh_devices()
        self.assertEqual(
            set(s.device_rows), {second.name, approved.name, switch.name}
        )
        self.assertEqual(s.model.trusted, {approved.name})
        self.assertEqual(s.model.dead_man_switches, {switch.name})
        self.assertEqual(s.model.events, history_before)
        s.model.devices[untrusted.name] = replace(untrusted, connected=True)
        s.refresh_devices()
        self.assertIn(untrusted.name, s.device_rows)
        s.model.devices[untrusted.name] = untrusted
        s.refresh_devices()
        self.assertIn(untrusted.name, s.device_rows)

    def test_device_tile_counts_connected_display_groups(self) -> None:
        """
        Count grouped connected devices consistently across the UI.

        :return: None.
        :rtype: None
        """

        from core.protection.model import Device, DeviceIdentity
        from presentation.views.status import _render_navigation_lock

        s = self.controller

        def usb(
            name: str,
            serial: str,
            location: str,
        ) -> Device:
            """
            Create a connected USB fixture with a stable identity.

            :param name: Display name.
            :type name: str
            :param serial: Device serial number.
            :type serial: str
            :param location: USB location.
            :type location: str
            :return: Connected USB fixture.
            :rtype: Device
            """

            return Device(
                name,
                "USB",
                "",
                True,
                DeviceIdentity(
                    "USB",
                    (
                        ("vendor_id", "2109"),
                        ("product_id", "0817"),
                        ("serial_num", serial),
                        ("location", location),
                    ),
                ),
            )

        first = usb("Hub A", "", "A")
        second = usb("Hub B", "", "B")
        approved = usb("Hub C", "", "C")
        unique = usb("Drive", "serial", "D")
        s.model.devices = {
            entry.name: entry for entry in (first, second, approved, unique)
        }
        s.model.trusted = {approved.name}
        s.model.dead_man_switches.clear()
        s.refresh()
        self.assertEqual(len(s.model.devices), 4)
        self.assertEqual(s.open_buttons["devices"].hint, "3 connected")
        self.assertIn("3 connected", s.open_buttons["devices"].toolTip())
        self.assertIn("3", s.device_sections[True][1].text())
        self.assertIn("3", s.device_scope.itemText(1))

        s.device_search.setText("no match")
        s.refresh()
        self.assertEqual(s.open_buttons["devices"].hint, "3 connected")
        _render_navigation_lock(s, True)
        self.assertEqual(s.open_buttons["devices"].locked_hint, "3 connected")
        _render_navigation_lock(s, False)
        s.device_search.clear()
        s.model.devices[unique.name] = replace(unique, connected=False)
        s.refresh()
        self.assertEqual(s.open_buttons["devices"].hint, "2 connected")
        self.assertIn("2", s.device_scope.itemText(1))

    def test_cleared_device_rows_stay_hidden_after_restart(self) -> None:
        """
        Persist clearing and reset the filter after a fresh connection.

        :return: None.
        :rtype: None
        """

        import tempfile

        from core.protection.model import Device
        from core.storage.settings import ConfigurationStore
        from tests.core.storage.test_settings import MemoryPasswords

        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as directory:
            path = Path(directory) / "settings.enc"
            passwords = MemoryPasswords()
            device = Device("Remembered fixture", "USB", "", False)
            for generation in range(3):
                store = ConfigurationStore(path, passwords)
                window = SwiftGuardWindow(
                    monitoring=False, configuration_store=store
                )
                try:
                    window.model.devices = {device.name: device}
                    window.refresh_devices()
                    if generation == 0:
                        window.forget_devices.click()
                        self.assertNotIn(device.name, window.device_rows)
                        self.assertTrue(window.session.preferences.flush())
                    elif generation == 1:
                        self.assertNotIn(device.name, window.device_rows)
                        window.model.devices[device.name] = replace(
                            device, connected=True
                        )
                        window.refresh_devices()
                        self.assertIn(device.name, window.device_rows)
                        window.model.devices[device.name] = device
                        window.refresh_devices()
                        self.assertIn(device.name, window.device_rows)
                        self.assertTrue(window.session.preferences.flush())
                    else:
                        self.assertIn(device.name, window.device_rows)
                finally:
                    window.close()
                    window.deleteLater()
                    self.app.processEvents()

    def test_failed_device_clear_restores_rows_and_surfaces_failure(
        self,
    ) -> None:
        """
        Do not retain a success-shaped filter after a failed commit.

        :return: None.
        :rtype: None
        """

        import tempfile

        from core.protection.model import Device
        from core.storage.settings import ConfigurationStore
        from tests.core.storage.test_settings import MemoryPasswords

        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as directory:
            store = ConfigurationStore(
                Path(directory) / "settings.enc", MemoryPasswords()
            )
            window = SwiftGuardWindow(
                monitoring=False, configuration_store=store
            )
            try:
                device = Device("Remembered fixture", "USB", "", False)
                window.model.devices = {device.name: device}
                window.refresh_devices()
                window.forget_devices.click()
                self.assertNotIn(device.name, window.device_rows)
                with (
                    patch.object(store, "write", side_effect=OSError),
                    self.assertLogs(
                        "core.storage.preference_writer", level="ERROR"
                    ),
                ):
                    self.assertFalse(window.session.preferences.flush())
                self.assertIn(device.name, window.device_rows)
                self.assertTrue(store.failed)
                self.assertFalse(window.configuration_notice.isHidden())
            finally:
                window.close()
                window.deleteLater()
                self.app.processEvents()

    def test_camera_feedback_sits_below_webcam_option(self) -> None:
        """
        Keep camera feedback below its checkbox and separate from mail.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("responses")
        s.rule_email.setChecked(True)
        s.session.notifications.status_changed.emit(
            "camera", "Camera access granted", True
        )
        self.app.processEvents()
        self.assertTrue(s.camera_status.isVisible())
        box = s.boxes["responses"]
        self.assertGreater(
            s.camera_status.mapTo(box, QPoint()).y(),
            s.rule_webcam.mapTo(box, s.rule_webcam.rect().bottomLeft()).y(),
        )
        self.assertTrue(s.notification_status.isHidden())
        s.rule_email.setChecked(False)
        self.assertTrue(s.camera_status.isHidden())

    def test_denied_webcam_opt_in_is_cleared(self) -> None:
        """
        Uncheck denied webcam access without disabling email.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.rule_email.setChecked(True)
        with patch.object(s.session.camera, "request_permission") as request:
            s.rule_webcam.setChecked(True)
        request.assert_called_once()
        self.assertTrue(s.model.rule.webcam)
        s.session.camera.permission_changed.emit(False)
        self.assertFalse(s.rule_webcam.isChecked())
        self.assertFalse(s.model.rule.webcam)
        self.assertTrue(s.model.rule.email)
        self.assertIn("Camera access not granted", s.camera_status.text())

    def test_quit_dialog_is_compact_with_plain_warning_and_short_copy(
        self,
    ) -> None:
        """
        The quit dialog uses a compact layout, a plain warning mark, and
        concise copy.

        :return: None.
        :rtype: None
        """

        prompt = QuitDialog(self.controller)
        try:
            self.assertEqual(prompt.width(), 410)
            warning = prompt.findChild(QLabel, "quitWarning")
            self.assertEqual(warning.text(), "!")
            self.assertIn(
                THEMES[self.controller.theme].accent, warning.styleSheet()
            )
            self.assertIn("48px", warning.styleSheet())
            prompt.show()
            self.app.processEvents()
            title = next(
                label
                for label in prompt.findChildren(QLabel)
                if label.text() == "Quit swiftGuard?"
            )
            note = next(
                label
                for label in prompt.findChildren(QLabel)
                if label.text() == "Quitting stops protection."
            )
            self.assertLess(
                warning.geometry().right(), title.geometry().left()
            )
            self.assertEqual(title.x(), note.x())
            block_center = (
                title.geometry().top() + note.geometry().bottom()
            ) / 2
            self.assertLessEqual(
                abs(warning.geometry().center().y() - block_center), 2
            )
            self.assertTrue(warning.pixmap().isNull())
            text = " ".join(
                label.text() for label in prompt.findChildren(QLabel)
            )
            self.assertNotIn("Geräte, Verbindungen", text)
            self.assertIn("stops protection", text)
        finally:
            prompt.deleteLater()

    def test_countdown_paints_only_centered_number(self) -> None:
        """
        The countdown ring paints exactly one centered numeric label.

        :return: None.
        :rtype: None
        """

        ring = self.controller.countdown_ring
        ring.set_countdown(25, 30)
        from PySide6.QtGui import QPainter as RealPainter

        class RecordingPainter(RealPainter):
            """
            Record text-painting calls made while rendering the
            countdown ring.
            """

            texts: ClassVar[list[tuple[object, ...]]] = []

            def drawText(
                self,
                *args: object,
            ) -> QRect | None:
                """
                Record arguments and forward a text-painting call to the
                real painter.

                :param args: Positional arguments passed to
                :meth:`QPainter.drawText`.
                :type args: object
                :return: Text bounds for rectangle-based overloads,
                    otherwise None.
                :rtype: QRect or None
                """

                self.texts.append(args)
                return super().drawText(*args)

        with patch(
            "presentation.components.controls.QPainter", RecordingPainter
        ):
            ring.grab()
        self.assertEqual(len(RecordingPainter.texts), 1)
        self.assertEqual(RecordingPainter.texts[0][-1], "25")
        self.assertEqual(RecordingPainter.texts[0][0], ring.rect())

    def test_countdown_ticks_skip_full_refresh_and_resize_work(self) -> None:
        """
        Update remaining time without refreshing unrelated pages or
        refitting layout.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.simulate("usb")
        self.app.processEvents()
        with (
            patch.object(s, "refresh_devices") as devices,
            patch.object(s, "refresh_events") as events,
            patch.object(s.fit_timer, "start") as fit,
        ):
            advance_countdown(s.model)
            self.assertEqual(s.rendered_countdown, s.model.countdown)
            self.assertIn(str(s.model.countdown), s.note.text())
            devices.assert_not_called()
            events.assert_not_called()
            fit.assert_not_called()

    def test_normal_window_has_no_synthetic_state_or_simulation_access(
        self,
    ) -> None:
        """
        Start without fixture history, devices or approvals outside
        development mode.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            self.assertEqual(window.model.events, [])
            self.assertEqual(window.model.devices, {})
            self.assertEqual(window.model.trusted, set())
            with self.assertRaises(RuntimeError):
                window.model.simulate("usb")
        finally:
            window.close()
            window.deleteLater()

    def test_shredding_estimate_rows_total_and_warning(self) -> None:
        """
        Render estimates without filesystem work.

        :return: None.
        :rtype: None
        """

        from core.protection.shred_estimate import Estimate
        from presentation.pages.shredding import refresh_shredding

        window = self.controller
        window.shred_paths = ("/fixture/a", "/fixture/b")
        window.shred_estimates.select(window.shred_paths)
        window.shred_estimates.results = {
            "/fixture/a": Estimate(1024, 1024, 1),
            "/fixture/b": Estimate(2048, 7 * 1024**3, 1),
        }
        refresh_shredding(window)
        first = window.shred_list.item(0)
        self.assertEqual(first.sizeHint().height(), 62)
        self.assertIn("1 KiB", first.data(Qt.ItemDataRole.UserRole + 1))
        self.assertIn("3 KiB", window.shred_estimate_summary.text())
        self.assertIn("exceeds 120", window.shred_estimate_summary.text())
        window.shred_estimates.results["/fixture/a"] = None
        refresh_shredding(window)
        self.assertIn("unavailable", window.shred_estimate_summary.text())

    def test_file_blocking_app_label_is_localized(self) -> None:
        """
        Describe file holders rather than arbitrary apps.

        :return: None.
        :rtype: None
        """

        window = self.controller
        self.assertEqual(
            window.rule_shred_force.text(), "Close file-blocking apps"
        )
        window.languages.set_language("de")
        self.assertEqual(
            window.rule_shred_force.text(),
            "Dateiblockierende Apps schließen",
        )

    def test_shredding_estimate_refreshes_when_window_reopens(self) -> None:
        """
        Refresh estimates automatically when the panel reopens.

        :return: None.
        :rtype: None
        """

        window = self.controller
        with patch.object(window.shred_estimates, "refresh") as refresh:
            window.reveal_box("shredding")
            refresh.assert_called_once()
            window.reveal_box("shredding")
            refresh.assert_called_once()
            window.boxes["shredding"].hide()
            window.reveal_box("shredding")
            self.assertEqual(refresh.call_count, 2)

    def test_shredding_estimate_fits_in_narrow_list(self) -> None:
        """
        Keep complete estimates accessible even in a narrow list.

        :return: None.
        :rtype: None
        """

        from PySide6.QtGui import QFontMetrics

        from core.protection.shred_estimate import Estimate
        from presentation.pages.shredding import refresh_shredding

        window = self.controller
        window.reveal_box("shredding")
        window.shred_list.setFixedWidth(220)
        path = "/fixture/long-filename"
        window.shred_paths = (path,)
        window.shred_estimates.select(window.shred_paths)
        for language in ("en", "de"):
            window.languages.set_language(language)
            for value in (Estimate(830 * 1024**2 + 300_000, 10**15, 1), None):
                window.shred_estimates.results = {path: value}
                refresh_shredding(window)
                self.app.processEvents()
                item = window.shred_list.item(0)
                row = window.shred_list.visualItemRect(item)
                text = item.data(Qt.ItemDataRole.UserRole + 1)
                font = window.shred_list.font()
                font.setPixelSize(11)
                font.setBold(False)
                self.assertGreaterEqual(
                    row.width() - 100,
                    QFontMetrics(font).horizontalAdvance(text),
                )
                self.assertGreater(
                    window.shred_list.horizontalScrollBar().maximum(), 0
                )
                self.assertEqual(item.sizeHint().height(), 62)
                if value is not None:
                    self.assertIn("830 MiB", text)
                    self.assertNotIn("830.", text)

    def test_shredding_picker_waits_for_permission_and_saves_silently(
        self,
    ) -> None:
        """
        Keep unchecked targets out of preferences with silent success.

        :return: None.
        :rtype: None
        """

        from presentation.pages.shredding import add_paths

        window = self.controller
        with patch.object(
            window.session.helper, "check_paths", return_value=True
        ) as check:
            add_paths(window, ["/fixture/a", "/fixture/a", "/fixture/b"])
            check.assert_called_once_with((), ("/fixture/a", "/fixture/b"))
            self.assertEqual(window.shred_paths, ())
            self.assertEqual(
                window.session.preferences.preferences.shred_paths, ()
            )
            self.assertFalse(window.shred_check_note.isHidden())
            self.assertFalse(window.shred_add_files.isEnabled())
            self.assertFalse(window.shred_add_folder.isEnabled())
            add_paths(window, ["/fixture/ignored"])
            check.assert_called_once()
            window.session.helper.permissions_result.emit(
                (), ("/fixture/a", "/fixture/b"), (), ""
            )
            self.assertEqual(window.shred_paths, ("/fixture/a", "/fixture/b"))
            self.assertEqual(
                window.session.preferences.preferences.shred_paths,
                window.shred_paths,
            )
            self.assertTrue(window.shred_error.isHidden())
            self.assertTrue(window.shred_check_note.isHidden())
            self.assertTrue(window.shred_add_files.isEnabled())
            add_paths(window, ["/fixture/a"])
            add_paths(window, [])
            check.assert_called_once()

    def test_shredding_access_guidance_precedes_confirmed_selection(
        self,
    ) -> None:
        """
        Confirm copying and access before foreground selection.

        :return: None.
        :rtype: None
        """

        from presentation.pages.shredding import HELPER_PATH

        window = self.controller
        with (
            patch(
                "presentation.pages.shredding.QFileDialog.getOpenFileNames",
                return_value=([], ""),
            ) as files,
            patch(
                "presentation.pages.shredding.QFileDialog."
                "getExistingDirectory",
                return_value="",
            ) as folder,
            patch.object(QApplication.clipboard(), "setText") as clipboard,
        ):
            window.shred_add_files.click()
            prompt = window.shred_access_prompt
            self.assertIsNotNone(prompt)
            assert prompt is not None
            self.assertEqual(prompt.path.text(), HELPER_PATH)
            from presentation.components.widgets import clamp_rect

            centered = QRect(QPoint(), prompt.size())
            centered.moveCenter(window.boxes["shredding"].geometry().center())
            self.assertEqual(
                prompt.pos(),
                clamp_rect(
                    centered, prompt.screen().availableGeometry()
                ).topLeft(),
            )
            self.assertTrue(prompt.path.isReadOnly())
            self.assertEqual(
                prompt.path.cursor().shape(), Qt.CursorShape.IBeamCursor
            )
            self.assertTrue(prompt.title.movable)
            self.assertEqual(
                prompt.title.cursor().shape(), Qt.CursorShape.SizeAllCursor
            )
            self.assertFalse(prompt.copy_action.icon().isNull())
            self.assertFalse(hasattr(prompt, "copy_button"))
            prompt.move(prompt.screen().availableGeometry().topLeft())
            initial = prompt.pos()
            pointer = prompt.title.mapToGlobal(QPoint(10, 10))
            QTest.mousePress(
                prompt.title, Qt.MouseButton.LeftButton, pos=QPoint(10, 10)
            )
            QApplication.sendEvent(
                prompt.title,
                QMouseEvent(
                    QEvent.Type.MouseMove,
                    QPointF(40, 30),
                    QPointF(pointer + QPoint(30, 20)),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                ),
            )
            self.assertEqual(prompt.pos(), initial + QPoint(30, 20))
            QTest.mouseRelease(
                prompt.title, Qt.MouseButton.LeftButton, pos=QPoint(40, 30)
            )
            self.assertIsNone(prompt.title.offset)
            from unittest.mock import Mock

            secondary = Mock()
            secondary.availableGeometry.return_value = QRect(
                2000, 0, 1600, 1000
            )
            prompt.title.offset = QPoint(10, 10)
            with (
                patch(
                    "presentation.components.widgets.QApplication.screenAt",
                    return_value=secondary,
                ) as screen_at,
                patch.object(prompt, "move") as move,
            ):
                prompt.title.mouseMoveEvent(
                    QMouseEvent(
                        QEvent.Type.MouseMove,
                        QPointF(10, 10),
                        QPointF(2400, 300),
                        Qt.MouseButton.NoButton,
                        Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier,
                    )
                )
                screen_at.assert_called_once_with(QPoint(2400, 300))
                move.assert_called_once_with(QPoint(2390, 290))
            prompt.title.offset = None
            files.assert_not_called()
            prompt.copy_action.trigger()
            clipboard.assert_called_once_with(HELPER_PATH)
            self.assertEqual(prompt.copy_timer.interval(), 2000)
            self.assertTrue(prompt.copy_timer.isActive())
            checked_icon = prompt.copy_action.icon().cacheKey()
            prompt.copy_timer.timeout.emit()
            self.assertNotEqual(
                prompt.copy_action.icon().cacheKey(), checked_icon
            )
            self.assertFalse(hasattr(prompt, "hide_notice"))
            self.assertFalse(hasattr(prompt, "continue_button"))
            with patch.object(prompt, "isActiveWindow", return_value=True):
                prompt.access_checked("accessible")
            files.assert_called_once()
            self.assertIsNone(window.shred_access_prompt)
            self.assertEqual(window.shred_paths, ())
            window.shred_add_folder.click()
            prompt = window.shred_access_prompt
            assert prompt is not None
            with patch.object(prompt, "isActiveWindow", return_value=True):
                prompt.access_checked("accessible")
            folder.assert_called_once()
            self.assertIsNone(window.shred_access_prompt)

    def test_shredding_privacy_denial_overrides_hidden_guidance(self) -> None:
        """
        Probe later requests and never treat denial as approval.

        :return: None.
        :rtype: None
        """

        from unittest.mock import Mock

        from presentation.pages.shredding import request_picker

        window = self.controller
        window.session.preferences.edit(
            shred_access_notice_seen=True,
            shred_access_notice_hidden=True,
        )
        for state in ("denied", "accessible", "unavailable"):
            with (
                self.subTest(state=state),
                patch.object(
                    window.session.helper,
                    "check_privacy_access",
                    return_value=True,
                ) as probe,
            ):
                picker = Mock()
                request_picker(window, picker)
                probe.assert_called_once()
                self.assertTrue(window.shred_access_checking)
                picker.assert_not_called()
                callback = probe.call_args.args[0]
                self.assertIsNone(window.shred_access_prompt)
                with patch.object(
                    QApplication,
                    "applicationState",
                    return_value=Qt.ApplicationState.ApplicationActive,
                ):
                    callback(state)
                if state != "accessible":
                    prompt = window.shred_access_prompt
                    assert prompt is not None
                    picker.assert_not_called()
                    probe.call_args.args[0](state)
                    self.assertTrue(prompt.probe_timer.isActive())
                    prompt.reject()
                else:
                    picker.assert_called_once()
                    self.assertIsNone(window.shred_access_prompt)
                self.assertEqual(window.shred_paths, ())

    def test_dead_man_device_controls_are_exclusive_and_ordered(self) -> None:
        """
        Swap the active button without moving its left/right position.

        :return: None.
        :rtype: None
        """

        window = self.controller
        for language in ("en", "de"):
            window.languages.set_language(language)
            for name in tuple(window.model.devices)[:2]:
                with self.subTest(language=language, name=name):
                    window.model.set_dead_man_switch(name, False)
                    window.model.set_trusted(name, True)
                    switch = window.dead_man_controls[name]
                    approval = window.trust_controls[name]
                    self.assertFalse(switch.isChecked())
                    self.assertEqual(switch.text(), "")
                    self.assertEqual(switch.property("role"), "icon")
                    self.assertTrue(approval.isChecked())
                    self.assertTrue(switch.toolTip())
                    switch.click()
                    self.assertIn(name, window.model.dead_man_switches)
                    self.assertNotIn(name, window.model.trusted)
                    self.assertTrue(switch.isChecked())
                    self.assertTrue(switch.text())
                    self.assertIsNone(switch.property("role"))
                    self.assertEqual(approval.property("role"), "icon")
                    self.assertEqual(approval.text(), "")
                    self.assertTrue(approval.isEnabled())
                    self.assertEqual(len(switch.toolTip().splitlines()), 3)
                    self.assertFalse(approval.icon().isNull())
                    layout = window.device_rows[name].layout()
                    assert layout is not None
                    self.assertLess(
                        layout.indexOf(switch), layout.indexOf(approval)
                    )
                    switch.click()
                    self.assertFalse(switch.isChecked())
                    self.assertTrue(approval.isEnabled())
                    self.assertNotIn(name, window.model.trusted)
                    approval.click()
                    self.assertIn(name, window.model.trusted)
                    switch.click()
                    approval.click()
                    self.assertIn(name, window.model.trusted)
                    self.assertNotIn(name, window.model.dead_man_switches)
                    window.model.set_trusted(name, False)
                    switch.click()
                    switch.click()
                    self.assertNotIn(name, window.model.trusted)
                    self.assertNotIn(name, window.model.dead_man_switches)

    def test_device_action_width_animation_retargets_without_jumps(
        self,
    ) -> None:
        """
        Animate visible controls and settle hidden controls immediately.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QVariantAnimation

        from presentation.pages.devices import animate_width

        button = QPushButton(self.controller)
        button.show()
        animate_width(button, 32)
        animate_width(button, 160)
        animation = button.findChild(QVariantAnimation, "deviceActionWidth")
        assert animation is not None
        self.assertEqual(animation.duration(), 180)
        animation.setCurrentTime(90)
        halfway = button.width()
        self.assertGreater(halfway, 32)
        self.assertLess(halfway, 160)
        animate_width(button, 160)
        self.assertEqual(animation.currentTime(), 90)
        animate_width(button, 32)
        self.assertEqual(button.width(), halfway)
        animation.setCurrentTime(180)
        self.assertEqual(button.width(), 32)
        button.hide()
        animate_width(button, 134)
        self.assertEqual(button.width(), 134)
        self.assertNotEqual(animation.state(), QVariantAnimation.State.Running)

    def test_tray_uses_the_screen_containing_its_menu_icon(self) -> None:
        """
        Anchor the main window on secondary or tertiary displays.

        :return: None.
        :rtype: None
        """

        from unittest.mock import Mock

        window = self.controller
        for left in (-1600, 2000):
            with self.subTest(left=left):
                tray = Mock()
                tray.geometry.return_value = QRect(left + 800, 0, 22, 24)
                screen = Mock()
                screen.availableGeometry.return_value = QRect(
                    left, 24, 1600, 1000
                )
                with (
                    patch.object(window, "tray", tray),
                    patch(
                        "presentation.window.QApplication.screenAt",
                        return_value=screen,
                    ) as screen_at,
                    patch.object(window, "move") as move,
                    patch.object(window, "arrange"),
                    patch.object(window, "refresh_status"),
                ):
                    window.open_from_tray()
                    screen_at.assert_called_once_with(
                        tray.geometry.return_value.center()
                    )
                    move.assert_called_once_with(
                        QPoint(
                            tray.geometry.return_value.center().x()
                            - window.width() // 2,
                            26,
                        )
                    )

    def test_shredding_background_access_waits_for_focus_and_shutdown(
        self,
    ) -> None:
        """
        Avoid guidance flashes and retire selection on shutdown.

        :return: None.
        :rtype: None
        """

        from unittest.mock import Mock

        from presentation.pages.shredding import request_picker

        window = self.controller
        picker = Mock()
        with (
            patch.object(
                window.session.helper,
                "check_privacy_access",
                return_value=True,
            ) as probe,
            patch(
                "presentation.pages.shredding.show_access_guidance"
            ) as guidance,
            patch("presentation.pages.shredding.QTimer.singleShot") as timer,
            patch.object(
                QApplication,
                "applicationState",
                return_value=Qt.ApplicationState.ApplicationInactive,
            ) as active,
            patch(
                "presentation.pages.shredding.perf_counter",
                return_value=10.0,
            ) as clock,
            self.assertLogs(
                "presentation.pages.shredding", level="DEBUG"
            ) as logs,
        ):
            request_picker(window, picker)
            request_picker(window, picker)
            probe.assert_called_once()
            clock.return_value = 10.25
            probe.call_args.args[0]("accessible")
            picker.assert_not_called()
            guidance.assert_not_called()
            self.assertTrue(window.shred_access_checking)
            self.assertEqual(timer.call_args.args[:2], (200, window))
            active.return_value = Qt.ApplicationState.ApplicationActive
            clock.return_value = 12.0
            timer.call_args.args[2]()
            picker.assert_called_once()
            self.assertFalse(window.shred_access_checking)
            guidance.assert_not_called()
            self.assertIn(
                "phase=access_reply elapsed_ms=250.0", logs.output[0]
            )
            self.assertIn(
                "phase=before_native_dialog elapsed_ms=2000.0 "
                "foreground_wait_ms=1750.0",
                logs.output[1],
            )

            request_picker(window, picker)
            self.assertEqual(probe.call_count, 2)
            callback = probe.call_args.args[0]
            window.shutdown_resources(False)
            callback("accessible")
            picker.assert_called_once()
            guidance.assert_not_called()
            self.assertFalse(window.shred_access_checking)

    def test_shredding_access_polling_is_serial_and_foreground_only(
        self,
    ) -> None:
        """
        Wait for focus and retire timer work and late callbacks safely.

        :return: None.
        :rtype: None
        """

        from unittest.mock import Mock

        from presentation.pages.shredding import show_access_guidance

        window = self.controller
        picker = Mock()
        with patch.object(
            window.session.helper, "check_privacy_access", return_value=True
        ) as probe:
            show_access_guidance(window, picker, "denied")
            prompt = window.shred_access_prompt
            assert prompt is not None
            self.assertEqual(prompt.probe_timer.interval(), 2000)
            prompt.poll_access()
            probe.assert_called_once()
            callback = probe.call_args.args[0]
            callback("denied")
            self.assertTrue(prompt.probe_timer.isActive())
            prompt.probe_timer.timeout.emit()
            self.assertEqual(probe.call_count, 2)
            with patch.object(prompt, "isActiveWindow", return_value=False):
                probe.call_args.args[0]("accessible")
                self.assertEqual(
                    prompt.access_note.text(),
                    "Helper test access confirmed. Return to this window "
                    "to open selection.",
                )
                picker.assert_not_called()
                self.assertTrue(prompt.probe_timer.isActive())
            with patch.object(prompt, "isActiveWindow", return_value=True):
                prompt.probe_timer.timeout.emit()
                self.assertEqual(probe.call_count, 3)
                picker.assert_not_called()
                probe.call_args.args[0]("accessible")
            picker.assert_called_once()
            self.assertTrue(prompt.retired)
            self.assertFalse(prompt.probe_timer.isActive())
            callback("accessible")
            picker.assert_called_once()
            self.assertIsNone(window.shred_access_prompt)

            cancelled = Mock()
            show_access_guidance(window, cancelled, "denied")
            prompt = window.shred_access_prompt
            assert prompt is not None
            callback = probe.call_args.args[0]
            prompt.copy_action.trigger()
            prompt.reject()
            callback("accessible")
            cancelled.assert_not_called()
            self.assertFalse(prompt.copy_timer.isActive())
            self.assertFalse(prompt.probe_timer.isActive())
            self.assertFalse(window.shred_access_checking)

    def test_shredding_access_guidance_is_localized_and_reused(
        self,
    ) -> None:
        """
        Preserve one localized prompt while access is unavailable.

        :return: None.
        :rtype: None
        """

        from unittest.mock import Mock

        from presentation.pages.shredding import request_picker

        window = self.controller
        for language, title in (
            ("en", "Helper Full Disk Access"),
            ("de", "Festplattenvollzugriff für den Helper"),
        ):
            window.languages.set_language(language)
            window.session.preferences.edit(shred_access_notice_seen=False)
            with self.subTest(language=language):
                picker = Mock()
                request_picker(window, picker)
                prompt = window.shred_access_prompt
                assert prompt is not None
                self.assertEqual(prompt.windowTitle(), title)
                request_picker(window, picker)
                self.assertIs(window.shred_access_prompt, prompt)
                picker.assert_not_called()
                with patch(
                    "presentation.pages.shredding.QDesktopServices.openUrl",
                    return_value=True,
                ):
                    prompt.settings_button.click()
                picker.assert_not_called()
                prompt.reject()
                picker.assert_not_called()

    def test_shredding_access_guidance_cancel_and_settings_failure(
        self,
    ) -> None:
        """
        Keep refusal and failed settings opening explicit and inert.

        :return: None.
        :rtype: None
        """

        window = self.controller
        with patch(
            "presentation.pages.shredding.QFileDialog.getOpenFileNames",
            return_value=([], ""),
        ) as files:
            window.shred_add_files.click()
            prompt = window.shred_access_prompt
            assert prompt is not None
            with (
                patch(
                    "presentation.pages.shredding.QDesktopServices.openUrl",
                    return_value=False,
                ) as open_url,
                self.assertLogs("presentation.pages.shredding", "ERROR"),
            ):
                prompt.settings_button.click()
                self.assertIn(
                    "Privacy_AllFiles", open_url.call_args.args[0].toString()
                )
                self.assertFalse(prompt.feedback.isHidden())
            prompt.reject()
            self.assertIsNone(window.shred_access_prompt)
            files.assert_not_called()
            self.assertFalse(
                window.session.preferences.preferences.shred_access_notice_hidden
            )
            window.shred_add_files.click()
            assert window.shred_access_prompt is not None
            window.shutdown_resources(False)
            files.assert_not_called()
            self.assertIsNone(window.shred_access_prompt)

    def test_shredding_reselection_keeps_paths_unselected_until_approved(
        self,
    ) -> None:
        """
        Recheck reselected targets without a retry button.

        :return: None.
        :rtype: None
        """

        from presentation.pages.shredding import add_paths

        window = self.controller
        with patch.object(
            window.session.helper, "check_paths", return_value=True
        ) as check:
            add_paths(window, ["/fixture/safe", "/fixture/blocked"])
            with self.assertLogs("presentation.pages.shredding", "WARNING"):
                window.session.helper.permissions_result.emit(
                    (), ("/fixture/safe",), ("/fixture/blocked",), "file_busy"
                )
            self.assertEqual(window.shred_paths, ("/fixture/safe",))
            self.assertIn("locked", window.shred_error.text())
            self.assertFalse(hasattr(window, "shred_retry"))
            check.assert_called_once()
            add_paths(window, ["/fixture/blocked"])
            self.assertEqual(check.call_count, 2)
            check.assert_called_with(("/fixture/safe",), ("/fixture/blocked",))
            self.assertEqual(window.shred_paths, ("/fixture/safe",))
            window.session.helper.permissions_result.emit(
                ("/fixture/safe",), ("/fixture/blocked",), (), ""
            )
            self.assertEqual(
                window.shred_paths, ("/fixture/safe", "/fixture/blocked")
            )
            self.assertTrue(window.shred_error.isHidden())

    def test_shredding_permission_failures_are_localized(
        self,
    ) -> None:
        """
        Distinguish safe failure categories without exposing raw errors.

        :return: None.
        :rtype: None
        """

        from presentation.pages.shredding import add_paths

        window = self.controller
        for language, cases in (
            (
                "en",
                (
                    ("timeout", "after 2 minutes"),
                    ("file_busy", "locked"),
                    ("busy", "alarm action priority"),
                    ("capacity", "safety limits"),
                    ("size_limit", "exceeds 1 GiB"),
                    ("entry_limit", "256 files and folders"),
                    ("depth_limit", "64 levels"),
                    ("path_limit", "32 top-level"),
                    ("io_error", "filesystem"),
                    ("unsupported", "update the installed helper"),
                    ("unavailable", "could not confirm"),
                    ("unknown category", "helper rejected"),
                ),
            ),
            (
                "de",
                (
                    ("timeout", "nach 2 Minuten"),
                    ("file_busy", "gesperrt"),
                    ("busy", "Alarmaktion"),
                    ("capacity", "Sicherheitsgrenzen"),
                    ("size_limit", "1 GiB"),
                    ("entry_limit", "256"),
                    ("depth_limit", "64"),
                    ("path_limit", "32"),
                    ("io_error", "Dateisystem"),
                ),
            ),
        ):
            window.languages.set_language(language)
            for reason, phrase in cases:
                with (
                    self.subTest(language=language, reason=reason),
                    patch.object(
                        window.session.helper,
                        "check_paths",
                        return_value=True,
                    ) as check,
                    self.assertLogs("presentation.pages.shredding", "WARNING"),
                ):
                    add_paths(window, ["/fixture/rejected"])
                    window.session.helper.permissions_result.emit(
                        (), (), ("/fixture/rejected",), reason
                    )
                    self.assertIn(phrase, window.shred_error.text())
                    self.assertEqual(window.shred_paths, ())
                    self.assertEqual(
                        window.shred_error.toolTip(), "/fixture/rejected"
                    )
                    self.assertTrue(window.shred_add_files.isEnabled())
                    self.assertIsNone(window.shred_check_revision)
                    self.assertFalse(hasattr(window, "shred_retry"))
                    check.assert_called_once()

    def test_shredding_picker_rejects_malformed_paths_before_helper(
        self,
    ) -> None:
        """
        Relative and NUL-containing paths never reach the helper.

        :return: None.
        :rtype: None
        """

        from presentation.pages.shredding import add_paths

        window = self.controller
        with patch.object(window.session.helper, "check_paths") as check:
            for path in ("relative/file", "/fixture/\x00bad"):
                with (
                    self.subTest(path=path),
                    self.assertLogs("presentation.pages.shredding", "ERROR"),
                ):
                    add_paths(window, ["/fixture/valid", path])
                    self.assertEqual(window.shred_paths, ())
                    self.assertIsNone(window.shred_check_revision)
                    self.assertIn("absolute path", window.shred_error.text())
            check.assert_not_called()

    def test_shredding_stale_mixed_result_cannot_admit_or_report(
        self,
    ) -> None:
        """
        Discard accepted and rejected results from a stale revision.

        :return: None.
        :rtype: None
        """

        from presentation.pages.shredding import add_paths, save_selection

        window = self.controller
        with patch.object(
            window.session.helper, "check_paths", return_value=True
        ):
            add_paths(window, ["/fixture/a", "/fixture/b"])
            save_selection(window, enabled=False, paths=("/fixture/other",))
            window.session.helper.permissions_result.emit(
                (), ("/fixture/a",), ("/fixture/b",), "timeout"
            )
        self.assertEqual(window.shred_paths, ("/fixture/other",))
        self.assertIn("Selection changed", window.shred_error.text())
        self.assertNotIn("timed out", window.shred_error.text())
        self.assertTrue(window.shred_add_files.isEnabled())
        self.assertTrue(window.shred_check_note.isHidden())
        self.assertIsNone(window.shred_check_revision)

    def test_shredding_picker_excludes_denied_targets(self) -> None:
        """
        Save accepted candidates only and identify rejected targets.

        :return: None.
        :rtype: None
        """

        from presentation.pages.shredding import add_paths

        window = self.controller
        with patch.object(
            window.session.helper, "check_paths", return_value=True
        ):
            add_paths(window, ["/fixture/safe", "/fixture/link"])
            with self.assertLogs("presentation.pages.shredding", "WARNING"):
                window.session.helper.permissions_result.emit(
                    (), ("/fixture/safe",), ("/fixture/link",), "denied"
                )
        self.assertEqual(window.shred_paths, ("/fixture/safe",))
        self.assertFalse(window.shred_error.isHidden())
        self.assertIn("not added: 1", window.shred_error.text())
        self.assertEqual(window.shred_error.toolTip(), "/fixture/link")

    def test_shredding_unavailable_helper_never_admits_picker_paths(
        self,
    ) -> None:
        """
        Show an explicit failure when fixture transport is disabled.

        :return: None.
        :rtype: None
        """

        from presentation.pages.shredding import add_paths

        window = self.controller
        self.assertFalse(window.session.helper.enabled)
        with self.assertLogs("presentation.pages.shredding", "WARNING"):
            add_paths(window, ["/fixture/a"])
        self.assertEqual(window.shred_paths, ())
        self.assertIn("Nothing added", window.shred_error.text())
        self.assertFalse(window.shred_error.isHidden())
        self.assertTrue(window.shred_add_files.isEnabled())
        self.assertTrue(window.shred_check_note.isHidden())

    def test_shredding_permission_result_cannot_restore_removed_selection(
        self,
    ) -> None:
        """
        Discard stale checks even when the selection changes back.

        :return: None.
        :rtype: None
        """

        from presentation.pages.shredding import add_paths, save_selection

        window = self.controller
        with patch.object(
            window.session.helper, "check_paths", return_value=True
        ):
            add_paths(window, ["/fixture/new"])
            save_selection(window, enabled=False, paths=("/fixture/other",))
            save_selection(window, enabled=False, paths=())
            window.session.helper.permissions_result.emit(
                (), ("/fixture/new",), (), ""
            )
        self.assertEqual(window.shred_paths, ())
        self.assertIn("Selection changed", window.shred_error.text())
        self.assertFalse(window.shred_error.isHidden())
        self.assertTrue(window.shred_add_files.isEnabled())

    def test_shredding_picker_integration_uses_only_inert_permissions(
        self,
    ) -> None:
        """
        Deliver worker results through the real service into the panel.

        :return: None.
        :rtype: None
        """

        from time import monotonic

        from presentation.pages.shredding import add_paths
        from tests.core.platform.test_helper import FixtureClient

        window = self.controller
        client = FixtureClient()
        client.permission_denied.add("/fixture/link")
        results = QSignalSpy(window.session.helper.permissions_result)
        with (
            patch.object(window.session.helper, "enabled", True),
            patch.object(
                window.session.helper, "_factory", return_value=client
            ),
            self.assertLogs("presentation.pages.shredding", "WARNING"),
        ):
            add_paths(window, ["/fixture/safe", "/fixture/link"])
            self.assertEqual(window.shred_paths, ())
            deadline = monotonic() + 15
            while not results.count() and monotonic() < deadline:
                QTest.qWait(5)
            self.assertTrue(
                results.count(),
                "Permission worker did not report a result",
            )
            self.assertEqual(
                results.at(0),
                [(), ("/fixture/safe",), ("/fixture/link",), "denied"],
            )
        self.assertIsNone(window.shred_check_revision)
        self.assertEqual(window.shred_paths, ("/fixture/safe",))
        self.assertEqual(
            [call[0] for call in client.calls],
            ["LOGIN", "STATUS", "PERMISSIONS", "PERMISSIONS"],
        )
        self.assertTrue(client.closed)
        self.assertFalse(window.shred_error.isHidden())
        self.assertEqual(window.shred_error.toolTip(), "/fixture/link")

    def test_shredding_old_helper_update_hint_is_localized(self) -> None:
        """
        Explain why old installed helpers cannot verify new selections.

        :return: None.
        :rtype: None
        """

        from presentation.pages.shredding import add_paths

        window = self.controller
        for language, text in (
            ("en", "update the installed helper"),
            ("de", "Aktualisiere den installierten Helper"),
        ):
            window.languages.set_language(language)
            with (
                self.subTest(language=language),
                patch.object(
                    window.session.helper, "check_paths", return_value=True
                ),
                self.assertLogs("presentation.pages.shredding", "WARNING"),
            ):
                add_paths(window, ["/fixture/new"])
                window.session.helper.permissions_result.emit(
                    (), (), ("/fixture/new",), "unsupported"
                )
                self.assertEqual(window.shred_paths, ())
                self.assertIn(text, window.shred_error.text())
                self.assertFalse(window.shred_error.isHidden())

    def test_shredding_permission_result_after_window_close_is_ignored(
        self,
    ) -> None:
        """
        Never persist late approval on a retired window.

        :return: None.
        :rtype: None
        """

        from presentation.pages.shredding import add_paths

        window = self.controller
        with patch.object(
            window.session.helper, "check_paths", return_value=True
        ):
            add_paths(window, ["/fixture/new"])
            window.close()
            window.session.helper.permissions_result.emit(
                (), ("/fixture/new",), (), ""
            )
        self.assertEqual(window.shred_paths, ())
        self.assertEqual(
            window.session.preferences.preferences.shred_paths, ()
        )

    @patch.object(HelperService, "check_paths", new=approve_picker_paths)
    def test_shredding_selection_persists_without_deleting_files(self) -> None:
        """
        Persist files and folders and remove only their selection rows.

        :return: None.
        :rtype: None
        """

        import tempfile

        from PySide6.QtWidgets import QStyleOptionViewItem

        from core.storage.settings import ConfigurationStore
        from presentation.pages import shredding
        from tests.core.storage.test_settings import MemoryPasswords

        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as directory:
            root = Path(directory)
            file = root / "private.txt"
            file.write_text("Must remain unchanged.", encoding="utf-8")
            folder = root / "private-folder"
            folder.mkdir()
            path = root / "settings" / "swiftguard.enc"
            passwords = MemoryPasswords()
            store = ConfigurationStore(path, passwords)
            window = SwiftGuardWindow(
                monitoring=False, configuration_store=store
            )
            try:
                window.session.preferences.edit(
                    shred_access_notice_hidden=True,
                    shred_access_notice_seen=True,
                )
                window.session.preferences.flush()
                self.assertTrue(
                    window.shred_empty.isVisibleTo(window.boxes["shredding"])
                )
                with patch(
                    "presentation.pages.shredding.QFileDialog.getOpenFileNames",
                    return_value=([str(file), str(file)], ""),
                ):
                    window.shred_add_files.click()
                    prompt = window.shred_access_prompt
                    assert prompt is not None
                    with patch.object(
                        prompt, "isActiveWindow", return_value=True
                    ):
                        prompt.access_checked("accessible")
                with patch(
                    "presentation.pages.shredding.QFileDialog.getExistingDirectory",
                    return_value=str(folder),
                ):
                    window.shred_add_folder.click()
                    prompt = window.shred_access_prompt
                    assert prompt is not None
                    with patch.object(
                        prompt, "isActiveWindow", return_value=True
                    ):
                        prompt.access_checked("accessible")
                window.rule_shred.click()
                self.assertEqual(window.shred_paths, (str(file), str(folder)))
                self.assertEqual(window.shred_list.count(), 2)
                self.assertTrue(window.shred_enabled)
                self.assertTrue(
                    window.shred_list.item(0).text().startswith("1. ")
                )
                option = QStyleOptionViewItem()
                window.shred_list.itemDelegate().initStyleOption(
                    option, window.shred_list.model().index(0, 0)
                )
                self.assertEqual(option.text, "")
                item = window.shred_list.takeItem(1)
                window.shred_list.insertItem(0, item)
                window.shred_list.persist_order()
                self.assertEqual(window.shred_paths, (str(folder), str(file)))
                self.assertEqual(
                    ConfigurationStore(
                        path, passwords
                    ).preferences.shred_paths,
                    (str(folder), str(file)),
                )
                item = window.shred_list.takeItem(0)
                window.shred_list.insertItem(1, item)
                window.shred_list.persist_order()
                self.assertEqual(window.shred_paths, (str(file), str(folder)))
                window.shred_list.clearSelection()
                self.assertNotIn(str(file), str(window.model.events))
                self.assertEqual(window.model.events, [])
                window.reveal_box("shredding")
                QTest.qWait(25)
                paths = window.shred_list
                rect = paths.visualItemRect(paths.item(0))
                with patch(
                    "presentation.pages.shredding.QDrag.exec",
                    return_value=Qt.DropAction.IgnoreAction,
                ) as start_drag:
                    QTest.mousePress(
                        paths.viewport(),
                        Qt.MouseButton.LeftButton,
                        pos=rect.center(),
                    )
                    paths.startDrag(Qt.DropAction.MoveAction)
                    start_drag.assert_not_called()
                    QTest.mouseRelease(
                        paths.viewport(),
                        Qt.MouseButton.LeftButton,
                        pos=rect.center(),
                    )
                    grip = QPoint(rect.left() + 18, rect.center().y())
                    QTest.mousePress(
                        paths.viewport(), Qt.MouseButton.LeftButton, pos=grip
                    )
                    paths.startDrag(Qt.DropAction.MoveAction)
                    start_drag.assert_called_once()
                    QTest.mouseRelease(
                        paths.viewport(), Qt.MouseButton.LeftButton, pos=grip
                    )
                QTest.mouseClick(
                    paths.viewport(),
                    Qt.MouseButton.LeftButton,
                    pos=paths.remove_rect(rect).center(),
                )
                self.assertEqual(window.shred_paths, (str(folder),))
                window.reveal_box("shredding")
                window.boxes["shredding"].collapse_button.click()
                self.assertTrue(window.boxes["responses"].isVisible())
                self.assertFalse(window.boxes["shredding"].isVisible())
                self.assertEqual(
                    file.read_text(encoding="utf-8"), "Must remain unchanged."
                )
                self.assertTrue(folder.is_dir())
                with patch(
                    "presentation.pages.shredding.QFileDialog.getOpenFileNames",
                    return_value=([], ""),
                ):
                    shredding.choose_files(window)
                self.assertEqual(window.shred_paths, (str(folder),))
            finally:
                window.close()
                window.deleteLater()
            restored = SwiftGuardWindow(
                monitoring=False,
                configuration_store=ConfigurationStore(path, passwords),
            )
            try:
                self.assertTrue(restored.rule_shred.isChecked())
                self.assertEqual(restored.shred_paths, (str(folder),))
                self.assertEqual(restored.shred_list.count(), 1)
            finally:
                restored.close()
                restored.deleteLater()

    @patch.object(HelperService, "check_paths", new=approve_picker_paths)
    def test_shredding_failed_save_restores_selection(self) -> None:
        """
        Reject a shredding selection when encryption cannot commit.

        :return: None.
        :rtype: None
        """

        import tempfile

        from core.storage.settings import ConfigurationStore
        from presentation.pages.shredding import add_paths
        from tests.core.storage.test_settings import MemoryPasswords

        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as directory:
            store = ConfigurationStore(
                Path(directory) / "settings" / "swiftguard.enc",
                MemoryPasswords(),
            )
            window = SwiftGuardWindow(
                monitoring=False, configuration_store=store
            )
            try:
                with (
                    patch.object(store, "write", side_effect=OSError),
                    self.assertLogs(
                        "presentation.pages.shredding", level="ERROR"
                    ),
                ):
                    add_paths(window, [str(Path(directory) / "file")])
                self.assertEqual(window.shred_paths, ())
                self.assertEqual(window.shred_list.count(), 0)
                self.assertFalse(window.shred_add_files.isEnabled())
                self.assertFalse(window.configuration_notice.isHidden())
            finally:
                window.close()
                window.deleteLater()

    @patch.object(HelperService, "check_paths", new=approve_picker_paths)
    def test_shredding_row_regions_tooltips_and_keyboard(self) -> None:
        """
        Bound cross hit testing and preserve invisible selection focus.

        :return: None.
        :rtype: None
        """

        from PySide6.QtGui import QHelpEvent
        from PySide6.QtWidgets import QToolTip

        from presentation.pages.shredding import add_paths

        window = self.controller
        add_paths(window, ["/private/first.txt", "/private/second.txt"])
        window.reveal_box("shredding")
        self.app.processEvents()
        paths = window.shred_list
        rect = paths.visualItemRect(paths.item(0))
        cross = paths.remove_rect(rect)
        grip = paths.grip_rect(rect)
        self.assertEqual(cross.size(), QSize(29, 29))
        self.assertEqual(cross.center().y(), rect.center().y())
        self.assertGreaterEqual(rect.right() - cross.right(), 20)
        self.assertGreaterEqual(cross.left() - grip.right(), 20)
        point = cross.center()
        help_event = QHelpEvent(
            QEvent.Type.ToolTip,
            point,
            paths.viewport().mapToGlobal(point),
        )
        with patch(
            "presentation.pages.shredding.QToolTip.showText"
        ) as tooltip:
            paths.viewportEvent(help_event)
            self.assertEqual(
                tooltip.call_args.args[1], translate("swiftGuard", "Remove")
            )
            self.assertEqual(tooltip.call_args.args[3], cross)
        point = QPoint(rect.center().x(), rect.top() + 17)
        with patch(
            "presentation.pages.shredding.QToolTip.showText"
        ) as tooltip:
            paths.viewportEvent(
                QHelpEvent(
                    QEvent.Type.ToolTip,
                    point,
                    paths.viewport().mapToGlobal(point),
                )
            )
            self.assertIn("first.txt", tooltip.call_args.args[1])
            self.assertIn(
                paths.item(0).data(Qt.ItemDataRole.UserRole + 1),
                tooltip.call_args.args[1],
            )
        point = QPoint(rect.center().x(), rect.top() + 39)
        with patch(
            "presentation.pages.shredding.QToolTip.showText"
        ) as tooltip:
            paths.viewportEvent(
                QHelpEvent(
                    QEvent.Type.ToolTip,
                    point,
                    paths.viewport().mapToGlobal(point),
                )
            )
            self.assertEqual(tooltip.call_args.args[1], "/private/first.txt")
        self.assertEqual(paths.item(0).toolTip(), "")
        QToolTip.hideText()
        QTest.mouseClick(
            paths.viewport(),
            Qt.MouseButton.LeftButton,
            pos=QPoint(rect.right() - 3, rect.center().y()),
        )
        self.assertEqual(len(window.shred_paths), 2)
        self.assertIs(paths.currentItem(), paths.item(0))
        QTest.keyClick(paths, Qt.Key.Key_Delete)
        self.assertEqual(window.shred_paths, ("/private/second.txt",))
        self.assertIs(paths.currentItem(), paths.item(0))
        QTest.keyClick(paths, Qt.Key.Key_Delete)
        self.assertEqual(window.shred_paths, ())

    @patch.object(HelperService, "check_paths", new=approve_picker_paths)
    def test_shredding_painter_elision_selection_and_hover(self) -> None:
        """
        Keep hover borders while eliding names and path ends separately.

        :return: None.
        :rtype: None
        """

        from PySide6.QtGui import QFontMetrics

        from presentation.pages.shredding import add_paths

        window = self.controller
        path = "/very/long/private/directory/" + "long-filename-" * 12
        add_paths(window, [path])
        window.reveal_box("shredding")
        self.app.processEvents()
        paths = window.shred_list
        delegate = paths.itemDelegate()
        index = paths.model().index(0, 0)
        calls: list[tuple[str, Qt.TextElideMode, int]] = []
        original_elide = QFontMetrics.elidedText

        def elide(
            metrics: QFontMetrics,
            text: str,
            mode: Qt.TextElideMode,
            width: int,
        ) -> str:
            """
            Record the native font metrics' elision requests.

            :param metrics: Active painter metrics.
            :type metrics: QFontMetrics
            :param text: Requested label.
            :type text: str
            :param mode: Elision direction.
            :type mode: Qt.TextElideMode
            :param width: Available label width.
            :type width: int
            :return: Native elided label.
            :rtype: str
            """

            calls.append((text, mode, width))
            return original_elide(metrics, text, mode, width)

        images: list[QImage] = []
        for state in (
            QStyle.StateFlag.State_None,
            QStyle.StateFlag.State_Selected,
            QStyle.StateFlag.State_MouseOver,
        ):
            option = QStyleOptionViewItem()
            option.initFrom(paths)
            option.widget = paths
            option.rect = QRect(0, 0, 420, 62)
            option.state = QStyle.StateFlag.State_Enabled | state
            delegate.initStyleOption(option, index)
            self.assertFalse(option.state & QStyle.StateFlag.State_Selected)
            image = QImage(420, 62, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            with patch.object(QFontMetrics, "elidedText", elide):
                delegate.paint(painter, option, index)
            painter.end()
            images.append(image)
        self.assertEqual(images[0], images[1])
        self.assertEqual(images[0], images[2])
        hovered_icons: list[QImage] = []
        from PySide6.QtGui import QCursor

        for region in (paths.grip_rect, paths.remove_rect):
            pointer = paths.viewport().mapToGlobal(
                region(option.rect).center()
            )
            image = QImage(420, 62, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            with (
                patch.object(QCursor, "pos", return_value=pointer),
                patch.object(
                    paths.viewport(), "underMouse", return_value=True
                ),
            ):
                delegate.paint(painter, option, index)
            painter.end()
            hovered_icons.append(image)
        for image in hovered_icons:
            self.assertNotEqual(images[0], image)
            self.assertEqual(
                images[0].pixelColor(2, 31), image.pixelColor(2, 31)
            )
            self.assertEqual(
                images[0].pixelColor(200, 50), image.pixelColor(200, 50)
            )
        self.assertEqual(calls[0][0], Path(path).name)
        self.assertEqual(calls[0][1], Qt.TextElideMode.ElideMiddle)
        self.assertEqual(calls[1][0], path)
        self.assertEqual(calls[1][1], Qt.TextElideMode.ElideLeft)
        self.assertGreaterEqual(calls[1][2] - calls[0][2], 7)
        estimate = index.data(Qt.ItemDataRole.UserRole + 1)
        self.assertNotIn(estimate, [text for text, _, _ in calls])

    @patch.object(HelperService, "check_paths", new=approve_picker_paths)
    def test_shredding_drag_rejects_external_and_non_grip(self) -> None:
        """
        Reject outside sources and permit native drags only on the grip.

        :return: None.
        :rtype: None
        """

        from PySide6.QtGui import QDragEnterEvent, QDropEvent

        from presentation.pages.shredding import add_paths

        window = self.controller
        add_paths(window, ["/private/first.txt", "/private/second.txt"])
        window.reveal_box("shredding")
        self.app.processEvents()
        paths = window.shred_list
        rect = paths.visualItemRect(paths.item(0))
        mime = paths.mimeData([paths.item(0)])
        enter = QDragEnterEvent(
            QPointF(rect.center()),
            Qt.DropAction.MoveAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        paths.dragEnterEvent(enter)
        self.assertFalse(enter.isAccepted())
        drop = QDropEvent(
            QPointF(rect.center()),
            Qt.DropAction.MoveAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        paths.dropEvent(drop)
        self.assertFalse(drop.isAccepted())
        with patch.object(drop, "source", return_value=paths):
            paths.dropEvent(drop)
        self.assertFalse(drop.isAccepted())
        with patch(
            "presentation.pages.shredding.QDrag.exec",
            return_value=Qt.DropAction.IgnoreAction,
        ) as execute:
            QTest.mousePress(
                paths.viewport(),
                Qt.MouseButton.LeftButton,
                pos=rect.center(),
            )
            paths.startDrag(Qt.DropAction.MoveAction)
            execute.assert_not_called()
            QTest.mouseRelease(
                paths.viewport(),
                Qt.MouseButton.LeftButton,
                pos=rect.center(),
            )
            paths.grip_pressed = True
            with patch.object(
                window.model, "configuration_error", "Read only"
            ):
                paths.startDrag(Qt.DropAction.MoveAction)
            execute.assert_not_called()
        self.assertEqual(
            window.shred_paths, ("/private/first.txt", "/private/second.txt")
        )

    @patch.object(HelperService, "check_paths", new=approve_picker_paths)
    def test_shredding_native_model_drop_commit_and_rollback(self) -> None:
        """
        Commit original row moves only after native drag completion.

        :return: None.
        :rtype: None
        """

        from PySide6.QtGui import QDrag, QDropEvent

        from core.storage.settings import ConfigurationStore
        from presentation.pages.shredding import add_paths
        from tests.core.storage.test_settings import MemoryPasswords

        with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as directory:
            store = ConfigurationStore(
                Path(directory) / "settings" / "swiftguard.enc",
                MemoryPasswords(),
            )
            window = SwiftGuardWindow(
                monitoring=False, configuration_store=store
            )
            try:
                original = ("/private/a", "/private/b", "/private/c")
                add_paths(window, list(original))
                window.show()
                window.reveal_box("shredding")
                self.app.processEvents()
                paths = window.shred_list
                first = paths.visualItemRect(paths.item(0))
                second = paths.visualItemRect(paths.item(1))
                indicator = paths.indicator_rect(1)
                self.assertEqual(indicator.height(), 3)
                self.assertGreater(indicator.top(), first.bottom())
                self.assertLess(indicator.bottom(), second.top())
                self.assertEqual(
                    indicator.center().y(),
                    (first.bottom() + 1 + second.top()) // 2,
                )
                drag = QDrag(paths)

                def native_drop(
                    actions: Qt.DropAction,
                    default: Qt.DropAction,
                ) -> Qt.DropAction:
                    """
                    Move the Qt model inside the native drag loop.

                    :param actions: Supported native drag actions.
                    :type actions: Qt.DropAction
                    :param default: Preferred native drag action.
                    :type default: Qt.DropAction
                    :return: Accepted native move action.
                    :rtype: Qt.DropAction
                    """

                    self.assertEqual(actions, Qt.DropAction.MoveAction)
                    self.assertEqual(default, Qt.DropAction.MoveAction)
                    ghost = drag.pixmap().toImage()
                    alpha = [
                        ghost.pixelColor(x, y).alpha()
                        for x in range(ghost.width())
                        for y in range(ghost.height())
                    ]
                    self.assertGreater(max(alpha), 0)
                    self.assertLessEqual(max(alpha), 150)
                    last = paths.visualItemRect(paths.item(2))
                    drop = QDropEvent(
                        QPointF(last.center().x(), last.bottom()),
                        Qt.DropAction.MoveAction,
                        drag.mimeData(),
                        Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier,
                    )
                    with patch.object(drop, "source", return_value=paths):
                        paths.dropEvent(drop)
                    self.assertTrue(drop.isAccepted())
                    self.assertEqual(paths.count(), 3)
                    self.assertEqual(
                        tuple(
                            paths.item(row).data(Qt.ItemDataRole.UserRole)
                            for row in range(paths.count())
                        ),
                        (*original[1:], original[0]),
                    )
                    window.shred_estimates.changed.emit()
                    self.assertTrue(paths.estimate_refresh_pending)
                    self.app.processEvents()
                    self.assertEqual(store.preferences.shred_paths, original)
                    self.assertEqual(window.shred_paths, original)
                    return Qt.DropAction.MoveAction

                paths.setCurrentRow(0)
                paths.grip_pressed = True
                with (
                    patch(
                        "presentation.pages.shredding.QDrag",
                        return_value=drag,
                    ),
                    patch.object(QDrag, "exec", side_effect=native_drop),
                ):
                    paths.startDrag(Qt.DropAction.MoveAction)
                self.assertEqual(
                    store.preferences.shred_paths,
                    (*original[1:], original[0]),
                )
                self.assertFalse(paths.drag_index.isValid())
                self.assertIsNone(paths.drop_row)
                original = window.shred_paths
                drag = QDrag(paths)
                paths.setCurrentRow(0)
                paths.grip_pressed = True
                with (
                    patch(
                        "presentation.pages.shredding.QDrag",
                        return_value=drag,
                    ),
                    patch.object(QDrag, "exec", side_effect=native_drop),
                    patch.object(store, "write", side_effect=OSError),
                    self.assertLogs(
                        "presentation.pages.shredding", level="ERROR"
                    ),
                ):
                    paths.startDrag(Qt.DropAction.MoveAction)
                self.assertEqual(window.shred_paths, original)
                self.assertEqual(
                    tuple(
                        paths.item(row).data(Qt.ItemDataRole.UserRole)
                        for row in range(paths.count())
                    ),
                    original,
                )
                self.assertFalse(paths.isEnabled())
            finally:
                window.close()
                window.deleteLater()

    def test_device_display_short_name_and_hex_prefixes(self) -> None:
        """
        Keep authorization identities while abbreviating presentation.

        :return: None.
        :rtype: None
        """

        from core.protection.model import Device, DeviceIdentity
        from core.protection.monitor import usb_devices
        from presentation.i18n import device_label, interface_text
        from presentation.views.history import update_selection
        from tests.core.protection.test_monitor import snapshot

        device = usb_devices(snapshot(serial="0xABCD"))[0]
        self.assertEqual(
            interface_text(device.name),
            "Drive · 1234:5678:0xABCD",
        )
        self.assertEqual(
            interface_text("Hub · 0x2109:0x0817::0x01200000 / 1"),
            "Hub · 2109:0817",
        )
        self.assertEqual(
            interface_text("Hub · 0x2109:0x0817::"),
            "Hub · 2109:0817",
        )
        self.assertEqual(
            interface_text("Hub · 0x2109:0x0817:serial:"),
            "Hub · 2109:0817:serial",
        )
        self.assertEqual(device_label(device), "Vendor Drive")
        self.assertIn("0x1234", device.name)
        self.assertEqual(
            interface_text(
                "Drive · apple_vendor_id:0x5678:0xABCD:0x00100000 / 1"
            ),
            "Drive · apple_vendor_id:5678:0xABCD",
        )
        unnamed = Device(
            "",
            "USB",
            "",
            True,
            DeviceIdentity("USB", (("name", ""), ("serial_num", "0xABCD"))),
        )
        self.assertEqual(device_label(unnamed), "0xABCD")
        window = SwiftGuardWindow(monitoring=False)
        try:
            no_serial = usb_devices(snapshot(serial=""))[0]
            window.model.devices[device.name] = device
            window.model.devices[no_serial.name] = no_serial
            window.refresh_devices()
            row_labels = {
                label.text()
                for label in window.device_rows[no_serial.name].findChildren(
                    QLabel
                )
            }
            self.assertIn("Drive · 1234:5678", row_labels)
            self.assertTrue(no_serial.name.endswith("::0x00100000"))
            window.model.add_event(
                "Device connected", device.name, "USB", device=device.name
            )
            window.expanded_event = window.model.events[-1]
            update_selection(window)
            self.assertEqual(window.event_device_name.text(), "Vendor Drive")
            self.assertIn("0xABCD", window.event_device_name.toolTip())
            self.assertEqual(
                window.event_device_name.toolTip(),
                "<qt>Drive · 1234:5678:0xABCD</qt>",
            )
            self.assertIn(device.name, window.trust_controls)
        finally:
            window.close()
            window.deleteLater()

    def test_device_markup_is_plain_in_history_and_tooltips(self) -> None:
        """
        Render externally supplied device names as text, not markup.

        :return: None.
        :rtype: None
        """

        from core.protection.model import Device, DeviceIdentity
        from presentation.views.history import update_selection

        name = '<b>Approved</b> & <img src="https://invalid.example/x">'
        device = Device(
            name,
            "Bluetooth",
            name,
            True,
            DeviceIdentity("Bluetooth", (("name", name),)),
        )
        window = SwiftGuardWindow(monitoring=False)
        try:
            window.model.devices[name] = device
            window.model.add_event(
                "Device connected", name, "Bluetooth", device=name
            )
            window.expanded_event = window.model.events[-1]
            window.refresh_events()
            update_selection(window)
            self.assertEqual(
                window.event_device_name.textFormat(), Qt.TextFormat.PlainText
            )
            self.assertEqual(window.event_device_name.text(), name)
            window.refresh_devices()
            labels = window.device_rows[name].findChildren(QLabel)
            label = next(item for item in labels if item.text() == name)
            self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
            for tooltip in (
                window.event_device_name.toolTip(),
                label.toolTip(),
                window.event_list.item(0).toolTip(),
            ):
                document = QTextDocument()
                document.setHtml(tooltip)
                self.assertIn(name, document.toPlainText())
                self.assertNotIn('<img src="', tooltip)
            window.languages.set_language("de")
            document = QTextDocument()
            document.setHtml(label.toolTip())
            self.assertEqual(document.toPlainText(), name)
        finally:
            window.close()
            window.deleteLater()

    def test_wifi_observation_displays_network_names_as_plain_text(
        self,
    ) -> None:
        """
        Keep untrusted SSIDs literal and other sensor messages visible.

        :return: None.
        :rtype: None
        """

        from core.protection.monitor import WiFiInterface

        window = SwiftGuardWindow(monitoring=False)
        try:
            window.model.set_armed(False)
            window.model.set_sensor("Wi-Fi", True)
            window.model.enable_observation("Wi-Fi")
            window.model.observation_messages.clear()
            for ssid in (
                "<h1>Secure</h1><!--",
                '<img src="x">',
                "Rock & <b>Roll</b>",
            ):
                with self.subTest(ssid=ssid):
                    window.model.apply_wifi_snapshot(
                        (WiFiInterface("en7", True, True, ssid),)
                    )
                    window.model.observation_messages["Power"] = (
                        "Following sensor status"
                    )
                    window.model.changed.emit()
                    self.assertEqual(
                        window.observation_status.textFormat(),
                        Qt.TextFormat.PlainText,
                    )
                    self.assertIn(
                        f"en7: {ssid}", window.observation_status.text()
                    )
                    self.assertIn(
                        "Following sensor status",
                        window.observation_status.text(),
                    )
        finally:
            window.close()
            window.deleteLater()

    def test_encrypted_ui_settings_and_approvals_survive_restart(self) -> None:
        """
        Persist controls and approvals without logging SMTP secrets.

        :return: None.
        :rtype: None
        """

        import tempfile

        from core.protection.monitor import usb_devices
        from core.storage.settings import ConfigurationStore
        from tests.core.protection.test_monitor import snapshot
        from tests.core.storage.test_settings import MemoryPasswords

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings" / "swiftguard.enc"
            passwords = MemoryPasswords()
            store = ConfigurationStore(path, passwords)
            window = SwiftGuardWindow(
                monitoring=False, configuration_store=store
            )
            try:
                window.smtp_host.setText("smtp.example.com")
                window.smtp_password.setText("fixture-only-ui-secret")
                window.smtp_security.setCurrentIndex(
                    window.smtp_security.findData("TLS")
                )
                window.rule_action.setCurrentIndex(
                    window.rule_action.findData("Hibernate")
                )
                window.grace_ring.setValue(0)
                window.sensor_controls["USB"].click()
                window.model.enable_usb_observation()
                device = usb_devices(snapshot())[0]
                window.model.apply_usb_snapshot((device,))
                window.trust_controls[device.name].click()
                window.languages.set_language("de")
                window.preferences.writer.flush()
                self.assertNotIn(
                    "fixture-only-ui-secret", str(window.model.events)
                )
            finally:
                window.close()
                window.deleteLater()
            restored = SwiftGuardWindow(
                monitoring=False,
                configuration_store=ConfigurationStore(path, passwords),
            )
            try:
                self.assertFalse(restored.model.sensors["USB"])
                self.assertEqual(restored.model.rule.action, "Hibernate")
                self.assertEqual(restored.model.rule.grace_seconds, 0)
                self.assertEqual(restored.languages.mode, "de")
                self.assertEqual(
                    restored.smtp_password.text(), "fixture-only-ui-secret"
                )
                self.assertEqual(restored.smtp_security.currentData(), "TLS")
                self.assertIn(device.name, restored.model.trusted)
                self.assertFalse(restored.model.devices[device.name].connected)
            finally:
                restored.close()
                restored.deleteLater()

    def test_configuration_failure_rolls_back_ui_and_keeps_sensor_running(
        self,
    ) -> None:
        """
        Reject failed sensor exclusions and keep observation running.

        :return: None.
        :rtype: None
        """

        import tempfile

        from core.storage.settings import ConfigurationStore
        from tests.core.storage.test_settings import MemoryPasswords

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("core.protection.monitor.ProfilerMonitor.acquire"),
            patch("core.protection.monitor.WiFiMonitor.start"),
            patch("presentation.views.integrity_alert.SoundPlayer.play"),
        ):
            store = ConfigurationStore(
                Path(directory) / "settings" / "swiftguard.enc",
                MemoryPasswords(),
            )
            window = SwiftGuardWindow(configuration_store=store)
            try:
                with (
                    patch.object(store, "write", side_effect=OSError),
                    self.assertLogs("core.protection.model", level="ERROR"),
                ):
                    window.sensor_controls["USB"].click()
                self.assertTrue(window.model.sensors["USB"])
                self.assertTrue(window.sensor_controls["USB"].isChecked())
                self.assertFalse(window.sensor_controls["USB"].isEnabled())
                self.assertFalse(window.configuration_notice.isHidden())
                assert window.session.observations.usb is not None
                self.assertTrue(window.session.observations.usb.running)
                self.assertEqual(window.model.events, [])
            finally:
                window.close()
                window.deleteLater()

    def test_development_history_paths_never_reuse_normal_or_legacy_defaults(
        self,
    ) -> None:
        """
        Separate synthetic records from normal history and leave the
        legacy path alone.

        :return: None.
        :rtype: None
        """

        from core.config import history_database_path

        root = Path("/application-data")
        normal = history_database_path(root)
        development = history_database_path(root, development=True)
        self.assertEqual(normal, root / "history" / "events.sqlite3")
        self.assertEqual(development, root / "development" / "events.sqlite3")
        self.assertNotEqual(normal, root / "events.sqlite3")
        custom = root / "custom.sqlite3"
        self.assertEqual(history_database_path(root, override=custom), custom)
        self.assertEqual(
            history_database_path(root, development=True, override=custom),
            root / "custom.development.sqlite3",
        )

    def test_persistent_window_recovers_interrupted_alarm_in_event_history(
        self,
    ) -> None:
        """
        Present an unfinished prior alarm after reopening without
        resuming its timer.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.sqlite3"
            test_key = bytes(range(32))
            previous = SwiftGuardWindow(
                history_path=path, history_key=test_key, seed_demo=True
            )
            previous.model.simulate("usb")
            previous.close()
            self.assertTrue(previous.model.history_writer.finished.wait(5))
            previous.deleteLater()
            current = SwiftGuardWindow(
                history_path=path,
                history_key=test_key,
                monitoring=False,
            )
            try:
                self.assertFalse(current.model.alarm)
                self.assertFalse(current.model.timer.isActive())
                current.languages.set_language("de")
                current.show()
                current.reveal_box("events")
                self.app.processEvents()
                self.assertEqual(
                    current.model.events[-1].title, "Incident interrupted"
                )
                self.assertEqual(
                    current.boxes["events"].drag_title.text(),
                    "Ereignisverlauf",
                )
                text = current.event_list.item(0).text()
                self.assertIn("Alarmvorgang unterbrochen", text)
                self.assertEqual(
                    current.event_list.verticalScrollBar().value(), 0
                )
            finally:
                current.close()
                current.deleteLater()

    def test_history_loads_in_pages_and_searches_unloaded_events(self) -> None:
        """
        Limit initial row widgets while keeping older events available
        to search.

        :return: None.
        :rtype: None
        """

        s = self.controller
        with QSignalBlocker(s.model):
            for index in range(250):
                s.model.add_event(f"Archived event {index}", "Details", "USB")
        s.selected = len(s.model.events) - 1
        s.refresh()
        s.reveal_box("events")
        self.app.processEvents()
        self.assertEqual(s.event_list.count(), 100)
        bar = s.event_list.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.app.processEvents()
        self.assertEqual(s.event_list.count(), 200)
        s.search.setText("Archived event 0")
        self.app.processEvents()
        self.assertEqual(s.event_list.count(), 1)
        s.search.clear()
        self.assertEqual(s.event_list.count(), 100)

    def test_history_refresh_preserves_selected_row_and_scroll_anchor(
        self,
    ) -> None:
        """
        Reconcile new events without moving the viewed selection.

        :return: None.
        :rtype: None
        """

        s = self.controller
        with QSignalBlocker(s.model):
            for index in range(40):
                s.model.add_event(f"Anchor {index}", "Details", "USB")
        s.refresh()
        s.reveal_box("events")
        self.app.processEvents()
        bar = s.event_list.verticalScrollBar()
        bar.setValue(275)
        item = s.event_list.itemAt(QPoint(2, 1))
        self.assertIsNotNone(item)
        event = item.data(Qt.ItemDataRole.UserRole)
        s.selected = s.model.events.index(event)
        s.refresh_events()
        top = s.event_list.visualItemRect(item).top()
        self.assertIs(s.event_list.currentItem(), item)
        s.model.add_event("New event", "Details", "USB")
        self.assertIs(s.event_list.currentItem(), item)
        self.assertIs(s.model.events[s.selected], event)
        self.assertEqual(s.event_list.visualItemRect(item).top(), top)

    def test_grain_texture_is_shared_across_window_sizes(self) -> None:
        """
        Reuse the same bounded grain image after surface resizing.

        :return: None.
        :rtype: None
        """

        from ui import grain_texture

        texture = grain_texture()
        self.controller.resize(700, 400)
        self.controller.repaint()
        self.assertIs(grain_texture(), texture)
        self.assertEqual(texture.size(), QSize(420, 420))
        self.assertEqual(
            hashlib.sha256(bytes(texture.constBits())).hexdigest(),
            "b8ae2382775ac0d4210cf0e3e5909bf3593fdbe6d22efea6b25aee94d3f8c2c2",
        )

    def test_pixel_scrolling_no_rebuild_on_tick_and_no_delayed_click_jump(
        self,
    ) -> None:
        """
        Pixel scrolling remains stable across timer ticks and does not
        jump after delayed clicks.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for index in range(40):
            s.model.add_event(
                f"Event {index}", "Details", "USB", device="DataTraveler"
            )
        s.reveal_box("events")
        self.app.processEvents()
        self.assertEqual(
            s.event_list.verticalScrollMode(),
            QAbstractItemView.ScrollMode.ScrollPerPixel,
        )
        bar = s.event_list.verticalScrollBar()
        bar.setValue(275)
        item = s.event_list.itemAt(QPoint(50, 80))
        position = s.event_list.visualItemRect(item).topLeft() + QPoint(40, 20)
        before = bar.value()
        QTest.mouseClick(
            s.event_list.viewport(), Qt.MouseButton.LeftButton, pos=position
        )
        QTest.qWait(80)
        self.assertEqual(bar.value(), before)
        self.assertIs(s.expanded_event, item.data(Qt.ItemDataRole.UserRole))
        current_item = s.event_list.currentItem()
        top = s.event_list.visualItemRect(current_item).top()
        s.model.simulate("usb")
        self.assertEqual(s.event_list.visualItemRect(current_item).top(), top)
        after_insert = bar.value()
        advance_countdown(s.model)
        QTest.qWait(80)
        self.assertIs(s.event_list.currentItem(), current_item)
        self.assertEqual(bar.value(), after_insert)
        advance_countdown(s.model)
        self.assertIs(s.event_list.currentItem(), current_item)
        self.assertIs(
            s.event_device_bar.parentWidget(), s.event_list.viewport()
        )
        row_rect = s.event_list.visualItemRect(current_item)
        self.assertTrue(row_rect.contains(s.event_device_bar.geometry()))

    def test_scrollbar_gap_narrows_content_without_moving_event_scrollbar(
        self,
    ) -> None:
        """
        Inset scrollable content while preserving the scrollbar's
        horizontal position.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for index in range(25):
            s.model.add_event(f"Event {index}", "Details", "USB")
        s.reveal_box("events")
        self.app.processEvents()
        bar = s.event_list.verticalScrollBar()
        self.assertTrue(bar.isVisible())
        position = bar.mapTo(s.boxes["events"], QPoint())
        width = s.event_list.viewport().width()
        s.event_list.setViewportMargins(0, 0, 0, 0)
        self.app.processEvents()
        self.assertEqual(bar.mapTo(s.boxes["events"], QPoint()), position)
        self.assertEqual(s.event_list.viewport().width(), width + 8)
        margins = s.settings_scroll.widget().layout().contentsMargins()
        self.assertEqual(margins.right() - margins.left(), 8)
        content = s.device_sections[True][0].parentWidget()
        margins = content.layout().contentsMargins()
        self.assertEqual(margins.right() - margins.left(), 8)

    def test_opening_events_starts_at_top_after_defusal_and_reopening(
        self,
    ) -> None:
        """
        Reset history scrolling on opening without resetting it during
        browsing.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for index in range(25):
            s.model.add_event(
                f"Event {index}", "Details", "USB", device="DataTraveler"
            )
        s.model.simulate("usb")
        s.toggle_protection()
        self.assertEqual(s.model.outcome, "defused")
        s.toggle_box("events")
        QTest.qWait(80)
        bar = s.event_list.verticalScrollBar()
        self.assertEqual(bar.value(), bar.minimum())
        bar.setValue(275)
        self.assertGreater(bar.value(), 0)
        s.toggle_box("events")
        s.toggle_box("events")
        QTest.qWait(80)
        self.assertEqual(bar.value(), bar.minimum())
        first = s.event_list.item(0)
        self.assertEqual(s.event_list.visualItemRect(first).top(), 0)

    def test_dense_timeline_window_drag_edge_and_arrow_navigation(
        self,
    ) -> None:
        """
        Dense timelines keep drag-edge selection and arrow-key
        navigation within valid events.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for index in range(200):
            s.model.add_event(f"Event {index}", "Details")
        s.reveal_box("events")
        s.selected = 100
        s.refresh_events()
        timeline = s.timeline
        indices = list(timeline.visible_indices())
        self.assertLess(len(indices), 30)
        self.assertGreaterEqual(
            timeline.point(indices[1]).x() - timeline.point(indices[0]).x(), 28
        )
        self.assertIn(100, indices)
        QTest.keyClick(timeline, Qt.Key.Key_Left)
        self.assertEqual(s.selected, 99)
        QTest.keyClick(timeline, Qt.Key.Key_Right)
        self.assertEqual(s.selected, 100)
        indices = list(timeline.visible_indices())
        QTest.mousePress(
            timeline,
            Qt.MouseButton.LeftButton,
            pos=timeline.point(indices[0]).toPoint(),
        )
        QTest.mouseMove(timeline, timeline.point(indices[-1]).toPoint())
        self.assertEqual(s.selected, indices[-1])
        before = s.selected
        timeline.drag_x = timeline.width()
        timeline.step_edge()
        self.assertGreater(s.selected, before)
        QTest.mouseRelease(timeline, Qt.MouseButton.LeftButton)
        self.assertFalse(timeline.edge_timer.isActive())
        self.assertFalse(timeline.dragging)

    def test_alarm_and_defusal_colors_in_rows_and_timeline(self) -> None:
        """
        Alarm and defusal outcomes use their respective colors in event
        rows and the timeline.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.simulate("usb")
        alarm = s.model.events[-1]
        self.assertEqual(event_tone(alarm), "alarm")
        s.model.defuse()
        defused = s.model.events[-1]
        self.assertEqual(event_tone(defused), "defused")
        s.model.save_rule(grace_seconds=0)
        s.model.simulate("usb")
        reaction = s.model.events[-1]
        self.assertEqual(reaction.title, "Local protection response")
        s.reveal_box("events")
        for event, background in (
            (alarm, "#fff2f1"),
            (defused, "#edf7f0"),
            (reaction, "#ffffff"),
        ):
            row = s.rows.index(s.model.events.index(event))
            option = QStyleOptionViewItem()
            option.rect = QRect(0, 0, 560, 70)
            option.state = QStyle.StateFlag.State_Enabled
            image = QImage(560, 70, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(QColor("transparent"))
            painter = QPainter(image)
            s.event_list.itemDelegate().paint(
                painter, option, s.event_list.model().index(row, 0)
            )
            painter.end()
            self.assertEqual(image.pixelColor(300, 30), QColor(background))
            if event is reaction:
                self.assertTrue(
                    any(
                        image.pixelColor(x, y) == QColor("#c45656")
                        for x in range(52, 200)
                        for y in range(15, 35)
                    )
                )

    def test_dropdown_selection_and_transient_button_feedback(self) -> None:
        """
        Dropdown choices remain selected and button feedback clears
        after its transient interval.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("responses")
        combo = s.rule_action
        self.assertIsInstance(combo, DesignComboBox)
        combo.showPopup()
        self.app.processEvents()
        self.assertTrue(combo.popup_open)
        self.assertTrue(combo.view().isVisible())
        QTest.keyClick(combo.view(), Qt.Key.Key_Down)
        QTest.keyClick(combo.view(), Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertFalse(combo.popup_open)
        self.assertEqual(s.model.rule.action, combo.currentText())
        s.reveal_box("devices")
        control = s.trust_controls["DataTraveler"]
        self.assertIsInstance(control, FeedbackButton)
        cleared = QSignalSpy(control.feedback_timer.timeout)
        QTest.mouseClick(control, Qt.MouseButton.LeftButton)
        self.assertTrue(control.property("feedback"))
        self.assertTrue(cleared.count() or cleared.wait(1000))
        self.assertFalse(control.property("feedback"))

    def test_main_window_cannot_be_dragged(self) -> None:
        """
        Dragging the main window does not change its position.

        :return: None.
        :rtype: None
        """

        s = self.controller
        before = s.pos()
        title = s.drag_title
        QTest.mousePress(title, Qt.MouseButton.LeftButton, pos=QPoint(15, 8))
        QTest.mouseMove(title, QPoint(160, 30))
        QTest.mouseRelease(title, Qt.MouseButton.LeftButton)
        self.assertEqual(s.pos(), before)
        self.assertIsNone(title.offset)

    def test_retranslate_uses_widget_repaint_with_hidden_view_overload(
        self,
    ) -> None:
        """
        Retranslation must not call an item-view update overload.

        :return: None.
        :rtype: None
        """

        class IndexOnlyView(QListView):
            """
            Model an item-view binding whose update requires an index.
            """

            def update(
                self,
                index: object,
            ) -> None:  # type: ignore[override]
                """
                Reject repaint calls routed through this overload.

                :param index: Model index expected by the view overload.
                :type index: object
                :return: None.
                :rtype: None
                """

                raise AssertionError(f"Unexpected item update: {index}")

        view = IndexOnlyView()
        retranslate_widget(view)
        view.deleteLater()

    def test_language_switch_retranslates_visible_pages_without_changing_state(
        self,
    ) -> None:
        """
        Switching languages retranslates visible pages without changing
        application state.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertEqual(s.language_choice.currentData(), "system")
        self.assertEqual(
            [
                s.language_choice.itemData(i)
                for i in range(s.language_choice.count())
            ],
            ["system", "de", "en"],
        )
        s.languages.set_language("de")
        s.reveal_box("settings")
        s.smtp_password.setText("example-app-password")
        s.set_notification("Update available")
        s.close_pages()
        s.open_notification()
        before = (s.model.rule, list(s.model.events), s.theme, s.model.armed)
        s.language_choice.setCurrentIndex(s.language_choice.findData("en"))
        self.app.processEvents()
        self.assertEqual(s.languages.language, "en")
        self.assertEqual(s.languages.mode, "en")
        self.assertEqual(s.pause.text(), "Pause protection")
        self.assertEqual(s.status.text(), "Protection active")
        self.assertEqual(s.quit_button.text(), "Quit")
        self.assertEqual(s.boxes["events"].drag_title.text(), "Event history")
        self.assertEqual(
            s.boxes["settings"].windowTitle(), "swiftGuard · Settings"
        )
        self.assertEqual(s.email_heading.text(), "Email delivery")
        self.assertEqual(s.rule_email.text(), "Notify by email")
        self.assertEqual(s.test_connection.text(), "Test connection")
        self.assertEqual(s.settings_button.toolTip(), "Settings")
        self.assertEqual(
            s.open_buttons["events"].toolTip(),
            "Incidents, defusals and changes over time",
        )
        self.assertEqual(s.notification.text(), "Update available")
        self.assertEqual(s.settings_context.text(), "Update available")
        self.assertEqual(s.smtp_password.text(), "example-app-password")
        self.assertEqual(
            (s.model.rule, s.model.events, s.theme, s.model.armed), before
        )
        self.assertTrue(s.boxes["settings"].isVisible())
        self.assertFalse(s.drag_title.pixmap().isNull())
        s.language_choice.setCurrentIndex(s.language_choice.findData("de"))
        self.assertEqual(s.pause.text(), "Schutz pausieren")
        self.assertEqual(s.notification.text(), "Update verfügbar")
        self.assertEqual(s.email_heading.text(), "E-Mail-Versand")

    def test_translated_dropdowns_keep_canonical_values_and_filtering(
        self,
    ) -> None:
        """
        Translated dropdown labels preserve canonical values and
        continue filtering correctly.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.languages.set_language("en")
        self.assertEqual(s.language_choice.currentData(), "en")
        self.assertEqual(s.rule_action.findData("Sleep"), -1)
        self.assertGreaterEqual(s.rule_action.findData("Hibernate"), 0)
        s.rule_action.setCurrentText("Hibernate")
        self.assertEqual(s.model.rule.action, "Hibernate")
        self.assertEqual(s.rule_action.currentData(), "Hibernate")
        s.smtp_security.setCurrentText("No encryption")
        self.assertEqual(s.smtp_security.currentData(), "No encryption")
        self.assertEqual(s.smtp_port.text(), "25")
        self.assertFalse(s.smtp_warning.isHidden())
        s.smtp_port.setText("2525")
        s.filter.setCurrentIndex(s.filter.findData("Wi-Fi"))
        self.assertEqual(s.filter.currentText(), "Wi-Fi")
        s.model.simulate("wifi")
        self.assertTrue(s.rows)
        self.assertTrue(
            all(s.model.events[index].sensor == "Wi-Fi" for index in s.rows)
        )
        before = list(s.model.events)
        s.languages.set_language("de")
        self.assertEqual(s.rule_action.currentText(), "Tiefschlaf (Hibernate)")
        self.assertEqual(s.smtp_port.text(), "2525")
        self.assertEqual(s.filter.currentData(), "Wi-Fi")
        self.assertEqual(s.model.events, before)

    def test_countdown_and_history_retranslate_without_resetting_incident(
        self,
    ) -> None:
        """
        Language changes retranslate countdown and history text without
        resetting the incident.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.simulate("usb")
        advance_countdown(s.model)
        before = (s.model.active_rule, s.model.countdown, list(s.model.events))
        s.languages.set_language("en")
        self.assertEqual(
            (s.model.active_rule, s.model.countdown, s.model.events), before
        )
        self.assertTrue(s.model.timer.isActive())
        self.assertEqual(s.pause.text(), "Defuse now")
        self.assertIn("USB Storage", s.alarm_message.text())
        self.assertIn("Unverified change detected", s.alarm_message.text())
        self.assertIn(
            "Protection at the time: active",
            s.event_details(s.model.events[-1]),
        )
        timed_event = replace(
            s.model.events[-1], time=datetime(2026, 11, 5, 10, 2, 3)
        )
        self.assertIn("10:02:03", s.event_details(timed_event))
        self.assertEqual(
            interface_text(s.model.events[-1].title),
            "Unapproved USB storage device connected",
        )
        self.assertIn("seconds", s.grace_ring.accessibleDescription())
        advance_countdown(s.model)
        s.model.defuse()
        self.assertEqual(s.status.text(), "Incident defused")
        self.assertIn("Defused", s.alarm_message.text())
        self.assertEqual(
            interface_text(s.model.events[-1].title), "Incident defused"
        )
        s.model.simulate("usb")
        for _ in range(s.model.countdown - 1):
            advance_countdown(s.model)
        advance_countdown(s.model)
        self.assertEqual(s.status.text(), "Critical incident")
        self.assertIn("Hibernate", s.alarm_message.text())
        self.assertEqual(
            interface_text(s.model.events[-1].title),
            "Local protection response",
        )
        details = s.event_details(s.model.events[-1])
        self.assertIn("Protection at the time", details)
        self.assertNotIn("Settings at the time", details)

    def test_english_group_history_search_and_quit_dialog(self) -> None:
        """
        English group history, search, and quit-dialog content remain
        available together.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.model.set_trusted("Demo Device", True)
        event = s.model.events[-1]
        s.languages.set_language("en")
        details = s.event_details(event)
        self.assertIn("Approval: Approved", details)
        self.assertIn("Protection at the time: active", details)
        s.search.setText("approval")
        self.assertEqual(s.rows, [len(s.model.events) - 1])
        s.device_search.setText("headphones")
        self.assertFalse(s.device_rows["Demo Headphones"].isHidden())
        prompt = QuitDialog(s)
        self.assertEqual(prompt.windowTitle(), "Quit swiftGuard?")
        self.assertEqual(prompt.confirm_button.text(), "Quit")
        self.assertEqual(prompt.cancel_button.text(), "Keep protecting")
        prompt.deleteLater()

    def test_event_time_uses_short_historical_zone(self) -> None:
        """
        Keep localized seconds and use the event's compact time zone.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QDate, QDateTime, QLocale, QTime, QTimeZone

        from presentation.i18n import compact_time

        for month, expected in ((1, "MEZ"), (7, "MESZ")):
            moment = QDateTime(
                QDate(2026, month, 5),
                QTime(10, 2, 3),
                QTimeZone(b"Europe/Berlin"),
            )
            locale = QLocale("de_DE")
            result = compact_time(moment, locale)
            self.assertIn("10:02:03", result)
            self.assertIn(expected, result)
            self.assertNotIn(locale.toString(moment, "tttt"), result)

    def test_system_language_preferences_fallback_and_locale_change(
        self,
    ) -> None:
        """
        System-language selection follows preferred locales and falls
        back when a catalog is unavailable.

        :return: None.
        :rtype: None
        """

        with patch("presentation.i18n.QLocale.system") as locale:
            locale.return_value.uiLanguages.return_value = [
                "fr-FR",
                "de-DE",
                "en-GB",
            ]
            self.assertEqual(LanguageManager.system_language(), "de")
            locale.return_value.uiLanguages.return_value = ["en_US", "de-DE"]
            self.assertEqual(LanguageManager.system_language(), "en")
            locale.return_value.uiLanguages.return_value = ["fr-FR"]
            self.assertEqual(LanguageManager.system_language(), "en")
        s = self.controller
        with patch.object(
            LanguageManager, "system_language", return_value="en"
        ):
            s.languages.set_language("system")
            self.assertEqual(s.languages.language, "en")
            self.assertEqual(s.language_choice.currentData(), "system")
        with patch.object(
            LanguageManager, "system_language", return_value="de"
        ):
            self.app.sendEvent(s, QEvent(QEvent.Type.LocaleChange))
            self.assertEqual(s.languages.language, "de")
            s.languages.set_language("en")
            self.app.sendEvent(s, QEvent(QEvent.Type.LocaleChange))
            self.assertEqual(s.languages.language, "en")

    def test_translation_plural_forms_and_catalog_placeholders(self) -> None:
        """
        Translation catalogs provide valid plural forms and all required
        placeholders.

        :return: None.
        :rtype: None
        """

        import xml.etree.ElementTree as ET
        from string import Formatter

        s = self.controller
        s.languages.set_language("en")
        self.assertEqual(
            translate("swiftGuard", "%n second(s) left", None, 1),
            "1 second left",
        )
        self.assertEqual(
            translate("swiftGuard", "%n second(s) left", None, 2),
            "2 seconds left",
        )
        self.assertEqual(
            translate(
                "swiftGuard", "{visible} of %n event(s)", None, 1
            ).format(visible=1),
            "1 of 1 event",
        )
        s.languages.set_language("de")
        self.assertEqual(
            translate(
                "swiftGuard",
                "Helper test access confirmed. Return to this window to "
                "open selection.",
            ),
            "Testzugriff des Helpers bestätigt. Kehre zu diesem Fenster "
            "zurück, um die Auswahl zu öffnen.",
        )
        self.assertEqual(
            translate("swiftGuard", "%n second(s) left", None, 1),
            "Noch 1 Sekunde",
        )
        self.assertEqual(
            translate("swiftGuard", "%n second(s) left", None, 2),
            "Noch 2 Sekunden",
        )
        for code in ("de", "en"):
            for message in (
                ET.parse(
                    PROJECT_ROOT
                    / "resources"
                    / "translations"
                    / f"swiftguard_{code}.ts"
                )
                .getroot()
                .iter("message")
            ):
                source = message.findtext("source")
                translation = message.find("translation")
                self.assertNotEqual(
                    translation.get("type"), "unfinished", source
                )
                placeholders = {
                    field
                    for _, field, _, _ in Formatter().parse(source)
                    if field
                }
                forms = translation.findall("numerusform") or [translation]
                for form in forms:
                    self.assertTrue(form.text, source)
                    self.assertEqual(
                        {
                            field
                            for _, field, _, _ in Formatter().parse(form.text)
                            if field
                        },
                        placeholders,
                        source,
                    )
                    self.assertEqual(
                        source.count("%n"), form.text.count("%n"), source
                    )

    def test_missing_catalog_raises_without_losing_current_language(
        self,
    ) -> None:
        """
        A missing translation catalog raises an error without changing
        the active language.

        :return: None.
        :rtype: None
        """

        s = self.controller
        before = s.languages.language
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("presentation.i18n.CATALOGS", Path(folder)),
            self.assertRaisesRegex(
                RuntimeError, "Translation catalog could not be loaded"
            ),
        ):
            s.languages.set_language("en")
        self.assertEqual(s.languages.language, before)
        self.assertEqual(s.status.text(), "Protection active")

    def test_external_stylesheets_are_cached_and_require_valid_tokens(
        self,
    ) -> None:
        """
        External stylesheets are cached and reject missing or invalid
        template tokens.

        :return: None.
        :rtype: None
        """

        for theme in THEMES.values():
            rendered = stylesheet(theme)
            self.assertIn(theme.accent, rendered)
            self.assertIn(theme.card, rendered)
            self.assertNotIn("$", rendered)
        self.assertIs(template("application"), template("application"))
        from PySide6.QtCore import QFile

        self.assertTrue(QFile.exists(f"{STYLES}/application.qss"))
        with self.assertRaises(KeyError):
            style("label", color="#000000")
        with self.assertRaises(FileNotFoundError):
            style("missing-stylesheet")

    def test_embedded_resources_work_without_loose_assets_or_catalogs(
        self,
    ) -> None:
        """
        Embedded resources load successfully without loose assets or
        translation catalogs.

        :return: None.
        :rtype: None
        """

        import shutil
        import subprocess
        import sys

        source = PROJECT_ROOT
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            shutil.copy2(source / "ui.py", target / "ui.py")
            for package in (
                "core",
                "presentation",
                "development",
                "resources",
            ):
                shutil.copytree(
                    source / package,
                    target / package,
                    ignore=shutil.ignore_patterns(
                        "__pycache__", "assets", "translations", "*.qrc"
                    ),
                )
            self.assertFalse((target / "resources" / "assets").exists())
            self.assertFalse((target / "resources" / "translations").exists())
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    """
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QFile
from ui import SwiftGuardWindow, THEMES, banner_pixmap, tray_template
from presentation.i18n import CATALOGS
app = QApplication([])
controller = SwiftGuardWindow(monitoring=False)
controller.languages.set_language("de")
assert controller.status.text() == "Schutz aktiv"
assert QFile.exists(f"{CATALOGS}/qtbase_de.qm")
assert not tray_template().isNull()
for index, theme in enumerate(THEMES.values()):
    controller.change_theme(index)
    assert not banner_pixmap(theme, 2).isNull()
controller.close()
""",
                ],
                cwd=target,
                env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(
                result.returncode, 0, result.stdout + result.stderr
            )

    def test_german_history_keeps_user_facing_copy_after_source_migration(
        self,
    ) -> None:
        """
        German event history retains user-facing text after its source
        data is migrated.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.languages.set_language("de")
        s.model.simulate("usb")
        self.assertEqual(
            interface_text(s.model.events[-1].result),
            "Entschärfungsfrist läuft",
        )
        s.model.defuse()
        self.assertEqual(s.status.text(), "Vorfall entschärft")
        self.assertEqual(
            interface_text(s.model.events[-1].detail), "Schutz bleibt aktiv"
        )
        s.model.simulate("usb")
        for _ in range(s.model.countdown - 1):
            advance_countdown(s.model)
        advance_countdown(s.model)
        self.assertEqual(
            interface_text(s.model.events[-1].detail),
            "Lokale Ausführung angefordert; Bestätigung ausstehend.",
        )

    def test_svg_icons_are_embedded_editable_and_render_at_requested_density(
        self,
    ) -> None:
        """
        SVG icons are embedded, remain editable, and render at the
        requested pixel density.

        :return: None.
        :rtype: None
        """

        import xml.etree.ElementTree as ET

        from PySide6.QtSvg import QSvgRenderer

        from resources import PREFIX

        entries = (
            ET.parse(PROJECT_ROOT / "resources" / "resources.qrc")
            .getroot()
            .findall(".//file")
        )
        names = [
            Path(entry.text).stem
            for entry in entries
            if entry.text.startswith("assets/icons/")
        ]
        self.assertIn("pause", names)
        self.assertIn("play", names)
        for name in names:
            svg = read_text(f"{PREFIX}/assets/icons/{name}.svg")
            self.assertIn("currentColor", svg)
            for ratio in (1, 1.5, 2, 3):
                pixmap = icon_pixmap(name, "#236aa6", 17, ratio)
                self.assertEqual(
                    pixmap.size(), QSize(round(17 * ratio), round(17 * ratio))
                )
                self.assertEqual(pixmap.devicePixelRatio(), ratio)
                image = pixmap.toImage()
                self.assertTrue(
                    any(
                        image.pixelColor(x, y).alpha()
                        for x in range(image.width())
                        for y in range(image.height())
                    ),
                    name,
                )
        for name in ("pause", "play", "settings", "info"):
            actual = icon_pixmap(name, "#236aa6", 17, 2).toImage()
            expected = QImage(
                34, 34, QImage.Format.Format_ARGB32_Premultiplied
            )
            expected.setDevicePixelRatio(2)
            expected.fill(Qt.GlobalColor.transparent)
            source = read_text(f"{PREFIX}/assets/icons/{name}.svg").replace(
                "currentColor", "#236aa6"
            )
            painter = QPainter(expected)
            QSvgRenderer(QByteArray(source.encode("utf-8"))).render(
                painter, QRectF(0, 0, 17, 17)
            )
            painter.end()
            self.assertEqual(actual, expected)
        self.assertEqual(self.controller.pause.iconSize(), QSize(17, 17))
        self.assertEqual(
            self.controller.settings_button.iconSize(), QSize(17, 17)
        )
        self.assertIs(
            icon("pause", "#236aa6", 17), icon("pause", "#236aa6", 17)
        )
        with self.assertRaises(FileNotFoundError):
            icon("unknown-symbol")
        with self.assertRaises(ValueError):
            icon("pause", "not-a-color")

    def test_product_name_and_translation_context_are_swiftguard(self) -> None:
        """
        The displayed product name and translation context consistently
        identify SwiftGuard.

        :return: None.
        :rtype: None
        """

        import xml.etree.ElementTree as ET

        for code in ("de", "en"):
            catalog = ET.parse(
                PROJECT_ROOT
                / "resources"
                / "translations"
                / f"swiftguard_{code}.ts"
            )
            self.assertEqual(
                {
                    context.findtext("name")
                    for context in catalog.findall("context")
                },
                {"swiftGuard"},
            )
        self.assertEqual(self.controller.windowTitle(), "swiftGuard")

    def test_defuse_authentication_option_enforces_native_success(
        self,
    ) -> None:
        """
        The defuse-authentication option requires native success.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertFalse(s.require_defuse_auth.isChecked())
        before = (s.model.rule, list(s.model.events))
        s.require_defuse_auth.setChecked(True)
        self.assertEqual(s.model.rule, before[0])
        self.assertEqual(s.model.events[:-1], before[1])
        self.assertEqual(s.model.events[-1].category, "security")
        self.assertEqual(
            s.model.events[-1].changes[-1][1:],
            ("Authentication to defuse, pause or disable sensors", "On"),
        )
        s.languages.set_language("de")
        self.assertTrue(s.require_defuse_auth.isChecked())
        self.assertEqual(
            s.require_defuse_auth.text(),
            "Authentifizierung beim Entschärfen, Pausieren und "
            "Sensordeaktivieren verlangen",
        )
        s.model.simulate("usb")
        with patch.object(s.model.authentication, "request") as request:
            s.toggle_protection()
            self.assertTrue(s.model.alarm)
            token = request.call_args.args[0]
            s.model.authentication.completed.emit(token, False)
            self.assertTrue(s.model.alarm)
            s.toggle_protection()
            token = request.call_args.args[0]
            s.model.authentication.completed.emit(token, True)
        self.assertEqual(s.model.outcome, "defused")
        notes = [
            label.text() for label in s.boxes["settings"].findChildren(QLabel)
        ]
        self.assertNotIn(
            "Nur UI-Vorschau: "
            "Die Authentifizierung wird noch nicht erzwungen.",
            notes,
        )

    def test_email_placeholders_are_examples_not_credentials(self) -> None:
        """
        Keep empty SMTP fields editable with nonpersistent examples.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for field in (
            s.smtp_host,
            s.smtp_port,
            s.smtp_user,
            s.smtp_password,
            s.email_sender,
            s.email_recipients,
        ):
            field.clear()
            self.assertTrue(field.placeholderText())
            self.assertEqual(field.text(), "")
        self.assertEqual(s.smtp_host.placeholderText(), "mail.example.org")
        self.assertEqual(s.smtp_port.placeholderText(), "587")
        self.assertEqual(s.smtp_user.placeholderText(), "name@example.org")
        self.assertEqual(s.email_sender.placeholderText(), "name@example.org")

    def test_email_test_feedback_colors_and_response_visibility(self) -> None:
        """
        Color test results and hide successful transport notices.

        :return: None.
        :rtype: None
        """

        s = self.controller
        for kind in ("connection", "test"):
            s.session.mail.completed.emit(kind, True, "accepted")
            self.assertIn("#398160", s.mail_status.styleSheet())
            s.session.mail.completed.emit(kind, False, "network")
            self.assertIn("#a84b2c", s.mail_status.styleSheet())
        s.session.mail.completed.emit("alarm", True, "accepted")
        self.assertTrue(s.notification_status.isHidden())
        s.session.mail.completed.emit("alarm", False, "network")
        self.assertFalse(s.notification_status.isHidden())
        labels = [
            label.text() for label in s.boxes["settings"].findChildren(QLabel)
        ]
        self.assertNotIn(
            "Separate multiple recipients with semicolons or commas.", labels
        )

    def test_closed_dropdown_wheel_scrolls_settings_without_changing_selection(
        self,
    ) -> None:
        """
        Wheel input scrolls settings over a closed dropdown without
        changing its selection.

        :return: None.
        :rtype: None
        """

        s = self.controller
        s.reveal_box("settings")
        self.app.processEvents()
        combo = s.appearance
        bar = s.settings_scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        for focused in (False, True):
            bar.setValue(0)
            combo.setFocus() if focused else combo.clearFocus()
            before = combo.currentIndex()
            event = QWheelEvent(
                QPointF(combo.rect().center()),
                QPointF(combo.mapToGlobal(combo.rect().center())),
                QPoint(),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            QApplication.sendEvent(combo, event)
            self.assertEqual(combo.currentIndex(), before)
            self.assertFalse(event.isAccepted())
            QTest.wheelEvent(
                s.boxes["settings"].windowHandle(),
                combo.mapTo(s.boxes["settings"], combo.rect().center()),
                QPoint(0, -120),
            )
            self.app.processEvents()
            self.assertEqual(combo.currentIndex(), before)
            self.assertGreater(bar.value(), 0)
        combo.showPopup()
        self.app.processEvents()
        self.assertTrue(combo.popup_open)
        QTest.keyClick(combo.view(), Qt.Key.Key_Down)
        QTest.keyClick(combo.view(), Qt.Key.Key_Return)
        self.assertNotEqual(combo.currentIndex(), before)

    def test_touch_id_ui_availability_and_parent_authentication_state(
        self,
    ) -> None:
        """
        Touch ID controls reflect availability while preserving the
        parent authentication setting.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertIsInstance(s.touch_id_available, bool)
        s.set_touch_id_availability(False)
        self.assertFalse(s.allow_touch_id.isEnabled())
        self.assertNotIn("preview", s.allow_touch_id.toolTip())
        s.require_defuse_auth.setChecked(True)
        self.assertFalse(s.allow_touch_id.isEnabled())
        s.set_touch_id_availability(True)
        self.assertTrue(s.allow_touch_id.isEnabled())
        with patch.object(s.preferences.authentication, "request") as policy:
            s.allow_touch_id.setChecked(True)
            self.assertFalse(s.allow_touch_id.isChecked())
            s.preferences.authentication.completed.emit(
                policy.call_args.args[0], True
            )
        with patch.object(s.model.authentication, "request") as request:
            s.model.set_armed(False)
            request.assert_called_once()
            self.assertTrue(s.model.armed)
            s.model.authentication.completed.emit(
                request.call_args.args[0], True
            )
            self.assertFalse(s.model.armed)
        with patch.object(s.preferences.authentication, "request") as policy:
            s.require_defuse_auth.setChecked(False)
            self.assertTrue(s.require_defuse_auth.isChecked())
            s.preferences.authentication.completed.emit(
                policy.call_args.args[0], True
            )
        self.assertFalse(s.allow_touch_id.isEnabled())
        s.require_defuse_auth.setChecked(True)
        self.assertTrue(s.allow_touch_id.isChecked())
        s.set_touch_id_availability(False)
        self.assertFalse(s.allow_touch_id.isEnabled())
        self.assertFalse(s.allow_touch_id.isChecked())
        s.languages.set_language("de")
        self.assertEqual(s.allow_touch_id.text(), "Touch ID erlauben")
        self.assertIn("nicht verfügbar", s.allow_touch_id.toolTip())
        before = list(s.model.events)
        s.set_touch_id_availability(True)
        self.assertEqual(s.model.events, before)

    def test_info_and_wifi_dots_are_visible_at_small_retina_size(self) -> None:
        """
        Information and Wi-Fi indicators remain visible at small Retina
        display sizes.

        :return: None.
        :rtype: None
        """

        for name, point in (("info", QPoint(12, 8)), ("wifi", QPoint(12, 17))):
            image = icon_pixmap(name, "#236aa6", 24, 2).toImage()
            self.assertGreater(
                image.pixelColor(point.x() * 2, point.y() * 2).alpha(), 200
            )

    def test_about_banner_timer_alignment_and_inactive_window_tooltips(
        self,
    ) -> None:
        """
        The about banner timer stays aligned and inactive-window
        tooltips remain accessible.

        :return: None.
        :rtype: None
        """

        s = self.controller
        self.assertFalse(s.about_banner.pixmap().isNull())
        self.assertEqual(s.about_banner.accessibleName(), "swiftGuard")
        original = s.about_banner.pixmap().toImage()
        s.languages.set_language("de")
        self.assertFalse(s.about_banner.pixmap().isNull())
        s.change_theme(list(THEMES).index("forest"))
        self.assertNotEqual(original, s.about_banner.pixmap().toImage())
        for label in (s.timing_title, s.timing_hint, s.instant_note):
            self.assertEqual(label.alignment(), Qt.AlignmentFlag.AlignCenter)
        for window in (s, s.boxes["responses"]):
            self.assertTrue(
                window.testAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
            )
        for control in (s.settings_button, s.about_button, s.rule_email):
            self.assertTrue(control.toolTip())
        self.assertFalse(
            any(
                "UI preview only" in label.text()
                for label in s.boxes["settings"].findChildren(QLabel)
            )
        )


if __name__ == "__main__":
    unittest.main()
