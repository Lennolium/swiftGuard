#!/usr/bin/env python3

"""
protection/rules.py: Define immutable protection rules and changes.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    QT_TRANSLATE_NOOP: Callable[[str, str], str]
else:
    from PySide6.QtCore import QT_TRANSLATE_NOOP


class RuleChanges(TypedDict, total=False):
    """
    Describe optional replacement values for each protection rule field.
    """

    name: str
    sensor: str
    trigger: str
    condition: str
    action: str
    email: bool
    grace_seconds: int
    webcam: bool


@dataclass(frozen=True)
class Rule:
    """
    Define an immutable trigger and its selected protection responses.

    :param name: Canonical rule name.
    :type name: str
    :param sensor: Sensor identity matched by the rule.
    :type sensor: str
    :param trigger: Canonical trigger description.
    :type trigger: str
    :param condition: Approval condition checked before raising an
        incident.
    :type condition: str
    :param action: Primary response for real or simulated incidents.
    :type action: str
    :param email: Whether email is selected as an additional response.
    :type email: bool
    :param grace_seconds: Integer defuse period from zero to 120
        seconds.
    :type grace_seconds: int
    :param webcam: Whether a webcam photo is selected as an additional
        response.
    :type webcam: bool
    """

    name: str = QT_TRANSLATE_NOOP("swiftGuard", "Unknown USB device")
    sensor: str = "USB"
    trigger: str = QT_TRANSLATE_NOOP("swiftGuard", "Device connected")
    condition: str = QT_TRANSLATE_NOOP("swiftGuard", "No matching approval")
    action: str = QT_TRANSLATE_NOOP("swiftGuard", "Hibernate")
    email: bool = False
    grace_seconds: int = 15
    webcam: bool = False

    def __post_init__(self) -> None:
        """
        Reject defuse periods that are not integers between zero and
        120.

        :raises ValueError: If the defuse period is invalid, including
            booleans.
        :return: None.
        :rtype: None
        """

        if (
            type(self.grace_seconds) is not int
            or not 0 <= self.grace_seconds <= 120
        ):
            raise ValueError("Defuse period must be between 0 and 120 seconds")


# Preserve legacy import paths for representations and pickle.
RuleChanges.__module__ = "core.protection.model"
Rule.__module__ = "core.protection.model"
