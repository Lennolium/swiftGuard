#!/usr/bin/env python3

"""
controllers/test_self_test.py: Gate the Option-click helper self-test.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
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
        self.assertIn("self-test", self.window.notification.text())
        self.assertEqual(self.window.notification_target, "settings")

        self.option_click()
        self.controller._authenticated(self.request.call_args.args[0], True)
        with patch.object(self.controller, "blocked", return_value=True):
            self.window.model.changed.emit()
        self.cancel.assert_called_once_with()

        self.controller.stop()
        self.assertEqual(self.cancel.call_count, 2)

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
