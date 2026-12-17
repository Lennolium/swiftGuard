#!/usr/bin/env python3

"""
platform/shortcut.py: Validate physical macOS shortcut specifications.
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
import re

KEY_CODES = {
    "A": 0,
    "S": 1,
    "D": 2,
    "F": 3,
    "H": 4,
    "G": 5,
    "Z": 6,
    "X": 7,
    "C": 8,
    "V": 9,
    "B": 11,
    "Q": 12,
    "W": 13,
    "E": 14,
    "R": 15,
    "Y": 16,
    "T": 17,
    "1": 18,
    "2": 19,
    "3": 20,
    "4": 21,
    "6": 22,
    "5": 23,
    "9": 25,
    "7": 26,
    "8": 28,
    "0": 29,
    "O": 31,
    "U": 32,
    "I": 34,
    "P": 35,
    "L": 37,
    "J": 38,
    "K": 40,
    "N": 45,
    "M": 46,
}
KEY_CODES.update(
    {
        f"F{index}": code
        for index, code in enumerate(
            (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111), 1
        )
    }
)
MODIFIERS = {"Ctrl": 1 << 12, "Alt": 1 << 11, "Shift": 1 << 9, "Cmd": 1 << 8}
PATTERN = re.compile(
    r"((?:Ctrl\+)?(?:Alt\+)?(?:Shift\+)?(?:Cmd\+)?)"
    r"([A-Z0-9]|F(?:[1-9]|1[0-2]))(?:@([0-9]{1,3}))?"
)


def _key_code(
    key: str,
    physical_code: str | None,
) -> int:
    """
    Resolve and validate the recorded or legacy physical key code.

    :param key: Canonical logical key from the shortcut chord.
    :type key: str
    :param physical_code: Optional saved native key code.
    :type physical_code: str or None
    :return: Supported physical key code.
    :rtype: int
    :raises ValueError: If the code is unsupported.
    """

    code = int(physical_code) if physical_code is not None else KEY_CODES[key]
    if code not in KEY_CODES.values():
        raise ValueError("Unsupported physical key")
    return code


def _reserved_system_chord(
    modifiers: set[str],
    key: str,
    code: int,
) -> bool:
    """
    Identify macOS-reserved combinations from both saved key identities.

    :param modifiers: Validated canonical modifier names.
    :type modifiers: set[str]
    :param key: Logical key from the chord.
    :type key: str
    :param code: Recorded physical key code.
    :type code: int
    :return: Whether macOS reserves this chord.
    :rtype: bool
    """

    codes = {code, KEY_CODES[key]}
    return _reserved_shift_option_chord(modifiers, codes) or (
        _reserved_control_chord(modifiers, codes)
    )


def _reserved_shift_option_chord(
    modifiers: set[str],
    codes: set[int],
) -> bool:
    """
    Match reserved Shift/Option/Command combinations.

    :param modifiers: Validated canonical modifier names.
    :type modifiers: set[str]
    :param codes: Recorded and logical key codes.
    :type codes: set[int]
    :return: Whether this modifier family reserves the chord.
    :rtype: bool
    """

    if modifiers == {"Shift", "Cmd"} and codes & {
        KEY_CODES[value] for value in ("3", "4", "5", "6", "Q")
    }:
        return True
    if modifiers == {"Alt", "Shift", "Cmd"} and KEY_CODES["Q"] in codes:
        return True
    return modifiers == {"Alt", "Cmd"} and KEY_CODES["D"] in codes


def _reserved_control_chord(
    modifiers: set[str],
    codes: set[int],
) -> bool:
    """
    Match reserved Control combinations against physical key identities.

    :param modifiers: Validated canonical modifier names.
    :type modifiers: set[str]
    :param codes: Recorded and logical key codes.
    :type codes: set[int]
    :return: Whether this modifier family reserves the chord.
    :rtype: bool
    """

    if modifiers == {"Ctrl", "Cmd"} and codes & {
        KEY_CODES["Q"],
        KEY_CODES["F"],
    }:
        return True
    if modifiers == {"Ctrl", "Alt"} and any(value >= 96 for value in codes):
        return True
    return modifiers == {"Ctrl", "Alt", "Cmd"} and bool(
        codes & {KEY_CODES["8"], KEY_CODES["F5"]}
    )


def shortcut_parts(shortcut: str) -> tuple[int, int]:
    """
    Resolve a validated chord to physical key and Carbon modifiers.

    The native code preserves the recorded key on non-US layouts.
    Legacy F-key preferences without a code remain valid.

    :param shortcut: Canonical chord with optional native key suffix.
    :type shortcut: str
    :return: Physical key code and Carbon modifier mask.
    :rtype: tuple[int, int]
    :raises ValueError: If unsupported, weak or reserved by macOS.
    """

    match = PATTERN.fullmatch(shortcut)
    if match is None:
        raise ValueError("Unsupported shortcut")
    modifiers = match[1].rstrip("+").split("+")
    if len(modifiers) < 2:
        raise ValueError("Use at least two modifiers")
    key = match[2]
    code = _key_code(key, match[3])
    mask = sum(MODIFIERS[value] for value in modifiers)
    selected = set(modifiers)
    if _reserved_system_chord(selected, key, code):
        raise ValueError("Reserved system shortcut")
    return code, mask
