#!/usr/bin/env python3

"""
app/test_session.py: Window-free protection lifetime.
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
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.protection.model import Event, Rule
from core.storage.settings import ConfigurationStore
from presentation.app.session import ProtectionSession
from presentation.i18n import LanguageManager
from presentation.styling.themes import THEMES
from tests.core.notifications.test_mail import FIELDS
from tests.core.protection.test_responses import FakeAdapter
from tests.core.storage.test_settings import MemoryPasswords
from tests.support.timing import advance_countdown


class SessionTests(unittest.TestCase):
    """
    Verify one owner without constructing a window or touching hardware.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for model and optional-work signal delivery.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Create private settings and inert application dependencies.

        :return: None.
        :rtype: None
        """

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.passwords = MemoryPasswords()
        self.path = Path(temporary.name) / "settings.enc"
        self.store = ConfigurationStore(self.path, self.passwords)
        self.store.update(
            preferences=replace(
                self.store.preferences,
                require_auth=False,
                require_access_auth=False,
                countdown_sound=False,
                armed=True,
                setup_completed=True,
            )
        )
        self.languages = LanguageManager()
        self.addCleanup(self.languages.dispose)
        self.session = ProtectionSession(
            self.languages,
            lambda: THEMES["default_light"],
            configuration_store=self.store,
            developer_mode=True,
            monitoring=False,
        )
        self.addCleanup(self.session.deleteLater)
        self.addCleanup(self.session.close)

    def test_one_writer_supplies_audio_without_window_state(self) -> None:
        """
        Pending edits take effect before debounce without a widget read.

        :return: None.
        :rtype: None
        """

        session = self.session
        session.model.save_rule(email=False, grace_seconds=5)
        session.preferences.edit(countdown_sound=True)
        session.preferences.edit(countdown_volume=75)
        with (
            patch.object(session.countdown_audio, "start") as start,
            patch.object(session.countdown_audio, "stop") as stop,
        ):
            session.model.simulate("usb")
            start.assert_called_once_with(5, 75)
            advance_countdown(session.model)
            start.assert_called_once()
            session.sound_preference_changed(False)
            stop.assert_called()
            self.assertTrue(session.model.alarm)
            self.assertEqual(session.model.countdown, 4)
            session.preferences.edit(countdown_sound=False)
            session.preferences.edit(countdown_sound=True)
            session.sound_preference_changed(True)
            session.model.changed.emit()
            start.assert_called_once()
            session.model.defuse()
            self.assertFalse(session.model.alarm)
            self.assertEqual(session.model.outcome, "defused")

    def test_helper_periodic_check_follows_session_lifetime(self) -> None:
        """
        Start and stop read-only helper checks without real transport.

        :return: None.
        :rtype: None
        """

        session = self.session
        session.helper.enabled = True
        with patch.object(session.helper, "probe") as probe:
            session.start()
            self.assertTrue(session._helper_timer.isActive())
            self.assertEqual(session._helper_timer.interval(), 60_000)
            probe.assert_called_once()
            session._helper_timer.timeout.emit()
            self.assertEqual(probe.call_count, 2)
            probe.assert_called_with(background=True)
            session.close()
            self.assertFalse(session._helper_timer.isActive())

    def test_paused_protection_survives_restart(self) -> None:
        """
        Commit the pause before publishing and restore it from settings.

        :return: None.
        :rtype: None
        """

        self.session.model.set_armed(False)
        self.assertFalse(self.session.model.armed)
        restored = ConfigurationStore(self.path, self.passwords)
        self.assertFalse(restored.preferences.armed)
        restarted = ProtectionSession(
            self.languages,
            lambda: THEMES["default_light"],
            configuration_store=restored,
            monitoring=False,
        )
        self.addCleanup(restarted.deleteLater)
        self.addCleanup(restarted.close)
        self.assertFalse(restarted.model.armed)
        with patch.object(self.store, "update", side_effect=OSError):
            self.session.model.set_armed(True)
        self.assertFalse(self.session.model.armed)

    def test_close_persists_once_and_does_not_restart_owned_work(
        self,
    ) -> None:
        """
        One owner closes pending preferences and all asynchronous work.

        :return: None.
        :rtype: None
        """

        session = self.session
        session.preferences.edit(countdown_sound=True)
        with (
            patch.object(session.camera, "stop") as camera,
            patch.object(session.mail, "stop") as mail,
            patch.object(session.observations, "stop") as observations,
            patch.object(session.model, "close") as model,
            patch.object(session.observations, "start") as start,
            patch.object(session.countdown_audio, "start") as audio,
        ):
            session.close()
            session.close()
            session.start()
            session.model.changed.emit()
            camera.assert_called_once()
            mail.assert_called_once()
            observations.assert_called_once()
            model.assert_called_once()
            start.assert_not_called()
            audio.assert_not_called()
        session.model.close()
        restored = ConfigurationStore(self.path, self.passwords)
        self.assertTrue(restored.preferences.countdown_sound)
        session.preferences.edit(countdown_sound=False)
        self.assertFalse(session.preferences.pending)

    def test_fatal_close_never_saves_pending_edits(self) -> None:
        """
        Discard unsaved settings on fatal shutdown without late writes.

        :return: None.
        :rtype: None
        """

        self.session.preferences.edit(countdown_sound=True)
        with patch.object(self.store, "update") as update:
            self.session.close(save_preferences=False)
            self.session.close()
            update.assert_not_called()
        self.assertFalse(self.session.preferences.pending)
        self.assertFalse(
            ConfigurationStore(
                self.path, self.passwords
            ).preferences.countdown_sound
        )

    def test_local_response_and_mail_do_not_wait_for_each_other(self) -> None:
        """
        Dispatch mail while local execution and history are unresolved.

        :return: None.
        :rtype: None
        """

        from datetime import datetime

        session = self.session
        model = session.model
        adapter = FakeAdapter()
        session.responses.adapter = adapter
        session.preferences.edit(smtp=FIELDS)
        rule = Rule(grace_seconds=0, email=True)
        event = Event(
            datetime.now(),
            "USB change",
            "Device",
            "USB",
            "Pending",
            rule=rule,
            device="Original device",
        )
        with (
            patch.object(session.mail, "submit") as mail,
            patch.object(model.history_writer, "submit") as history,
        ):
            model.incidents.start(event)
            self.assertEqual(len(adapter.requests), 1)
            mail.assert_called_once()
            self.assertTrue(history.called)
            self.assertEqual(model.local_response.status, "requested")
            model.save_rule(action="Hibernate")
            self.assertEqual(
                adapter.requests[0].incident.rule.action, "Hibernate"
            )
            adapter.callbacks[0]("executed", "confirmed")
            self.app.processEvents()
            self.assertEqual(model.local_response.status, "executed")
            self.assertEqual(model.events[-1].rule.action, "Hibernate")
            self.assertEqual(model.events[-1].device, "Original device")
            self.assertEqual(
                model.events[-1].result, "Local response executed"
            )
            mail.assert_called_once()

    def test_pending_response_coalesces_new_incidents_and_guards_exit(
        self,
    ) -> None:
        """
        Preserve committed dispatch and enforce the exit policy.

        :return: None.
        :rtype: None
        """

        from datetime import datetime

        session = self.session
        model = session.model
        model.sensors["Power"] = True
        adapter = FakeAdapter()
        session.responses.adapter = adapter
        event = Event(
            datetime.now(),
            "USB change",
            "Device",
            "USB",
            "Pending",
            rule=Rule(grace_seconds=0, email=False),
        )
        model.incidents.start(event)
        original = model.incidents.current
        self.assertTrue(session.responses.in_progress)
        model.incidents.start(replace(event, sensor="Power"))
        self.assertIs(model.incidents.current, original)
        self.assertEqual(adapter.cancelled, 0)
        model.handle_change("Charger plugged in", "Power", "Power")
        self.assertIs(model.incidents.current, original)
        self.assertEqual(model.events[-1].result, "Incident already active")
        self.assertEqual(len(adapter.requests), 1)
        blocked = QSignalSpy(model.incidents.shutdown_blocked)
        authorized = QSignalSpy(model.shutdown_authorized)
        model.request_shutdown()
        self.assertEqual(blocked.count(), 1)
        self.assertEqual(authorized.count(), 0)

        model.require_auth = True
        with patch.object(model.authentication, "request") as challenge:
            model.request_shutdown()
            challenge.assert_called_once()
            token = challenge.call_args.args[0]
            model.authentication.completed.emit(token, False)
            self.assertEqual(authorized.count(), 0)
            model.request_shutdown()
            token = challenge.call_args.args[0]
            model.authentication.completed.emit(token, True)
        self.assertEqual(authorized.count(), 1)
        self.assertEqual(adapter.cancelled, 0)

        adapter.callbacks[0]("executed", "confirmed")
        self.app.processEvents()
        self.assertFalse(session.responses.in_progress)
        model.incidents.start(replace(event, sensor="Power"))
        self.assertIsNot(model.incidents.current, original)

    def test_simulation_result_survives_storage_failure_without_execution(
        self,
    ) -> None:
        """
        Keep response tracking operational after history is unavailable.

        :return: None.
        :rtype: None
        """

        session = self.session
        adapter = FakeAdapter()
        session.responses.adapter = adapter
        session.model.save_rule(grace_seconds=0, email=False)
        with patch.object(session.model.history_writer, "submit") as history:
            session.model.history_writer.failed.emit("test_failure")
            self.app.processEvents()
            session.model.simulate("usb")
            for _ in range(3):
                self.app.processEvents()
            self.assertTrue(session.model.history_error)
            self.assertTrue(history.called)
            self.assertEqual(adapter.requests, [])
            self.assertEqual(session.model.local_response.status, "simulated")
            self.assertEqual(
                session.model.events[-1].result,
                "Simulation · no local action executed",
            )

    def test_event_storm_and_denied_quit_preserve_committed_response(
        self,
    ) -> None:
        """
        Keep instant and delayed responses through every exit policy.

        :return: None.
        :rtype: None
        """

        from datetime import datetime

        session = self.session
        model = session.model
        model.sensors["Power"] = True
        for grace in (0, 3):
            for require_defuse, require_access in (
                (False, False),
                (True, False),
                (False, True),
                (True, True),
            ):
                with (
                    self.subTest(
                        grace=grace,
                        defuse=require_defuse,
                        access=require_access,
                    ),
                    patch.object(model.authentication, "request") as challenge,
                    patch.object(model.history_writer, "submit"),
                ):
                    model.require_auth = require_defuse
                    model.require_access_auth = require_access
                    adapter = FakeAdapter()
                    session.responses.adapter = adapter
                    event = Event(
                        datetime.now(),
                        "USB change",
                        "Original device",
                        "USB",
                        "Pending",
                        rule=Rule(grace_seconds=grace, email=False),
                    )
                    authorized = QSignalSpy(model.shutdown_authorized)
                    blocked = QSignalSpy(model.incidents.shutdown_blocked)
                    model.incidents.start(event)
                    for _ in range(grace):
                        advance_countdown(model)
                    original = model.incidents.current
                    self.assertTrue(session.responses.in_progress)
                    for index in range(16):
                        model.incidents.start(
                            replace(event, device=f"Later device {index}")
                        )
                        model.handle_change(
                            "Charger plugged in", "Power", "Power"
                        )
                        model.request_shutdown()
                        if require_defuse or require_access:
                            token = challenge.call_args.args[0]
                            model.authentication.completed.emit(token, False)
                            model.authentication.completed.emit(token, True)
                        self.app.processEvents()
                        self.assertIs(model.incidents.current, original)
                        self.assertTrue(session.responses.in_progress)
                        self.assertEqual(authorized.count(), 0)
                        self.assertEqual(adapter.cancelled, 0)
                        self.assertEqual(len(adapter.requests), 1)
                    self.assertIs(adapter.requests[0].incident, original)
                    if require_defuse or require_access:
                        self.assertEqual(challenge.call_count, 16)
                        self.assertEqual(blocked.count(), 0)
                    else:
                        challenge.assert_not_called()
                        self.assertEqual(blocked.count(), 16)
                    adapter.callbacks[0]("submitted", "accepted")
                    self.app.processEvents()
                    self.assertFalse(session.responses.in_progress)
                    self.assertEqual(model.local_response.status, "submitted")
                    self.assertEqual(adapter.cancelled, 1)
                    challenge.reset_mock()
                    model.request_shutdown()
                    if require_access:
                        challenge.assert_called_once()
                        token = challenge.call_args.args[0]
                        model.authentication.completed.emit(token, True)
                    else:
                        challenge.assert_not_called()
                    self.assertEqual(authorized.count(), 1)

    def test_live_developer_mail_preserves_dispatch_context_during_capture(
        self,
    ) -> None:
        """
        Label live developer handoff without claiming success.

        :return: None.
        :rtype: None
        """

        session = self.session
        self.languages.set_language("en")
        session.helper.enabled = True
        session.responses.adapter = FakeAdapter()
        session.preferences.edit(smtp=FIELDS)
        session.model.save_rule(
            action="Hibernate", grace_seconds=0, email=True, webcam=True
        )
        with (
            patch.object(session.mail, "submit") as mail,
            patch.object(session.camera, "take_photo") as camera,
        ):
            session.set_developer_helper_armed(True)
            session.model.simulate("usb")
            self.assertTrue(session.model.local_response.request.live_test)
            mail.assert_not_called()
            session.set_developer_helper_armed(False)
            camera.call_args.args[0](None, "permission")
            mail.assert_called_once()
            arguments = mail.call_args
            self.assertIn("Live developer test", arguments.args[2])
            for body in (arguments.args[3], arguments.kwargs["html"]):
                self.assertIn("real helper actions enabled", body)
                self.assertNotIn("this email does not confirm execution", body)
                self.assertIn("File/folder shredding", body)
                self.assertIn("Disabled", body)
                self.assertNotIn(
                    "no local protection response was executed", body
                )
            session.helper.enabled = False

    def test_defusal_never_submits_local_execution(self) -> None:
        """
        Require expiry before entering the response coordinator.

        :return: None.
        :rtype: None
        """

        session = self.session
        responses = QSignalSpy(session.responses.changed)
        session.model.save_rule(grace_seconds=5, email=False)
        session.model.simulate("usb")
        session.model.defuse()
        self.app.processEvents()
        self.assertEqual(responses.count(), 0)
        self.assertIsNone(session.model.local_response)

    def test_helper_is_inert_in_fixtures_and_shred_snapshot_is_immutable(
        self,
    ) -> None:
        """
        Keep current settings edits out of an already active incident.

        :return: None.
        :rtype: None
        """

        from datetime import datetime

        session = self.session
        self.assertFalse(session.helper.enabled)
        session.preferences.edit(
            shred_enabled=True,
            shred_paths=("/synthetic/original",),
            shred_force=True,
        )
        adapter = FakeAdapter()
        session.responses.adapter = adapter
        rule = Rule(action="Hibernate", grace_seconds=5, email=False)
        event = Event(datetime.now(), "Fixture", "", "USB", "", rule=rule)
        session.model.incidents.start(event)
        session.preferences.edit(
            shred_enabled=False,
            shred_paths=("/synthetic/edited",),
            shred_force=False,
        )
        advance_countdown(session.model, 5)
        self.assertEqual(len(adapter.requests), 1)
        self.assertTrue(adapter.requests[0].shred_enabled)
        self.assertTrue(adapter.requests[0].shred_force)
        self.assertEqual(
            adapter.requests[0].shred_paths, ("/synthetic/original",)
        )
        self.assertEqual(session.model.local_response.status, "requested")

    def test_shredding_evidence_does_not_replace_primary_outcome(self) -> None:
        """
        Retain separate local history without storing selected paths.

        :return: None.
        :rtype: None
        """

        from datetime import datetime

        from core.protection.incident import Incident, ResponseRequest
        from core.protection.responses import ResponseResult

        rule = Rule(action="Hibernate", email=False)
        stamp = datetime.now()
        event = Event(stamp, "Fixture", "", "USB", "", rule=rule)
        request = ResponseRequest(
            Incident("fixture", event, rule, False),
            stamp,
            shred_paths=("/sensitive/synthetic",),
            shred_enabled=True,
        )
        primary = ResponseResult(request, "submitted", "accepted")
        self.session.model.record_local_response(primary)
        self.session.model.record_local_response(
            ResponseResult(request, "unknown", "uncertain", component="shred")
        )
        self.assertIs(self.session.model.local_response, primary)
        self.assertEqual(
            self.session.model.events[-1].title, "Shredding response"
        )
        self.assertNotIn(
            "/sensitive/synthetic",
            repr(self.session.model.events[-1]),
        )

    def test_developer_live_mode_snapshots_consent_and_disarms_pending_work(
        self,
    ) -> None:
        """
        Require explicit consent and honor retirement.

        :return: None.
        :rtype: None
        """

        session = self.session
        self.assertFalse(session.developer_helper_armed)
        with self.assertRaises(ValueError):
            session.set_developer_helper_armed(True)
        session.helper.enabled = True
        adapter = FakeAdapter()
        session.responses.adapter = adapter
        session.model.save_rule(
            action="Hibernate", grace_seconds=5, email=False
        )
        session.preferences.edit(
            shred_enabled=True, shred_paths=("/synthetic/original",)
        )
        session.set_developer_helper_armed(True)
        session.model.simulate("usb")
        advance_countdown(session.model, 5)
        self.assertEqual(len(adapter.requests), 1)
        request = adapter.requests[0]
        self.assertTrue(request.live_test)
        self.assertTrue(request.incident.simulation)
        self.assertEqual(request.shred_paths, ("/synthetic/original",))
        session.set_developer_helper_armed(False)
        self.assertEqual(session.model.local_response.status, "unknown")
        adapter.callbacks[0]("executed", "confirmed")
        self.app.processEvents()
        self.assertEqual(session.model.local_response.status, "unknown")
        self.assertEqual(
            session.model.events[-1].title, "Live developer response"
        )
        session.helper.enabled = False

    def test_arming_during_countdown_never_upgrades_existing_simulation(
        self,
    ) -> None:
        """
        Require consent before the original simulated incident starts.

        :return: None.
        :rtype: None
        """

        session = self.session
        session.helper.enabled = True
        adapter = FakeAdapter()
        session.responses.adapter = adapter
        session.model.save_rule(grace_seconds=5, email=False)
        session.model.simulate("usb")
        session.set_developer_helper_armed(True)
        advance_countdown(session.model, 5)
        for _ in range(3):
            self.app.processEvents()
        self.assertEqual(adapter.requests, [])
        self.assertEqual(session.model.local_response.status, "simulated")
        session.helper.enabled = False

    def test_disarming_revokes_countdown_consent_even_after_rearming(
        self,
    ) -> None:
        """
        Do not restore revoked consent by toggling live mode again.

        :return: None.
        :rtype: None
        """

        session = self.session
        session.helper.enabled = True
        adapter = FakeAdapter()
        session.responses.adapter = adapter
        session.model.save_rule(grace_seconds=5, email=False)
        session.set_developer_helper_armed(True)
        session.model.simulate("usb")
        session.set_developer_helper_armed(False)
        session.set_developer_helper_armed(True)
        advance_countdown(session.model, 5)
        for _ in range(3):
            self.app.processEvents()
        self.assertEqual(adapter.requests, [])
        self.assertEqual(session.model.local_response.status, "simulated")
        session.helper.enabled = False

    def test_cleanup_continues_after_failure_and_rejects_late_results(
        self,
    ) -> None:
        """
        Surface failures while still closing every remaining dependency.

        :return: None.
        :rtype: None
        """

        session = self.session
        with (
            patch.object(
                session.camera, "stop", side_effect=RuntimeError("private")
            ),
            patch.object(session.mail, "stop") as mail,
            patch.object(session.observations, "stop") as observations,
            patch.object(session.model, "close") as model,
            self.assertLogs("presentation.app.session", "CRITICAL") as logs,
            self.assertRaises(ExceptionGroup),
        ):
            session.close()
        mail.assert_called_once()
        observations.assert_called_once()
        model.assert_called_once()
        self.assertNotIn("private", str(logs.output))
        events = tuple(session.model.events)
        session.mail.completed.emit("alarm", True, "accepted")
        self.assertEqual(tuple(session.model.events), events)
        session.model.close()
