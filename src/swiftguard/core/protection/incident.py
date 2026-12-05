#!/usr/bin/env python3

"""
protection/incident.py: Own one incident and its authorized transitions.

History, observation and optional notifications remain caller concerns.
Expiry requests a response; it does not execute a privileged action.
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
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from PySide6.QtCore import (
    QCoreApplication,
    QObject,
    Qt,
    QTimer,
    Signal,
)

from core.platform.authentication import AuthenticationService
from core.platform.clock import continuous_monotonic

if TYPE_CHECKING:
    from core.protection.model import Event, Rule

    QT_TRANSLATE_NOOP: Callable[[str, str], str]
else:
    from PySide6.QtCore import QT_TRANSLATE_NOOP

LOGGER = logging.getLogger(__name__)
Operation = Literal[
    "defuse",
    "acknowledge",
    "open",
    "quit",
    "toggle_protection",
    "pause",
    "hotkey_pause",
    "sensor",
]
Phase = Literal["idle", "countdown", "expired", "defused", "acknowledged"]
Transition = Literal["started", "expired", "defused"]


@dataclass(frozen=True)
class Incident:
    """
    Preserve the original trigger and selected rule for one lifetime.

    :param identifier: Unique identity, never reused for a new incident.
    :type identifier: str
    :param event: Immutable timestamped trigger and observed context.
    :type event: Event
    :param rule: Verified rule captured when the incident began.
    :type rule: Rule
    :param simulation: Whether the trigger was explicitly simulated.
    :type simulation: bool
    """

    identifier: str
    event: Event
    rule: Rule
    simulation: bool


@dataclass(frozen=True)
class ResponseRequest:
    """
    Distinguish countdown expiry from an executed local response.

    :param incident: Original incident whose countdown expired.
    :type incident: Incident
    :param requested_at: Time of the one-shot expiry transition.
    :type requested_at: datetime
    :param execution: A request is not confirmation of execution.
    :type execution: Literal["requested"]
    :param shred_paths: Immutable targets selected at incident start.
    :type shred_paths: tuple[str, ...]
    :param shred_enabled: Whether this incident selected shredding.
    :type shred_enabled: bool
    :param live_test: Session consent for real developer actions.
    :type live_test: bool
    :param shred_force: Captured consent to force-close user apps.
    :type shred_force: bool
    """

    incident: Incident
    requested_at: datetime
    execution: Literal["requested"] = "requested"
    shred_paths: tuple[str, ...] = ()
    shred_enabled: bool = False
    live_test: bool = False
    shred_force: bool = False


class IncidentLifecycle(QObject):
    """
    Own countdown, completion and incident-bound native authorization.
    """

    started = Signal(object)
    response_requested = Signal(object)
    defused = Signal(object)
    acknowledged = Signal()
    countdown_changed = Signal()
    authentication_failed = Signal()
    shutdown_blocked = Signal()
    shutdown_authorized = Signal()
    access_authorized = Signal()
    protection_toggle_authorized = Signal()
    sensor_change_authorized = Signal()

    def __init__(
        self,
        authentication: AuthenticationService,
        authentication_required: Callable[[bool], bool],
        touch_id: Callable[[], bool],
        record_transition: Callable[[Incident, Transition], None],
        parent: QObject | None = None,
        *,
        clock: Callable[[], float] = continuous_monotonic,
    ) -> None:
        """
        Prepare an inert lifetime with request-time verified policies.

        :param authentication: Native challenge owner, never blocking.
        :type authentication: AuthenticationService
        :param authentication_required: Defusal/access policy reader.
        :type authentication_required: Callable[[bool], bool]
        :param touch_id: Current verified biometric opt-in reader.
        :type touch_id: Callable[[], bool]
        :param record_transition: Synchronous durable history writer.
        :type record_transition: Callable[[Incident, Transition], None]
        :param parent: Qt lifetime owner.
        :type parent: QObject or None
        :param clock: Injectable sleep-inclusive monotonic seconds.
        :type clock: Callable[[], float]
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self._authentication = authentication
        self._authentication_required = authentication_required
        self._touch_id = touch_id
        self._record_transition: Callable[[Incident, Transition], None] = (
            record_transition
        )
        self._clock: Callable[[], float] = clock
        self.response_in_progress: Callable[[], bool] = lambda: False
        self._dispatching_response = False
        self._closed = False
        self._serial = 0
        self._pending: tuple[int, str | None, Operation] | None = None
        self.current: Incident | None = None
        self.phase: Phase = "idle"
        self.remaining = 0
        self._deadline: float = 0.0
        self.completed_at: datetime | None = None
        self.acknowledged_at: datetime | None = None
        self.response: ResponseRequest | None = None
        self.response_unacknowledged = False
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        authentication.completed.connect(self._authentication_completed)

    @property
    def active(self) -> bool:
        """
        Report whether the current incident still permits defusal.

        :return: Whether a countdown is active, including instant start.
        :rtype: bool
        """

        return self.phase == "countdown"

    @property
    def response_committed(self) -> bool:
        """
        Include the synchronous expiry handoff in the response gate.

        :return: Whether an expired response is in handoff or dispatch.
        :rtype: bool
        """

        return self._dispatching_response or self.response_in_progress()

    @property
    def outcome(self) -> Literal["critical", "defused"] | None:
        """
        Map completed phases to the existing presentation vocabulary.

        :return: Visible outcome until acknowledgement.
        :rtype: Literal["critical", "defused"] or None
        """

        if self.phase == "expired":
            return "critical"
        return "defused" if self.phase == "defused" else None

    @property
    def authentication_pending(self) -> bool:
        """
        Expose whether a live authorized operation is already pending.

        :return: Whether a request owns the native challenge.
        :rtype: bool
        """

        return self._pending is not None

    def start(self, event: Event, simulation: bool = False) -> None:
        """
        Capture one trigger without extending an already active clock.

        Publish the trigger before the timer or instant response starts.
        History storage is queued independently of protection.

        :param event: Trigger containing the selected rule snapshot.
        :type event: Event
        :param simulation: Explicit developer simulation marker.
        :type simulation: bool
        :return: None.
        :rtype: None
        :raises ValueError: If the trigger has no protection rule.
        """

        if self._closed or self.active or self.response_committed:
            if not self._closed and not self.active:
                LOGGER.info("Incident coalesced: response in progress")
            return
        if event.rule is None:
            raise ValueError("An incident requires a rule snapshot")
        self._cancel_authentication()
        if self._closed:
            return
        incident: Incident = Incident(
            str(uuid4()), event, event.rule, simulation
        )
        self.current = incident
        self.phase = "countdown"
        self.remaining = incident.rule.grace_seconds
        self._deadline = self._clock() + self.remaining
        self.completed_at = None
        self.acknowledged_at = None
        self.response = None
        self._record_transition(incident, "started")
        self._start_countdown(incident)

    def _start_countdown(self, incident: Incident) -> None:
        """
        Publish a persisted trigger before starting its countdown.

        :param incident: Incident whose transition was just recorded.
        :type incident: Incident
        :return: None.
        :rtype: None
        """

        if self._closed:
            return
        self.started.emit(incident)
        if self._closed or self.current is not incident or not self.active:
            return
        self.tick()
        if self.active:
            self.timer.start()

    def tick(self) -> None:
        """
        Reconcile monotonic time, coalescing delayed or early wakeups.

        :return: None.
        :rtype: None
        """

        if self._closed or not self.active:
            return
        if self.current is None:
            raise RuntimeError("Active incident is missing")
        remaining = min(
            self.current.rule.grace_seconds,
            max(0, math.ceil(self._deadline - self._clock())),
        )
        changed = remaining != self.remaining
        self.remaining = remaining
        if self.remaining:
            if changed:
                self.countdown_changed.emit()
            return
        self.timer.stop()
        self._dispatching_response = True
        try:
            self.phase = "expired"
            self.completed_at = datetime.now()
            self.response_unacknowledged = True
            request: ResponseRequest = ResponseRequest(
                self.current, self.completed_at
            )
            self.response = request
            self._cancel_authentication()
            if self._closed:
                return
            self._record_transition(request.incident, "expired")
            if not self._closed:
                self.response_requested.emit(request)
        finally:
            self._dispatching_response = False

    def request(
        self, operation: Operation, *, notice_pending: bool = False
    ) -> None:
        """
        Authorize one operation against its original incident identity.

        Countdown expiry, replacement and close invalidate all replies.
        A denied or pending challenge never stops the clock.

        :param operation: Defusal, acknowledgement, access or toggle.
        :type operation: Operation
        :param notice_pending: Permit clearing an integrity note.
        :type notice_pending: bool
        :return: None.
        :rtype: None
        """

        if self._closed or self._pending is not None:
            return
        self.tick()
        if self._closed:
            return
        if not self._operation_available(operation, notice_pending):
            return
        if self._reject_unprotected_quit(operation):
            return
        if not self._operation_requires_authentication(operation):
            self._authorize(operation)
            return
        self._serial += 1
        self._pending = (
            self._serial,
            self.current.identifier if self.current else None,
            operation,
        )
        self._authentication.request(
            self._serial,
            self._touch_id(),
            self._authentication_message(operation),
        )

    def _operation_available(
        self, operation: Operation, notice_pending: bool
    ) -> bool:
        """
        Check incident-state prerequisites after reconciling the clock.

        :param operation: Requested incident or access operation.
        :type operation: Operation
        :param notice_pending: Whether an integrity notice is clearable.
        :type notice_pending: bool
        :return: Whether the operation applies to the current state.
        :rtype: bool
        """

        if operation == "defuse":
            return self.active
        if operation == "acknowledge":
            return not (
                self.active
                or (
                    self.outcome is None
                    and not self.response_unacknowledged
                    and not notice_pending
                )
            )
        return True

    def _operation_requires_authentication(self, operation: Operation) -> bool:
        """
        Apply the existing incident and access authentication policy.

        :param operation: Validated requested operation.
        :type operation: Operation
        :return: Whether a native challenge is required.
        :rtype: bool
        """

        if operation in ("defuse", "acknowledge"):
            return (
                operation == "defuse" or self.outcome == "critical"
            ) and self._authentication_required(False)
        if operation in ("pause", "hotkey_pause", "sensor"):
            return self._authentication_required(False) or (
                operation == "hotkey_pause"
                and self._authentication_required(True)
            )
        return self._authentication_required(True) or (
            operation in ("quit", "toggle_protection")
            and (self.active or self.response_committed)
            and self._authentication_required(False)
        )

    def _reject_unprotected_quit(self, operation: Operation) -> bool:
        """
        Block an unauthenticated exit while a response is committed.

        :param operation: Requested access or incident operation.
        :type operation: Operation
        :return: Whether exit was rejected and its signal emitted.
        :rtype: bool
        """

        if (
            operation == "quit"
            and self.response_committed
            and not self._authentication_required(True)
            and not self._authentication_required(False)
        ):
            LOGGER.warning("Exit rejected: response in progress")
            self.shutdown_blocked.emit()
            return True
        return False

    @staticmethod
    def _authentication_message(operation: Operation) -> str:
        """
        Translate the prompt for the selected authentication operation.

        :param operation: Operation captured by the pending challenge.
        :type operation: Operation
        :return: Localized authentication prompt.
        :rtype: str
        """

        return QCoreApplication.translate(
            "swiftGuard",
            QT_TRANSLATE_NOOP("swiftGuard", "Authenticate to defuse.")
            if operation == "defuse"
            else QT_TRANSLATE_NOOP(
                "swiftGuard", "Authenticate to acknowledge this alarm."
            )
            if operation == "acknowledge"
            else QT_TRANSLATE_NOOP(
                "swiftGuard", "Authenticate to pause protection."
            )
            if operation in ("pause", "hotkey_pause")
            else QT_TRANSLATE_NOOP(
                "swiftGuard", "Authenticate to disable sensor monitoring."
            )
            if operation == "sensor"
            else QT_TRANSLATE_NOOP(
                "swiftGuard", "Authenticate to change protection."
            )
            if operation == "toggle_protection"
            else QT_TRANSLATE_NOOP(
                "swiftGuard", "Authenticate to open or quit swiftGuard."
            ),
        )

    def clear_defused_notice(self) -> None:
        """
        Hide an old successful outcome when protection is toggled.

        :return: None.
        :rtype: None
        """

        if not self._closed and self.phase == "defused":
            self.phase = "acknowledged"
            self.acknowledged_at = datetime.now()

    def close(self) -> None:
        """
        Retire work without converting an interrupted alarm to success.

        :return: None.
        :rtype: None
        """

        if self._closed:
            return
        self._closed = True
        self.timer.stop()
        self._cancel_authentication()

    def _cancel_authentication(self) -> None:
        """
        Invalidate the operation before native cancellation can reply.

        :return: None.
        :rtype: None
        """

        self._pending = None
        self._authentication.cancel()

    def _authentication_completed(self, token: int, success: bool) -> None:
        """
        Consume a matching reply once and reject superseded incidents.

        :param token: Native request identity.
        :type token: int
        :param success: Verified native success without an error.
        :type success: bool
        :return: None.
        :rtype: None
        """

        self.tick()
        pending: tuple[int, str | None, Operation] | None = self._pending
        identity: str | None = (
            self.current.identifier if self.current else None
        )
        if (
            self._closed
            or pending is None
            or pending[0] != token
            or pending[1] != identity
        ):
            return
        self._pending = None
        if not success:
            LOGGER.info("Native authentication failed or was cancelled")
            self.authentication_failed.emit()
            return
        self._authorize(pending[2])

    def _authorize(self, operation: Operation) -> None:
        """
        Apply authorized transitions without discarding history.

        :param operation: Successfully authorized live operation.
        :type operation: Operation
        :return: None.
        :rtype: None
        """

        if operation == "quit":
            self.shutdown_authorized.emit()
        elif operation == "open":
            self.access_authorized.emit()
        elif operation in ("toggle_protection", "pause", "hotkey_pause"):
            self.protection_toggle_authorized.emit()
        elif operation == "sensor":
            self.sensor_change_authorized.emit()
        elif operation == "acknowledge":
            self.phase = "acknowledged"
            self.acknowledged_at = datetime.now()
            self.response_unacknowledged = False
            self.acknowledged.emit()
        elif self.active:
            if self.current is None:
                raise RuntimeError("Active incident is missing")
            self.timer.stop()
            self.remaining = 0
            self.phase = "defused"
            self.completed_at = datetime.now()
            incident = self.current
            self._cancel_authentication()
            if self._closed:
                return
            self._record_transition(incident, "defused")
            if not self._closed:
                self.defused.emit(incident)
