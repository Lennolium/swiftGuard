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
import sqlite3
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from threading import Condition, Thread
from threading import Event as ThreadEvent
from time import monotonic
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal

from core.storage.event_store import EventStore

if TYPE_CHECKING:
    from core.protection.model import Event

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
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


class HistoryWriter(QObject):
    """
    Own a bounded serial queue and a worker-owned SQLite connection.
    """

    failed = Signal(str)
    committed = Signal(int, object)
    stopped = Signal()
    CAPACITY = 1024
    DRAIN_SECONDS = 2.0

    def __init__(
        self, path: str | Path | None, history: list[tuple[int, Event]]
    ) -> None:
        """
        Prepare storage without sharing connections across threads.

        :param path: Persistent database or isolated memory storage.
        :type path: str or Path or None
        :param history: Persisted identities and snapshots from startup.
        :type history: list[tuple[int, Event]]
        :return: None.
        :rtype: None
        """

        super().__init__()
        self._path = path
        self._history = dict(history)
        self._condition = Condition()
        self._queue: deque[HistoryWrite] = deque()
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

    def start(self) -> None:
        """
        Start only after the owner has connected error notifications.

        :return: None.
        :rtype: None
        """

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

        failure = False
        with self._condition:
            if self._failed or self._closing:
                LOGGER.error("History write rejected: storage unavailable")
                return
            if len(self._queue) >= self.CAPACITY:
                self._failed = True
                self._queue.clear()
                failure = True
            else:
                self.idle.clear()
                self._queue.append(write)
            self._condition.notify()
        if failure:
            LOGGER.error("History queue capacity exceeded; history incomplete")
            self.failed.emit("queue_full")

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
            store = EventStore(self._path, enforce_age=self._path is not None)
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
                    if not self._retired:
                        self.committed.emit(
                            write.identifier, removed_snapshots
                        )
        except (
            OSError,
            sqlite3.Error,
            ValueError,
            TypeError,
            KeyError,
            OverflowError,
        ) as error:
            with self._condition:
                self._failed = True
                self._queue.clear()
            reason = type(error).__name__
            LOGGER.error(f"History persistence failed: reason={reason}")
            with self._condition:
                if not self._retired:
                    self.failed.emit(reason)
        finally:
            if store is not None:
                store.close()
            self.idle.set()
            with self._condition:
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
