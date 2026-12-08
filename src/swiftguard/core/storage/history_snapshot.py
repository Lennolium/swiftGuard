#!/usr/bin/env python3

"""
storage/history_snapshot.py: Capture and account for immutable writes.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.config import MAX_GROUP_CHANGES
from core.storage.event_store import MAX_PAYLOAD_BYTES

if TYPE_CHECKING:
    from core.protection.model import Event


def _snapshot_text(event: Event) -> Iterator[str]:
    """
    Visit variable-sized strings without allocating a serialized copy.

    :param event: Immutable snapshot to account for.
    :type event: Event
    :return: Text retained by the event, rule and grouped edits.
    :rtype: Iterator[str]
    """

    yield from (
        event.title,
        event.detail,
        event.sensor,
        event.result,
        event.device or "",
        event.category or "",
    )
    if event.rule is not None:
        rule = event.rule
        yield from (
            rule.name,
            rule.sensor,
            rule.trigger,
            rule.condition,
            rule.action,
        )
    for _, name, value in event.changes:
        yield name
        yield value


def _snapshot_charge(event: Event) -> int | None:
    """
    Bound raw text before enqueue and charge conservatively for RAM.

    :param event: Snapshot whose immutable objects would be retained.
    :type event: Event
    :return: Accounting bytes, or None for inadmissible input.
    :rtype: int or None
    """

    if len(event.changes) > MAX_GROUP_CHANGES:
        return None
    remaining = MAX_PAYLOAD_BYTES
    # Allow for job, dataclasses, timestamps, tuples and string headers.
    charge = 2048 + 512 * len(event.changes)
    for text in _snapshot_text(event):
        length = len(text)
        if length > remaining:
            return None
        try:
            remaining -= (
                length if text.isascii() else len(text.encode("utf-8"))
            )
        except UnicodeEncodeError:
            return None
        if remaining < 0:
            return None
        charge += 4 * length
    return charge


@dataclass(frozen=True, slots=True)
class HistoryWrite:
    """
    Capture a logical row and immutable incident state for one commit.

    :param identifier: UI-owned stable row identity.
    :type identifier: int
    :param event: Immutable history snapshot.
    :type event: Event
    :param pending: Original pending incident or resolved state.
    :type pending: Event or None
    """

    identifier: int
    event: Event
    pending: Event | None
    event_charge: int | None = field(init=False)
    charge: int | None = field(init=False)

    def __post_init__(self) -> None:
        """
        Capture both snapshot costs before entering the worker lock.

        :return: None.
        :rtype: None
        """

        event = _snapshot_charge(self.event)
        pending = (
            _snapshot_charge(self.pending)
            if self.pending is not None and self.pending is not self.event
            else 0
        )
        object.__setattr__(self, "event_charge", event)
        object.__setattr__(
            self,
            "charge",
            None if event is None or pending is None else event + pending,
        )
