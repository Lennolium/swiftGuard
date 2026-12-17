#!/usr/bin/env python3

"""
storage/history_writer.py: Serialize history writes off the Qt thread.

Keep queue accounting, synchronization and worker lifetime together.
Snapshot capture and sizing live in history_snapshot.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import atexit
import logging
from collections import deque
from pathlib import Path
from threading import Condition, Thread
from threading import Event as ThreadEvent
from time import monotonic
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal

from core.storage.event_store import (
    HISTORY_ERRORS,
    EventStore,
)
from core.storage.history_snapshot import (
    HistoryWrite as HistoryWrite,  # noqa: PLC0414
)
from core.storage.history_snapshot import (
    _snapshot_charge as _snapshot_charge,  # noqa: PLC0414
)
from core.storage.history_snapshot import (
    _snapshot_text as _snapshot_text,  # noqa: PLC0414
)

if TYPE_CHECKING:
    from core.protection.model import Event

LOGGER = logging.getLogger(__name__)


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
        self._queue: deque[tuple[HistoryWrite, int]] = deque()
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

    def start(
        self,
        *,
        unavailable: bool = False,
    ) -> None:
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

    def submit(
        self,
        write: HistoryWrite,
    ) -> None:
        """
        Queue immediately or expose a latched failure without blocking.

        :param write: Captured write ordered after previous submissions.
        :type write: HistoryWrite
        :return: None.
        :rtype: None
        """

        reason = ""
        charge = write.charge
        with self._condition:
            if self._failed or self._closing:
                LOGGER.error("History write rejected: storage unavailable")
                return
            if len(self._queue) >= self.CAPACITY:
                reason = "queue_full"
            elif charge is None:
                reason = "snapshot_size"
            elif (
                self._queued_bytes + self._inflight_bytes + charge
                > self.BYTE_BUDGET
            ):
                reason = "queue_bytes"
            else:
                self.idle.clear()
                self._queue.append((write, charge))
                self._queued_bytes += charge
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
                    write, charge = self._queue.popleft()
                    self._queued_bytes -= charge
                    self._inflight_bytes = charge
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
