#!/usr/bin/env python3

"""
app/test_runtime.py: Clean termination and private fatal diagnostics.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

# Imports.
import io
import logging
import os
import signal
import subprocess
import sys
import threading
import unittest
import weakref
from argparse import Namespace
from contextlib import redirect_stderr
from typing import ClassVar
from unittest.mock import Mock, patch

from PySide6.QtCore import QMessageLogContext, QtMsgType, qWarning
from PySide6.QtWidgets import QApplication

from presentation.app import diagnostics
from presentation.app import runtime as runtime_module
from presentation.app.application import run_application, show_filevault_status
from presentation.app.runtime import (
    RecentLog,
    RuntimeLifecycle,
    log_qt_message,
)
from presentation.window import SwiftGuardWindow
from tests import PROJECT_ROOT
from tests.support.timing import advance_countdown


class RuntimeTests(unittest.TestCase):
    """
    Use fixture callbacks without sending signals to the test process.
    """

    app: ClassVar[QApplication]

    def test_old_macos_stops_before_probes_or_monitoring(self) -> None:
        """
        Enforce the version guard before creating observation services.

        :return: None.
        :rtype: None
        """

        with (
            patch("presentation.app.application.configure_logging"),
            patch(
                "core.platform.startup.platform.mac_ver",
                return_value=("13.6.9", ("", "", ""), ""),
            ),
            patch("presentation.app.application.FileVaultCheck") as filevault,
            patch("presentation.app.application.start_monitoring") as start,
            self.assertLogs("core.platform.startup", level="ERROR"),
        ):
            self.assertEqual(
                run_application(
                    self.app,
                    Namespace(log_level="INFO", dev=False),
                    PROJECT_ROOT,
                ),
                1,
            )
            filevault.assert_not_called()
            start.assert_not_called()

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for queued callbacks and isolated window cleanup.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def test_signal_is_deferred_and_cleanup_happens_once(self) -> None:
        """
        Defer Qt work and retain signal-derived process exit status.

        :return: None.
        :rtype: None
        """

        cleanup = Mock()
        original = sys.excepthook
        with (
            patch("presentation.app.runtime.signal.signal") as install,
            patch.object(self.app, "exit") as exit_app,
        ):
            runtime = RuntimeLifecycle(self.app, cleanup)
            try:
                self.assertEqual(install.call_count, 3)
                self.assertNotIn(
                    signal.SIGABRT,
                    [entry.args[0] for entry in install.call_args_list],
                )
                runtime.receive_signal(signal.SIGTERM, None)
                cleanup.assert_not_called()
                runtime.poll_signal()
                cleanup.assert_called_once_with(True)
                exit_app.assert_called_once_with(128 + signal.SIGTERM)
                runtime.poll_signal()
                cleanup.assert_called_once()
            finally:
                runtime.restore()
        self.assertIs(sys.excepthook, original)

    def test_real_signal_exits_qt_after_cleanup_in_child_process(self) -> None:
        """
        Deliver SIGTERM only to an isolated fixture process.

        :return: None.
        :rtype: None
        """

        script = """
import signal
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from presentation.app.runtime import RuntimeLifecycle
app = QApplication([])
runtime = RuntimeLifecycle(
    app, lambda save: print("cleaned", save, flush=True)
)
QTimer.singleShot(10, lambda: signal.raise_signal(signal.SIGTERM))
QTimer.singleShot(3000, lambda: app.exit(99))
try:
    raise SystemExit(app.exec())
finally:
    runtime.restore()
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", script],
            cwd=PROJECT_ROOT,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(
            result.returncode, 128 + signal.SIGTERM, result.stderr
        )
        self.assertIn("cleaned True", result.stdout)

    def test_alarm_logs_distinguish_selection_from_execution(self) -> None:
        """
        Record response decisions without details or false success.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False, developer_mode=True)
        try:
            window.model.save_rule(
                action="Hibernate", grace_seconds=1, email=False
            )
            with self.assertLogs("core.protection.model", "INFO") as logs:
                window.model.simulate("usb")
                advance_countdown(window.model)
            text = "\n".join(logs.output)
            self.assertIn("selected_action=Hibernate", text)
            self.assertIn("local_action_executed=False", text)
            self.assertIn("reason=execution_not_confirmed", text)
            self.assertIn("email disabled", text)
            self.assertNotIn("USB Storage", text)
        finally:
            window.close()
            window.deleteLater()

    def test_early_startup_failure_logs_private_diagnostics(self) -> None:
        """
        Record early failure locations and errno without secret text.

        :return: None.
        :rtype: None
        """

        script = """
import io
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch
from presentation.app.application import main
case = unittest.TestCase()
stderr = io.StringIO()
with (
    patch("sys.argv", ["main.py"]),
    patch("presentation.app.application.sys.platform", "darwin"),
    patch("presentation.app.application.SingleInstance") as factory,
    patch("presentation.app.application.configure_logging",
          side_effect=PermissionError(1, "secret-fixture")),
    patch("presentation.app.application.FileVaultCheck") as filevault,
    patch("presentation.app.application.start_monitoring") as start,
    patch("presentation.app.application.preflight_notice") as notice,
    case.assertLogs("presentation.app.application", "CRITICAL") as logs,
    redirect_stderr(stderr),
):
    factory.return_value.acquire.return_value = True
    case.assertEqual(main(), 1)
    start.assert_not_called()
    filevault.assert_not_called()
    notice.assert_called_once()
    factory.return_value.release.assert_called_once()
text = "\\n".join(logs.output)
for output in (text, stderr.getvalue()):
    case.assertIn("PermissionError errno=1", output)
    case.assertIn("in run_application", output)
    case.assertNotIn("secret-fixture", output)
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", script],
            cwd=PROJECT_ROOT,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_preflight_refuses_unsupported_os_or_unavailable_lock(
        self,
    ) -> None:
        """
        Stop before resources open on platform or locking failure.

        :return: None.
        :rtype: None
        """

        script = """
import sys
from unittest.mock import patch
from presentation.app.application import main
with (
    patch("sys.argv", ["main.py"]),
    patch("presentation.app.application.sys.platform", PLATFORM),
    patch("presentation.app.application.SingleInstance") as factory,
    patch("presentation.app.application.run_application") as run,
    patch("presentation.app.application.QMessageBox.critical") as critical,
    patch("presentation.app.application.QMessageBox.information") as info,
):
    if FAILURE:
        factory.return_value.acquire.side_effect = OSError("fixture")
    else:
        factory.return_value.acquire.return_value = False
    assert main() == 1
    run.assert_not_called()
    if PLATFORM != "darwin":
        factory.assert_not_called()
    if PLATFORM != "darwin" or FAILURE:
        critical.assert_called_once()
    else:
        info.assert_called_once()
"""
        for platform, failure in (
            ("linux", False),
            ("darwin", False),
            ("darwin", True),
        ):
            with self.subTest(platform=platform, failure=failure):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-c",
                        f"PLATFORM={platform!r}; FAILURE={failure!r}\n"
                        + script,
                    ],
                    cwd=PROJECT_ROOT,
                    env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_unhandled_error_stops_monitoring_without_secret_text(
        self,
    ) -> None:
        """
        Keep traceback locations, omit secret values and show failure.

        :return: None.
        :rtype: None
        """

        cleanup = Mock()
        with (
            patch("presentation.app.runtime.signal.signal"),
            patch.object(self.app, "exit") as exit_app,
            patch("presentation.app.runtime.CrashReportDialog") as dialog,
        ):
            runtime = RuntimeLifecycle(self.app, cleanup)
            try:
                try:
                    raise ValueError("fixture-secret-password")
                except ValueError as error:
                    with self.assertLogs(
                        "presentation.app.runtime", "CRITICAL"
                    ) as logs:
                        runtime.exception_hook(
                            type(error), error, error.__traceback__
                        )
                output = "\n".join(logs.output)
                self.assertIn("ValueError", output)
                self.assertIn("test_runtime.py", output)
                self.assertNotIn("fixture-secret-password", output)
                cleanup.assert_called_once_with(False)
                exit_app.assert_not_called()
                dialog.assert_called_once()
                self.assertIn(
                    "fixture-secret-password", dialog.call_args.args[0]
                )
                dialog.return_value.show.assert_called_once()
                runtime.fatal_error()
                dialog.assert_called_once()
                runtime.report_finished()
                exit_app.assert_called_once_with(1)
            finally:
                runtime.restore()

    def test_worker_exception_is_reported_on_qt_thread_and_hooks_restore(
        self,
    ) -> None:
        """
        Report worker failures without touching live services.

        :return: None.
        :rtype: None
        """

        previous = threading.excepthook
        cleanup = Mock()
        with (
            patch("presentation.app.runtime.signal.signal"),
            patch("presentation.app.runtime.CrashReportDialog") as dialog,
        ):
            runtime = RuntimeLifecycle(self.app, cleanup)
            try:

                def fail() -> None:
                    """
                    Raise an inert worker error.

                    :return: Never.
                    :rtype: None
                    """

                    raise ValueError("fixture worker details")

                with self.assertLogs("presentation.app.runtime", "CRITICAL"):
                    worker = threading.Thread(target=fail)
                    worker.start()
                    worker.join(timeout=2)
                    self.assertFalse(worker.is_alive())
                    cleanup.assert_not_called()
                    self.app.processEvents()
                cleanup.assert_called_once_with(False)
                self.assertIn(
                    "fixture worker details", dialog.call_args.args[0]
                )
            finally:
                runtime.restore()
        self.assertIs(threading.excepthook, previous)

    def test_qt_diagnostics_are_logged_until_hooks_restore(self) -> None:
        """
        Keep Qt warnings in the application log while the app runs.

        :return: None.
        :rtype: None
        """

        with patch("presentation.app.runtime.signal.signal"):
            runtime = RuntimeLifecycle(self.app, Mock())
            try:
                with self.assertLogs("qt", "WARNING") as logs:
                    qWarning("fixture qt warning")
                self.assertEqual(
                    logs.output, ["WARNING:qt:default: fixture qt warning"]
                )
            finally:
                runtime.restore()
        with (
            redirect_stderr(io.StringIO()),
            self.assertNoLogs("qt"),
        ):
            qWarning("fixture qt warning after restore")

    def test_qt_severity_and_category_formatting(self) -> None:
        """
        Preserve severity mapping and default-category formatting.

        :return: None.
        :rtype: None
        """

        context = QMessageLogContext()
        with self.assertLogs("qt", "DEBUG") as logs:
            for kind in (
                QtMsgType.QtDebugMsg,
                QtMsgType.QtInfoMsg,
                QtMsgType.QtWarningMsg,
                QtMsgType.QtCriticalMsg,
                QtMsgType.QtFatalMsg,
            ):
                log_qt_message(kind, context, "message")
            context.category = "fixture"
            log_qt_message(QtMsgType.QtWarningMsg, context, "message")
        self.assertEqual(
            logs.output,
            [
                "DEBUG:qt:default: message",
                "INFO:qt:default: message",
                "WARNING:qt:default: message",
                "ERROR:qt:default: message",
                "CRITICAL:qt:default: message",
                "WARNING:qt:fixture: message",
            ],
        )

    def test_recent_log_handler_filters_bounds_and_ignores_formatter(
        self,
    ) -> None:
        """
        Keep bounded, formatted messages without exception payloads.

        :return: None.
        :rtype: None
        """

        handler = RecentLog()
        handler.setFormatter(logging.Formatter("%(message)s %(exc_text)s"))
        try:
            handler.handle(
                logging.LogRecord(
                    "unrelated", logging.INFO, "", 0, "ignored", (), None
                )
            )
            for index in range(41):
                handler.handle(
                    logging.LogRecord(
                        "core.fixture",
                        logging.INFO,
                        "",
                        0,
                        "%s",
                        (f"{index} " + "x" * 300,),
                        None,
                    )
                )
            lines = handler.snapshot().splitlines()
            self.assertEqual(len(lines), 40)
            self.assertTrue(lines[0].startswith("INFO core.fixture: 1 "))
            self.assertEqual(len(lines[-1].split(": ", 1)[1]), 300)
            self.assertNotIn("None", lines[-1])
            try:
                raise ValueError("private exception")
            except ValueError:
                handler.handle(
                    logging.LogRecord(
                        "presentation.fixture",
                        logging.ERROR,
                        "",
                        0,
                        "safe message",
                        (),
                        sys.exc_info(),
                    )
                )
            self.assertTrue(
                handler.snapshot().endswith(
                    "ERROR presentation.fixture: safe message"
                )
            )
            self.assertNotIn("private exception", handler.snapshot())
        finally:
            handler.close()

    def test_diagnostics_exports_and_handler_failure_contract(self) -> None:
        """
        Preserve export identity and propagate message-format failures.

        :return: None.
        :rtype: None
        """

        self.assertIs(runtime_module.RecentLog, diagnostics.RecentLog)
        self.assertIs(
            runtime_module.log_qt_message, diagnostics.log_qt_message
        )
        self.assertIs(runtime_module.QT_LEVELS, diagnostics.QT_LEVELS)
        self.assertIs(runtime_module.QT_LOGGER, diagnostics.QT_LOGGER)
        handler = RecentLog()
        reference = weakref.ref(handler)
        record = logging.LogRecord(
            "core.fixture", logging.INFO, "", 0, "%d", ("not a number",), None
        )
        try:
            with self.assertRaises(TypeError):
                handler.handle(record)
            self.assertEqual(handler.snapshot(), "")
        finally:
            handler.close()
        del handler
        self.assertIsNone(reference())

    def test_hook_install_and_restore_order(self) -> None:
        """
        Keep log-handler ownership and previous Qt hook ordering.

        :return: None.
        :rtype: None
        """

        root = logging.getLogger()
        calls = Mock()
        with (
            patch("presentation.app.runtime.signal.signal"),
            patch.object(root, "addHandler", wraps=root.addHandler) as add,
            patch.object(
                root, "removeHandler", wraps=root.removeHandler
            ) as remove,
            patch(
                "presentation.app.runtime.qInstallMessageHandler",
                return_value=log_qt_message,
            ) as install,
        ):
            calls.attach_mock(add, "add")
            calls.attach_mock(remove, "remove")
            calls.attach_mock(install, "install")
            runtime = RuntimeLifecycle(self.app, Mock())
            runtime.restore()
            self.assertEqual(
                calls.mock_calls,
                [
                    unittest.mock.call.add(runtime.recent_log),
                    unittest.mock.call.install(log_qt_message),
                    unittest.mock.call.install(log_qt_message),
                    unittest.mock.call.remove(runtime.recent_log),
                ],
            )
            self.assertTrue(runtime.recent_log._closed)

    def test_real_qt_callback_failure_shows_report_then_exits(self) -> None:
        """
        Verify Qt exception hooks and the report lifetime.

        :return: None.
        :rtype: None
        """

        script = """
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from presentation.app.runtime import RuntimeLifecycle
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
runtime = RuntimeLifecycle(app, lambda save: print("cleaned", save))
def fail():
    raise ValueError("fixture callback details")
def inspect():
    assert runtime.report_dialog is not None
    text = runtime.report_dialog.report.toPlainText()
    assert "fixture callback details" in text
    runtime.report_dialog.reject()
QTimer.singleShot(0, fail)
QTimer.singleShot(100, inspect)
QTimer.singleShot(2000, lambda: app.exit(99))
try:
    raise SystemExit(app.exec())
finally:
    runtime.restore()
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", script],
            cwd=PROJECT_ROOT,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("cleaned False", result.stdout)
        self.assertNotIn("fixture callback details", result.stderr)

    def test_startup_failure_keeps_report_visible_until_dismissed(
        self,
    ) -> None:
        """
        Keep an early startup report visible until it is dismissed.

        :return: None.
        :rtype: None
        """

        with (
            patch("presentation.app.runtime.signal.signal"),
            patch("presentation.app.runtime.CrashReportDialog"),
            patch.object(self.app, "exit"),
        ):
            runtime = RuntimeLifecycle(self.app, Mock())
            try:
                with self.assertLogs("presentation.app.runtime", "CRITICAL"):
                    runtime.exception_hook(
                        ValueError, ValueError("startup fixture"), None
                    )
                assert runtime.report_dialog is not None
                with patch.object(
                    self.app, "exec", side_effect=runtime.report_finished
                ) as event_loop:
                    self.assertEqual(runtime.finish_startup_failure(), 1)
                event_loop.assert_called_once()
                self.assertTrue(runtime.report_closed)
            finally:
                runtime.restore()
                if runtime.report_dialog is not None:
                    runtime.report_dialog.deleteLater()

    def test_crash_reporter_failure_exits_without_recursion(self) -> None:
        """
        Exit explicitly when report construction fails.

        :return: None.
        :rtype: None
        """

        with (
            patch("presentation.app.runtime.signal.signal"),
            patch(
                "presentation.app.runtime.CrashReportDialog",
                side_effect=RuntimeError("private reporter payload"),
            ),
            patch.object(self.app, "exit") as exit_app,
        ):
            runtime = RuntimeLifecycle(self.app, Mock())
            try:
                with self.assertLogs(
                    "presentation.app.runtime", "CRITICAL"
                ) as logs:
                    runtime.exception_hook(ValueError, ValueError("x"), None)
                self.assertTrue(runtime.report_closed)
                exit_app.assert_called_once_with(1)
                self.assertNotIn(
                    "private reporter payload", "\n".join(logs.output)
                )
            finally:
                runtime.restore()

    def test_application_startup_exception_waits_for_report(self) -> None:
        """
        Keep the real startup boundary alive until the report closes.

        :return: None.
        :rtype: None
        """

        import argparse

        from presentation.app.application import run_application
        from presentation.views.crash_report import CrashReportDialog

        dialog = CrashReportDialog("inert startup report")
        previous = sys.excepthook
        try:
            with (
                patch("presentation.app.application.configure_logging"),
                patch("presentation.app.application.FileVaultCheck") as probe,
                patch(
                    "presentation.app.application.start_monitoring",
                    side_effect=RuntimeError("startup failure details"),
                ),
                patch(
                    "presentation.app.runtime.CrashReportDialog",
                    return_value=dialog,
                ) as report,
                patch.object(dialog, "show"),
                patch.object(dialog, "raise_"),
                patch.object(self.app, "exit"),
                patch.object(self.app, "exec", side_effect=dialog.reject),
                self.assertLogs("presentation.app.runtime", "CRITICAL"),
            ):
                self.assertEqual(
                    run_application(
                        self.app,
                        argparse.Namespace(log_level="INFO", dev=False),
                        PROJECT_ROOT,
                    ),
                    1,
                )
                self.assertIn(
                    "startup failure details", report.call_args.args[0]
                )
                probe.return_value.stop.assert_called()
            self.assertIs(sys.excepthook, previous)
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_cleanup_failure_still_requests_failure_exit(self) -> None:
        """
        Surface cleanup failure without leaving the event loop running.

        :return: None.
        :rtype: None
        """

        with (
            patch("presentation.app.runtime.signal.signal"),
            patch.object(self.app, "exit") as exit_app,
        ):
            runtime = RuntimeLifecycle(
                self.app, Mock(side_effect=RuntimeError("fixture"))
            )
            try:
                with self.assertLogs("presentation.app.runtime", "CRITICAL"):
                    runtime.shutdown(0, save_preferences=True)
                exit_app.assert_called_once_with(1)
            finally:
                runtime.restore()

    def test_filevault_warning_is_visible_and_does_not_pause(self) -> None:
        """
        Warn explicitly for disabled and unknown disk encryption.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            window.languages.set_language("en")
            with patch(
                "presentation.app.application.QMessageBox.warning"
            ) as warning:
                for state in ("disabled", "unknown"):
                    show_filevault_status(window, state)
                    self.assertFalse(window.filevault_notice.isHidden())
                    self.assertTrue(window.model.armed)
                    self.assertIn("FileVault", window.filevault_notice.text())
                    self.assertFalse(window.notification.isHidden())
                    self.assertEqual(window.notification_target, "filevault")
                warning.assert_not_called()
                show_filevault_status(window, "enabled")
                self.assertTrue(window.filevault_notice.isHidden())
                self.assertTrue(window.notification.isHidden())
        finally:
            window.close()
            window.deleteLater()

    def test_filevault_notice_opens_only_the_fixed_system_settings_url(
        self,
    ) -> None:
        """
        Open the trusted macOS destination only on an explicit click.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            window.languages.set_language("en")
            with patch(
                "presentation.window.QDesktopServices.openUrl",
                return_value=True,
            ) as open_settings:
                show_filevault_status(window, "disabled")
                open_settings.assert_not_called()
                self.assertEqual(
                    window.notification.text(), "Enable FileVault"
                )
                window.notification.click()
                open_settings.assert_called_once()
                self.assertEqual(
                    open_settings.call_args.args[0].toString(),
                    "x-apple.systempreferences:"
                    "com.apple.preference.security?FileVault",
                )
            self.assertTrue(window.model.armed)
            self.assertFalse(window.boxes["settings"].isVisible())
            with (
                patch(
                    "presentation.window.QDesktopServices.openUrl",
                    return_value=False,
                ),
                self.assertLogs("presentation.window", "ERROR"),
            ):
                window.notification.click()
            self.assertIn(
                "Could not open System Settings",
                window.notification.toolTip(),
            )
            self.assertEqual(window.notification_target, "filevault")
        finally:
            window.close()
            window.deleteLater()

    def test_filevault_warning_preserves_pending_update_notice(self) -> None:
        """
        Do not let optional updates overwrite a disk-encryption warning.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            window.languages.set_language("en")
            show_filevault_status(window, "disabled")
            window.set_notification("Update available", "updates")
            self.assertEqual(window.notification_target, "filevault")
            window.languages.set_language("de")
            self.assertEqual(
                window.notification.text(), "FileVault aktivieren"
            )
            show_filevault_status(window, "enabled")
            self.assertEqual(window.notification_target, "updates")
            self.assertEqual(window.notification.text(), "Update verfügbar")
            show_filevault_status(window, "unknown")
            self.assertIn("FileVault", window.notification.text())
            self.assertNotIn("aktivieren", window.notification.text())
            window.set_notification("")
            self.assertEqual(window.notification_target, "filevault")
            show_filevault_status(window, "enabled")
            self.assertTrue(window.notification.isHidden())
        finally:
            window.close()
            window.deleteLater()

    def test_window_cleanup_continues_after_one_resource_fails(self) -> None:
        """
        Release remaining resources even when one owned service fails.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            with (
                patch.object(
                    window.session.camera,
                    "stop",
                    side_effect=RuntimeError("fixture"),
                ),
                patch.object(window.session.mail, "stop") as mail_stop,
                patch.object(window.model, "close") as model_close,
                self.assertLogs("presentation.window", "CRITICAL"),
                self.assertRaises(ExceptionGroup),
            ):
                window.shutdown_resources(False)
            mail_stop.assert_called_once()
            model_close.assert_called_once()
        finally:
            window.model.close()
            window.close()
            window.deleteLater()

    def test_developer_filevault_preview_preserves_real_status(self) -> None:
        """
        Preview the real click destination without changing disk state.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False, developer_mode=True)
        try:
            window.languages.set_language("en")
            notice = window.developer_notice
            preview = notice.findData("FileVault disabled (preview)")
            self.assertGreaterEqual(preview, 0)
            with patch(
                "presentation.window.QDesktopServices.openUrl",
                return_value=True,
            ) as settings:
                notice.setCurrentIndex(preview)
                self.assertTrue(window.filevault_preview)
                self.assertEqual(window.filevault_state, "enabled")
                self.assertEqual(window.notification_target, "filevault")
                self.assertEqual(
                    window.notification.text(), "Enable FileVault"
                )
                settings.assert_not_called()
                show_filevault_status(window, "enabled")
                self.assertEqual(window.notification_target, "filevault")
                window.notification.click()
                settings.assert_called_once()
            notice.setCurrentIndex(0)
            self.assertFalse(window.filevault_preview)
            self.assertTrue(window.notification.isHidden())
            show_filevault_status(window, "disabled")
            notice.setCurrentIndex(preview)
            notice.setCurrentIndex(0)
            self.assertFalse(window.filevault_preview)
            self.assertEqual(window.filevault_state, "disabled")
            self.assertEqual(window.notification_target, "filevault")
        finally:
            window.close()
            window.deleteLater()

    def test_filevault_preview_is_only_available_in_developer_mode(
        self,
    ) -> None:
        """
        Do not offer the synthetic encryption warning in normal mode.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            self.assertEqual(
                window.developer_notice.findData(
                    "FileVault disabled (preview)"
                ),
                -1,
            )
            self.assertFalse(window.filevault_preview)
        finally:
            window.close()
            window.deleteLater()


if __name__ == "__main__":
    unittest.main()
