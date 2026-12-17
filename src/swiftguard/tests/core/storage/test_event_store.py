#!/usr/bin/env python3

"""
storage/test_event_store.py: Verify bounded, restart-safe history.

Exercise SQLite transactions, retention, immutable snapshots, and model
signals. Create scratch databases only under the current project
directory.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import json
import os
import shutil
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch
from uuid import uuid4

import apsw

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.config import MAX_EVENTS, MAX_GROUP_CHANGES
from core.protection.model import Event, ProtectionModel, Rule
from core.storage.event_store import (
    MAX_PAYLOAD_BYTES,
    EventStore,
    _decode,
    _encode,
)
from core.storage.history_file import _key_connection

TEST_HISTORY_KEY = bytes(range(32))
from tests.support.timing import advance_countdown


class EventStoreTests(unittest.TestCase):
    """
    Verify SQLite history and model persistence without production
    integration.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Create the shared Qt application needed by model countdown
        timers.

        :return: None.
        :rtype: None
        """

        instance = QApplication.instance()
        if instance is None:
            cls.app = QApplication([])
        else:
            assert isinstance(instance, QApplication)
            cls.app = instance

    def setUp(self) -> None:
        """
        Create a project-local private scratch directory for this test.

        :return: None.
        :rtype: None
        """

        self.directory = Path.cwd() / f".event-store-tests-{uuid4().hex}"
        self.directory.mkdir(mode=0o700)
        self.path = self.directory / "history.sqlite3"
        self.models: list[ProtectionModel] = []
        self.stores: list[EventStore] = []

    def tearDown(self) -> None:
        """
        Close model/store connections and remove project-local scratch
        files.

        :return: None.
        :rtype: None
        """

        for model in self.models:
            model.close()
            self.assertTrue(model.history_writer.finished.wait(10))
        for store in self.stores:
            store.close()
        shutil.rmtree(self.directory)

    def model(
        self,
        persistent: bool = True,
        *,
        seed_demo: bool = False,
    ) -> ProtectionModel:
        """
        Create a tracked model with grouped settings and optional
        persistence.

        :param persistent: Whether to use this test's shared SQLite
            file.
        :type persistent: bool
        :param seed_demo: Explicitly enable synthetic test fixtures.
        :type seed_demo: bool
        :return: New model.
        :rtype: ProtectionModel
        """

        for existing in self.models:
            self.flush(existing)
        model = ProtectionModel(
            unified_reactions=True,
            database_path=self.path if persistent else None,
            history_key=TEST_HISTORY_KEY,
            seed_demo=seed_demo,
        )
        self.models.append(model)
        return model

    def flush(
        self,
        model: ProtectionModel,
    ) -> None:
        """
        Await test durability without adding waits to runtime code.

        :param model: Model whose queued writes must settle.
        :type model: ProtectionModel
        :return: None.
        :rtype: None
        """

        self.assertTrue(model.history_writer.idle.wait(10))
        self.app.processEvents()

    def store(
        self,
        path: Path | None = None,
    ) -> EventStore:
        """
        Create a tracked repository connection.

        :param path: SQLite path, or isolated memory storage when
            absent.
        :type path: Path or None
        :return: New repository.
        :rtype: EventStore
        """

        store = EventStore(path, encryption_key=TEST_HISTORY_KEY)
        self.stores.append(store)
        return store

    def event(
        self,
        title: str = "Canonical alarm",
    ) -> Event:
        """
        Build a fully populated immutable event snapshot.

        :param title: Canonical event title.
        :type title: str
        :return: Complete event snapshot.
        :rtype: Event
        """

        now = datetime.now()
        return Event(
            time=now,
            title=title,
            detail="Unknown device · not approved",
            sensor="USB",
            result="Defuse countdown running",
            alert=True,
            rule=Rule(webcam=True, grace_seconds=27),
            armed=True,
            monitored=True,
            device="Demo Device",
            category="responses",
            end_time=now,
            changes=((now, "Webcam photo", "On"),),
        )

    def test_history_countdown_requires_an_integer(self) -> None:
        """
        Reject ambiguous numeric types before restoring a stored rule.

        :return: None.
        :rtype: None
        """

        event = self.event()
        payload = _encode(event)
        self.assertEqual(_decode(payload), event)
        for value in (True, False, 27.0, "27", None):
            fields = json.loads(payload)
            fields["rule"]["grace_seconds"] = value
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "history defuse period"),
            ):
                _decode(json.dumps(fields))

    def test_decode_rule_changes_and_event_validation_order(self) -> None:
        """
        Reject malformed rule and changes before event field failures.

        :return: None.
        :rtype: None
        """

        fields = json.loads(_encode(self.event()))
        fields["rule"]["grace_seconds"] = True
        fields["changes"] = [["bad-change", "field", "value"]]
        fields["time"] = "bad-event"
        with self.assertRaisesRegex(
            ValueError, "Invalid history defuse period"
        ):
            _decode(json.dumps(fields))
        fields["rule"]["grace_seconds"] = 27
        with self.assertRaisesRegex(ValueError, "bad-change"):
            _decode(json.dumps(fields))
        fields["changes"] = [[datetime.now().isoformat(), "field", "value"]]
        with self.assertRaisesRegex(ValueError, "bad-event"):
            _decode(json.dumps(fields))
        fields["time"] = datetime.now().isoformat()
        fields["changes"] = [[], []]
        with self.assertRaisesRegex(
            ValueError, "Invalid history settings change"
        ):
            _decode(json.dumps(fields))
        fields["changes"] = [[]] * (MAX_GROUP_CHANGES + 1)
        with self.assertRaisesRegex(
            ValueError, "Invalid history settings changes"
        ):
            _decode(json.dumps(fields))
        fields["rule"] = None
        fields["changes"] = []
        self.assertIsNone(_decode(json.dumps(fields)).rule)

    def test_decode_rejects_aware_dates_and_preserves_legacy_actions(
        self,
    ) -> None:
        """
        Keep local timestamps naive and historical action names
        unchanged.

        :return: None.
        :rtype: None
        """

        event = replace(self.event(), rule=Rule(action="Lock screen"))
        fields = json.loads(_encode(event))
        aware_time = datetime.now().astimezone().isoformat()
        fields["time"] = aware_time
        with self.assertRaisesRegex(ValueError, "local model time"):
            _decode(json.dumps(fields))
        fields["time"] = event.time.isoformat()
        naive_end_time = fields["end_time"]
        fields["end_time"] = aware_time
        with self.assertRaisesRegex(ValueError, "local model time"):
            _decode(json.dumps(fields))
        fields["end_time"] = naive_end_time
        fields["changes"][0][0] = aware_time
        with self.assertRaisesRegex(ValueError, "local model time"):
            _decode(json.dumps(fields))

        self.assertEqual(_decode(_encode(event)), event)

    def test_store_uses_reexported_encoder_at_call_site(self) -> None:
        """
        Keep event-store monkeypatches effective after codec extraction.

        :return: None.
        :rtype: None
        """

        store = self.store()
        event = self.event()
        encoded = _encode(event)
        with patch(
            "core.storage.event_store._encode", return_value=encoded
        ) as encode:
            store.save(event, None)
        encode.assert_called_once_with(event)

    def test_normal_models_are_empty_and_fixture_history_is_seeded_once(
        self,
    ) -> None:
        """
        Keep normal models free of synthetic state and seed fixtures
        only on demand.

        :return: None.
        :rtype: None
        """

        normal = self.model(seed_demo=False)
        self.assertEqual(normal.events, [])
        self.assertEqual(normal.devices, {})
        self.assertEqual(normal.trusted, set())
        with self.assertRaisesRegex(RuntimeError, "fixture mode"):
            normal.simulate("usb")
        self.assertEqual(self.model(seed_demo=False).events, [])

        fixture_path = self.directory / "development" / "events.sqlite3"
        fixture = ProtectionModel(
            unified_reactions=True,
            database_path=fixture_path,
            history_key=TEST_HISTORY_KEY,
            seed_demo=True,
        )
        self.models.append(fixture)
        self.flush(fixture)
        self.assertEqual(len(fixture.events), 3)
        restarted_fixture = ProtectionModel(
            unified_reactions=True,
            database_path=fixture_path,
            history_key=TEST_HISTORY_KEY,
            seed_demo=True,
        )
        self.models.append(restarted_fixture)
        self.assertEqual(len(restarted_fixture.events), 3)

        isolated_fixture = self.model(persistent=False, seed_demo=True)
        self.assertEqual(len(isolated_fixture.events), 3)
        isolated = self.model(persistent=False, seed_demo=True)
        isolated.add_event("Only here", "No shared history")
        self.assertEqual(
            len(self.model(persistent=False, seed_demo=True).events), 3
        )
        self.assertEqual(self.model(seed_demo=False).events, [])

    def test_snapshot_round_trip_and_literal_search(self) -> None:
        """
        Preserve every canonical field and query bounded Unicode search
        results.

        :return: None.
        :rtype: None
        """

        store = self.store(self.path)
        event = self.event("Älarm 100%_")
        identifier, removed = store.save(event, pending=None)
        self.assertEqual(removed, ())
        reloaded = self.store(self.path)
        self.assertEqual(reloaded.load(), [(identifier, event)])
        self.assertEqual(reloaded.load("älarm 100%_"), [(identifier, event)])
        self.assertEqual(
            reloaded.load("Unknown device"), [(identifier, event)]
        )
        self.assertEqual(reloaded.load("' OR 1 = 1 --"), [])
        self.assertEqual(reloaded.load(limit=0), [])
        with self.assertRaises(ValueError):
            reloaded.load(limit=MAX_EVENTS + 1)

    def test_add_and_group_replacement_become_durable_in_order(self) -> None:
        """
        Queue replacements without mutating earlier
        snapshots.

        :return: None.
        :rtype: None
        """

        model = self.model()
        model.set_sensor("USB", False)
        original = model.events[-1]
        model.set_sensor("USB", True)
        self.assertEqual(len(model.events), 1)
        self.assertEqual(len(original.changes), 1)
        self.assertEqual(len(model.events[-1].changes), 2)
        self.assertEqual(self.model().events, model.events)
        model.save_rule(email=False, webcam=True, grace_seconds=42)
        snapshot = model.events[-1]
        self.assertEqual(snapshot.rule, model.rule)
        model.add_event("Boundary", "Ends editing burst")
        model.save_rule(grace_seconds=43)
        self.assertEqual(
            snapshot.rule.grace_seconds if snapshot.rule else None, 42
        )
        self.assertEqual(self.model().events, model.events)

    def test_group_capacity_starts_a_new_row_without_losing_changes(
        self,
    ) -> None:
        """
        Bound continuously edited groups to 256 timestamped changes per
        event.

        :return: None.
        :rtype: None
        """

        model = self.model()
        for index in range(MAX_GROUP_CHANGES + 1):
            model.record_setting("responses", "Action", f"Choice {index}")
        self.assertEqual(
            [len(event.changes) for event in model.events], [256, 1]
        )
        self.assertEqual(self.model().events, model.events)
        with self.assertRaises(ValueError):
            self.store().save(
                replace(
                    self.event(),
                    changes=model.events[0].changes + model.events[1].changes,
                ),
                pending=None,
            )

    def test_repeated_defuse_period_edits_coalesce(self) -> None:
        """
        Keep a slider editing burst bounded while preserving its final
        snapshot.

        :return: None.
        :rtype: None
        """

        model = self.model()
        for index in range(300):
            model.record_setting(
                "responses", "Defuse period", f"{index % 121} s"
            )
        self.assertEqual(len(model.events), 1)
        self.assertEqual(len(model.events[0].changes), 1)
        self.assertEqual(self.model().events, model.events)

    def test_pending_alarm_recovers_once_as_interrupted(self) -> None:
        """
        Recover a crash without restarting countdown or pretending it
        resolved.

        :return: None.
        :rtype: None
        """

        original = self.model(seed_demo=True)
        original.sensors["Bluetooth"] = True
        original.save_rule(grace_seconds=37, webcam=True, action="Power off")
        original.simulate("bluetooth")
        original.timer.stop()
        alarm = original.events[-1]
        original.save_rule(grace_seconds=9, webcam=False, action="Lock screen")
        restarted = self.model()
        interrupted = restarted.events[-1]
        self.assertEqual(interrupted.title, "Incident interrupted")
        self.assertIn(alarm.time.isoformat(), interrupted.detail)
        self.assertEqual(interrupted.rule, alarm.rule)
        self.assertEqual(interrupted.device, alarm.device)
        self.assertEqual(interrupted.sensor, alarm.sensor)
        self.assertEqual(interrupted.monitored, alarm.monitored)
        self.assertEqual(interrupted.armed, alarm.armed)
        self.assertTrue(interrupted.alert)
        self.assertFalse(restarted.alarm)
        self.assertFalse(restarted.timer.isActive())
        self.assertEqual(restarted.countdown, 0)
        self.assertIsNone(restarted.outcome)
        self.assertEqual(self.model().events, restarted.events)
        self.assertFalse(
            any(
                event.title == "Incident defused" for event in restarted.events
            )
        )
        self.assertFalse(
            any(
                event.result == "Response triggered"
                for event in restarted.events
            )
        )

    def test_defusal_and_timeout_clear_pending_atomically(self) -> None:
        """
        Leave resolved incidents resolved across the following process
        start.

        :return: None.
        :rtype: None
        """

        model = self.model(seed_demo=True)
        model.simulate("usb")
        model.defuse()
        self.assertEqual(self.model().events, model.events)
        model.save_rule(grace_seconds=1)
        model.simulate("usb")
        advance_countdown(model)
        self.assertEqual(model.outcome, "critical")
        self.assertEqual(self.model().events, model.events)
        model.save_rule(grace_seconds=0)
        model.simulate("usb")
        self.assertFalse(model.alarm)
        self.assertEqual(model.outcome, "critical")
        self.assertEqual(self.model().events, model.events)

    def test_nonterminal_ticks_only_emit_countdown_changed(self) -> None:
        """
        Avoid general refreshes and SQLite writes during nonterminal
        countdown.

        :return: None.
        :rtype: None
        """

        model = self.model(seed_demo=True)
        model.save_rule(grace_seconds=2)
        model.simulate("usb")
        changed = QSignalSpy(model.changed)
        countdown = QSignalSpy(model.countdown_changed)
        event_added = QSignalSpy(model.event_added)
        revision = model.event_revision
        with patch.object(model.history_writer, "submit") as submit:
            advance_countdown(model)
            self.assertEqual(countdown.count(), 1)
            self.assertEqual(changed.count(), 0)
            self.assertEqual(event_added.count(), 0)
            self.assertEqual(model.event_revision, revision)
            submit.assert_not_called()
        advance_countdown(model)
        self.assertEqual(countdown.count(), 1)
        self.assertEqual(changed.count(), 1)
        self.assertEqual(event_added.count(), 1)
        advance_countdown(model)
        self.assertEqual(changed.count(), 1)

    def test_retention_uses_both_age_and_count_on_load_and_write(self) -> None:
        """
        Remove old records even below the count bound and count overflow
        at once.

        :return: None.
        :rtype: None
        """

        store = self.store()
        event = self.event()
        for index in range(MAX_EVENTS + 1):
            store.save(replace(event, title=f"Event {index}"), pending=None)
        loaded = store.load()
        self.assertEqual(len(loaded), MAX_EVENTS)
        self.assertEqual(loaded[0][1].title, "Event 1")
        identifier, removed = store.save(
            replace(event, time=datetime.now() - timedelta(days=31)),
            pending=None,
        )
        self.assertIn(identifier, removed)
        self.assertEqual(len(store.load()), MAX_EVENTS)
        with store.connection:
            store.connection.execute(
                "UPDATE events SET created_at = ? WHERE id = ?",
                (
                    (datetime.now() - timedelta(days=31)).timestamp(),
                    loaded[0][0],
                ),
            )
        self.assertEqual(len(store.load()), MAX_EVENTS - 1)
        disk = self.store(self.path)
        identifier, _ = disk.save(event, pending=None)
        with disk.connection:
            disk.connection.execute(
                "UPDATE events SET created_at = ? WHERE id = ?",
                (
                    (datetime.now() - timedelta(days=31)).timestamp(),
                    identifier,
                ),
            )
        self.assertEqual(self.store(self.path).load(), [])

    def test_model_list_stays_bounded_and_revision_changes_on_pruning(
        self,
    ) -> None:
        """
        Keep UI-compatible event lists synchronized with retained
        database rows.

        :return: None.
        :rtype: None
        """

        model = self.model()
        model.add_event("Old event", "Will expire")
        event = model.events[0]
        self.flush(model)
        disk = self.store(self.path)
        with disk.connection:
            disk.connection.execute(
                "UPDATE events SET created_at = ? WHERE id = ?",
                (
                    (datetime.now() - timedelta(days=31)).timestamp(),
                    model._event_ids[0],
                ),
            )
        revision = model.event_revision
        model.add_event("Prunes", "Expired oldest row")
        self.flush(model)
        self.assertNotIn(event, model.events)
        self.assertGreater(model.event_revision, revision)
        self.assertEqual(
            [snapshot for _, snapshot in disk.load()],
            model.events,
        )

    def test_failed_pending_write_rolls_back_event_and_replacement(
        self,
    ) -> None:
        """
        Never commit an event without the associated pending-incident
        state.

        :return: None.
        :rtype: None
        """

        store = self.store()
        event = self.event()
        identifier, _ = store.save(event, pending=None)
        store.connection.execute(
            "CREATE TRIGGER reject_pending BEFORE INSERT ON pending_alarm "
            "BEGIN SELECT RAISE(ABORT, 'test pending failure'); END"
        )
        with self.assertRaises(apsw.ConstraintError):
            store.save(replace(event, title="Failed append"), pending=event)
        with self.assertRaises(apsw.ConstraintError):
            store.save(
                replace(event, title="Failed replacement"),
                pending=event,
                event_id=identifier,
            )
        self.assertEqual(store.load(), [(identifier, event)])
        with self.assertRaises(ValueError):
            store.save(event, pending=None, event_id=identifier + 100)

    def test_failed_interruption_write_preserves_pending_for_next_start(
        self,
    ) -> None:
        """
        Retry recovery safely when its atomic interruption insert fails.

        :return: None.
        :rtype: None
        """

        store = self.store(self.path)
        event = self.event()
        identifier, _ = store.save(event, pending=event)
        store.connection.execute(
            "CREATE TRIGGER reject_interruption BEFORE INSERT ON events "
            "BEGIN SELECT RAISE(ABORT, 'test recovery failure'); END"
        )
        with self.assertRaises(apsw.ConstraintError):
            store.recover_pending()
        self.assertEqual(store.load(), [(identifier, event)])
        self.assertEqual(
            store.connection.execute(
                "SELECT COUNT(*) FROM pending_alarm"
            ).fetchone()[0],
            1,
        )
        store.connection.execute("DROP TRIGGER reject_interruption")
        store.recover_pending()
        self.assertEqual(store.load()[-1][1].title, "Incident interrupted")
        self.assertEqual(len(store.load()), 2)
        store.recover_pending()
        self.assertEqual(len(store.load()), 2)

    def test_interruption_payload_matches_search_text(self) -> None:
        """
        Store the recovered snapshot and its case-folded search text.

        :return: None.
        :rtype: None
        """

        store = self.store()
        event = replace(self.event(), detail="Straße")
        identifier, _ = store.save(event, pending=event)
        recovered = store.recover_pending()[-1]
        search_text, payload = store.connection.execute(
            "SELECT search_text, payload FROM events WHERE id = ?",
            (recovered[0],),
        ).fetchone()
        self.assertEqual(payload, _encode(recovered[1]))
        self.assertEqual(search_text, payload.casefold())
        self.assertEqual(
            store.load("STRASSE"), [(identifier, event), recovered]
        )

    def test_interruption_encoding_failure_preserves_pending(self) -> None:
        """
        Roll back recovery when the interruption exceeds the byte limit.

        :return: None.
        :rtype: None
        """

        store = self.store()
        event = replace(self.event(), detail="")
        remaining = MAX_PAYLOAD_BYTES - len(_encode(event).encode("utf-8"))
        event = replace(event, detail="x" * remaining)
        identifier, _ = store.save(event, pending=event)
        with self.assertRaisesRegex(ValueError, "byte budget"):
            store.recover_pending()
        self.assertFalse(store.connection.in_transaction)
        self.assertEqual(store.load(), [(identifier, event)])
        self.assertEqual(
            store.connection.execute(
                "SELECT payload FROM pending_alarm"
            ).fetchone(),
            (_encode(event),),
        )

    def test_model_reports_failure_without_stopping_live_history(self) -> None:
        """
        Keep live history available and expose a failed durable write.

        :return: None.
        :rtype: None
        """

        model = self.model()
        self.flush(model)
        disk = self.store(self.path)
        disk.connection.execute(
            "CREATE TRIGGER reject_event BEFORE INSERT ON events "
            "BEGIN SELECT RAISE(ABORT, 'test event failure'); END"
        )
        changed = QSignalSpy(model.changed)
        failed = QSignalSpy(model.history_failed)
        with (
            self.assertLogs("core", level="ERROR") as messages,
        ):
            model.add_event("Failed event", "Live but not durable")
            self.flush(model)
        self.assertTrue(messages.output)
        self.assertEqual(model.events[-1].title, "Failed event")
        self.assertEqual(changed.count(), 1)
        self.assertEqual(failed.count(), 1)
        self.assertTrue(model.history_error)
        self.assertEqual(disk.load(), [])

    def test_locked_expiry_notifies_without_waiting_for_persistence(
        self,
    ) -> None:
        """
        Keep expiry responsive while a competing writer holds SQL.

        :return: None.
        :rtype: None
        """

        model = self.model()
        model.incidents.start(
            replace(self.event(), rule=Rule(grace_seconds=3, email=True))
        )
        self.flush(model)
        requests = QSignalSpy(model.incidents.response_requested)
        heartbeat = []
        from PySide6.QtCore import QTimer

        blocker = _key_connection(
            apsw.Connection(str(self.path)), TEST_HISTORY_KEY
        )
        with closing(blocker):
            blocker.execute("BEGIN IMMEDIATE")
            try:
                QTimer.singleShot(0, lambda: heartbeat.append(True))
                advance_countdown(model, 3)
                self.app.processEvents()
                self.assertEqual(requests.count(), 1)
                self.assertEqual(model.outcome, "critical")
                self.assertTrue(heartbeat)
                self.assertFalse(model.history_writer.idle.is_set())
            finally:
                blocker.execute("ROLLBACK")
        self.flush(model)
        advance_countdown(model)
        self.assertEqual(requests.count(), 1)
        self.assertFalse(model.history_error)

    def test_database_permissions_and_symlink_refusal(self) -> None:
        """
        Keep local database contents private and reject redirected
        storage paths.

        :return: None.
        :rtype: None
        """

        path = self.directory / "private" / "history.sqlite3"
        store = self.store(path)
        store.save(self.event(), pending=None)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        os.chmod(path, 0o644)
        with self.assertRaises(OSError):
            self.store(path)
        self.assertEqual(path.stat().st_mode & 0o777, 0o644)
        path.chmod(0o600)
        link = self.directory / "redirect.sqlite3"
        link.symlink_to(path)
        with self.assertRaises(OSError):
            EventStore(link, encryption_key=TEST_HISTORY_KEY)
        link.unlink()
        os.link(path, link)
        original = path.read_bytes()
        with self.assertRaises(OSError):
            EventStore(link, encryption_key=TEST_HISTORY_KEY)
        self.assertEqual(path.read_bytes(), original)
        link.unlink()
        path.parent.chmod(0o755)
        with self.assertRaises(OSError):
            EventStore(path, encryption_key=TEST_HISTORY_KEY)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o755)

    def test_persistent_history_is_encrypted_and_authenticated(self) -> None:
        """
        Encrypt payloads and reject invalid or modified pages.

        :return: None.
        :rtype: None
        """

        marker = "sensitive-device-id-84621"
        store = self.store(self.path)
        self.assertEqual(store.connection.pragma("temp_store"), 2)
        self.assertEqual(store.connection.pragma("hmac_use"), "1")
        self.assertEqual(store.connection.pragma("kdf_iter"), "256000")
        store.save(replace(self.event(), device=marker), pending=None)
        store.close()
        ciphertext = self.path.read_bytes()
        self.assertNotIn(marker.encode(), ciphertext)
        self.assertNotIn(b"SQLite format 3", ciphertext[:32])
        with (
            closing(
                apsw.Connection(
                    str(self.path), flags=apsw.SQLITE_OPEN_READONLY
                )
            ) as unkeyed,
            self.assertRaises(apsw.NotADBError),
        ):
            unkeyed.execute("SELECT * FROM sqlite_master").fetchall()
        with self.assertRaises(apsw.NotADBError):
            EventStore(
                self.path,
                encryption_key=bytes(reversed(TEST_HISTORY_KEY)),
            )

        damaged = bytearray(ciphertext)
        damaged[1024] ^= 1
        self.path.write_bytes(damaged)
        with self.assertRaises(apsw.Error):
            self.store(self.path)

    def test_history_journal_is_encrypted_and_recovers_after_crash(
        self,
    ) -> None:
        """
        Encrypt journal pages and restore an interrupted commit once.

        :return: None.
        :rtype: None
        """

        marker = "journal-device-original"
        devices = {f"{marker}-{index:03d}" for index in range(200)}
        store = self.store(self.path)
        for device in sorted(devices):
            store.save(
                replace(self.event(), device=device, detail="x" * 600),
                pending=None,
            )
        connection = store.connection
        # A tiny cache spills changed pages before commit, like a crash.
        connection.pragma("cache_size", 2)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE events SET payload = replace(payload, ?, ?)",
            (marker, "journal-device-replaced"),
        )
        journal = Path(f"{self.path}-journal")
        self.assertGreater(journal.stat().st_size, 0)
        self.assertNotIn(marker.encode(), journal.read_bytes())
        crash = self.directory / "crash"
        crash.mkdir(mode=0o700)
        for source in (self.path, journal):
            shutil.copyfile(source, crash / source.name)
            (crash / source.name).chmod(0o600)
        connection.execute("ROLLBACK")
        self.assertFalse(journal.exists())
        self.assertEqual({event.device for _, event in store.load()}, devices)
        copied = crash / self.path.name
        hot_journal = crash / journal.name
        self.assertNotEqual(copied.read_bytes(), self.path.read_bytes())
        interrupted = (copied.read_bytes(), hot_journal.read_bytes())
        with self.assertRaises(apsw.Error):
            EventStore(
                copied, encryption_key=bytes(reversed(TEST_HISTORY_KEY))
            )
        self.assertEqual(
            (copied.read_bytes(), hot_journal.read_bytes()), interrupted
        )
        recovered = self.store(copied)
        self.assertFalse(hot_journal.exists())
        self.assertEqual(
            {event.device for _, event in recovered.load()}, devices
        )

    def test_modified_late_page_fails_when_read(self) -> None:
        """
        Detect a modified data page beyond the schema on first read.

        :return: None.
        :rtype: None
        """

        store = self.store(self.path)
        for index in range(200):
            store.save(
                replace(
                    self.event(),
                    device=f"late-page-{index:03d}",
                    detail="x" * 600,
                ),
                pending=None,
            )
        page_size = store.connection.pragma("page_size")
        pages = store.connection.pragma("page_count")
        store.close()
        self.assertGreater(pages, 8)
        damaged = bytearray(self.path.read_bytes())
        damaged[(pages - 1) * page_size + page_size // 2] ^= 1
        self.path.write_bytes(damaged)
        reopened = self.store(self.path)
        with self.assertRaises(apsw.Error):
            reopened.load()

    def test_persistent_history_rejects_missing_key_and_plaintext(
        self,
    ) -> None:
        """
        Reject unkeyed access and leave plaintext databases untouched.

        :return: None.
        :rtype: None
        """

        with self.assertRaisesRegex(ValueError, "requires an encryption key"):
            EventStore(self.path)
        self.assertFalse(self.path.exists())
        with closing(apsw.Connection(str(self.path))) as plaintext:
            plaintext.execute("CREATE TABLE fixture (id INTEGER)")
        self.path.chmod(0o600)
        original = self.path.read_bytes()
        self.assertTrue(original.startswith(b"SQLite format 3"))
        with self.assertRaises(apsw.NotADBError):
            self.store(self.path)
        self.assertEqual(self.path.read_bytes(), original)

    def test_corruption_and_unsupported_schema_are_explicit(self) -> None:
        """
        Surface incompatible or malformed databases without in-memory
        fallback.

        :return: None.
        :rtype: None
        """

        self.path.write_bytes(b"not a SQLite database")
        self.path.chmod(0o600)
        with self.assertRaises(apsw.NotADBError):
            self.store(self.path)
        model = self.model()
        self.assertTrue(model.history_error)
        self.assertFalse(model.history_writer.worker_thread.is_alive())
        self.assertFalse(model.configuration_error)
        model.add_event("Live only", "Not persisted")
        self.assertEqual(model.events[-1].title, "Live only")
        self.assertEqual(self.path.read_bytes(), b"not a SQLite database")
        self.path.unlink()
        connection = _key_connection(
            apsw.Connection(str(self.path)), TEST_HISTORY_KEY
        )
        with closing(connection):
            connection.pragma("user_version", 999)
        self.path.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "Unsupported history schema"):
            self.store(self.path)
        self.path.unlink()
        connection = _key_connection(
            apsw.Connection(str(self.path)), TEST_HISTORY_KEY
        )
        with closing(connection):
            connection.execute("CREATE TABLE unrelated (id INTEGER)")
        self.path.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "Unversioned history schema"):
            self.store(self.path)
        self.path.unlink()
        store = self.store(self.path)
        store.save(self.event(), pending=None)
        with store.connection:
            store.connection.execute("UPDATE events SET payload = '{}'")
        with self.assertRaises(KeyError):
            store.load()

    def test_writer_requires_the_database_loaded_at_startup(self) -> None:
        """
        Do not adopt or recreate an unexpected writer destination.

        :return: None.
        :rtype: None
        """

        original = self.store(self.path)
        self.path.rename(self.directory / "original")
        with self.assertRaises(FileNotFoundError):
            EventStore(
                self.path,
                encryption_key=TEST_HISTORY_KEY,
                identity=original.identity,
            )
        self.assertFalse(self.path.exists())
        other = self.store(self.path)
        with self.assertRaises(OSError):
            EventStore(
                self.path,
                encryption_key=TEST_HISTORY_KEY,
                identity=original.identity,
            )
        self.assertEqual(other.load(), [])

    def test_payload_budget_and_failed_recovery_are_atomic(self) -> None:
        """
        Reject oversized writes and preserve pending state on bad reads.

        :return: None.
        :rtype: None
        """

        store = self.store(self.path)
        event = self.event()
        store.save(event, pending=event)
        with self.assertRaises(ValueError):
            store.save(
                replace(event, detail="é" * (MAX_PAYLOAD_BYTES // 2)),
                pending=None,
            )
        self.assertEqual(len(store.load()), 1)
        with store.connection:
            store.connection.execute(
                "UPDATE events SET payload = ?",
                (" " * (MAX_PAYLOAD_BYTES + 1),),
            )
        with self.assertRaisesRegex(ValueError, "payload"):
            store.recover_pending()
        self.assertEqual(
            store.connection.execute(
                "SELECT COUNT(*) FROM pending_alarm"
            ).fetchone(),
            (1,),
        )
        self.assertEqual(
            store.connection.execute("SELECT COUNT(*) FROM events").fetchone(),
            (1,),
        )

    def test_excessive_row_count_fails_without_bulk_deletion(self) -> None:
        """
        Bound retention work without silently truncating unusual input.

        :return: None.
        :rtype: None
        """

        store = self.store()
        with store.connection:
            store.connection.executemany(
                "INSERT INTO events(created_at, search_text, payload) "
                "VALUES (0, '', '{}')",
                (() for _ in range(MAX_EVENTS + 2)),
            )
        with self.assertRaisesRegex(ValueError, "history growth"):
            store.load()
        self.assertEqual(
            store.connection.execute("SELECT COUNT(*) FROM events").fetchone(),
            (MAX_EVENTS + 2,),
        )


if __name__ == "__main__":
    unittest.main()
