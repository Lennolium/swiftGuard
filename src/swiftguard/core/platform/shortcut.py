#!/usr/bin/env python3

"""
platform/shortcut.py: Validate physical macOS shortcut specifications.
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
    code = int(match[3]) if match[3] is not None else KEY_CODES[key]
    if code not in KEY_CODES.values():
        raise ValueError("Unsupported physical key")
    mask = sum(MODIFIERS[value] for value in modifiers)
    selected = set(modifiers)
    codes = {code, KEY_CODES[key]}
    reserved = (
        (
            selected == {"Shift", "Cmd"}
            and bool(
                codes & {KEY_CODES[key] for key in ("3", "4", "5", "6", "Q")}
            )
        )
        or (selected == {"Alt", "Shift", "Cmd"} and KEY_CODES["Q"] in codes)
        or (selected == {"Alt", "Cmd"} and KEY_CODES["D"] in codes)
        or (
            selected == {"Ctrl", "Cmd"}
            and bool(codes & {KEY_CODES["Q"], KEY_CODES["F"]})
        )
        or (
            selected == {"Ctrl", "Alt"} and any(value >= 96 for value in codes)
        )
        or (
            selected == {"Ctrl", "Alt", "Cmd"}
            and bool(codes & {KEY_CODES["8"], KEY_CODES["F5"]})
        )
    )
    if reserved:
        raise ValueError("Reserved system shortcut")
    return code, mask
