#!/usr/bin/env python3

"""
storage/test_history_writer.py: Verify asynchronous history persistence.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import subprocess
import sys
import textwrap
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from threading import Event as ThreadEvent
from time import monotonic
from typing import ClassVar
from unittest.mock import patch

import apsw
from PySide6.QtCore import QTimer
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from core.config import MAX_GROUP_CHANGES
from core.protection.model import Event, ProtectionModel, Rule
from core.storage.event_store import MAX_PAYLOAD_BYTES, EventStore
from core.storage.history_snapshot import HistoryWrite as SnapshotWrite
from core.storage.history_writer import (
    HistoryWrite,
    HistoryWriter,
    _snapshot_charge,
    _snapshot_text,
)
from tests.support.timing import advance_countdown


class HistoryWriterTests(unittest.TestCase):
    """
    Separate protection and Qt responsiveness from worker durability.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt without native services or application startup.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def test_snapshot_traversal_and_conservative_charge(self) -> None:
        """
        Preserve text order, overhead and shared pending accounting.

        :return: None.
        :rtype: None
        """

        self.assertIs(HistoryWrite, SnapshotWrite)
        rule = Rule(
            name="Rule",
            sensor="Sensor",
            trigger="Trigger",
            condition="Condition",
            action="Action",
        )
        event = Event(
            datetime.now(),
            "Title",
            "é",
            "USB",
            "Observed",
            device="Device",
            category="Category",
            rule=rule,
            changes=((datetime.now(), "Setting", "😀"),),
        )
        texts = (
            "Title",
            "é",
            "USB",
            "Observed",
            "Device",
            "Category",
            "Rule",
            "Sensor",
            "Trigger",
            "Condition",
            "Action",
            "Setting",
            "😀",
        )
        self.assertEqual(tuple(_snapshot_text(event)), texts)
        charge = 2048 + 512 + 4 * sum(len(text) for text in texts)
        self.assertEqual(_snapshot_charge(event), charge)
        self.assertEqual(HistoryWrite(1, event, None).charge, charge)
        self.assertEqual(HistoryWrite(1, event, event).charge, charge)
        self.assertEqual(
            HistoryWrite(1, event, replace(event)).charge, 2 * charge
        )

    def test_snapshot_limits_and_encoding_failures(self) -> None:
        """
        Keep existing group-size and UTF-8 rejection boundaries.

        :return: None.
        :rtype: None
        """

        event = Event(datetime.now(), "", "", "", "")
        for text, expected in (
            ("a" * MAX_PAYLOAD_BYTES, 2048 + 4 * MAX_PAYLOAD_BYTES),
            ("é" * (MAX_PAYLOAD_BYTES // 2), 2048 + 2 * MAX_PAYLOAD_BYTES),
            ("é" * (MAX_PAYLOAD_BYTES // 2 + 1), None),
            ("\ud800", None),
        ):
            with self.subTest(length=len(text), expected=expected):
                self.assertEqual(
                    _snapshot_charge(replace(event, detail=text)), expected
                )
        change = (datetime.now(), "", "")
        self.assertEqual(
            _snapshot_charge(
                replace(event, changes=(change,) * MAX_GROUP_CHANGES)
            ),
            2048 + 512 * MAX_GROUP_CHANGES,
        )
        self.assertIsNone(
            _snapshot_charge(
                replace(event, changes=(change,) * (MAX_GROUP_CHANGES + 1))
            )
        )

    def test_slow_storage_cannot_delay_expiry_or_shutdown(self) -> None:
        """
        Hold SQLite work without delaying the response or Qt heartbeat.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(unified_reactions=True)
        entered, release = ThreadEvent(), ThreadEvent()
        original_save = EventStore.save

        def delayed_save(
            store: EventStore,
            event: Event,
            pending: Event | None,
            event_id: int | None = None,
        ) -> tuple[int, tuple[int, ...]]:
            """
            Delay worker-only storage without blocking the test UI.

            :param store: Worker-owned repository.
            :type store: EventStore
            :param event: Immutable event to persist.
            :type event: Event
            :param pending: Original active incident.
            :type pending: Event or None
            :param event_id: Optional grouped replacement.
            :type event_id: int or None
            :return: Actual storage result after release.
            :rtype: tuple[int, tuple[int, ...]]
            """

            entered.set()
            if not release.wait(10):
                raise TimeoutError("Test did not release storage")
            return original_save(store, event, pending, event_id)

        with patch.object(EventStore, "save", delayed_save):
            try:
                event = Event(
                    datetime.now(),
                    "Trigger",
                    "Fixture",
                    "USB",
                    "Countdown",
                    rule=Rule(grace_seconds=3, email=True),
                )
                model.incidents.start(event)
                self.assertTrue(entered.wait(5))
                requests = QSignalSpy(model.incidents.response_requested)
                mail = QSignalSpy(model.notification_requested)
                heartbeat = []
                QTimer.singleShot(0, lambda: heartbeat.append(True))
                advance_countdown(model, 3)
                QTest.qWait(1)
                self.assertEqual(requests.count(), 1)
                self.assertEqual(mail.count(), 1)
                self.assertTrue(heartbeat)
                self.assertEqual(model.outcome, "critical")
                before = monotonic()
                model.close()
                self.assertLess(monotonic() - before, 0.1)
                self.assertFalse(model.history_writer.finished.is_set())
            finally:
                release.set()
                model.close()
                self.assertTrue(model.history_writer.finished.wait(5))

    def test_bounded_queue_failure_does_not_abort_protection(self) -> None:
        """
        Surface overload instead of silently dropping live history.

        :return: None.
        :rtype: None
        """

        writer = HistoryWriter(None, [])
        failed = QSignalSpy(writer.failed)
        writer.CAPACITY = 1
        event = Event(datetime.now(), "One", "Fixture", "USB", "Observed")
        try:
            writer.submit(HistoryWrite(1, event, None))
            with self.assertLogs("core.storage.history_writer", level="ERROR"):
                writer.submit(
                    HistoryWrite(2, replace(event, title="Two"), None)
                )
            self.assertEqual(failed.count(), 1)
            self.assertEqual(failed.at(0)[0], "queue_full")
        finally:
            writer.start()
            writer.close()
            self.assertTrue(writer.finished.wait(5))

    def test_queue_budget_counts_pending_and_inflight_and_refunds(
        self,
    ) -> None:
        """
        Accept the exact budget, refund commits and latch overflows.

        :return: None.
        :rtype: None
        """

        writer = HistoryWriter(None, [])
        failed = QSignalSpy(writer.failed)
        event = Event(datetime.now(), "One", "Details", "USB", "Pending")
        write = HistoryWrite(1, event, replace(event, title="Other"))
        assert write.charge is not None and write.event_charge is not None
        self.assertGreater(write.charge, write.event_charge)
        self.assertEqual(
            HistoryWrite(1, event, event).charge, write.event_charge
        )
        writer.BYTE_BUDGET = write.charge
        entered, release = ThreadEvent(), ThreadEvent()
        original_save = EventStore.save

        def delayed_save(
            store: EventStore,
            event: Event,
            pending: Event | None,
            event_id: int | None = None,
        ) -> tuple[int, tuple[int, ...]]:
            """
            Hold the in-flight reservation during the next submission.

            :return: The stored row and pruned identifiers.
            :rtype: tuple[int, tuple[int, ...]]
            """

            entered.set()
            if not release.wait(5):
                raise TimeoutError("Test did not release storage")
            return original_save(store, event, pending, event_id)

        writer.start()
        try:
            writer.submit(write)
            self.assertTrue(writer.idle.wait(5))
            self.assertEqual(writer._inflight_bytes, 0)
            self.assertEqual(failed.count(), 0)
            with patch.object(EventStore, "save", delayed_save):
                writer.submit(write)
                self.assertTrue(entered.wait(5))
                writer.submit(HistoryWrite(2, event, None))
                writer.submit(write)
                self.assertEqual(failed.count(), 1)
                self.assertEqual(failed.at(0), ["queue_bytes"])
        finally:
            release.set()
            writer.close()
            self.assertTrue(writer.finished.wait(5))

    def test_oversized_raw_text_is_not_queued_or_retained_by_history(
        self,
    ) -> None:
        """
        Count UTF-8 bytes and report the existing persistence failure.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(unified_reactions=True)
        try:
            text = "é" * (MAX_PAYLOAD_BYTES // 2 + 1)
            event = Event(datetime.now(), "", "", "", "")
            self.assertIsNotNone(
                HistoryWrite(1, replace(event, detail=text[:-1]), None).charge
            )
            self.assertIsNone(
                HistoryWrite(1, event, replace(event, detail=text)).charge
            )
            failed = QSignalSpy(model.history_failed)
            model.add_event("Oversized", text)
            self.assertTrue(model.history_writer.finished.wait(5))
            self.app.processEvents()
            self.assertEqual(failed.count(), 1)
            self.assertEqual(model.events[-1].title, "History not saved")
            self.assertNotIn(text, model.events[-1].detail)
        finally:
            model.close()

    def test_interpreter_exit_drains_before_qt_teardown(self) -> None:
        """
        Finish pending writes before Qt destroys worker signal sources.

        :return: None.
        :rtype: None
        """

        result = subprocess.run(
            [
                sys.executable,
                "-c",
                textwrap.dedent(
                    """
                    import atexit
                    from datetime import datetime
                    from threading import Event as ThreadEvent
                    from time import sleep
                    from PySide6.QtCore import QCoreApplication
                    from core.protection.model import Event
                    from core.storage.event_store import EventStore
                    from core.storage.history_writer import (
                        HistoryWrite, HistoryWriter,
                    )

                    app = QCoreApplication([])
                    entered = ThreadEvent()
                    original = EventStore.save
                    def delayed_save(store, *args, **kwargs):
                        entered.set()
                        sleep(0.1)
                        return original(store, *args, **kwargs)
                    EventStore.save = delayed_save
                    atexit.register(
                        lambda: print("finished", writer.finished.is_set())
                    )
                    writer = HistoryWriter(None, [])
                    writer.start()
                    writer.submit(HistoryWrite(
                        1, Event(datetime.now(), "One", "Fixture",
                                 "USB", "Observed"), None,
                    ))
                    assert entered.wait(5)
                    """
                ),
            ],
            check=False,
            cwd=Path(__file__).resolve().parents[3],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("finished True", result.stdout)
        self.assertNotIn("Exception", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_exit_timeout_retires_late_worker_signals(self) -> None:
        """
        Bound exit waiting and retire signals before Qt destruction.

        :return: None.
        :rtype: None
        """

        from shiboken6 import delete

        writer = HistoryWriter(None, [])
        writer.DRAIN_SECONDS = 0.01
        entered, release = ThreadEvent(), ThreadEvent()
        errors: list[object] = []
        original_save = EventStore.save

        def delayed_save(
            store: EventStore,
            event: Event,
            pending: Event | None,
            event_id: int | None = None,
        ) -> tuple[int, tuple[int, ...]]:
            """
            Hold an in-flight write across Qt destruction.

            :return: Persisted row and removed identifiers.
            :rtype: tuple[int, tuple[int, ...]]
            """

            entered.set()
            if not release.wait(5):
                raise TimeoutError("Test did not release storage")
            return original_save(store, event, pending, event_id)

        with (
            patch.object(EventStore, "save", delayed_save),
            patch("threading.excepthook", errors.append),
        ):
            writer.start()
            try:
                writer.submit(
                    HistoryWrite(
                        1,
                        Event(
                            datetime.now(), "One", "Fixture", "USB", "Observed"
                        ),
                        None,
                    )
                )
                self.assertTrue(entered.wait(5))
                before = monotonic()
                with self.assertLogs(
                    "core.storage.history_writer", level="WARNING"
                ) as logs:
                    writer._finish_at_exit()
                self.assertLess(monotonic() - before, 0.5)
                self.assertTrue(
                    any("did not finish" in line for line in logs.output)
                )
                delete(writer)
            finally:
                release.set()
                writer.close()
                writer.worker_thread.join(timeout=5)
            self.assertFalse(writer.worker_thread.is_alive())
            self.assertTrue(writer.finished.is_set())
            self.assertEqual(errors, [])

    def test_failed_storage_does_not_prevent_defusal_or_next_response(
        self,
    ) -> None:
        """
        Latch storage faults while live incident transitions continue.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(unified_reactions=True)
        try:
            with (
                patch.object(
                    EventStore,
                    "save",
                    side_effect=apsw.SQLError("fixture failure"),
                ),
                self.assertLogs("core", level="ERROR"),
            ):
                event = Event(
                    datetime.now(),
                    "Trigger",
                    "Fixture",
                    "USB",
                    "Countdown",
                    rule=Rule(grace_seconds=3, email=True),
                )
                model.incidents.start(event)
                self.assertTrue(model.history_writer.finished.wait(5))
                self.app.processEvents()
                self.assertTrue(model.history_error)
                model.defuse()
                self.assertEqual(model.outcome, "defused")
                requests = QSignalSpy(model.incidents.response_requested)
                model.incidents.start(event)
                advance_countdown(model, 3)
                self.assertEqual(requests.count(), 1)
                self.assertEqual(model.outcome, "critical")
        finally:
            model.close()
            self.assertTrue(model.history_writer.finished.wait(5))
