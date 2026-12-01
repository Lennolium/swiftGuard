#!/usr/bin/env python3

"""
platform/test_integrity_response.py: Verify inert emergency requests.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import unittest
from unittest.mock import AsyncMock, Mock, patch

from core.platform.helper_client import UncertainOutcome
from core.platform.integrity_response import (
    IntegritySleepTask,
    request_integrity_sleep,
)

MODULE = "core.platform.integrity_response"


class IntegritySleepWorkerTests(unittest.TestCase):
    """
    Verify worker delivery using inert asynchronous functions only.
    """

    def test_worker_emits_normal_and_unexpected_failure_results(self) -> None:
        """
        Surface a result even when an unexpected worker error occurs.

        :return: None.
        :rtype: None
        """

        task = IntegritySleepTask()
        results: list[str] = []
        task.signals.finished.connect(results.append)
        with patch(
            f"{MODULE}.request_integrity_sleep",
            new=AsyncMock(return_value="submitted"),
        ):
            task.run()
        self.assertEqual(results, ["submitted"])
        with (
            patch(
                f"{MODULE}.request_integrity_sleep",
                new=AsyncMock(side_effect=RuntimeError()),
            ),
            self.assertLogs(MODULE, "ERROR"),
        ):
            task.run()
        self.assertEqual(results, ["submitted", "unconfirmed"])


class IntegrityResponseTests(unittest.IsolatedAsyncioTestCase):
    """
    Verify no configurable action, reconnect or uncertain replay exists.
    """

    async def test_fixed_sleep_outcomes_and_no_replay(self) -> None:
        """
        Authenticate once and send only STATUS and one HIBERNATE.

        :return: None.
        :rtype: None
        """

        for outcome, code, expected in (
            ("submitted", "ok", "submitted"),
            ("unknown", "uncertain", "unconfirmed"),
            ("failed", "denied", "unavailable"),
            ("failed", "internal", "failed"),
        ):
            with self.subTest(outcome=outcome, code=code):
                client = Mock()
                client.connect = AsyncMock()
                client.request = AsyncMock(
                    side_effect=[
                        {
                            "outcome": "completed",
                            "code": "ok",
                            "data": {
                                "ready": True,
                                "simulation": False,
                                "capabilities": {
                                    "shutdown": True,
                                    "hibernate": True,
                                    "filesystem": True,
                                },
                            },
                        },
                        {
                            "command": "HIBERNATE",
                            "outcome": outcome,
                            "code": code,
                        },
                    ]
                )
                with (
                    patch(f"{MODULE}.compiled_application", return_value=True),
                    patch(f"{MODULE}.HelperClient", return_value=client),
                ):
                    self.assertEqual(await request_integrity_sleep(), expected)
                client.connect.assert_awaited_once()
                self.assertEqual(
                    [call.args for call in client.request.await_args_list],
                    [("STATUS",), ("HIBERNATE",)],
                )
                call = client.request.await_args_list[1]
                self.assertEqual(set(call.kwargs), {"request_id", "timeout"})
                self.assertEqual(len(call.kwargs["request_id"]), 32)
                client.close.assert_called_once()

    async def test_uncertain_mutation_is_not_replayed(self) -> None:
        """
        Never reconnect after a potentially delivered power command.

        :return: None.
        :rtype: None
        """

        client = Mock()
        client.connect = AsyncMock()
        client.request = AsyncMock(
            side_effect=[{}, UncertainOutcome("a" * 32)]
        )
        with (
            patch(f"{MODULE}.compiled_application", return_value=True),
            patch(f"{MODULE}.HelperClient", return_value=client),
            patch(f"{MODULE}.validated_health") as health,
            self.assertLogs(MODULE, "ERROR"),
        ):
            health.return_value.hibernate = True
            self.assertEqual(await request_integrity_sleep(), "unconfirmed")
        self.assertEqual(client.request.await_count, 2)
        client.connect.assert_awaited_once()
        client.close.assert_called_once()

    async def test_unavailable_helper_or_policy_sends_no_mutation(
        self,
    ) -> None:
        """
        Deny production dispatch without authentication or capability.

        :return: None.
        :rtype: None
        """

        for unavailable in (True, False):
            with self.subTest(unavailable=unavailable):
                client = Mock()
                client.connect = AsyncMock(
                    side_effect=OSError() if unavailable else None
                )
                client.request = AsyncMock(return_value={})
                with (
                    patch(f"{MODULE}.compiled_application", return_value=True),
                    patch(f"{MODULE}.HelperClient", return_value=client),
                    patch(f"{MODULE}.validated_health") as health,
                    self.assertLogs(MODULE, "ERROR"),
                ):
                    health.return_value.hibernate = False
                    self.assertEqual(
                        await request_integrity_sleep(), "unavailable"
                    )
                self.assertNotIn(
                    ("HIBERNATE",),
                    [call.args for call in client.request.await_args_list],
                )
                client.close.assert_called_once()

    async def test_source_execution_cannot_connect(self) -> None:
        """
        Keep uncompiled test and development execution inert.

        :return: None.
        :rtype: None
        """

        with (
            patch(f"{MODULE}.compiled_application", return_value=False),
            patch(f"{MODULE}.HelperClient") as factory,
            self.assertLogs(MODULE, "ERROR"),
        ):
            self.assertEqual(await request_integrity_sleep(), "unavailable")
            factory.assert_not_called()
