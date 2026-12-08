#!/usr/bin/env python3

"""
protection/incident_records.py: Define immutable incident records and
their lifecycle vocabulary.

Lifecycle behavior remains owned by the incident coordinator.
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
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from core.protection.events import Event
    from core.protection.rules import Rule

Operation = Literal[
    "defuse",
    "acknowledge",
    "open",
    "quit",
    "toggle_protection",
    "pause",
    "hotkey_pause",
    "sensor",
]
Phase = Literal["idle", "countdown", "expired", "defused", "acknowledged"]
Transition = Literal["started", "expired", "defused"]


@dataclass(frozen=True)
class Incident:
    """
    Preserve the original trigger and selected rule for one lifetime.

    :param identifier: Unique identity, never reused for a new incident.
    :type identifier: str
    :param event: Immutable timestamped trigger and observed context.
    :type event: Event
    :param rule: Verified rule captured when the incident began.
    :type rule: Rule
    :param simulation: Whether the trigger was explicitly simulated.
    :type simulation: bool
    """

    identifier: str
    event: Event
    rule: Rule
    simulation: bool


@dataclass(frozen=True)
class ResponseRequest:
    """
    Distinguish countdown expiry from an executed local response.

    :param incident: Original incident whose countdown expired.
    :type incident: Incident
    :param requested_at: Time of the one-shot expiry transition.
    :type requested_at: datetime
    :param execution: A request is not confirmation of execution.
    :type execution: Literal["requested"]
    :param shred_paths: Immutable targets selected at incident start.
    :type shred_paths: tuple[str, ...]
    :param shred_enabled: Whether this incident selected shredding.
    :type shred_enabled: bool
    :param live_test: Session consent for real developer actions.
    :type live_test: bool
    :param shred_force: Captured consent to force-close user apps.
    :type shred_force: bool
    """

    incident: Incident
    requested_at: datetime
    execution: Literal["requested"] = "requested"
    shred_paths: tuple[str, ...] = ()
    shred_enabled: bool = False
    live_test: bool = False
    shred_force: bool = False


# Keep import, repr, and pickle paths stable for existing records.
Incident.__module__ = "core.protection.incident"
ResponseRequest.__module__ = "core.protection.incident"
