#!/usr/bin/env python3

"""
controllers/test_updates.py: Verify update scheduling and UI.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from core.platform.updates import Release
from core.storage.preferences import (
    Preferences,
    decode_preferences,
    encode_preferences,
)
from core.storage.settings import ConfigurationStore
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


if __name__ == "__main__":
    unittest.main()
