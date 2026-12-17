#!/usr/bin/env python3

"""
platform/test_authentication.py: Verify native defusal boundaries.

Replace every interactive native challenge with deterministic doubles.
No test asks for credentials or creates, reads, or edits Keychain items.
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
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, cast
from unittest.mock import MagicMock, patch

from PySide6.QtWidgets import QApplication

from core.platform.authentication import AuthenticationService
from core.protection.model import ProtectionModel
from core.storage.settings import ConfigurationStore
from tests.core.storage.test_settings import MemoryPasswords
from tests.support.timing import advance_countdown
from ui import SwiftGuardWindow


class AuthenticationTests(unittest.TestCase):
    """
    Exercise native replies and all live incident cancellation surfaces.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse a Qt application for queued native callback delivery.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Prepare a live incident with a mocked native request.

        :return: None.
        :rtype: None
        """

        self.model = ProtectionModel(seed_demo=True, unified_reactions=True)
        self.model.require_auth = True
        self.request = MagicMock()
        self.challenge = patch.object(
            self.model.authentication, "request", self.request
        )
        self.challenge.start()
        self.model.simulate("usb")

    def tearDown(self) -> None:
        """
        Release timers, history, and challenge patches.

        :return: None.
        :rtype: None
        """

        self.model.close()
        self.challenge.stop()

    def reply(
        self,
        success: bool,
    ) -> None:
        """
        Deliver the current mocked native challenge result.

        :param success: Result supplied by the native service.
        :type success: bool
        :return: None.
        :rtype: None
        """

        token = self.request.call_args.args[0]
        self.model.authentication.completed.emit(token, success)

    def test_failure_retries_never_authorize_and_clock_runs(self) -> None:
        """
        Repeated failures cannot defuse or pause the countdown.

        :return: None.
        :rtype: None
        """

        before = self.model.countdown
        for _ in range(4):
            self.model.defuse()
            advance_countdown(self.model)
            self.reply(False)
            self.assertTrue(self.model.alarm)
            self.assertTrue(self.model.armed)
            self.assertTrue(self.model.timer.isActive())
        self.assertEqual(self.model.countdown, before - 4)
        self.assertEqual(self.request.call_count, 4)

    def test_success_is_single_use_and_remains_armed(self) -> None:
        """
        Consume native success once without pausing protection.

        :return: None.
        :rtype: None
        """

        self.model.defuse()
        self.model.defuse()
        self.assertEqual(self.request.call_count, 1)
        self.reply(True)
        count = len(self.model.events)
        self.reply(True)
        self.assertEqual(len(self.model.events), count)
        self.assertFalse(self.model.alarm)
        self.assertTrue(self.model.armed)
        self.assertEqual(self.model.outcome, "defused")

    def test_global_pause_authentication_never_defuses_countdown(self) -> None:
        """
        Authorize a background toggle without clearing a live incident.

        :return: None.
        :rtype: None
        """

        model = self.model
        model.request_hotkey_toggle()
        model.request_hotkey_toggle()
        self.assertEqual(self.request.call_count, 1)
        self.assertTrue(model.armed)
        self.reply(False)
        self.assertTrue(model.armed)
        model.request_hotkey_toggle()
        self.reply(True)
        self.assertFalse(model.armed)
        self.assertTrue(model.alarm)
        self.assertTrue(model.timer.isActive())
        self.reply(True)
        self.assertFalse(model.armed)

    def test_global_toggle_rejects_stale_state_and_expired_auth(self) -> None:
        """
        Reject late native replies after state changes and expiry.

        :return: None.
        :rtype: None
        """

        model = self.model
        model.request_hotkey_toggle()
        model._apply_armed(False)
        self.reply(True)
        self.assertFalse(model.armed)
        model.set_armed(True)
        model.request_hotkey_toggle()
        model._apply_armed(False)
        model.set_armed(True)
        self.reply(True)
        self.assertTrue(model.armed)
        model.request_hotkey_toggle()
        advance_countdown(model, model.countdown)
        self.reply(True)
        self.assertTrue(model.armed)
        self.assertEqual(model.outcome, "critical")

    def test_global_toggle_without_countdown_uses_access_policy(self) -> None:
        """
        Require configured access auth even while protection is paused.

        :return: None.
        :rtype: None
        """

        model = self.model
        model.defuse()
        self.reply(True)
        self.request.reset_mock()
        model.require_access_auth = True
        model.request_hotkey_toggle()
        self.request.assert_called_once()
        self.assertTrue(model.armed)
        self.reply(True)
        self.assertFalse(model.armed)
        model.request_hotkey_toggle()
        self.reply(False)
        self.assertFalse(model.armed)

    def test_expiry_and_new_incident_reject_old_success(self) -> None:
        """
        A previous incident cannot authorize the next one.

        :return: None.
        :rtype: None
        """

        self.model.sensors["Power"] = True
        self.model.defuse()
        token = self.request.call_args.args[0]
        for _ in range(self.model.countdown - 1):
            advance_countdown(self.model)
        advance_countdown(self.model)
        self.model.simulate("power")
        self.assertTrue(self.model.alarm)
        self.model.defuse()
        self.model.authentication.completed.emit(token, True)
        self.assertTrue(self.model.alarm)
        self.reply(True)
        self.assertEqual(self.model.outcome, "defused")

    def test_authorized_pause_leaves_existing_alarm_running(self) -> None:
        """
        Pause future monitoring without defusing the current incident.

        :return: None.
        :rtype: None
        """

        self.model.set_armed(False)
        self.assertTrue(self.model.armed)
        self.reply(True)
        self.assertFalse(self.model.armed)
        self.assertTrue(self.model.alarm)
        self.request.assert_called_once()
        before = self.model.countdown
        advance_countdown(self.model)
        self.assertEqual(self.model.countdown, before - 1)
        self.model.defuse()
        self.reply(True)
        self.assertFalse(self.model.armed)
        self.assertFalse(self.model.alarm)

    def test_idle_pause_checks_defuse_policy_from_window_and_global_hotkey(
        self,
    ) -> None:
        """
        Protect either pause route without requiring auth for resume.

        :return: None.
        :rtype: None
        """

        model = self.model
        model.defuse()
        self.reply(True)
        for pause in (
            lambda: model.set_armed(False),
            model.request_hotkey_toggle,
        ):
            self.request.reset_mock()
            pause()
            self.request.assert_called_once()
            self.reply(False)
            self.assertTrue(model.armed)
            pause()
            self.reply(True)
            self.assertFalse(model.armed)
            self.request.reset_mock()
            model.set_armed(True)
            self.assertTrue(model.armed)
            self.request.assert_not_called()
        model.require_auth = False
        model.require_access_auth = True
        model.set_armed(False)
        self.assertFalse(model.armed)
        self.request.assert_not_called()

    def test_verified_preferences_control_each_request(self) -> None:
        """
        Read encrypted preferences rather than presentation overrides.

        :return: None.
        :rtype: None
        """

        preferences = SimpleNamespace(require_auth=True, touch_id=True)
        self.model.configuration_store = cast(
            ConfigurationStore, SimpleNamespace(preferences=preferences)
        )
        self.model.require_auth = False
        self.model.defuse()
        self.assertTrue(self.request.call_args.args[1])
        self.reply(False)
        preferences.touch_id = False
        self.model.defuse()
        self.assertFalse(self.request.call_args.args[1])
        self.reply(False)
        self.model.configuration_store = None
        self.model.defuse()
        self.assertEqual(self.model.outcome, "defused")

    def test_disabled_preference_defuses_without_native_request(self) -> None:
        """
        Preserve explicit opt-out without a native challenge.

        :return: None.
        :rtype: None
        """

        self.model.require_auth = False
        self.model.defuse()
        self.request.assert_not_called()
        self.assertEqual(self.model.outcome, "defused")

    def test_quit_during_countdown_requires_defusal_authentication(
        self,
    ) -> None:
        """
        Prevent exit bypasses while the incident clock keeps running.

        :return: None.
        :rtype: None
        """

        from PySide6.QtTest import QSignalSpy

        authorized = QSignalSpy(self.model.shutdown_authorized)
        self.model.require_access_auth = False
        self.model.touch_id = True
        self.model.request_shutdown()
        self.assertTrue(self.request.call_args.args[1])
        before = self.model.countdown
        advance_countdown(self.model)
        self.reply(False)
        self.assertEqual(authorized.count(), 0)
        self.assertTrue(self.model.alarm)
        self.assertEqual(self.model.countdown, before - 1)
        self.model.request_shutdown()
        self.reply(True)
        self.assertEqual(authorized.count(), 1)
        self.assertTrue(self.model.alarm)
        self.assertIsNone(self.model.outcome)
        self.assertTrue(self.model.timer.isActive())
        self.reply(True)
        self.assertEqual(authorized.count(), 1)

    def test_quit_without_countdown_uses_only_access_preference(
        self,
    ) -> None:
        """
        Preserve ordinary exit after expiry unless access auth is on.

        :return: None.
        :rtype: None
        """

        from PySide6.QtTest import QSignalSpy

        authorized = QSignalSpy(self.model.shutdown_authorized)
        for _ in range(self.model.countdown - 1):
            advance_countdown(self.model)
        advance_countdown(self.model)
        self.model.request_shutdown()
        self.request.assert_not_called()
        self.assertEqual(authorized.count(), 1)
        self.model.require_access_auth = True
        self.model.request_shutdown()
        self.reply(False)
        self.assertEqual(authorized.count(), 1)
        self.model.request_shutdown()
        self.reply(True)
        self.assertEqual(authorized.count(), 2)

    def test_quit_without_either_opt_in_never_prompts(self) -> None:
        """
        Respect explicit opt-out during an incident countdown.

        :return: None.
        :rtype: None
        """

        from PySide6.QtTest import QSignalSpy

        authorized = QSignalSpy(self.model.shutdown_authorized)
        self.model.require_auth = False
        self.model.request_shutdown()
        self.request.assert_not_called()
        self.assertEqual(authorized.count(), 1)

    def test_verified_defusal_opt_in_also_guards_exit_and_acknowledgement(
        self,
    ) -> None:
        """
        Do not let stale presentation flags bypass persisted protection.

        :return: None.
        :rtype: None
        """

        from PySide6.QtTest import QSignalSpy

        with tempfile.TemporaryDirectory() as temporary:
            store = ConfigurationStore(
                Path(temporary) / "settings.enc", MemoryPasswords()
            )
            store.update(
                preferences=replace(
                    store.preferences,
                    require_auth=True,
                    require_access_auth=False,
                    touch_id=True,
                )
            )
            self.model.configuration_store = store
            try:
                self.model.require_auth = False
                self.model.require_access_auth = False
                self.model.touch_id = False
                authorized = QSignalSpy(self.model.shutdown_authorized)
                self.model.request_shutdown()
                self.assertTrue(self.request.call_args.args[1])
                self.reply(False)
                self.assertEqual(authorized.count(), 0)
                for _ in range(self.model.countdown - 1):
                    advance_countdown(self.model)
                advance_countdown(self.model)
                self.model.acknowledge_outcome()
                self.assertEqual(self.request.call_count, 2)
                self.assertTrue(self.request.call_args.args[1])
                self.reply(False)
                self.assertEqual(self.model.outcome, "critical")
            finally:
                self.model.configuration_store = None

    def test_expired_alarm_acknowledgement_requires_fresh_success(
        self,
    ) -> None:
        """
        Preserve the failed outcome on cancellation and retain history.

        :return: None.
        :rtype: None
        """

        for _ in range(self.model.countdown - 1):
            advance_countdown(self.model)
        advance_countdown(self.model)
        events = tuple(self.model.events)
        self.model.acknowledge_outcome()
        self.model.acknowledge_outcome()
        self.assertEqual(self.request.call_count, 1)
        self.reply(False)
        self.assertEqual(self.model.outcome, "critical")
        self.assertTrue(self.model.response_unacknowledged)
        self.model.acknowledge_outcome()
        self.reply(True)
        self.assertIsNone(self.model.outcome)
        self.assertFalse(self.model.response_unacknowledged)
        self.assertEqual(tuple(self.model.events), events)
        self.assertTrue(self.model.armed)

    def test_acknowledgement_cannot_authorize_a_new_incident(self) -> None:
        """
        Reject late acknowledgement success after a new countdown.

        :return: None.
        :rtype: None
        """

        self.model.sensors["Power"] = True
        for _ in range(self.model.countdown - 1):
            advance_countdown(self.model)
        advance_countdown(self.model)
        self.model.acknowledge_outcome()
        token = self.request.call_args.args[0]
        self.model.simulate("power")
        for _ in range(self.model.countdown - 1):
            advance_countdown(self.model)
        advance_countdown(self.model)
        self.model.authentication.completed.emit(token, True)
        self.assertEqual(self.model.outcome, "critical")
        self.assertTrue(self.model.response_unacknowledged)

    def test_quit_success_after_expiry_is_not_reused(self) -> None:
        """
        Invalidate a countdown-bound exit request when it expires.

        :return: None.
        :rtype: None
        """

        from PySide6.QtTest import QSignalSpy

        authorized = QSignalSpy(self.model.shutdown_authorized)
        self.model.request_shutdown()
        token = self.request.call_args.args[0]
        for _ in range(self.model.countdown - 1):
            advance_countdown(self.model)
        advance_countdown(self.model)
        self.model.authentication.completed.emit(token, True)
        self.assertEqual(authorized.count(), 0)
        self.assertEqual(self.model.outcome, "critical")
        self.model.request_shutdown()
        self.assertEqual(authorized.count(), 1)

    def test_defused_outcome_acknowledgement_never_prompts_again(
        self,
    ) -> None:
        """
        Do not challenge the user twice for an already defused incident.

        :return: None.
        :rtype: None
        """

        self.model.require_access_auth = True
        self.model.defuse()
        self.reply(True)
        self.request.reset_mock()
        self.model.acknowledge_outcome()
        self.request.assert_not_called()
        self.assertIsNone(self.model.outcome)

    def test_expired_outcome_without_defuse_opt_in_clears_immediately(
        self,
    ) -> None:
        """
        Do not use the unrelated access preference for acknowledgement.

        :return: None.
        :rtype: None
        """

        self.model.require_auth = False
        self.model.require_access_auth = True
        for _ in range(self.model.countdown - 1):
            advance_countdown(self.model)
        advance_countdown(self.model)
        self.model.acknowledge_outcome()
        self.request.assert_not_called()
        self.assertIsNone(self.model.outcome)

    def test_window_dismiss_and_approval_do_not_defuse(self) -> None:
        """
        Window dismissal and device approval leave the incident active.

        :return: None.
        :rtype: None
        """

        with patch.object(
            AuthenticationService, "touch_id_available", return_value=False
        ):
            window = SwiftGuardWindow(seed_demo=True, monitoring=False)
        try:
            window.require_defuse_auth.setChecked(True)
            with patch.object(window.model.authentication, "request") as auth:
                window.model.simulate("usb")
                window.require_defuse_auth.setChecked(False)
                self.assertTrue(window.require_defuse_auth.isChecked())
                window.dismiss_cluster()
                window.dismiss_from_outside()
                window.acknowledge_outcome()
                self.assertTrue(window.model.alarm)
                device = window.model.active_device
                assert device is not None
                window.model.set_trusted(device, True)
                self.assertTrue(window.model.alarm)
                auth.assert_not_called()
                window.toggle_protection()
                auth.assert_called_once()
                self.assertTrue(window.model.alarm)
        finally:
            window.close()
            window.deleteLater()

    def test_native_policy_and_password_only_access_control(self) -> None:
        """
        Use password-only access control unless Touch ID is allowed.

        :return: None.
        :rtype: None
        """

        context = MagicMock()
        context.canEvaluatePolicy_error_.return_value = (True, None)
        native: Any = SimpleNamespace(
            LAContext=SimpleNamespace(new=lambda: context),
            LAPolicyDeviceOwnerAuthentication=2,
            LAAccessControlOperationUseItem=1,
        )
        security = MagicMock()
        security.SecAccessControlCreateWithFlags.return_value = (
            "memory-only-access-control",
            None,
        )
        service = AuthenticationService()
        results: list[tuple[int, bool]] = []
        service.completed.connect(lambda t, s: results.append((t, s)))
        with (
            patch("core.platform.authentication.sys.platform", "darwin"),
            patch.dict(
                "sys.modules",
                {"LocalAuthentication": native, "Security": security},
            ),
        ):
            service.request(1, False, "Defuse")
            context.evaluatePolicy_localizedReason_reply_.assert_not_called()
            ctx = context
            invoke = ctx.evaluateAccessControl_operation_localizedReason_reply_
            callback = invoke.call_args.args[-1]
            callback(True, object())
            self.app.processEvents()
            self.assertEqual(results, [(1, False)])
            service.request(2, True, "Defuse")
            context.evaluatePolicy_localizedReason_reply_.assert_called_once()
            callback = (
                context.evaluatePolicy_localizedReason_reply_.call_args.args[
                    -1
                ]
            )
            callback(True, None)
            self.app.processEvents()
            self.assertEqual(results[-1], (2, True))
            service.cancel()

    def test_native_errors_unavailable_and_stale_callbacks_deny(self) -> None:
        """
        Discard cancellation and stale replies without granting access.

        :return: None.
        :rtype: None
        """

        service = AuthenticationService()
        results: list[tuple[int, bool]] = []
        service.completed.connect(lambda t, s: results.append((t, s)))
        with patch("core.platform.authentication.sys.platform", "unsupported"):
            service.request(1, True, "Defuse")
        self.app.processEvents()
        self.assertEqual(results, [(1, False)])
        service._token = 2
        service._reply.emit(1, True)
        self.app.processEvents()
        self.assertEqual(results, [(1, False)])
        service.cancel()
        service._reply.emit(2, True)
        self.app.processEvents()
        self.assertEqual(results, [(1, False)])

    def test_native_exceptions_and_capability_errors_deny(self) -> None:
        """
        Fail closed before evaluation when native capability fails.

        :return: None.
        :rtype: None
        """

        context = MagicMock()
        native = SimpleNamespace(
            LAContext=SimpleNamespace(new=lambda: context),
            LAPolicyDeviceOwnerAuthentication=2,
        )
        service = AuthenticationService()
        results: list[tuple[int, bool]] = []
        service.completed.connect(lambda t, s: results.append((t, s)))
        with (
            patch("core.platform.authentication.sys.platform", "darwin"),
            patch.dict("sys.modules", {"LocalAuthentication": native}),
        ):
            context.canEvaluatePolicy_error_.return_value = (False, object())
            service.request(1, True, "Defuse")
            self.app.processEvents()
            context.canEvaluatePolicy_error_.side_effect = RuntimeError()
            service.request(2, False, "Defuse")
            self.app.processEvents()
            context.evaluatePolicy_localizedReason_reply_.assert_not_called()
            context.evaluateAccessControl_operation_localizedReason_reply_.assert_not_called()
        self.assertEqual(results, [(1, False), (2, False)])

    def test_unavailable_owner_authentication_disables_activation(
        self,
    ) -> None:
        """
        Disable opt-in when macOS cannot authenticate the account owner.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(
                AuthenticationService, "available", return_value=False
            ),
            patch.object(
                AuthenticationService, "touch_id_available", return_value=False
            ),
        ):
            window = SwiftGuardWindow(monitoring=False)
        try:
            window.languages.set_language("en")
            self.assertFalse(window.require_defuse_auth.isEnabled())
            self.assertFalse(window.require_access_auth.isEnabled())
            self.assertFalse(window.allow_touch_id.isEnabled())
            self.assertIn(
                "password", window.require_defuse_auth.toolTip().lower()
            )
            window.model.require_auth = True
            window.model.simulation_enabled = True
            window.model.simulate("usb")
            with patch.object(window.model.authentication, "request") as auth:
                window.model.defuse()
                token = auth.call_args.args[0]
                window.model.authentication.completed.emit(token, False)
            self.assertTrue(window.model.alarm)
            self.assertFalse(window.notification.isVisible())
        finally:
            window.close()
            window.deleteLater()

    def test_owner_capability_check_reports_missing_password(self) -> None:
        """
        Trust native capability errors rather than attempting passwords.

        :return: None.
        :rtype: None
        """

        context = MagicMock()
        native = SimpleNamespace(
            LAContext=SimpleNamespace(new=lambda: context),
            LAPolicyDeviceOwnerAuthentication=2,
        )
        service = AuthenticationService()
        with (
            patch("core.platform.authentication.sys.platform", "darwin"),
            patch.dict("sys.modules", {"LocalAuthentication": native}),
        ):
            context.canEvaluatePolicy_error_.return_value = (False, object())
            self.assertFalse(service.available())
            context.canEvaluatePolicy_error_.return_value = (True, None)
            self.assertTrue(service.available())
            context.evaluatePolicy_localizedReason_reply_.assert_not_called()
        self.assertEqual(context.invalidate.call_count, 2)

    def test_access_preference_gates_tray_and_quit_but_not_pause(self) -> None:
        """
        Keep access authentication independent of defusal and pausing.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(seed_demo=True, monitoring=False)
        try:
            window.require_defuse_auth.setChecked(True)
            window.hide()
            with patch.object(window.model.authentication, "request") as auth:
                window.toggle_from_tray()
                auth.assert_not_called()
                self.assertTrue(window.isVisible())
                window.hide()
                window.require_access_auth.setChecked(True)
                window.toggle_from_tray()
                token = auth.call_args.args[0]
                self.assertFalse(window.isVisible())
                window.model.authentication.completed.emit(token, False)
                self.assertFalse(window.isVisible())
                window.toggle_from_tray()
                token = auth.call_args.args[0]
                window.model.authentication.completed.emit(token, True)
                self.assertTrue(window.isVisible())
                auth.reset_mock()
                window.model.set_armed(False)
                auth.assert_called_once()
                self.assertTrue(window.model.armed)
                window.model.authentication.completed.emit(
                    auth.call_args.args[0], True
                )
                self.assertFalse(window.model.armed)
                auth.reset_mock()
                window.model.request_shutdown()
                auth.assert_called_once()
                token = auth.call_args.args[0]
                window.model.authentication.completed.emit(token, False)
                self.assertFalse(window._quit_authorized)
                window.authentication_state_changed(True)
                window.tray_ready = True
                window.dismiss_if_inactive()
                window.dismiss_cluster()
                self.assertTrue(window.isVisible())
                window.authentication_state_changed(False)
                window.tray_ready = False
        finally:
            window.close()
            window.deleteLater()

    def test_authentication_recovery_keeps_window_visible_briefly(
        self,
    ) -> None:
        """
        Preserve the window through native prompt focus recovery.

        :return: None.
        :rtype: None
        """

        from PySide6.QtTest import QTest

        window = SwiftGuardWindow(monitoring=False)
        try:
            window.show()
            window.tray_ready = True
            window.authentication_state_changed(True)
            window.authentication_state_changed(False)
            window.dismiss_if_inactive()
            window.dismiss_cluster()
            self.assertTrue(window.isVisible())
            QTest.qWait(1850)
            window.dismiss_cluster()
            self.assertFalse(window.isVisible())
        finally:
            window.tray_ready = False
            window.close()
            window.deleteLater()

    def test_opt_out_is_blocked_until_incident_is_defused(self) -> None:
        """
        Keep opt-in through checkbox edits and encrypted writes.

        :return: None.
        :rtype: None
        """

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        store = ConfigurationStore(
            Path(temporary.name) / "settings.enc", MemoryPasswords()
        )
        store.update(armed=True, setup_completed=True)
        window = SwiftGuardWindow(
            seed_demo=True, monitoring=False, configuration_store=store
        )
        try:
            window.require_defuse_auth.setChecked(True)
            with patch.object(window.model.authentication, "request") as auth:
                window.model.simulate("usb")
                window.require_defuse_auth.setChecked(False)
                self.assertTrue(window.require_defuse_auth.isChecked())
                window.preferences.writer.flush()
                self.assertTrue(store.preferences.require_auth)
                window.toggle_protection()
                token = auth.call_args.args[0]
                window.model.authentication.completed.emit(token, False)
                self.assertTrue(window.require_defuse_auth.isChecked())
                self.assertTrue(window.model.alarm)
                window.model.set_armed(False)
                self.assertTrue(store.preferences.armed)
                window.model.authentication.completed.emit(
                    auth.call_args.args[0], True
                )
                self.assertFalse(store.preferences.armed)
                window.require_defuse_auth.setChecked(False)
                self.assertTrue(window.require_defuse_auth.isChecked())
                window.model.defuse()
                token = auth.call_args.args[0]
                window.model.authentication.completed.emit(token, True)
                self.assertFalse(window.model.armed)
                with patch.object(
                    window.preferences.authentication, "request"
                ) as policy:
                    window.require_defuse_auth.setChecked(False)
                    self.assertTrue(window.require_defuse_auth.isChecked())
                    window.preferences.authentication.completed.emit(
                        policy.call_args.args[0], True
                    )
                self.assertFalse(window.require_defuse_auth.isChecked())
                window.preferences.writer.flush()
                self.assertFalse(store.preferences.require_auth)
        finally:
            window.close()
            window.deleteLater()

    def test_native_quit_and_window_close_use_model_guard(self) -> None:
        """
        Reject native application quit and close without native success.

        :return: None.
        :rtype: None
        """

        from PySide6.QtCore import QEvent

        window = SwiftGuardWindow(seed_demo=True, monitoring=False)
        try:
            window.require_defuse_auth.setChecked(True)
            window.require_access_auth.setChecked(False)
            window.exit_on_close = True
            with (
                patch.object(window.model.authentication, "request") as auth,
                patch.object(self.app, "quit"),
            ):
                window.model.simulate("usb")
                event = QEvent(QEvent.Type.Quit)
                self.assertTrue(QApplication.sendEvent(self.app, event))
                token = auth.call_args.args[0]
                window.model.authentication.completed.emit(token, False)
                self.assertTrue(window.model.alarm)
                self.assertTrue(window.model.timer.isActive())
                self.assertFalse(window._quit_authorized)
                self.assertFalse(window.close())
                token = auth.call_args.args[0]
                with patch.object(window, "close"):
                    window.model.authentication.completed.emit(token, True)
                    self.assertTrue(window._quit_authorized)
                    self.app.processEvents()
                self.assertTrue(window.model.alarm)
        finally:
            window.exit_on_close = False
            window.close()
            window.deleteLater()

    def test_expired_banner_cannot_be_dismissed_or_opted_out_without_auth(
        self,
    ) -> None:
        """
        Route the banner close button through the model's native guard.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(seed_demo=True, monitoring=False)
        try:
            window.require_defuse_auth.setChecked(True)
            window.model.save_rule(grace_seconds=1, email=False)
            window.model.simulate("usb")
            advance_countdown(window.model)
            with patch.object(window.model.authentication, "request") as auth:
                window.require_defuse_auth.setChecked(False)
                self.assertTrue(window.require_defuse_auth.isChecked())
                window.outcome_ack.click()
                token = auth.call_args.args[0]
                window.model.authentication.completed.emit(token, False)
                self.assertEqual(window.model.outcome, "critical")
                self.assertFalse(window.message_box.isHidden())
                window.outcome_ack.click()
                token = auth.call_args.args[0]
                window.model.authentication.completed.emit(token, True)
                self.assertIsNone(window.model.outcome)
                self.assertTrue(window.message_box.isHidden())
                self.assertTrue(window.model.incidents.response_committed)
                with patch.object(
                    window.preferences.authentication, "request"
                ) as policy:
                    window.require_defuse_auth.setChecked(False)
                    self.assertTrue(window.require_defuse_auth.isChecked())
                    policy.assert_not_called()
        finally:
            window.close()
            window.deleteLater()


if __name__ == "__main__":
    unittest.main()
