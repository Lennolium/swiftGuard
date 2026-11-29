#!/usr/bin/env python3

"""
storage/test_history_writer.py: Verify asynchronous history persistence.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-29"
__status__ = "Development"

# Imports.
import sqlite3
import unittest
from dataclasses import replace
from datetime import datetime
from threading import Event as ThreadEvent
from time import monotonic
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtCore import QTimer
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from core.protection.model import Event, ProtectionModel, Rule
from core.storage.event_store import EventStore
from core.storage.history_writer import HistoryWrite, HistoryWriter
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
                    side_effect=sqlite3.OperationalError("fixture failure"),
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
