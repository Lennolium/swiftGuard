#!/usr/bin/env python3

"""
protection/test_usb_hybrid.py: Test USB reconciliation without hardware.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import ctypes
import plistlib
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QByteArray, QProcess
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from core.platform.usb_notifications import (
    USBNotificationError,
    USBNotifications,
    USBRegistryEvent,
    USBRegistryIdentity,
)
from core.protection.model import ProtectionModel
from core.protection.monitor import USBMonitor, usb_devices
from core.protection.observation import ObservationController
from core.storage.settings import ConfigurationStore
from tests.core.protection.test_monitor import snapshot
from tests.core.storage.test_settings import MemoryPasswords


def empty_snapshot() -> bytes:
    """
    Create a valid empty profiler inventory.

    :return: Serialized test inventory.
    :rtype: bytes
    """

    return plistlib.dumps([{"_dataType": "SPUSBDataType", "_items": []}])


class USBHybridTests(unittest.TestCase):
    """
    Verify ordering, uncertain events and fail-closed fallback.
    """

    @classmethod
    def setUpClass(cls) -> None:
        """
        Provide an inert Qt event loop for monitor signals.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """
        Prepare a monitor with mocked native and subprocess operations.

        :return: None.
        :rtype: None
        """

        self.monitor = USBMonitor()
        self.monitor._selected_type = "SPUSBDataType"
        self.addCleanup(self.monitor.stop)
        self.native_start = patch.object(self.monitor._native, "start")
        self.native_stop = patch.object(self.monitor._native, "stop")
        self.started_native = self.native_start.start()
        self.stopped_native = self.native_stop.start()
        self.addCleanup(self.native_start.stop)
        self.addCleanup(self.native_stop.stop)
        self.start_process = patch.object(self.monitor.process, "start")
        self.process_start = self.start_process.start()
        self.addCleanup(self.start_process.stop)
        self.uncertain = QSignalSpy(self.monitor.uncertain)
        self.updated = QSignalSpy(self.monitor.updated)
        self.identity = USBRegistryIdentity(
            0x1234, 0x5678, 0x100000, "serial-1"
        )

    def complete(
        self,
        payload: bytes,
    ) -> None:
        """
        Deliver one successful inert profiler result.

        :param payload: Fixture property-list bytes.
        :type payload: bytes
        :return: None.
        :rtype: None
        """

        with (
            patch.object(
                self.monitor.process,
                "readAllStandardOutput",
                return_value=QByteArray(payload),
            ),
            patch.object(
                self.monitor.process,
                "readAllStandardError",
                return_value=QByteArray(),
            ),
        ):
            self.monitor.completed(0, QProcess.ExitStatus.NormalExit)

    def test_initial_registration_and_two_minute_reconciliation(
        self,
    ) -> None:
        """
        Register before the initial scan and retain the safety poll.

        :return: None.
        :rtype: None
        """

        order: list[str] = []
        with (
            patch.object(
                self.monitor._native,
                "start",
                side_effect=lambda: order.append("native"),
            ),
            patch.object(
                self.monitor.process,
                "start",
                side_effect=lambda: order.append("scan"),
            ),
        ):
            self.monitor.start()
        self.assertEqual(order, ["native", "scan"])
        self.assertEqual(self.monitor.poll.interval(), 120_000)
        self.complete(empty_snapshot())
        self.assertEqual(self.updated.count(), 1)
        self.assertEqual(self.uncertain.count(), 0)

    def test_discovery_preserves_event_until_selected_snapshot(self) -> None:
        """
        Keep registry changes while profiler types are being discovered.

        :return: None.
        :rtype: None
        """

        self.monitor._selected_type = None
        assert self.monitor._types is not None
        with patch.object(self.monitor._types, "start") as discover:
            self.monitor.start()
            self.monitor._device_changed(
                USBRegistryEvent("connected", self.identity)
            )
        self.assertGreaterEqual(discover.call_count, 1)
        self.assertEqual(self.process_start.call_count, 0)
        self.assertEqual(len(self.monitor._events), 1)
        self.monitor._type_selected("SPUSBDataType")
        self.assertEqual(self.monitor.process.arguments()[0], "SPUSBDataType")
        self.assertEqual(len(self.monitor._inflight_events), 1)
        self.complete(snapshot())
        self.assertEqual(self.updated.count(), 1)
        self.assertEqual(self.uncertain.count(), 0)

    def test_discovery_failure_is_visible_and_retried(self) -> None:
        """
        Failed discovery cannot publish an empty successful snapshot.

        :return: None.
        :rtype: None
        """

        self.monitor._selected_type = None
        assert self.monitor._types is not None
        failed = QSignalSpy(self.monitor.failed)
        with patch.object(self.monitor._types, "start"):
            self.monitor.start()
            with self.assertLogs("core.protection.monitor", "ERROR"):
                self.monitor._types.failed.emit("Discovery failed")
        self.assertEqual(failed.count(), 1)
        self.assertEqual(self.updated.count(), 0)
        self.assertEqual(self.monitor.poll.interval(), 2000)

    def test_notification_start_failure_keeps_old_polling(self) -> None:
        """
        Surface failed native setup and keep the two-second fallback.

        :return: None.
        :rtype: None
        """

        degraded = QSignalSpy(self.monitor.degraded)
        with (
            patch.object(
                self.monitor._native,
                "start",
                side_effect=USBNotificationError("fixture"),
            ),
            self.assertLogs("core.protection.monitor", "ERROR"),
        ):
            self.monitor.start()
        self.assertEqual(self.monitor.poll.interval(), 2000)
        self.assertEqual(degraded.count(), 1)
        self.assertEqual(self.process_start.call_count, 1)

    def test_resolved_connection_and_disconnection_are_not_uncertain(
        self,
    ) -> None:
        """
        Match registry events to the old and new profiler snapshots.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        self.complete(empty_snapshot())
        self.monitor._device_changed(
            USBRegistryEvent("connected", self.identity)
        )
        self.complete(snapshot())
        self.monitor._device_changed(
            USBRegistryEvent("disconnected", self.identity)
        )
        self.complete(empty_snapshot())
        self.assertEqual(self.updated.count(), 3)
        self.assertEqual(self.uncertain.count(), 0)

    def test_event_matching_consumes_each_transition_once(self) -> None:
        """
        Reject duplicate and unknown events without modifying inventory.

        :return: None.
        :rtype: None
        """

        devices = usb_devices(snapshot())
        event = USBRegistryEvent("connected", self.identity)
        self.assertFalse(self.monitor._events_unresolved((), devices, [event]))
        self.assertTrue(
            self.monitor._events_unresolved((), devices, [event, event])
        )
        self.assertTrue(
            self.monitor._events_unresolved(
                (), devices, [USBRegistryEvent("connected", None)]
            )
        )
        removal = USBRegistryEvent("disconnected", self.identity)
        self.assertFalse(
            self.monitor._events_unresolved(devices, (), [removal])
        )

    def test_reconcile_missing_location_requires_unique_match(self) -> None:
        """
        Match available evidence without accepting ambiguous changes.

        :return: None.
        :rtype: None
        """

        node = {
            "_name": "Drive",
            "USBKeyHardwareType": "Removable",
            "USBDeviceKeyVendorID": "0x1234",
            "USBDeviceKeyProductID": "0x5678",
            "USBDeviceKeySerialNumber": "serial-1",
        }
        report = [{"_dataType": "SPUSBHostDataType", "_items": [node]}]
        devices = usb_devices(plistlib.dumps(report))
        connected = USBRegistryEvent("connected", self.identity)
        disconnected = USBRegistryEvent("disconnected", self.identity)
        self.assertFalse(
            self.monitor._events_unresolved((), devices, [connected])
        )
        self.assertFalse(
            self.monitor._events_unresolved(devices, (), [disconnected])
        )
        self.assertTrue(
            self.monitor._events_unresolved(
                (), devices, [connected, connected]
            )
        )
        other = USBRegistryEvent(
            "connected", USBRegistryIdentity(0x1234, 0x5678, 2, "wrong")
        )
        self.assertTrue(self.monitor._events_unresolved((), devices, [other]))
        node["USBDeviceKeySerialNumber"] = "Not Provided"
        report[0]["_items"] = [node, node]
        duplicates = usb_devices(plistlib.dumps(report))
        self.assertTrue(
            self.monitor._events_unresolved((), duplicates, [connected])
        )
        report[0]["_items"] = [node]
        missing_serial = usb_devices(plistlib.dumps(report))
        self.assertFalse(
            self.monitor._events_unresolved((), missing_serial, [connected])
        )

    def test_inventory_diagnostics_count_without_identifiers(self) -> None:
        """
        Diagnose skipped records without logging device-provided values.

        :return: None.
        :rtype: None
        """

        report = plistlib.loads(snapshot())
        records = report[0]["_items"][0]["_items"]
        records.extend(
            [
                {"_name": "private-one", "vendor_id": "private-vendor"},
                {"_name": "private-two", "product_id": "private-product"},
                {"_name": "private-three"},
                {"_name": "private-four", "Built-in_Device": "yes"},
            ]
        )
        self.monitor.start()
        with self.assertLogs("core.protection.monitor", "INFO") as logs:
            self.complete(plistlib.dumps(report))
        output = "\n".join(logs.output)
        self.assertIn("accepted=1 builtin=2", output)
        self.assertIn("missing_vendor=1 missing_product=1", output)
        self.assertIn("unidentified_leaves=1", output)
        self.assertNotIn("private", output)
        self.assertNotIn("serial-1", output)
        self.assertEqual(self.updated.count(), 1)

    def test_reconciliation_diagnostics_distinguish_unknown_and_unmatched(
        self,
    ) -> None:
        """
        Record only counts while preserving uncertain event handling.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        self.complete(empty_snapshot())
        self.monitor._device_changed(USBRegistryEvent("connected", None))
        with self.assertLogs("core.protection.monitor", "INFO") as logs:
            self.complete(empty_snapshot())
        output = "\n".join(logs.output)
        self.assertIn("connected_events=1", output)
        self.assertIn("missing_identity=1 unmatched=0", output)
        self.assertNotIn("serial-1", output)
        self.assertEqual(self.uncertain.count(), 1)
        self.monitor._device_changed(
            USBRegistryEvent("connected", self.identity)
        )
        with self.assertLogs("core.protection.monitor", "INFO") as logs:
            self.complete(empty_snapshot())
        self.assertIn("missing_identity=0 unmatched=1", "\n".join(logs.output))
        self.assertEqual(self.uncertain.count(), 2)

    def test_rejected_inventory_is_not_published_as_empty(self) -> None:
        """
        Record rejection while retaining the last successful inventory.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        self.complete(snapshot())
        report = plistlib.loads(snapshot())
        report[0]["_items"][0]["_items"][0]["location_id"] = 42
        with self.assertLogs("core.protection.monitor", "WARNING") as logs:
            self.complete(plistlib.dumps(report))
        self.assertIn("USB inventory rejected", "\n".join(logs.output))
        self.assertEqual(self.updated.count(), 1)
        self.assertEqual(len(self.monitor._last_snapshot or ()), 1)

    def test_transient_and_unidentifiable_events_are_not_silenced(
        self,
    ) -> None:
        """
        Report changes missing from snapshots as uncertain.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        self.complete(empty_snapshot())
        self.monitor._device_changed(
            USBRegistryEvent("connected", self.identity)
        )
        self.complete(empty_snapshot())
        self.assertEqual(self.uncertain.count(), 1)
        self.monitor._device_changed(USBRegistryEvent("disconnected", None))
        self.complete(empty_snapshot())
        self.assertEqual(self.uncertain.count(), 2)

    def test_event_during_scan_retries_before_publishing_stale_inventory(
        self,
    ) -> None:
        """
        Preserve overlapping events and reject the obsolete snapshot.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        with patch.object(
            self.monitor.process,
            "state",
            return_value=QProcess.ProcessState.Running,
        ):
            self.monitor._device_changed(
                USBRegistryEvent("connected", self.identity)
            )
        self.complete(empty_snapshot())
        self.assertEqual(self.updated.count(), 0)
        self.assertEqual(self.process_start.call_count, 2)
        self.complete(snapshot())
        self.assertEqual(self.updated.count(), 1)
        self.assertEqual(self.uncertain.count(), 0)

    def test_continuous_events_cannot_extend_verification_deadline(
        self,
    ) -> None:
        """
        Bound overlapping scans independently of queue size and retries.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        event = USBRegistryEvent("connected", self.identity)
        with patch.object(
            self.monitor.process,
            "state",
            return_value=QProcess.ProcessState.Running,
        ):
            self.monitor._device_changed(event)
            self.assertTrue(self.monitor._event_deadline.isActive())
            self.assertEqual(self.monitor._event_deadline.interval(), 2000)
            with patch.object(self.monitor._event_deadline, "start") as start:
                self.monitor._device_changed(event)
                self.monitor._device_changed(event)
                start.assert_not_called()
        self.complete(empty_snapshot())
        self.assertEqual(self.updated.count(), 0)
        self.assertTrue(self.monitor._event_deadline.isActive())
        with self.assertLogs("core.protection.monitor", "WARNING"):
            self.monitor._event_deadline.timeout.emit()
        self.assertEqual(self.uncertain.count(), 1)
        self.complete(snapshot())
        self.assertFalse(self.monitor._event_deadline.isActive())

    def test_event_deadline_fires_during_continuous_notifications(
        self,
    ) -> None:
        """
        Deliver an uncertain change without waiting for a quiet scan.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        event = USBRegistryEvent("connected", self.identity)
        with (
            patch.object(
                self.monitor.process,
                "state",
                return_value=QProcess.ProcessState.Running,
            ),
            self.assertLogs("core.protection.monitor", "WARNING"),
        ):
            self.monitor._device_changed(event)
            for _ in range(7):
                QTest.qWait(350)
                self.monitor._device_changed(event)
        self.assertGreaterEqual(self.uncertain.count(), 1)
        self.assertEqual(self.updated.count(), 0)
        self.assertLess(len(self.monitor._events), 256)
        self.assertTrue(self.monitor._native_active)

    def test_stopped_monitor_cancels_event_deadline(self) -> None:
        """
        Never report a retired event as a new monitoring-session change.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        self.monitor._device_changed(
            USBRegistryEvent("connected", self.identity)
        )
        self.monitor.stop()
        self.assertFalse(self.monitor._event_deadline.isActive())
        self.monitor._event_deadline.timeout.emit()
        self.assertEqual(self.uncertain.count(), 0)

    def test_wake_reregisters_and_refreshes(self) -> None:
        """
        Reconcile after sleep without an artificial elapsed-time wait.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        self.monitor._awake_at = 100
        self.monitor._continuous_at = 100
        with (
            patch("core.protection.monitor.monotonic", return_value=105),
            patch(
                "core.protection.monitor.continuous_monotonic",
                return_value=165,
            ),
            patch.object(self.monitor._native, "valid", return_value=True),
        ):
            self.monitor._check_wake()
        self.assertEqual(self.stopped_native.call_count, 1)
        self.assertEqual(self.started_native.call_count, 2)
        self.assertEqual(self.process_start.call_count, 2)

    def test_invalid_iterator_reverts_without_inventing_a_device_event(
        self,
    ) -> None:
        """
        Surface monitoring failure without claiming a USB transition.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        degraded = QSignalSpy(self.monitor.degraded)
        with (
            patch.object(self.monitor._native, "valid", return_value=False),
            self.assertLogs("core.protection.monitor", "ERROR"),
        ):
            self.monitor._check_wake()
        self.assertEqual(self.monitor.poll.interval(), 2000)
        self.assertEqual(degraded.count(), 1)
        self.assertEqual(self.uncertain.count(), 0)

    def test_wake_registration_failure_starts_fallback(self) -> None:
        """
        Restore polling if resubscription cannot be re-established.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        self.monitor._awake_at = self.monitor._continuous_at = 100
        with (
            patch("core.protection.monitor.monotonic", return_value=105),
            patch(
                "core.protection.monitor.continuous_monotonic",
                return_value=165,
            ),
            patch.object(self.monitor._native, "valid", return_value=True),
            patch.object(
                self.monitor._native,
                "start",
                side_effect=USBNotificationError("fixture"),
            ),
            self.assertLogs("core.protection.monitor", "ERROR"),
        ):
            self.monitor._check_wake()
        self.assertEqual(self.monitor.poll.interval(), 2000)
        self.assertEqual(self.uncertain.count(), 0)

    def test_invalid_scan_keeps_unmatched_registry_event(self) -> None:
        """
        Report unknown changes even when profiler decoding fails.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        self.complete(empty_snapshot())
        self.monitor._device_changed(
            USBRegistryEvent("connected", self.identity)
        )
        with self.assertLogs("core.protection.monitor", "ERROR"):
            self.complete(b"not a property list")
        self.assertEqual(self.uncertain.count(), 1)
        self.assertEqual(self.updated.count(), 1)

    def test_stopped_monitor_ignores_late_notifications(self) -> None:
        """
        Reject callbacks from a retired acquisition generation.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        self.monitor.stop()
        self.monitor._device_changed(
            USBRegistryEvent("connected", self.identity)
        )
        self.monitor._notification_failed(self.monitor._generation)
        self.assertEqual(self.process_start.call_count, 1)
        self.assertEqual(self.uncertain.count(), 0)

    def test_retired_failure_does_not_affect_new_subscription(self) -> None:
        """
        Ignore queued failures emitted by an earlier activation.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        generation = self.monitor._generation
        self.monitor.stop()
        self.monitor.start()
        self.monitor._notification_failed(generation)
        self.assertEqual(self.monitor.poll.interval(), 120_000)
        self.assertEqual(self.uncertain.count(), 0)

    def test_restart_preserves_events_while_old_process_exits(self) -> None:
        """
        Do not consume new-session events as an old process completes.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        with (
            patch.object(
                self.monitor.process,
                "state",
                return_value=QProcess.ProcessState.Running,
            ),
            patch.object(self.monitor.process, "kill"),
        ):
            self.monitor.stop()
            self.monitor.start()
            self.monitor._device_changed(
                USBRegistryEvent("connected", self.identity)
            )
        assert self.monitor._types is not None
        with patch.object(self.monitor._types, "start"):
            self.complete(empty_snapshot())
        self.assertEqual(len(self.monitor._events), 1)
        self.monitor._type_selected("SPUSBDataType")
        self.assertEqual(self.updated.count(), 0)
        self.assertEqual(len(self.monitor._inflight_events), 1)
        self.complete(snapshot())
        self.assertEqual(self.updated.count(), 1)
        self.assertEqual(self.uncertain.count(), 0)

    def test_notification_overflow_is_visible_and_falls_back(self) -> None:
        """
        A bounded queue never silently discards the excess event.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        event = USBRegistryEvent("connected", self.identity)
        self.monitor._events = [event] * 256
        self.monitor._device_changed(event)
        self.app.processEvents()
        self.assertEqual(self.uncertain.count(), 1)
        self.assertEqual(self.monitor.poll.interval(), 2000)

    def test_transient_pair_during_scan_is_not_lost(self) -> None:
        """
        Flag an insertion and removal absent from both snapshots.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        self.complete(empty_snapshot())
        with patch.object(
            self.monitor.process,
            "state",
            return_value=QProcess.ProcessState.Running,
        ):
            self.monitor._device_changed(
                USBRegistryEvent("connected", self.identity)
            )
            self.monitor._device_changed(
                USBRegistryEvent("disconnected", self.identity)
            )
        self.complete(empty_snapshot())
        self.complete(empty_snapshot())
        self.assertEqual(self.uncertain.count(), 1)

    def test_failed_to_start_reports_inflight_event(self) -> None:
        """
        Never lose a registry event when no profiler process starts.

        :return: None.
        :rtype: None
        """

        self.monitor.start()
        self.complete(empty_snapshot())
        self.monitor._device_changed(
            USBRegistryEvent("connected", self.identity)
        )
        with self.assertLogs("core.protection.monitor", "ERROR"):
            self.monitor.process_error(QProcess.ProcessError.FailedToStart)
        self.assertEqual(self.uncertain.count(), 1)
        self.assertEqual(self.monitor._inflight_events, [])

    def test_approved_device_is_still_approved_at_another_port(self) -> None:
        """
        Correlation location never changes the approval policy.

        :return: None.
        :rtype: None
        """

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = ConfigurationStore(
            Path(directory.name) / "settings.json", MemoryPasswords()
        )
        original = usb_devices(snapshot())[0]
        store.update(approval=(original, True))
        model = ProtectionModel(
            configuration_store=store, unified_reactions=True
        )
        self.addCleanup(model.close)
        controller = ObservationController(model, enabled=False)
        self.addCleanup(controller.stop)
        controller._started = True
        model.enable_usb_observation()
        model.armed = False
        self.monitor.updated.connect(controller._usb_received)
        self.monitor.uncertain.connect(controller._usb_uncertain)
        self.monitor.start()
        self.complete(snapshot())
        self.monitor._device_changed(
            USBRegistryEvent("disconnected", self.identity)
        )
        self.complete(empty_snapshot())
        model.armed = True
        moved = snapshot().replace(b"0x00100000 / 1", b"0x00200000 / 2")
        self.monitor._device_changed(
            USBRegistryEvent(
                "connected",
                USBRegistryIdentity(0x1234, 0x5678, 0x200000, "serial-1"),
            )
        )
        self.complete(moved)
        self.assertEqual(self.uncertain.count(), 0)
        self.assertFalse(model.alarm)
        self.assertIn(usb_devices(moved)[0].name, model.trusted)

    def test_legacy_numbered_policy_survives_profiler_renumbering(
        self,
    ) -> None:
        """
        Preserve legacy device policies after profiler renumbering.

        :return: None.
        :rtype: None
        """

        for policy in ("approval", "dead_man_switch"):
            with (
                self.subTest(policy=policy),
                tempfile.TemporaryDirectory() as path,
            ):
                store = ConfigurationStore(
                    Path(path) / "settings.json", MemoryPasswords()
                )
                device = usb_devices(snapshot())[0]
                legacy = replace(device, name=device.name + " / 1")
                if policy == "approval":
                    store.update(approval=(legacy, True))
                else:
                    store.update(dead_man_switch=(legacy, True))
                model = ProtectionModel(
                    configuration_store=store, unified_reactions=True
                )
                try:
                    model.armed = False
                    model.enable_usb_observation()
                    model.apply_usb_snapshot((device,))
                    selected = (
                        model.trusted
                        if policy == "approval"
                        else model.dead_man_switches
                    )
                    self.assertIn(device.name, selected)
                    before = len(model.events)
                    renumbered = usb_devices(
                        snapshot().replace(
                            b"0x00100000 / 1", b"0x00100000 / 2"
                        )
                    )[0]
                    model.apply_usb_snapshot((renumbered,))
                    self.assertIn(device.name, selected)
                    self.assertEqual(len(model.events), before)
                    model.apply_usb_snapshot(())
                    if policy == "dead_man_switch":
                        self.assertEqual(
                            model.events[-1].title,
                            "Dead-man switch disconnected",
                        )
                finally:
                    model.close()

    def test_uncertain_signal_uses_normal_alarm_path(self) -> None:
        """
        Honor the sensor and alarm policy for unresolved USB changes.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(unified_reactions=True)
        self.addCleanup(model.close)
        controller = ObservationController(model, enabled=False)
        self.addCleanup(controller.stop)
        controller._started = True
        model.enable_usb_observation()
        controller._usb_uncertain()
        self.assertTrue(model.alarm)
        incident = model.incidents.current
        assert incident is not None
        self.assertEqual(incident.event.title, "Unverified USB change")
        self.assertEqual(incident.event.sensor, "USB")
        self.assertEqual(len(usb_devices(snapshot())), 1)


class USBNativeIteratorTests(unittest.TestCase):
    """
    Verify iterator arming and object ownership using synthetic IOKit.
    """

    def test_registry_identity_rejects_non_integer_identifiers(self) -> None:
        """
        Reject bool and coerced IDs while releasing both native objects.

        :return: None.
        :rtype: None
        """

        source = USBNotifications(lambda event: None, lambda: None)
        source._io = io = MagicMock()
        source._cf = cf = MagicMock()

        def properties(
            entry: int,
            output: object,
            allocator: object,
            options: int,
        ) -> int:
            """
            Return an inert owned property dictionary handle.

            :param entry: Synthetic registry entry.
            :type entry: int
            :param output: Output dictionary pointer.
            :type output: object
            :param allocator: Unused native allocator.
            :type allocator: object
            :param options: Unused native options.
            :type options: int
            :return: Successful native status.
            :rtype: int
            """

            ctypes.cast(output, ctypes.POINTER(ctypes.c_void_p))[0] = 10
            return 0

        io.IORegistryEntryCreateCFProperties.side_effect = properties
        cf.CFPropertyListCreateData.return_value = 20
        valid = {"idVendor": 1, "idProduct": 2, "locationID": 3}
        cases = [(valid, USBRegistryIdentity(1, 2, 3, ""))]
        for field in valid:
            for value in (True, False, 1.0, "1"):
                cases.append(({**valid, field: value}, None))
        for record, expected in cases:
            raw = plistlib.dumps(record)
            buffer = ctypes.create_string_buffer(raw)
            cf.CFDataGetLength.return_value = len(raw)
            cf.CFDataGetBytePtr.return_value = ctypes.addressof(buffer)
            cf.CFRelease.reset_mock()
            with self.subTest(record=record):
                self.assertEqual(source._identity(1), expected)
                self.assertEqual(cf.CFRelease.call_count, 2)
                self.assertEqual(cf.CFRelease.call_args_list[0].args, (20,))
                self.assertEqual(
                    cf.CFRelease.call_args_list[1].args[0].value, 10
                )

    def test_initial_and_subsequent_iterators_are_fully_drained(self) -> None:
        """
        Keep the initial inventory and report only subsequent changes.

        :return: None.
        :rtype: None
        """

        events: list[USBRegistryEvent] = []
        source = USBNotifications(events.append, lambda: None)
        io = MagicMock()
        source._io = io
        identity = USBRegistryIdentity(1, 2, 3, "synthetic")

        def registry_id(
            entry: int,
            output: object,
        ) -> int:
            """
            Supply stable synthetic registry IDs.

            :param entry: Simulated IOKit handle.
            :param output: Native output pointer.
            :return: Successful kernel status.
            :rtype: int
            """

            ctypes.cast(output, ctypes.POINTER(ctypes.c_uint64))[0] = entry
            return 0

        io.IORegistryEntryGetRegistryEntryID.side_effect = registry_id
        io.IOIteratorNext.side_effect = [1, 2, 0, 1, 2, 0, 3, 0, 3, 0]
        with patch.object(source, "_identity", return_value=identity):
            source._drain(10, True)
            source._drain(11, False)
            self.assertEqual(len(source._devices), 2)
            self.assertEqual(events, [])
            source._initial = False
            source._drain(10, True)
            source._drain(11, False)
        self.assertEqual(
            events,
            [
                USBRegistryEvent("connected", identity),
                USBRegistryEvent("disconnected", identity),
            ],
        )
        self.assertEqual(io.IOObjectRelease.call_count, 6)
        self.assertEqual(io.IOIteratorNext.call_count, 10)
