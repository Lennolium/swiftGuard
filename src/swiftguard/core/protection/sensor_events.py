#!/usr/bin/env python3

"""
protection/sensor_events.py: Manage sensor subscriptions and fallback.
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
from collections.abc import Callable
from time import monotonic
from typing import Protocol

import objc
from PySide6.QtCore import QObject, Qt, QTimer, Signal

from core.platform.clock import continuous_monotonic

LOGGER = logging.getLogger(__name__)


class EventSource(Protocol):
    """
    Describe a retained platform event subscription.
    """

    def start(self) -> None:
        """
        Register the event source.

        :return: None.
        :rtype: None
        """

        ...

    def stop(self) -> None:
        """
        Release the event source.

        :return: None.
        :rtype: None
        """

        ...

    def valid(self) -> bool:
        """
        Check whether the registration remains usable.

        :return: Whether the subscription is valid.
        :rtype: bool
        """

        ...


class SensorEvents(QObject):
    """
    Own one event subscription and retain its fast polling fallback.
    """

    degraded = Signal()
    _changed = Signal(int, object)
    _failed = Signal(int)

    def __init__(
        self,
        parent: QObject,
        sensor: str,
        poll: QTimer,
        fallback_ms: int,
        create: Callable[
            [Callable[..., None], Callable[[], None]], EventSource
        ],
        changed: Callable[[tuple[object, ...]], None],
    ) -> None:
        """
        Prepare inert, generation-bound subscription management.

        :param parent: Owner responsible for this subscription.
        :type parent: QObject
        :param sensor: Nonsecret sensor name for diagnostics.
        :type sensor: str
        :param poll: Existing acquisition timer.
        :type poll: QTimer
        :param fallback_ms: Original fast polling interval.
        :type fallback_ms: int
        :param create: Construct a native source for one generation.
        :type create: Callable
        :param changed: Deliver a current-generation event.
        :type changed: Callable
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self._sensor = sensor
        self._poll = poll
        self._fallback_ms = fallback_ms
        self._create = create
        self._deliver = changed
        self._source: EventSource | None = None
        self._generation = 0
        self._running = False
        self._awake_at = 0.0
        self._continuous_at = 0.0
        self._watch = QTimer(self)
        self._watch.setInterval(5000)
        self._watch.timeout.connect(self._check_wake)
        self._changed.connect(
            self._on_changed, Qt.ConnectionType.QueuedConnection
        )
        self._failed.connect(
            self._on_failed, Qt.ConnectionType.QueuedConnection
        )

    @property
    def active(self) -> bool:
        """
        Report whether an event subscription is currently retained.

        :return: Whether native notifications are active.
        :rtype: bool
        """

        return self._running and self._source is not None

    def start(self) -> None:
        """
        Arm notifications before the owner requests its baseline.

        :return: None.
        :rtype: None
        """

        if self._running:
            return
        self._running = True
        self._awake_at = monotonic()
        self._continuous_at = continuous_monotonic()
        self._subscribe()
        self._watch.start()

    def _subscribe(self) -> None:
        """
        Install a source or restore the original polling interval.

        :return: None.
        :rtype: None
        """

        self._generation += 1
        generation = self._generation
        try:
            source = self._create(
                lambda *args: self._changed.emit(generation, args),
                lambda: self._failed.emit(generation),
            )
            self._source = source
            source.start()
        except (
            RuntimeError,
            OSError,
            ValueError,
            AttributeError,
            ImportError,
            TypeError,
            KeyError,
            objc.error,
        ) as error:
            LOGGER.warning(
                "%s notifications unavailable: %s",
                self._sensor,
                type(error).__name__,
            )
            self._fallback()
        else:
            self._poll.setInterval(120_000)

    def _fallback(self) -> None:
        """
        Retire a failed source and expose the fast polling fallback.

        :return: None.
        :rtype: None
        """

        self._generation += 1
        source, self._source = self._source, None
        if source is not None:
            source.stop()
        self._poll.setInterval(self._fallback_ms)
        self.degraded.emit()

    def _on_changed(
        self,
        generation: int,
        args: tuple[object, ...],
    ) -> None:
        """
        Ignore callbacks from retired sources.

        :param generation: Subscription generation.
        :type generation: int
        :param args: Native event data.
        :type args: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        if (
            self._running
            and self._source is not None
            and generation == self._generation
        ):
            self._deliver(args)

    def _on_failed(
        self,
        generation: int,
    ) -> None:
        """
        Switch to fast polling after a subscription failure.

        :param generation: Subscription generation.
        :type generation: int
        :return: None.
        :rtype: None
        """

        if (
            self._running
            and self._source is not None
            and generation == self._generation
        ):
            LOGGER.warning(
                "%s notifications failed; using polling", self._sensor
            )
            self._fallback()
            self._deliver(())

    def _check_wake(self) -> None:
        """
        Re-register and reconcile after detected sleep or invalidation.

        :return: None.
        :rtype: None
        """

        awake = monotonic()
        continuous = continuous_monotonic()
        slept = (continuous - self._continuous_at) - (awake - self._awake_at)
        self._awake_at, self._continuous_at = awake, continuous
        if not self._running:
            return
        try:
            invalid = self._source is not None and not self._source.valid()
        except (RuntimeError, OSError, ValueError, objc.error) as error:
            LOGGER.warning(
                "%s notification check failed: %s",
                self._sensor,
                type(error).__name__,
            )
            invalid = True
        if invalid:
            LOGGER.warning(
                "%s notification subscription invalid", self._sensor
            )
            self._fallback()
            self._deliver(())
            return
        if slept < 2:
            return
        if self._source is not None:
            self._generation += 1
            self._source.stop()
            self._source = None
            self._subscribe()
        self._deliver(())

    def stop(self) -> None:
        """
        Retire native callbacks and stop the lifecycle watcher.

        :return: None.
        :rtype: None
        """

        self._running = False
        self._generation += 1
        self._watch.stop()
        source, self._source = self._source, None
        if source is not None:
            source.stop()
        self._poll.setInterval(self._fallback_ms)
