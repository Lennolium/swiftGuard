#!/usr/bin/env python3

"""
platform/helper.py: Own nonblocking authenticated helper operations.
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
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread
from time import perf_counter
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from PySide6.QtCore import QObject, Qt, Signal, Slot

from core.platform.clock import continuous_monotonic
from core.platform.helper_client import (
    HelperClient,
    HelperResponse,
    ProtocolError,
    UncertainOutcome,
    validate_release,
)
from core.platform.helper_stress import StressReport, run_stress
from core.protection.incident import ResponseRequest
from core.protection.responses import Reason, ResponseResult, Status

LOGGER = logging.getLogger(__name__)
COMMANDS = {"Hibernate": "HIBERNATE", "Shut down": "SHUTDOWN"}
NOTIFICATION_WAIT_SECONDS = 20
PERMISSIONS_TIMEOUT_SECONDS = 125
PRIVACY_REUSE_SECONDS = 10
PRIVACY_MAX_PROBES = 16
# Rotate before the helper's ten-minute health-session deadline.
HEALTH_REUSE_SECONDS = 540
HEALTH_IDLE_SECONDS = 75
HEALTH_MAX_PROBES = 16
# Each request repeats the helper's eight-second peer verification.
STATUS_TIMEOUT_SECONDS = 10

_PERMISSION_FAILURES = {
    "denied",
    "invalid",
    "io_error",
    "capacity",
    "size_limit",
    "entry_limit",
    "depth_limit",
    "file_busy",
    "timeout",
    "busy",
}


class UnsupportedPermissions(ProtocolError):
    """
    Refuse checks that could block alarms on an older helper.
    """


@dataclass(frozen=True)
class HelperHealth:
    """
    Preserve only validated, non-sensitive service health.

    :param state: Sanitized connectivity state.
    :type state: str
    :param shutdown: Administratively enabled power-off capability.
    :type shutdown: bool
    :param hibernate: Administratively enabled sleep capability.
    :type hibernate: bool
    :param filesystem: At least one filesystem scope is configured.
    :type filesystem: bool
    :param force_shred: Helper supports bounded forced user-app closure.
    :type force_shred: bool
    :param permissions_preemption: Alarm actions can retire preflight.
    :type permissions_preemption: bool
    """

    state: Literal["unchecked", "checking", "ready", "unavailable"]
    shutdown: bool = False
    hibernate: bool = False
    filesystem: bool = False
    force_shred: bool = False
    permissions_preemption: bool = False


def validated_health(response: HelperResponse) -> HelperHealth:
    """
    Reject malformed or simulated readiness instead of assuming success.

    :param response: Authenticated LOGIN or STATUS reply.
    :type response: HelperResponse
    :return: Strictly validated live capability snapshot.
    :rtype: HelperHealth
    """

    data = response["data"]
    capabilities = data.get("capabilities")
    if (
        response["outcome"] != "completed"
        or response["code"] != "ok"
        or data.get("simulation") is not False
        or data.get("ready") is not True
        or not isinstance(capabilities, dict)
        or any(
            type(capabilities.get(name)) is not bool
            for name in ("shutdown", "hibernate", "filesystem")
        )
    ):
        raise ProtocolError("Invalid live helper status")
    return HelperHealth(
        "ready",
        capabilities["shutdown"],
        capabilities["hibernate"],
        capabilities["filesystem"],
        capabilities.get("force_shred") is True,
        capabilities.get("permissions_preemption") is True,
    )


def response_outcome(response: HelperResponse) -> tuple[Status, Reason]:
    """
    Keep submission, completion and uncertain execution distinct.

    :param response: Validated correlated helper reply.
    :type response: HelperResponse
    :return: Execution evidence suitable for the response coordinator.
    :rtype: tuple[Status, Reason]
    """

    if response["outcome"] == "unknown":
        return "unknown", "uncertain"
    if response["outcome"] == "failed":
        reasons: dict[str, Reason] = {
            "denied": "denied",
            "io_error": "io_error",
            "busy": "busy",
            "capacity": "capacity",
        }
        reason = reasons.get(response["code"], "adapter_error")
        status: Status = "unavailable" if reason == "denied" else "failed"
        return status, reason
    if response["code"] != "ok":
        return "failed", "adapter_error"
    if response["outcome"] == "submitted":
        return "submitted", "accepted"
    if response["outcome"] == "completed" and response["command"] == "SHRED":
        return "executed", "confirmed"
    return "failed", "invalid_result"


def _permission_result(response: HelperResponse) -> str:
    """
    Classify permission replies without assuming unknown means denied.

    :param response: Correlated reply for one cumulative check.
    :type response: HelperResponse
    :return: Accepted marker or a recognized failure code.
    :rtype: str
    :raises ProtocolError: If the helper did not confirm a known result.
    """

    if response["outcome"] == "completed" and response["code"] == "ok":
        return "accepted"
    if (
        response["outcome"] == "failed"
        and response["code"] in _PERMISSION_FAILURES
    ):
        return response["code"]
    raise ProtocolError("Permission check unconfirmed")


def _checked_indices(
    values: object,
    path_count: int,
) -> list[int]:
    """
    Decode one helper-reported list of valid path indices.

    :param values: Untrusted JSON value containing path indices.
    :type values: object
    :param path_count: Number of paths in the submitted request.
    :type path_count: int
    :return: Validated indices.
    :rtype: list[int]
    :raises ProtocolError: If indices are malformed or out of bounds.
    """

    if not isinstance(values, list):
        raise ProtocolError("Invalid per-target shred evidence")
    indices: list[int] = []
    for index in values:
        if type(index) is not int or not 0 <= index < path_count:
            raise ProtocolError("Invalid per-target shred evidence")
        indices.append(index)
    return indices


def _shred_indices(
    data: dict[str, object],
    path_count: int,
) -> tuple[list[int], list[int]] | None:
    """
    Validate complete, non-overlapping per-target result coverage.

    :param data: Helper response data.
    :type data: dict[str, object]
    :param path_count: Number of paths in the submitted request.
    :type path_count: int
    :return: Completed and failed indices, or None when omitted.
    :rtype: tuple[list[int], list[int]] or None
    :raises ProtocolError: If reported indices do not cover the request.
    """

    values = data.get("completed_indices")
    if values is None:
        return None
    completed = _checked_indices(values, path_count)
    failed = _checked_indices(data.get("failed_indices"), path_count)
    if len({*completed, *failed}) != len(completed) + len(failed):
        raise ProtocolError("Invalid per-target shred evidence")
    if len(completed) + len(failed) != path_count:
        raise ProtocolError("Invalid per-target shred evidence")
    return completed, failed


def _shred_failure_reason(
    data: dict[str, object],
    failed_count: int,
) -> str | None:
    """
    Validate optional failure reasons and identify missing targets.

    :param data: Helper response data.
    :type data: dict[str, object]
    :param failed_count: Number of helper-reported failed targets.
    :type failed_count: int
    :return: Missing-target marker, or None for other valid evidence.
    :rtype: str or None
    :raises ProtocolError: If reasons do not match failed targets.
    """

    reasons = data.get("failure_reasons")
    if reasons is None:
        return None
    if not isinstance(reasons, list) or len(reasons) != failed_count:
        raise ProtocolError("Invalid per-target shred reasons")
    allowed = ("missing", "io_error", "other")
    if any(reason not in allowed for reason in reasons):
        raise ProtocolError("Invalid per-target shred reasons")
    return "missing" if "missing" in reasons else None


def _shred_target_evidence(
    response: HelperResponse,
    request: ResponseRequest,
    outcome: tuple[Status, Reason],
) -> tuple[tuple[Status, Reason], list[str] | None]:
    """
    Convert helper indices without trusting partial result sets.

    :param response: Correlated SHRED response.
    :type response: HelperResponse
    :param request: Immutable request containing submitted paths.
    :type request: ResponseRequest
    :param outcome: Already classified overall helper outcome.
    :type outcome: tuple[Status, Reason]
    :return: Updated outcome and completed paths, or None when omitted.
    :rtype: tuple[tuple[Status, Reason], list[str] or None]
    :raises ProtocolError: If per-target evidence is inconsistent.
    """

    data = response["data"]
    indices = _shred_indices(data, len(request.shred_paths))
    if indices is None:
        return outcome, None
    completed, failed = indices
    if (
        (outcome[0] == "executed" and failed)
        or response["outcome"] not in ("completed", "unknown")
        or response["code"] != "ok"
    ):
        raise ProtocolError("Invalid per-target shred evidence")
    if _shred_failure_reason(data, len(failed)) == "missing":
        outcome = outcome[0], "missing_targets"
    paths = [request.shred_paths[index] for index in completed]
    return outcome, paths


class HelperService(QObject):
    """
    Run bounded asyncio clients off the Qt thread without auto-replay.
    """

    changed = Signal()
    shred_result = Signal(object)
    permissions_result = Signal(object, object, object, str)
    _permissions = Signal(object, object, object, str)
    _health = Signal(int, object)
    _result = Signal(int, object, object)
    _shred = Signal(int, object, object)
    _privacy = Signal(str)
    self_test_progress = Signal(object)
    self_test_finished = Signal(object)
    _self_test = Signal(int, object, bool)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        enabled: bool = True,
        client_factory: Callable[[], HelperClient] = HelperClient,
    ) -> None:
        """
        Prepare inert workers and explicitly queued Qt delivery.

        :param parent: Session lifetime owner.
        :type parent: QObject or None
        :param enabled: Permit transport, disabled in default fixtures.
        :type enabled: bool
        :param client_factory: Injectable protocol client factory.
        :type client_factory: Callable[[], HelperClient]
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.enabled = enabled
        self.health = HelperHealth("unchecked")
        self._factory = client_factory
        self._closed = Event()
        self._cancel = Event()
        self._action_serial = 0
        self._probe_serial = 0
        self._probe_running = False
        self._version_checked = Event()
        self._probe_queue: Queue[int | None] = Queue(maxsize=1)
        self._probe_thread: Thread | None = None
        self._action_running = False
        self._permissions_running = False
        self._privacy_callback: Callable[[str], None] | None = None
        self._privacy_queue: Queue[bool] = Queue(maxsize=1)
        self._privacy_thread: Thread | None = None
        self._callback: Callable[[Status, Reason], None] | None = None
        self._notification: tuple[str, Event] | None = None
        self._self_test_serial = 0
        self._self_test_cancel = Event()
        self.self_test_running = False
        self._health.connect(
            self._receive_health, Qt.ConnectionType.QueuedConnection
        )
        self._result.connect(
            self._receive_result, Qt.ConnectionType.QueuedConnection
        )
        self._shred.connect(
            self._receive_shred, Qt.ConnectionType.QueuedConnection
        )
        self._permissions.connect(
            self._receive_permissions, Qt.ConnectionType.QueuedConnection
        )
        self._privacy.connect(
            self._receive_privacy, Qt.ConnectionType.QueuedConnection
        )
        self._self_test.connect(
            self._receive_self_test, Qt.ConnectionType.QueuedConnection
        )

    def check_privacy_access(
        self,
        callback: Callable[[str], None],
    ) -> bool:
        """
        Probe fixed helper access only after an explicit picker request.

        :param callback: Sanitized access result on the Qt owner thread.
        :type callback: Callable[[str], None]
        :return: Whether one asynchronous probe was started.
        :rtype: bool
        """

        if (
            not self.enabled
            or self._closed.is_set()
            or self._privacy_callback is not None
        ):
            return False
        self._privacy_callback = callback

        try:
            if self._privacy_thread is None:
                thread = Thread(target=self._privacy_worker, daemon=True)
                thread.start()
                self._privacy_thread = thread
            self._privacy_queue.put_nowait(True)
        except RuntimeError:
            self._privacy_callback = None
            LOGGER.error("Helper privacy worker could not start")
            return False
        return True

    def _privacy_worker(self) -> None:
        """
        Own one event loop and a short-lived privacy-only connection.

        :return: None.
        :rtype: None
        """

        import asyncio

        with asyncio.Runner() as runner:
            session = _PrivacyConnection(self._factory)
            try:
                while not self._closed.is_set():
                    try:
                        requested = self._privacy_queue.get(
                            timeout=PRIVACY_REUSE_SECONDS
                        )
                    except Empty:
                        runner.run(session.retire())
                        continue
                    if not requested or self._closed.is_set():
                        break
                    try:
                        state = runner.run(session.check())
                    except Exception as error:  # noqa: BLE001 -- Worker.
                        LOGGER.warning(
                            "Helper privacy probe failed: category="
                            f"{type(error).__name__}"
                        )
                        state = "unavailable"
                    if not self._closed.is_set():
                        self._privacy.emit(state)
            finally:
                runner.run(session.retire())

    @Slot(str)
    def _receive_privacy(
        self,
        state: str,
    ) -> None:
        """
        Deliver one probe result unless the service has retired.

        :param state: Sanitized test access result.
        :type state: str
        :return: None.
        :rtype: None
        """

        callback, self._privacy_callback = self._privacy_callback, None
        if callback is not None and not self._closed.is_set():
            callback(state)

    def check_paths(
        self,
        existing: tuple[str, ...],
        candidates: tuple[str, ...],
    ) -> bool:
        """
        Preflight additions without admitting unverified targets.

        :param existing: Current ordered selection.
        :type existing: tuple[str, ...]
        :param candidates: New deduplicated picker paths.
        :type candidates: tuple[str, ...]
        :return: Whether an asynchronous check was started.
        :rtype: bool
        """

        if (
            self._closed.is_set()
            or not self.enabled
            or self._permissions_running
        ):
            return False
        self._permissions_running = True

        def worker() -> None:
            """
            Bound the entire selection check and sanitize all failures.

            :return: None.
            :rtype: None
            """

            import asyncio

            try:
                accepted, rejected, reason = asyncio.run(
                    self._check_paths(existing, candidates)
                )
            except Exception as error:  # noqa: BLE001 -- Worker boundary.
                LOGGER.warning(
                    "Helper permission check failed: category="
                    f"{type(error).__name__}"
                )
                accepted, rejected = (), candidates
                reason = (
                    "unsupported"
                    if isinstance(error, UnsupportedPermissions)
                    else "timeout"
                    if isinstance(error, TimeoutError)
                    or isinstance(error.__cause__, TimeoutError)
                    else "unavailable"
                )
            if not self._closed.is_set():
                self._permissions.emit(existing, accepted, rejected, reason)

        try:
            Thread(target=worker, daemon=True).start()
        except RuntimeError:
            self._permissions_running = False
            LOGGER.error("Helper permission worker could not start")
            return False
        return True

    async def _check_paths(
        self,
        existing: tuple[str, ...],
        candidates: tuple[str, ...],
    ) -> tuple[tuple[str, ...], tuple[str, ...], str]:
        """
        Validate cumulative limits and each newly selected target.

        :param existing: Previously accepted selection.
        :type existing: tuple[str, ...]
        :param candidates: New picker targets.
        :type candidates: tuple[str, ...]
        :return: Accepted/rejected additions and failure category.
        :rtype: tuple[tuple[str, ...], tuple[str, ...], str]
        """

        import asyncio

        client = self._factory()
        accepted: list[str] = []
        rejected: list[str] = []
        reason = ""
        try:
            async with asyncio.timeout(12):
                await client.connect()
                health = validated_health(
                    await client.request("STATUS", timeout=12)
                )
            if not health.filesystem:
                raise ProtocolError("Filesystem checks unavailable")
            if not health.permissions_preemption:
                raise UnsupportedPermissions(
                    "Preemptible permission checks unavailable"
                )
            async with asyncio.timeout(PERMISSIONS_TIMEOUT_SECONDS):
                for index, path in enumerate(candidates):
                    if self._closed.is_set():
                        raise ProtocolError("Permission check retired")
                    selection = (*existing, *accepted, path)
                    if len(selection) > 32:
                        rejected.append(path)
                        reason = "path_limit"
                        continue
                    reply = await client.request(
                        "PERMISSIONS", paths=list(selection), timeout=125
                    )
                    result = _permission_result(reply)
                    if result == "accepted":
                        accepted.append(path)
                    else:
                        rejected.append(path)
                        reason = result
                        if reason in ("file_busy", "timeout", "busy"):
                            rejected.extend(candidates[index + 1 :])
                            break
        finally:
            client.close()
        return tuple(accepted), tuple(rejected), reason

    @Slot(object, object, object, str)
    def _receive_permissions(
        self,
        existing: tuple[str, ...],
        accepted: tuple[str, ...],
        rejected: tuple[str, ...],
        reason: str,
    ) -> None:
        """
        Release occupancy and publish checks on the Qt owner thread.

        :param existing: Selection captured before checking.
        :type existing: tuple[str, ...]
        :param accepted: Confirmed additions.
        :type accepted: tuple[str, ...]
        :param rejected: Rejected additions.
        :type rejected: tuple[str, ...]
        :param reason: Sanitized denial or transport category.
        :type reason: str
        :return: None.
        :rtype: None
        """

        self._permissions_running = False
        if not self._closed.is_set():
            self.permissions_result.emit(existing, accepted, rejected, reason)

    def probe(
        self,
        *,
        background: bool = False,
    ) -> None:
        """
        Check fresh health, with VERSION once per service.

        :param background: Keep the previous indicator during polling.
        :type background: bool
        :return: None.
        :rtype: None
        """

        if self._closed.is_set() or self._probe_running:
            LOGGER.debug("Helper probe skipped: closed_or_already_running")
            return
        if not self.enabled:
            LOGGER.info("Helper transport disabled for this session")
            self.health = HelperHealth("unavailable")
            self.changed.emit()
            return
        self._probe_serial += 1
        serial = self._probe_serial
        self._probe_running = True
        LOGGER.debug("Helper connection check started: read_only=True")
        if not background or self.health.state == "unchecked":
            self.health = HelperHealth("checking")
            self.changed.emit()
        try:
            if self._probe_thread is None:
                thread = Thread(target=self._probe_worker, daemon=True)
                thread.start()
                self._probe_thread = thread
            self._probe_queue.put_nowait(serial)
        except RuntimeError:
            LOGGER.error("Helper health worker could not start")
            self._receive_health(serial, HelperHealth("unavailable"))

    def _probe_worker(self) -> None:
        """
        Own one event loop and a bounded health-only connection.

        :return: None.
        :rtype: None
        """

        import asyncio

        with asyncio.Runner() as runner:
            session = _HealthConnection(self._factory, self._version_checked)
            try:
                while not self._closed.is_set():
                    try:
                        serial = self._probe_queue.get(
                            timeout=HEALTH_IDLE_SECONDS
                        )
                    except Empty:
                        runner.run(session.retire())
                        continue
                    if serial is None or self._closed.is_set():
                        break
                    try:
                        health = runner.run(self._query(session))
                    except (
                        OSError,
                        ValueError,
                        ProtocolError,
                        asyncio.IncompleteReadError,
                    ) as error:
                        LOGGER.warning(
                            "Helper connection check failed: category="
                            f"{type(error).__name__}; "
                            "actions_unconfirmed=True"
                        )
                        health = HelperHealth("unavailable")
                    except Exception as error:  # noqa: BLE001 -- Worker.
                        LOGGER.error(
                            "Helper probe worker failed: "
                            f"{type(error).__name__}"
                        )
                        health = HelperHealth("unavailable")
                    if not self._closed.is_set():
                        self._health.emit(serial, health)
            finally:
                runner.run(session.retire())

    async def _query(
        self,
        session: _HealthConnection | None = None,
    ) -> HelperHealth:
        """
        Query fresh evidence on a worker-owned read-only connection.

        :param session: Worker session, or an isolated one-shot query.
        :type session: _HealthConnection or None
        :return: Verified status.
        :rtype: HelperHealth
        """

        owned = session is None
        if session is None:
            session = _HealthConnection(self._factory, self._version_checked)
        try:
            return await session.check()
        finally:
            if owned:
                await session.retire()

    @Slot(int, object)
    def _receive_health(
        self,
        serial: int,
        health: HelperHealth,
    ) -> None:
        """
        Publish current health only on the owning Qt thread.

        :param serial: Probe generation.
        :type serial: int
        :param health: Validated capability state.
        :type health: HelperHealth
        :return: None.
        :rtype: None
        """

        if not self._closed.is_set() and serial == self._probe_serial:
            self._probe_running = False
            previous = self.health
            self.health = health
            if health != previous:
                LOGGER.info(
                    f"Helper health: state={health.state} "
                    f"shutdown={health.shutdown} "
                    f"hibernate={health.hibernate} "
                    f"filesystem={health.filesystem}"
                )
                self.changed.emit()

    def prepare_notification(
        self,
        identifier: str,
        enabled: bool,
    ) -> None:
        """
        Register the incident-specific notification completion gate.

        :param identifier: Captured incident ID.
        :type identifier: str
        :param enabled: Whether this incident requests an email.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        gate = Event()
        if not enabled:
            gate.set()
        self._notification = (identifier, gate)

    def notification_finished(
        self,
        identifier: str,
    ) -> None:
        """
        Release only the matching incident's pending notification gate.

        :param identifier: Completed notification incident ID.
        :type identifier: str
        :return: None.
        :rtype: None
        """

        if (
            self._notification is not None
            and self._notification[0] == identifier
        ):
            self._notification[1].set()

    def start(
        self,
        request: ResponseRequest,
        completed: Callable[[Status, Reason], None],
    ) -> None:
        """
        Snapshot work and hand off without delaying email or countdown.

        :param request: Immutable incident and shredding selection.
        :type request: ResponseRequest
        :param completed: One-shot primary result callback.
        :type completed: Callable[[Status, Reason], None]
        :return: None.
        :rtype: None
        """

        if self._closed.is_set():
            return
        self.cancel_self_test()
        if request.incident.simulation and not request.live_test:
            completed("simulated", "simulation")
            return
        if not request.shred_enabled:
            if request.incident.rule.action == "Log only":
                completed("skipped", "log_only")
                return
            if request.incident.rule.action not in COMMANDS:
                LOGGER.warning("Helper dispatch rejected: unsupported_action")
                completed("unavailable", "unsupported")
                return
        if not self.enabled:
            LOGGER.warning("Helper dispatch rejected: transport_disabled")
            completed("unavailable", "not_connected")
            return
        if self._action_running:
            LOGGER.warning("Helper dispatch rejected: previous_worker_active")
            completed("unknown", "uncertain")
            return
        self.cancel()
        self._action_running = True
        self._cancel = Event()
        self._callback = completed
        serial = self._action_serial
        notification: Event | None = (
            self._notification[1]
            if self._notification is not None
            and self._notification[0] == request.incident.identifier
            else None
        )
        Thread(
            target=self._action_worker,
            args=(serial, self._cancel, request, notification),
            daemon=True,
        ).start()

    def _action_worker(
        self,
        serial: int,
        cancelled: Event,
        request: ResponseRequest,
        notification: Event | None,
    ) -> None:
        """
        Retain uncertain outcomes without reconnecting or retrying.

        :param serial: Response generation.
        :type serial: int
        :param cancelled: Retirement marker checked before dispatch.
        :type cancelled: threading.Event
        :param request: Original immutable response context.
        :type request: ResponseRequest
        :param notification: Incident-specific notification completion.
        :type notification: threading.Event or None
        :return: None.
        :rtype: None
        """

        import asyncio

        result: tuple[Status, Reason]
        try:
            result = asyncio.run(
                self._execute(serial, cancelled, request, notification)
            )
        except (
            OSError,
            ValueError,
            ProtocolError,
            asyncio.IncompleteReadError,
        ) as error:
            LOGGER.warning(
                f"Helper authentication/status failed: "
                f"category={type(error).__name__}; dispatch_not_confirmed=True"
            )
            result = ("unavailable", "not_connected")
        except Exception as error:  # noqa: BLE001
            LOGGER.error(
                f"Helper response worker failed: {type(error).__name__}"
            )
            result = ("unknown", "uncertain")
        if not self._closed.is_set():
            self._result.emit(serial, result[0], result[1])

    async def _execute(
        self,
        serial: int,
        cancelled: Event,
        request: ResponseRequest,
        notification: Event | None = None,
    ) -> tuple[Status, Reason]:
        """
        Finish shredding before power, preserving separate outcomes.

        :param serial: Active generation.
        :type serial: int
        :param cancelled: Stop-before-next-command marker.
        :type cancelled: threading.Event
        :param request: Snapshot captured at incident start.
        :type request: ResponseRequest
        :param notification: Incident-specific notification completion.
        :type notification: threading.Event or None
        :return: Primary action evidence, never assumed execution.
        :rtype: tuple[Status, Reason]
        """

        action = request.incident.rule.action
        if not request.shred_enabled:
            if action == "Log only":
                return "skipped", "log_only"
            if action not in COMMANDS:
                return "unavailable", "unsupported"
        client = self._factory()
        try:
            await client.connect()
            health: HelperHealth = validated_health(
                await client.request("STATUS", timeout=STATUS_TIMEOUT_SECONDS)
            )
            LOGGER.info(
                f"Helper authenticated for incident="
                f"{request.incident.identifier} live_test={request.live_test} "
                f"shutdown={health.shutdown} hibernate={health.hibernate} "
                f"filesystem={health.filesystem}"
            )
            if request.shred_enabled and not cancelled.is_set():
                deleted_paths: list[str] = []
                outcome: tuple[Status, Reason]
                if not request.shred_paths:
                    outcome = "skipped", "empty_selection"
                elif not health.filesystem:
                    LOGGER.warning(
                        "Helper SHRED denied locally: "
                        "policy_filesystem=False; "
                        "configure_administrator_approved_roots=True"
                    )
                    outcome = "unavailable", "denied"
                elif request.shred_force and not health.force_shred:
                    LOGGER.warning(
                        "Helper force shredding unsupported; update helper"
                    )
                    outcome = "unavailable", "unsupported"
                else:
                    outcome = await self._send(
                        client, request, "SHRED", cancelled, deleted_paths
                    )
                if not self._closed.is_set() and not cancelled.is_set():
                    delivered = Event()
                    self._shred.emit(
                        serial,
                        ResponseResult(
                            request,
                            *outcome,
                            component="shred",
                            deleted_paths=tuple(deleted_paths),
                        ),
                        delivered,
                    )
                    # Bound GUI persistence before the power command.
                    if not delivered.wait(0.5):
                        LOGGER.warning(
                            "Shred selection delivery deadline; "
                            "power response will not wait longer"
                        )
                # Reconnect only for the distinct power command.
                # Never resend the potentially executed SHRED.
                if (
                    outcome[0] in ("unknown", "failed")
                    and not cancelled.is_set()
                ):
                    client.close()
                    client = self._factory()
                    await client.connect()
                    health = validated_health(
                        await client.request(
                            "STATUS", timeout=STATUS_TIMEOUT_SECONDS
                        )
                    )
            if cancelled.is_set() or self._closed.is_set():
                return "unknown", "uncertain"
            action = request.incident.rule.action
            if action == "Log only":
                return "skipped", "log_only"
            command = COMMANDS.get(action)
            if command is None:
                return "unavailable", "unsupported"
            allowed = (
                health.hibernate if command == "HIBERNATE" else health.shutdown
            )
            if not allowed:
                LOGGER.warning(
                    f"Helper {command} denied locally: "
                    "policy_capability=False; "
                    "developer_arming_does_not_override_policy=True"
                )
                return "unavailable", "denied"
            if notification is not None and not notification.is_set():
                deadline = continuous_monotonic() + NOTIFICATION_WAIT_SECONDS
                while (
                    not notification.is_set()
                    and not cancelled.is_set()
                    and not self._closed.is_set()
                    and continuous_monotonic() < deadline
                ):
                    cancelled.wait(
                        min(0.1, max(0, deadline - continuous_monotonic()))
                    )
                if not notification.is_set() and not cancelled.is_set():
                    LOGGER.warning(
                        "Notification wait deadline reached; "
                        "power response will continue"
                    )
            if cancelled.is_set() or self._closed.is_set():
                return "unknown", "uncertain"
            return await self._send(client, request, command, cancelled)
        finally:
            client.close()

    async def _send(
        self,
        client: HelperClient,
        request: ResponseRequest,
        command: str,
        cancelled: Event,
        deleted_paths: list[str] | None = None,
    ) -> tuple[Status, Reason]:
        """
        Use a stable ID without replaying uncertain work.

        :param client: Authenticated connection.
        :type client: HelperClient
        :param request: Original incident.
        :type request: ResponseRequest
        :param command: Fixed protocol command.
        :type command: str
        :param cancelled: Retirement flag.
        :type cancelled: threading.Event
        :param deleted_paths: Receiver for validated completed targets.
        :type deleted_paths: list[str] or None
        :return: Honest execution outcome.
        :rtype: tuple[Status, Reason]
        """

        if cancelled.is_set() or self._closed.is_set():
            return "unknown", "uncertain"
        identifier = uuid5(
            NAMESPACE_URL,
            f"swiftguard:{request.incident.identifier}:{command}",
        ).hex
        LOGGER.info(
            f"Helper dispatch: incident={request.incident.identifier} "
            f"command={command} request_id={identifier} "
            f"live_test={request.live_test} force={request.shred_force}; "
            "no_automatic_replay=True"
        )
        try:
            response: HelperResponse = await client.request(
                command,
                paths=list(request.shred_paths)
                if command == "SHRED"
                else None,
                request_id=identifier,
                timeout=125 if command == "SHRED" else 20,
                force=command == "SHRED" and request.shred_force,
            )
        except UncertainOutcome:
            LOGGER.warning("Helper outcome unknown; automatic replay disabled")
            return "unknown", "uncertain"
        except (
            OSError,
            ValueError,
            ProtocolError,
            EOFError,
        ):
            LOGGER.warning("Helper command validation failed")
            return "failed", "adapter_error"
        except Exception as error:  # noqa: BLE001
            # Dispatch might have happened; retire without replay.
            LOGGER.error(
                f"Helper command worker failed: {type(error).__name__}"
            )
            client.close()
            return "unknown", "uncertain"
        outcome: tuple[Status, Reason] = response_outcome(response)
        if command == "SHRED" and deleted_paths is not None:
            try:
                outcome, confirmed_paths = _shred_target_evidence(
                    response, request, outcome
                )
            except ProtocolError:
                LOGGER.error(
                    "Helper returned invalid per-target shred evidence"
                )
                return "unknown", "invalid_result"
            if confirmed_paths is None and outcome[0] == "executed":
                deleted_paths.extend(request.shred_paths)
            elif confirmed_paths is not None:
                deleted_paths.extend(confirmed_paths)
        code = response["code"]
        if code not in {
            "ok",
            "io_error",
            "invalid",
            "denied",
            "duplicate_do_not_retry",
            "capacity",
            "busy",
            "unknown_do_not_retry",
        }:
            code = "unrecognized"
        LOGGER.log(
            logging.WARNING
            if outcome[0] in ("failed", "unavailable", "unknown")
            else logging.INFO,
            f"Helper reply: command={command} request_id={identifier} "
            f"status={outcome[0]} reason={outcome[1]} code={code}; "
            "power_submission_is_not_execution_confirmation=True",
        )
        return outcome

    @Slot(int, object, object)
    def _receive_result(
        self,
        serial: int,
        status: Status,
        reason: Reason,
    ) -> None:
        """
        Drop retired callbacks while releasing the worker occupancy.

        :param serial: Finished generation.
        :type serial: int
        :param status: Primary outcome.
        :type status: Status
        :param reason: Sanitized evidence category.
        :type reason: Reason
        :return: None.
        :rtype: None
        """

        self._action_running = False
        if self._closed.is_set() or serial != self._action_serial:
            return
        callback, self._callback = self._callback, None
        if callback is not None:
            callback(status, reason)

    @Slot(int, object, object)
    def _receive_shred(
        self,
        serial: int,
        result: ResponseResult,
        delivered: Event,
    ) -> None:
        """
        Deliver correlated file-operation evidence on the Qt thread.

        :param serial: Active generation.
        :type serial: int
        :param result: Immutable shredding result.
        :type result: ResponseResult
        :param delivered: Bounded off-thread delivery acknowledgement.
        :type delivered: threading.Event
        :return: None.
        :rtype: None
        """

        try:
            if not self._closed.is_set() and serial == self._action_serial:
                self.shred_result.emit(result)
        finally:
            delivered.set()

    def start_self_test(
        self,
        rounds: int,
        workspace: Path,
    ) -> bool:
        """
        Run authorized canary rounds; incident responses cancel them.

        The worker never sends power commands. A response can collide
        with at most one millisecond-long canary SHRED, because it
        must first finish its own verified connect and STATUS.

        :param rounds: Bounded number of rounds.
        :type rounds: int
        :param workspace: App-created canary directory.
        :type workspace: pathlib.Path
        :return: Whether the worker was started.
        :rtype: bool
        """

        if (
            self._closed.is_set()
            or not self.enabled
            or self._action_running
            or self.self_test_running
        ):
            return False
        self._self_test_serial += 1
        serial = self._self_test_serial
        cancelled = Event()
        self._self_test_cancel = cancelled

        def progress(report: StressReport) -> None:
            """
            Forward a running snapshot to the Qt thread.

            :param report: Report updated after each round.
            :type report: StressReport
            :return: None.
            :rtype: None
            """

            self._self_test.emit(serial, report, False)

        def worker() -> None:
            """
            Report sanitized results, including worker failures.

            :return: None.
            :rtype: None
            """

            import asyncio

            try:
                report = asyncio.run(
                    run_stress(
                        self._factory,
                        rounds,
                        workspace=workspace,
                        simulation=False,
                        cancelled=cancelled,
                        progress=progress,
                        response_probe=True,
                    )
                )
            except Exception as error:  # noqa: BLE001 -- Worker boundary.
                LOGGER.warning(
                    f"Helper self-test failed: category={type(error).__name__}"
                )
                report = StressReport(rounds, cancelled=cancelled.is_set())
                report.fail("worker", type(error).__name__)
            self._self_test.emit(serial, report, True)

        self.self_test_running = True
        try:
            Thread(target=worker, daemon=True).start()
        except RuntimeError:
            self.self_test_running = False
            LOGGER.error("Helper self-test worker could not start")
            return False
        return True

    def cancel_self_test(self) -> None:
        """
        Stop the self-test before its next exchange or round.

        :return: None.
        :rtype: None
        """

        self._self_test_cancel.set()

    @Slot(int, object, bool)
    def _receive_self_test(
        self,
        serial: int,
        report: StressReport,
        finished: bool,
    ) -> None:
        """
        Publish current self-test snapshots on the Qt thread.

        :param serial: Self-test generation.
        :type serial: int
        :param report: Progress or final report.
        :type report: StressReport
        :param finished: Whether the worker ended.
        :type finished: bool
        :return: None.
        :rtype: None
        """

        if serial != self._self_test_serial:
            return
        if finished:
            self.self_test_running = False
        if self._closed.is_set():
            return
        if finished:
            self.self_test_finished.emit(report)
        else:
            self.self_test_progress.emit(report)

    def cancel(self) -> None:
        """
        Retire tracking without claiming sent actions were undone.

        :return: None.
        :rtype: None
        """

        self._cancel.set()
        self._action_serial += 1
        self._callback = None

    def close(self) -> None:
        """
        Suppress late delivery and dispatch without joining threads.

        :return: None.
        :rtype: None
        """

        self._closed.set()
        try:
            self._probe_queue.put_nowait(None)
        except Full:
            pass
        self._privacy_callback = None
        try:
            self._privacy_queue.put_nowait(False)
        except Full:
            pass
        self.cancel_self_test()
        self.cancel()


class _HealthConnection:
    """
    Reuse transport, never health or authorization decisions.
    """

    def __init__(
        self,
        factory: Callable[[], HelperClient],
        version_checked: Event,
    ) -> None:
        """
        Prepare state owned exclusively by the health worker's loop.

        :param factory: Factory for authenticated protocol clients.
        :type factory: Callable[[], HelperClient]
        :param version_checked: Service-wide diagnostic success marker.
        :type version_checked: threading.Event
        :return: None.
        :rtype: None
        """

        self._factory = factory
        self._version_checked = version_checked
        self._client: HelperClient | None = None
        self._connected_at = 0.0
        self._last_check = 0.0
        self._probes = 0

    async def retire(self) -> None:
        """
        Release the socket on its owner loop without blocking Qt.

        :return: None.
        :rtype: None
        """

        import asyncio

        client, self._client = self._client, None
        if client is not None:
            client.close()
            await asyncio.sleep(0)

    async def _status_response(self) -> tuple[HelperClient, HelperResponse]:
        """
        Connect health-only or request fresh STATUS on this socket.

        :return: Active client and its current status response.
        :rtype: tuple[HelperClient, HelperResponse]
        """

        if self._client is None:
            connected_at = continuous_monotonic()
            self._client = self._factory()
            client = self._client
            response = await client.connect(health_only=True)
            self._connected_at = connected_at
            self._probes = 0
            return client, response
        client = self._client
        return client, await client.request("STATUS", timeout=10)

    def _connection_expired(self) -> bool:
        """
        Determine whether the health-only connection has expired.

        :return: Whether age, idle or probe count reached its limit.
        :rtype: bool
        """

        now = continuous_monotonic()
        return (
            now - self._connected_at >= HEALTH_REUSE_SECONDS
            or now - self._last_check >= HEALTH_IDLE_SECONDS
            or self._probes >= HEALTH_MAX_PROBES
        )

    async def _validate_status(
        self,
        client: HelperClient,
        response: HelperResponse,
    ) -> HelperHealth:
        """
        Validate release and readiness before recording probe success.

        :param client: Authenticated health-only transport.
        :type client: HelperClient
        :param response: LOGIN or fresh STATUS response.
        :type response: HelperResponse
        :return: Validated current helper health.
        :rtype: HelperHealth
        """

        if not self._version_checked.is_set():
            validate_release(
                await client.request("VERSION", timeout=STATUS_TIMEOUT_SECONDS)
            )
        validate_release(response)
        health = validated_health(response)
        self._version_checked.set()
        self._last_check = continuous_monotonic()
        self._probes += 1
        return health

    async def check(self) -> HelperHealth:
        """
        Read current health without replaying failed exchanges.

        :return: Fresh, strictly validated readiness and capabilities.
        :rtype: HelperHealth
        :raises ProtocolError: If helper evidence is invalid.
        """

        import asyncio

        if self._connection_expired():
            await self.retire()
        try:
            async with asyncio.timeout(12):
                client, response = await self._status_response()
                return await self._validate_status(client, response)
        except BaseException:
            await self.retire()
            raise


class _PrivacyConnection:
    """
    Retain transport only; never cache the result of an access probe.
    """

    def __init__(
        self,
        factory: Callable[[], HelperClient],
    ) -> None:
        """
        Prepare worker-owned state without accessing the helper.

        :param factory: Factory for a fresh authenticated client.
        :type factory: Callable[[], HelperClient]
        :return: None.
        :rtype: None
        """

        self._factory = factory
        self._client: HelperClient | None = None
        self._connected_at = 0.0
        self._probes = 0

    async def retire(self) -> None:
        """
        Close transport on its owner loop and process pending callbacks.

        :return: None.
        :rtype: None
        """

        import asyncio

        client, self._client = self._client, None
        if client is not None:
            client.close()
            await asyncio.sleep(0)

    async def check(self) -> str:
        """
        Probe anew without reconnecting after a failed exchange.

        :return: Validated accessible, denied or unavailable state.
        :rtype: str
        :raises ProtocolError: If helper evidence is invalid.
        """

        import asyncio

        if (
            continuous_monotonic() - self._connected_at
            >= PRIVACY_REUSE_SECONDS
            or self._probes >= PRIVACY_MAX_PROBES
        ):
            await self.retire()
        reused = self._client is not None
        started = perf_counter()
        phase = "connect"
        try:
            async with asyncio.timeout(20):
                if self._client is None:
                    self._client = self._factory()
                    login = await self._client.connect()
                    LOGGER.debug(
                        "Helper privacy timing: phase=connect "
                        f"elapsed_ms={(perf_counter() - started) * 1000:.1f}"
                    )
                    phase = "login_validation"
                    validated_health(login)
                    capabilities = login["data"].get("capabilities")
                    if (
                        not isinstance(capabilities, dict)
                        or capabilities.get("privacy_access_probe") is not True
                    ):
                        phase = "unsupported"
                        await self.retire()
                        return "unavailable"
                    self._connected_at = continuous_monotonic()
                    self._probes = 0
                phase = "probe"
                phase_started = perf_counter()
                self._probes += 1
                reply = await self._client.request(
                    "PRIVACY_ACCESS", timeout=12
                )
                state = reply["data"].get("access")
                if (
                    reply["outcome"] != "completed"
                    or reply["code"] != "ok"
                    or not isinstance(state, str)
                    or state not in ("accessible", "denied", "unavailable")
                ):
                    raise ProtocolError("Privacy probe unconfirmed")
                probe_ms = (perf_counter() - phase_started) * 1000
                LOGGER.debug(
                    "Helper privacy timing: phase=probe "
                    f"elapsed_ms={probe_ms:.1f} state={state}"
                )
                if state != "accessible":
                    await self.retire()
                phase = "completed"
                return state
        except BaseException:
            await self.retire()
            raise
        finally:
            LOGGER.debug(
                "Helper privacy timing: phase=total "
                f"elapsed_ms={(perf_counter() - started) * 1000:.1f} "
                f"last_phase={phase} reused_connection={reused}"
            )
