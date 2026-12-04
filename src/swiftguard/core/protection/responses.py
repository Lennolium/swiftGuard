#!/usr/bin/env python3

"""
protection/responses.py: Gate asynchronous local response execution.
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
import logging
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from typing import Literal, Protocol

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot

from core.protection.incident import Incident, ResponseRequest

LOGGER = logging.getLogger(__name__)
Status = Literal[
    "requested",
    "executed",
    "failed",
    "unavailable",
    "simulated",
    "submitted",
    "unknown",
    "skipped",
]
Reason = Literal[
    "pending",
    "confirmed",
    "not_connected",
    "simulation",
    "timeout",
    "adapter_error",
    "superseded",
    "invalid_result",
    "accepted",
    "uncertain",
    "denied",
    "unsupported",
    "log_only",
    "empty_selection",
    "missing_targets",
    "io_error",
    "busy",
    "capacity",
]
_TERMINAL_REPLIES: dict[tuple[str, str], tuple[Status, Reason]] = {
    ("unavailable", "not_connected"): ("unavailable", "not_connected"),
    ("failed", "adapter_error"): ("failed", "adapter_error"),
    ("failed", "io_error"): ("failed", "io_error"),
    ("failed", "busy"): ("failed", "busy"),
    ("failed", "capacity"): ("failed", "capacity"),
    ("submitted", "accepted"): ("submitted", "accepted"),
    ("unknown", "uncertain"): ("unknown", "uncertain"),
    ("unavailable", "denied"): ("unavailable", "denied"),
    ("unavailable", "unsupported"): ("unavailable", "unsupported"),
    ("skipped", "log_only"): ("skipped", "log_only"),
}


@dataclass(frozen=True)
class ResponseResult:
    """
    Separate the immutable requested action from its execution evidence.

    :param request: Original incident and selected response snapshot.
    :type request: ResponseRequest
    :param status: Explicit requested or terminal execution status.
    :type status: Status
    :param reason: Sanitized outcome category, never native error text.
    :type reason: Reason
    :param component: Primary response or separately tracked shredding.
    :type component: Literal["primary", "shred"]
    :param deleted_paths: Confirmed targets, never history text.
    :type deleted_paths: tuple[str, ...]
    """

    request: ResponseRequest
    status: Status
    reason: Reason
    component: Literal["primary", "shred"] = "primary"
    deleted_paths: tuple[str, ...] = ()


class ResponseAdapter(Protocol):
    """
    Define a nonblocking, cancellable local execution boundary.
    """

    def start(
        self,
        request: ResponseRequest,
        completed: Callable[[Status, Reason], None],
    ) -> None:
        """
        Start asynchronously; success requires execution confirmation.

        :param request: Immutable action context.
        :type request: ResponseRequest
        :param completed: One-shot callback, callable from any thread.
        :type completed: Callable[[Status, Reason], None]
        :return: None.
        :rtype: None
        """

    def cancel(self) -> None:
        """
        Retire pending work without waiting or claiming it was undone.

        :return: None.
        :rtype: None
        """


class PreviewResponseAdapter(QObject):
    """
    Report simulations or an unconnected backend without OS actions.
    """

    def __init__(self, parent: QObject | None = None) -> None:
        """
        Own a cancellable zero-delay callback.

        :param parent: Optional lifetime owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._finish)
        self._pending: (
            tuple[ResponseRequest, Callable[[Status, Reason], None]] | None
        ) = None

    def start(
        self,
        request: ResponseRequest,
        completed: Callable[[Status, Reason], None],
    ) -> None:
        """
        Schedule an explicit non-execution result.

        :param request: Immutable action context.
        :type request: ResponseRequest
        :param completed: Callback receiving the placeholder outcome.
        :type completed: Callable[[Status, Reason], None]
        :return: None.
        :rtype: None
        """

        self._pending = request, completed
        self.timer.start(0)

    def _finish(self) -> None:
        """
        Deliver simulation or unavailable, never executed.

        :return: None.
        :rtype: None
        """

        pending, self._pending = self._pending, None
        if pending is not None:
            request, completed = pending
            completed(
                "simulated" if request.incident.simulation else "unavailable",
                "simulation"
                if request.incident.simulation
                else "not_connected",
            )

    def cancel(self) -> None:
        """
        Drop the callback without a nested event loop or process wait.

        :return: None.
        :rtype: None
        """

        self.timer.stop()
        self._pending = None


class ResponseCoordinator(QObject):
    """
    Accept one request per incident and reject stale/duplicate replies.
    """

    changed = Signal(object)
    _completed = Signal(int, str, str)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        adapter: ResponseAdapter | None = None,
        timeout_ms: int = 5000,
    ) -> None:
        """
        Prepare inert local execution with a fixed bounded deadline.

        :param parent: Optional application-session owner.
        :type parent: QObject or None
        :param adapter: Nonblocking adapter, default safely unconnected.
        :type adapter: ResponseAdapter or None
        :param timeout_ms: Positive execution acknowledgement deadline.
        :type timeout_ms: int
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        if timeout_ms <= 0:
            raise ValueError("Response timeout must be positive")
        self.adapter: ResponseAdapter = adapter or PreviewResponseAdapter(self)
        self.preview = PreviewResponseAdapter(self)
        self._current: Incident | None = None
        self._accepted = False
        self._pending: ResponseRequest | None = None
        self._active_adapter: ResponseAdapter | None = None
        self._serial: int = 0
        self._deadline: float = 0.0
        self._closed = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(timeout_ms)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._timeout)
        self._completed.connect(
            self._receive, Qt.ConnectionType.QueuedConnection
        )

    @property
    def in_progress(self) -> bool:
        """
        Report whether an expired incident is still being dispatched.

        :return: Whether an accepted response has not yet finished.
        :rtype: bool
        """

        return self._pending is not None

    def begin(self, incident: Incident) -> None:
        """
        Accept a new incident only after committed work finishes.

        :param incident: Fresh lifecycle identity and immutable context.
        :type incident: Incident
        :return: None.
        :rtype: None
        """

        if self._closed or (
            self._current is not None
            and self._current.identifier == incident.identifier
        ):
            return
        if self._pending is not None:
            LOGGER.warning("New incident rejected: response in progress")
            return
        self._current = incident
        self._accepted = False

    def submit(self, request: ResponseRequest) -> None:
        """
        Publish and dispatch without waiting for storage.

        :param request: Expiry handoff for the current incident.
        :type request: ResponseRequest
        :return: None.
        :rtype: None
        """

        if self._closed or self._accepted or request.incident != self._current:
            LOGGER.warning(
                "Local response request rejected: stale_or_duplicate"
            )
            return
        self._accepted = True
        self._pending = request
        self._serial += 1
        serial: int = self._serial
        active: ResponseAdapter = (
            self.preview
            if request.incident.simulation and not request.live_test
            else self.adapter
        )
        self._active_adapter = active
        self.timer.start()
        self._deadline = monotonic() + self.timer.interval() / 1000
        self.changed.emit(ResponseResult(request, "requested", "pending"))
        if self._closed or self._pending is not request:
            return
        try:
            active.start(
                request,
                lambda status, reason: self._deliver(serial, status, reason),
            )
        except (OSError, RuntimeError, ValueError):
            LOGGER.error("Local response adapter failed to start")
            self._finish("failed", "adapter_error")

    def _deliver(self, serial: int, status: Status, reason: Reason) -> None:
        """
        Ignore retired callbacks before touching the native QObject.

        :param serial: Captured dispatch generation.
        :type serial: int
        :param status: Adapter-reported terminal status.
        :type status: Status
        :param reason: Sanitized result category.
        :type reason: Reason
        :return: None.
        :rtype: None
        """

        if not self._closed:
            self._completed.emit(serial, status, reason)

    @Slot(int, str, str)
    def _receive(self, serial: int, status: str, reason: str) -> None:
        """
        Consume a single valid reply on the coordinator's Qt thread.

        :param serial: Captured dispatch generation.
        :type serial: int
        :param status: Adapter terminal status.
        :type status: str
        :param reason: Adapter sanitized reason.
        :type reason: str
        :return: None.
        :rtype: None
        """

        if self._closed or serial != self._serial or self._pending is None:
            return
        if monotonic() >= self._deadline:
            self._finish("failed", "timeout")
            return
        self._finish(*self._reply_result(self._pending, status, reason))

    @staticmethod
    def _reply_result(
        request: ResponseRequest, status: str, reason: str
    ) -> tuple[Status, Reason]:
        """
        Accept exact terminal evidence for the original execution mode.

        :param request: Pending response with captured simulation mode.
        :type request: ResponseRequest
        :param status: Adapter-reported status.
        :type status: str
        :param reason: Adapter-reported result category.
        :type reason: str
        :return: Validated pair, or an explicit invalid result.
        :rtype: tuple[Status, Reason]
        """

        if (
            status == "executed"
            and reason == "confirmed"
            and (not request.incident.simulation or request.live_test)
        ):
            return "executed", "confirmed"
        if (
            status == "simulated"
            and reason == "simulation"
            and request.incident.simulation
        ):
            return "simulated", "simulation"
        return _TERMINAL_REPLIES.get(
            (status, reason), ("failed", "invalid_result")
        )

    def _timeout(self) -> None:
        """
        Fail a missing reply without blocking the Qt loop.

        :return: None.
        :rtype: None
        """

        self._finish("failed", "timeout")

    def retire_live_test(self) -> None:
        """
        Stop future developer dispatch without claiming reversal.

        :return: None.
        :rtype: None
        """

        if self._pending is not None and self._pending.live_test:
            self._finish("unknown", "uncertain")

    def _finish(self, status: Status, reason: Reason) -> None:
        """
        Invalidate callbacks before cancellation and publish once.

        :param status: Accepted terminal execution status.
        :type status: Status
        :param reason: Sanitized terminal category.
        :type reason: Reason
        :return: None.
        :rtype: None
        """

        request, self._pending = self._pending, None
        self._serial += 1
        self.timer.stop()
        active, self._active_adapter = self._active_adapter, None
        if active is not None:
            try:
                active.cancel()
            except (OSError, RuntimeError, ValueError):
                LOGGER.error("Local response cancellation failed")
        if request is not None and not self._closed:
            log = (
                LOGGER.warning
                if status in ("failed", "unavailable")
                else (LOGGER.info)
            )
            log(
                f"Local response result: id={request.incident.identifier} "
                f"status={status} reason={reason}"
            )
            self.changed.emit(ResponseResult(request, status, reason))

    def close(self) -> None:
        """
        Retire outstanding callbacks without manufacturing an outcome.

        :return: None.
        :rtype: None
        """

        if not self._closed:
            self._closed = True
            self._finish("failed", "superseded")
            self._current = None
