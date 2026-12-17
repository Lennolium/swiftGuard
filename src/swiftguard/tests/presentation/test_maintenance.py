#!/usr/bin/env python3

"""
presentation/test_maintenance.py: Isolate explicit maintenance controls.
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
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import QByteArray, QPoint, QProcess, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QMessageBox

from core.platform.helper import HelperHealth
from presentation.controllers import maintenance
from presentation.pages.settings import refresh_helper
from presentation.window import SwiftGuardWindow


class MaintenanceTests(unittest.TestCase):
    """
    Never start native maintenance, Keychain or Finder in tests.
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
        Construct a nonmonitoring fixture with explicit English copy.

        :return: None.
        :rtype: None
        """

        with patch(
            "presentation.i18n.LanguageManager.system_language",
            return_value="en",
        ):
            self.window = SwiftGuardWindow(seed_demo=True, monitoring=False)
        self.controller = self.window.maintenance

    def tearDown(self) -> None:
        """
        Release prompts, polling and the fixture window.

        :return: None.
        :rtype: None
        """

        if self.controller.dialog is not None:
            self.controller.dialog.reject()
        self.controller.timer.stop()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_source_controls_cannot_run_native_maintenance(self) -> None:
        """
        Keep source fixtures inert and surface installation guidance.

        :return: None.
        :rtype: None
        """

        with patch.object(maintenance.QProcess, "startDetached") as start:
            self.window.about_uninstall.click()
            self.assertIsNone(self.controller.dialog)
            self.assertIn("installed app", self.window.notification.text())
            self.controller.start(
                maintenance.MaintenanceOperation.UNINSTALL, True
            )
            start.assert_not_called()
        self.assertFalse(self.window.helper_toggle.isEnabled())
        self.assertFalse(hasattr(self.window, "helper_install"))
        self.assertFalse(hasattr(self.window, "helper_uninstall"))

    def test_installed_maintenance_does_not_require_root_app_or_exact_argv(
        self,
    ) -> None:
        """
        Gate on production identity and tool, not Python paths.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(maintenance.sys, "platform", "darwin"),
            patch.object(maintenance._production_identity, "PRODUCTION", True),
            patch.object(maintenance.sys, "executable", "/bundled/python"),
            patch.object(
                maintenance.Path,
                "lstat",
                return_value=SimpleNamespace(st_mode=0o100555, st_uid=0),
            ),
            patch.object(maintenance.os, "access", return_value=True),
            patch.object(maintenance.os, "geteuid", return_value=501),
        ):
            self.assertTrue(maintenance.available())
            with patch.object(
                maintenance._production_identity, "PRODUCTION", False
            ):
                self.assertFalse(maintenance.available())

    def test_invalid_operation_cannot_launch_maintenance(self) -> None:
        """
        Reject unknown operations before prompting or launching a tool.

        :return: None.
        :rtype: None
        """

        with patch.object(maintenance.QProcess, "startDetached") as start:
            with self.assertRaises(TypeError):
                self.controller.confirm("--uninstall")
            with self.assertRaises(TypeError):
                self.controller.start("--uninstall", True)
            start.assert_not_called()
        self.assertIsNone(self.controller.dialog)

    def test_helper_offers_explicit_start_and_stop(self) -> None:
        """
        Offer separately confirmed start and stop operations.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(maintenance, "available", return_value=True),
            patch("presentation.pages.settings.available", return_value=True),
            patch.object(
                maintenance.QProcess,
                "startDetached",
                return_value=(True, 12345),
            ) as start,
        ):
            self.controller.running = False
            self.window.session.helper.health = HelperHealth("unavailable")
            refresh_helper(self.window)
            self.assertEqual(self.window.helper_toggle.text(), "Start helper")
            self.window.helper_toggle.click()
            dialog = self.controller.dialog
            assert dialog is not None
            self.assertEqual(dialog.windowTitle(), "Start helper")
            dialog.done(QMessageBox.StandardButton.Ok)
            start.assert_called_once_with(str(maintenance.TOOL), ["--start"])
            self.controller.busy = False
            self.controller.running = True
            self.window.session.helper.health = HelperHealth(
                "ready", True, True, True
            )
            refresh_helper(self.window)
            start.reset_mock()
            self.assertEqual(self.window.helper_toggle.text(), "Stop helper")
            self.window.helper_toggle.click()
            dialog = self.controller.dialog
            assert dialog is not None
            self.assertEqual(dialog.windowTitle(), "Stop helper")
            self.assertIn("unavailable", dialog.text())
            dialog.done(QMessageBox.StandardButton.Ok)
            start.assert_called_once_with(str(maintenance.TOOL), ["--stop"])
            self.assertIs(
                self.window.helper_check.parentWidget(),
                self.window.helper_toggle.parentWidget(),
            )
            self.window.languages.set_language("de")
            self.assertEqual(
                self.window.helper_toggle.text(), "Helper stoppen"
            )
            self.window.session.helper.health = HelperHealth("unavailable")
            self.controller.running = False
            refresh_helper(self.window)
            self.assertEqual(
                self.window.helper_toggle.text(), "Helper starten"
            )
            self.controller.running = None
            refresh_helper(self.window)
            self.assertEqual(
                self.window.helper_toggle.text(), "Helper starten"
            )
            self.assertEqual(
                self.window.helper_toggle.toolTip(),
                "Status des Helpers unbekannt. Du kannst versuchen, "
                "den Helper zu starten.",
            )

    def test_running_helper_is_not_mistaken_for_stopped_when_unreachable(
        self,
    ) -> None:
        """
        Parse launchd state independently of socket readiness.

        :return: None.
        :rtype: None
        """

        process = self.controller.status_process
        with (
            patch.object(maintenance, "available", return_value=True),
            patch.object(process, "start") as start,
        ):
            self.controller.check_running()
            start.assert_called_once_with(
                "/bin/launchctl",
                ["print", "system/dev.lennolium.swiftguardhelper"],
            )
        for output, code, expected in (
            (b"state = running\n\tpid = 1234\n", 0, True),
            (b"state = waiting\n", 0, False),
            (b"", 113, False),
        ):
            with patch.object(
                process,
                "readAllStandardOutput",
                return_value=QByteArray(output),
            ):
                self.controller.receive_running(
                    code, QProcess.ExitStatus.NormalExit
                )
            self.assertIs(self.controller.running, expected)
        with (
            patch.object(
                process, "readAllStandardOutput", return_value=QByteArray()
            ),
            self.assertLogs(maintenance.LOGGER, level="WARNING"),
        ):
            self.controller.receive_running(5, QProcess.ExitStatus.NormalExit)
        self.assertIsNone(self.controller.running)

    def test_check_is_read_only_and_unknown_state_allows_recovery(
        self,
    ) -> None:
        """
        Keep the connection check separate from native maintenance.

        :return: None.
        :rtype: None
        """

        helper = self.window.session.helper
        helper.enabled = True
        self.controller.running = None
        with (
            patch("presentation.pages.settings.available", return_value=True),
            patch.object(helper, "probe") as probe,
            patch.object(self.controller, "confirm") as confirm,
        ):
            refresh_helper(self.window)
            self.assertTrue(self.window.helper_check.isEnabled())
            self.assertEqual(self.window.helper_toggle.text(), "Start helper")
            self.assertIn("unknown", self.window.helper_toggle.toolTip())
            self.window.helper_check.click()
            probe.assert_called_once_with()
            confirm.assert_not_called()
            self.window.helper_toggle.click()
            confirm.assert_called_once_with(
                maintenance.MaintenanceOperation.START
            )
            self.controller.running = True
            helper.health = HelperHealth("unavailable")
            refresh_helper(self.window)
            self.assertEqual(self.window.helper_toggle.text(), "Stop helper")
            helper.health = HelperHealth("checking")
            refresh_helper(self.window)
            self.assertFalse(self.window.helper_check.isEnabled())
        helper.enabled = False

    def test_uninstall_confirmation_defaults_to_keep_data(self) -> None:
        """
        Require confirmation; default Cancel and unchecked data removal.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(maintenance, "available", return_value=True),
            patch.object(self.controller, "start") as start,
        ):
            self.window.about_uninstall.click()
            dialog = self.controller.dialog
            assert dialog is not None
            self.assertIn("protection will stop", dialog.text())
            self.assertFalse(dialog.checkBox().isChecked())
            self.assertEqual(
                dialog.defaultButton(),
                dialog.button(QMessageBox.StandardButton.Cancel),
            )
            dialog.done(QMessageBox.StandardButton.Cancel)
            start.assert_not_called()
            self.window.about_uninstall.click()
            dialog = self.controller.dialog
            assert dialog is not None
            self.app.processEvents()
            checkbox = dialog.checkBox()
            assert checkbox is not None
            unchecked = checkbox.grab().toImage()
            QTest.mouseClick(
                checkbox,
                Qt.MouseButton.LeftButton,
                pos=QPoint(9, checkbox.height() // 2),
            )
            self.assertTrue(checkbox.isChecked())
            self.app.processEvents()
            self.assertNotEqual(unchecked, checkbox.grab().toImage())
            dialog.done(QMessageBox.StandardButton.Ok)
            start.assert_called_once_with(
                maintenance.MaintenanceOperation.UNINSTALL, True
            )

    def test_uninstall_checkbox_keyboard_and_unchecked_confirmation(
        self,
    ) -> None:
        """
        Allow keyboard selection and preserve explicit opt-in semantics.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(maintenance, "available", return_value=True),
            patch.object(self.controller, "start") as start,
        ):
            self.window.about_uninstall.click()
            dialog = self.controller.dialog
            assert dialog is not None
            checkbox = dialog.checkBox()
            assert checkbox is not None
            checkbox.setFocus()
            QTest.keyClick(checkbox, Qt.Key.Key_Space)
            self.assertTrue(checkbox.isChecked())
            QTest.keyClick(checkbox, Qt.Key.Key_Space)
            self.assertFalse(checkbox.isChecked())
            dialog.done(QMessageBox.StandardButton.Ok)
            start.assert_called_once_with(
                maintenance.MaintenanceOperation.UNINSTALL, False
            )

    def test_stop_requires_confirmation_and_has_no_delete_option(
        self,
    ) -> None:
        """
        Require confirmation and do not conflate stop with uninstall.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(maintenance, "available", return_value=True),
            patch("presentation.pages.settings.available", return_value=True),
            patch.object(self.controller, "start") as start,
        ):
            self.controller.running = True
            refresh_helper(self.window)
            self.window.helper_toggle.click()
            dialog = self.controller.dialog
            assert dialog is not None
            self.assertIsNone(dialog.checkBox())
            self.assertEqual(dialog.findChildren(QCheckBox), [])
            self.assertNotIn("replayed", dialog.text())
            self.assertIn("Administrator approval", dialog.text())
            dialog.done(QMessageBox.StandardButton.Ok)
            start.assert_called_once_with(
                maintenance.MaintenanceOperation.STOP, False
            )
            self.window.languages.set_language("de")
            self.assertEqual(self.window.about_logs.text(), "Logs anzeigen")
            self.assertEqual(
                self.window.about_uninstall.text(), "swiftGuard deinstallieren"
            )

    def test_initial_grace_retries_and_exposes_failure_at_deadline(
        self,
    ) -> None:
        """
        Allow startup once without hiding subsequent connection loss.

        :return: None.
        :rtype: None
        """

        helper = self.window.session.helper
        helper.enabled = True
        self.controller.startup_grace.start()
        self.controller.startup_retry.start()
        helper.health = HelperHealth("unavailable")
        with (
            patch.object(maintenance, "available", return_value=False),
            patch.object(helper, "probe") as probe,
        ):
            helper.changed.emit()
            self.assertFalse(self.controller.helper_unavailable)
            self.assertEqual(self.controller.startup_grace.interval(), 10_000)
            self.controller.startup_retry.timeout.emit()
            probe.assert_called_once_with(background=True)
            self.controller.finish_startup()
            self.assertTrue(self.controller.helper_unavailable)
            self.assertEqual(self.window.status.text(), "Helper unavailable")
            self.assertFalse(self.controller.startup_retry.isActive())
            helper.health = HelperHealth("ready", True, True, True)
            helper.changed.emit()
            self.assertFalse(self.controller.helper_unavailable)
            helper.health = HelperHealth("unavailable")
            helper.changed.emit()
            self.assertTrue(self.controller.helper_unavailable)
            self.assertFalse(self.controller.startup_grace.isActive())

    def test_successful_startup_ends_grace_early(self) -> None:
        """
        Report a later failure immediately after initial readiness.

        :return: None.
        :rtype: None
        """

        helper = self.window.session.helper
        helper.enabled = True
        self.controller.startup_grace.start()
        self.controller.startup_retry.start()
        helper.health = HelperHealth("ready", True, True, True)
        helper.changed.emit()
        self.assertFalse(self.controller.startup_grace.isActive())
        self.assertFalse(self.controller.startup_retry.isActive())
        with patch.object(maintenance, "available", return_value=False):
            helper.health = HelperHealth("unavailable")
            helper.changed.emit()
        self.assertTrue(self.controller.helper_unavailable)

    def test_fixed_native_arguments_and_busy_polling(self) -> None:
        """
        Reprobe after exit without claiming maintenance succeeded.

        :return: None.
        :rtype: None
        """

        self.window.session.helper.health = HelperHealth(
            "ready", True, True, True
        )
        with (
            patch.object(maintenance, "available", return_value=True),
            patch.object(
                maintenance.QProcess,
                "startDetached",
                return_value=(True, 12345),
            ) as start,
            patch.object(self.window.session.helper, "probe") as probe,
            patch.object(maintenance.os, "kill") as alive,
            patch.object(self.controller, "check_running"),
        ):
            self.controller.start(maintenance.MaintenanceOperation.START, True)
            start.assert_called_once_with(str(maintenance.TOOL), ["--start"])
            self.assertTrue(self.controller.busy)
            self.assertFalse(self.window.about_uninstall.isEnabled())
            self.controller.start(
                maintenance.MaintenanceOperation.UNINSTALL, True
            )
            self.assertEqual(start.call_count, 1)
            self.controller.poll()
            self.assertTrue(self.controller.busy)
            alive.assert_called_once_with(12345, 0)
            alive.side_effect = ProcessLookupError
            self.controller.poll()
            self.assertFalse(self.controller.busy)
            probe.assert_called_once()
            self.assertTrue(self.window.about_uninstall.isEnabled())

    def test_uninstall_is_independent_and_exact_data_flag_is_opt_in(
        self,
    ) -> None:
        """
        Pass no paths, credentials or mutable source to privileged work.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(maintenance, "available", return_value=True),
            patch.object(
                maintenance.QProcess,
                "startDetached",
                return_value=(True, 12345),
            ) as start,
        ):
            self.controller.start(
                maintenance.MaintenanceOperation.UNINSTALL, False
            )
            start.assert_called_once_with(
                str(maintenance.TOOL), ["--uninstall"]
            )
            self.controller.busy = False
            self.controller.start(
                maintenance.MaintenanceOperation.UNINSTALL, True
            )
            self.assertEqual(
                start.call_args.args,
                (str(maintenance.TOOL), ["--uninstall", "--remove-data"]),
            )

    def test_launch_failure_and_status_tracking_errors_are_visible(
        self,
    ) -> None:
        """
        Never leave the UI busy or report success after an OS error.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(maintenance, "available", return_value=True),
            patch.object(
                maintenance.QProcess,
                "startDetached",
                return_value=(False, 0),
            ),
            self.assertLogs(maintenance.LOGGER, level="ERROR"),
        ):
            self.controller.start(
                maintenance.MaintenanceOperation.START, False
            )
        self.assertFalse(self.controller.busy)
        self.assertIn("could not be started", self.window.notification.text())
        self.controller.busy = True
        self.controller.pid = 12345
        with (
            patch.object(maintenance.os, "kill", side_effect=PermissionError),
            patch.object(self.window.session.helper, "probe") as probe,
            self.assertLogs(maintenance.LOGGER, level="ERROR"),
        ):
            self.controller.poll()
            probe.assert_called_once()
        self.assertIn("unknown", self.window.notification.text())
        self.assertFalse(self.controller.busy)

    def test_logs_open_actual_directory_and_surface_finder_failure(
        self,
    ) -> None:
        """
        Use a local directory URL without Console or shell commands.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "logs"
            with (
                patch.object(
                    maintenance,
                    "application_log_directory",
                    return_value=folder,
                ),
                patch.object(
                    maintenance.QDesktopServices,
                    "openUrl",
                    return_value=True,
                ) as open_url,
            ):
                self.window.about_logs.click()
                self.assertTrue(folder.is_dir())
                self.assertEqual(
                    open_url.call_args.args[0].toLocalFile(), str(folder)
                )
                open_url.return_value = False
                with self.assertLogs(maintenance.LOGGER, level="ERROR"):
                    self.window.about_logs.click()
                self.assertIn(
                    "Could not open", self.window.notification.text()
                )
