#!/usr/bin/env python3

"""
storage/event_store.py: Retain bounded, private event history in
SQLite.

Keep at most 5,000 events from the past 30 days, without a separate
archive. Each grouped event contains at most 256 changes; a full group
starts a new row. Pending incidents keep one extra snapshot until
recovery records interruption. Database, schema, serialization, and
permission errors propagate to the caller.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

# Imports.
import json
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast
from weakref import finalize

import apsw

from core.config import MAX_AGE, MAX_EVENTS, MAX_GROUP_CHANGES
from core.storage.history_file import open_history

if TYPE_CHECKING:
    from core.protection.model import Event, Rule

    QT_TRANSLATE_NOOP: Callable[[str, str], str]
else:
    from PySide6.QtCore import QT_TRANSLATE_NOOP

SCHEMA_VERSION = 1
MAX_PAYLOAD_BYTES = 64 * 1024
HISTORY_ERRORS = (
    OSError,
    apsw.Error,
    ValueError,
    TypeError,
    KeyError,
    OverflowError,
    RecursionError,
)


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

    from core.protection.model import Rule as HistoryRule

    if raw_rule is None:
        return None
    values = _mapping(raw_rule)
    seconds = values["grace_seconds"]
    if type(seconds) is not int:
        raise ValueError("Invalid history defuse period")
    return HistoryRule(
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

    from core.protection.model import Event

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


class EventStore:
    """
    Own one SQLite connection with immediate writes and indexed
    retention.

    :param database_path: Private local database path, or isolated
        memory storage.
    :type database_path: str or Path or None
    """

    def __init__(
        self,
        database_path: str | Path | None = None,
        *,
        encryption_key: bytes | None = None,
        enforce_age: bool = True,
        identity: tuple[int, int] | None = None,
    ) -> None:
        """
        Open a private database and validate or initialize schema
        version one.

        :param database_path: Database file; ``None`` creates isolated
            memory storage.
        :type database_path: str or Path or None
        :param encryption_key: Required purpose-derived key for
            persistent databases.
        :type encryption_key: bytes or None
        :param enforce_age: Apply the 30-day cutoff; disable only for
            synthetic in-memory model fixtures with arbitrary test
            clocks.
        :type enforce_age: bool
        :param identity: Required on-disk identity when reopening.
        :type identity: tuple[int, int] or None
        :raises OSError: If private storage cannot be prepared.
        :raises apsw.Error: If storage is invalid or inaccessible.
        :raises ValueError: If the schema version is unsupported.
        :return: None.
        :rtype: None
        """

        self.enforce_age = enforce_age
        self.identity: tuple[int, int] | None = None
        if database_path is None:
            self.connection = apsw.Connection(":memory:", statementcachesize=0)
        else:
            if encryption_key is None:
                raise ValueError(
                    "Persistent history requires an encryption key"
                )
            self.connection, self.identity = open_history(
                Path(database_path), identity, encryption_key
            )
        self._finalizer = finalize(self, self.connection.close)
        self._finalizer.atexit = False
        try:
            # SQLite limits the whole row, including the search copy.
            self.connection.limit(
                apsw.SQLITE_LIMIT_LENGTH, 5 * MAX_PAYLOAD_BYTES
            )
            if (
                self.connection.limit(apsw.SQLITE_LIMIT_LENGTH, -1)
                != 5 * MAX_PAYLOAD_BYTES
            ):
                raise ValueError("History row size limit was not applied")
            self.connection.pragma("trusted_schema", False)
            self.connection.pragma("secure_delete", True)
            self.connection.pragma("journal_mode", "DELETE")
            with self.connection:
                version = self.connection.pragma("user_version")
                if version not in (0, SCHEMA_VERSION):
                    raise ValueError(
                        f"Unsupported history schema version: {version}"
                    )
                if version == 0:
                    tables = self.connection.execute(
                        "SELECT 1 FROM sqlite_master "
                        "WHERE type = 'table' LIMIT 1"
                    ).fetchone()
                    if tables:
                        raise ValueError(
                            "Unversioned history schema is not supported"
                        )
                    self.connection.execute(
                        "CREATE TABLE events ("
                        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                        "created_at REAL NOT NULL, "
                        "search_text TEXT NOT NULL, payload TEXT NOT NULL)"
                    )
                    self.connection.execute(
                        "CREATE INDEX events_created_at ON events(created_at)"
                    )
                    self.connection.execute(
                        "CREATE TABLE pending_alarm ("
                        "id INTEGER PRIMARY KEY CHECK (id = 1), "
                        "payload TEXT NOT NULL)"
                    )
                    self.connection.pragma("user_version", SCHEMA_VERSION)
        except (OSError, apsw.Error, ValueError):
            self.connection.close()
            raise

    def _prune(
        self, now: datetime, *, report: bool = False
    ) -> tuple[int, ...]:
        """
        Delete expired rows and rows outside the newest 5,000 in this
        transaction.

        :param now: Current local time for the age cutoff.
        :type now: datetime
        :param report: Return IDs only for a bounded live-writer update.
        :type report: bool
        :return: Identifiers removed from history.
        :rtype: tuple[int, ...]
        """

        cutoff = (now - MAX_AGE).timestamp()
        # A normal transaction adds at most one row before pruning.
        if (
            self.connection.execute(
                "SELECT 1 FROM events LIMIT 1 OFFSET ?", (MAX_EVENTS + 1,)
            ).fetchone()
            is not None
        ):
            raise ValueError("Unexpected history growth")
        removed: list[int] = []
        if self.enforce_age:
            if report:
                removed.extend(
                    row[0]
                    for row in self.connection.execute(
                        "SELECT id FROM events WHERE created_at < ?",
                        (cutoff,),
                    )
                )
            self.connection.execute(
                "DELETE FROM events WHERE created_at < ?", (cutoff,)
            )
        boundary = self.connection.execute(
            "SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?",
            (MAX_EVENTS,),
        ).fetchone()
        if boundary is not None:
            if report:
                removed.extend(
                    row[0]
                    for row in self.connection.execute(
                        "SELECT id FROM events WHERE id <= ?",
                        (boundary[0],),
                    )
                )
            self.connection.execute(
                "DELETE FROM events WHERE id <= ?", (boundary[0],)
            )
        return tuple(removed)

    def load(
        self, search: str = "", limit: int = MAX_EVENTS
    ) -> list[tuple[int, Event]]:
        """
        Read bounded canonical history, optionally searching without UI
        rebuilding.

        Apply retention on every read. Search uses literal Unicode
        casefolded text, not SQL wildcard interpolation; time and count
        pruning use indexes.

        :param search: Canonical title, details, result, device or rule
            text.
        :type search: str
        :param limit: Maximum returned rows, between zero and 5,000.
        :type limit: int
        :raises ValueError: If the requested bound is invalid.
        :return: Oldest-first identifiers and snapshots from the newest
            matches.
        :rtype: list[tuple[int, Event]]
        """

        if not 0 <= limit <= MAX_EVENTS:
            raise ValueError(
                "History query limit must be between zero and 5000"
            )
        with self.connection:
            self._prune(datetime.now())
            result = self._read(search, limit)
        return result

    def _read(self, search: str, limit: int) -> list[tuple[int, Event]]:
        """
        Decode the newest matches one bounded payload at a time.

        :param search: Literal search text, or empty for all events.
        :type search: str
        :param limit: Validated row limit.
        :type limit: int
        :return: Oldest-first retained snapshots.
        :rtype: list[tuple[int, Event]]
        """

        rows = self.connection.execute(
            "SELECT id, payload FROM events WHERE instr(search_text, ?) > 0 "
            "ORDER BY id DESC LIMIT ?",
            (search.casefold(), limit),
        )
        events = [
            (int(identifier), _decode(payload)) for identifier, payload in rows
        ]
        events.reverse()
        return events

    def save(
        self,
        event: Event,
        pending: Event | None,
        event_id: int | None = None,
    ) -> tuple[int, tuple[int, ...]]:
        """
        Atomically append or replace history, pending state, and
        retention.

        :param event: Complete event snapshot to commit.
        :type event: Event
        :param pending: Original active incident snapshot, or no active
            incident.
        :type pending: Event or None
        :param event_id: Existing grouped row to replace; otherwise
            append a row.
        :type event_id: int or None
        :raises ValueError: If replacement does not identify an existing
            row.
        :return: Saved identifier and identifiers removed by retention.
        :rtype: tuple[int, tuple[int, ...]]
        """

        payload = _encode(event)
        pending_payload = _encode(pending) if pending else None
        search_text = payload.casefold()
        with self.connection:
            if event_id is None:
                self.connection.execute(
                    "INSERT INTO events(created_at, search_text, payload) "
                    "VALUES (?, ?, ?)",
                    (event.time.timestamp(), search_text, payload),
                )
                identifier = self.connection.last_insert_rowid()
                if identifier <= 0:
                    raise apsw.Error("History insert has no row ID")
            else:
                identifier = event_id
                self.connection.execute(
                    "UPDATE events SET created_at = ?, "
                    "search_text = ?, payload = ? "
                    "WHERE id = ?",
                    (event.time.timestamp(), search_text, payload, identifier),
                )
                if self.connection.changes() != 1:
                    raise ValueError("History group no longer exists")
            if pending_payload is None:
                self.connection.execute("DELETE FROM pending_alarm")
            else:
                self.connection.execute(
                    "INSERT INTO pending_alarm(id, payload) VALUES (1, ?) "
                    "ON CONFLICT(id) DO UPDATE SET payload = excluded.payload",
                    (pending_payload,),
                )
            removed = self._prune(datetime.now(), report=True)
        return identifier, removed

    def recover_pending(self) -> list[tuple[int, Event]]:
        """
        Record interruption once, atomically clearing an unfinished
        incident.

        Never restart countdowns or invent defusal, timeout, or response
        outcomes. Preserve the original rule, sensor, monitoring, and
        device context.

        :return: Validated history from the same recovery transaction.
        :rtype: list[tuple[int, Event]]
        """

        self.connection.execute("BEGIN IMMEDIATE")
        try:
            row = self.connection.execute(
                "SELECT payload FROM pending_alarm WHERE id = 1"
            ).fetchone()
            if row is not None:
                pending = _decode(row[0])
                event = replace(
                    pending,
                    time=datetime.now(),
                    title=QT_TRANSLATE_NOOP(
                        "swiftGuard", "Incident interrupted"
                    ),
                    detail=(
                        f"{pending.time.isoformat()} · "
                        f"{pending.title} · {pending.detail}"
                    ),
                    result=QT_TRANSLATE_NOOP(
                        "swiftGuard",
                        "Interrupted · application stopped before resolution",
                    ),
                    alert=True,
                )
                self.connection.execute(
                    "INSERT INTO events(created_at, search_text, payload) "
                    "VALUES (?, ?, ?)",
                    (
                        event.time.timestamp(),
                        _encode(event).casefold(),
                        _encode(event),
                    ),
                )
                self.connection.execute("DELETE FROM pending_alarm")
            self._prune(datetime.now())
            result = self._read("", MAX_EVENTS)
            self.connection.execute("COMMIT")
            return result
        except BaseException:
            if self.connection.in_transaction:
                self.connection.execute("ROLLBACK")
            raise

    def close(self) -> None:
        """
        Release the repository connection without resolving pending
        incidents.

        :return: None.
        :rtype: None
        """

        self._finalizer()
