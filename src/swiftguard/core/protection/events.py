#!/usr/bin/env python3

"""
protection/events.py: Define immutable protection history events.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

from dataclasses import dataclass
from datetime import datetime

from core.protection.rules import Rule


@dataclass(frozen=True)
class Event:
    """
    Store an immutable event and the protection context captured with
    it.

    :param time: Event creation time.
    :type time: datetime
    :param title: Canonical event title.
    :type title: str
    :param detail: Additional canonical description.
    :type detail: str
    :param sensor: Sensor identity or the system category.
    :type sensor: str
    :param result: Recorded outcome or settings summary.
    :type result: str
    :param alert: Whether the event represents an incident or response.
    :type alert: bool
    :param rule: Protection rule snapshot, if applicable.
    :type rule: Rule or None
    :param armed: Protection state at creation, if known.
    :type armed: bool or None
    :param monitored: Sensor monitoring state at creation, if known.
    :type monitored: bool or None
    :param device: Associated device identity, if any.
    :type device: str or None
    :param category: Settings category used to group editing bursts.
    :type category: str or None
    :param end_time: Most recent change time for a grouped settings
        event.
    :type end_time: datetime or None
    :param changes: Timestamped field names and values for grouped
        edits.
    :type changes: tuple[tuple[datetime, str, str], ...]
    """

    time: datetime
    title: str
    detail: str
    sensor: str
    result: str
    alert: bool = False
    rule: Rule | None = None
    armed: bool | None = None
    monitored: bool | None = None
    device: str | None = None
    category: str | None = None
    end_time: datetime | None = None
    changes: tuple[tuple[datetime, str, str], ...] = ()


# Preserve legacy import paths for representations and pickle.
Event.__module__ = "core.protection.model"
