#!/usr/bin/env python3

"""
controllers/test_autostart.py: Truthful asynchronous login controls.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-29"
__status__ = "Development"

# Imports.
import unittest
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from presentation.window import SwiftGuardWindow


class AutostartInterfaceTests(unittest.TestCase):
    """
    Reflect system state without writing or registering LaunchAgents.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for checkbox fixtures.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def test_checkbox_updates_only_after_confirmed_registration(
        self,
    ) -> None:
        """
        Preserve the previous state when the asynchronous change fails.

        :return: None.
        :rtype: None
        """

        with patch(
            "presentation.controllers.autostart.AutostartService"
        ) as service_factory:
            service = service_factory.return_value
            service.available = True
            service.enabled.return_value = False
            window = SwiftGuardWindow(monitoring=False)
            try:
                window.languages.set_language("en")
                control = window.autostart_controller
                self.assertFalse(window.autostart.isChecked())
                service.set_enabled.assert_not_called()
                window.autostart.click()
                service.set_enabled.assert_called_once_with(True)
                self.assertFalse(window.autostart.isEnabled())
                control.changed(True)
                self.assertTrue(window.autostart.isChecked())
                self.assertTrue(window.autostart.isEnabled())
                window.autostart.click()
                control.failed("launchctl")
                self.assertTrue(window.autostart.isChecked())
                self.assertIn("could not", window.autostart_status.text())
                control.changed(False)
                self.assertFalse(window.autostart.isChecked())
                with patch(
                    "presentation.views.integrity_alert.SoundPlayer.play"
                ):
                    window.configuration_failed("Fixture failure")
                self.assertFalse(window.autostart.isEnabled())
            finally:
                window.close()
                window.deleteLater()
            service.stop.assert_called_once()

    def test_unavailable_or_unsafe_registration_is_not_overwritten(
        self,
    ) -> None:
        """
        Display a disabled control for unsupported or untrusted state.

        :return: None.
        :rtype: None
        """

        for available in (False, True):
            with patch(
                "presentation.controllers.autostart.AutostartService"
            ) as factory:
                service = factory.return_value
                service.available = available
                service.enabled.side_effect = ValueError("fixture")
                window = SwiftGuardWindow(monitoring=False)
                try:
                    self.assertFalse(window.autostart.isEnabled())
                    service.set_enabled.assert_not_called()
                finally:
                    window.close()
                    window.deleteLater()

    def test_existing_legacy_opt_in_is_migrated_without_checkbox_changes(
        self,
    ) -> None:
        """
        Preserve the opted-in UI while waiting for legacy migration.

        :return: None.
        :rtype: None
        """

        with patch(
            "presentation.controllers.autostart.AutostartService"
        ) as factory:
            service = factory.return_value
            service.available = True
            service.enabled.return_value = True
            service.needs_migration.return_value = True
            window = SwiftGuardWindow(monitoring=False)
            try:
                service.set_enabled.assert_called_once_with(True)
                self.assertTrue(window.autostart.isChecked())
                self.assertFalse(window.autostart.isEnabled())
                window.autostart_controller.changed(True)
                self.assertTrue(window.autostart.isChecked())
                self.assertTrue(window.autostart.isEnabled())
            finally:
                window.close()
                window.deleteLater()


if __name__ == "__main__":
    unittest.main()
