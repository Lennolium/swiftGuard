#!/usr/bin/env python3

"""
storage/preference_values.py: Exact settings value validators.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

from core.platform.shortcut import shortcut_parts


def object_map(value: object) -> dict[str, object]:
    """
    Validate a JSON object without accepting nonstring keys.

    :param value: Decoded JSON value.
    :type value: object
    :return: Validated mapping.
    :rtype: dict[str, object]
    :raises ValueError: If the value is not a string-keyed mapping.
    """

    if not isinstance(value, dict) or any(
        not isinstance(key, str) for key in value
    ):
        raise ValueError("Settings section must be a JSON object")
    return dict(value)


def string(value: object) -> str:
    """
    Require a string setting, keeping empty strings distinct.

    :param value: Decoded value.
    :type value: object
    :return: Validated string.
    :rtype: str
    :raises TypeError: If the value is not a string.
    """

    if not isinstance(value, str):
        raise TypeError("Settings field must be a string")
    return value


def boolean(value: object) -> bool:
    """
    Require an actual boolean, not a truthy string or integer.

    :param value: Decoded value.
    :type value: object
    :return: Validated boolean.
    :rtype: bool
    :raises ValueError: If the value is not a boolean.
    """

    if type(value) is not bool:
        raise ValueError("Settings field must be a boolean")
    return value


def countdown_volume(value: object) -> int | None:
    """
    Validate an optional countdown output volume percentage.

    :param value: Decoded setting.
    :type value: object
    :return: Percentage from zero to 100, or None to keep system volume.
    :rtype: int or None
    :raises ValueError: If the value is invalid.
    """

    if value is None:
        return None
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 0 <= value <= 100
    ):
        raise ValueError("Invalid countdown volume")
    return value


def hotkey(value: object) -> str:
    """
    Validate an optional canonical physical shortcut.

    :param value: Decoded shortcut value.
    :type value: object
    :return: Validated shortcut, or an empty string when disabled.
    :rtype: str
    :raises ValueError: If the shortcut is not supported.
    """

    shortcut = string(value)
    if shortcut:
        shortcut_parts(shortcut)
    return shortcut
