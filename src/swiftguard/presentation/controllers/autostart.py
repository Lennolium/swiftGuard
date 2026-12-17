#!/usr/bin/env python3

"""
controllers/autostart.py: Reflect the macOS login item's
actual state.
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
import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QSignalBlocker

from core.platform.autostart import AutostartService
from presentation.i18n import QT_TRANSLATE_NOOP, bind

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow

LOGGER = logging.getLogger(__name__)


class AutostartController(QObject):
    """
    Reflect login state without using encrypted preferences.
    """

    def stop(self) -> None:
        """
        Retire pending login-item work owned by this controller.

        :return: None.
        :rtype: None
        """

        self.service.stop()

    def __init__(
        self,
        window: SwiftGuardWindow,
    ) -> None:
        """
        Read login state without registering or launching anything.

        :param window: Window providing the checkbox and result label.
        :type window: SwiftGuardWindow
        :return: None.
        :rtype: None
        """

        super().__init__(window)
        self.window = window
        self.service = AutostartService(parent=window)
        self.service.changed.connect(self.changed)
        self.service.failed.connect(self.failed)
        self.current = False
        self.pending = False
        window.autostart.toggled.connect(self.toggle)
        if not self.service.available:
            window.autostart.setEnabled(False)
            bind(
                window.autostart_status,
                "text",
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "Login startup is available on macOS only."
                ),
            )
            return
        try:
            enabled = self.service.enabled()
            self.changed(enabled)
            if enabled and self.service.needs_migration():
                self.toggle(True)
        except (OSError, ValueError):
            window.autostart.setEnabled(False)
            self.failed("unsafe")

    def toggle(
        self,
        enabled: bool,
    ) -> None:
        """
        Disable editing while an asynchronous registration is pending.

        :param enabled: Requested login state.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        if self.pending:
            return
        self.pending = True
        self.window.autostart.setEnabled(False)
        bind(
            self.window.autostart_status,
            "text",
            QT_TRANSLATE_NOOP("swiftGuard", "Updating login startup…"),
        )
        self.service.set_enabled(enabled)

    def changed(
        self,
        enabled: bool,
    ) -> None:
        """
        Publish confirmed state only after the backend has succeeded.

        :param enabled: Confirmed registered state.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        self.current = enabled
        self.pending = False
        with QSignalBlocker(self.window.autostart):
            self.window.autostart.setChecked(enabled)
        self.window.autostart.setEnabled(
            self.service.available
            and not self.window.model.configuration_error
        )
        bind(
            self.window.autostart_status,
            "text",
            (
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Starts after macOS login, not before login or "
                    "FileVault unlock.",
                )
                if enabled
                else QT_TRANSLATE_NOOP(
                    "swiftGuard", "Login startup is disabled."
                )
            ),
        )

    def failed(
        self,
        reason: str,
    ) -> None:
        """
        Restore confirmed state and show actionable failure text.

        :param reason: Sanitized backend error category.
        :type reason: str
        :return: None.
        :rtype: None
        """

        self.pending = False
        with QSignalBlocker(self.window.autostart):
            self.window.autostart.setChecked(self.current)
        self.window.autostart.setEnabled(
            self.service.available
            and reason != "unsafe"
            and not self.window.model.configuration_error
        )
        LOGGER.warning(f"Login startup could not be updated: reason={reason}")
        bind(
            self.window.autostart_status,
            "text",
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Login startup could not be read or changed. "
                "Check the log and "
                "macOS System Settings > General > Login Items. "
                "No administrator privileges are required.",
            ),
        )
