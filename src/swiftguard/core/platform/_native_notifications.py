#!/usr/bin/env python3

"""
platform/_native_notifications.py: Queue native events on Qt.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import logging
import threading
from collections import deque
from collections.abc import Callable
from typing import Generic, Literal, TypeVar

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot
from PySide6.QtGui import QGuiApplication

_T = TypeVar("_T")
_LOGGER = logging.getLogger(__name__)
_LIMIT = 4096


def require_cocoa() -> None:
    """
    Require the GUI thread and its Cocoa run loop.

    :return: None.
    :rtype: None
    """

    app = QGuiApplication.instance()
    if (
        not isinstance(app, QGuiApplication)
        or app.platformName() != "cocoa"
        or QThread.currentThread() != app.thread()
    ):
        raise RuntimeError("Cocoa GUI run loop unavailable")


class Delivery(QObject, Generic[_T]):
    """
    Bound and serialize native events onto the owning Qt thread.
    """

    _ready = Signal()

    def __init__(
        self,
        changed: Callable[[_T], None],
        failed: Callable[[], None],
    ) -> None:
        """
        Prepare bounded delivery on the current Qt thread.

        :param changed: Consume captured events.
        :type changed: Callable[[_T], None]
        :param failed: Handle delivery or subscription failure.
        :type failed: Callable[[], None]
        :return: None.
        :rtype: None
        """

        super().__init__()
        self._changed = changed
        self._failed = failed
        self._lock = threading.Lock()
        self._queue: deque[_T] = deque()
        self._active = False
        self._broken = False
        self._scheduled = False
        self._ready.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    def start(self) -> None:
        """
        Enable delivery before native registration can call back.

        :return: None.
        :rtype: None
        """

        if self.thread() != QThread.currentThread():
            raise RuntimeError("Notifications used from the wrong thread")
        with self._lock:
            if self._active:
                raise RuntimeError("Notifications already started")
            self._active = True
            self._broken = False

    def valid(self) -> bool:
        """
        Return whether delivery is active and has not failed.

        :return: Whether delivery is active and healthy.
        :rtype: bool
        """

        with self._lock:
            return self._active and not self._broken

    def stop(self) -> None:
        """
        Retire queued and future events.

        :return: None.
        :rtype: None
        """

        if self.thread() != QThread.currentThread():
            raise RuntimeError("Notifications used from the wrong thread")
        with self._lock:
            self._active = False
            self._queue.clear()
            self._broken = False
            self._scheduled = False

    def put(
        self,
        value: _T,
    ) -> None:
        """
        Queue a captured event without calling application code.

        :param value: Captured event to enqueue.
        :type value: _T
        :return: None.
        :rtype: None
        """

        with self._lock:
            if not self._active or self._broken:
                return
            if len(self._queue) >= _LIMIT:
                self._queue.clear()
                self._broken = True
            else:
                self._queue.append(value)
            self._schedule()

    def fail(self) -> None:
        """
        Queue one failure and reject subsequent native events.

        :return: None.
        :rtype: None
        """

        with self._lock:
            if not self._active or self._broken:
                return
            self._broken = True
            self._schedule()

    def _schedule(self) -> None:
        """
        Schedule queued delivery while holding the lock.

        :return: None.
        :rtype: None
        """

        if not self._scheduled:
            self._scheduled = True
            self._ready.emit()

    @Slot()
    def _deliver(self) -> None:
        """
        Deliver queued notifications on the owner thread.

        :return: None.
        :rtype: None
        """

        while True:
            item: tuple[Literal[True], _T] | tuple[Literal[False], None]
            with self._lock:
                if not self._active:
                    return
                if self._queue:
                    item = (True, self._queue.popleft())
                elif self._broken:
                    self._scheduled = False
                    item = (False, None)
                else:
                    self._scheduled = False
                    return
            if not item[0]:
                try:
                    self._failed()
                except Exception as error:  # noqa: BLE001
                    _LOGGER.error(
                        "Notification delivery failed: %s",
                        type(error).__name__,
                    )
                return
            try:
                self._changed(item[1])
            except Exception as error:  # noqa: BLE001
                _LOGGER.error(
                    "Notification delivery failed: %s", type(error).__name__
                )
                self.fail()
