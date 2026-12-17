#!/usr/bin/env python3

"""
views/integrity_alert.py: Themed configuration warning.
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
from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool, Slot
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QLabel,
    QScrollArea,
    QWidget,
)

from core.config import (
    application_data_directory,
    application_log_directory,
    configuration_path,
)
from core.platform.audio import SoundPlayer
from core.platform.integrity_response import IntegritySleepTask
from presentation.components.widgets import action, caption, vertical
from presentation.i18n import QT_TRANSLATE_NOOP, bind
from presentation.styling.styles import style, stylesheet
from presentation.styling.themes import THEMES

FAILURE_DETAILS = {
    "history": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "The event database could not be opened, read or updated reliably. "
        "This does not establish that the configuration was changed.",
    ),
    "hash": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "The BLAKE2 checksum of the encrypted file differs from the "
        "last verified reference. At startup this reference comes from "
        "Keychain; during monitoring it is the authenticated in-memory "
        "reference. The current file no longer matches the reference; "
        "the cause is unknown.",
    ),
    "missing": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "The expected configuration file is missing. A previously verified "
        "file or existing Keychain entries require it to be present.",
    ),
    "unexpected": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "A configuration file appeared outside an authorized settings save. "
        "It was not adopted as trusted configuration.",
    ),
    "keychain_changed": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "The configuration key or checksum reference in Keychain changed "
        "since startup. The current file and Keychain state cannot be "
        "safely treated as a verified pair.",
    ),
    "keychain_missing": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "The configuration file exists, but its encryption key or checksum "
        "reference is missing from Keychain. Verification is not possible.",
    ),
    "keychain_access": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "Keychain could not be read or updated. Access may have been denied "
        "or Keychain may be locked. This is not proof of a changed file.",
    ),
    "unsafe_file": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "A file safety check rejected a symbolic link or a non-regular file. "
        "swiftGuard does not follow configuration symlinks.",
    ),
    "size": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "The configuration exceeds the permitted file size. It was rejected "
        "before further processing.",
    ),
    "decode": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "Checksum verification passed, but authenticated decryption or JSON "
        "decoding failed. The file and encryption key may not belong "
        "together, or the data may be invalid.",
    ),
    "format": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "The decoded settings have unsupported or malformed fields. "
        "This can also occur with an incompatible configuration version.",
    ),
    "permission": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "macOS denied access to the configuration or its directory. "
        "The file could not be verified; a content change was not confirmed.",
    ),
    "permissions": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "The configuration directory is a symbolic link or is accessible "
        "to other users. Saving requires a private directory.",
    ),
    "io": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "A filesystem operation failed. The file could not be read or "
        "saved reliably; a content change was not confirmed.",
    ),
    "unknown": QT_TRANSLATE_NOOP(
        "swiftGuard",
        "Configuration verification or saving failed. No more specific "
        "cause was established. Consult the application log; swiftGuard "
        "has not confirmed that a file was modified.",
    ),
}


class IntegrityAlert(QDialog):
    """
    Explain verification failure without claiming confirmed tampering.
    """

    def __init__(
        self,
        theme: str,
        *,
        startup: bool = False,
        parent: QWidget | None = None,
        path: Path | None = None,
        reason: str = "unknown",
        emergency: bool = False,
    ) -> None:
        """
        Build a warning with an explicitly enabled fixed sleep response.

        :param theme: Resolved application theme.
        :type theme: str
        :param startup: Startup is blocked rather than monitoring live.
        :type startup: bool
        :param parent: Optional live application window.
        :type parent: PySide6.QtWidgets.QWidget or None
        :param path: Configuration involved, not necessarily modified.
        :type path: pathlib.Path or None
        :param reason: Sanitized failure category.
        :type reason: str
        :param emergency: Enable fixed sleep for confirmed evidence.
        :type emergency: bool
        :return: None.
        :rtype: None
        """

        super().__init__(
            parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
        )
        history = reason == "history"
        self.emergency = emergency and reason in ("hash", "missing", "history")
        self.sleep_task: IntegritySleepTask | None = None
        self.sleep_pending = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(False)
        self.setFixedWidth(560)
        self.setStyleSheet(stylesheet(THEMES[theme], theme))
        bind(
            self,
            "windowTitle",
            QT_TRANSLATE_NOOP("swiftGuard", "Event history warning")
            if history
            else QT_TRANSLATE_NOOP("swiftGuard", "Configuration warning"),
        )
        surface = QFrame()
        surface.setObjectName("integritySurface")
        surface.setStyleSheet(
            f"QFrame#integritySurface {{background:{THEMES[theme].background};"
            f"border:1px solid {THEMES[theme].line};border-radius:18px;}}"
        )
        vertical(self, 0).addWidget(surface)
        outer = vertical(surface, 24, 16)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll)
        body = vertical(content, 4, 14)
        mark = caption("!", 38, True)
        body.addWidget(mark)
        body.addWidget(
            caption(
                QT_TRANSLATE_NOOP("swiftGuard", "Event history unavailable")
                if history
                else QT_TRANSLATE_NOOP(
                    "swiftGuard", "Configuration could not be verified"
                ),
                19,
                True,
            )
        )
        self.detail = caption(
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Monitoring continues with verified settings. Events shown "
                "during this session may not be available after restart.",
            )
            if history
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Monitoring was not started. No settings were reset. "
                "Review the application log before restarting.",
            )
            if startup
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Settings changes are blocked. Monitoring and any active "
                "countdown continue with the last verified settings. "
                "Review the application log before restarting.",
            ),
            13,
            muted=True,
        )
        self.detail.setWordWrap(True)
        body.addWidget(self.detail)
        self.sleep_status = caption(
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Requesting sleep through the helper as a safety measure. "
                "No shredding, email or camera action is triggered.",
            ),
            13,
            True,
        )
        self.sleep_status.setWordWrap(True)
        self.sleep_status.setVisible(self.emergency)
        body.addWidget(self.sleep_status)
        body.addWidget(
            caption(
                QT_TRANSLATE_NOOP("swiftGuard", "Affected event database")
                if history
                else QT_TRANSLATE_NOOP("swiftGuard", "Affected configuration"),
                13,
                True,
            )
        )
        self.file_path = QLabel(
            str(
                path
                if path is not None
                else configuration_path(application_data_directory())
            )
        )
        self.file_path.setTextFormat(Qt.TextFormat.PlainText)
        self.file_path.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.file_path.setWordWrap(True)
        body.addWidget(self.file_path)
        body.addWidget(
            caption(QT_TRANSLATE_NOOP("swiftGuard", "Check result"), 13, True)
        )
        self.diagnosis = caption(
            FAILURE_DETAILS.get(reason, FAILURE_DETAILS["unknown"]),
            12,
        )
        body.addWidget(self.diagnosis)
        body.addWidget(
            caption(
                QT_TRANSLATE_NOOP("swiftGuard", "What you can do"), 13, True
            )
        )
        self.recovery = caption(
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Check available disk space, database permissions and the "
                "application log. Preserve the database before attempting "
                "recovery. Do not reset settings or remove Keychain entries.",
            )
            if history
            else QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Quit all swiftGuard instances. First check "
                "the log, file permissions and Keychain access. If access "
                "was denied or Keychain was locked, resolve that and "
                "restart; do not reset settings unnecessarily.\n\n"
                "If you suspect manipulation or need a fresh installation:\n"
                "1. Save any logs you need before deleting app data.\n"
                "2. In Finder, use Go > Go to Folder to remove these "
                "swiftGuard folders, if present:\n"
                "~/Library/Application Support/dev.lennolium.swiftguard\n"
                "~/Library/Logs/dev.lennolium.swiftguard\n"
                "~/Library/Caches/dev.lennolium.swiftguard\n"
                "This deletes saved preferences, approvals, email "
                "credentials, event history and logs.\n"
                "3. In Keychain Access, delete only swiftGuard-key and "
                "swiftGuard-hash for account swiftguard@lennolium.dev. "
                "Do not delete helper keys or other Keychain entries.\n"
                "4. Download a fresh installer from "
                "https://github.com/Lennolium/swiftGuard/releases "
                "and reinstall swiftGuard.\n"
                "5. Start swiftGuard and configure protection again.",
            ),
            12,
        )
        body.addWidget(self.recovery)
        body.addWidget(
            caption(
                QT_TRANSLATE_NOOP("swiftGuard", "Application log"), 13, True
            )
        )
        self.log_path = QLabel(
            str(application_log_directory() / "swiftguard.log")
        )
        self.log_path.setTextFormat(Qt.TextFormat.PlainText)
        self.log_path.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.log_path.setWordWrap(True)
        body.addWidget(self.log_path)
        self.understood = action(
            QT_TRANSLATE_NOOP("swiftGuard", "Understood"), self.accept
        )
        outer.addWidget(self.understood)
        palette = THEMES[theme]
        for label in self.findChildren(QLabel):
            label.setStyleSheet(
                style(
                    "label",
                    color=(
                        palette.muted
                        if label.property("muted")
                        else palette.ink
                    ),
                    size=label.property("pointSize") or 13,
                    weight=600 if label.property("boldText") else 400,
                )
            )
        mark.setStyleSheet(
            style("label", color=palette.accent, size=38, weight=600)
        )
        self.sound = SoundPlayer(self)
        self.finished.connect(lambda _: self.sound.stop())
        available = self.screen().availableGeometry()
        scroll.setMinimumHeight(min(560, max(180, available.height() - 180)))
        self.adjustSize()

    def present(self) -> None:
        """
        Show the warning and request one independent asynchronous sound.

        :return: None.
        :rtype: None
        """

        self.show()
        self.raise_()
        self.activateWindow()
        self.sound.play()
        if self.emergency and self.sleep_task is None:
            self.sleep_pending = True
            self.understood.setEnabled(False)
            self.sleep_task = IntegritySleepTask()
            self.sleep_task.signals.finished.connect(self.sleep_finished)
            QThreadPool.globalInstance().start(self.sleep_task)

    @Slot(str)
    def sleep_finished(
        self,
        result: str,
    ) -> None:
        """
        Show submission evidence without claiming confirmed sleep.

        :param result: Sanitized worker outcome.
        :type result: str
        :return: None.
        :rtype: None
        """

        self.sleep_pending = False
        self.understood.setEnabled(True)
        messages = {
            "submitted": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Sleep was requested through the helper as a safety measure.",
            ),
            "unavailable": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Sleep could not be requested: the authenticated helper "
                "is unavailable or sleep is not permitted. "
                "No automatic retry.",
            ),
            "failed": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper rejected or failed the sleep request. "
                "No automatic retry.",
            ),
            "unconfirmed": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The sleep request outcome is unknown. "
                "It will not be sent again automatically.",
            ),
        }
        bind(
            self.sleep_status,
            "text",
            messages.get(result, messages["unconfirmed"]),
        )

    def done(
        self,
        result: int,
    ) -> None:
        """
        Retain the startup loop until its bounded request finishes.

        :param result: Requested dialog result.
        :type result: int
        :return: None.
        :rtype: None
        """

        if not self.sleep_pending:
            super().done(result)
