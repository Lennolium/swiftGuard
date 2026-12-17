#!/usr/bin/env python3

"""
platform/test_helper.py: Exercise GUI helper work with inert clients.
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
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from queue import Empty
from threading import Event as ThreadEvent
from time import monotonic
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core.config import APPLICATION_BUILD, APPLICATION_VERSION
from core.platform.helper import (
    HelperService,
    UnsupportedPermissions,
    _HealthConnection,
    _PrivacyConnection,
    validated_health,
)
from core.platform.helper_client import (
    HelperClient,
    HelperResponse,
    ProtocolError,
    UncertainOutcome,
)
from core.platform.helper_stress import StressReport
from core.protection.incident import Incident, ResponseRequest
from core.protection.model import Event, ProtectionModel, Rule
from core.protection.responses import (
    Reason,
    ResponseCoordinator,
    ResponseResult,
    Status,
)


class FixtureClient(HelperClient):
    """
    Emulate protocol evidence without any OS or helper interaction.
    """

    def __init__(self) -> None:
        """
        Prepare inert capabilities and explicitly controlled replies.

        :return: None.
        :rtype: None
        """

        super().__init__()
        self.calls: list[tuple[str, tuple[str, ...], str | None]] = []
        self.timeouts: dict[str, float] = {}
        self.force_calls: list[bool] = []
        self.shred_report: dict[str, object] | None = None
        self.force_supported = True
        self.closed = False
        self.shred_unknown = False
        self.denied = False
        self.delay = False
        self.delay_command: str | None = None
        self.entered = ThreadEvent()
        self.release = ThreadEvent()
        self.cancel_after_shred: ThreadEvent | None = None
        self.broken_command: str | None = None
        self.permission_denied: set[str] = set()
        self.permission_reply: tuple[str, str] | None = None
        self.permission_forces: list[bool] = []

    async def connect(
        self,
        *,
        health_only: bool = False,
    ) -> HelperResponse:
        """
        Record authentication without reading sockets or Keychain.

        :param health_only: Captured read-only health restriction.
        :type health_only: bool
        :return: Fixture login response.
        :rtype: HelperResponse
        """

        self.health_only = health_only
        self.calls.append(("LOGIN", (), None))
        return self.reply("LOGIN")

    def close(self) -> None:
        """
        Track retirement without touching a transport.

        :return: None.
        :rtype: None
        """

        self.closed = True

    def reply(
        self,
        command: str,
    ) -> HelperResponse:
        """
        Build explicit completed, submitted or capability evidence.

        :param command: Fixed fixture command.
        :type command: str
        :return: Strict response shape.
        :rtype: HelperResponse
        """

        return {
            "protocol": 2,
            "id": "0" * 32,
            "command": command,
            "outcome": (
                "submitted"
                if command in ("HIBERNATE", "SHUTDOWN")
                else "completed"
            ),
            "code": "ok",
            "data": {
                "simulation": False,
                "ready": True,
                "version": APPLICATION_VERSION,
                "build": APPLICATION_BUILD,
                "capabilities": {
                    "shutdown": not self.denied,
                    "hibernate": not self.denied,
                    "filesystem": True,
                    "force_shred": self.force_supported,
                    "permissions_preemption": True,
                },
            },
        }

    async def request(
        self,
        command: str,
        *,
        paths: list[str] | None = None,
        request_id: str | None = None,
        timeout: float = 10,
        force: bool = False,
    ) -> HelperResponse:
        """
        Hold or return explicit fixture results without real actions.

        :param command: Requested fixed command.
        :type command: str
        :param paths: Captured synthetic paths.
        :type paths: list[str] or None
        :param request_id: Captured correlation ID.
        :type request_id: str or None
        :param timeout: Unused fixture deadline.
        :type timeout: float
        :param force: Captured force-close consent.
        :type force: bool
        :return: Controlled response.
        :rtype: HelperResponse
        """

        self.calls.append((command, tuple(paths or ()), request_id))
        self.timeouts[command] = timeout
        if command == "SHRED":
            self.force_calls.append(force)
        if command == self.broken_command:
            raise RuntimeError("private fixture payload")
        if self.delay and (
            self.delay_command is None or self.delay_command == command
        ):
            self.entered.set()
            deadline = monotonic() + 2
            while not self.release.is_set():
                if monotonic() > deadline:
                    raise TimeoutError("fixture deadline")
                await asyncio.sleep(0.001)
        if command == "SHRED":
            if self.cancel_after_shred is not None:
                self.cancel_after_shred.set()
            if self.shred_unknown:
                raise UncertainOutcome(request_id or "0" * 32)
        reply = self.reply(command)
        if command == "PERMISSIONS":
            self.permission_forces.append(force)
            if self.permission_reply is not None:
                reply["outcome"], reply["code"] = self.permission_reply
            elif self.permission_denied.intersection(paths or ()):
                reply["outcome"], reply["code"] = "failed", "denied"
        if command == "SHRED" and self.shred_report is not None:
            reply["data"].update(self.shred_report)
            reply["outcome"] = "unknown"
        return reply


class HealthConnectionTests(unittest.IsolatedAsyncioTestCase):
    """
    Verify health-only transport reuse without cached status or replay.
    """

    async def asyncSetUp(self) -> None:
        """
        Prepare isolated connections and a service-wide version marker.

        :return: None.
        :rtype: None
        """

        self.clients: list[FixtureClient] = []
        self.version_checked = ThreadEvent()
        self.session = _HealthConnection(self.factory, self.version_checked)

    def factory(self) -> HelperClient:
        """
        Create distinct inert clients, never reuse closed fixtures.

        :return: Fresh client.
        :rtype: HelperClient
        """

        client = FixtureClient()
        self.clients.append(client)
        return client

    async def asyncTearDown(self) -> None:
        """
        Close transport on the owner loop.

        :return: None.
        :rtype: None
        """

        await self.session.retire()

    async def test_reuses_login_but_reads_fresh_status(self) -> None:
        """
        Observe current capabilities through authenticated STATUS.

        :return: None.
        :rtype: None
        """

        self.assertTrue((await self.session.check()).shutdown)
        client = self.clients[0]
        self.assertTrue(client.health_only)
        client.denied = True
        self.assertFalse((await self.session.check()).shutdown)
        self.assertEqual(len(self.clients), 1)
        self.assertEqual(
            [call[0] for call in client.calls],
            ["LOGIN", "VERSION", "STATUS"],
        )
        self.assertFalse(client.closed)

    async def test_invalid_fresh_status_retires_transport(self) -> None:
        """
        Reject unready, simulated, malformed or incompatible responses.

        :return: None.
        :rtype: None
        """

        for field, value in (
            ("ready", False),
            ("simulation", True),
            ("capabilities", {}),
            ("version", "old"),
            ("build", None),
        ):
            await self.session.check()
            client = self.clients[-1]
            reply = client.reply("STATUS")
            reply["data"][field] = value
            with (
                self.subTest(field=field),
                patch.object(client, "reply", return_value=reply),
                self.assertRaises(ProtocolError),
            ):
                await self.session.check()
            self.assertTrue(client.closed)
        self.assertEqual(len(self.clients), 5)

    async def test_failed_exchange_is_not_replayed(self) -> None:
        """
        Report a lost connection and reconnect only on the next probe.

        :return: None.
        :rtype: None
        """

        await self.session.check()
        client = self.clients[0]
        with (
            patch.object(
                client, "request", side_effect=ProtocolError("disconnected")
            ),
            self.assertRaises(ProtocolError),
        ):
            await self.session.check()
        self.assertEqual(len(self.clients), 1)
        self.assertTrue(client.closed)
        self.assertEqual((await self.session.check()).state, "ready")
        self.assertEqual(len(self.clients), 2)
        self.assertEqual(
            [call[0] for call in self.clients[1].calls], ["LOGIN"]
        )

    async def test_lifetime_idle_and_probe_limits_force_reauthentication(
        self,
    ) -> None:
        """
        Rotate on monotonic limits without sleeps or real transport.

        :return: None.
        :rtype: None
        """

        for limit, first, second in (
            ("HEALTH_REUSE_SECONDS", 100.0, 110.0),
            ("HEALTH_IDLE_SECONDS", 100.0, 110.0),
            ("HEALTH_MAX_PROBES", 100.0, 100.0),
        ):
            await self.session.retire()
            self.clients.clear()
            with (
                self.subTest(limit=limit),
                patch(
                    "core.platform.helper.continuous_monotonic",
                    return_value=first,
                ) as clock,
                patch(
                    f"core.platform.helper.{limit}",
                    1 if limit == "HEALTH_MAX_PROBES" else 10,
                ),
            ):
                await self.session.check()
                clock.return_value = second
                await self.session.check()
            self.assertEqual(len(self.clients), 2)
            self.assertTrue(self.clients[0].closed)

    async def test_lifetime_starts_before_login(self) -> None:
        """
        Leave a margin before the helper's ten-minute session deadline.

        :return: None.
        :rtype: None
        """

        original_connect = FixtureClient.connect
        with (
            patch(
                "core.platform.helper.continuous_monotonic",
                return_value=100.0,
            ) as clock,
            patch("core.platform.helper.HEALTH_IDLE_SECONDS", 1000),
        ):

            async def delayed_connect(
                client: FixtureClient,
                *,
                health_only: bool = False,
            ) -> HelperResponse:
                """
                Advance the clock during connection setup.

                :param client: Fixture client.
                :type client: FixtureClient
                :param health_only: Whether the session is health-only.
                :type health_only: bool
                :return: Fixture login response.
                :rtype: HelperResponse
                """

                clock.return_value += 6.0
                return await original_connect(client, health_only=health_only)

            with patch.object(FixtureClient, "connect", delayed_connect):
                await self.session.check()
                self.assertEqual(self.session._connected_at, 100.0)
                self.assertEqual(clock.return_value, 106.0)

                clock.return_value = 639.0
                await self.session.check()
                self.assertEqual(len(self.clients), 1)

                clock.return_value = 640.0
                await self.session.check()
                self.assertEqual(len(self.clients), 2)
                self.assertTrue(self.clients[0].closed)
                self.assertEqual(self.session._connected_at, 640.0)

    async def test_cancelled_check_retires_connection(self) -> None:
        """
        Never retain a socket after an interrupted request.

        :return: None.
        :rtype: None
        """

        await self.session.check()
        client = self.clients[0]
        with (
            patch.object(
                client, "request", side_effect=asyncio.CancelledError
            ),
            self.assertRaises(asyncio.CancelledError),
        ):
            await self.session.check()
        self.assertTrue(client.closed)
        self.assertIsNone(self.session._client)


class PrivacyConnectionTests(unittest.IsolatedAsyncioTestCase):
    """
    Verify bounded reuse with fresh evidence and no live transport.
    """

    async def asyncSetUp(self) -> None:
        """
        Create distinct inert clients for each connection.

        :return: None.
        :rtype: None
        """

        self.clients: list[FixtureClient] = []
        self.access = "accessible"
        self.fail = False
        self.session = _PrivacyConnection(self.factory)

    def factory(self) -> HelperClient:
        """
        Supply fresh login evidence and a controllable privacy response.

        :return: Inert client.
        :rtype: HelperClient
        """

        client = FixtureClient()
        original = client.reply

        def reply(command: str) -> HelperResponse:
            """
            Return current evidence rather than a cached access result.

            :param command: Fixed protocol command.
            :type command: str
            :return: Controlled response.
            :rtype: HelperResponse
            """

            result = original(command)
            if command == "LOGIN":
                capabilities = result["data"]["capabilities"]
                assert isinstance(capabilities, dict)
                capabilities["privacy_access_probe"] = True
            if command == "PRIVACY_ACCESS":
                if self.fail:
                    raise ProtocolError("fixture disconnected")
                result["data"] = {"access": self.access}
            return result

        patcher = patch.object(client, "reply", side_effect=reply)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.clients.append(client)
        return client

    async def asyncTearDown(self) -> None:
        """
        Retire the fixture on the same event loop.

        :return: None.
        :rtype: None
        """

        await self.session.retire()

    async def test_reuse_observes_revoked_access(self) -> None:
        """
        Reuse login, never a successful privacy result.

        :return: None.
        :rtype: None
        """

        self.assertEqual(await self.session.check(), "accessible")
        self.assertEqual(await self.session.check(), "accessible")
        self.access = "denied"
        self.assertEqual(await self.session.check(), "denied")
        self.assertEqual(len(self.clients), 1)
        self.assertEqual(
            [call[0] for call in self.clients[0].calls],
            ["LOGIN", "PRIVACY_ACCESS", "PRIVACY_ACCESS", "PRIVACY_ACCESS"],
        )
        self.assertTrue(self.clients[0].closed)

    async def test_expired_connection_is_replaced(self) -> None:
        """
        Reauthenticate after the bounded monotonic reuse lifetime.

        :return: None.
        :rtype: None
        """

        with patch(
            "core.platform.helper.continuous_monotonic", return_value=100.0
        ) as clock:
            await self.session.check()
            clock.return_value = 110.0
            await self.session.check()
        self.assertEqual(len(self.clients), 2)
        self.assertTrue(self.clients[0].closed)
        self.assertEqual(self.clients[1].calls[0][0], "LOGIN")

    async def test_probe_budget_forces_fresh_authentication(self) -> None:
        """
        Stay below the helper's connection-local request limit.

        :return: None.
        :rtype: None
        """

        with patch("core.platform.helper.PRIVACY_MAX_PROBES", 2):
            for _ in range(3):
                await self.session.check()
        self.assertEqual(len(self.clients), 2)
        self.assertTrue(self.clients[0].closed)

    async def test_failed_exchange_is_not_replayed(self) -> None:
        """
        Retire broken transport and reconnect only on a later request.

        :return: None.
        :rtype: None
        """

        await self.session.check()
        self.fail = True
        with self.assertRaises(ProtocolError):
            await self.session.check()
        self.assertEqual(len(self.clients), 1)
        self.assertTrue(self.clients[0].closed)
        self.fail = False
        await self.session.check()
        self.assertEqual(len(self.clients), 2)

    async def test_malformed_evidence_retires_the_connection(self) -> None:
        """
        Refuse invalid access results without retaining trust.

        :return: None.
        :rtype: None
        """

        self.access = "bad"
        with self.assertRaises(ProtocolError):
            await self.session.check()
        self.assertTrue(self.clients[0].closed)
        self.assertEqual(len(self.clients), 1)


class HelperTests(unittest.TestCase):
    """
    Verify ordering, isolation and honest outcome handling.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Provide Qt delivery without hardware monitoring.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Construct a nonexecuting client and original incident.

        :return: None.
        :rtype: None
        """

        self.client = FixtureClient()
        self.service = HelperService(client_factory=lambda: self.client)
        self.addCleanup(self.service.deleteLater)
        self.addCleanup(self.service.close)
        stamp = datetime.now()
        rule = Rule(action="Hibernate", grace_seconds=0, email=False)
        event = Event(stamp, "Fixture", "", "USB", "", rule=rule)
        self.request = ResponseRequest(
            Incident("fixture-incident", event, rule, False), stamp
        )
        self.results: list[tuple[Status, Reason]] = []

    def finished(
        self,
        status: Status,
        reason: Reason,
    ) -> None:
        """
        Capture a delivered response.

        :param status: Explicit primary status.
        :type status: Status
        :param reason: Sanitized category.
        :type reason: Reason
        :return: None.
        :rtype: None
        """

        self.results.append((status, reason))

    def wait_finished(self) -> None:
        """
        Allow Qt delivery while bounding fixture execution.

        :return: None.
        :rtype: None
        """

        deadline = monotonic() + 3
        while not self.results and monotonic() < deadline:
            QTest.qWait(5)
        self.assertTrue(self.results)

    def test_event_wording_names_power_action_and_shred_problem(self) -> None:
        """
        Present concrete requests without inventing confirmed execution.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(unified_reactions=True)
        try:
            for action, expected in (
                ("Hibernate", "Sleep requested"),
                ("Shut down", "Shutdown requested"),
            ):
                request = replace(
                    self.request,
                    incident=replace(
                        self.request.incident,
                        rule=replace(
                            self.request.incident.rule, action=action
                        ),
                    ),
                )
                model.record_local_response(
                    ResponseResult(request, "submitted", "accepted")
                )
                event = model.events[-1]
                self.assertEqual(event.result, expected)
                self.assertNotIn("unconfirmed", event.detail)
                self.assertNotIn("executed", event.result)
            model.record_local_response(
                ResponseResult(
                    self.request,
                    "skipped",
                    "empty_selection",
                    component="shred",
                )
            )
            self.assertEqual(model.events[-1].result, "Shredding skipped")
            model.record_local_response(
                ResponseResult(
                    self.request,
                    "unknown",
                    "missing_targets",
                    component="shred",
                )
            )
            self.assertIn("no longer exist", model.events[-1].detail)
            self.assertEqual(model.events[-1].result, "Shredding incomplete")
            model.record_local_response(
                ResponseResult(self.request, "failed", "io_error")
            )
            self.assertNotIn("files", model.events[-1].detail)
        finally:
            model.close()

    def test_empty_shred_selection_is_skipped_before_power(self) -> None:
        """
        Report an empty list without a fake adapter failure or SHRED.

        :return: None.
        :rtype: None
        """

        events: list[ResponseResult] = []
        self.service.shred_result.connect(events.append)
        self.service.start(
            replace(self.request, shred_enabled=True, shred_paths=()),
            self.finished,
        )
        self.wait_finished()
        self.assertEqual(events[0].status, "skipped")
        self.assertEqual(events[0].reason, "empty_selection")
        self.assertNotIn("SHRED", [call[0] for call in self.client.calls])
        self.assertEqual(self.results, [("submitted", "accepted")])

    def test_missing_shred_targets_have_specific_evidence(self) -> None:
        """
        Separate incomplete deletion from an accepted power request.

        :return: None.
        :rtype: None
        """

        self.client.shred_report = {
            "completed_indices": [],
            "failed_indices": [0],
            "failure_reasons": ["missing"],
        }
        events: list[ResponseResult] = []
        self.service.shred_result.connect(events.append)
        self.service.start(
            replace(
                self.request,
                shred_enabled=True,
                shred_paths=("/synthetic/missing",),
            ),
            self.finished,
        )
        self.wait_finished()
        self.assertEqual(events[0].status, "unknown")
        self.assertEqual(events[0].reason, "missing_targets")
        self.assertEqual(events[0].deleted_paths, ())
        self.assertEqual(self.results, [("submitted", "accepted")])

    def test_probe_is_read_only_and_power_is_submitted_not_executed(
        self,
    ) -> None:
        """
        Authenticate health without power commands or inferred success.

        :return: None.
        :rtype: None
        """

        health = asyncio.run(self.service._query())
        self.assertEqual(health.state, "ready")
        self.assertEqual(
            [call[0] for call in self.client.calls],
            ["LOGIN", "VERSION"],
        )
        self.client.calls.clear()
        self.service.start(self.request, self.finished)
        self.wait_finished()
        self.assertEqual(self.results, [("submitted", "accepted")])
        self.assertEqual(self.client.calls[-1][0], "HIBERNATE")

    def test_incident_response_cancels_a_running_self_test(self) -> None:
        """
        Keep one self-test worker and stop it before alarm dispatch.

        :return: None.
        :rtype: None
        """

        entered = ThreadEvent()
        stopped: list[ThreadEvent] = []

        async def stress(
            *args: object,
            **kwargs: object,
        ) -> StressReport:
            """
            Wait for cancellation like a long self-test run.

            :param args: Ignored positional arguments.
            :type args: object
            :param kwargs: Engine keyword arguments.
            :type kwargs: object
            :return: Cancelled report.
            :rtype: StressReport
            """

            cancelled = kwargs["cancelled"]
            assert isinstance(cancelled, ThreadEvent)
            self.assertIs(kwargs["simulation"], False)
            stopped.append(cancelled)
            entered.set()
            while not cancelled.is_set():
                await asyncio.sleep(0.005)
            return StressReport(2, cancelled=True)

        reports: list[StressReport] = []
        self.service.self_test_finished.connect(reports.append)
        with patch("core.platform.helper.run_stress", stress):
            self.assertTrue(self.service.start_self_test(2, Path("/fixture")))
            self.assertFalse(self.service.start_self_test(2, Path("/fixture")))
            self.assertTrue(entered.wait(1))
            self.service.start(self.request, self.finished)
            self.assertTrue(stopped[0].is_set())
            deadline = monotonic() + 3
            while not reports and monotonic() < deadline:
                QTest.qWait(5)
        self.wait_finished()
        self.assertEqual(len(reports), 1)
        self.assertTrue(reports[0].cancelled)
        self.assertFalse(self.service.self_test_running)

    def test_version_once_with_fresh_probe_authentication(self) -> None:
        """
        Cache the diagnostic, never authentication or status.

        :return: None.
        :rtype: None
        """

        for _ in range(3):
            self.assertEqual(asyncio.run(self.service._query()).state, "ready")
        self.assertEqual(
            [call[0] for call in self.client.calls],
            ["LOGIN", "VERSION", "LOGIN", "LOGIN"],
        )

    def test_invalid_release_is_rejected_and_retried(self) -> None:
        """
        Never cache failed, missing or mismatched release evidence.

        :return: None.
        :rtype: None
        """

        for field, value in (
            ("version", "0.2.0"),
            ("build", "old"),
            ("build", None),
            ("version", 1),
        ):
            reply = self.client.reply("VERSION")
            if value is None:
                reply["data"].pop(field)
            else:
                reply["data"][field] = value
            with (
                self.subTest(field=field, value=value),
                patch.object(self.client, "reply", return_value=reply),
                self.assertRaises(ProtocolError),
            ):
                asyncio.run(self.service._query())
            self.assertFalse(self.service._version_checked.is_set())
        self.assertEqual(asyncio.run(self.service._query()).state, "ready")

    def test_incomplete_first_health_check_retries_version(self) -> None:
        """
        Cache VERSION only after a fully successful health check.

        :return: None.
        :rtype: None
        """

        login = self.client.reply("LOGIN")
        login["data"]["ready"] = False
        with (
            patch.object(self.client, "connect", return_value=login),
            self.assertRaises(ProtocolError),
        ):
            asyncio.run(self.service._query())
        self.assertFalse(self.service._version_checked.is_set())
        self.assertEqual(asyncio.run(self.service._query()).state, "ready")
        self.assertEqual(
            [call[0] for call in self.client.calls].count("VERSION"), 2
        )

    def test_each_probe_uses_fresh_login_capabilities_and_readiness(
        self,
    ) -> None:
        """
        Never cache health after the version diagnostic succeeds.

        :return: None.
        :rtype: None
        """

        self.assertTrue(asyncio.run(self.service._query()).shutdown)
        self.client.denied = True
        self.assertFalse(asyncio.run(self.service._query()).shutdown)
        for field, value in (
            ("ready", False),
            ("simulation", True),
            ("capabilities", {}),
        ):
            login = self.client.reply("LOGIN")
            login["data"][field] = value
            with (
                self.subTest(field=field),
                patch.object(self.client, "connect", return_value=login),
                self.assertRaises(ProtocolError),
            ):
                asyncio.run(self.service._query())
            self.assertTrue(self.client.closed)
        self.assertNotIn("STATUS", [call[0] for call in self.client.calls])

    def test_privacy_worker_reuses_one_loop_and_retires_on_close(self) -> None:
        """
        Serialize requests and wake the idle owner without live I/O.

        :return: None.
        :rtype: None
        """

        original = self.client.reply
        loops: list[asyncio.AbstractEventLoop] = []
        results: list[str] = []

        def reply(command: str) -> HelperResponse:
            """
            Record owner loops and provide current access evidence.

            :param command: Fixed fixture command.
            :type command: str
            :return: Ready fixture response.
            :rtype: HelperResponse
            """

            loops.append(asyncio.get_running_loop())
            result = original(command)
            if command == "LOGIN":
                capabilities = result["data"]["capabilities"]
                assert isinstance(capabilities, dict)
                capabilities["privacy_access_probe"] = True
            if command == "PRIVACY_ACCESS":
                result["data"] = {"access": "accessible"}
            return result

        with patch.object(self.client, "reply", side_effect=reply):
            try:
                for count in (1, 2):
                    self.assertTrue(
                        self.service.check_privacy_access(results.append)
                    )
                    self.assertFalse(
                        self.service.check_privacy_access(results.append)
                    )
                    deadline = monotonic() + 3
                    while len(results) < count and monotonic() < deadline:
                        QTest.qWait(5)
                    self.assertEqual(len(results), count)
                self.assertEqual(results, ["accessible", "accessible"])
                self.assertEqual(
                    [call[0] for call in self.client.calls],
                    ["LOGIN", "PRIVACY_ACCESS", "PRIVACY_ACCESS"],
                )
                self.assertTrue(all(loop is loops[0] for loop in loops))
            finally:
                self.service.close()
                thread = self.service._privacy_thread
                assert thread is not None
                thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
            self.assertTrue(self.client.closed)
            self.assertFalse(self.service.check_privacy_access(results.append))

    def test_health_worker_reuses_one_loop_and_retires_on_close(self) -> None:
        """
        Keep health transport on one worker and wake it during shutdown.

        :return: None.
        :rtype: None
        """

        original = self.client.reply
        loops: list[asyncio.AbstractEventLoop] = []

        def reply(command: str) -> HelperResponse:
            """
            Record the loop used for every health exchange.

            :param command: Fixed fixture command.
            :type command: str
            :return: Current fixture evidence.
            :rtype: HelperResponse
            """

            loops.append(asyncio.get_running_loop())
            return original(command)

        with patch.object(self.client, "reply", side_effect=reply):
            try:
                for _ in range(2):
                    self.service.probe()
                    self.service.probe()
                    deadline = monotonic() + 3
                    while (
                        self.service._probe_running and monotonic() < deadline
                    ):
                        QTest.qWait(5)
                    self.assertFalse(self.service._probe_running)
                    self.assertEqual(self.service.health.state, "ready")
                self.assertEqual(
                    [call[0] for call in self.client.calls],
                    ["LOGIN", "VERSION", "STATUS"],
                )
                self.assertTrue(all(loop is loops[0] for loop in loops))
                self.assertTrue(self.client.health_only)
                action_client = FixtureClient()
                self.service._factory = lambda: action_client
                self.service.start(self.request, self.finished)
                self.wait_finished()
                self.assertFalse(action_client.health_only)
                self.assertEqual(self.results, [("submitted", "accepted")])
                self.assertNotIn(
                    "HIBERNATE", [call[0] for call in self.client.calls]
                )
                self.assertFalse(self.client.closed)
            finally:
                self.service.close()
                thread = self.service._probe_thread
                assert thread is not None
                thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
            self.assertTrue(self.client.closed)

    def test_idle_health_worker_retires_transport(self) -> None:
        """
        Release idle sockets without waiting in the test or UI thread.

        :return: None.
        :rtype: None
        """

        with patch.object(
            self.service._probe_queue,
            "get",
            side_effect=(1, Empty, None),
        ) as get:
            self.service._probe_worker()
        self.assertTrue(self.client.closed)
        self.assertEqual(get.call_count, 3)
        self.assertIsNone(self.service._probe_thread)

    def test_health_worker_start_failure_is_reported(self) -> None:
        """
        Release probe occupancy when the worker cannot be started.

        :return: None.
        :rtype: None
        """

        with (
            patch(
                "core.platform.helper.Thread.start",
                side_effect=RuntimeError("fixture"),
            ),
            self.assertLogs("core.platform.helper", "ERROR"),
        ):
            self.service.probe()
        self.assertFalse(self.service._probe_running)
        self.assertEqual(self.service.health.state, "unavailable")
        self.assertIsNone(self.service._probe_thread)

    def test_privacy_probe_validates_fixed_reply_without_paths(self) -> None:
        """
        Require ready real evidence and bounded fixed helper probing.

        :return: None.
        :rtype: None
        """

        original = self.client.reply
        for state in ("accessible", "denied", "unavailable", "bad"):

            def reply(
                command: str,
                access: str = state,
            ) -> HelperResponse:
                """
                Supply fixed access evidence without filesystem work.

                :param command: Requested fixture command.
                :type command: str
                :param access: Bound fixture state.
                :type access: str
                :return: Inert protocol fixture payload.
                :rtype: HelperResponse
                """

                result = original(command)
                if command == "LOGIN":
                    capabilities = result["data"]["capabilities"]
                    assert isinstance(capabilities, dict)
                    capabilities["privacy_access_probe"] = True
                if command == "PRIVACY_ACCESS":
                    result["data"] = {"access": access}
                return result

            self.client.calls.clear()
            self.client.closed = False
            with (
                self.subTest(state=state),
                patch.object(
                    self.client,
                    "reply",
                    side_effect=reply,
                ),
                patch(
                    "core.platform.helper.perf_counter",
                    side_effect=range(10),
                ),
                self.assertLogs("core.platform.helper", level="DEBUG") as logs,
                asyncio.Runner() as runner,
            ):
                session = _PrivacyConnection(self.service._factory)
                try:
                    if state == "bad":
                        with self.assertRaises(ProtocolError):
                            runner.run(session.check())
                    else:
                        self.assertEqual(runner.run(session.check()), state)
                    self.assertEqual(self.client.closed, state != "accessible")
                finally:
                    runner.run(session.retire())
                self.assertEqual(
                    [call[0] for call in self.client.calls],
                    ["LOGIN", "PRIVACY_ACCESS"],
                )
                self.assertEqual(self.client.calls[-1][1], ())
                self.assertEqual(self.client.timeouts["PRIVACY_ACCESS"], 12)
                self.assertTrue(self.client.closed)
            self.assertIn("phase=connect elapsed_ms=1000.0", logs.output[0])
            if state == "bad":
                self.assertIn("last_phase=probe", logs.output[-1])
            else:
                self.assertIn(
                    f"phase=probe elapsed_ms=1000.0 state={state}",
                    logs.output[1],
                )
                self.assertIn("last_phase=completed", logs.output[-1])

    def test_privacy_probe_requires_fresh_valid_login_evidence(self) -> None:
        """
        Reject unsafe login evidence before sending the privacy probe.

        :return: None.
        :rtype: None
        """

        for field, value in (
            ("simulation", True),
            ("ready", False),
            ("capabilities", {}),
        ):
            with self.subTest(field=field):
                login = self.client.reply("LOGIN")
                login["data"][field] = value
                self.client.calls.clear()
                self.client.closed = False
                with (
                    patch.object(self.client, "reply", return_value=login),
                    self.assertRaises(ProtocolError),
                ):
                    asyncio.run(
                        _PrivacyConnection(self.service._factory).check()
                    )
                self.assertEqual(
                    [call[0] for call in self.client.calls], ["LOGIN"]
                )
                self.assertTrue(self.client.closed)

    def test_privacy_probe_without_login_capability_is_unavailable(
        self,
    ) -> None:
        """
        Reject unsupported helpers using only fresh login data.

        :return: None.
        :rtype: None
        """

        self.assertEqual(
            asyncio.run(_PrivacyConnection(self.service._factory).check()),
            "unavailable",
        )
        self.assertEqual([call[0] for call in self.client.calls], ["LOGIN"])
        self.assertTrue(self.client.closed)

    def test_permission_checks_are_cumulative_and_never_shred(self) -> None:
        """
        Skip denied candidates without losing approved additions.

        :return: None.
        :rtype: None
        """

        self.client.permission_denied.add("/fixture/link")
        existing = ("/fixture/old",)
        accepted, rejected, reason = asyncio.run(
            self.service._check_paths(
                existing, ("/fixture/a", "/fixture/link", "/fixture/b")
            )
        )
        self.assertEqual(accepted, ("/fixture/a", "/fixture/b"))
        self.assertEqual(rejected, ("/fixture/link",))
        self.assertEqual(reason, "denied")
        self.assertEqual(
            self.client.calls,
            [
                ("LOGIN", (), None),
                ("STATUS", (), None),
                ("PERMISSIONS", (*existing, "/fixture/a"), None),
                (
                    "PERMISSIONS",
                    (*existing, "/fixture/a", "/fixture/link"),
                    None,
                ),
                (
                    "PERMISSIONS",
                    (*existing, "/fixture/a", "/fixture/b"),
                    None,
                ),
            ],
        )
        self.assertEqual(self.client.permission_forces, [False] * 3)
        self.assertTrue(self.client.closed)
        self.assertEqual(self.client.timeouts["PERMISSIONS"], 125)

    def test_permissions_enforce_top_level_limit(self) -> None:
        """
        Admit only the last available slot without an oversized request.

        :return: None.
        :rtype: None
        """

        existing = tuple(f"/fixture/{index}" for index in range(31))
        accepted, rejected, reason = asyncio.run(
            self.service._check_paths(
                existing, ("/fixture/new", "/fixture/extra")
            )
        )
        self.assertEqual(accepted, ("/fixture/new",))
        self.assertEqual(rejected, ("/fixture/extra",))
        self.assertEqual(reason, "path_limit")
        calls = [
            call for call in self.client.calls if call[0] == "PERMISSIONS"
        ]
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(calls[0][1]), 32)

    def test_permissions_reject_simulated_status_and_unconfirmed_reply(
        self,
    ) -> None:
        """
        Reject simulation, malformed readiness and uncertain evidence.

        :return: None.
        :rtype: None
        """

        for field, value in (("simulation", True), ("ready", False)):
            reply = self.client.reply("STATUS")
            reply["data"][field] = value
            with (
                self.subTest(field=field),
                patch.object(self.client, "reply", return_value=reply),
                self.assertRaises(ProtocolError),
            ):
                asyncio.run(self.service._check_paths((), ("/fixture/a",)))
        self.assertNotIn(
            "PERMISSIONS", [call[0] for call in self.client.calls]
        )
        for outcome, code in (
            ("simulated", "ok"),
            ("submitted", "ok"),
            ("unknown", "unknown_do_not_retry"),
            ("failed", "duplicate_do_not_retry"),
            ("completed", "denied"),
        ):
            with self.subTest(outcome=outcome, code=code):
                self.client.permission_reply = (outcome, code)
                with self.assertRaises(ProtocolError):
                    asyncio.run(self.service._check_paths((), ("/fixture/a",)))
                self.assertTrue(self.client.closed)

    def test_permission_categories_preserve_evidence_without_retry(
        self,
    ) -> None:
        """
        Keep blocked, timed-out and interrupted checks out of selection.

        :return: None.
        :rtype: None
        """

        for code in (
            "file_busy",
            "timeout",
            "busy",
            "capacity",
            "io_error",
            "size_limit",
            "entry_limit",
            "depth_limit",
        ):
            with self.subTest(code=code):
                self.client.calls.clear()
                self.client.permission_reply = ("failed", code)
                accepted, rejected, reason = asyncio.run(
                    self.service._check_paths(
                        (), ("/fixture/first", "/fixture/second")
                    )
                )
                self.assertEqual(accepted, ())
                self.assertEqual(
                    rejected, ("/fixture/first", "/fixture/second")
                )
                self.assertEqual(reason, code)
                self.assertEqual(
                    sum(c[0] == "PERMISSIONS" for c in self.client.calls),
                    1 if code in ("file_busy", "timeout", "busy") else 2,
                )
                self.assertTrue(self.client.closed)

    def test_old_helper_never_receives_blocking_permission_checks(
        self,
    ) -> None:
        """
        Require preemption support, not just a ready helper.

        :return: None.
        :rtype: None
        """

        for value in (None, False, "true", 1):
            reply = self.client.reply("STATUS")
            capabilities = reply["data"]["capabilities"]
            assert isinstance(capabilities, dict)
            capabilities["permissions_preemption"] = value
            with (
                self.subTest(capability=value),
                patch.object(self.client, "reply", return_value=reply),
                self.assertRaises(UnsupportedPermissions),
            ):
                asyncio.run(self.service._check_paths((), ("/fixture/a",)))
        self.assertNotIn(
            "PERMISSIONS", [call[0] for call in self.client.calls]
        )
        self.assertTrue(self.client.closed)

    def test_permission_worker_is_bounded_and_delivers_on_owner_thread(
        self,
    ) -> None:
        """
        Reject overlap and release occupancy after queued delivery.

        :return: None.
        :rtype: None
        """

        results: list[tuple[object, ...]] = []
        self.service.permissions_result.connect(
            lambda *result: results.append(result)
        )
        self.client.delay = True
        self.assertTrue(self.service.check_paths((), ("/fixture/a",)))
        self.assertFalse(self.service.check_paths((), ("/fixture/b",)))
        self.assertTrue(self.client.entered.wait(1))
        self.assertEqual(results, [])
        self.client.release.set()
        deadline = monotonic() + 3
        while not results and monotonic() < deadline:
            QTest.qWait(5)
        self.assertEqual(results, [((), ("/fixture/a",), (), "")])
        self.assertFalse(self.service._permissions_running)
        self.assertTrue(self.client.closed)

    def test_permission_failure_is_reported_without_replay(self) -> None:
        """
        Retire a failed exchange without approving or retrying any path.

        :return: None.
        :rtype: None
        """

        results: list[tuple[object, ...]] = []
        self.service.permissions_result.connect(
            lambda *result: results.append(result)
        )
        self.client.broken_command = "PERMISSIONS"
        with self.assertLogs("core.platform.helper", level="WARNING") as logs:
            self.assertTrue(self.service.check_paths((), ("/fixture/a",)))
            deadline = monotonic() + 3
            while not results and monotonic() < deadline:
                QTest.qWait(5)
        self.assertEqual(results, [((), (), ("/fixture/a",), "unavailable")])
        self.assertEqual(
            [call[0] for call in self.client.calls],
            ["LOGIN", "STATUS", "PERMISSIONS"],
        )
        self.assertNotIn("private fixture payload", "\n".join(logs.output))
        self.assertTrue(self.client.closed)

    def test_permission_timeout_closes_client_without_replay(self) -> None:
        """
        Bound stalled checks and never retry their journaled requests.

        :return: None.
        :rtype: None
        """

        self.client.delay = True
        self.client.delay_command = "PERMISSIONS"
        with (
            patch("core.platform.helper.PERMISSIONS_TIMEOUT_SECONDS", 0.01),
            self.assertRaises(TimeoutError),
        ):
            asyncio.run(self.service._check_paths((), ("/fixture/a",)))
        self.assertTrue(self.client.closed)
        self.assertEqual(
            [call[0] for call in self.client.calls],
            ["LOGIN", "STATUS", "PERMISSIONS"],
        )

    def test_permission_worker_ignores_close_and_disabled_transport(
        self,
    ) -> None:
        """
        Keep fixtures inert and suppress late results during shutdown.

        :return: None.
        :rtype: None
        """

        self.service.enabled = False
        self.assertFalse(self.service.check_paths((), ("/fixture/a",)))
        self.assertEqual(self.client.calls, [])
        self.service.enabled = True
        self.client.delay = True
        results: list[tuple[object, ...]] = []
        self.service.permissions_result.connect(
            lambda *result: results.append(result)
        )
        self.assertTrue(self.service.check_paths((), ("/fixture/a",)))
        self.assertTrue(self.client.entered.wait(1))
        self.service.close()
        self.client.release.set()
        deadline = monotonic() + 3
        while not self.client.closed and monotonic() < deadline:
            QTest.qWait(5)
        self.assertTrue(self.client.closed)
        self.app.processEvents()
        self.assertEqual(results, [])
        self.assertNotIn(
            "PERMISSIONS", [call[0] for call in self.client.calls]
        )
        self.assertFalse(self.service.check_paths((), ("/fixture/b",)))

    def test_retired_screen_lock_selection_never_enables_power(self) -> None:
        """
        Migrate current preferences without rewriting historical rules.

        :return: None.
        :rtype: None
        """

        from core.protection.model import current_response_action

        historical = Rule(action="Lock screen")
        with self.assertLogs("core.protection.model", "WARNING"):
            self.assertEqual(
                current_response_action(historical.action), "Log only"
            )
        self.assertEqual(historical.action, "Lock screen")
        self.assertEqual(Rule().action, "Hibernate")

    def test_shredding_finishes_before_power_with_separate_evidence(
        self,
    ) -> None:
        """
        Preserve original paths and distinct mutation IDs.

        :return: None.
        :rtype: None
        """

        request = replace(
            self.request,
            shred_enabled=True,
            shred_paths=("/synthetic/original",),
        )
        events = []
        self.service.shred_result.connect(events.append)
        self.service.start(request, self.finished)
        self.wait_finished()
        calls = self.client.calls
        self.assertEqual(
            [call[0] for call in calls],
            ["LOGIN", "STATUS", "SHRED", "HIBERNATE"],
        )
        self.assertEqual(calls[2][1], ("/synthetic/original",))
        self.assertNotEqual(calls[2][2], calls[3][2])
        self.assertEqual(self.client.timeouts["SHRED"], 125)
        self.assertEqual(self.client.timeouts["HIBERNATE"], 20)
        self.assertEqual(events[0].component, "shred")
        self.assertEqual(events[0].status, "executed")
        self.assertEqual(self.results, [("submitted", "accepted")])

    def test_notification_wait_follows_shredding_and_is_incident_bound(
        self,
    ) -> None:
        """
        Do not dispatch power until this incident's notification ends.

        :return: None.
        :rtype: None
        """

        self.service.prepare_notification("fixture-incident", True)
        self.service.start(
            replace(
                self.request,
                shred_enabled=True,
                shred_paths=("/synthetic/original",),
            ),
            self.finished,
        )
        deadline = monotonic() + 2
        while "SHRED" not in [call[0] for call in self.client.calls]:
            self.assertLess(monotonic(), deadline)
            QTest.qWait(5)
        QTest.qWait(30)
        self.service.notification_finished("other-incident")
        QTest.qWait(30)
        self.assertNotIn("HIBERNATE", [call[0] for call in self.client.calls])
        self.service.notification_finished("fixture-incident")
        self.wait_finished()
        self.assertEqual(self.results, [("submitted", "accepted")])

    def test_notification_timeout_still_submits_power(self) -> None:
        """
        Enforce a bounded wait even if camera or SMTP never finishes.

        :return: None.
        :rtype: None
        """

        self.service.prepare_notification("fixture-incident", True)
        with patch("core.platform.helper.NOTIFICATION_WAIT_SECONDS", 0.05):
            self.service.start(self.request, self.finished)
            self.wait_finished()
        self.assertEqual(self.results, [("submitted", "accepted")])

    def test_retirement_during_notification_wait_prevents_power(self) -> None:
        """
        Retirement during the wait prevents power dispatch.

        :return: None.
        :rtype: None
        """

        self.service.prepare_notification("fixture-incident", True)
        self.service.start(self.request, self.finished)
        deadline = monotonic() + 2
        while "STATUS" not in [call[0] for call in self.client.calls]:
            self.assertLess(monotonic(), deadline)
            QTest.qWait(5)
        self.service.cancel()
        QTest.qWait(150)
        self.assertNotIn("HIBERNATE", [call[0] for call in self.client.calls])

    def test_disabled_notification_does_not_delay_power(self) -> None:
        """
        An incident without email does not wait for notification.

        :return: None.
        :rtype: None
        """

        self.service.prepare_notification("fixture-incident", False)
        self.service.start(self.request, self.finished)
        self.wait_finished()
        self.assertEqual(self.results, [("submitted", "accepted")])

    def test_unknown_shred_is_not_replayed_but_power_is_requested(
        self,
    ) -> None:
        """
        Keep uncertain deletion separate from a distinct power action.

        :return: None.
        :rtype: None
        """

        self.client.shred_unknown = True
        events = []
        self.service.shred_result.connect(events.append)
        self.service.start(
            replace(
                self.request,
                shred_enabled=True,
                shred_paths=("/synthetic/file",),
            ),
            self.finished,
        )
        self.wait_finished()
        names = [call[0] for call in self.client.calls]
        self.assertEqual(names.count("SHRED"), 1)
        self.assertEqual(names.count("HIBERNATE"), 1)
        self.assertEqual(events[0].status, "unknown")
        self.assertEqual(self.results, [("submitted", "accepted")])

    def test_force_consent_and_partial_target_evidence_preserve_power(
        self,
    ) -> None:
        """
        Forward force consent and validated completed paths.

        :return: None.
        :rtype: None
        """

        self.client.shred_report = {
            "completed_indices": [1],
            "failed_indices": [0],
        }
        events = []
        calls_on_delivery = []

        def receive(result: ResponseResult) -> None:
            """
            Capture delivery ordering before a synthetic power request.

            :param result: Delivered shredding result.
            :type result: ResponseResult
            :return: None.
            :rtype: None
            """

            events.append(result)
            calls_on_delivery.append(
                tuple(call[0] for call in self.client.calls)
            )

        self.service.shred_result.connect(receive)
        self.service.start(
            replace(
                self.request,
                shred_enabled=True,
                shred_force=True,
                shred_paths=("/synthetic/failed", "/synthetic/completed"),
            ),
            self.finished,
        )
        self.wait_finished()
        self.assertEqual(self.client.force_calls, [True])
        self.assertEqual(self.client.timeouts["SHRED"], 125)
        self.assertEqual(events[0].status, "unknown")
        self.assertEqual(events[0].deleted_paths, ("/synthetic/completed",))
        self.assertNotIn("HIBERNATE", calls_on_delivery[0])
        self.assertEqual(self.results, [("submitted", "accepted")])
        self.assertEqual(
            [call[0] for call in self.client.calls].count("SHRED"), 1
        )

    def test_invalid_partial_reports_preserve_paths_and_power(self) -> None:
        """
        Reject incomplete, overlapping and incorrectly typed evidence.

        :return: None.
        :rtype: None
        """

        events = []
        self.service.shred_result.connect(events.append)
        for report in (
            {
                "completed_indices": [0],
                "failed_indices": [1],
                "failure_reasons": ["untrusted"],
            },
            {
                "completed_indices": [0],
                "failed_indices": [1],
                "failure_reasons": [],
            },
            {"completed_indices": [True], "failed_indices": [1]},
            {"completed_indices": [0, 0], "failed_indices": [1]},
            {"completed_indices": [], "failed_indices": [0, 0]},
            {"completed_indices": [0], "failed_indices": [0]},
            {"completed_indices": [2], "failed_indices": [0]},
            {"completed_indices": [0], "failed_indices": []},
            {"completed_indices": [0]},
        ):
            with self.subTest(report=report):
                self.results.clear()
                self.client.calls.clear()
                self.client.shred_report = report
                self.service.start(
                    replace(
                        self.request,
                        shred_enabled=True,
                        shred_paths=("/synthetic/first", "/synthetic/second"),
                    ),
                    self.finished,
                )
                self.wait_finished()
                self.assertEqual(events[-1].status, "unknown")
                self.assertEqual(events[-1].deleted_paths, ())
                self.assertEqual(self.results, [("submitted", "accepted")])
                self.assertEqual(
                    [call[0] for call in self.client.calls].count("SHRED"), 1
                )

    def test_unsupported_force_never_silently_downgrades(self) -> None:
        """
        Reject unsupported force without blocking the power response.

        :return: None.
        :rtype: None
        """

        self.client.force_supported = False
        events = []
        self.service.shred_result.connect(events.append)
        self.service.start(
            replace(
                self.request,
                shred_enabled=True,
                shred_force=True,
                shred_paths=("/synthetic/file",),
            ),
            self.finished,
        )
        self.wait_finished()
        self.assertEqual(self.client.force_calls, [])
        self.assertEqual(events[0].status, "unavailable")
        self.assertEqual(self.results, [("submitted", "accepted")])

    def test_policy_denial_never_sends_power(self) -> None:
        """
        Refuse actions outside the administrator's capabilities.

        :return: None.
        :rtype: None
        """

        self.client.denied = True
        with self.assertLogs("core.platform.helper", "INFO") as logs:
            self.service.start(self.request, self.finished)
            self.wait_finished()
        self.assertEqual(self.results, [("unavailable", "denied")])
        self.assertNotIn("HIBERNATE", [call[0] for call in self.client.calls])
        self.assertIn("policy_capability=False", str(logs.output))
        self.assertIn(
            "developer_arming_does_not_override_policy=True",
            str(logs.output),
        )

    def test_log_only_and_unsupported_actions_never_contact_helper(
        self,
    ) -> None:
        """
        Do not invent mappings for absent helper commands.

        :return: None.
        :rtype: None
        """

        for action, expected in (
            ("Log only", ("skipped", "log_only")),
            ("Lock screen", ("unavailable", "unsupported")),
        ):
            request = replace(
                self.request,
                incident=replace(
                    self.request.incident,
                    rule=replace(self.request.incident.rule, action=action),
                ),
            )
            self.service.start(request, self.finished)
            self.assertEqual(self.results[-1], expected)
        self.assertEqual(self.client.calls, [])

    def test_forced_simulation_bypasses_even_the_live_adapter(self) -> None:
        """
        Keep development incidents independent of helper availability.

        :return: None.
        :rtype: None
        """

        coordinator = ResponseCoordinator(adapter=self.service)
        self.addCleanup(coordinator.deleteLater)
        self.addCleanup(coordinator.close)
        incident = replace(self.request.incident, simulation=True)
        coordinator.begin(incident)
        results = []
        coordinator.changed.connect(results.append)
        coordinator.submit(
            replace(self.request, incident=incident, shred_enabled=True)
        )
        for _ in range(3):
            self.app.processEvents()
        self.assertEqual(results[-1].status, "simulated")
        self.assertEqual(self.client.calls, [])

    def test_explicit_live_test_uses_normal_helper_sequence(self) -> None:
        """
        Reach an inert client after explicit developer consent.

        :return: None.
        :rtype: None
        """

        incident = replace(self.request.incident, simulation=True)
        coordinator = ResponseCoordinator(adapter=self.service)
        self.addCleanup(coordinator.deleteLater)
        self.addCleanup(coordinator.close)
        coordinator.begin(incident)
        results = []
        coordinator.changed.connect(results.append)
        coordinator.submit(
            replace(
                self.request,
                incident=incident,
                live_test=True,
                shred_enabled=True,
                shred_paths=("/synthetic/file",),
            )
        )
        deadline = monotonic() + 3
        while (
            not results or results[-1].status == "requested"
        ) and monotonic() < deadline:
            QTest.qWait(5)
        self.assertEqual(results[-1].status, "submitted")
        self.assertEqual(
            [call[0] for call in self.client.calls],
            ["LOGIN", "STATUS", "SHRED", "HIBERNATE"],
        )

    def test_retirement_after_shredding_prevents_later_power_dispatch(
        self,
    ) -> None:
        """
        Do not launch another command after an incident is retired.

        :return: None.
        :rtype: None
        """

        cancelled = ThreadEvent()
        self.client.cancel_after_shred = cancelled
        request = replace(
            self.request,
            shred_enabled=True,
            shred_paths=("/synthetic/file",),
        )
        result = asyncio.run(self.service._execute(0, cancelled, request))
        self.assertEqual(result, ("unknown", "uncertain"))
        self.assertEqual(
            [call[0] for call in self.client.calls],
            ["LOGIN", "STATUS", "SHRED"],
        )

    def test_slow_client_keeps_gui_responsive_and_close_rejects_late_reply(
        self,
    ) -> None:
        """
        Never join a worker or dispatch after retirement.

        :return: None.
        :rtype: None
        """

        self.client.delay = True
        ticks = []
        timer = QTimer()
        timer.setInterval(1)
        timer.timeout.connect(lambda: ticks.append(True))
        timer.start()
        self.addCleanup(timer.stop)
        self.service.start(self.request, self.finished)
        deadline = monotonic() + 1
        while not self.client.entered.is_set() and monotonic() < deadline:
            QTest.qWait(5)
        self.assertTrue(self.client.entered.is_set())
        deadline = monotonic() + 1
        while not ticks and monotonic() < deadline:
            QTest.qWait(5)
        self.assertTrue(ticks)
        self.service.close()
        self.client.release.set()
        QTest.qWait(30)
        self.assertEqual(self.results, [])
        self.assertNotIn("HIBERNATE", [call[0] for call in self.client.calls])
        QCoreApplication.processEvents()

    def test_invalid_or_simulated_status_is_not_readiness(self) -> None:
        """
        Reject permissive truthiness and simulated live capabilities.

        :return: None.
        :rtype: None
        """

        for field, value in (("ready", 1), ("simulation", True)):
            reply = self.client.reply("STATUS")
            reply["data"][field] = value
            with self.assertRaises(ProtocolError):
                validated_health(reply)

    def test_unexpected_shred_failure_is_unknown_and_power_still_runs(
        self,
    ) -> None:
        """
        Contain worker faults without replay or private error payloads.

        :return: None.
        :rtype: None
        """

        self.client.broken_command = "SHRED"
        events = []
        self.service.shred_result.connect(events.append)
        with self.assertLogs("core.platform.helper", "ERROR") as logs:
            self.service.start(
                replace(
                    self.request,
                    shred_enabled=True,
                    shred_paths=("/synthetic/file",),
                ),
                self.finished,
            )
            self.wait_finished()
        self.assertNotIn("private fixture payload", str(logs.output))
        self.assertEqual(events[0].status, "unknown")
        self.assertEqual(self.results, [("submitted", "accepted")])
        self.assertEqual(
            [call[0] for call in self.client.calls].count("SHRED"), 1
        )
        self.assertFalse(self.service._action_running)

    def test_probe_worker_fault_releases_occupancy(self) -> None:
        """
        Surface unexpected health failures and allow another check.

        :return: None.
        :rtype: None
        """

        self.client.broken_command = "VERSION"
        with self.assertLogs("core.platform.helper", "ERROR") as logs:
            self.service.probe()
            deadline = monotonic() + 3
            while (
                self.service.health.state == "checking"
                and monotonic() < deadline
            ):
                QTest.qWait(5)
        self.assertEqual(self.service.health.state, "unavailable")
        self.assertFalse(self.service._probe_running)
        self.assertNotIn("private fixture payload", str(logs.output))
        self.client.broken_command = None
        self.service.probe()
        deadline = monotonic() + 3
        while (
            self.service.health.state == "checking" and monotonic() < deadline
        ):
            QTest.qWait(5)
        self.assertEqual(self.service.health.state, "ready")

    def test_action_logs_do_not_expose_selected_paths(self) -> None:
        """
        Record command evidence without logging sensitive targets.

        :return: None.
        :rtype: None
        """

        with self.assertLogs("core.platform.helper", "INFO") as logs:
            self.service.start(
                replace(
                    self.request,
                    shred_enabled=True,
                    shred_paths=("/private/sensitive-fixture",),
                ),
                self.finished,
            )
            self.wait_finished()
        output = str(logs.output)
        self.assertIn("Helper authenticated", output)
        self.assertIn("command=SHRED", output)
        self.assertIn("status=submitted reason=accepted", output)
        self.assertNotIn("/private/sensitive-fixture", output)
