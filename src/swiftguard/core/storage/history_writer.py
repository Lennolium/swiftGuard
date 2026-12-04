#!/usr/bin/env python3

"""
storage/history_writer.py: Serialize history writes off the Qt thread.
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
import atexit
import logging
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from threading import Condition, Thread
from threading import Event as ThreadEvent
from time import monotonic
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal

from core.config import MAX_GROUP_CHANGES
from core.storage.event_store import (
    HISTORY_ERRORS,
    MAX_PAYLOAD_BYTES,
    EventStore,
)

if TYPE_CHECKING:
    from core.protection.model import Event

LOGGER = logging.getLogger(__name__)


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


class HistoryWriter(QObject):
    """
    Own a bounded serial queue and a worker-owned SQLite connection.
    """

    failed = Signal(str)
    committed = Signal(int, object)
    stopped = Signal()
    CAPACITY = 1024
    # Allow for all 256 successive versions of one settings group.
    BYTE_BUDGET = 32 * 1024 * 1024
    DRAIN_SECONDS = 2.0

    def __init__(
        self,
        path: str | Path | None,
        history: list[tuple[int, Event]],
        *,
        encryption_key: bytes | None = None,
        identity: tuple[int, int] | None = None,
    ) -> None:
        """
        Prepare storage without sharing connections across threads.

        :param path: Persistent database or isolated memory storage.
        :type path: str or Path or None
        :param encryption_key: Required key for persistent history.
        :type encryption_key: bytes or None
        :param history: Persisted identities and snapshots from startup.
        :type history: list[tuple[int, Event]]
        :param identity: File verified and loaded by the session.
        :type identity: tuple[int, int] or None
        :return: None.
        :rtype: None
        """

        super().__init__()
        self._path = path
        self._encryption_key = encryption_key
        self._identity = identity
        self._history = dict(history)
        self._condition = Condition()
        self._queue: deque[HistoryWrite] = deque()
        self._queued_bytes = 0
        self._inflight_bytes = 0
        self._closing = False
        self._close_deadline = float("inf")
        self._failed = False
        self._retired = False
        self.idle = ThreadEvent()
        self.idle.set()
        self.finished = ThreadEvent()
        self.worker_thread = Thread(
            target=self._run, name="swiftGuard-history", daemon=True
        )

    def start(self, *, unavailable: bool = False) -> None:
        """
        Start only after the owner has connected error notifications.

        :param unavailable: Keep a failed startup database untouched.
        :type unavailable: bool
        :return: None.
        :rtype: None
        """

        if unavailable:
            self._failed = True
            self.finished.set()
            return
        atexit.register(self._finish_at_exit)
        self.worker_thread.start()

    def submit(self, write: HistoryWrite) -> None:
        """
        Queue immediately or expose a latched failure without blocking.

        :param write: Captured write ordered after previous submissions.
        :type write: HistoryWrite
        :return: None.
        :rtype: None
        """

        reason = ""
        with self._condition:
            if self._failed or self._closing:
                LOGGER.error("History write rejected: storage unavailable")
                return
            if len(self._queue) >= self.CAPACITY:
                reason = "queue_full"
            elif write.charge is None:
                reason = "snapshot_size"
            elif (
                self._queued_bytes + self._inflight_bytes + write.charge
                > self.BYTE_BUDGET
            ):
                reason = "queue_bytes"
            else:
                self.idle.clear()
                self._queue.append(write)
                self._queued_bytes += write.charge
            if reason:
                self._failed = True
                self._queue.clear()
                self._queued_bytes = 0
            self._condition.notify()
        if reason:
            LOGGER.error("History incomplete: %s", reason)
            self.failed.emit(reason)

    def close(self) -> None:
        """
        Request bounded best-effort draining without joining the worker.

        :return: None.
        :rtype: None
        """

        with self._condition:
            if self._closing:
                return
            self._closing = True
            self._close_deadline = monotonic() + self.DRAIN_SECONDS
            if not self.idle.is_set():
                LOGGER.warning(
                    "History still pending on exit; durability not guaranteed"
                )
            self._condition.notify()

    def _run(self) -> None:
        """
        Commit ordered snapshots and publish sanitized failures only.

        :return: None.
        :rtype: None
        """

        store: EventStore | None = None
        mapped = {identifier: identifier for identifier in self._history}
        snapshots = dict(self._history)
        try:
            store = EventStore(
                self._path,
                encryption_key=self._encryption_key,
                enforce_age=self._path is not None,
                identity=self._identity,
            )
            while True:
                with self._condition:
                    while (
                        not self._queue
                        and not self._closing
                        and not self._failed
                    ):
                        self.idle.set()
                        self._condition.wait()
                    if self._failed or (
                        self._closing
                        and (
                            not self._queue
                            or monotonic() >= self._close_deadline
                        )
                    ):
                        if self._queue:
                            LOGGER.error(
                                "History drain incomplete; queued writes lost"
                            )
                        break
                    write = self._queue.popleft()
                    assert write.charge is not None
                    self._queued_bytes -= write.charge
                    self._inflight_bytes = write.charge
                identifier, removed = store.save(
                    write.event,
                    pending=write.pending,
                    event_id=mapped.get(write.identifier),
                )
                mapped[write.identifier] = identifier
                snapshots[write.identifier] = write.event
                removed_set = set(removed)
                discarded = tuple(
                    key
                    for key, value in mapped.items()
                    if value in removed_set
                )
                removed_snapshots = tuple(
                    (key, snapshots.pop(key)) for key in discarded
                )
                for key in discarded:
                    del mapped[key]
                with self._condition:
                    self._inflight_bytes = 0
                    if not self._retired:
                        self.committed.emit(
                            write.identifier, removed_snapshots
                        )
        except HISTORY_ERRORS as error:
            with self._condition:
                first_failure = not self._failed
                self._failed = True
            reason = type(error).__name__
            LOGGER.error(f"History persistence failed: reason={reason}")
            with self._condition:
                if first_failure and not self._retired:
                    self.failed.emit(reason)
        finally:
            if store is not None:
                store.close()
            self.idle.set()
            with self._condition:
                self._queue.clear()
                self._queued_bytes = self._inflight_bytes = 0
                if not self._retired:
                    self.stopped.emit()
            self.finished.set()
            atexit.unregister(self._finish_at_exit)

    def _finish_at_exit(self) -> None:
        """
        Retire Qt notifications before bounded exit-only draining.

        :return: None.
        :rtype: None
        """

        with self._condition:
            self._retired = True
        self.close()
        self.worker_thread.join(timeout=self.DRAIN_SECONDS)
        if self.worker_thread.is_alive():
            LOGGER.error(
                "History worker did not finish before interpreter shutdown; "
                "durability not guaranteed"
            )
