#!/usr/bin/env python3

"""
controllers/updates.py: Present and schedule optional
release checks.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.36"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
import logging
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QFrame, QLabel, QPlainTextEdit

from core.config import APPLICATION_VERSION
from core.platform.updates import Release, UpdateService
from core.storage.preference_writer import PreferenceWriter
from presentation.components.widgets import action, caption, vertical
from presentation.i18n import QT_TRANSLATE_NOOP, bind
from presentation.styling.styles import style, stylesheet
from presentation.styling.themes import THEMES

if TYPE_CHECKING:
    from presentation.window import SwiftGuardWindow

WEEK = 7 * 24 * 60 * 60
LOGGER = logging.getLogger(__name__)
FAILURES = {
    "network": QT_TRANSLATE_NOOP(
        "swiftGuard", "Update check failed: no connection to GitHub."
    ),
    "timeout": QT_TRANSLATE_NOOP(
        "swiftGuard", "Update check timed out. Try again later."
    ),
    "rate_limit": QT_TRANSLATE_NOOP(
        "swiftGuard", "GitHub rate limit reached. Try again later."
    ),
    "tls": QT_TRANSLATE_NOOP(
        "swiftGuard", "Secure connection to GitHub could not be verified."
    ),
    "no_release": QT_TRANSLATE_NOOP(
        "swiftGuard", "No stable release is published on GitHub."
    ),
    "api": QT_TRANSLATE_NOOP(
        "swiftGuard", "GitHub could not complete the update check."
    ),
    "invalid": QT_TRANSLATE_NOOP(
        "swiftGuard", "GitHub returned invalid release information."
    ),
}


class UpdateController(QObject):
    """
    Keep release checks separate from protection and helper operations.
    """

    def __init__(
        self, window: SwiftGuardWindow, preferences: PreferenceWriter
    ) -> None:
        """
        Wire controls without starting network activity.

        :param window: Controller owning settings and service lifetime.
        :type window: SwiftGuardWindow
        :param preferences: Shared pending and verified settings writer.
        :type preferences: PreferenceWriter
        :return: None.
        :rtype: None
        """

        super().__init__(window)
        self.window = window
        self.preferences = preferences
        self.service = UpdateService(self)
        self.service.finished.connect(self.completed)
        self.service.failed.connect(self.failed)
        self.service.checking.connect(self.checking)
        self.timer = QTimer(self)
        self.timer.setInterval(60 * 60 * 1000)
        self.timer.timeout.connect(self.background_check)
        self.initial = QTimer(self)
        self.initial.setSingleShot(True)
        self.initial.setInterval(1000)
        self.initial.timeout.connect(lambda: self.check(manual=False))
        self.running = False
        self.busy = False
        self.release: Release | None = None
        self.dialog: QDialog | None = None
        self.notified_versions: set[str] = set()
        window.check_updates.toggled.connect(self.automatic_changed)

    def start(self) -> None:
        """
        Enable scheduling only after successful application startup.

        :return: None.
        :rtype: None
        """

        self.running = True
        self.automatic_changed(self.window.check_updates.isChecked())

    def automatic_changed(self, enabled: bool) -> None:
        """
        Stop future background requests when automatic checks are off.

        :param enabled: Whether the user allows automatic requests.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        self.timer.stop()
        self.initial.stop()
        if self.running and enabled:
            self.timer.start()
            self.initial.start()

    def background_check(self) -> None:
        """
        Enforce a persisted weekly attempt interval across restarts.

        :return: None.
        :rtype: None
        """

        if not self.running or not self.window.check_updates.isChecked():
            return
        last = self.preferences.preferences.last_update_check
        now = int(time.time())
        if last == 0 or now < last or now - last >= WEEK:
            self.check(manual=False)

    def check(self, *, manual: bool) -> None:
        """
        Record an attempt before submitting a network request.

        :param manual: Explicit requests bypass the weekly interval.
        :type manual: bool
        :return: None.
        :rtype: None
        """

        if self.busy or self.window.model.configuration_error:
            return
        self.preferences.edit(last_update_check=int(time.time()))
        if not self.preferences.flush():
            return
        LOGGER.info(f"GitHub release check requested: manual={manual}")
        self.service.check()

    def checking(self, active: bool) -> None:
        """
        Reflect network activity without changing protection controls.

        :param active: Whether a request is currently pending.
        :type active: bool
        :return: None.
        :rtype: None
        """

        self.busy = active
        self.window.update_button.setEnabled(
            not active and not self.window.model.configuration_error
        )
        if active:
            bind(
                self.window.update_status,
                "text",
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "Checking GitHub for updates…"
                ),
            )

    def completed(self, release: Release | None) -> None:
        """
        Show release metadata as plain text in a nonmodal window.

        :param release: A newer release, or no newer stable release.
        :type release: Release or None
        :return: None.
        :rtype: None
        """

        self.release = release
        self.window.release_button.setVisible(release is not None)
        if release is None:
            if self.window.notification_context == "updates":
                self.window.set_notification("")
            if self.dialog is not None:
                self.dialog.close()
            bind(
                self.window.update_status,
                "text",
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "No newer stable version is available."
                ),
            )
            return
        bind(
            self.window.update_status,
            "text",
            QT_TRANSLATE_NOOP(
                "swiftGuard", "A newer version is available on GitHub."
            ),
        )
        self.window.set_notification(
            QT_TRANSLATE_NOOP("swiftGuard", "Update available"), "updates"
        )
        if release.version not in self.notified_versions:
            self.notified_versions.add(release.version)
            self.show_notice()

    def show_notice(self) -> None:
        """
        Reopen the available release notice without another request.

        :return: None.
        :rtype: None
        """

        release = self.release
        if release is None:
            return
        if self.dialog is not None and self.dialog.isVisible():
            self.dialog.raise_()
            self.dialog.activateWindow()
            return
        if self.dialog is not None:
            self.dialog.close()
            self.dialog.deleteLater()
        dialog = QDialog(
            self.window,
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint,
        )
        self.dialog = dialog
        dialog.finished.connect(
            lambda _: self.window.update_notification_style()
        )
        dialog.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        dialog.setFixedWidth(460)
        bind(
            dialog,
            "windowTitle",
            QT_TRANSLATE_NOOP("swiftGuard", "Update available"),
        )
        theme = THEMES[self.window.theme]
        dialog.setStyleSheet(stylesheet(theme, self.window.theme))
        surface = QFrame()
        surface.setObjectName("updateSurface")
        surface.setStyleSheet(
            f"QFrame#updateSurface {{background:{theme.background};"
            f"border:1px solid {theme.line};border-radius:18px;}}"
        )
        vertical(dialog, 0).addWidget(surface)
        body = vertical(surface, 24, 14)
        body.addWidget(
            caption(
                QT_TRANSLATE_NOOP("swiftGuard", "Update available"), 19, True
            )
        )
        body.addWidget(
            caption(f"{APPLICATION_VERSION} → {release.version}", 15, True)
        )
        body.addWidget(
            caption(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Review release notes and download on GitHub. "
                    "swiftGuard does not install updates automatically.",
                ),
                12,
                muted=True,
            )
        )
        notes = QPlainTextEdit()
        notes.setReadOnly(True)
        notes.setPlainText(release.notes)
        notes.setFixedHeight(170)
        body.addWidget(notes)
        body.addWidget(
            action(
                QT_TRANSLATE_NOOP("swiftGuard", "Open GitHub release"),
                self.open_release,
            )
        )
        body.addWidget(
            action(QT_TRANSLATE_NOOP("swiftGuard", "Later"), dialog.accept)
        )
        for label in dialog.findChildren(QLabel):
            label.setStyleSheet(
                style(
                    "label",
                    color=theme.muted
                    if label.property("muted")
                    else theme.ink,
                    size=label.property("pointSize") or 13,
                    weight=600 if label.property("boldText") else 400,
                )
            )
        dialog.show()
        self.window.update_notification_style()

    def failed(self, reason: str) -> None:
        """
        Surface network failures without disrupting monitoring.

        :param reason: Sanitized backend error category.
        :type reason: str
        :return: None.
        :rtype: None
        """

        bind(
            self.window.update_status,
            "text",
            FAILURES.get(reason, FAILURES["api"]),
        )

    def open_release(self) -> None:
        """
        Open only the backend's fixed-repository release URL on request.

        :return: None.
        :rtype: None
        """

        if self.release is not None and not QDesktopServices.openUrl(
            QUrl(self.release.url)
        ):
            LOGGER.warning("Could not open GitHub release in browser")
            bind(
                self.window.update_status,
                "text",
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "The release page could not be opened."
                ),
            )

    def stop(self) -> None:
        """
        Cancel owned network activity and hide an outstanding notice.

        :return: None.
        :rtype: None
        """

        self.running = False
        self.timer.stop()
        self.initial.stop()
        self.service.stop()
        if self.dialog is not None:
            self.dialog.close()
