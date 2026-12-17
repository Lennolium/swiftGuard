#!/usr/bin/env python3

"""
protection/test_incident.py: Exercise incident transitions without a
window.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import pickle
import subprocess
import sys
import unittest
from dataclasses import FrozenInstanceError, replace
from datetime import datetime
from pathlib import Path
from typing import ClassVar
from unittest.mock import MagicMock, patch

from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.platform.authentication import AuthenticationService
from core.protection.incident import (
    Incident,
    IncidentLifecycle,
    ResponseRequest,
    Transition,
)
from core.protection.model import Event, ProtectionModel, Rule
from tests.support.timing import Clock, advance_countdown


class IncidentTests(unittest.TestCase):
    """
    Verify captured context, one-shot expiry and fresh authorization.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for deterministic timers and signal observation.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Prepare isolated dependencies without native challenges.

        :return: None.
        :rtype: None
        """

        self.authentication = AuthenticationService()
        self.challenge = MagicMock()
        challenge = patch.object(
            self.authentication, "request", self.challenge
        )
        challenge.start()
        self.addCleanup(challenge.stop)
        self.require_defuse = False
        self.require_access = False
        self.touch_id = False
        self.records: list[tuple[Incident, Transition]] = []
        self.storage = MagicMock(side_effect=self.record)
        self.clock = Clock()
        self.lifecycle = IncidentLifecycle(
            self.authentication,
            self.policy,
            lambda: self.touch_id,
            self.storage,
            clock=self.clock,
        )
        self.addCleanup(self.lifecycle.deleteLater)
        self.addCleanup(self.lifecycle.close)
        self.event = Event(
            datetime.now(),
            "Device connected",
            "Observed USB connection",
            "USB",
            "Defuse countdown running",
            True,
            rule=Rule(grace_seconds=3),
            armed=True,
            monitored=True,
            device="Example device",
        )

    def test_record_classes_keep_legacy_pickle_paths(self) -> None:
        """
        Preserve public record identity and serialized class paths.

        :return: None.
        :rtype: None
        """

        request = ResponseRequest(
            Incident("legacy-path", self.event, self.event.rule, False),
            datetime.now(),
        )
        self.assertEqual(Incident.__module__, "core.protection.incident")
        self.assertEqual(
            ResponseRequest.__module__, "core.protection.incident"
        )
        restored = pickle.loads(pickle.dumps(request))
        self.assertIs(type(restored), ResponseRequest)
        self.assertIs(type(restored.incident), Incident)
        self.assertEqual(restored, request)

    def test_record_import_order_keeps_public_identity(self) -> None:
        """
        Keep legacy records stable across fresh import orders.

        :return: None.
        :rtype: None
        """

        source_root = Path(__file__).resolve().parents[3]
        script = """
import pickle
import sys
from datetime import datetime

if sys.argv[1] == "records-first":
    import core.protection.incident_records as records
    assert "core.protection.incident" not in sys.modules
    import core.protection.incident as incident
    import core.protection.model as model
elif sys.argv[1] == "incident-first":
    import core.protection.incident as incident
    import core.protection.incident_records as records
    import core.protection.model as model
else:
    import core.protection.model as model
    import core.protection.incident as incident
    import core.protection.incident_records as records

assert incident.Incident is model.Incident
assert incident.ResponseRequest is model.ResponseRequest
assert incident.Incident is records.Incident
assert incident.ResponseRequest is records.ResponseRequest
assert incident.Operation is records.Operation
assert incident.Phase is records.Phase
assert incident.Transition is records.Transition
assert incident.Incident.__module__ == "core.protection.incident"
assert incident.ResponseRequest.__module__ == "core.protection.incident"
rule = model.Rule()
event = model.Event(
    datetime.now(), "Fixture", "Import check", "USB", "test", rule=rule
)
request = incident.ResponseRequest(
    incident.Incident("import-check", event, rule, False), datetime.now()
)
assert pickle.loads(pickle.dumps(request)) == request
"""
        for order in ("records-first", "incident-first", "model-first"):
            with self.subTest(order=order):
                subprocess.run(
                    [sys.executable, "-c", script, order],
                    cwd=source_root,
                    check=True,
                    capture_output=True,
                    text=True,
                )

    def test_start_signal_closure_does_not_restart_the_countdown(self) -> None:
        """
        Respect shutdown during the persisted-trigger notification.

        :return: None.
        :rtype: None
        """

        self.lifecycle.started.connect(lambda _: self.lifecycle.close())
        with patch.object(self.lifecycle, "tick") as tick:
            self.lifecycle.start(self.event)
        tick.assert_not_called()
        self.assertFalse(self.lifecycle.timer.isActive())
        self.assertEqual(len(self.records), 1)
        self.assertEqual(self.records[0][1], "started")

    def policy(
        self,
        access: bool,
    ) -> bool:
        """
        Read the currently accepted authentication policy.

        :param access: Select the separate access preference.
        :type access: bool
        :return: Whether native authentication is required.
        :rtype: bool
        """

        return self.require_access if access else self.require_defuse

    def record(
        self,
        incident: Incident,
        transition: Transition,
    ) -> None:
        """
        Capture ordered history writes at the lifecycle interface.

        :param incident: Immutable incident being recorded.
        :type incident: Incident
        :param transition: Accepted transition.
        :type transition: Transition
        :return: None.
        :rtype: None
        """

        self.records.append((incident, transition))

    def expire(self) -> None:
        """
        Advance the actual clock to expiry without waiting in real time.

        :return: None.
        :rtype: None
        """

        for _ in range(self.lifecycle.remaining):
            advance_countdown(self.lifecycle)

    def test_missing_active_incident_cannot_expire_or_defuse(self) -> None:
        """
        Reject broken lifecycle state without recording an outcome.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        lifecycle.start(self.event, simulation=True)
        lifecycle.current = None
        remaining = lifecycle.remaining
        for operation in (
            lifecycle.tick,
            lambda: lifecycle._authorize("defuse"),
        ):
            with self.subTest(operation=operation):
                with self.assertRaisesRegex(
                    RuntimeError, "incident is missing"
                ):
                    operation()
                self.assertEqual(lifecycle.phase, "countdown")
                self.assertEqual(lifecycle.remaining, remaining)
                self.assertIsNone(lifecycle.response)
        self.assertEqual(
            [transition for _, transition in self.records], ["started"]
        )

    def test_expiry_requests_once_and_retains_original_context(self) -> None:
        """
        Distinguish an immutable response request from execution.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        requests = QSignalSpy(lifecycle.response_requested)
        lifecycle.start(self.event, simulation=True)
        current = lifecycle.current
        assert current is not None
        self.assertIs(current.event, self.event)
        self.assertEqual(current.event.time, self.event.time)
        self.assertTrue(current.simulation)
        with self.assertRaises(FrozenInstanceError):
            current.simulation = False  # type: ignore[misc]
        advance_countdown(lifecycle)
        lifecycle.start(replace(self.event, device="Later device"))
        self.assertIs(lifecycle.current, current)
        self.assertEqual(lifecycle.remaining, 2)
        self.expire()
        request = lifecycle.response
        assert request is not None
        self.assertIs(request.incident, current)
        self.assertEqual(request.execution, "requested")
        self.assertEqual(request.requested_at, lifecycle.completed_at)
        self.assertEqual(lifecycle.outcome, "critical")
        self.assertEqual(lifecycle.remaining, 0)
        self.assertFalse(lifecycle.timer.isActive())
        self.assertEqual(
            [entry[1] for entry in self.records], ["started", "expired"]
        )
        advance_countdown(lifecycle)
        lifecycle.request("defuse")
        self.assertEqual(requests.count(), 1)
        self.assertEqual(len(self.records), 2)

    def test_delayed_wakeup_catches_up_without_extending_deadline(
        self,
    ) -> None:
        """
        Count elapsed time rather than the number of timer deliveries.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        lifecycle.start(self.event)
        changes = QSignalSpy(lifecycle.countdown_changed)
        for _ in range(5):
            lifecycle.tick()
        self.assertEqual(lifecycle.remaining, 3)
        self.assertEqual(changes.count(), 0)
        advance_countdown(lifecycle, 2.4)
        self.assertEqual(lifecycle.remaining, 1)
        self.assertEqual(changes.count(), 1)
        advance_countdown(lifecycle, 0.59)
        self.assertTrue(lifecycle.active)
        requests = QSignalSpy(lifecycle.response_requested)
        advance_countdown(lifecycle, 0.02)
        self.assertEqual(lifecycle.phase, "expired")
        self.assertEqual(requests.count(), 1)
        advance_countdown(lifecycle, 10)
        self.assertEqual(requests.count(), 1)

    def test_sleep_elapsed_expires_once_when_callbacks_resume(self) -> None:
        """
        Reconcile elapsed sleep time without timer callbacks.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        lifecycle.start(self.event)
        requests = QSignalSpy(lifecycle.response_requested)
        self.clock.now += 30
        lifecycle.tick()
        lifecycle.tick()
        self.assertEqual(lifecycle.phase, "expired")
        self.assertEqual(requests.count(), 1)

    def test_authentication_success_after_deadline_cannot_defuse(
        self,
    ) -> None:
        """
        Expire before consuming a reply even without a timer callback.

        :return: None.
        :rtype: None
        """

        self.require_defuse = True
        lifecycle = self.lifecycle
        lifecycle.start(self.event)
        lifecycle.request("defuse")
        token = self.challenge.call_args.args[0]
        self.clock.now = 3.1
        self.authentication.completed.emit(token, True)
        self.assertEqual(lifecycle.phase, "expired")
        self.assertEqual(
            [entry[1] for entry in self.records], ["started", "expired"]
        )

    def test_startup_work_uses_the_original_deadline(self) -> None:
        """
        Time spent recording the trigger cannot extend the countdown.

        :return: None.
        :rtype: None
        """

        def delayed_record(*_: object) -> None:
            """
            Simulate delayed history storage without blocking the test.

            :param _: Ignored history callback arguments.
            :type _: object
            :return: None.
            :rtype: None
            """

            self.clock.now = 4

        self.storage.side_effect = delayed_record
        lifecycle = self.lifecycle
        lifecycle.start(self.event)
        self.assertEqual(lifecycle.phase, "expired")
        self.assertFalse(lifecycle.timer.isActive())

    def test_instant_response_is_persisted_before_request(self) -> None:
        """
        Preserve instant start and expiry without starting a timer.

        :return: None.
        :rtype: None
        """

        assert self.event.rule is not None
        event = replace(
            self.event, rule=replace(self.event.rule, grace_seconds=0)
        )
        order = MagicMock()
        order.attach_mock(self.storage, "persist")
        requested = MagicMock()
        order.attach_mock(requested, "request")
        self.lifecycle.response_requested.connect(requested)
        requests = QSignalSpy(self.lifecycle.response_requested)
        self.lifecycle.start(event)
        self.assertEqual(self.lifecycle.phase, "expired")
        self.assertFalse(self.lifecycle.timer.isActive())
        self.assertEqual(requests.count(), 1)
        self.assertEqual(
            [entry[1] for entry in self.records], ["started", "expired"]
        )
        self.assertEqual(
            [call[0] for call in order.mock_calls],
            ["persist", "persist", "request"],
        )

    def test_expiry_handoff_blocks_reentrant_quit_and_incident(
        self,
    ) -> None:
        """
        Protect the response during synchronous expiry callbacks.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        lifecycle.start(self.event)
        original = lifecycle.current
        blocked = QSignalSpy(lifecycle.shutdown_blocked)
        authorized = QSignalSpy(lifecycle.shutdown_authorized)
        requested = QSignalSpy(lifecycle.response_requested)

        def reenter(
            incident: Incident,
            transition: Transition,
        ) -> None:
            """
            Attempt replacement and quit while recording an expiry.

            :param incident: Incident being recorded.
            :param transition: Lifecycle transition.
            :return: None.
            :rtype: None
            """

            self.record(incident, transition)
            if transition == "expired":
                lifecycle.start(replace(self.event, device="Later device"))
                lifecycle.request("quit")

        self.storage.side_effect = reenter
        self.expire()
        self.assertIs(lifecycle.current, original)
        self.assertEqual(blocked.count(), 1)
        self.assertEqual(authorized.count(), 0)
        self.assertEqual(requested.count(), 1)
        self.assertFalse(lifecycle.response_committed)

    def test_defusal_acknowledgement_preserves_incident_and_history(
        self,
    ) -> None:
        """
        Defusal cannot request a response or disable future protection.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        requests = QSignalSpy(lifecycle.response_requested)
        lifecycle.start(self.event)
        current = lifecycle.current
        lifecycle.request("defuse")
        self.assertEqual(lifecycle.outcome, "defused")
        self.assertIsNotNone(lifecycle.completed_at)
        self.assertIsNone(lifecycle.response)
        self.assertFalse(lifecycle.timer.isActive())
        self.require_defuse = True
        lifecycle.request("acknowledge")
        self.challenge.assert_not_called()
        self.assertEqual(lifecycle.phase, "acknowledged")
        self.assertIsNotNone(lifecycle.acknowledged_at)
        self.assertIs(lifecycle.current, current)
        self.assertIsNone(lifecycle.outcome)
        advance_countdown(lifecycle)
        self.assertEqual(requests.count(), 0)
        self.assertEqual(
            [entry[1] for entry in self.records], ["started", "defused"]
        )
        lifecycle.start(self.event)
        assert lifecycle.current is not None
        assert current is not None
        self.assertNotEqual(lifecycle.current.identifier, current.identifier)

    def test_pending_failure_does_not_stop_clock_and_can_retry(self) -> None:
        """
        Pending or failed authorization cannot stall incident timing.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        self.require_defuse = True
        lifecycle.start(self.event)
        lifecycle.request("defuse")
        lifecycle.request("quit")
        self.challenge.assert_called_once()
        token = self.challenge.call_args.args[0]
        advance_countdown(lifecycle)
        self.assertEqual(lifecycle.remaining, 2)
        self.assertTrue(lifecycle.timer.isActive())
        failed = QSignalSpy(lifecycle.authentication_failed)
        self.authentication.completed.emit(token, False)
        self.assertEqual(failed.count(), 1)
        self.touch_id = True
        lifecycle.request("defuse")
        token = self.challenge.call_args.args[0]
        self.assertTrue(self.challenge.call_args.args[1])
        self.authentication.completed.emit(token, True)
        self.authentication.completed.emit(token, True)
        self.assertEqual(lifecycle.phase, "defused")
        self.assertEqual(len(self.records), 2)

    def test_expiry_and_replacement_invalidate_every_old_reply(self) -> None:
        """
        Old defusal, exit and acknowledgement cannot cross incidents.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        self.require_defuse = True
        quit_authorized = QSignalSpy(lifecycle.shutdown_authorized)
        lifecycle.start(self.event)
        lifecycle.request("quit")
        quit_token = self.challenge.call_args.args[0]
        self.expire()
        self.authentication.completed.emit(quit_token, True)
        self.assertEqual(quit_authorized.count(), 0)
        lifecycle.request("acknowledge")
        acknowledge_token = self.challenge.call_args.args[0]
        old = lifecycle.current
        lifecycle.start(replace(self.event, sensor="Power"))
        self.authentication.completed.emit(acknowledge_token, True)
        self.assertTrue(lifecycle.active)
        self.assertIsNot(lifecycle.current, old)
        lifecycle.request("defuse")
        defuse_token = self.challenge.call_args.args[0]
        self.expire()
        self.authentication.completed.emit(defuse_token, True)
        self.assertEqual(lifecycle.phase, "expired")
        lifecycle.request("acknowledge")
        token = self.challenge.call_args.args[0]
        self.authentication.completed.emit(token, True)
        self.assertEqual(lifecycle.phase, "acknowledged")
        self.assertFalse(lifecycle.response_unacknowledged)
        self.assertEqual(
            [entry[1] for entry in self.records],
            ["started", "expired", "started", "expired"],
        )

    def test_exit_policy_keeps_active_and_completed_incidents_distinct(
        self,
    ) -> None:
        """
        Countdown exit uses defusal opt-in; completed exit uses access.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        self.require_defuse = True
        lifecycle.start(self.event)
        authorized = QSignalSpy(lifecycle.shutdown_authorized)
        lifecycle.request("quit")
        token = self.challenge.call_args.args[0]
        self.authentication.completed.emit(token, True)
        self.assertEqual(authorized.count(), 1)
        self.assertTrue(lifecycle.active)
        self.expire()
        self.challenge.reset_mock()
        lifecycle.request("quit")
        self.challenge.assert_not_called()
        self.assertEqual(authorized.count(), 2)
        self.require_access = True
        lifecycle.request("quit")
        self.challenge.assert_called_once()
        self.assertEqual(authorized.count(), 2)

    def test_close_rejects_all_late_work_without_success(self) -> None:
        """
        Shutdown leaves interrupted state and never executes a response.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        self.require_defuse = True
        lifecycle.start(self.event)
        lifecycle.request("defuse")
        token = self.challenge.call_args.args[0]
        requests = QSignalSpy(lifecycle.response_requested)
        lifecycle.close()
        lifecycle.close()
        self.authentication.completed.emit(token, True)
        advance_countdown(lifecycle)
        lifecycle.request("quit")
        lifecycle.start(self.event)
        self.assertEqual(lifecycle.phase, "countdown")
        self.assertFalse(lifecycle.timer.isActive())
        self.assertIsNone(lifecycle.completed_at)
        self.assertIsNone(lifecycle.outcome)
        self.assertEqual(requests.count(), 0)
        self.assertEqual(len(self.records), 1)

    def test_history_failure_propagates_before_optional_response(
        self,
    ) -> None:
        """
        Persistence exceptions cannot become a success-shaped signal.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        lifecycle.start(self.event)
        requests = QSignalSpy(lifecycle.response_requested)
        self.storage.side_effect = OSError("storage unavailable")
        with self.assertRaises(OSError):
            self.expire()
        self.assertEqual(lifecycle.phase, "expired")
        self.assertFalse(lifecycle.timer.isActive())
        self.assertEqual(requests.count(), 0)
        advance_countdown(lifecycle)
        self.assertEqual(requests.count(), 0)

    def test_start_requires_a_rule_and_durable_trigger(self) -> None:
        """
        Reject missing context and never start after a failed write.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        with self.assertRaises(ValueError):
            lifecycle.start(replace(self.event, rule=None))
        self.assertEqual(lifecycle.phase, "idle")
        self.storage.side_effect = OSError("storage unavailable")
        with self.assertRaises(OSError):
            lifecycle.start(self.event)
        self.assertFalse(lifecycle.timer.isActive())
        self.assertIsNone(lifecycle.response)

    def test_shutdown_during_expiry_does_not_dispatch_optional_work(
        self,
    ) -> None:
        """
        A synchronous shutdown after history prevents further signals.

        :return: None.
        :rtype: None
        """

        lifecycle = self.lifecycle
        lifecycle.start(self.event)
        requests = QSignalSpy(lifecycle.response_requested)
        self.storage.side_effect = lambda *_: lifecycle.close()
        self.expire()
        self.assertEqual(lifecycle.phase, "expired")
        self.assertFalse(lifecycle.timer.isActive())
        self.assertEqual(requests.count(), 0)

    def test_model_keeps_snapshot_when_rule_changes_during_incident(
        self,
    ) -> None:
        """
        History and mail keep the original rule while edits affect next.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(
            unified_reactions=True, simulation_enabled=True
        )
        self.addCleanup(model.close)
        model.sensors["Power"] = True
        model.save_rule(grace_seconds=2, action="Hibernate", email=True)
        model.simulate("usb")
        current = model.incidents.current
        assert current is not None
        requested = QSignalSpy(model.notification_requested)
        model.save_rule(grace_seconds=120, action="Power off", email=False)
        model.simulate("power")
        self.assertEqual(model.countdown, 2)
        self.assertIs(model.active_rule, current.rule)
        advance_countdown(model)
        advance_countdown(model)
        self.assertEqual(requested.count(), 1)
        self.assertIs(requested.at(0)[0], current.event)
        self.assertEqual(model.events[-1].rule, current.rule)
        self.assertIn("not yet confirmed", model.events[-1].detail)
        history = tuple(model.events)
        model.acknowledge_outcome()
        self.assertEqual(tuple(model.events), history)
        model.simulate("power")
        self.assertEqual(model.countdown, 120)
        self.assertEqual(model.active_rule.action, "Power off")

    def test_float_rounding_never_increases_initial_countdown(self) -> None:
        """
        Preserve the deadline when clock arithmetic rounds upward.

        :return: None.
        :rtype: None
        """

        self.clock.now = 250.1
        event = replace(self.event, rule=Rule(grace_seconds=120))
        self.lifecycle.start(event)
        self.assertEqual(self.lifecycle.remaining, 120)
        self.clock.now += 119
        self.lifecycle.tick()
        self.assertEqual(self.lifecycle.remaining, 1)
        self.clock.now += 1
        self.lifecycle.tick()
        self.assertEqual(self.lifecycle.phase, "expired")
