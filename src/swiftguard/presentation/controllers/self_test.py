#!/usr/bin/env python3

"""
controllers/self_test.py: Run an authenticated helper self-test.

Option-click Check in the helper settings. Every run requires native
authentication, never sends power commands and shreds only canary
files this controller creates in a private home directory.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from core.platform.authentication import AuthenticationService
from core.platform.helper_stress import (
    StressReport,
    create_workspace,
    remove_workspace,
)
from presentation.i18n import QT_TRANSLATE_NOOP, bind, translate

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow

LOGGER = logging.getLogger(__name__)
ROUNDS = 100
# Successful and cancelled results fade; failures stay until opened.
NOTICE_SECONDS = 300
WORKSPACE_PREFIX = ".swiftguard-self-test-"
# Fragments of StressReport.summary() translated by display().
SUMMARY_LABELS = (
    QT_TRANSLATE_NOOP("swiftGuard", "Rounds"),
    QT_TRANSLATE_NOOP("swiftGuard", "Started rounds"),
    QT_TRANSLATE_NOOP("swiftGuard", "Failures"),
    QT_TRANSLATE_NOOP("swiftGuard", "Shredding skipped"),
    QT_TRANSLATE_NOOP("swiftGuard", "Stop reason"),
    QT_TRANSLATE_NOOP("swiftGuard", "User request"),
    QT_TRANSLATE_NOOP("swiftGuard", "Incident started"),
    QT_TRANSLATE_NOOP("swiftGuard", "Helper not ready"),
    QT_TRANSLATE_NOOP("swiftGuard", "Protection state changed"),
    QT_TRANSLATE_NOOP("swiftGuard", "Failure limit reached"),
    QT_TRANSLATE_NOOP("swiftGuard", "response_readiness"),
)


class SelfTestController(QObject):
    """
    Gate, run and record helper self-tests outside incidents.
    """

    changed = Signal()

    def __init__(
        self,
        window: SwiftGuardWindow,
    ) -> None:
        """
        Prepare inert state; never prompt or connect on construction.

        :param window: Settings controls owner.
        :type window: SwiftGuardWindow
        :return: None.
        :rtype: None
        """

        super().__init__(window)
        self.window = window
        self.dialog: QMessageBox | None = None
        self.progress: StressReport | None = None
        self.workspace: Path | None = None
        self._serial = 0
        self._pending = False
        self._result = ""
        self._stop_reason = ""
        self._expiry = QTimer(self)
        self._expiry.setSingleShot(True)
        self._expiry.setInterval(NOTICE_SECONDS * 1000)
        self._expiry.timeout.connect(self._expire)
        self.authentication = AuthenticationService(self)
        self.authentication.completed.connect(self._authenticated)
        self.authentication.active_changed.connect(
            lambda active: window.authentication_state_changed(
                active, policy=True
            )
        )
        helper = window.session.helper
        helper.self_test_progress.connect(self._progress)
        helper.self_test_finished.connect(self._finished)
        helper.changed.connect(self._enforce)
        window.model.incidents.started.connect(
            lambda _: self.stop("Incident started")
        )
        window.model.changed.connect(self._enforce)

    @property
    def running(self) -> bool:
        """
        Include the cleanup interval after the worker was started.

        :return: Whether a self-test owns the helper check control.
        :rtype: bool
        """

        return self.workspace is not None

    def blocked(self) -> bool:
        """
        Refuse during incidents, maintenance and other challenges.

        :return: Whether a self-test may not start or continue.
        :rtype: bool
        """

        window = self.window
        model = window.model
        helper = window.session.helper
        return bool(
            not helper.enabled
            or helper.health.state != "ready"
            or window.maintenance.busy
            or model.alarm
            or model.incidents.response_committed
            or model.incidents.authentication_pending
            or model.outcome == "critical"
            or model.configuration_error
            or model._closed
        )

    def clicked(self) -> None:
        """
        Stop a run, start one with Option held, or probe the helper.

        :return: None.
        :rtype: None
        """

        if self.running:
            self.stop()
            return
        option = Qt.KeyboardModifier.AltModifier
        if QApplication.keyboardModifiers() & option:
            self.request()
            return
        self.window.session.helper.probe()

    def request(self) -> None:
        """
        Confirm before asking macOS for authentication.

        :return: None.
        :rtype: None
        """

        if self.running or self._pending or self.dialog is not None:
            return
        if self.blocked() or self.window.authentication_active:
            self.notice(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Self-test unavailable: helper not ready or incident "
                    "active.",
                )
            )
            return
        dialog = QMessageBox(self.window)
        dialog.setIcon(QMessageBox.Icon.Warning)
        bind(
            dialog,
            "windowTitle",
            QT_TRANSLATE_NOOP("swiftGuard", "Helper self-test"),
        )
        bind(
            dialog,
            "text",
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Run 100 rounds of connection, status and shredding checks "
                "against the installed helper? During concurrent checks, "
                "an additional action-style connection checks readiness "
                "without sending an action. swiftGuard creates and shreds "
                "only its own test files. Power actions are never sent. "
                "An alarm requests the test to stop. "
                "Authentication is required.",
            ),
        )
        dialog.setStandardButtons(
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel
        )
        dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
        dialog.finished.connect(self._confirmed)
        self.dialog = dialog
        dialog.open()

    def _confirmed(
        self,
        result: int,
    ) -> None:
        """
        Request a fresh native challenge after explicit consent.

        :param result: Dialog result code.
        :type result: int
        :return: None.
        :rtype: None
        """

        dialog, self.dialog = self.dialog, None
        if dialog is not None:
            dialog.deleteLater()
        if result != QMessageBox.StandardButton.Ok or self.blocked():
            return
        self._serial += 1
        self._pending = True
        self.authentication.request(
            self._serial,
            self.window.model._touch_id_allowed(),
            translate(
                "swiftGuard", "Authenticate to run the helper self-test."
            ),
        )

    def _authenticated(
        self,
        token: int,
        success: bool,
    ) -> None:
        """
        Revalidate state, then create canaries and start the worker.

        :param token: Native challenge identity.
        :type token: int
        :param success: Whether native authentication succeeded.
        :type success: bool
        :return: None.
        :rtype: None
        """

        if token != self._serial or not self._pending:
            return
        self._pending = False
        if not success or self.blocked():
            LOGGER.warning("Helper self-test denied or no longer applicable")
            return
        try:
            workspace = create_workspace(Path.home(), WORKSPACE_PREFIX)
        except OSError:
            LOGGER.error("Helper self-test workspace could not be created")
            self.notice(
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "The helper self-test could not start."
                )
            )
            return
        if not self.window.session.helper.start_self_test(ROUNDS, workspace):
            self._cleanup(workspace)
            self.notice(
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "The helper self-test could not start."
                )
            )
            return
        LOGGER.info("Helper self-test started")
        self._stop_reason = ""
        self.workspace = workspace
        self.progress = None
        self.changed.emit()

    def stop(
        self,
        reason: str = "User request",
    ) -> None:
        """
        Cancel pending authentication and the running worker.

        :param reason: Fixed, non-sensitive cancellation reason.
        :type reason: str
        :return: None.
        :rtype: None
        """

        if self._pending:
            self._pending = False
            self.authentication.cancel()
        if self.dialog is not None:
            self.dialog.reject()
        if self.running:
            if not self._stop_reason:
                self._stop_reason = reason
            self.window.session.helper.cancel_self_test()

    def _enforce(self) -> None:
        """
        Stop as soon as protection state no longer permits a test.

        :return: None.
        :rtype: None
        """

        if (self.running or self._pending) and self.blocked():
            self.stop(
                "Helper not ready"
                if self.window.session.helper.health.state != "ready"
                else "Protection state changed"
            )

    def _progress(
        self,
        report: StressReport,
    ) -> None:
        """
        Show the latest round count in the helper status line.

        :param report: Running snapshot.
        :type report: StressReport
        :return: None.
        :rtype: None
        """

        if self.running:
            self.progress = report
            self.changed.emit()

    def _finished(
        self,
        report: StressReport,
    ) -> None:
        """
        Remove canaries and record the sanitized result.

        :param report: Final report.
        :type report: StressReport
        :return: None.
        :rtype: None
        """

        workspace, self.workspace = self.workspace, None
        self.progress = None
        if workspace is not None:
            self._cleanup(workspace)
        result = (
            QT_TRANSLATE_NOOP("swiftGuard", "Passed")
            if report.passed
            else QT_TRANSLATE_NOOP("swiftGuard", "Cancelled")
            if report.cancelled and not report.failures
            else QT_TRANSLATE_NOOP("swiftGuard", "Failed")
        )
        LOGGER.info(
            f"Helper self-test finished: result={result} "
            f"rounds={report.completed}/{report.rounds} "
            f"failures={report.failure_categories() or 'none'}"
        )
        reason = report.stop_reason or self._stop_reason
        self._stop_reason = ""
        summary = report.summary()
        if report.cancelled and reason:
            summary += f" · Stop reason: {reason}"
        self.window.model.add_event(
            QT_TRANSLATE_NOOP("swiftGuard", "Helper self-test"),
            summary,
            result=result,
            alert=bool(report.failures),
        )
        self._result = (
            QT_TRANSLATE_NOOP("swiftGuard", "Helper self-test passed.")
            if report.passed
            else QT_TRANSLATE_NOOP(
                "swiftGuard", "Helper self-test stopped early."
            )
            if report.cancelled and not report.failures
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Helper self-test failed. Details are in the event log.",
            )
        )
        self.window.set_notification(self._result, "events", dismissible=True)
        if report.failures:
            self._expiry.stop()
        else:
            self._expiry.start()
        self.changed.emit()

    def _expire(self) -> None:
        """
        Hide a non-failure result notice that nothing has replaced.

        :return: None.
        :rtype: None
        """

        if (
            self.window.notification_text == self._result
            and self.window.notification_context == "events"
        ):
            self.window.set_notification("")

    def _cleanup(
        self,
        workspace: Path,
    ) -> None:
        """
        Remove the canary directory and log helper leftovers.

        :param workspace: App-created canary directory.
        :type workspace: pathlib.Path
        :return: None.
        :rtype: None
        """

        try:
            leftovers = remove_workspace(workspace)
        except OSError:
            LOGGER.error("Helper self-test workspace could not be removed")
            return
        if leftovers:
            LOGGER.warning(f"Helper self-test leftovers removed: {leftovers}")

    def notice(
        self,
        message: str,
    ) -> None:
        """
        Explain a refused start next to the helper settings.

        :param message: Static translatable message.
        :type message: str
        :return: None.
        :rtype: None
        """

        self.window.set_notification(message)
