#!/usr/bin/env python3

"""
platform/test_helper_stress.py: Check helper self-test rounds offline.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import asyncio
import os
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path
from threading import Event
from typing import cast

from core.platform.helper_client import HelperClient, HelperResponse
from core.platform.helper_stress import (
    HELPER_CONNECTIONS,
    MAX_CONSECUTIVE_FAILURES,
    MAX_ROUNDS,
    PRODUCTION_BURST,
    RESERVED_CONNECTIONS,
    SIMULATION_BURST,
    StressReport,
    create_workspace,
    remove_workspace,
    run_stress,
)


class FakeHelper:
    """
    Record commands and emulate a production helper's file effects.
    """

    def __init__(self) -> None:
        """
        Start with a ready helper that deletes requested canaries.

        :return: None.
        :rtype: None
        """

        self.commands: list[str] = []
        self.health_only = 0
        self.delete = True
        self.filesystem = True
        self.journal_warning = False
        self.simulation = False
        self.hang = False
        self.open = 0
        self.peak = 0
        self.refused = 0

    def client(self) -> HelperClient:
        """
        Create one fake connection.

        :return: Client-compatible fake.
        :rtype: HelperClient
        """

        return cast(HelperClient, FakeClient(self))


class FakeClient:
    """
    Answer the subset of the protocol that stress rounds use.
    """

    def __init__(
        self,
        helper: FakeHelper,
    ) -> None:
        """
        Bind to shared fake helper state.

        :param helper: Shared state and command log.
        :type helper: FakeHelper
        :return: None.
        :rtype: None
        """

        self.helper = helper
        self.connected = False

    async def connect(
        self,
        *,
        health_only: bool = False,
    ) -> HelperResponse:
        """
        Accept logins up to the helper's socket limit.

        :param health_only: Whether only health access is requested.
        :type health_only: bool
        :return: Successful login reply.
        :rtype: HelperResponse
        :raises ConnectionResetError: If every socket is in use.
        """

        if self.helper.open >= HELPER_CONNECTIONS:
            self.helper.refused += 1
            raise ConnectionResetError
        self.helper.open += 1
        self.connected = True
        self.helper.peak = max(self.helper.peak, self.helper.open)
        self.helper.health_only += health_only
        if health_only and self.helper.hang:
            await asyncio.sleep(3600)
        return self._reply({})

    async def request(
        self,
        command: str,
        *,
        paths: list[str] | None = None,
        request_id: str | None = None,
        timeout: float = 0,
    ) -> HelperResponse:
        """
        Emulate STATUS, PERMISSIONS and SHRED.

        :param command: Protocol command.
        :type command: str
        :param paths: Requested targets.
        :type paths: list[str] or None
        :param request_id: Mutation identity.
        :type request_id: str or None
        :param timeout: Ignored exchange deadline.
        :type timeout: float
        :return: Completed reply.
        :rtype: HelperResponse
        """

        self.helper.commands.append(command)
        if command == "STATUS":
            return self._reply(
                {
                    "simulation": self.helper.simulation,
                    "ready": True,
                    "capabilities": {
                        "filesystem": self.helper.filesystem,
                        "permissions_preemption": True,
                    },
                    "journal": {"warning": self.helper.journal_warning},
                }
            )
        if self.helper.simulation and command != "STATUS":
            return self._reply({}, "simulated")
        if command == "SHRED" and self.helper.delete:
            for path in paths or ():
                os.unlink(path)
        return self._reply({})

    def close(self) -> None:
        """
        Release this client's socket slot once.

        :return: None.
        :rtype: None
        """

        if self.connected:
            self.connected = False
            self.helper.open -= 1

    @staticmethod
    def _reply(
        data: dict[str, object],
        outcome: str = "completed",
    ) -> HelperResponse:
        """
        Build a successful reply.

        :param data: Reply payload.
        :type data: dict[str, object]
        :param outcome: Completed or simulated execution.
        :type outcome: str
        :return: Protocol-shaped reply.
        :rtype: HelperResponse
        """

        return cast(
            HelperResponse,
            {"outcome": outcome, "code": "ok", "data": data},
        )


class HelperStressTests(unittest.TestCase):
    """
    Verify canary handling, failure accounting and cancellation.
    """

    def setUp(self) -> None:
        """
        Create a private canary directory.

        :return: None.
        :rtype: None
        """

        self.parent = tempfile.TemporaryDirectory()
        self.addCleanup(self.parent.cleanup)
        self.workspace = create_workspace(Path(self.parent.name), ".t-")
        self.helper = FakeHelper()

    def run_rounds(
        self,
        rounds: int,
        cancelled: Event | None = None,
    ) -> StressReport:
        """
        Run without pauses against the fake helper.

        :param rounds: Requested rounds.
        :type rounds: int
        :param cancelled: Optional stop marker.
        :type cancelled: threading.Event or None
        :return: Final report.
        :rtype: StressReport
        """

        return asyncio.run(
            run_stress(
                self.helper.client,
                rounds,
                workspace=self.workspace,
                simulation=False,
                cancelled=cancelled or Event(),
                interval=(0, 0),
                seed=1,
            )
        )

    def test_confirms_each_canary_and_never_sends_power(self) -> None:
        """
        Shred one verified canary per round and overlap health logins.

        :return: None.
        :rtype: None
        """

        report = self.run_rounds(8)

        self.assertTrue(report.passed)
        self.assertEqual(report.shredded, 8)
        # Every second round adds one to four concurrent health logins.
        self.assertEqual(self.helper.health_only, 1 + 2 + 3 + 4)
        self.assertEqual(self.helper.open, 0)
        self.assertEqual(
            set(self.helper.commands), {"STATUS", "PERMISSIONS", "SHRED"}
        )
        self.assertEqual(list(self.workspace.iterdir()), [])
        self.assertIn("Rounds: 8/8", report.summary())

    def test_response_readiness_uses_bounded_normal_connections(self) -> None:
        """
        Probe readiness during bursts without power commands.

        :return: None.
        :rtype: None
        """

        original_connect = FakeClient.connect

        async def yielding_connect(
            client: FakeClient,
            *,
            health_only: bool = False,
        ) -> HelperResponse:
            """
            Allow concurrent fixture connections to overlap.

            :param client: Fixture client.
            :type client: FakeClient
            :param health_only: Whether to open a health-only session.
            :type health_only: bool
            :return: Fixture login response.
            :rtype: HelperResponse
            """

            response = await original_connect(client, health_only=health_only)
            await asyncio.sleep(0.01)
            return response

        with unittest.mock.patch.object(
            FakeClient, "connect", yielding_connect
        ):
            report = asyncio.run(
                run_stress(
                    self.helper.client,
                    10,
                    workspace=self.workspace,
                    simulation=False,
                    cancelled=Event(),
                    interval=(0, 0),
                    seed=1,
                    response_probe=True,
                )
            )

        self.assertTrue(report.passed)
        self.assertEqual(len(report.latencies["response_readiness"]), 5)
        self.assertEqual(self.helper.peak, 6)
        self.assertEqual(self.helper.open, 0)
        self.assertEqual(report.shredded, 10)
        self.assertEqual(
            set(self.helper.commands), {"STATUS", "PERMISSIONS", "SHRED"}
        )
        self.assertIn("Started rounds: 10", report.summary())

    def test_response_readiness_failure_is_reported(self) -> None:
        """
        Count failed readiness exchanges as failed rounds.

        :return: None.
        :rtype: None
        """

        with unittest.mock.patch(
            "core.platform.helper_stress._response_readiness",
            side_effect=TimeoutError,
        ):
            report = asyncio.run(
                run_stress(
                    self.helper.client,
                    2,
                    workspace=self.workspace,
                    simulation=False,
                    cancelled=Event(),
                    interval=(0, 0),
                    response_probe=True,
                )
            )

        self.assertFalse(report.passed)
        self.assertEqual(report.completed, 1)
        self.assertEqual(report.attempted, 2)
        self.assertEqual(
            report.failures, {"response_readiness:TimeoutError": 1}
        )
        self.assertEqual(self.helper.open, 0)

    def test_cancellation_closes_an_inflight_response_probe(self) -> None:
        """
        An incident stop retires the additional connection as well.

        :return: None.
        :rtype: None
        """

        cancelled = Event()
        original_connect = FakeClient.connect
        normal_connects = 0

        async def stop_during_probe(
            client: FakeClient,
            *,
            health_only: bool = False,
        ) -> HelperResponse:
            """
            Request cancellation while the response probe is connecting.

            :param client: Fixture client.
            :type client: FakeClient
            :param health_only: Whether to open a health-only session.
            :type health_only: bool
            :return: Fixture login response.
            :rtype: HelperResponse
            """

            nonlocal normal_connects
            response = await original_connect(client, health_only=health_only)
            if not health_only:
                normal_connects += 1
                if normal_connects == 3:
                    cancelled.set()
                    await asyncio.sleep(30)
            return response

        with unittest.mock.patch.object(
            FakeClient, "connect", stop_during_probe
        ):
            report = asyncio.run(
                run_stress(
                    self.helper.client,
                    2,
                    workspace=self.workspace,
                    simulation=False,
                    cancelled=cancelled,
                    interval=(0, 0),
                    response_probe=True,
                )
            )

        self.assertTrue(report.cancelled)
        self.assertEqual(report.completed, 1)
        self.assertEqual(report.attempted, 2)
        self.assertEqual(self.helper.open, 0)
        self.assertNotIn("SHUTDOWN", self.helper.commands)
        self.assertNotIn("HIBERNATE", self.helper.commands)

    def test_remaining_canary_fails_and_stops_early(self) -> None:
        """
        Treat a success reply without deletion as a failed round.

        :return: None.
        :rtype: None
        """

        self.helper.delete = False

        report = self.run_rounds(20)

        self.assertFalse(report.passed)
        self.assertTrue(report.cancelled)
        self.assertEqual(report.stop_reason, "Failure limit reached")
        self.assertEqual(report.attempted, MAX_CONSECUTIVE_FAILURES)
        self.assertEqual(
            report.failures, {"shred:still_present": MAX_CONSECUTIVE_FAILURES}
        )
        self.assertEqual(
            remove_workspace(self.workspace), MAX_CONSECUTIVE_FAILURES
        )
        self.assertFalse(self.workspace.exists())
        self.assertIn(
            f"Failures: {MAX_CONSECUTIVE_FAILURES} "
            f"(shred:still_present×{MAX_CONSECUTIVE_FAILURES})",
            report.summary(),
        )

    def test_low_journal_capacity_blocks_shredding(self) -> None:
        """
        Never consume journal records once capacity is low.

        :return: None.
        :rtype: None
        """

        self.helper.journal_warning = True

        report = self.run_rounds(1)

        self.assertFalse(report.passed)
        self.assertNotIn("SHRED", self.helper.commands)
        self.assertIn("status:helper_journal_capacity_is_low", report.failures)

    def test_missing_filesystem_scope_skips_canaries(self) -> None:
        """
        Report skipped shredding instead of creating canaries.

        :return: None.
        :rtype: None
        """

        self.helper.filesystem = False

        report = self.run_rounds(2)

        self.assertEqual(report.skipped_shredding, "no_filesystem_scope")
        self.assertNotIn("SHRED", self.helper.commands)
        self.assertEqual(list(self.workspace.iterdir()), [])

    def test_cancellation_and_bounds(self) -> None:
        """
        Stop before any exchange and reject unbounded runs.

        :return: None.
        :rtype: None
        """

        cancelled = Event()
        cancelled.set()

        report = self.run_rounds(5, cancelled)

        self.assertTrue(report.cancelled)
        self.assertEqual(report.attempted, 0)
        self.assertEqual(self.helper.commands, [])
        for rounds in (0, MAX_ROUNDS + 1):
            with self.assertRaises(ValueError):
                self.run_rounds(rounds)

    def test_production_bursts_keep_reserved_connections_free(self) -> None:
        """
        Never let an installed helper's incident slot be occupied.

        :return: None.
        :rtype: None
        """

        report = self.run_rounds(2 * PRODUCTION_BURST)

        self.assertTrue(report.passed)
        self.assertEqual(
            self.helper.peak, HELPER_CONNECTIONS - RESERVED_CONNECTIONS
        )
        self.assertEqual(self.helper.refused, 0)
        for burst, overflow in (
            (PRODUCTION_BURST + 1, False),
            (PRODUCTION_BURST, True),
            (-1, False),
        ):
            with self.assertRaises(ValueError):
                asyncio.run(
                    run_stress(
                        self.helper.client,
                        1,
                        workspace=None,
                        simulation=False,
                        cancelled=Event(),
                        burst=burst,
                        overflow=overflow,
                    )
                )

    def test_simulation_fills_capacity_and_requires_refusal(self) -> None:
        """
        Probe the ninth client only against the private test server.

        :return: None.
        :rtype: None
        """

        self.helper.simulation = True
        report = asyncio.run(
            run_stress(
                self.helper.client,
                2 * SIMULATION_BURST,
                workspace=self.workspace,
                simulation=True,
                cancelled=Event(),
                interval=(0, 0),
                burst=SIMULATION_BURST,
                overflow=True,
            )
        )

        self.assertTrue(report.passed)
        self.assertEqual(self.helper.peak, HELPER_CONNECTIONS)
        self.assertEqual(self.helper.refused, 1)
        self.assertEqual(len(report.latencies["capacity"]), 1)
        self.assertEqual(self.helper.open, 0)

    def test_accepted_extra_client_fails_the_capacity_probe(self) -> None:
        """
        Report a helper that exceeds its socket limit.

        :return: None.
        :rtype: None
        """

        self.helper.simulation = True
        with unittest.mock.patch(
            f"{__name__}.HELPER_CONNECTIONS", HELPER_CONNECTIONS + 1
        ):
            report = asyncio.run(
                run_stress(
                    self.helper.client,
                    2 * SIMULATION_BURST,
                    workspace=self.workspace,
                    simulation=True,
                    cancelled=Event(),
                    interval=(0, 0),
                    burst=SIMULATION_BURST,
                    overflow=True,
                )
            )

        self.assertFalse(report.passed)
        self.assertEqual(report.failures, {"capacity:accepted": 1})
        self.assertEqual(self.helper.open, 0)

    def test_stop_closes_in_flight_connections(self) -> None:
        """
        Release every socket at once when an alarm cancels a round.

        :return: None.
        :rtype: None
        """

        self.helper.hang = True
        cancelled = Event()
        timer = threading.Timer(0.2, cancelled.set)
        timer.start()
        self.addCleanup(timer.cancel)
        started = time.monotonic()

        report = self.run_rounds(4, cancelled)

        self.assertLess(time.monotonic() - started, 2)
        self.assertTrue(report.cancelled)
        self.assertEqual(report.attempted, 2)
        self.assertEqual(report.completed, 1)
        self.assertEqual(report.failures, {})
        self.assertEqual(self.helper.open, 0)

    def test_percentiles_use_nearest_rank(self) -> None:
        """
        Keep small-sample percentiles at observed values.

        :return: None.
        :rtype: None
        """

        samples = [4.0, 1.0, 3.0, 2.0, 6.0, 5.0]
        report = StressReport(6, latencies={"shred": samples})

        self.assertEqual(report.percentile("shred", 0.5), 3.0)
        self.assertEqual(report.percentile("shred", 0.99), 6.0)
        self.assertIsNone(report.percentile("status", 0.5))


if __name__ == "__main__":
    unittest.main()
