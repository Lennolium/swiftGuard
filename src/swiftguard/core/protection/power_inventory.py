#!/usr/bin/env python3

"""
protection/power_inventory.py: Decode power status snapshots.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class PowerSnapshot:
    """
    Store external source, battery percentage and charging state.

    :param source: AC Power, Battery Power or UPS Power.
    :type source: str
    :param percent: Battery percentage, or None on batteryless systems.
    :type percent: int or None
    :param state: Reported battery state, or None without a battery.
    :type state: str or None
    """

    source: str
    percent: int | None
    state: str | None


PowerSnapshot.__module__ = "core.protection.monitor"


def power_state(payload: bytes) -> PowerSnapshot:
    """
    Decode pmset source and battery status without changing settings.

    :param payload: UTF-8 output of pmset -g batt in the C locale.
    :type payload: bytes
    :return: Validated source and optional internal battery state.
    :rtype: PowerSnapshot
    :raises ValueError: If source or battery fields are unrecognized.
    :raises UnicodeDecodeError: If the output is not valid UTF-8.
    """

    lines = payload.decode("utf-8").splitlines()
    if not lines:
        raise ValueError("Missing power source")
    source_match = re.fullmatch(
        r"Now drawing from '(AC Power|Battery Power|UPS Power)'",
        lines[0].strip(),
    )
    if source_match is None:
        raise ValueError("Unrecognized power source")
    batteries = [line for line in lines[1:] if line.strip()]
    if not batteries:
        if source_match[1] != "AC Power":
            raise ValueError("Power source reports no battery")
        return PowerSnapshot(source_match[1], None, None)
    if len(batteries) != 1:
        raise ValueError("Multiple power sources require a dedicated adapter")
    match = re.search(
        r"\b(\d{1,3})%; (charging|discharging|charged|"
        r"finishing charge|AC attached|not charging);",
        batteries[0],
    )
    if match is None or not 0 <= int(match[1]) <= 100:
        raise ValueError("Invalid battery charge information")
    return PowerSnapshot(source_match[1], int(match[1]), match[2])
