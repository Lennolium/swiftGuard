#!/usr/bin/env python3

"""
core/test_config.py: Stable application-data and logging destinations.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

# Imports.
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QStandardPaths

from core.config import (
    APPLICATION_ID,
    application_data_directory,
    application_log_directory,
    configuration_path,
    history_database_path,
)


class ApplicationPathTests(unittest.TestCase):
    """
    Resolve paths without creating files or changing app identity.
    """

    def test_data_uses_generic_base_and_stable_identifier(self) -> None:
        """
        Keep the display name out of settings and history paths.

        :return: None.
        :rtype: None
        """

        with patch(
            "core.config.QStandardPaths.writableLocation",
            return_value="/fixture/Library/Application Support",
        ) as location:
            data = application_data_directory()
        location.assert_called_once_with(
            QStandardPaths.StandardLocation.GenericDataLocation
        )
        self.assertEqual(
            data, Path("/fixture/Library/Application Support") / APPLICATION_ID
        )
        self.assertEqual(
            configuration_path(data), data / "settings" / "swiftguard.enc"
        )
        self.assertEqual(
            history_database_path(data), data / "history" / "events.sqlite3"
        )
        self.assertEqual(
            history_database_path(data, development=True),
            data / "development" / "events.sqlite3",
        )

    def test_logs_use_macos_library_logs_or_platform_data(self) -> None:
        """
        Keep logs separate from application support on macOS.

        :return: None.
        :rtype: None
        """

        with (
            patch("core.config.sys.platform", "darwin"),
            patch("core.config.Path.home", return_value=Path("/fixture")),
        ):
            self.assertEqual(
                application_log_directory(),
                Path("/fixture/Library/Logs/dev.lennolium.swiftguard"),
            )
        with (
            patch("core.config.sys.platform", "linux"),
            patch(
                "core.config.application_data_directory",
                return_value=Path("/fixture/data"),
            ),
        ):
            self.assertEqual(
                application_log_directory(), Path("/fixture/data/logs")
            )


if __name__ == "__main__":
    unittest.main()
