#!/usr/bin/env python3

"""
storage/event_codec.py: Encode and validate canonical event snapshots.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import json
from collections.abc import Mapping
from datetime import datetime
from typing import cast

from core.config import MAX_GROUP_CHANGES
from core.protection.events import Event
from core.protection.rules import Rule

MAX_PAYLOAD_BYTES = 64 * 1024


def _mapping(value: object) -> Mapping[str, object]:
    """
    Validate a decoded JSON object without accepting arbitrary payload
    types.

    :param value: Decoded JSON value.
    :type value: object
    :raises ValueError: If the value is not a string-keyed object.
    :return: Validated object.
    :rtype: Mapping[str, object]
    """

    if not isinstance(value, dict) or not all(
        isinstance(key, str) for key in value
    ):
        raise ValueError("Invalid history object")
    return cast("dict[str, object]", value)


def _string(value: object) -> str:
    """
    Require a string in a history snapshot.

    :param value: Decoded field value.
    :type value: object
    :raises TypeError: If the field is not a string.
    :return: Validated string.
    :rtype: str
    """

    if not isinstance(value, str):
        raise TypeError("Invalid history string")
    return value


def _boolean(value: object) -> bool:
    """
    Require a boolean in a history snapshot.

    :param value: Decoded field value.
    :type value: object
    :raises TypeError: If the field is not a boolean.
    :return: Validated boolean.
    :rtype: bool
    """

    if not isinstance(value, bool):
        raise TypeError("Invalid history boolean")
    return value


def _time(value: object) -> datetime:
    """
    Decode the model's local, timezone-naive timestamps.

    :param value: ISO-formatted local timestamp.
    :type value: object
    :raises ValueError: If the timestamp is invalid or timezone-aware.
    :return: Local timestamp.
    :rtype: datetime
    """

    result = datetime.fromisoformat(_string(value))
    if result.tzinfo is not None:
        raise ValueError("History timestamps must use local model time")
    return result


def _encode(event: Event) -> str:
    """
    Serialize only canonical event and rule fields, never mail
    credentials.

    :param event: Immutable event snapshot.
    :type event: Event
    :raises ValueError: If a settings group exceeds its supported bound.
    :return: Canonical JSON snapshot.
    :rtype: str
    """

    if len(event.changes) > MAX_GROUP_CHANGES:
        raise ValueError("History settings group exceeds 256 changes")
    rule = event.rule
    payload: dict[str, object] = {
        "time": event.time.isoformat(),
        "title": event.title,
        "detail": event.detail,
        "sensor": event.sensor,
        "result": event.result,
        "alert": event.alert,
        "rule": None
        if rule is None
        else {
            "name": rule.name,
            "sensor": rule.sensor,
            "trigger": rule.trigger,
            "condition": rule.condition,
            "action": rule.action,
            "email": rule.email,
            "grace_seconds": rule.grace_seconds,
            "webcam": rule.webcam,
        },
        "armed": event.armed,
        "monitored": event.monitored,
        "device": event.device,
        "category": event.category,
        "end_time": event.end_time.isoformat() if event.end_time else None,
        "changes": [
            [time.isoformat(), field, value]
            for time, field, value in event.changes
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise ValueError("History event exceeds its byte budget")
    return encoded


def _decode_rule(raw_rule: object) -> Rule | None:
    """
    Restore an optional rule before validating history changes.

    :param raw_rule: Decoded rule field.
    :type raw_rule: object
    :return: Validated rule or None.
    :rtype: Rule or None
    """

    if raw_rule is None:
        return None
    values = _mapping(raw_rule)
    seconds = values["grace_seconds"]
    if type(seconds) is not int:
        raise ValueError("Invalid history defuse period")
    return Rule(
        name=_string(values["name"]),
        sensor=_string(values["sensor"]),
        trigger=_string(values["trigger"]),
        condition=_string(values["condition"]),
        action=_string(values["action"]),
        email=_boolean(values["email"]),
        grace_seconds=seconds,
        webcam=_boolean(values["webcam"]),
    )


def _decode_changes(
    raw_changes: object,
) -> tuple[tuple[datetime, str, str], ...]:
    """
    Validate bounded, ordered history setting changes.

    :param raw_changes: Decoded change entries.
    :type raw_changes: object
    :return: Validated changes in their original order.
    :rtype: tuple[tuple[datetime, str, str], ...]
    """

    if (
        not isinstance(raw_changes, list)
        or len(raw_changes) > MAX_GROUP_CHANGES
    ):
        raise ValueError("Invalid history settings changes")
    changes: list[tuple[datetime, str, str]] = []
    for raw_change in raw_changes:
        if not isinstance(raw_change, list) or len(raw_change) != 3:
            raise ValueError("Invalid history settings change")
        changes.append(
            (
                _time(raw_change[0]),
                _string(raw_change[1]),
                _string(raw_change[2]),
            )
        )
    return tuple(changes)


def _decode(payload: str) -> Event:
    """
    Restore and validate an event snapshot from the versioned schema.

    :param payload: Serialized event JSON.
    :type payload: str
    :raises ValueError: If snapshot fields are malformed.
    :raises KeyError: If required snapshot fields are absent.
    :return: Immutable restored event.
    :rtype: Event
    """

    if (
        not isinstance(payload, str)
        or len(payload.encode("utf-8")) > MAX_PAYLOAD_BYTES
    ):
        raise ValueError("Invalid history payload type or size")
    fields = _mapping(cast("object", json.loads(payload)))
    rule = _decode_rule(fields["rule"])
    changes = _decode_changes(fields["changes"])
    return Event(
        time=_time(fields["time"]),
        title=_string(fields["title"]),
        detail=_string(fields["detail"]),
        sensor=_string(fields["sensor"]),
        result=_string(fields["result"]),
        alert=_boolean(fields["alert"]),
        rule=rule,
        armed=None if fields["armed"] is None else _boolean(fields["armed"]),
        monitored=None
        if fields["monitored"] is None
        else _boolean(fields["monitored"]),
        device=None if fields["device"] is None else _string(fields["device"]),
        category=None
        if fields["category"] is None
        else _string(fields["category"]),
        end_time=None
        if fields["end_time"] is None
        else _time(fields["end_time"]),
        changes=changes,
    )
