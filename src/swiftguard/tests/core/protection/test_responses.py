#!/usr/bin/env python3

"""
protection/test_responses.py: Isolate local execution and stale replies.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import pickle
import subprocess
import sys
import unittest
from collections.abc import Callable
from dataclasses import asdict, fields, replace
from datetime import datetime
from threading import Thread
from typing import ClassVar, Literal, get_type_hints
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QThread, QTimer
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from core.protection.incident import Incident, ResponseRequest
from core.protection.model import Event, Rule
from core.protection.responses import (
    Reason,
    ResponseCoordinator,
    ResponseResult,
    Status,
)


class FakeAdapter:
    """
    Hold callbacks without performing any external action.
    """

    def __init__(self) -> None:
        """
        Initialize captured requests and cancellation count.

        :return: None.
        :rtype: None
        """

        self.requests: list[ResponseRequest] = []
        self.callbacks: list[Callable[[Status, Reason], None]] = []
        self.cancelled = 0

    def start(
        self,
        request: ResponseRequest,
        completed: Callable[[Status, Reason], None],
    ) -> None:
        """
        Capture a callback for an explicit later reply.

        :param request: Immutable execution context.
        :type request: ResponseRequest
        :param completed: Result callback.
        :type completed: Callable[[Status, Reason], None]
        :return: None.
        :rtype: None
        """

        self.requests.append(request)
        self.callbacks.append(completed)

    def cancel(self) -> None:
        """
        Track retirement without discarding deliberately late replies.

        :return: None.
        :rtype: None
        """

        self.cancelled += 1


class ResponseTests(unittest.TestCase):
    """
    Verify one-shot dispatch, deadlines, simulation and no live effects.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for queued callbacks without native services.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Build immutable incident context and a controlled adapter.

        :return: None.
        :rtype: None
        """

        self.adapter = FakeAdapter()
        self.owner = ResponseCoordinator(adapter=self.adapter)
        self.addCleanup(self.owner.deleteLater)
        self.addCleanup(self.owner.close)
        self.results: list[ResponseResult] = []
        self.owner.changed.connect(self.results.append)
        stamp = datetime.now()
        rule = Rule(grace_seconds=0, email=False)
        event = Event(
            stamp, "USB change", "Device", "USB", "Pending", rule=rule
        )
        self.incident = Incident("test-incident", event, rule, False)
        self.request = ResponseRequest(self.incident, stamp)
        self.owner.begin(self.incident)

    def test_public_record_serialization_and_class_path(self) -> None:
        """
        Preserve the result's dataclass and original pickle contract.

        :return: None.
        :rtype: None
        """

        result = ResponseResult(self.request, "executed", "confirmed")
        self.assertEqual(
            [field.name for field in fields(result)],
            ["request", "status", "reason", "component", "deleted_paths"],
        )
        self.assertEqual(
            asdict(result),
            {
                "request": asdict(self.request),
                "status": "executed",
                "reason": "confirmed",
                "component": "primary",
                "deleted_paths": (),
            },
        )
        self.assertEqual(
            ResponseResult.__module__, "core.protection.responses"
        )
        self.assertEqual(
            get_type_hints(ResponseResult)["component"],
            Literal["primary", "shred"],
        )
        self.assertEqual(pickle.loads(pickle.dumps(result)), result)

    def test_response_import_orders_keep_objects_identical(self) -> None:
        """
        Exercise leaf and legacy imports in fresh interpreters.

        :return: None.
        :rtype: None
        """

        orders = (
            ("response_records", "response_preview", "responses", "model"),
            ("response_preview", "model", "response_records", "responses"),
            ("model", "responses", "response_preview", "response_records"),
            ("responses", "response_records", "response_preview", "model"),
        )
        for order in orders:
            with self.subTest(order=order):
                script = (
                    "import importlib\n"
                    f"order = {order!r}\n"
                    "for name in order:\n"
                    "    importlib.import_module('core.protection.' + name)\n"
                    "from core.protection import responses, response_records, "
                    "response_preview\n"
                    "for name in ('Status', 'Reason', 'ResponseResult', "
                    "'ResponseAdapter'):\n"
                    "    assert getattr(responses, name) is "
                    "getattr(response_records, name)\n"
                    "assert responses.PreviewResponseAdapter is "
                    "response_preview.PreviewResponseAdapter\n"
                    "assert responses.ResponseAdapter.__module__ == "
                    "'core.protection.responses'\n"
                    "assert responses.PreviewResponseAdapter.__module__ == "
                    "'core.protection.responses'\n"
                )
                subprocess.run(
                    [sys.executable, "-c", script],
                    check=True,
                    capture_output=True,
                    text=True,
                )

    def test_terminal_pair_validation_preserves_execution_modes(self) -> None:
        """
        Reject mismatched evidence in all simulation and live modes.

        :return: None.
        :rtype: None
        """

        accepted = {
            ("unavailable", "not_connected"),
            ("failed", "adapter_error"),
            ("failed", "io_error"),
            ("failed", "busy"),
            ("failed", "capacity"),
            ("submitted", "accepted"),
            ("unknown", "uncertain"),
            ("unavailable", "denied"),
            ("unavailable", "unsupported"),
            ("skipped", "log_only"),
        }
        statuses = {status for status, _ in accepted} | {
            "executed",
            "simulated",
            "requested",
        }
        reasons = {reason for _, reason in accepted} | {
            "confirmed",
            "simulation",
            "pending",
        }
        for simulation, live_test in (
            (False, False),
            (False, True),
            (True, False),
            (True, True),
        ):
            request = replace(
                self.request,
                incident=replace(self.incident, simulation=simulation),
                live_test=live_test,
            )
            allowed = accepted.copy()
            if not simulation or live_test:
                allowed.add(("executed", "confirmed"))
            if simulation:
                allowed.add(("simulated", "simulation"))
            for status in statuses:
                for reason in reasons:
                    pair = (status, reason)
                    self.assertEqual(
                        self.owner._reply_result(request, *pair),
                        pair
                        if pair in allowed
                        else ("failed", "invalid_result"),
                        (simulation, live_test, pair),
                    )

    def test_once_original_context_and_confirmed_result(self) -> None:
        """
        Accept a confirmed result once without changing captured action.

        :return: None.
        :rtype: None
        """

        self.owner.submit(self.request)
        self.owner.begin(replace(self.incident, rule=Rule(action="Hibernate")))
        self.owner.submit(self.request)
        self.assertEqual(self.adapter.requests, [self.request])
        self.assertEqual(self.results[0].status, "requested")
        self.adapter.callbacks[0]("executed", "confirmed")
        self.assertEqual(len(self.results), 1)
        self.app.processEvents()
        self.assertEqual(self.results[-1].status, "executed")
        self.assertIs(
            self.results[-1].request.incident.rule, self.incident.rule
        )
        self.adapter.callbacks[0]("failed", "adapter_error")
        self.owner.submit(self.request)
        self.app.processEvents()
        self.assertEqual(len(self.results), 2)

    def test_worker_reply_is_delivered_on_the_owner_thread(self) -> None:
        """
        Marshal native worker replies before notifying UI observers.

        :return: None.
        :rtype: None
        """

        threads: list[QThread] = []
        self.owner.changed.connect(
            lambda _: threads.append(QThread.currentThread())
        )
        self.owner.submit(self.request)
        worker = Thread(
            target=self.adapter.callbacks[0],
            args=("executed", "confirmed"),
        )
        worker.start()
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(self.results), 1)
        self.app.processEvents()
        self.assertEqual(self.results[-1].status, "executed")
        self.assertEqual(threads, [self.owner.thread(), self.owner.thread()])

    def test_callback_after_native_object_deletion_is_inert(self) -> None:
        """
        Do not emit on a deleted QObject after orderly retirement.

        :return: None.
        :rtype: None
        """

        owner = ResponseCoordinator(adapter=self.adapter)
        owner.begin(self.incident)
        owner.submit(self.request)
        owner.close()
        owner.deleteLater()
        QCoreApplication.sendPostedEvents(owner, QEvent.Type.DeferredDelete)
        self.adapter.callbacks[-1]("executed", "confirmed")

    def test_simulation_never_reaches_injected_execution_adapter(self) -> None:
        """
        Isolate simulations even with an injected execution adapter.

        :return: None.
        :rtype: None
        """

        incident = replace(
            self.incident, identifier="simulation", simulation=True
        )
        self.owner.begin(incident)
        self.owner.submit(ResponseRequest(incident, datetime.now()))
        for _ in range(3):
            self.app.processEvents()
        self.assertEqual(self.adapter.requests, [])
        self.assertEqual(self.results[-1].status, "simulated")
        self.assertEqual(self.results[-1].reason, "simulation")

    def test_default_real_backend_is_explicitly_unavailable(self) -> None:
        """
        Never invent real execution when the helper is unconnected.

        :return: None.
        :rtype: None
        """

        owner = ResponseCoordinator()
        self.addCleanup(owner.close)
        results = QSignalSpy(owner.changed)
        owner.begin(self.incident)
        owner.submit(self.request)
        for _ in range(3):
            self.app.processEvents()
        self.assertEqual(results.count(), 2)
        self.assertEqual(results.at(1)[0].status, "unavailable")

    def test_timeout_remains_responsive_and_rejects_late_confirmation(
        self,
    ) -> None:
        """
        Continue Qt heartbeat during a missing execution reply.

        :return: None.
        :rtype: None
        """

        self.owner.timer.setInterval(30)
        heartbeat = QTimer()
        heartbeat.setInterval(1)
        beats = QSignalSpy(heartbeat.timeout)
        heartbeat.start()
        self.addCleanup(heartbeat.stop)
        self.owner.submit(self.request)
        for _ in range(20):
            QTest.qWait(10)
            if self.results[-1].reason == "timeout":
                break
        self.assertGreater(beats.count(), 0)
        self.assertEqual(self.results[-1].reason, "timeout")
        self.adapter.callbacks[0]("executed", "confirmed")
        self.app.processEvents()
        self.assertEqual(len(self.results), 2)

    def test_elapsed_deadline_rejects_reply_before_delayed_timer_delivery(
        self,
    ) -> None:
        """
        Do not accept success merely because Qt's timer was delayed.

        :return: None.
        :rtype: None
        """

        with patch("core.protection.responses.monotonic", return_value=10):
            self.owner.submit(self.request)
        self.adapter.callbacks[0]("executed", "confirmed")
        with patch("core.protection.responses.monotonic", return_value=16):
            self.app.processEvents()
        self.assertEqual(self.results[-1].reason, "timeout")

    def test_cancel_callback_cannot_replace_terminal_result(self) -> None:
        """
        Invalidate a synchronous reply emitted during cancellation.

        :return: None.
        :rtype: None
        """

        self.owner.submit(self.request)
        with patch.object(
            self.adapter,
            "cancel",
            side_effect=lambda: self.adapter.callbacks[0](
                "executed", "confirmed"
            ),
        ):
            self.owner._timeout()
        self.app.processEvents()
        self.assertEqual(
            [(result.status, result.reason) for result in self.results],
            [("requested", "pending"), ("failed", "timeout")],
        )
        self.assertFalse(self.owner.in_progress)

    def test_new_incident_cannot_cancel_committed_response(self) -> None:
        """
        Preserve the response until completion or owner shutdown.

        :return: None.
        :rtype: None
        """

        self.owner.submit(self.request)
        next_incident = replace(self.incident, identifier="next")
        self.owner.begin(next_incident)
        self.owner.submit(ResponseRequest(next_incident, datetime.now()))
        self.assertEqual(self.adapter.cancelled, 0)
        self.assertTrue(self.owner.in_progress)
        self.adapter.callbacks[0]("executed", "confirmed")
        self.app.processEvents()
        self.assertEqual(self.results[-1].status, "executed")
        self.assertFalse(self.owner.in_progress)
        self.owner.begin(next_incident)
        self.owner.submit(ResponseRequest(next_incident, datetime.now()))
        self.assertEqual(self.results[-1].status, "requested")
        before = len(self.results)
        self.owner.close()
        self.adapter.callbacks[-1]("executed", "confirmed")
        self.app.processEvents()
        self.assertEqual(len(self.results), before)
        self.assertEqual(self.adapter.cancelled, 2)

    def test_adapter_error_and_invalid_result_are_not_success(self) -> None:
        """
        Surface sanitized failures without leaking adapter payloads.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(
                self.adapter, "start", side_effect=OSError("private payload")
            ),
            self.assertLogs("core.protection.responses", "ERROR") as logs,
        ):
            self.owner.submit(self.request)
        self.assertNotIn("private payload", str(logs.output))
        self.assertEqual(self.results[-1].reason, "adapter_error")
        incident = replace(self.incident, identifier="next")
        self.owner.begin(incident)
        self.owner.submit(ResponseRequest(incident, datetime.now()))
        self.adapter.callbacks[-1]("executed", "pending")
        self.app.processEvents()
        self.assertEqual(self.results[-1].reason, "invalid_result")

    def test_helper_evidence_requires_matching_status_reason_pairs(
        self,
    ) -> None:
        """
        Distinguish accepted and unknown from confirmed execution.

        :return: None.
        :rtype: None
        """

        evidence: list[tuple[Status, Reason]] = [
            ("submitted", "accepted"),
            ("unknown", "uncertain"),
            ("unavailable", "denied"),
            ("unavailable", "unsupported"),
            ("skipped", "log_only"),
            ("executed", "accepted"),
            ("submitted", "confirmed"),
            ("unknown", "confirmed"),
        ]
        for index, (status, reason) in enumerate(evidence):
            with self.subTest(status=status, reason=reason):
                incident = replace(self.incident, identifier=f"case-{index}")
                self.owner.begin(incident)
                self.owner.submit(ResponseRequest(incident, datetime.now()))
                self.adapter.callbacks[-1](status, reason)
                self.app.processEvents()
                if index < 5:
                    self.assertEqual(
                        (self.results[-1].status, self.results[-1].reason),
                        (status, reason),
                    )
                else:
                    self.assertEqual(self.results[-1].reason, "invalid_result")
