#!/usr/bin/env python3

"""
controllers/maintenance.py: Confirm administrator-approved upkeep.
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
import os
import re
import stat
import sys
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QProcess, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox

from core.config import application_log_directory
from core.platform import _production_identity
from core.platform.autostart import _retire
from presentation.components.controls import CheckOption
from presentation.i18n import QT_TRANSLATE_NOOP, bind

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow

LOGGER = logging.getLogger(__name__)
APP = Path(
    "/Library/Application Support/dev.lennolium.swiftguard/swiftGuard.app"
)
TOOL = APP / "Contents/Resources/swiftguard-maintenance"
STARTUP_GRACE_MS = 10_000


class MaintenanceOperation(Enum):
    """
    Identify an explicitly confirmed native maintenance action.
    """

    START = "--start"
    STOP = "--stop"
    UNINSTALL = "--uninstall"


def available() -> bool:
    """
    Exclude source, fixtures and uninstalled release bundles.

    :return: Whether this is the installed production executable.
    :rtype: bool
    """

    if sys.platform != "darwin" or not _production_identity.PRODUCTION:
        return False
    try:
        metadata = TOOL.lstat()
    except OSError:
        return False
    return (
        stat.S_ISREG(metadata.st_mode)
        and metadata.st_uid == 0
        and metadata.st_mode & 0o022 == 0
        and os.access(TOOL, os.X_OK)
    )


class MaintenanceController(QObject):
    """
    Keep confirmation and process work outside protection.
    """

    changed = Signal()

    def __init__(
        self,
        window: SwiftGuardWindow,
    ) -> None:
        """
        Prepare inert controls; never prompt or execute on construction.

        :param window: Settings/About controls owner.
        :type window: SwiftGuardWindow
        :return: None.
        :rtype: None
        """

        super().__init__(window)
        self.window = window
        self.dialog: QMessageBox | None = None
        self.busy = False
        self.running: bool | None = None
        self.connection_failed = False
        self.pid = 0
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.poll)
        self.status_process = QProcess(self)
        self.status_process.finished.connect(self.receive_running)
        self.status_process.errorOccurred.connect(self.running_error)
        self.status_deadline = QTimer(self)
        self.status_deadline.setSingleShot(True)
        self.status_deadline.setInterval(3000)
        self.status_deadline.timeout.connect(self.running_timeout)
        window.session.helper.changed.connect(self.check_running)
        self.startup_grace = QTimer(self)
        self.startup_grace.setSingleShot(True)
        self.startup_grace.setInterval(STARTUP_GRACE_MS)
        self.startup_grace.timeout.connect(self.finish_startup)
        self.startup_retry = QTimer(self)
        self.startup_retry.setInterval(2000)
        self.startup_retry.timeout.connect(
            lambda: window.session.helper.probe(background=True)
        )
        if window.session.helper.enabled:
            self.startup_grace.start()
            self.startup_retry.start()

    def finish_startup(self) -> None:
        """
        End the initial grace period without delaying later failures.

        :return: None.
        :rtype: None
        """

        self.startup_grace.stop()
        self.startup_retry.stop()
        self.changed.emit()

    @property
    def helper_unavailable(self) -> bool:
        """
        Keep failure visible until a successful health probe.

        :return: Whether helper actions are unconfirmed.
        :rtype: bool
        """

        helper = self.window.session.helper
        return (
            helper.enabled
            and not self.startup_grace.isActive()
            and (
                helper.health.state == "unavailable" or self.connection_failed
            )
        )

    def check_running(self) -> None:
        """
        Read launchd asynchronously; unreachable does not mean stopped.

        :return: None.
        :rtype: None
        """

        state = self.window.session.helper.health.state
        if state == "unavailable":
            self.connection_failed = True
        if state == "ready":
            self.connection_failed = False
            self.running = True
            self.startup_grace.stop()
            self.startup_retry.stop()
            self.changed.emit()
            return
        if (
            not available()
            or self.busy
            or self.status_process.state() != QProcess.ProcessState.NotRunning
        ):
            return
        self.status_deadline.start()
        self.status_process.start(
            "/bin/launchctl",
            ["print", "system/dev.lennolium.swiftguardhelper"],
        )

    def receive_running(
        self,
        code: int,
        status: QProcess.ExitStatus,
    ) -> None:
        """
        Distinguish a running process, a stopped job and unknown status.

        :param code: launchctl exit status; 113 means service not found.
        :type code: int
        :param status: Qt process termination classification.
        :type status: QProcess.ExitStatus
        :return: None.
        :rtype: None
        """

        self.status_deadline.stop()
        output = self.status_process.readAllStandardOutput().data()
        self.status_process.readAllStandardError()
        self.running = None
        if status == QProcess.ExitStatus.NormalExit:
            if code == 0 and len(output) <= 65536:
                self.running = (
                    re.search(
                        rb"^\s*pid = [1-9][0-9]*\s*$", output, re.MULTILINE
                    )
                    is not None
                )
            elif code == 113:
                self.running = False
        if self.running is None:
            LOGGER.warning("Cannot determine helper process state")
        self.changed.emit()

    def running_error(
        self,
        error: QProcess.ProcessError,
    ) -> None:
        """
        Keep recovery controls usable when process state is unknown.

        :param error: Qt process error category.
        :type error: QProcess.ProcessError
        :return: None.
        :rtype: None
        """

        if error == QProcess.ProcessError.FailedToStart:
            self.status_deadline.stop()
            self.running = None
            LOGGER.warning("Cannot start read-only helper state check")
            self.changed.emit()

    def running_timeout(self) -> None:
        """
        Bound the read-only subprocess without blocking the GUI thread.

        :return: None.
        :rtype: None
        """

        LOGGER.warning("Read-only helper state check timed out")
        self.running = None
        self.status_process.kill()
        self.changed.emit()

    def stop(self) -> None:
        """
        Retire the query; native upkeep stays independent.

        :return: None.
        :rtype: None
        """

        self.timer.stop()
        self.startup_grace.stop()
        self.startup_retry.stop()
        self.status_deadline.stop()
        _retire(self.status_process)

    def open_logs(self) -> None:
        """
        Open the actual log directory, never Apple's Console app.

        :return: None.
        :rtype: None
        """

        path = application_log_directory()
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            LOGGER.error(
                f"Cannot open log directory: category={type(error).__name__}"
            )
            self.notice(
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "Could not open the log folder."
                )
            )
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            LOGGER.error("Finder could not open the log directory")
            self.notice(
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "Could not open the log folder."
                )
            )

    def confirm(
        self,
        operation: MaintenanceOperation,
    ) -> None:
        """
        Ask explicitly before native administrator authorization.

        :param operation: Explicit native maintenance action.
        :type operation: MaintenanceOperation
        :return: None.
        :rtype: None
        """

        if not isinstance(operation, MaintenanceOperation):
            raise TypeError("Invalid maintenance operation")
        if self.busy or self.dialog is not None:
            return
        if not available():
            self.notice(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Maintenance is available only in the installed app. "
                    "Install a current PKG first.",
                )
            )
            return
        dialog = QMessageBox(self.window)
        dialog.setIcon(QMessageBox.Icon.Warning)
        title = (
            QT_TRANSLATE_NOOP("swiftGuard", "Uninstall swiftGuard")
            if operation is MaintenanceOperation.UNINSTALL
            else QT_TRANSLATE_NOOP("swiftGuard", "Stop helper")
            if operation is MaintenanceOperation.STOP
            else QT_TRANSLATE_NOOP("swiftGuard", "Start helper")
        )
        bind(dialog, "windowTitle", title)
        message = (
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Uninstall swiftGuard and its privileged helper? "
                "The app will close and protection will stop. "
                "Administrator approval is required.",
            )
            if operation is MaintenanceOperation.UNINSTALL
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Stop the helper? Protection responses requiring the helper "
                "will be unavailable until it starts again. The helper "
                "normally starts again when the Mac restarts. "
                "Administrator approval is required.",
            )
            if operation is MaintenanceOperation.STOP
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Start the helper? Administrator approval is required.",
            )
        )
        bind(dialog, "text", message)
        dialog.setStandardButtons(
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel
        )
        dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
        checkbox: CheckOption | None = None
        if operation is MaintenanceOperation.UNINSTALL:
            checkbox = CheckOption(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Also delete my settings, history, logs "
                    "and Keychain items",
                ),
                self.window,
            )
            checkbox.setChecked(False)
            dialog.setCheckBox(checkbox)
        self.dialog = dialog

        def accepted(result: int) -> None:
            """
            Release the prompt and dispatch only explicit confirmation.

            :param result: Nonblocking dialog result.
            :type result: int
            :return: None.
            :rtype: None
            """

            remove_data = checkbox is not None and checkbox.isChecked()
            self.dialog = None
            dialog.deleteLater()
            if result == QMessageBox.StandardButton.Ok:
                self.start(operation, remove_data)

        dialog.finished.connect(accepted)
        dialog.open()

    def start(
        self,
        operation: MaintenanceOperation,
        remove_data: bool,
    ) -> None:
        """
        Launch only a fixed installed tool with enumerated operations.

        :param operation: Explicit native maintenance action.
        :type operation: MaintenanceOperation
        :param remove_data: Whether to clean this user's app data too.
        :type remove_data: bool
        :return: None.
        :rtype: None
        """

        if not isinstance(operation, MaintenanceOperation):
            raise TypeError("Invalid maintenance operation")
        if self.busy:
            return
        if not available():
            self.notice(
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "Maintenance could not be started."
                )
            )
            return
        arguments = [operation.value]
        if operation is MaintenanceOperation.UNINSTALL and remove_data:
            arguments.append("--remove-data")
        # Authorization and error reporting must survive app shutdown.
        started, pid = QProcess.startDetached(str(TOOL), arguments)
        if not started:
            LOGGER.error("Cannot start native maintenance")
            self.notice(
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "Maintenance could not be started."
                )
            )
            return
        self.pid = pid
        self.busy = True
        self.changed.emit()
        self.timer.start()

    def poll(self) -> None:
        """
        Recheck real health after the independent native tool exits.

        The native tool reports cancellation/failure itself. Exit alone
        never claims successful maintenance or action authorization.

        :return: None.
        :rtype: None
        """

        if not self.busy:
            return
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            pass
        except OSError as error:
            LOGGER.error(
                "Cannot track native maintenance: "
                f"category={type(error).__name__}"
            )
            self.notice(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Maintenance status is unknown. "
                    "Check the helper connection.",
                )
            )
        else:
            return
        self.timer.stop()
        self.pid = 0
        self.busy = False
        self.running = None
        self.changed.emit()
        self.window.session.helper.probe()
        self.check_running()

    def notice(
        self,
        message: str,
    ) -> None:
        """
        Use the app's translated, visible notification channel.

        :param message: Static translatable message.
        :type message: str
        :return: None.
        :rtype: None
        """

        self.window.set_notification(message, "about")
