#!/usr/bin/env python3

"""
views/crash_report.py: Review and explicitly share fatal-error reports.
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
import platform
import traceback
from types import TracebackType
from typing import Literal
from urllib.parse import quote, urlencode

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from core.config import APPLICATION_BUILD, APPLICATION_VERSION
from presentation.i18n import translate

LOGGER = logging.getLogger(__name__)
ISSUES_URL = "https://github.com/Lennolium/swiftGuard/issues/new"
SUPPORT_ADDRESS = "swiftguard@lennolium.dev"
MAX_REPORT_CHARS = 32_000
MAX_URL_CHARS = 1_800


def exception_report(
    exception_type: type[BaseException],
    exception: BaseException,
    trace: TracebackType | None,
    recent_log: str,
) -> str:
    """
    Format local review text without locals or traceback source lines.

    :param exception_type: Unhandled exception class.
    :type exception_type: type[BaseException]
    :param exception: Exception whose text is displayed, never logged.
    :type exception: BaseException
    :param trace: Traceback, without local-variable capture.
    :type trace: types.TracebackType or None
    :param recent_log: Bounded in-memory application diagnostics.
    :type recent_log: str
    :return: Bounded user-reviewable report.
    :rtype: str
    """

    locations = "".join(
        f"  {frame.filename}:{frame.lineno} in {frame.name}\n"
        for frame in traceback.extract_tb(trace)[-40:]
    )
    details = "".join(
        traceback.format_exception_only(exception_type, exception)
    )
    return (
        f"swiftGuard {APPLICATION_VERSION} (build {APPLICATION_BUILD})\n"
        f"Platform: {platform.system()} {platform.release()}\n"
        f"Python: {platform.python_version()}\n\n"
        f"{details[:16_000]}\nTraceback locations:\n{locations}\n"
        f"Recent application log:\n{recent_log[-8_000:]}"
    )[:MAX_REPORT_CHARS]


class CrashReportDialog(QDialog):
    """
    Keep reports editable and require explicit consent before sharing.
    """

    def __init__(
        self,
        report: str,
    ) -> None:
        """
        Show stopped monitoring, review controls and fixed destinations.

        :param report: In-memory diagnostic text, not written to disk.
        :type report: str
        :return: None.
        :rtype: None
        """

        super().__init__()
        self.setWindowTitle("swiftGuard")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.resize(760, 520)
        layout = QVBoxLayout(self)
        notice = QLabel(
            translate(
                "swiftGuard",
                "An unexpected error occurred. Monitoring has stopped. "
                "Review the report before sharing: exception text and logs "
                "may contain private data. You can edit or remove it below.",
            )
        )
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.report = QPlainTextEdit()
        self.report.setPlainText(report)
        self.report.setAccessibleName(
            translate("swiftGuard", "Editable crash report")
        )
        layout.addWidget(self.report, 1)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        layout.addWidget(self.feedback)
        buttons = QHBoxLayout()
        self.copy_button = QPushButton(translate("swiftGuard", "Copy report"))
        self.copy_button.clicked.connect(self.copy_report)
        buttons.addWidget(self.copy_button)
        self.email_button = QPushButton(
            translate("swiftGuard", "Email report and quit")
        )
        self.email_button.clicked.connect(lambda: self.share("email"))
        buttons.addWidget(self.email_button)
        self.issue_button = QPushButton(
            translate("swiftGuard", "GitHub issue and quit")
        )
        self.issue_button.clicked.connect(lambda: self.share("issue"))
        buttons.addWidget(self.issue_button)
        close_button = QPushButton(translate("swiftGuard", "Quit"))
        close_button.clicked.connect(self.reject)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

    def copy_report(self) -> None:
        """
        Copy only the text currently reviewed by the user.

        :return: None.
        :rtype: None
        """

        QApplication.clipboard().setText(self.report.toPlainText())

    def share(
        self,
        destination: Literal["email", "issue"],
    ) -> None:
        """
        Open a user-editable draft, never transmit through app SMTP.

        :param destination: Fixed email or GitHub issue destination.
        :type destination: Literal["email", "issue"]
        :return: None.
        :rtype: None
        """

        report = self.report.toPlainText()
        query = urlencode(
            {
                "subject"
                if destination == "email"
                else "title": f"swiftGuard {APPLICATION_VERSION} crash report",
                "body": report,
            },
            quote_via=quote,
        )
        prefix = (
            f"mailto:{SUPPORT_ADDRESS}?"
            if destination == "email"
            else f"{ISSUES_URL}?"
        )
        url = prefix + query
        if len(url) > MAX_URL_CHARS:
            self.copy_report()
            url = prefix + urlencode(
                {
                    "subject"
                    if destination == "email"
                    else "title": "swiftGuard crash report",
                    "body": translate(
                        "swiftGuard",
                        "The report was too long for a link and has been "
                        "copied to the clipboard. Paste it here.",
                    ),
                },
                quote_via=quote,
            )
        if not QDesktopServices.openUrl(QUrl(url)):
            LOGGER.error("Crash report destination could not be opened")
            self.feedback.setText(
                translate(
                    "swiftGuard",
                    "Could not open the reporting destination. "
                    "Copy the report and contact swiftguard@lennolium.dev.",
                )
            )
            return
        self.accept()
