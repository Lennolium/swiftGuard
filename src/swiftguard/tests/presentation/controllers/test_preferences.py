#!/usr/bin/env python3

"""
controllers/test_preferences.py: Verify preference bindings.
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
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import ClassVar
from unittest.mock import MagicMock, patch

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QPoint,
    QPointF,
    QSignalBlocker,
    Qt,
)
from PySide6.QtGui import (
    QContextMenuEvent,
    QFocusEvent,
    QHideEvent,
    QInputMethodEvent,
    QMouseEvent,
)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from core.protection.incident import Incident, ResponseRequest
from core.protection.model import Device, DeviceIdentity, Event, Rule
from core.protection.responses import ResponseResult
from core.storage.preferences import (
    SMTP_FIELDS,
    decode_preferences,
    encode_preferences,
)
from core.storage.settings import ConfigurationStore
from presentation.pages.settings import email_fields, smtp_text_fields
from presentation.pages.shredding import permissions_received, save_selection
from presentation.styling.themes import THEMES
from presentation.window import SwiftGuardWindow
from tests.core.storage.test_settings import MemoryPasswords
from tests.support.timing import advance_countdown


class PreferenceInterfaceTests(unittest.TestCase):
    """
    Exercise caller-facing edits without real services or user data.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for fixture controls and debounce events.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Create private configuration and prevent login-state reads.

        :return: None.
        :rtype: None
        """

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "settings.enc"
        self.passwords = MemoryPasswords()
        self.store = ConfigurationStore(self.path, self.passwords)
        self.store.update(
            preferences=replace(self.store.preferences, countdown_sound=False)
        )
        login = patch(
            "presentation.controllers.autostart.AutostartService.enabled",
            return_value=False,
        )
        login.start()
        self.addCleanup(login.stop)
        sound = patch("presentation.views.integrity_alert.SoundPlayer.play")
        sound.start()
        self.addCleanup(sound.stop)
        authentication = patch(
            "core.platform.authentication.AuthenticationService.request"
        )
        self.authentication_request = authentication.start()
        self.addCleanup(authentication.stop)

    def window(
        self,
        *,
        theme: str = "system",
    ) -> SwiftGuardWindow:
        """
        Build a non-monitoring fixture with deterministic teardown.

        :param theme: Optional explicit theme selection.
        :type theme: str
        :return: Fixture window.
        :rtype: SwiftGuardWindow
        """

        window = SwiftGuardWindow(
            monitoring=False,
            developer_mode=True,
            configuration_store=self.store,
            theme=theme,
        )
        self.addCleanup(self.dispose_window, window)
        return window

    def dispose_window(
        self,
        window: SwiftGuardWindow,
    ) -> None:
        """
        Finish Qt deletion before the next fixture constructs widgets.

        :param window: Window owned by the completed test.
        :type window: SwiftGuardWindow
        :return: None.
        :rtype: None
        """

        window.close()
        window.deleteLater()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_sensor_deactivation_waits_for_matching_authentication(
        self,
    ) -> None:
        """
        A denied or stale challenge never changes the sensor state.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, require_auth=True)
        )
        window = self.window()
        sensor = window.sensor_controls["USB"]
        original = window.model.sensors["USB"]
        sensor.click()
        self.assertEqual(sensor.isChecked(), original)
        self.assertEqual(window.model.sensors["USB"], original)
        token = self.authentication_request.call_args.args[0]
        window.model.authentication.completed.emit(token + 1, True)
        self.assertEqual(window.model.sensors["USB"], original)
        window.model.authentication.completed.emit(token, False)
        self.assertEqual(window.model.sensors["USB"], original)
        sensor.click()
        token = self.authentication_request.call_args.args[0]
        window.model.authentication.completed.emit(token, True)
        self.assertEqual(window.model.sensors["USB"], not original)
        self.assertEqual(sensor.isChecked(), not original)
        self.assertEqual(self.store.preferences.sensors["USB"], not original)

    def test_sensor_deactivation_never_reuses_critical_settings_access(
        self,
    ) -> None:
        """
        Require fresh sensor challenges even during settings access.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                require_access_auth=False,
                require_critical_auth=True,
                sensors=dict.fromkeys(self.store.preferences.sensors, True),
                armed=True,
                setup_completed=True,
            )
        )
        window = self.window()
        self.assertTrue(window.model.armed)
        previous = window.model.rule.grace_seconds
        window.grace_ring.setValue(15 if previous != 15 else 20)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(window.preferences.critical_changes_allowed())

        for name, control in window.sensor_controls.items():
            with self.subTest(sensor=name):
                self.authentication_request.reset_mock()
                control.click()
                self.authentication_request.assert_called_once()
                self.assertTrue(window.model.incidents.authentication_pending)
                self.assertTrue(window.model.sensors[name])
                self.assertTrue(control.isChecked())
                self.assertTrue(self.store.preferences.sensors[name])
                token = self.authentication_request.call_args.args[0]
                window.model.authentication.completed.emit(token, False)
                self.assertTrue(window.model.sensors[name])
                self.assertTrue(control.isChecked())
                self.assertTrue(self.store.preferences.sensors[name])

                self.authentication_request.reset_mock()
                control.click()
                self.authentication_request.assert_called_once()
                token = self.authentication_request.call_args.args[0]
                window.model.authentication.completed.emit(token, True)
                self.assertFalse(window.model.sensors[name])
                self.assertFalse(control.isChecked())
                self.assertFalse(self.store.preferences.sensors[name])
                self.assertTrue(window.model.armed)
                self.assertTrue(window.preferences.critical_changes_allowed())

                self.authentication_request.reset_mock()
                control.click()
                self.authentication_request.assert_not_called()
                self.assertTrue(window.model.sensors[name])
                self.assertTrue(control.isChecked())
                self.assertTrue(self.store.preferences.sensors[name])

    def test_critical_response_edits_share_authenticated_access(
        self,
    ) -> None:
        """
        Restore pending edits and reject denied or stale authorization.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        previous = window.model.rule
        requested = 15 if previous.grace_seconds != 15 else 20
        window.grace_ring.setValue(requested)
        self.assertEqual(window.model.rule, previous)
        self.assertEqual(window.grace_ring.value, previous.grace_seconds)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token + 1, True)
        self.assertEqual(window.model.rule, previous)
        window.preferences.authentication.completed.emit(token, False)
        self.assertEqual(window.model.rule, previous)
        window.grace_ring.setValue(requested)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertEqual(window.model.rule.grace_seconds, requested)
        self.assertEqual(window.grace_ring.value, requested)
        count = self.authentication_request.call_count
        window.rule_email.click()
        self.assertEqual(self.authentication_request.call_count, count)
        self.assertTrue(window.model.rule.email)
        window.preferences.revoke_critical_access()
        window.rule_email.click()
        self.assertEqual(self.authentication_request.call_count, count + 1)
        token = self.authentication_request.call_args.args[0]
        window.model.save_rule(grace_seconds=requested + 1)
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(window.model.rule.email)

    def test_critical_audio_edits_and_policy_opt_out_are_guarded(
        self,
    ) -> None:
        """
        Gate audio changes and disabling the critical-settings policy.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        window.countdown_sound.setChecked(True)
        self.assertFalse(window.countdown_sound.isChecked())
        self.assertFalse(window.preferences.writer.preferences.countdown_sound)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(window.preferences.writer.preferences.countdown_sound)
        window.countdown_volume.setCurrentIndex(
            window.countdown_volume.findData(50)
        )
        self.assertEqual(
            window.preferences.writer.preferences.countdown_volume, 50
        )
        window.require_critical_auth.setChecked(False)
        self.assertTrue(window.require_critical_auth.isChecked())
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, False)
        self.assertTrue(window.preferences.critical_authentication_required())

    def test_critical_action_and_webcam_changes_are_guarded(self) -> None:
        """
        Authenticate action and camera edits before permission requests.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_critical_auth=True,
                rule=replace(self.store.preferences.rule, email=True),
            )
        )
        window = self.window()
        previous = window.model.rule.action
        index = next(
            index
            for index in range(window.rule_action.count())
            if window.rule_action.itemData(index) != previous
        )
        requested = window.rule_action.itemData(index)
        window.rule_action.setCurrentIndex(index)
        self.assertEqual(window.model.rule.action, previous)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertEqual(window.model.rule.action, requested)
        window.preferences.revoke_critical_access()
        with patch.object(
            window.session.camera, "request_permission"
        ) as permission:
            window.rule_webcam.click()
            self.assertFalse(window.model.rule.webcam)
            permission.assert_not_called()
            token = self.authentication_request.call_args.args[0]
            window.preferences.authentication.completed.emit(token, True)
            self.assertTrue(window.model.rule.webcam)
            permission.assert_called_once()

    def test_device_policy_changes_wait_for_authentication(self) -> None:
        """
        Gate approval and tether edits in both directions.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        device = Device(
            "Fixture device",
            "USB",
            "",
            True,
            DeviceIdentity(
                "USB",
                (
                    ("name", "Fixture device"),
                    ("vendor_id", "1234"),
                    ("product_id", "5678"),
                    ("serial_num", "fixture"),
                    ("manufacturer", "Fixture"),
                    ("location", "test-port"),
                ),
            ),
        )
        window.model.devices[device.name] = device
        window.reveal_box("devices")
        window.refresh_devices()
        approval = window.trust_controls[device.name]
        approval.click()
        self.assertNotIn(device.name, window.model.trusted)
        self.assertFalse(approval.isChecked())
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertIn(device.name, window.model.trusted)
        window.preferences.revoke_critical_access()
        approval.click()
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, False)
        self.assertIn(device.name, window.model.trusted)
        tether = window.dead_man_controls[device.name]
        tether.click()
        token = self.authentication_request.call_args.args[0]
        self.assertNotIn(device.name, window.model.dead_man_switches)
        window.preferences.authentication.completed.emit(token, True)
        self.assertIn(device.name, window.model.dead_man_switches)
        self.assertNotIn(device.name, window.model.trusted)
        count = self.authentication_request.call_count
        tether.click()
        self.assertEqual(self.authentication_request.call_count, count)
        self.assertNotIn(device.name, window.model.dead_man_switches)

    def test_event_approval_requires_current_authorization(self) -> None:
        """
        Guard history approval, revocation and stale event selections.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        device = Device(
            "Fixture device",
            "USB",
            "",
            True,
            DeviceIdentity(
                "USB",
                (
                    ("name", "Fixture device"),
                    ("vendor_id", "1234"),
                    ("product_id", "5678"),
                    ("serial_num", "fixture"),
                    ("manufacturer", "Fixture"),
                    ("location", "test-port"),
                ),
            ),
        )
        window.model.devices[device.name] = device
        window.model.set_dead_man_switch(device.name, True)
        window.model.add_event("Fixture", "", "USB", device=device.name)
        event = window.model.events[-1]
        window.expanded_event = event
        window.model.add_event("Another", "", "System")
        window.selected = window.model.events.index(window.model.events[-1])
        window.refresh_events()
        window.toggle_event_trust()
        self.assertIs(window.model.events[window.selected], event)
        self.assertNotIn(device.name, window.model.trusted)
        self.assertIn(device.name, window.model.dead_man_switches)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, False)
        self.assertNotIn(device.name, window.model.trusted)
        self.assertIn(device.name, window.model.dead_man_switches)

        window.toggle_event_trust()
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertIn(device.name, window.model.trusted)
        self.assertNotIn(device.name, window.model.dead_man_switches)
        self.assertTrue(self.store.preferences.approvals)
        window.preferences.revoke_critical_access()
        window.toggle_event_trust()
        token = self.authentication_request.call_args.args[0]
        window.expanded_event = None
        with self.assertLogs("presentation.views.history", "WARNING"):
            window.preferences.authentication.completed.emit(token, True)
        self.assertIn(device.name, window.model.trusted)

        window.preferences.revoke_critical_access()
        window.expanded_event = event
        window.toggle_event_trust()
        token = self.authentication_request.call_args.args[0]
        other_index = next(
            index
            for index in window.rows
            if window.model.events[index] is not event
        )
        window.select_row(window.rows.index(other_index))
        with self.assertLogs("presentation.views.history", "WARNING"):
            window.preferences.authentication.completed.emit(token, True)
        self.assertIn(device.name, window.model.trusted)

        window.preferences.revoke_critical_access()
        window.expanded_event = event
        window.toggle_event_trust()
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertNotIn(device.name, window.model.trusted)

        window.preferences.revoke_critical_access()
        window.expanded_event = event
        window.toggle_event_trust()
        token = self.authentication_request.call_args.args[0]
        window.search.setText("unmatched history search")
        with self.assertLogs("presentation.views.history", "WARNING"):
            window.preferences.authentication.completed.emit(token, True)
        self.assertNotIn(device.name, window.model.trusted)

        window.search.clear()
        window.model.events.extend(
            replace(
                event,
                title=f"Other event {index}",
                time=event.time + timedelta(seconds=index + 1),
            )
            for index in range(101)
        )
        window.search.setText("Fixture")
        window.expanded_event = event
        window.selected = window.model.events.index(event)
        window.refresh_events()
        self.assertIn(window.selected, window.rows)
        window.preferences.revoke_critical_access()
        window.toggle_event_trust()
        token = self.authentication_request.call_args.args[0]
        window.search.clear()
        self.assertNotIn(window.model.events.index(event), window.rows)
        with self.assertLogs("presentation.views.history", "WARNING"):
            window.preferences.authentication.completed.emit(token, True)
        self.assertNotIn(device.name, window.model.trusted)

        window.search.setText("Fixture")
        window.preferences.revoke_critical_access()
        window.expanded_event = event
        window.selected = window.model.events.index(event)
        window.refresh_events()
        window.toggle_event_trust()
        token = self.authentication_request.call_args.args[0]
        window.model.events.remove(event)
        with self.assertLogs("presentation.views.history", "WARNING"):
            window.preferences.authentication.completed.emit(token, True)
        self.assertNotIn(device.name, window.model.trusted)

    def test_smtp_authorization_preserves_insertion_position(self) -> None:
        """
        Continue typing at the authorized edit's original cursor.

        :return: None.
        :rtype: None
        """

        smtp = dict(self.store.preferences.smtp)
        smtp["smtp_host"] = "abcd"
        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True, smtp=smtp
            )
        )
        window = self.window()
        field = window.smtp_host
        field.setCursorPosition(2)
        QTest.keyClicks(field, "X")
        self.assertEqual(field.text(), "abcd")
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertEqual(field.text(), "abcd")
        self.assertEqual(field.cursorPosition(), 2)
        QTest.keyClicks(field, "X")
        self.assertEqual(field.text(), "abXcd")
        self.assertEqual(field.cursorPosition(), 3)
        QTest.keyClicks(field, "Y")
        self.assertEqual(field.text(), "abXYcd")
        self.assertEqual(
            window.preferences.writer.preferences.smtp["smtp_host"], "abXYcd"
        )

    def test_smtp_undo_survives_authorized_and_denied_edits(self) -> None:
        """
        Keep undo on edited and untouched fields without bypassing auth.

        :return: None.
        :rtype: None
        """

        smtp = dict(self.store.preferences.smtp)
        smtp["smtp_host"] = "abcd"
        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True, smtp=smtp
            )
        )
        window = self.window()
        host = window.smtp_host
        host.setCursorPosition(2)
        QTest.keyClicks(host, "X")
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        QTest.keyClicks(host, "X")
        self.assertEqual(host.text(), "abXcd")
        host.undo()
        self.assertEqual(host.text(), "abcd")
        self.assertTrue(host.isRedoAvailable())
        self.assertEqual(
            window.preferences.writer.preferences.smtp["smtp_host"], "abcd"
        )

        QTest.keyClicks(window.email_sender, "x")
        self.assertTrue(window.email_sender.isUndoAvailable())
        window.preferences.revoke_critical_access()
        host.setCursorPosition(2)
        QTest.keyClicks(host, "Z")
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, False)
        self.assertEqual(host.text(), "abcd")
        self.assertTrue(host.isReadOnly())
        QTest.keyClicks(host, "Z")
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(host.isRedoAvailable())
        self.assertTrue(window.email_sender.isUndoAvailable())
        host.redo()
        self.assertEqual(host.text(), "abXcd")
        window.email_sender.undo()
        self.assertEqual(window.email_sender.text(), "")
        self.assertEqual(
            window.preferences.writer.preferences.smtp["email_sender"], ""
        )

    def test_smtp_initial_restore_does_not_create_undo_edits(self) -> None:
        """
        Loading stored mail fields cannot be undone into a deletion.

        :return: None.
        :rtype: None
        """

        smtp = dict(self.store.preferences.smtp)
        smtp["smtp_host"] = "smtp.example.com"
        smtp["email_recipients"] = "recipient@example.com"
        self.store.update(
            preferences=replace(self.store.preferences, smtp=smtp)
        )
        window = self.window()
        for field in (window.smtp_host, window.email_recipients):
            self.assertFalse(field.isUndoAvailable())
            field.undo()
        self.assertEqual(window.preferences.writer.preferences.smtp, smtp)
        self.assertFalse(window.preferences.writer.pending)

    def test_smtp_is_locked_during_policy_authentication(self) -> None:
        """
        Preserve redo while another policy challenge is pending.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        host = window.smtp_host
        QTest.keyClicks(host, "a")
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        QTest.keyClicks(host, "a")
        host.undo()
        self.assertTrue(host.isRedoAvailable())
        window.require_critical_auth.click()
        token = self.authentication_request.call_args.args[0]
        self.assertTrue(host.isReadOnly())
        QTest.keyClicks(host, "b")
        self.assertEqual(host.text(), "")
        window.preferences.authentication.completed.emit(token, False)
        self.assertFalse(host.isReadOnly())
        self.assertTrue(host.isRedoAvailable())
        host.redo()
        self.assertEqual(host.text(), "a")

    def test_smtp_pre_edit_access_expiry_and_input_method(self) -> None:
        """
        Lock mail fields before input and reject stale access results.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        fields = smtp_text_fields(window)
        for name, field in fields.items():
            self.authentication_request.reset_mock()
            QApplication.sendEvent(
                field,
                QFocusEvent(
                    QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason
                ),
            )
            self.authentication_request.assert_not_called()
            QTest.keyClicks(field, "1")
            token = self.authentication_request.call_args.args[0]
            self.assertTrue(field.isReadOnly())
            self.assertEqual(field.text(), self.store.preferences.smtp[name])
            window.preferences.authentication.completed.emit(token, False)
            self.assertTrue(field.isReadOnly())

        host = window.smtp_host
        self.authentication_request.reset_mock()
        QTest.mouseClick(host, Qt.MouseButton.LeftButton)
        self.authentication_request.assert_not_called()
        menu = host.createStandardContextMenu()
        with (
            patch.object(host, "createStandardContextMenu", return_value=menu),
            patch.object(
                menu, "exec", side_effect=lambda _: menu.actions()[-1]
            ),
        ):
            QApplication.sendEvent(
                host,
                QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint()),
            )
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, False)
        with patch(
            "presentation.controllers.preferences.continuous_monotonic",
            return_value=1000.0,
        ) as clock:
            QTest.keyClicks(host, "a")
            token = self.authentication_request.call_args.args[0]
            window.preferences.authentication.completed.emit(token + 1, True)
            self.assertTrue(host.isReadOnly())
            window.preferences.authentication.completed.emit(token, True)
            QTest.keyClicks(host, "a")
            host.undo()
            self.assertTrue(host.isRedoAvailable())
            clock.return_value = 1120.0
            event = QInputMethodEvent()
            event.setCommitString("b")
            QApplication.sendEvent(host, event)
            self.assertEqual(host.text(), "")
            self.assertTrue(host.isReadOnly())
            token = self.authentication_request.call_args.args[0]
            window.preferences.authentication.completed.emit(token, False)
            QTest.keyClicks(host, "b")
            token = self.authentication_request.call_args.args[0]
            window.preferences.authentication.completed.emit(token, True)
            self.assertTrue(host.isRedoAvailable())
            host.redo()
            self.assertEqual(host.text(), "a")

    def test_denied_smtp_encryption_keeps_port_undo_history(self) -> None:
        """
        Do not change the port or its undo history before authorization.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        window.smtp_host.setText("fixture")
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        port = window.smtp_port
        port.selectAll()
        port.insert("25")
        self.assertEqual(port.text(), "25")
        self.assertTrue(port.isUndoAvailable())
        window.preferences.revoke_critical_access()
        window.smtp_security.setCurrentIndex(
            window.smtp_security.findData("TLS")
        )
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, False)
        self.assertEqual(port.text(), "25")
        QTest.keyClicks(port, "1")
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(port.isUndoAvailable())
        port.undo()
        self.assertEqual(port.text(), "587")

    def test_smtp_completion_rejects_pending_model_auth(self) -> None:
        """
        Do not replay mail edits during an unrelated native challenge.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                require_critical_auth=True,
                sensors=dict.fromkeys(self.store.preferences.sensors, True),
                armed=True,
                setup_completed=True,
            )
        )
        window = self.window()
        QTest.keyClicks(window.smtp_port, "1")
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        port = window.smtp_port
        port.selectAll()
        port.insert("25")
        port.undo()
        self.assertTrue(port.isRedoAvailable())
        window.preferences.revoke_critical_access()
        window.smtp_security.setCurrentIndex(
            window.smtp_security.findData("TLS")
        )
        critical_token = self.authentication_request.call_args.args[0]
        window.sensor_controls["USB"].click()
        model_token = self.authentication_request.call_args.args[0]
        self.assertTrue(window.model.incidents.authentication_pending)
        window.preferences.authentication.completed.emit(critical_token, True)
        self.assertEqual(window.smtp_security.currentData(), "STARTTLS")
        self.assertEqual(port.text(), "587")
        window.model.authentication.completed.emit(model_token, False)
        QTest.keyClicks(port, "1")
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(port.isRedoAvailable())
        port.redo()
        self.assertEqual(port.text(), "25")

    def test_smtp_changes_require_current_authorization(self) -> None:
        """
        Guard every SMTP field and restore denied or stale edits.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        writer = window.preferences.writer
        previous = dict(writer.preferences.smtp)
        for name, field in smtp_text_fields(window).items():
            with self.subTest(field=name):
                requested = "1234" if name == "smtp_port" else "fixture"
                field.setText(requested)
                self.assertEqual(email_fields(window), previous)
                self.assertEqual(writer.preferences.smtp, previous)
                token = self.authentication_request.call_args.args[0]
                window.preferences.authentication.completed.emit(token, False)
                self.assertEqual(writer.preferences.smtp, previous)
        window.smtp_security.setCurrentIndex(
            window.smtp_security.findData("TLS")
        )
        self.assertEqual(email_fields(window), previous)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertEqual(writer.preferences.smtp["smtp_security"], "TLS")
        self.assertEqual(writer.preferences.smtp["smtp_port"], "465")
        self.assertEqual(email_fields(window), writer.preferences.smtp)
        window.smtp_password.setText("fixture-secret")
        self.assertEqual(
            writer.preferences.smtp["smtp_password"], "fixture-secret"
        )
        self.assertTrue(writer.flush())
        self.assertEqual(self.store.preferences.smtp, writer.preferences.smtp)

        window.preferences.revoke_critical_access()
        window.email_recipients.setText("later@example.com")
        token = self.authentication_request.call_args.args[0]
        window.model.save_rule(grace_seconds=5)
        window.preferences.authentication.completed.emit(token, True)
        self.assertEqual(writer.preferences.smtp["email_recipients"], "")
        self.assertEqual(window.email_recipients.text(), "")

    def test_history_and_smtp_edits_blocked_during_incident(self) -> None:
        """
        Block protected edits throughout an active incident.

        :return: None.
        :rtype: None
        """

        self.store.update(
            armed=True,
            setup_completed=True,
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            ),
        )
        window = self.window()
        window.model.save_rule(grace_seconds=120)
        window.model.simulate("usb")
        event = window.model.events[-1]
        self.assertTrue(window.model.alarm)
        window.expanded_event = event
        previous_trusted = set(window.model.trusted)
        previous_smtp = dict(window.preferences.writer.preferences.smtp)
        self.authentication_request.reset_mock()
        with self.assertLogs(
            "presentation.controllers.preferences", "WARNING"
        ):
            window.toggle_event_trust()
            window.smtp_host.setText("blocked.example.com")
        self.authentication_request.assert_not_called()
        self.assertEqual(window.model.trusted, previous_trusted)
        self.assertEqual(
            window.preferences.writer.preferences.smtp, previous_smtp
        )
        self.assertEqual(email_fields(window), previous_smtp)
        advance_countdown(window.model, 120)
        self.assertEqual(window.model.outcome, "critical")
        window.expanded_event = event
        with self.assertLogs(
            "presentation.controllers.preferences", "WARNING"
        ):
            window.toggle_event_trust()
            window.smtp_host.setText("blocked.example.com")
        self.authentication_request.assert_not_called()
        self.assertEqual(window.model.trusted, previous_trusted)
        self.assertEqual(email_fields(window), previous_smtp)

    def test_smtp_pending_edit_is_rejected_if_incident_starts(self) -> None:
        """
        Do not accept a late SMTP authorization after an incident.

        :return: None.
        :rtype: None
        """

        self.store.update(
            armed=True,
            setup_completed=True,
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            ),
        )
        window = self.window()
        window.model.save_rule(grace_seconds=120)
        window.smtp_host.setText("pending.example.com")
        token = self.authentication_request.call_args.args[0]
        self.assertEqual(window.smtp_host.text(), "")
        window.model.simulate("usb")
        self.assertTrue(window.model.alarm)
        window.preferences.authentication.completed.emit(token, True)
        self.assertEqual(window.smtp_host.text(), "")
        self.assertEqual(
            window.preferences.writer.preferences.smtp["smtp_host"], ""
        )
        self.assertEqual(self.store.preferences.smtp["smtp_host"], "")

    def test_critical_access_has_fixed_sleep_inclusive_deadline(self) -> None:
        """
        Allow edits but require a new challenge at exactly 120 seconds.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        with patch(
            "presentation.controllers.preferences.continuous_monotonic",
            return_value=1000.0,
        ) as clock:
            window.grace_ring.setValue(30)
            token = self.authentication_request.call_args.args[0]
            window.preferences.authentication.completed.emit(token, True)
            count = self.authentication_request.call_count
            clock.return_value = 1119.999
            QTest.mousePress(
                window.grace_ring,
                Qt.MouseButton.LeftButton,
                pos=QPoint(87, 12),
            )
            for point in (QPointF(162, 87), QPointF(87, 162)):
                QApplication.sendEvent(
                    window.grace_ring,
                    QMouseEvent(
                        QEvent.Type.MouseMove,
                        point,
                        Qt.MouseButton.NoButton,
                        Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier,
                    ),
                )
            QTest.mouseRelease(window.grace_ring, Qt.MouseButton.LeftButton)
            self.assertEqual(window.model.rule.grace_seconds, 60)
            for seconds in (40, 60, 90, 120, 15):
                window.grace_ring.setValue(seconds)
                self.assertEqual(window.model.rule.grace_seconds, seconds)
            window.rule_email.click()
            self.assertTrue(window.model.rule.email)
            self.assertEqual(self.authentication_request.call_count, count)
            clock.return_value = 1120.0
            window.grace_ring.setValue(45)
            self.assertEqual(window.model.rule.grace_seconds, 15)
            self.assertEqual(self.authentication_request.call_count, count + 1)
            token = self.authentication_request.call_args.args[0]
            window.preferences.authentication.completed.emit(token, False)
            self.assertFalse(window.preferences.critical_changes_allowed())

    def test_shredding_switches_and_panel_use_settings_access(self) -> None:
        """
        Guard both switches and panel entry, not individual path edits.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        window.rule_shred.click()
        self.assertFalse(window.shred_enabled)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, False)
        self.assertFalse(window.shred_enabled)
        window.rule_shred.click()
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(window.shred_enabled)
        window.preferences.revoke_critical_access()
        window.rule_shred_force.click()
        self.assertFalse(self.store.preferences.shred_force)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(self.store.preferences.shred_force)
        count = self.authentication_request.call_count
        window.rule_shred_force.click()
        window.rule_shred.click()
        self.assertFalse(self.store.preferences.shred_force)
        self.assertFalse(window.shred_enabled)
        self.assertEqual(self.authentication_request.call_count, count)
        window.preferences.revoke_critical_access()
        window.shred_settings.click()
        self.assertFalse(window.boxes["shredding"].isVisible())
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(window.boxes["shredding"].isVisible())
        count = self.authentication_request.call_count
        paths = (str(self.path.parent / "fixture"),)
        self.assertTrue(save_selection(window, enabled=False, paths=paths))
        self.assertTrue(save_selection(window, enabled=False, paths=()))
        self.assertEqual(self.authentication_request.call_count, count)
        window.preferences._critical_timer.timeout.emit()
        self.assertFalse(window.boxes["shredding"].isVisible())
        self.assertFalse(save_selection(window, enabled=False, paths=paths))

    def test_revoked_selection_check_cannot_apply_after_reauthentication(
        self,
    ) -> None:
        """
        Reject a helper reply from a retired settings session.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        window.shred_settings.click()
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        window.shred_check_revision = window.shred_selection_revision
        window.preferences.revoke_critical_access()
        window.shred_settings.click()
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        permissions_received(
            window, (), (str(self.path.parent / "fixture"),), (), ""
        )
        self.assertEqual(window.shred_paths, ())

    def test_confirmed_shredding_cleanup_does_not_require_ui_access(
        self,
    ) -> None:
        """
        Keep helper-confirmed cleanup independent of UI access.

        :return: None.
        :rtype: None
        """

        paths = ("/synthetic/first", "/synthetic/second")
        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_critical_auth=True,
                shred_enabled=True,
                shred_paths=paths,
            )
        )
        window = self.window()
        stamp = datetime.now()
        rule = Rule(action="Log only", email=False)
        event = Event(stamp, "Fixture", "", "USB", "", rule=rule)
        request = ResponseRequest(
            Incident("shred-fixture", event, rule, True),
            stamp,
            shred_paths=paths,
            shred_enabled=True,
            live_test=True,
        )
        window.session.helper.shred_result.emit(
            ResponseResult(
                request,
                "unknown",
                "uncertain",
                component="shred",
                deleted_paths=(paths[0],),
            )
        )
        self.assertEqual(window.shred_paths, paths[1:])
        self.authentication_request.assert_not_called()
        self.assertFalse(window.preferences.critical_changes_allowed())

    def test_focus_loss_and_hiding_revoke_critical_access(self) -> None:
        """
        Keep panel navigation authorized, not another app or hidden UI.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        window.grace_ring.setValue(30)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        for active in (window, window.boxes["responses"]):
            with patch.object(
                QApplication, "activeWindow", return_value=active
            ):
                window.preferences.window_deactivated()
                self.assertTrue(window.preferences.critical_changes_allowed())
        dialog = QDialog(window.boxes["responses"])
        self.addCleanup(dialog.deleteLater)
        with patch.object(QApplication, "activeWindow", return_value=dialog):
            window.preferences.window_deactivated()
        self.assertTrue(window.preferences.critical_changes_allowed())
        window.eventFilter(self.app, QEvent(QEvent.Type.ApplicationDeactivate))
        self.assertFalse(window.preferences.critical_changes_allowed())
        window.grace_ring.setValue(40)
        token = self.authentication_request.call_args.args[0]
        window.hideEvent(QHideEvent())
        window.preferences.authentication.completed.emit(token, True)
        self.assertEqual(window.model.rule.grace_seconds, 30)
        window.grace_ring.setValue(50)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token, True)
        with patch.object(QApplication, "activeWindow", return_value=None):
            window.preferences.window_deactivated()
        self.assertFalse(window.preferences.critical_changes_allowed())

    def test_native_prompt_does_not_cancel_critical_challenge(self) -> None:
        """
        Keep pending authorization alive during native prompt focus.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        window.grace_ring.setValue(30)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.active_changed.emit(True)
        window.eventFilter(self.app, QEvent(QEvent.Type.ApplicationDeactivate))
        with patch.object(QApplication, "activeWindow", return_value=None):
            window.preferences.window_deactivated()
        window.preferences.authentication.active_changed.emit(False)
        window.preferences.authentication.completed.emit(token, True)
        self.assertEqual(window.model.rule.grace_seconds, 30)
        self.assertTrue(window.preferences.critical_changes_allowed())

    def test_critical_authorization_is_cancelled_on_shutdown(self) -> None:
        """
        Never apply a late callback after stopping preferences.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_critical_auth=True
            )
        )
        window = self.window()
        previous = window.model.rule
        window.grace_ring.setValue(previous.grace_seconds + 1)
        token = self.authentication_request.call_args.args[0]
        window.preferences.stop()
        window.preferences.authentication.completed.emit(token, True)
        self.assertEqual(window.model.rule, previous)

    def test_critical_policy_is_persisted_and_restored(self) -> None:
        """
        Persist the new opt-in through encrypted configuration reloads.

        :return: None.
        :rtype: None
        """

        window = self.window()
        self.assertFalse(window.require_critical_auth.isChecked())
        window.require_critical_auth.setChecked(True)
        window.session.preferences.flush()
        reloaded = ConfigurationStore(self.path, self.passwords)
        self.assertTrue(reloaded.preferences.require_critical_auth)
        self.assertTrue(window.preferences.critical_authentication_required())

    def test_critical_policy_legacy_default_and_invalid_values(self) -> None:
        """
        Preserve legacy defaults and reject nonboolean policy values.

        :return: None.
        :rtype: None
        """

        document = encode_preferences(self.store.preferences)
        document.pop("require_critical_auth")
        self.assertFalse(
            decode_preferences({"Redesign": document}).require_critical_auth
        )
        for invalid in (None, "true", 1, []):
            with self.subTest(value=invalid):
                document["require_critical_auth"] = invalid
                with self.assertRaises((ValueError, TypeError)):
                    decode_preferences({"Redesign": document})

    def test_sensor_activation_does_not_require_authentication(self) -> None:
        """
        Enable sensors without a challenge despite the auth opt-in.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                sensors={
                    sensor: False for sensor in self.store.preferences.sensors
                },
            )
        )
        window = self.window()
        for name, control in window.sensor_controls.items():
            with self.subTest(sensor=name):
                control.click()
                self.assertTrue(window.model.sensors[name])
                self.assertTrue(control.isChecked())
                self.assertTrue(self.store.preferences.sensors[name])
                self.authentication_request.assert_not_called()
                control.click()
                self.assertTrue(window.model.sensors[name])
                self.assertTrue(control.isChecked())
                token = self.authentication_request.call_args.args[0]
                window.model.authentication.completed.emit(token, True)
                self.assertFalse(window.model.sensors[name])
                self.assertFalse(control.isChecked())
                self.assertFalse(self.store.preferences.sensors[name])
                self.authentication_request.reset_mock()

    def test_sensor_activation_does_not_mask_failed_save(self) -> None:
        """
        Leave a sensor disabled when saving its activation fails.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                sensors={**self.store.preferences.sensors, "USB": False},
            )
        )
        window = self.window()
        with patch.object(
            window.model, "commit_configuration", return_value=False
        ):
            window.sensor_controls["USB"].click()
        self.authentication_request.assert_not_called()
        self.assertFalse(window.model.sensors["USB"])
        self.assertFalse(window.sensor_controls["USB"].isChecked())
        self.assertFalse(self.store.preferences.sensors["USB"])

    def test_sensor_authentication_rejects_intervening_changes(self) -> None:
        """
        An intervening sensor edit invalidates the authorized request.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, require_auth=True)
        )
        window = self.window()
        original = window.model.sensors["USB"]
        window.sensor_controls["USB"].click()
        token = self.authentication_request.call_args.args[0]
        window.model.set_sensor("USB", not original)
        window.model.set_sensor("USB", original)
        window.model.authentication.completed.emit(token, True)
        self.assertEqual(window.model.sensors["USB"], original)

    def test_sensor_authentication_rejects_policy_change(self) -> None:
        """
        Do not use a reply after the security policy changes.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, require_auth=True)
        )
        window = self.window()
        original = window.model.sensors["USB"]
        window.sensor_controls["USB"].click()
        token = self.authentication_request.call_args.args[0]
        self.store.update(
            preferences=replace(self.store.preferences, touch_id=True)
        )
        window.model.authentication.completed.emit(token, True)
        self.assertEqual(window.model.sensors["USB"], original)

    def test_sensor_authentication_is_invalidated_by_incident(self) -> None:
        """
        An incident cannot inherit an earlier sensor authorization.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, require_auth=True)
        )
        window = self.window()
        original = window.model.sensors["USB"]
        window.sensor_controls["USB"].click()
        token = self.authentication_request.call_args.args[0]
        window.model.incidents.start(
            Event(
                datetime.now(),
                "Device connected",
                "Observed USB connection",
                "USB",
                "Defuse countdown running",
                True,
                rule=Rule(grace_seconds=120),
            ),
            simulation=True,
        )
        self.assertTrue(window.model.alarm)
        window.model.authentication.completed.emit(token, True)
        self.assertEqual(window.model.sensors["USB"], original)

    def test_sensor_authentication_does_not_mask_failed_save(self) -> None:
        """
        Restore the control when an authorized sensor save fails.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, require_auth=True)
        )
        window = self.window()
        original = window.model.sensors["USB"]
        window.sensor_controls["USB"].click()
        token = self.authentication_request.call_args.args[0]
        with patch.object(
            window.model, "commit_configuration", return_value=False
        ):
            window.model.authentication.completed.emit(token, True)
        self.assertEqual(window.model.sensors["USB"], original)
        self.assertEqual(window.sensor_controls["USB"].isChecked(), original)
        self.assertEqual(self.store.preferences.sensors["USB"], original)

    def test_first_start_selects_system_high_contrast_only_once(self) -> None:
        """
        Persist the initial choice without replacing saved choices.

        :return: None.
        :rtype: None
        """

        fresh = ConfigurationStore(
            self.path.parent / "fresh.enc", MemoryPasswords()
        )
        fresh.initialize()
        with patch(
            "presentation.window.increased_contrast_enabled", return_value=True
        ):
            window = SwiftGuardWindow(
                monitoring=False,
                developer_mode=True,
                configuration_store=fresh,
            )
            self.addCleanup(window.deleteLater)
            self.addCleanup(window.close)
            self.assertEqual(window.appearance_mode, "high_contrast")
            self.assertTrue(window.session.preferences.flush())
            self.assertEqual(fresh.preferences.appearance, "high_contrast")
            fresh.update(
                preferences=replace(fresh.preferences, appearance="system")
            )
            restored = SwiftGuardWindow(
                monitoring=False,
                developer_mode=True,
                configuration_store=fresh,
            )
            self.addCleanup(restored.deleteLater)
            self.addCleanup(restored.close)
            self.assertEqual(restored.appearance_mode, "system")

    def test_high_contrast_follows_system_color_scheme(self) -> None:
        """
        Resolve both high-contrast variants without changing the mode.

        :return: None.
        :rtype: None
        """

        window = self.window(theme="high_contrast")
        hints = MagicMock()
        with patch(
            "presentation.pages.settings.QApplication.styleHints",
            return_value=hints,
        ):
            for scheme, expected in (
                (Qt.ColorScheme.Dark, "high_contrast_dark"),
                (Qt.ColorScheme.Light, "high_contrast"),
            ):
                hints.colorScheme.return_value = scheme
                window.system_appearance_changed()
                self.assertEqual(window.theme, expected)
                self.assertEqual(window.appearance_mode, "high_contrast")

    def test_debounced_controls_preserve_intervening_model_commits(
        self,
    ) -> None:
        """
        Merge pending text and booleans over live protection updates.

        :return: None.
        :rtype: None
        """

        window = self.window()
        self.assertFalse(window.preferences.writer.pending)
        writer = window.preferences.writer
        with QSignalBlocker(writer._timer):
            window.smtp_host.setText("smtp.example.com")
            window.smtp_password.setText("fixture-secret")
            window.countdown_sound.setChecked(True)
            window.model.set_sensor("USB", False)
            window.model.save_rule(grace_seconds=5)
        self.assertTrue(writer.pending)
        with patch.object(
            self.store, "update", wraps=self.store.update
        ) as update:
            writer._timer.timeout.emit()
            update.assert_called_once()
        restored = ConfigurationStore(self.path, self.passwords).preferences
        self.assertEqual(restored.smtp["smtp_host"], "smtp.example.com")
        self.assertEqual(restored.smtp["smtp_password"], "fixture-secret")
        self.assertTrue(restored.countdown_sound)
        self.assertFalse(restored.sensors["USB"])
        self.assertEqual(restored.rule.grace_seconds, 5)

    def test_all_smtp_controls_round_trip_and_restore(self) -> None:
        """
        Persist and restore every SMTP field, including encryption mode.

        :return: None.
        :rtype: None
        """

        window = self.window()
        fields = smtp_text_fields(window)
        self.assertEqual(set(fields) | {"smtp_security"}, set(SMTP_FIELDS))
        values = {
            "smtp_host": "smtp.example.com",
            "smtp_port": "465",
            "smtp_user": "fixture-user",
            "smtp_password": "fixture-password",
            "email_sender": "sender@example.com",
            "email_recipients": "recipient@example.com",
            "smtp_security": "TLS",
        }
        for name, field in fields.items():
            field.setText(values[name])
        window.smtp_security.setCurrentIndex(
            window.smtp_security.findData(values["smtp_security"])
        )
        self.assertEqual(email_fields(window), values)
        self.assertTrue(window.preferences.writer.flush())
        self.assertEqual(self.store.preferences.smtp, values)

        for field in fields.values():
            with QSignalBlocker(field):
                field.clear()
        with QSignalBlocker(window.smtp_security):
            window.smtp_security.setCurrentIndex(
                window.smtp_security.findData("STARTTLS")
            )
        window.preferences.restore()
        self.assertEqual(email_fields(window), values)

    def test_failed_commit_restores_verified_controls_and_blocks_edits(
        self,
    ) -> None:
        """
        Roll back UI and model flags without accepting unsaved settings.

        :return: None.
        :rtype: None
        """

        window = self.window()
        window.smtp_host.setText("uncommitted.example.com")
        window.countdown_sound.setChecked(True)
        window.countdown_volume.setCurrentIndex(
            window.countdown_volume.findData(70)
        )
        window.require_defuse_auth.setChecked(
            not self.store.preferences.require_auth
        )
        window.languages.set_language("de")
        window.appearance.setCurrentIndex(
            window.appearance.findData("classic")
        )
        with (
            patch.object(self.store, "update", side_effect=OSError),
            self.assertLogs("core.storage.preference_writer", "ERROR"),
        ):
            self.assertFalse(window.preferences.writer.flush())
        self.assertTrue(window.model.configuration_error)
        self.assertTrue(self.store.failed)
        self.assertFalse(window.preferences.writer.pending)
        self.assertEqual(window.smtp_host.text(), "")
        self.assertFalse(window.countdown_sound.isChecked())
        self.assertEqual(window.countdown_volume.currentData(), -1)
        self.assertEqual(
            window.model.require_auth, self.store.preferences.require_auth
        )
        self.assertEqual(window.languages.mode, "system")
        self.assertEqual(window.appearance_mode, "system")
        window.smtp_host.setText("later.example.com")
        self.assertFalse(window.preferences.writer.pending)
        self.assertFalse(window.preferences.writer.flush())

    def test_unavailable_touch_id_keeps_verified_opt_in(self) -> None:
        """
        Do not persist a runtime-disabled checkbox as user opt-out.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_auth=True, touch_id=True
            )
        )
        with patch(
            "core.platform.authentication.AuthenticationService.touch_id_available",
            return_value=False,
        ):
            window = self.window()
        self.assertFalse(window.allow_touch_id.isEnabled())
        self.assertFalse(window.allow_touch_id.isChecked())
        window.smtp_host.setText("smtp.example.com")
        self.assertTrue(window.preferences.writer.flush())
        self.assertTrue(self.store.preferences.touch_id)

    def test_security_opt_out_requires_previous_authentication(self) -> None:
        """
        Keep the prior policy until a successful matching native reply.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                require_access_auth=True,
                touch_id=False,
            )
        )
        window = self.window()
        window.require_access_auth.setChecked(False)
        token, touch_id, _reason = self.authentication_request.call_args.args
        self.assertFalse(touch_id)
        self.assertTrue(window.require_access_auth.isChecked())
        self.assertFalse(window.preferences.writer.pending)
        window.preferences.authentication.completed.emit(token, False)
        self.assertTrue(window.model._authentication_required(True))
        window.require_access_auth.setChecked(False)
        token = self.authentication_request.call_args.args[0]
        window.preferences.authentication.completed.emit(token - 1, True)
        self.assertTrue(window.require_access_auth.isChecked())
        window.preferences.authentication.completed.emit(token, True)
        self.assertFalse(window.require_access_auth.isChecked())
        self.assertTrue(window.preferences.writer.flush())
        self.assertFalse(self.store.preferences.require_access_auth)
        self.assertTrue(self.store.preferences.require_auth)

    def test_policy_prompt_preserves_overlapping_native_focus(self) -> None:
        """
        Keep the cluster pinned until both native challenges finish.

        :return: None.
        :rtype: None
        """

        window = self.window()
        window.preferences.authentication.active_changed.emit(True)
        self.assertTrue(window.authentication_active)
        window.model.authentication.active_changed.emit(True)
        window.preferences.authentication.active_changed.emit(False)
        self.assertTrue(window.authentication_active)
        window.model.authentication.active_changed.emit(False)
        self.assertFalse(window.authentication_active)

    def test_touch_id_activation_uses_previous_password_policy(self) -> None:
        """
        Authorize biometric opt-in with the prior password-only policy.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences, require_auth=True, touch_id=False
            )
        )
        window = self.window()
        window.set_touch_id_availability(True)
        window.allow_touch_id.setChecked(True)
        token, touch_id, _reason = self.authentication_request.call_args.args
        self.assertFalse(touch_id)
        self.assertFalse(window.allow_touch_id.isChecked())
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(window.preferences.writer.flush())
        self.assertTrue(self.store.preferences.touch_id)

    def test_touch_id_cannot_relax_an_active_incident(self) -> None:
        """
        Reject biometric opt-in during a password-only incident.

        :return: None.
        :rtype: None
        """

        self.store.update(armed=True, setup_completed=True)
        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                touch_id=False,
            )
        )
        window = self.window()
        window.set_touch_id_availability(True)
        window.model.save_rule(grace_seconds=120)
        window.model.simulate("usb")
        self.assertTrue(window.model.alarm)
        window.allow_touch_id.setChecked(True)
        self.assertFalse(window.allow_touch_id.isChecked())
        self.assertFalse(window.model._touch_id_allowed())
        self.authentication_request.assert_not_called()

    def test_policy_reply_does_not_authorize_an_intervening_incident(
        self,
    ) -> None:
        """
        Revalidate the incident before committing an authenticated edit.

        :return: None.
        :rtype: None
        """

        self.store.update(armed=True, setup_completed=True)
        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
                touch_id=False,
            )
        )
        window = self.window()
        window.set_touch_id_availability(True)
        window.allow_touch_id.setChecked(True)
        token, touch_id, _reason = self.authentication_request.call_args.args
        self.assertFalse(touch_id)
        self.assertFalse(window.allow_touch_id.isChecked())
        window.model.save_rule(grace_seconds=120)
        window.model.simulate("usb")
        self.assertTrue(window.model.alarm)
        window.preferences.authentication.completed.emit(token, True)
        self.assertFalse(window.model._touch_id_allowed())
        self.assertFalse(self.store.preferences.touch_id)

    def test_shutdown_invalidates_policy_authorization(self) -> None:
        """
        Ignore late native success after the settings owner shuts down.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=True,
            )
        )
        window = self.window()
        window.require_defuse_auth.setChecked(False)
        token = self.authentication_request.call_args.args[0]
        window.shutdown_resources()
        window.preferences.authentication.completed.emit(token, True)
        self.assertTrue(self.store.preferences.require_auth)

    def test_alarm_mail_flushes_pending_smtp_before_submission(self) -> None:
        """
        Share the commit boundary without a Settings-page save helper.

        :return: None.
        :rtype: None
        """

        self.store.update(armed=True, setup_completed=True)
        window = self.window()
        for field, value in (
            (window.smtp_host, "smtp.example.com"),
            (window.smtp_user, "fixture-user"),
            (window.smtp_password, "fixture-password"),
            (window.email_sender, "guard@example.com"),
            (window.email_recipients, "owner@example.com"),
        ):
            field.setText(value)
        window.model.save_rule(grace_seconds=0, email=True, webcam=False)
        with patch.object(window.session.mail, "submit") as submit:
            window.model.simulate("usb")
            submit.assert_called_once()
            self.assertEqual(
                submit.call_args.args[1], self.store.preferences.smtp
            )
        self.assertFalse(window.preferences.writer.pending)
        self.assertEqual(
            self.store.preferences.smtp["smtp_host"], "smtp.example.com"
        )

    def test_orderly_shutdown_flushes_and_rejects_late_edits(self) -> None:
        """
        Commit once before services and configuration are closed.

        :return: None.
        :rtype: None
        """

        window = self.window()
        window.smtp_host.setText("smtp.example.com")
        window.shutdown_resources()
        self.assertEqual(
            ConfigurationStore(self.path, self.passwords).preferences.smtp[
                "smtp_host"
            ],
            "smtp.example.com",
        )
        window.smtp_host.setText("late.example.com")
        self.assertFalse(window.preferences.writer.pending)

    def test_fatal_shutdown_cancels_pending_timer(self) -> None:
        """
        Never commit pending controls after a fatal exit has started.

        :return: None.
        :rtype: None
        """

        window = self.window()
        window.smtp_host.setText("uncommitted.example.com")
        with patch.object(
            self.store, "update", wraps=self.store.update
        ) as update:
            window.shutdown_resources(save_preferences=False)
            QTest.qWait(650)
            update.assert_not_called()
        self.assertFalse(window.preferences.writer.pending)
        self.assertEqual(self.store.preferences.smtp["smtp_host"], "")

    def test_system_palette_changes_do_not_become_preference_edits(
        self,
    ) -> None:
        """
        Preserve adaptive mode without saving OS-resolved palette keys.

        :return: None.
        :rtype: None
        """

        self.store.update(
            preferences=replace(self.store.preferences, appearance="classic")
        )
        window = self.window()
        for scheme in (Qt.ColorScheme.Dark, Qt.ColorScheme.Light):
            with patch.object(
                QApplication.styleHints(), "colorScheme", return_value=scheme
            ):
                window.system_appearance_changed()
            self.assertEqual(window.appearance_mode, "classic")
            self.assertFalse(window.preferences.writer.pending)
        self.assertEqual(self.store.preferences.appearance, "classic")

    def test_invalid_appearance_selection_preserves_state_and_preferences(
        self,
    ) -> None:
        """
        Reject empty and unknown selections without saving invalid data.

        :return: None.
        :rtype: None
        """

        window = self.window()
        original_theme = window.theme
        window.appearance.addItem("Invalid fixture", "invalid-theme")
        with (
            patch("sys.excepthook") as exception,
            patch.object(window.preferences.writer, "edit") as edit,
        ):
            for index in (-1, window.appearance.count() - 1):
                with (
                    self.subTest(index=index),
                    self.assertLogs(
                        "presentation.pages.settings", level="WARNING"
                    ),
                ):
                    window.appearance.setCurrentIndex(index)
                    self.assertEqual(window.appearance_mode, "system")
                    self.assertEqual(window.appearance.currentData(), "system")
                    self.assertEqual(window.theme, original_theme)
            exception.assert_not_called()
            edit.assert_not_called()
            window.appearance.setCurrentIndex(
                window.appearance.findData("default_dark")
            )
            edit.assert_called_once_with(appearance="default_dark")
            self.assertEqual(window.theme, "default_dark")

    def test_classic_developer_palettes_keep_valid_appearance_selection(
        self,
    ) -> None:
        """
        Map fixed Classic previews to the existing adaptive selector.

        :return: None.
        :rtype: None
        """

        window = self.window()
        for theme in ("classic_light", "classic_dark"):
            with self.subTest(theme=theme):
                window.theme_choice.setCurrentIndex(list(THEMES).index(theme))
                self.assertEqual(window.theme, theme)
                self.assertEqual(window.appearance_mode, "classic")
                self.assertEqual(window.appearance.currentData(), "classic")
        window.preferences.writer.flush()
        self.assertEqual(self.store.preferences.appearance, "classic")

    def test_explicit_preview_theme_is_not_overridden_or_saved(self) -> None:
        """
        Keep caller-selected palette previews separate from persistence.

        :return: None.
        :rtype: None
        """

        window = self.window(theme="classic_dark")
        self.assertEqual(window.appearance_mode, "classic")
        self.assertFalse(window.preferences.writer.pending)
        window.smtp_host.setText("smtp.example.com")
        window.preferences.writer.flush()
        self.assertEqual(self.store.preferences.appearance, "system")
