#!/usr/bin/env python3

"""
controllers/test_updates.py: Verify update scheduling and UI.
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
import tempfile
import unittest
from pathlib import Path
from time import monotonic
from typing import ClassVar
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QPoint, QRect, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QTextBrowser

from core.platform.updates import Release
from core.storage.preferences import (
    Preferences,
    decode_preferences,
    encode_preferences,
)
from core.storage.settings import ConfigurationStore
from presentation.components.controls import CheckOption
from presentation.components.widgets import clamp_rect
from presentation.controllers.updates import WEEK
from presentation.window import SwiftGuardWindow
from tests.core.storage.test_settings import MemoryPasswords
from tests.support.timing import advance_countdown


class UpdateInterfaceTests(unittest.TestCase):
    """
    Verify scheduling without sending requests to GitHub.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for fixture controls and queued notifications.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def test_weekly_attempt_survives_restart_and_manual_checks_bypass_it(
        self,
    ) -> None:
        """
        Persist attempts and avoid startup request storms.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.enc"
            passwords = MemoryPasswords()
            window = SwiftGuardWindow(
                monitoring=False,
                configuration_store=ConfigurationStore(path, passwords),
            )
            try:
                service = window.updates.service
                with (
                    patch.object(service, "check") as check,
                    patch(
                        "presentation.controllers.updates.time.time",
                        return_value=2 * WEEK,
                    ),
                ):
                    check.assert_not_called()
                    self.assertFalse(window.check_updates.isChecked())
                    window.updates.start()
                    window.updates.background_check()
                    check.assert_not_called()
                    self.assertFalse(window.updates.timer.isActive())
                    self.assertFalse(window.updates.initial.isActive())
                    window.check_updates.setChecked(True)
                    self.assertTrue(window.updates.timer.isActive())
                    self.assertTrue(window.updates.initial.isActive())
                    window.updates.background_check()
                    check.assert_called_once()
                    self.assertEqual(
                        window.preferences.writer.preferences.last_update_check,
                        2 * WEEK,
                    )
                    window.updates.background_check()
                    check.assert_called_once()
                    window.updates.check(manual=True)
                    self.assertEqual(check.call_count, 2)
                    window.check_updates.setChecked(False)
                    window.preferences.writer.flush()
                    self.assertFalse(window.updates.timer.isActive())
                    self.assertFalse(window.updates.initial.isActive())
                    window.updates.background_check()
                    self.assertEqual(check.call_count, 2)
                    window.updates.check(manual=True)
                    self.assertEqual(check.call_count, 3)
            finally:
                window.close()
                window.deleteLater()
            restored = ConfigurationStore(path, passwords)
            self.assertFalse(restored.preferences.check_updates)
            self.assertEqual(restored.preferences.last_update_check, 2 * WEEK)
            window = SwiftGuardWindow(
                monitoring=False, configuration_store=restored
            )
            try:
                with (
                    patch.object(window.updates.service, "check") as check,
                    patch(
                        "presentation.controllers.updates.time.time",
                        return_value=2 * WEEK + 100,
                    ),
                ):
                    window.updates.start()
                    window.check_updates.setChecked(True)
                    window.updates.background_check()
                    check.assert_not_called()
                    with patch(
                        "presentation.controllers.updates.time.time",
                        return_value=3 * WEEK,
                    ):
                        window.updates.background_check()
                    check.assert_called_once()
            finally:
                window.close()
                window.deleteLater()
            restored = ConfigurationStore(path, passwords)
            self.assertTrue(restored.preferences.check_updates)

    def test_result_and_error_never_change_active_alarm(self) -> None:
        """
        Keep update outcomes separate from countdown safety behavior.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False, developer_mode=True)
        try:
            window.languages.set_language("en")
            window.model.save_rule(grace_seconds=5, email=False)
            window.model.simulate("usb")
            service = window.updates.service
            service.checking.emit(True)
            self.assertFalse(window.update_button.isEnabled())
            advance_countdown(window.model)
            self.assertEqual(window.model.countdown, 4)
            service.checking.emit(False)
            service.failed.emit("timeout")
            self.assertIn("timed out", window.update_status.text())
            self.assertTrue(window.model.alarm)
            service.finished.emit(None)
            self.assertIn("No newer", window.update_status.text())
            release = Release(
                "2.0.0",
                "https://github.com/Lennolium/swiftGuard/releases/tag/v2.0.0",
                "<b>Untrusted release notes</b>",
            )
            service.finished.emit(release)
            dialog = window.updates.dialog
            assert dialog is not None
            self.assertFalse(dialog.isModal())
            self.assertTrue(dialog.isVisible())
            self.assertEqual(window.notification_target, "updates")
            self.assertFalse(window.notification.isHidden())
            dialog.accept()
            self.assertFalse(dialog.isVisible())
            service.finished.emit(release)
            self.assertFalse(dialog.isVisible())
            window.notification.click()
            dialog = window.updates.dialog
            assert dialog is not None
            self.assertTrue(dialog.isVisible())
            with patch(
                "presentation.controllers.updates.QDesktopServices.openUrl",
                return_value=True,
            ) as browser:
                window.release_button.click()
                browser.assert_called_once()
                self.assertEqual(
                    browser.call_args.args[0].toString(), release.url
                )
            advance_countdown(window.model)
            self.assertEqual(window.model.countdown, 3)
        finally:
            window.close()
            window.deleteLater()
        self.assertFalse(dialog.isVisible())

    def test_startup_checks_even_after_recent_attempt_in_both_modes(
        self,
    ) -> None:
        """
        Query once at launch without a special developer-mode preview.

        :return: None.
        :rtype: None
        """

        for developer_mode in (False, True):
            window = SwiftGuardWindow(
                monitoring=False, developer_mode=developer_mode
            )
            try:
                window.check_updates.setChecked(True)
                window.preferences.writer.edit(last_update_check=2 * WEEK)
                with patch.object(window.updates.service, "check") as check:
                    window.updates.start()
                    window.updates.initial.timeout.emit()
                    check.assert_called_once()
                    window.check_updates.setChecked(False)
                    self.assertFalse(window.updates.initial.isActive())
            finally:
                window.close()
                window.deleteLater()

    def test_configuration_failure_blocks_requests_and_shutdown_cancels(
        self,
    ) -> None:
        """
        Respect the configuration latch and stop owned network work.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            with (
                patch.object(window.updates.service, "check") as check,
                patch("presentation.views.integrity_alert.SoundPlayer.play"),
            ):
                window.configuration_failed("Fixture failure")
                window.updates.check(manual=True)
                check.assert_not_called()
                self.assertFalse(window.check_updates.isEnabled())
                self.assertFalse(window.update_button.isEnabled())
            with patch.object(window.updates.service, "stop") as stop:
                window.shutdown_resources(False)
                stop.assert_called_once()
        finally:
            window.close()
            window.deleteLater()

    def test_new_preferences_are_validated_and_old_schema_defaults(
        self,
    ) -> None:
        """
        Add optional settings without importing obsolete configurations.

        :return: None.
        :rtype: None
        """

        document = {"Redesign": encode_preferences(Preferences())}
        document["Redesign"].pop("check_updates")
        document["Redesign"].pop("last_update_check")
        prefs = decode_preferences(document)
        self.assertFalse(Preferences().check_updates)
        self.assertFalse(prefs.check_updates)
        self.assertEqual(prefs.last_update_check, 0)
        document["Redesign"]["check_updates"] = True
        self.assertTrue(decode_preferences(document).check_updates)
        document["Redesign"]["check_updates"] = False
        self.assertFalse(decode_preferences(document).check_updates)
        for value in (True, -1, "123", 1.5):
            document["Redesign"]["last_update_check"] = value
            with self.assertRaises((ValueError, TypeError)):
                decode_preferences(document)

    def test_update_messages_are_localized(self) -> None:
        """
        Translate feedback in the selected application language.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            window.languages.set_language("de")
            window.updates.failed("timeout")
            self.assertIn("Zeit", window.update_status.text())
            window.updates.completed(None)
            self.assertIn("Version", window.update_status.text())
        finally:
            window.close()
            window.deleteLater()

    def test_release_markdown_is_inert_and_only_https_links_open(self) -> None:
        """
        Render notes without loading or opening unsafe resources.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            window.updates.completed(
                Release(
                    "2.0.0",
                    "https://github.com/Lennolium/swiftGuard/releases/tag/v2.0.0",
                    "## Heading\n\n**Bold** and a soft\nwrapped line.\n\n"
                    "<script>alert(1)</script> <b>raw</b>\n\n"
                    "[safe](https://example.com) "
                    "![image](file:///etc/passwd)",
                )
            )
            dialog = window.updates.dialog
            assert dialog is not None
            notes = dialog.findChild(QTextBrowser, "releaseNotes")
            assert notes is not None
            rendered = notes.document().toHtml()
            self.assertIn("<h2", rendered)
            self.assertIn("font-weight:700", rendered)
            self.assertIn('href="https://example.com"', rendered)
            self.assertIn("color:#236aa6", rendered)
            self.assertIn("soft wrapped line", notes.toPlainText())
            self.assertIn("&lt;script&gt;", rendered)
            self.assertIn("&lt;b&gt;raw&lt;/b&gt;", rendered)
            self.assertIsNone(
                notes.document().loadResource(2, QUrl("file:///etc/passwd"))
            )
            self.assertFalse(notes.openLinks())
            self.assertFalse(notes.openExternalLinks())
            with patch(
                "presentation.controllers.updates.QDesktopServices.openUrl",
                return_value=True,
            ) as browser:
                for url in (
                    "file:///etc/passwd",
                    "javascript:alert(1)",
                    "https://user@example.com/",
                    "https://example.com:444/",
                    "/relative",
                ):
                    notes.anchorClicked.emit(QUrl(url))
                browser.assert_not_called()
                error = dialog.findChild(QLabel, "linkError")
                assert error is not None
                self.assertFalse(error.isHidden())
                notes.anchorClicked.emit(QUrl("https://example.com/path"))
                browser.assert_called_once()
        finally:
            window.close()
            window.deleteLater()

    def test_notice_checkbox_syncs_persists_and_respects_failure(self) -> None:
        """
        Synchronize update settings and disable them on storage failure.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "settings.enc"
            passwords = MemoryPasswords()
            window = SwiftGuardWindow(
                monitoring=False,
                configuration_store=ConfigurationStore(path, passwords),
            )
            try:
                window.updates.start()
                window.updates.completed(
                    Release("2.0.0", "https://github.com/", "Notes")
                )
                dialog = window.updates.dialog
                assert dialog is not None
                option = dialog.findChild(CheckOption, "automaticUpdates")
                assert option is not None
                self.assertFalse(option.isChecked())
                option.click()
                self.assertTrue(window.check_updates.isChecked())
                self.assertTrue(window.updates.timer.isActive())
                window.check_updates.setChecked(False)
                self.assertFalse(option.isChecked())
                self.assertFalse(window.updates.timer.isActive())
                option.click()
                self.assertTrue(window.preferences.writer.flush())
                restored = ConfigurationStore(path, passwords)
                self.assertTrue(restored.preferences.check_updates)
                with patch(
                    "presentation.views.integrity_alert.SoundPlayer.play"
                ):
                    window.configuration_failed("Fixture failure")
                self.assertFalse(option.isEnabled())
            finally:
                window.close()
                window.deleteLater()

    def test_notice_opens_at_start_and_displays_app_icon(self) -> None:
        """
        Show the icon and the beginning of the notes on each opening.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            notes_text = (
                "## Beginning\n\n"
                + "A long release note with details.\n\n" * 50
                + "[Last link](https://example.com)"
            )
            window.updates.completed(
                Release("2.0.0", "https://github.com/", notes_text)
            )
            dialog = window.updates.dialog
            assert dialog is not None
            notes = dialog.findChild(QTextBrowser, "releaseNotes")
            icon = dialog.findChild(QLabel, "updateAppIcon")
            title = dialog.findChild(QLabel, "updateTitle")
            assert notes is not None
            assert icon is not None
            assert title is not None
            QTest.qWait(50)
            self.assertGreater(notes.verticalScrollBar().maximum(), 0)
            self.assertEqual(notes.verticalScrollBar().value(), 0)
            self.assertIsNotNone(icon.pixmap())
            self.assertFalse(icon.pixmap().isNull())
            self.assertEqual(
                icon.geometry().center().y(), title.geometry().center().y()
            )
            notes.verticalScrollBar().setValue(
                notes.verticalScrollBar().maximum()
            )
            self.assertGreater(notes.verticalScrollBar().value(), 0)
            dialog.close()
            window.updates.show_notice()
            reopened = window.updates.dialog
            assert reopened is not None
            reopened_notes = reopened.findChild(QTextBrowser, "releaseNotes")
            assert reopened_notes is not None
            QTest.qWait(50)
            self.assertEqual(reopened_notes.verticalScrollBar().value(), 0)
        finally:
            window.close()
            window.deleteLater()

    def test_notice_is_positioned_from_tray_with_hidden_parent(self) -> None:
        """
        Anchor the notice to the tray and align its action buttons.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            window.hide()
            screen = self.app.primaryScreen()
            assert screen is not None
            area = screen.availableGeometry()
            tray = MagicMock()
            tray.geometry.return_value = QRect(
                area.center().x(), area.top() - 24, 24, 24
            )
            with patch.object(window, "tray", tray):
                window.updates.completed(
                    Release("2.0.0", "https://github.com/", "Notes")
                )
                dialog = window.updates.dialog
                assert dialog is not None
                expected = clamp_rect(
                    QRect(
                        QPoint(
                            tray.geometry().center().x() - dialog.width() // 2,
                            area.top() + 2,
                        ),
                        dialog.size(),
                    ),
                    area,
                )
                self.assertEqual(dialog.pos(), expected.topLeft())
                later = dialog.findChild(QPushButton, "updateLater")
                download = dialog.findChild(QPushButton, "updateDownload")
                assert later is not None
                assert download is not None
                self.assertEqual(later.y(), download.y())
                for language, later_text in (
                    ("de", "Später"),
                    ("en", "Later"),
                ):
                    window.languages.set_language(language)
                    self.assertEqual(later.text(), later_text)
                    self.assertEqual(download.text(), "Download")
                    self.assertEqual(later.y(), download.y())
        finally:
            window.close()
            window.deleteLater()

    def test_notice_retries_delayed_tray_geometry(self) -> None:
        """
        Retry positioning when tray geometry is initially unavailable.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(monitoring=False)
        try:
            screen = self.app.primaryScreen()
            assert screen is not None
            area = screen.availableGeometry()
            target = QRect(area.center().x(), area.top() - 24, 24, 24)
            tray = MagicMock()
            tray.geometry.side_effect = [QRect(), target]
            with patch.object(window, "tray", tray):
                window.updates.completed(
                    Release("2.0.0", "https://github.com/", "Notes")
                )
                dialog = window.updates.dialog
                assert dialog is not None
                expected = clamp_rect(
                    QRect(
                        QPoint(
                            target.center().x() - dialog.width() // 2,
                            area.top() + 2,
                        ),
                        dialog.size(),
                    ),
                    area,
                )
                deadline = monotonic() + 3
                while (
                    dialog.pos() != expected.topLeft()
                    and monotonic() < deadline
                ):
                    QTest.qWait(20)
                self.assertEqual(tray.geometry.call_count, 2)
                self.assertEqual(dialog.pos(), expected.topLeft())
        finally:
            window.close()
            window.deleteLater()


if __name__ == "__main__":
    unittest.main()
