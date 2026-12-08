#!/usr/bin/env python3

"""
storage/preference_sections.py: Independent settings section decoders.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

from core.storage.preference_values import (
    boolean,
    countdown_volume,
    object_map,
    string,
)


def _decode_shred(
    extension: dict[str, object],
) -> tuple[dict[str, object], tuple[str, ...], bool, bool]:
    """
    Decode shredding fields used before the remaining preferences.

    :param extension: Current preferences section.
    :type extension: dict[str, object]
    :return: Raw section, paths, enabled flag and force flag.
    :rtype: tuple[dict[str, object], tuple[str, ...], bool, bool]
    """

    shred = object_map(extension.get("shred", {}))
    paths = shred.get("shred_paths", [])
    if not isinstance(paths, list):
        raise TypeError("Shredding paths must be a list")
    shred_paths = tuple(string(path) for path in paths)
    if any(not path or "\x00" in path for path in shred_paths):
        raise ValueError("Invalid shredding path")
    shred_enabled = boolean(shred.get("shred_enabled", False))
    shred_force = boolean(shred.get("shred_force", False))
    return shred, shred_paths, shred_enabled, shred_force


def _decode_forgotten(new: dict[str, object]) -> tuple[str, ...]:
    """
    Validate and normalize forgotten presentation rows.

    :param new: Current preferences section.
    :type new: dict[str, object]
    :return: Sorted unique row names.
    :rtype: tuple[str, ...]
    """

    forgotten = new.get("forgotten_device_rows", [])
    if not isinstance(forgotten, list):
        raise TypeError("Forgotten device rows must be a list")
    forgotten_rows = tuple(sorted({string(name) for name in forgotten}))
    if any(not name or "\x00" in name for name in forgotten_rows):
        raise ValueError("Invalid forgotten device row")
    return forgotten_rows


def _decode_state(
    new: dict[str, object],
) -> tuple[int, bool, bool, int | None]:
    """
    Validate update time, setup consent, arming and countdown volume.

    :param new: Current preferences section.
    :type new: dict[str, object]
    :return: Update time, setup state, armed state and volume.
    :rtype: tuple[int, bool, bool, int or None]
    """

    last_update_check = new.get("last_update_check", 0)
    if type(last_update_check) is not int or last_update_check < 0:
        raise ValueError("Invalid update check time")
    setup_completed = boolean(new.get("setup_completed", True))
    armed = boolean(new.get("armed", True))
    if armed and not setup_completed:
        raise ValueError("Protection cannot be enabled before setup")
    volume = countdown_volume(new.get("countdown_volume"))
    if volume is not None and (volume == 0 or volume % 10):
        volume = None
    return last_update_check, setup_completed, armed, volume
