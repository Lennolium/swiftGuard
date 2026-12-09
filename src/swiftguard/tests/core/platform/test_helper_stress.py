#!/usr/bin/env python3

"""
platform/test_helper_stress.py: Check helper self-test rounds offline.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from typing import cast

from core.platform.helper_client import HelperClient, HelperResponse
from core.platform.helper_stress import (
    MAX_CONSECUTIVE_FAILURES,
    MAX_ROUNDS,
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

    def __init__(self, helper: FakeHelper) -> None:
        """
        Bind to shared fake helper state.

        :param helper: Shared state and command log.
        :type helper: FakeHelper
        :return: None.
        :rtype: None
        """

        self.helper = helper

    async def connect(self, *, health_only: bool = False) -> HelperResponse:
        """
        Accept every login.

        :param health_only: Whether only health access is requested.
        :type health_only: bool
        :return: Successful login reply.
        :rtype: HelperResponse
        """

        self.helper.health_only += health_only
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
                    "simulation": False,
                    "ready": True,
                    "capabilities": {
                        "filesystem": self.helper.filesystem,
                        "permissions_preemption": True,
                    },
                    "journal": {"warning": self.helper.journal_warning},
                }
            )
        if command == "SHRED" and self.helper.delete:
            for path in paths or ():
                os.unlink(path)
        return self._reply({})

    def close(self) -> None:
        """
        Nothing to release.

        :return: None.
        :rtype: None
        """

    @staticmethod
    def _reply(data: dict[str, object]) -> HelperResponse:
        """
        Build a completed successful reply.

        :param data: Reply payload.
        :type data: dict[str, object]
        :return: Protocol-shaped reply.
        :rtype: HelperResponse
        """

        return cast(
            HelperResponse,
            {"outcome": "completed", "code": "ok", "data": data},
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
        self, rounds: int, cancelled: Event | None = None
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
        self.assertEqual(self.helper.health_only, 2)
        self.assertEqual(
            set(self.helper.commands), {"STATUS", "PERMISSIONS", "SHRED"}
        )
        self.assertEqual(list(self.workspace.iterdir()), [])
        self.assertIn("Rounds: 8/8", report.summary())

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
        self.assertEqual(report.attempted, MAX_CONSECUTIVE_FAILURES)
        self.assertEqual(
            report.failures, {"shred:still_present": MAX_CONSECUTIVE_FAILURES}
        )
        self.assertEqual(
            remove_workspace(self.workspace), MAX_CONSECUTIVE_FAILURES
        )
        self.assertFalse(self.workspace.exists())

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
