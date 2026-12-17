#!/usr/bin/env python3

"""
platform/helper_stress.py: Repeat bounded helper rounds with canaries.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import math
import os
import secrets
import shutil
import stat
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from random import Random
from threading import Event
from time import perf_counter
from typing import TypeVar, cast
from uuid import uuid4

from core.platform.helper_client import (
    HelperClient,
    HelperResponse,
    ProtocolError,
)

T = TypeVar("T")
MAX_ROUNDS = 1000
MAX_CONSECUTIVE_FAILURES = 5
# Mirrors the helper's eight-socket limit in server.rs.
HELPER_CONNECTIONS = 8
# Installed helpers keep one slot for the app's health monitor and one
# for an incident response, which connects once without retrying.
RESERVED_CONNECTIONS = 2
PRODUCTION_BURST = HELPER_CONNECTIONS - RESERVED_CONNECTIONS - 1
SIMULATION_BURST = HELPER_CONNECTIONS - 1
BURST_EVERY = 2
# Lets the helper reap closed sockets before the next full burst.
SETTLE_SECONDS = 0.25
CANARY_BYTES = (4096, 65_536)
STATUS_TIMEOUT_SECONDS = 10
PERMISSIONS_TIMEOUT_SECONDS = 125
SHRED_TIMEOUT_SECONDS = 125
PHASES = (
    "connect",
    "status",
    "overlap",
    "response_readiness",
    "capacity",
    "permissions",
    "shred",
)


@dataclass
class StressReport:
    """
    Collect sanitized per-phase latencies and failure categories.

    :param rounds: Requested number of rounds.
    :type rounds: int
    :param completed: Rounds that finished without a failure.
    :type completed: int
    :param attempted: Rounds that were started.
    :type attempted: int
    :param cancelled: Whether the run stopped before its last round.
    :type cancelled: bool
    :param stop_reason: Known internal reason for stopping early.
    :type stop_reason: str
    :param shredded: Canaries the helper deleted and disk confirmed.
    :type shredded: int
    :param skipped_shredding: Why canary rounds were not sent.
    :type skipped_shredding: str
    :param failures: Failure counts keyed by phase and category.
    :type failures: dict[str, int]
    :param latencies: Successful exchange durations per phase in ms.
    :type latencies: dict[str, list[float]]
    """

    rounds: int
    completed: int = 0
    attempted: int = 0
    cancelled: bool = False
    stop_reason: str = ""
    shredded: int = 0
    skipped_shredding: str = ""
    failures: dict[str, int] = field(default_factory=dict)
    latencies: dict[str, list[float]] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        """
        Require every requested round without any failure.

        :return: Whether the run is a complete success.
        :rtype: bool
        """

        return (
            not self.cancelled
            and not self.failures
            and self.completed == self.rounds
        )

    def fail(
        self,
        phase: str,
        category: str,
    ) -> None:
        """
        Count one failure without retaining paths or helper data.

        :param phase: Exchange that failed.
        :type phase: str
        :param category: Exception class or protocol code.
        :type category: str
        :return: None.
        :rtype: None
        """

        key = f"{phase}:{category}"
        self.failures[key] = self.failures.get(key, 0) + 1

    def failure_categories(self) -> str:
        """
        List failure categories with their counts for diagnosis.

        :return: Sorted ``phase:category×count`` items, or "".
        :rtype: str
        """

        return ", ".join(
            f"{key}×{count}" for key, count in sorted(self.failures.items())
        )

    def percentile(
        self,
        phase: str,
        fraction: float,
    ) -> float | None:
        """
        Use nearest-rank percentiles for small samples.

        :param phase: Measured exchange.
        :type phase: str
        :param fraction: Percentile between 0 and 1.
        :type fraction: float
        :return: Duration in milliseconds, or None without samples.
        :rtype: float or None
        """

        samples = sorted(self.latencies.get(phase, ()))
        if not samples:
            return None
        rank = max(1, math.ceil(fraction * len(samples)))
        return samples[min(rank, len(samples)) - 1]

    def summary(self) -> str:
        """
        Format a canonical English line for logs and event history.

        :return: Rounds, failures and latency percentiles.
        :rtype: str
        """

        failures = f"Failures: {sum(self.failures.values())}"
        if self.failures:
            failures += f" ({self.failure_categories()})"
        parts = [
            f"Rounds: {self.completed}/{self.rounds}",
            f"Started rounds: {self.attempted}",
            failures,
        ]
        for phase in PHASES:
            median = self.percentile(phase, 0.5)
            tail = self.percentile(phase, 0.99)
            if median is not None and tail is not None:
                parts.append(
                    f"{phase}: p50 {median:.0f} ms, p99 {tail:.0f} ms"
                )
        if self.skipped_shredding:
            parts.append(f"Shredding skipped: {self.skipped_shredding}")
        return " · ".join(parts)


class _RoundFailed(Exception):
    """
    Stop one round after its failure has been counted.
    """


def create_workspace(
    parent: Path,
    prefix: str,
) -> Path:
    """
    Create a fresh private directory that only this run uses.

    :param parent: Existing directory inside an approved helper root.
    :type parent: pathlib.Path
    :param prefix: Recognizable hidden directory name prefix.
    :type prefix: str
    :return: New directory with owner-only permissions.
    :rtype: pathlib.Path
    """

    path = parent / f"{prefix}{secrets.token_hex(6)}"
    path.mkdir(mode=0o700)
    return path


def remove_workspace(path: Path) -> int:
    """
    Delete leftover canaries and their run directory.

    :param path: Directory returned by ``create_workspace``.
    :type path: pathlib.Path
    :return: Number of canaries that were still present.
    :rtype: int
    """

    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return 0
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid():
        raise OSError("Unexpected self-test workspace")
    leftovers = sum(1 for _ in path.iterdir())
    shutil.rmtree(path)
    return leftovers


def _canary(
    workspace: Path,
    index: int,
    rng: Random,
) -> str:
    """
    Write one exclusive random file for the helper to delete.

    :param workspace: Private run directory.
    :type workspace: pathlib.Path
    :param index: Round number used in the file name.
    :type index: int
    :param rng: Deterministic size source.
    :type rng: random.Random
    :return: Absolute canary path.
    :rtype: str
    """

    path = workspace / f"canary-{index:04d}.bin"
    descriptor = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
    )
    with os.fdopen(descriptor, "wb") as file:
        file.write(secrets.token_bytes(rng.randint(*CANARY_BYTES)))
    return str(path)


def _status(
    response: HelperResponse,
    simulation: bool,
) -> tuple[bool, bool]:
    """
    Validate readiness and decide whether canary work is safe.

    :param response: STATUS reply.
    :type response: HelperResponse
    :param simulation: Whether a fixture server is expected.
    :type simulation: bool
    :return: Filesystem capability and preemptible permission checks.
    :rtype: tuple[bool, bool]
    :raises ProtocolError: If status is malformed or not ready.
    """

    data = response["data"]
    capabilities = data.get("capabilities")
    journal = data.get("journal")
    if (
        response["outcome"] != "completed"
        or response["code"] != "ok"
        or data.get("simulation") is not simulation
        or data.get("ready") is not True
        or not isinstance(capabilities, dict)
        or type(capabilities.get("filesystem")) is not bool
        or not isinstance(journal, dict)
    ):
        raise ProtocolError("Invalid helper status")
    if journal.get("warning") is not False:
        raise ProtocolError("Helper journal capacity is low")
    return (
        capabilities["filesystem"],
        capabilities.get("permissions_preemption") is True,
    )


async def _timed(
    report: StressReport,
    phase: str,
    operation: Awaitable[T],
) -> T:
    """
    Record successful latency and count failures by category.

    :param report: Shared run report.
    :type report: StressReport
    :param phase: Measured exchange.
    :type phase: str
    :param operation: Exchange to await.
    :type operation: Awaitable[T]
    :return: Exchange result.
    :rtype: T
    :raises _RoundFailed: If the exchange raised.
    """

    started = perf_counter()
    try:
        result = await operation
    except Exception as error:
        report.fail(phase, type(error).__name__)
        raise _RoundFailed from error
    report.latencies.setdefault(phase, []).append(
        (perf_counter() - started) * 1000
    )
    return result


async def _settled(operations: list[Awaitable[object]]) -> list[object]:
    """
    Await every exchange before failing so no task outlives its socket.

    :param operations: Concurrent exchanges wrapped by ``_timed``.
    :type operations: list[Awaitable[object]]
    :return: Results in operation order.
    :rtype: list[object]
    :raises _RoundFailed: If any exchange failed.
    """

    import asyncio

    results = await asyncio.gather(*operations, return_exceptions=True)
    if any(isinstance(result, BaseException) for result in results):
        raise _RoundFailed
    return results


async def _refused(
    factory: Callable[[], HelperClient],
    report: StressReport,
) -> None:
    """
    Require the helper to close a client beyond its socket limit.

    :param factory: Client factory for the tested endpoint.
    :type factory: Callable[[], HelperClient]
    :param report: Shared run report.
    :type report: StressReport
    :return: None.
    :rtype: None
    :raises _RoundFailed: If the extra client logged in or hung.
    """

    client = factory()
    started = perf_counter()
    try:
        await client.connect(health_only=True)
    except TimeoutError:
        report.fail("capacity", "TimeoutError")
        raise _RoundFailed from None
    except (OSError, EOFError, ProtocolError):
        report.latencies.setdefault("capacity", []).append(
            (perf_counter() - started) * 1000
        )
        return
    finally:
        client.close()
    report.fail("capacity", "accepted")
    raise _RoundFailed


async def _burst(
    factory: Callable[[], HelperClient],
    report: StressReport,
    size: int,
    overflow: bool,
) -> None:
    """
    Hold concurrent health-only logins like parallel app probes.

    :param factory: Client factory for the tested endpoint.
    :type factory: Callable[[], HelperClient]
    :param report: Shared run report.
    :type report: StressReport
    :param size: Extra connections opened at the same time.
    :type size: int
    :param overflow: Also require one more client to be refused.
    :type overflow: bool
    :return: None.
    :rtype: None
    :raises _RoundFailed: If any login or the capacity check failed.
    """

    clients = [factory() for _ in range(size)]
    try:
        await _settled(
            [
                _timed(report, "overlap", client.connect(health_only=True))
                for client in clients
            ]
        )
        if overflow:
            await _refused(factory, report)
    finally:
        for client in clients:
            client.close()


async def _response_readiness(
    factory: Callable[[], HelperClient],
    simulation: bool,
) -> None:
    """
    Verify action-style connection and status without taking action.

    :param factory: Client factory for the tested endpoint.
    :type factory: Callable[[], HelperClient]
    :param simulation: Whether the fixture server is expected.
    :type simulation: bool
    :return: None.
    :rtype: None
    """

    client = factory()
    try:
        await client.connect()
        response = await client.request(
            "STATUS", timeout=STATUS_TIMEOUT_SECONDS
        )
        _status(response, simulation)
    finally:
        client.close()


def _expect(
    report: StressReport,
    phase: str,
    response: HelperResponse,
    simulation: bool,
) -> None:
    """
    Require a confirmed or explicitly simulated successful reply.

    :param report: Shared run report.
    :type report: StressReport
    :param phase: Exchange being checked.
    :type phase: str
    :param response: Correlated helper reply.
    :type response: HelperResponse
    :param simulation: Whether a fixture server is expected.
    :type simulation: bool
    :return: None.
    :rtype: None
    :raises _RoundFailed: If the helper did not confirm success.
    """

    expected = "simulated" if simulation else "completed"
    if response["outcome"] != expected or response["code"] != "ok":
        report.fail(phase, f"{response['outcome']}_{response['code']}")
        raise _RoundFailed


async def _round(
    factory: Callable[[], HelperClient],
    report: StressReport,
    index: int,
    workspace: Path | None,
    simulation: bool,
    rng: Random,
    burst: int,
    overflow: bool,
    response_probe: bool,
) -> None:
    """
    Authenticate, query and optionally delete one canary.

    :param factory: Client factory for the tested endpoint.
    :type factory: Callable[[], HelperClient]
    :param report: Shared run report.
    :type report: StressReport
    :param index: Zero-based round number.
    :type index: int
    :param workspace: Canary directory, or None for read-only rounds.
    :type workspace: pathlib.Path or None
    :param simulation: Whether a fixture server is expected.
    :type simulation: bool
    :param rng: Deterministic size source.
    :type rng: random.Random
    :param burst: Extra concurrent logins, cycling from one upwards.
    :type burst: int
    :param overflow: Probe the socket limit at the largest burst.
    :type overflow: bool
    :param response_probe: Include a read-only action-style connection.
    :type response_probe: bool
    :return: None.
    :rtype: None
    :raises _RoundFailed: If any exchange failed.
    """

    client = factory()
    try:
        await _timed(report, "connect", client.connect())
        status = _timed(
            report,
            "status",
            client.request("STATUS", timeout=STATUS_TIMEOUT_SECONDS),
        )
        if burst and index % BURST_EVERY == BURST_EVERY - 1:
            # Concurrent peer verification caused the 1.0.0 denial.
            size = 1 + index // BURST_EVERY % burst
            operations: list[Awaitable[object]] = [
                status,
                _burst(
                    factory,
                    report,
                    size - int(response_probe),
                    overflow and size == burst,
                ),
            ]
            if response_probe:
                operations.append(
                    _timed(
                        report,
                        "response_readiness",
                        _response_readiness(factory, simulation),
                    )
                )
            results = await _settled(operations)
            response = cast(HelperResponse, results[0])
        else:
            response = await status
        try:
            filesystem, preemptible = _status(response, simulation)
        except ProtocolError as error:
            report.fail("status", str(error).replace(" ", "_").lower())
            raise _RoundFailed from error
        if workspace is None:
            return
        if not filesystem:
            report.skipped_shredding = "no_filesystem_scope"
            return
        canary = _canary(workspace, index, rng)
        if preemptible:
            _expect(
                report,
                "permissions",
                await _timed(
                    report,
                    "permissions",
                    client.request(
                        "PERMISSIONS",
                        paths=[canary],
                        timeout=PERMISSIONS_TIMEOUT_SECONDS,
                    ),
                ),
                simulation,
            )
        _expect(
            report,
            "shred",
            await _timed(
                report,
                "shred",
                client.request(
                    "SHRED",
                    paths=[canary],
                    request_id=uuid4().hex,
                    timeout=SHRED_TIMEOUT_SECONDS,
                ),
            ),
            simulation,
        )
        if simulation:
            Path(canary).unlink()
        elif os.path.lexists(canary):
            report.fail("shred", "still_present")
            raise _RoundFailed
        else:
            report.shredded += 1
    finally:
        client.close()


async def _pause(
    seconds: float,
    cancelled: Event,
) -> None:
    """
    Wait between rounds while reacting to cancellation quickly.

    :param seconds: Requested pause.
    :type seconds: float
    :param cancelled: Stop marker.
    :type cancelled: threading.Event
    :return: None.
    :rtype: None
    """

    import asyncio

    deadline = perf_counter() + seconds
    while not cancelled.is_set():
        remaining = deadline - perf_counter()
        if remaining <= 0:
            return
        await asyncio.sleep(min(remaining, 0.05))


async def _interruptible(
    operation: Awaitable[None],
    cancelled: Event,
) -> bool:
    """
    Close an in-flight round's sockets as soon as a stop is requested.

    :param operation: One round.
    :type operation: Awaitable[None]
    :param cancelled: Stop marker set by alarms or the user.
    :type cancelled: threading.Event
    :return: Whether the round was interrupted.
    :rtype: bool
    :raises _RoundFailed: If the round failed before any stop.
    """

    import asyncio
    import contextlib

    task = asyncio.ensure_future(operation)
    while not task.done():
        if cancelled.is_set():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, _RoundFailed):
                await task
            return True
        await asyncio.wait({task}, timeout=0.05)
    task.result()
    return False


async def run_stress(
    factory: Callable[[], HelperClient],
    rounds: int,
    *,
    workspace: Path | None,
    simulation: bool,
    cancelled: Event,
    interval: tuple[float, float] = (0.1, 2.0),
    seed: int | None = None,
    progress: Callable[[StressReport], None] | None = None,
    burst: int = PRODUCTION_BURST,
    overflow: bool = False,
    response_probe: bool = False,
) -> StressReport:
    """
    Repeat fresh authenticated rounds and never send power commands.

    :param factory: Client factory for the tested endpoint.
    :type factory: Callable[[], HelperClient]
    :param rounds: Number of rounds, at most ``MAX_ROUNDS``.
    :type rounds: int
    :param workspace: Private canary directory, or None for read-only.
    :type workspace: pathlib.Path or None
    :param simulation: Whether a fixture server is expected.
    :type simulation: bool
    :param cancelled: Stops before the next exchange or round.
    :type cancelled: threading.Event
    :param interval: Random pause bounds between rounds in seconds.
    :type interval: tuple[float, float]
    :param seed: Reproducible pause and canary-size sequence.
    :type seed: int or None
    :param progress: Called after every round.
    :type progress: Callable[[StressReport], None] or None
    :param burst: Largest number of extra concurrent logins.
    :type burst: int
    :param overflow: Require a refused client beyond the socket limit;
        only the simulation server may be filled completely.
    :type overflow: bool
    :param response_probe: Replace one burst login with a read-only
        action-style connection and STATUS.
    :type response_probe: bool
    :return: Sanitized results.
    :rtype: StressReport
    """

    if not 0 < rounds <= MAX_ROUNDS:
        raise ValueError("Invalid round count")
    if not 0 <= interval[0] <= interval[1] <= 60:
        raise ValueError("Invalid round interval")
    if (
        not 0
        <= burst
        <= (SIMULATION_BURST if simulation else PRODUCTION_BURST)
    ):
        raise ValueError("Burst would occupy reserved helper connections")
    if overflow and (not simulation or burst != SIMULATION_BURST):
        raise ValueError("Capacity probes need a full simulation burst")
    if response_probe and (not burst or overflow):
        raise ValueError("Response probes need a non-overflow burst")
    rng = Random(seed)  # noqa: S311 -- Reproducible pauses and sizes only.
    report = StressReport(rounds)
    consecutive = 0
    for index in range(rounds):
        if cancelled.is_set():
            report.cancelled = True
            break
        report.attempted += 1
        try:
            if await _interruptible(
                _round(
                    factory,
                    report,
                    index,
                    workspace,
                    simulation,
                    rng,
                    burst,
                    overflow,
                    response_probe,
                ),
                cancelled,
            ):
                report.cancelled = True
                break
        except _RoundFailed:
            consecutive += 1
        else:
            report.completed += 1
            consecutive = 0
        if progress is not None:
            progress(report)
        if consecutive >= MAX_CONSECUTIVE_FAILURES:
            report.cancelled = report.attempted < rounds
            if report.cancelled:
                report.stop_reason = "Failure limit reached"
            break
        if index + 1 < rounds:
            pause = rng.uniform(*interval)
            if burst and index % BURST_EVERY == BURST_EVERY - 1:
                pause = max(pause, SETTLE_SECONDS)
            await _pause(pause, cancelled)
    return report
