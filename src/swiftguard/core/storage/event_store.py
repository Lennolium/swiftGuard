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

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING
from weakref import finalize

import apsw

import core.storage.event_codec as _event_codec
from core.config import MAX_AGE, MAX_EVENTS
from core.storage.history_file import open_history

if TYPE_CHECKING:
    from core.protection.model import Event

    QT_TRANSLATE_NOOP: Callable[[str, str], str]
else:
    from PySide6.QtCore import QT_TRANSLATE_NOOP

SCHEMA_VERSION = 1
MAX_PAYLOAD_BYTES = _event_codec.MAX_PAYLOAD_BYTES
_boolean = _event_codec._boolean
_decode = _event_codec._decode
_decode_changes = _event_codec._decode_changes
_decode_rule = _event_codec._decode_rule
_encode = _event_codec._encode
_mapping = _event_codec._mapping
_string = _event_codec._string
_time = _event_codec._time
HISTORY_ERRORS = (
    OSError,
    apsw.Error,
    ValueError,
    TypeError,
    KeyError,
    OverflowError,
    RecursionError,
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
        self,
        now: datetime,
        *,
        report: bool = False,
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
        self,
        search: str = "",
        limit: int = MAX_EVENTS,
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

    def _read(
        self,
        search: str,
        limit: int,
    ) -> list[tuple[int, Event]]:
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
                        (payload := _encode(event)).casefold(),
                        payload,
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
