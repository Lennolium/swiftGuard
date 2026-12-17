#!/usr/bin/env python3

"""
protection/test_sensor_events.py: Verify event subscription lifecycle.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import unittest
from collections.abc import Callable
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtCore import QObject, QProcess, Qt, QTimer
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.platform import bluetooth_notifications
from core.protection.monitor import (
    BluetoothMonitor,
    EventProfilerMonitor,
    PowerMonitor,
    ProfilerMonitor,
    WiFiMonitor,
)
from core.protection.sensor_events import SensorEvents


class FakeSource:
    """
    Retain controllable callbacks without accessing native frameworks.
    """

    def __init__(
        self,
        changed: Callable[..., None],
        failed: Callable[[], None],
    ) -> None:
        """
        Prepare a fake subscription.

        :param changed: Event callback.
        :type changed: Callable
        :param failed: Failure callback.
        :type failed: Callable
        :return: None.
        :rtype: None
        """

        self.changed = changed
        self.failed = failed
        self.active = False
        self.fail_start = False

    def start(self) -> None:
        """
        Start or simulate an unavailable native subscription.

        :return: None.
        :rtype: None
        :raises RuntimeError: When start is configured to fail.
        """

        if self.fail_start:
            raise RuntimeError("unavailable")
        self.active = True

    def stop(self) -> None:
        """
        Mark the subscription inactive.

        :return: None.
        :rtype: None
        """

        self.active = False

    def valid(self) -> bool:
        """
        Return the controllable subscription state.

        :return: Whether the subscription remains active.
        :rtype: bool
        """

        return self.active


class SensorEventsTests(unittest.TestCase):
    """
    Check callbacks, fallback, sleep and retirement in isolation.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse the application for queued signal delivery.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Create an inert subscription and capture its native sources.

        :return: None.
        :rtype: None
        """

        self.owner = QObject()
        self.poll = QTimer(self.owner)
        self.poll.setInterval(5000)
        self.sources: list[FakeSource] = []
        self.delivered: list[tuple[object, ...]] = []

        def create(
            changed: Callable[..., None],
            failed: Callable[[], None],
        ) -> FakeSource:
            """
            Create one source per generation.

            :param changed: Event callback.
            :type changed: Callable
            :param failed: Failure callback.
            :type failed: Callable
            :return: Retained fake source.
            :rtype: FakeSource
            """

            source = FakeSource(changed, failed)
            self.sources.append(source)
            return source

        self.events = SensorEvents(
            self.owner,
            "Bluetooth",
            self.poll,
            5000,
            create,
            self.delivered.append,
        )
        self.degraded = QSignalSpy(self.events.degraded)
        self.addCleanup(self.events.stop)

    def test_subscription_and_failure_keep_original_fallback(self) -> None:
        """
        Dispatch current events and restore fast polling after failure.

        :return: None.
        :rtype: None
        """

        self.events.start()
        self.assertEqual(self.poll.interval(), 120_000)
        source = self.sources[-1]
        source.changed("disconnected", "test")
        self.app.processEvents()
        self.assertEqual(self.delivered, [("disconnected", "test")])
        source.failed()
        self.app.processEvents()
        self.assertEqual(self.poll.interval(), 5000)
        self.assertEqual(self.degraded.count(), 1)
        self.assertEqual(self.delivered[-1], ())
        source.changed("stale")
        self.app.processEvents()
        self.assertNotIn(("stale",), self.delivered)

    def test_missing_bluetooth_metadata_uses_fast_fallback(self) -> None:
        """
        Missing metadata retains fast polling without native I/O.

        :return: None.
        :rtype: None
        """

        events = SensorEvents(
            self.owner,
            "Bluetooth",
            self.poll,
            5000,
            bluetooth_notifications.BluetoothNotifications,
            self.delivered.append,
        )
        self.addCleanup(events.stop)
        degraded = QSignalSpy(events.degraded)
        with (
            patch.object(bluetooth_notifications, "require_cocoa"),
            patch.object(bluetooth_notifications, "NSBundle") as bundle,
            patch.object(bluetooth_notifications, "_device_class") as device,
        ):
            usage = bundle.mainBundle.return_value.objectForInfoDictionaryKey_
            usage.return_value = None
            events.start()
            device.assert_not_called()
        self.assertFalse(events.active)
        self.assertEqual(self.poll.interval(), 5000)
        self.assertEqual(degraded.count(), 1)

    def test_sleep_rearms_and_discards_old_callbacks(self) -> None:
        """
        Reconcile after sleep without accepting the previous generation.

        :return: None.
        :rtype: None
        """

        with (
            patch(
                "core.protection.sensor_events.monotonic",
                side_effect=[10.0, 11.0],
            ),
            patch(
                "core.protection.sensor_events.continuous_monotonic",
                side_effect=[10.0, 21.0],
            ),
        ):
            self.events.start()
            old = self.sources[-1]
            old.changed("stale")
            self.events._check_wake()
        self.app.processEvents()
        self.assertFalse(old.active)
        self.assertEqual(len(self.sources), 2)
        self.assertEqual(self.delivered, [()])
        self.assertEqual(self.poll.interval(), 120_000)

    def test_invalid_source_falls_back_and_retired_callbacks_are_ignored(
        self,
    ) -> None:
        """
        Surface invalidation and reject notifications after stop.

        :return: None.
        :rtype: None
        """

        self.events.start()
        source = self.sources[-1]
        source.active = False
        self.events._check_wake()
        self.assertEqual(self.poll.interval(), 5000)
        self.assertEqual(self.degraded.count(), 1)
        self.events.stop()
        source.failed()
        source.changed("stale")
        self.app.processEvents()
        self.assertEqual(self.degraded.count(), 1)
        self.assertEqual(self.delivered, [()])

    def test_registration_failure_never_enables_slow_polling(self) -> None:
        """
        Keep the original cadence when native registration fails.

        :return: None.
        :rtype: None
        """

        with patch.object(FakeSource, "start", side_effect=RuntimeError):
            self.events.start()
        self.assertEqual(self.poll.interval(), 5000)
        self.assertEqual(self.degraded.count(), 1)
        self.assertFalse(self.sources[-1].active)

    def test_profiler_coalesces_events_during_acquisition(self) -> None:
        """
        Follow an in-flight read with another without overlapping it.

        :return: None.
        :rtype: None
        """

        monitor = EventProfilerMonitor("Power", FakeSource)
        self.addCleanup(monitor.stop)
        with patch.object(ProfilerMonitor, "acquire") as acquire:
            monitor.start()
            acquire.assert_called_once()
            acquire.reset_mock()
            with patch.object(
                monitor.process,
                "state",
                return_value=QProcess.ProcessState.Running,
            ):
                monitor._event_changed(())
                monitor._event_changed(())
            acquire.assert_not_called()
            with patch.object(ProfilerMonitor, "completed"):
                monitor.completed(0, QProcess.ExitStatus.NormalExit)
            acquire.assert_called_once()

    def test_sensor_adapters_request_reads_and_restore_fallback(self) -> None:
        """
        Each live subscription triggers reads and retains its fallback.

        :return: None.
        :rtype: None
        """

        for cls, adapter, fallback in (
            (BluetoothMonitor, "BluetoothNotifications", 5000),
            (WiFiMonitor, "WiFiNotifications", 10000),
            (PowerMonitor, "PowerNotifications", 5000),
        ):
            with (
                self.subTest(sensor=cls.__name__),
                patch(f"core.protection.monitor.{adapter}", FakeSource),
                patch(
                    "core.platform.location.LocationPermission.status",
                    return_value=Qt.PermissionStatus.Granted,
                ),
            ):
                monitor = cls()
                try:
                    with patch.object(monitor, "acquire") as acquire:
                        monitor.start()
                        self.assertEqual(monitor.poll.interval(), 120_000)
                        acquire.assert_called_once()
                        acquire.reset_mock()
                        source = monitor._events._source
                        assert isinstance(source, FakeSource)
                        source.changed()
                        self.app.processEvents()
                        acquire.assert_called_once()
                        if isinstance(monitor, EventProfilerMonitor):
                            monitor.report_error("test failure")
                            self.assertEqual(monitor.poll.interval(), fallback)
                            monitor.updated.emit(object())
                            self.assertEqual(monitor.poll.interval(), 120_000)
                        source.failed()
                        self.app.processEvents()
                        self.assertEqual(monitor.poll.interval(), fallback)
                finally:
                    monitor.stop()
