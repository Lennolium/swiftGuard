#!/usr/bin/env python3

"""
resources/__init__.py: Register Qt resources and read UTF-8 text.

Import the generated resource collection and expose its application
prefix. Read embedded text through QFile without depending on loose
deployment assets.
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
from PySide6.QtCore import QFile, QIODevice

# Registers Qt resources, even if the module is not used directly.
from . import resources_rc as resources_rc  # noqa: F401

PREFIX = ":/swiftguard"


def read_text(path: str) -> str:
    """
    Read an embedded resource as UTF-8 and close its file handle on
    completion.

    :param path: Qt resource path, normally beginning with
        ``:/swiftguard``.
    :type path: str
    :return: Decoded resource contents.
    :rtype: str
    :raises FileNotFoundError: If Qt cannot open the resource.
    :raises UnicodeDecodeError: If the contents are not valid UTF-8.
    """

    source = QFile(path)
    if not source.open(QIODevice.OpenModeFlag.ReadOnly):
        raise FileNotFoundError(
                f"Could not open resource {path}: {source.errorString()}"
                )
    try:
        return bytes(source.readAll().data()).decode("utf-8")
    finally:
        source.close()
