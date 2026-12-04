#!/usr/bin/env python3

"""
core/config.py: Shared history limits and database destination policy.

Define retention limits and resolve paths without opening directories or
SQLite. Keep earlier prototype history untouched and synthetic records
out of the normal application database, including when a custom history
destination is supplied.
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
import sys
from datetime import timedelta
from pathlib import Path
from typing import Final

from PySide6.QtCore import QStandardPaths

APPLICATION_ID: Final = "dev.lennolium.swiftguard"
APPLICATION_VERSION: Final = str(__version__)
APPLICATION_BUILD: Final = str(__build__)
APPLICATION_LICENSE: Final = str(__license__)
MAX_EVENTS: Final = 5000
MAX_AGE: Final = timedelta(days=30)
MAX_GROUP_CHANGES: Final = 256


def application_data_directory() -> Path:
    """
    Resolve app data using the stable identifier, not the display name.

    :return: User application-support directory without creating it.
    :rtype: pathlib.Path
    """

    return (
        Path(
            QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.GenericDataLocation
            )
        )
        / APPLICATION_ID
    )


def application_log_directory() -> Path:
    """
    Keep macOS logs in Library/Logs and outside the app bundle.

    :return: User log directory without creating it.
    :rtype: pathlib.Path
    """

    if sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / APPLICATION_ID
    return application_data_directory() / "logs"


def history_database_path(
    data_directory: Path,
    *,
    development: bool = False,
    override: Path | None = None,
) -> Path:
    """
    Resolve isolated history destinations for normal and development
    launches.

    :param data_directory: Platform-provided application data directory.
    :type data_directory: Path
    :param development: Whether synthetic events and simulation tools
        are enabled.
    :type development: bool
    :param override: Optional normal database destination supplied on
        the CLI.
    :type override: Path or None
    :return: Normal database path or a distinct development database
        path.
    :rtype: Path
    """

    if override is not None:
        path = override.expanduser()
        return (
            path.with_name(f"{path.stem}.development{path.suffix}")
            if development
            else path
        )
    folder = "development" if development else "history"
    return data_directory / folder / "events.sqlite3"


def configuration_path(data_directory: Path) -> Path:
    """
    Resolve the active encrypted configuration independently of history.

    :param data_directory: Platform application-data directory.
    :type data_directory: pathlib.Path
    :return: New encrypted settings destination.
    :rtype: pathlib.Path
    """

    return data_directory / "settings" / "swiftguard.enc"
