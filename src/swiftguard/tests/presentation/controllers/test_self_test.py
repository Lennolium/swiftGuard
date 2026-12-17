#!/usr/bin/env python3

"""
controllers/test_self_test.py: Gate the Option-click helper self-test.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from core.platform.helper import HelperHealth
from core.platform.helper_stress import StressReport
from presentation.controllers import self_test
from presentation.window import SwiftGuardWindow


class SelfTestControllerTests(unittest.TestCase):
    """
    Never contact a helper or macOS authentication in tests.
    """

    @classmethod
    def setUpClass(cls) -> None:
        """
        Share the offscreen Qt application.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """
        Build an English fixture with a ready, inert helper service.

        :return: None.
        :rtype: None
        """

        with patch(
            "presentation.i18n.LanguageManager.system_language",
            return_value="en",
        ):
            self.window = SwiftGuardWindow(seed_demo=True, monitoring=False)
        self.controller = self.window.self_test
        helper = self.window.session.helper
        helper.enabled = True
        helper.health = HelperHealth("ready", filesystem=True)
        self.start = MagicMock(return_value=True)
        self.cancel = MagicMock()
        helper.start_self_test = self.start  # type: ignore[method-assign]
        helper.cancel_self_test = self.cancel  # type: ignore[method-assign]
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        home = patch.object(Path, "home", return_value=Path(self.home.name))
        home.start()
        self.addCleanup(home.stop)
        self.request = patch.object(
            self.controller.authentication, "request"
        ).start()
        self.addCleanup(patch.stopall)

    def tearDown(self) -> None:
        """
        Release prompts and the fixture window.

        :return: None.
        :rtype: None
        """

        if self.controller.dialog is not None:
            self.controller.dialog.reject()
        self.window.maintenance.timer.stop()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def option_click(self) -> None:
        """
        Click Check while Option is held and accept the confirmation.

        :return: None.
        :rtype: None
        """

        with patch.object(
            self_test.QApplication,
            "keyboardModifiers",
            return_value=Qt.KeyboardModifier.AltModifier,
        ):
            self.controller.clicked()
        self.assertIsNotNone(self.controller.dialog)
        self.controller._confirmed(QMessageBox.StandardButton.Ok)

    def test_plain_click_only_probes(self) -> None:
        """
        Keep the existing Check behavior without Option.

        :return: None.
        :rtype: None
        """

        with patch.object(self.window.session.helper, "probe") as probe:
            self.controller.clicked()

        probe.assert_called_once_with()
        self.assertIsNone(self.controller.dialog)
        self.request.assert_not_called()

    def test_authenticated_run_records_result_and_cleans_up(self) -> None:
        """
        Require authentication, show progress and remove canaries.

        :return: None.
        :rtype: None
        """

        self.option_click()
        token = self.request.call_args.args[0]
        self.start.assert_not_called()

        self.controller._authenticated(token, True)

        rounds, workspace = self.start.call_args.args
        self.assertEqual(rounds, self_test.ROUNDS)
        self.assertEqual(workspace.parent, Path(self.home.name))
        self.assertTrue(workspace.is_dir())
        self.assertEqual(self.window.helper_check.text(), "Stop")
        report = StressReport(self_test.ROUNDS, attempted=7)
        self.window.session.helper.self_test_progress.emit(report)
        self.assertIn("7 of 100", self.window.helper_status.text())

        (workspace / "canary-0000.bin").write_bytes(b"left")
        report = StressReport(1, completed=1, attempted=1)
        self.window.session.helper.self_test_finished.emit(report)

        self.assertFalse(workspace.exists())
        self.assertFalse(self.controller.running)
        self.assertEqual(self.window.helper_check.text(), "Check")
        event = self.window.model.events[-1]
        self.assertEqual(event.title, "Helper self-test")
        self.assertEqual(event.result, "Passed")
        self.assertEqual(self.window.notification_target, "events")

    def finish(
        self,
        report: StressReport,
    ) -> None:
        """
        Complete an authenticated run with a given report.

        :param report: Final report.
        :type report: StressReport
        :return: None.
        :rtype: None
        """

        self.option_click()
        self.controller._authenticated(self.request.call_args.args[0], True)
        self.window.session.helper.self_test_finished.emit(report)

    def test_passed_and_stopped_notices_expire_or_hide_on_click(
        self,
    ) -> None:
        """
        Hide non-failure results after a timeout or when opened.

        :return: None.
        :rtype: None
        """

        reports = (
            StressReport(1, completed=1, attempted=1),
            StressReport(2, completed=1, attempted=1, cancelled=True),
        )
        for report in reports:
            with self.subTest(passed=report.passed):
                self.finish(report)
                self.assertTrue(self.controller._expiry.isActive())
                self.assertEqual(
                    self.controller._expiry.interval(),
                    self_test.NOTICE_SECONDS * 1000,
                )
                self.controller._expire()
                self.assertEqual(self.window.notification_text, "")

        self.finish(reports[1])
        with patch.object(self.window, "toggle_box") as toggle:
            self.window.open_notification()
        toggle.assert_called_once_with("events")
        self.assertEqual(self.window.notification_text, "")

    def test_failed_notice_stays_until_opened(self) -> None:
        """
        Keep failures visible until the user opens the event log.

        :return: None.
        :rtype: None
        """

        self.finish(StressReport(1, attempted=1, failures={"shred:x": 1}))
        self.assertFalse(self.controller._expiry.isActive())
        text = self.window.notification_text
        self.assertIn("failed", text)

        self.app.processEvents()
        self.assertEqual(self.window.notification_text, text)

        with patch.object(self.window, "toggle_box") as toggle:
            self.window.open_notification()
        toggle.assert_called_once_with("events")
        self.assertEqual(self.window.notification_text, "")

    def test_expiry_keeps_newer_notices(self) -> None:
        """
        Never hide a notice that replaced the self-test result.

        :return: None.
        :rtype: None
        """

        self.finish(StressReport(1, completed=1, attempted=1))
        self.window.set_notification("Newer notice")

        self.controller._expire()

        self.assertEqual(self.window.notification_text, "Newer notice")
        with patch.object(self.window, "toggle_box"):
            self.window.open_notification()
        self.assertEqual(self.window.notification_text, "Newer notice")

    def test_failed_authentication_never_starts(self) -> None:
        """
        Deny the run when macOS authentication fails.

        :return: None.
        :rtype: None
        """

        self.option_click()
        self.controller._authenticated(self.request.call_args.args[0], False)

        self.start.assert_not_called()
        self.assertEqual(list(Path(self.home.name).iterdir()), [])

    def test_blocked_state_prevents_and_cancels_runs(self) -> None:
        """
        Refuse during incidents and stop a running test on alarms.

        :return: None.
        :rtype: None
        """

        with patch.object(self.controller, "blocked", return_value=True):
            self.controller.request()
        self.assertIsNone(self.controller.dialog)
        self.assertIn("Self-test unavailable", self.window.notification.text())
        self.assertEqual(self.window.notification_target, "settings")

        self.option_click()
        self.controller._authenticated(self.request.call_args.args[0], True)
        with patch.object(self.controller, "blocked", return_value=True):
            self.window.model.changed.emit()
        self.cancel.assert_called_once_with()

        self.controller.stop()
        self.assertEqual(self.cancel.call_count, 2)

    def test_helper_health_change_stops_running_test(self) -> None:
        """
        Stop promptly when a fresh helper check becomes unavailable.

        :return: None.
        :rtype: None
        """

        self.option_click()
        self.controller._authenticated(self.request.call_args.args[0], True)
        helper = self.window.session.helper
        helper.changed.emit()
        self.cancel.assert_not_called()

        helper.health = HelperHealth("unavailable")
        helper.changed.emit()

        self.cancel.assert_called_once_with()
        self.assertEqual(helper.health.state, "unavailable")
        helper.self_test_finished.emit(
            StressReport(100, completed=5, attempted=6, cancelled=True)
        )
        self.assertIn(
            "Stop reason: Helper not ready",
            self.window.model.events[-1].detail,
        )

    def test_helper_health_change_cancels_pending_authentication(self) -> None:
        """
        Retire a pending challenge when helper health is lost.

        :return: None.
        :rtype: None
        """

        self.option_click()
        with patch.object(self.controller.authentication, "cancel") as cancel:
            helper = self.window.session.helper
            helper.health = HelperHealth("unavailable")
            helper.changed.emit()

        cancel.assert_called_once_with()
        self.assertFalse(self.controller._pending)
        self.start.assert_not_called()

    def test_defused_incident_no_longer_blocks(self) -> None:
        """
        Block during the countdown but not after a finished defusal.

        :return: None.
        :rtype: None
        """

        model = self.window.model
        model.set_armed(True)
        model.simulate("usb")
        self.assertTrue(self.controller.blocked())
        model.defuse()
        self.assertFalse(model.alarm)
        self.assertIsNotNone(model.incidents.current)
        self.assertFalse(self.controller.blocked())
        self.window.acknowledge_outcome()

        self.assertFalse(self.controller.blocked())

    def test_authentication_is_rechecked_against_state(self) -> None:
        """
        Do not start when protection state changed during the prompt.

        :return: None.
        :rtype: None
        """

        self.option_click()
        with patch.object(self.controller, "blocked", return_value=True):
            self.controller._authenticated(
                self.request.call_args.args[0], True
            )

        self.start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
