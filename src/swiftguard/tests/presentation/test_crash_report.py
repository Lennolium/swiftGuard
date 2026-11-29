#!/usr/bin/env python3

"""
presentation/test_crash_report.py: Review reports without sending data.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-29"
__status__ = "Development"

import logging
import unittest
from typing import ClassVar
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from presentation.app.runtime import RecentLog
from presentation.i18n import LanguageManager
from presentation.views.crash_report import (
    MAX_REPORT_CHARS,
    CrashReportDialog,
    exception_report,
)


class CrashReportTests(unittest.TestCase):
    """
    Verify local review, explicit sharing and bounded diagnostics.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Provide offscreen widgets without monitoring or app startup.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """
        Use deterministic translated button labels.

        :return: None.
        :rtype: None
        """

        self.languages = LanguageManager(self.app)
        self.languages.set_language("en")
        self.addCleanup(self.languages.dispose)

    def test_report_has_details_but_no_locals_or_source_lines(self) -> None:
        """
        Display exception text without automatic persistence.

        :return: None.
        :rtype: None
        """

        private_local = "must not appear in the report"
        try:
            raise ValueError("fixture error text")
        except ValueError as error:
            report = exception_report(
                type(error), error, error.__traceback__, "INFO prior record"
            )
        self.assertIn("ValueError: fixture error text", report)
        self.assertIn("test_crash_report.py", report)
        self.assertIn("INFO prior record", report)
        self.assertNotIn(private_local, report)
        self.assertNotIn('raise ValueError("fixture error text")', report)
        bounded = exception_report(
            ValueError, ValueError("x" * 100_000), None, "y" * 100_000
        )
        self.assertLessEqual(len(bounded), MAX_REPORT_CHARS)

    def test_copy_and_share_only_use_edited_text_and_fixed_destinations(
        self,
    ) -> None:
        """
        Open drafts only on a click and do not send mail automatically.

        :return: None.
        :rtype: None
        """

        for destination in ("email", "issue"):
            with self.subTest(destination=destination):
                dialog = CrashReportDialog("private original")
                try:
                    accepted = QSignalSpy(dialog.accepted)
                    with patch(
                        "presentation.views.crash_report."
                        "QDesktopServices.openUrl",
                        return_value=True,
                    ) as opener:
                        opener.assert_not_called()
                        dialog.report.setPlainText("reviewed & edited\ntext")
                        dialog.copy_button.click()
                        self.assertEqual(
                            self.app.clipboard().text(),
                            "reviewed & edited\ntext",
                        )
                        self.assertEqual(accepted.count(), 0)
                        button = (
                            dialog.email_button
                            if destination == "email"
                            else dialog.issue_button
                        )
                        button.click()
                    url = opener.call_args.args[0].toString()
                    parsed = urlparse(url)
                    self.assertEqual(
                        parse_qs(parsed.query)["body"],
                        ["reviewed & edited\ntext"],
                    )
                    self.assertNotIn("private original", url)
                    self.assertEqual(
                        parsed.scheme,
                        "mailto" if destination == "email" else "https",
                    )
                    if destination == "issue":
                        self.assertEqual(parsed.netloc, "github.com")
                        self.assertEqual(
                            parsed.path, "/Lennolium/swiftGuard/issues/new"
                        )
                    else:
                        self.assertEqual(
                            parsed.path, "swiftguard@lennolium.dev"
                        )
                    self.assertEqual(accepted.count(), 1)
                finally:
                    dialog.close()
                    dialog.deleteLater()

    def test_long_report_is_copied_in_full_and_not_silently_truncated(
        self,
    ) -> None:
        """
        Avoid URL length loss and explicitly instruct users to paste.

        :return: None.
        :rtype: None
        """

        report = "long report " * 2000
        dialog = CrashReportDialog(report)
        try:
            with patch(
                "presentation.views.crash_report.QDesktopServices.openUrl",
                return_value=True,
            ) as opener:
                dialog.share("email")
            self.assertEqual(self.app.clipboard().text(), report)
            url = opener.call_args.args[0].toString()
            body = parse_qs(urlparse(url).query)["body"][0]
            self.assertIn("clipboard", body)
            self.assertLess(len(url), 12_000)
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_open_failure_keeps_report_available_and_shows_error(self) -> None:
        """
        Do not lose the reviewed report when no mail/browser opens.

        :return: None.
        :rtype: None
        """

        dialog = CrashReportDialog("fixture")
        try:
            accepted = QSignalSpy(dialog.accepted)
            with (
                patch(
                    "presentation.views.crash_report.QDesktopServices.openUrl",
                    return_value=False,
                ),
                self.assertLogs("presentation.views.crash_report", "ERROR"),
            ):
                dialog.share("issue")
            self.assertEqual(accepted.count(), 0)
            self.assertIn("Could not open", dialog.feedback.text())
            self.assertEqual(dialog.report.toPlainText(), "fixture")
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_recent_log_is_bounded_and_excludes_library_records(self) -> None:
        """
        Keep only a small ring of application diagnostics in memory.

        :return: None.
        :rtype: None
        """

        handler = RecentLog()
        try:
            for index in range(60):
                handler.handle(
                    logging.LogRecord(
                        "core.fixture",
                        logging.INFO,
                        "",
                        1,
                        f"record {index}",
                        (),
                        None,
                    )
                )
            handler.handle(
                logging.LogRecord(
                    "external.library",
                    logging.INFO,
                    "",
                    1,
                    "not application data",
                    (),
                    None,
                )
            )
            text = handler.snapshot()
            self.assertEqual(len(text.splitlines()), 40)
            self.assertIn("record 59", text)
            self.assertNotIn("record 19\n", text)
            self.assertNotIn("not application data", text)
        finally:
            handler.close()


if __name__ == "__main__":
    unittest.main()
