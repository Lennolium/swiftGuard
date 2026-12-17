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
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

# Imports.
import logging
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QRect,
    QSize,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QIcon,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QLabel,
    QTextBrowser,
)

from core.config import APPLICATION_VERSION
from core.platform.updates import Release, UpdateService
from core.storage.preference_writer import PreferenceWriter
from presentation.components.controls import CheckOption
from presentation.components.widgets import (
    action,
    caption,
    clamp_rect,
    horizontal,
    vertical,
)
from presentation.i18n import QT_TRANSLATE_NOOP, bind
from presentation.styling.styles import style, stylesheet
from presentation.styling.themes import THEMES
from resources import PREFIX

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


class ReleaseNotesDocument(QTextDocument):
    """
    Deny all resource loading from untrusted release notes.
    """

    def loadResource(
        self,
        resource_type: int,
        name: QUrl | str,
    ) -> object:
        """
        Prevent release notes from loading external or local resources.

        :param resource_type: Qt resource category.
        :type resource_type: int
        :param name: Requested resource URL.
        :type name: QUrl | str
        :return: None for every resource.
        :rtype: object
        """

        return None


class UpdateController(QObject):
    """
    Keep release checks separate from protection and helper operations.
    """

    def __init__(
        self,
        window: SwiftGuardWindow,
        preferences: PreferenceWriter,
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
        window.check_updates.installEventFilter(self)

    def eventFilter(
        self,
        watched: QObject,
        event: QEvent,
    ) -> bool:
        """
        Keep the notice checkbox enabled state synchronized.

        :param watched: Object receiving the event.
        :type watched: QObject
        :param event: Qt event to inspect.
        :type event: QEvent
        :return: Whether the base event filter handled the event.
        :rtype: bool
        """

        if (
            watched is self.window.check_updates
            and event.type() == QEvent.Type.EnabledChange
            and self.dialog is not None
        ):
            option = self.dialog.findChild(CheckOption, "automaticUpdates")
            if option is not None:
                option.setEnabled(self.window.check_updates.isEnabled())
        return super().eventFilter(watched, event)

    def start(self) -> None:
        """
        Enable scheduling only after successful application startup.

        :return: None.
        :rtype: None
        """

        self.running = True
        self.automatic_changed(self.window.check_updates.isChecked())

    def automatic_changed(
        self,
        enabled: bool,
    ) -> None:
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

    def check(
        self,
        *,
        manual: bool,
    ) -> None:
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

    def checking(
        self,
        active: bool,
    ) -> None:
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

    def completed(
        self,
        release: Release | None,
    ) -> None:
        """
        Show release metadata in a nonmodal window.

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
        header = horizontal()
        title = caption(
            QT_TRANSLATE_NOOP("swiftGuard", "Update available"), 19, True
        )
        title.setObjectName("updateTitle")
        header.addWidget(title, 1)
        icon = QLabel()
        icon.setObjectName("updateAppIcon")
        icon.setFixedSize(28, 28)
        icon.setPixmap(
            QIcon(f"{PREFIX}/assets/branding/app-icon.svg").pixmap(
                QSize(28, 28), dialog.devicePixelRatioF()
            )
        )
        header.addWidget(icon, 0, Qt.AlignmentFlag.AlignVCenter)
        body.addLayout(header)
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
        notes = QTextBrowser()
        notes.setObjectName("releaseNotes")
        notes.setOpenLinks(False)
        notes.setOpenExternalLinks(False)
        document = ReleaseNotesDocument(notes)
        notes.setDocument(document)
        document.setMarkdown(
            release.notes,
            QTextDocument.MarkdownFeature.MarkdownDialectGitHub
            | QTextDocument.MarkdownFeature.MarkdownNoHTML,
        )
        link_format = QTextCharFormat()
        link_format.setForeground(QColor(theme.accent))
        links: list[tuple[int, int]] = []
        block = document.begin()
        while block.isValid():
            fragments = block.begin()
            while not fragments.atEnd():
                fragment = fragments.fragment()
                if fragment.isValid() and fragment.charFormat().isAnchor():
                    links.append((fragment.position(), fragment.length()))
                fragments += 1
            block = block.next()
        for position, length in links:
            cursor = QTextCursor(document)
            cursor.setPosition(position)
            cursor.setPosition(
                position + length, QTextCursor.MoveMode.KeepAnchor
            )
            cursor.mergeCharFormat(link_format)
        notes.moveCursor(QTextCursor.MoveOperation.Start)
        notes.anchorClicked.connect(self.open_notes_link)
        notes.setFixedHeight(170)
        body.addWidget(notes)
        link_error = caption("", 11, muted=True)
        link_error.setObjectName("linkError")
        link_error.hide()
        body.addWidget(link_error)
        automatic = CheckOption(
            QT_TRANSLATE_NOOP("swiftGuard", "Check for updates automatically"),
            self.window,
        )
        automatic.setObjectName("automaticUpdates")
        automatic.setChecked(self.window.check_updates.isChecked())
        automatic.setEnabled(self.window.check_updates.isEnabled())
        automatic.toggled.connect(self.window.check_updates.setChecked)
        self.window.check_updates.toggled.connect(automatic.setChecked)
        body.addWidget(automatic)
        buttons = horizontal()
        later = action(QT_TRANSLATE_NOOP("swiftGuard", "Later"), dialog.accept)
        later.setObjectName("updateLater")
        buttons.addWidget(later)
        download = action(
            QT_TRANSLATE_NOOP("swiftGuard", "Download"), self.open_release
        )
        download.setObjectName("updateDownload")
        buttons.addWidget(download)
        body.addLayout(buttons)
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
        self.position_notice(dialog)
        self.window.update_notification_style()

    def position_notice(
        self,
        dialog: QDialog,
        attempts: int = 0,
    ) -> None:
        """
        Anchor the notice to the tray while the main window is hidden.

        :param dialog: Update notice to position.
        :type dialog: QDialog
        :param attempts: Number of geometry retries already attempted.
        :type attempts: int
        :return: None.
        :rtype: None
        """

        if not dialog.isVisible():
            return
        tray = self.window.tray
        target = tray.geometry() if tray is not None else QRect()
        if not target.isEmpty():
            screen = QApplication.screenAt(target.center()) or dialog.screen()
            if screen is None:
                LOGGER.warning("Cannot position update notice: no screen")
                return
            area = screen.availableGeometry()
            position = QPoint(
                target.center().x() - dialog.width() // 2, area.top() + 2
            )
            dialog.move(
                clamp_rect(QRect(position, dialog.size()), area).topLeft()
            )
        elif tray is not None and attempts < 12:
            QTimer.singleShot(
                80, dialog, lambda: self.position_notice(dialog, attempts + 1)
            )
        elif tray is not None:
            LOGGER.warning(
                "Cannot position update notice: tray geometry unavailable"
            )

    def open_notes_link(
        self,
        url: QUrl,
    ) -> None:
        """
        Open only HTTPS links, never local or executable URLs.

        :param url: Release notes link selected by the user.
        :type url: QUrl
        :return: None.
        :rtype: None
        """

        if (
            not url.isValid()
            or url.isRelative()
            or url.scheme().lower() != "https"
            or not url.host()
            or url.userInfo()
            or url.port() not in (-1, 443)
        ):
            LOGGER.warning("Blocked unsafe release notes link")
            self.show_link_error(
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "Only HTTPS links can be opened."
                )
            )
            return
        if not QDesktopServices.openUrl(url):
            LOGGER.warning("Could not open release notes link")
            self.show_link_error(
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "The link could not be opened."
                )
            )

    def show_link_error(
        self,
        message: str,
    ) -> None:
        """
        Show link failures in the notice as well as the application log.

        :param message: Translatable error message.
        :type message: str
        :return: None.
        :rtype: None
        """

        if self.dialog is not None:
            label = self.dialog.findChild(QLabel, "linkError")
            if label is not None:
                bind(label, "text", message)
                label.show()

    def failed(
        self,
        reason: str,
    ) -> None:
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
            self.show_link_error(
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "The release page could not be opened."
                )
            )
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
