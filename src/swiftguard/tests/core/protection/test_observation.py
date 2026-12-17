#!/usr/bin/env python3

"""
protection/test_observation.py: Verify acquisition ownership.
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
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.protection.model import Device, DeviceIdentity, ProtectionModel
from core.protection.monitor import (
    BluetoothSnapshot,
    PowerSnapshot,
    WiFiInterface,
    usb_devices,
)
from core.protection.observation import ObservationController
from tests.core.protection.test_monitor import snapshot


class ObservationTests(unittest.TestCase):
    """
    Verify acquisition signals and lifetime without hardware or windows.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for monitor signals and inert process timers.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Prevent all acquisitions while exercising real monitor signals.

        :return: None.
        :rtype: None
        """

        acquisition = patch("core.protection.monitor.ProfilerMonitor.acquire")
        self.acquire = acquisition.start()
        self.addCleanup(acquisition.stop)
        usb_native = patch(
            "core.platform.usb_notifications.USBNotifications.start"
        )
        usb_native.start()
        self.addCleanup(usb_native.stop)
        event_native = patch(
            "core.protection.sensor_events.SensorEvents.start"
        )
        event_native.start()
        self.addCleanup(event_native.stop)
        native_acquisition = patch(
            "core.protection.monitor.WiFiMonitor.acquire", self.acquire
        )
        native_acquisition.start()
        self.addCleanup(native_acquisition.stop)
        permission = patch(
            "core.platform.location.LocationPermission.status",
            return_value=Qt.PermissionStatus.Granted,
        )
        permission.start()
        self.addCleanup(permission.stop)
        self.model = ProtectionModel(unified_reactions=True)
        for sensor in ("Bluetooth", "Wi-Fi", "Power"):
            self.model.set_sensor(sensor, True)
        self.model.save_rule(email=False, grace_seconds=5)
        self.initial_events = tuple(self.model.events)
        self.addCleanup(self.model.close)
        self.observations = ObservationController(self.model)
        self.addCleanup(self.observations.stop)
        self.problems = QSignalSpy(self.observations.problem_changed)

    def test_wifi_permission_only_for_enabled_monitoring(self) -> None:
        """
        Request location only for enabled WLAN monitoring.

        :return: None.
        :rtype: None
        """

        self.model.set_sensor("Wi-Fi", False)
        with (
            patch(
                "core.platform.location.LocationPermission.status",
                return_value=Qt.PermissionStatus.Undetermined,
            ) as status,
            patch(
                "core.platform.location.LocationPermission.request"
            ) as request,
        ):
            self.observations.start()
            status.assert_not_called()
            request.assert_not_called()
            self.model.set_sensor("Wi-Fi", True)
            status.assert_called_once()
            request.assert_called_once()
            self.model.set_sensor("Wi-Fi", False)
            self.observations._protection_enabled()
            request.assert_called_once()

    def test_event_fallback_remains_visible_after_successful_reads(
        self,
    ) -> None:
        """
        Preserve fallback status without discarding sensor readings.

        :return: None.
        :rtype: None
        """

        self.observations.start()
        bluetooth = self.observations.bluetooth
        wifi = self.observations.wifi
        power = self.observations.power
        assert bluetooth is not None
        assert wifi is not None
        assert power is not None
        for monitor in (bluetooth, wifi, power):
            monitor.degraded.emit()
        bluetooth.updated.emit(BluetoothSnapshot(False, ()))
        wifi.updated.emit((WiFiInterface("en0", False, False, None),))
        power.updated.emit(PowerSnapshot("AC Power", 100, "charged"))
        for sensor in ("Bluetooth", "Wi-Fi", "Power"):
            self.assertIn(
                "polling fallback", self.model.observation_messages[sensor]
            )
        self.assertIn("AC Power", self.model.observation_messages["Power"])
        self.assertIn(
            "switched off", self.model.observation_messages["Bluetooth"]
        )

    def test_creation_is_inert_and_start_is_idempotent(self) -> None:
        """
        Register sources without acquiring until presentation is ready.

        :return: None.
        :rtype: None
        """

        self.acquire.assert_not_called()
        self.assertEqual(self.model.devices, {})
        self.assertEqual(tuple(self.model.events), self.initial_events)
        self.assertEqual(
            self.model.observed_sensors,
            {"USB", "Bluetooth", "Wi-Fi", "Power"},
        )
        usb = self.observations.usb
        assert usb is not None
        usb.updated.emit(usb_devices(snapshot()))
        usb.failed.emit("premature fixture failure")
        self.assertEqual(self.model.devices, {})
        self.assertEqual(tuple(self.model.events), self.initial_events)
        self.assertEqual(self.problems.count(), 0)
        self.observations.start()
        self.observations.start()
        self.assertEqual(self.acquire.call_count, 4)
        for monitor in (
            self.observations.usb,
            self.observations.bluetooth,
            self.observations.wifi,
            self.observations.power,
        ):
            assert monitor is not None
            self.assertTrue(monitor.running)
            self.assertTrue(monitor.poll.isActive())

    def test_dead_man_connections_are_allowed_and_disconnects_alarm(
        self,
    ) -> None:
        """
        Apply switches to multiple USB and Bluetooth devices.

        :return: None.
        :rtype: None
        """

        model = self.model
        for sensor in ("USB", "Bluetooth"):
            for index in range(2):
                with self.subTest(sensor=sensor, index=index):
                    model.armed = False
                    device = Device(
                        f"Fixture {sensor} {index}",
                        sensor,
                        "fixture",
                        True,
                        DeviceIdentity(sensor, (("address", str(index)),)),
                    )
                    model.apply_observation(sensor, (device,))
                    model.set_trusted(device.name, True)
                    model.set_dead_man_switch(device.name, True)
                    self.assertNotIn(device.name, model.trusted)
                    model.apply_observation(sensor, ())
                    model.armed = True
                    model.save_rule(condition="Any change")
                    model.apply_observation(sensor, (device,))
                    self.assertFalse(model.alarm)
                    model.apply_observation(sensor, ())
                    self.assertTrue(model.alarm)
                    assert model.incidents.current is not None
                    self.assertEqual(
                        model.incidents.current.event.title,
                        "Dead-man switch disconnected",
                    )
                    model.defuse()
        self.assertEqual(len(model.dead_man_switches), 4)

    def test_dead_man_disconnects_respect_pause_and_disabled_sensor(
        self,
    ) -> None:
        """
        Respect global pause and disabled sensors.

        :return: None.
        :rtype: None
        """

        model = self.model
        model.armed = False
        devices = usb_devices(snapshot())
        model.apply_observation("USB", devices)
        name = devices[0].name
        model.set_dead_man_switch(name, True)
        model.apply_observation("USB", ())
        self.assertFalse(model.alarm)
        model.apply_observation("USB", devices)
        model.armed = True
        model.sensors["USB"] = False
        model.apply_observation("USB", ())
        self.assertFalse(model.alarm)
        model.set_trusted(name, True)
        self.assertNotIn(name, model.dead_man_switches)
        self.assertIn(name, model.trusted)

    def test_wifi_dead_man_connection_loss_and_network_replacement(
        self,
    ) -> None:
        """
        Detect loss even when the replacement network is approved.

        :return: None.
        :rtype: None
        """

        model = self.model
        home = (WiFiInterface("en7", True, True, "Fixture"),)
        other = (WiFiInterface("en7", True, True, "Other"),)
        off = (WiFiInterface("en7", False, False, None),)
        model.armed = False
        model.apply_wifi_snapshot(other)
        model.set_trusted("Other · Wi-Fi:en7", True)
        model.apply_wifi_snapshot(home)
        name = "Fixture · Wi-Fi:en7"
        model.set_dead_man_switch(name, True)
        model.apply_wifi_snapshot(off)
        model.armed = True
        model.save_rule(condition="Any change")
        model.apply_wifi_snapshot(home)
        self.assertFalse(model.alarm)
        model.apply_wifi_snapshot(other)
        self.assertTrue(model.alarm)
        assert model.incidents.current is not None
        self.assertEqual(model.incidents.current.event.device, name)
        model.defuse()
        model.apply_wifi_snapshot(home)
        self.assertFalse(model.alarm)
        model.apply_wifi_snapshot(off)
        self.assertTrue(model.alarm)

    def apply_switch_snapshot(
        self,
        sensor: str,
        device: Device,
        connected: bool,
    ) -> None:
        """
        Publish switch presence through the sensor's model entry point.

        :param sensor: Observed sensor.
        :type sensor: str
        :param device: Connected fixture identity.
        :type device: Device
        :param connected: Whether the switch remains present.
        :type connected: bool
        :return: None.
        :rtype: None
        """

        if sensor == "Wi-Fi":
            self.model.apply_wifi_snapshot(
                (
                    WiFiInterface(
                        "en7",
                        True,
                        connected,
                        "Fixture" if connected else None,
                    ),
                )
            )
        elif sensor == "Bluetooth":
            self.model.apply_bluetooth_snapshot(
                BluetoothSnapshot(True, (device,) if connected else ())
            )
        else:
            self.model.apply_usb_snapshot((device,) if connected else ())

    def test_first_fresh_snapshot_preserves_dead_man_loss(self) -> None:
        """
        Detect known switch loss after protection or sensor activation.

        :return: None.
        :rtype: None
        """

        model = self.model
        for sensor in ("USB", "Bluetooth", "Wi-Fi"):
            for activation in ("protection", "sensor"):
                with self.subTest(sensor=sensor, activation=activation):
                    model.set_armed(False)
                    device = Device(
                        "Fixture · Wi-Fi:en7"
                        if sensor == "Wi-Fi"
                        else f"Fixture {sensor}",
                        sensor,
                        "en7" if sensor == "Wi-Fi" else "fixture",
                        True,
                        DeviceIdentity(sensor, (("name", "Fixture"),)),
                    )
                    self.apply_switch_snapshot(sensor, device, True)
                    model.set_dead_man_switch(device.name, True)
                    if activation == "sensor":
                        model.set_sensor(sensor, False)
                    model.set_armed(True)
                    if activation == "sensor":
                        model.set_sensor(sensor, True)
                    self.assertNotIn(sensor, model.observation_baselines)
                    self.apply_switch_snapshot(sensor, device, False)
                    self.assertTrue(model.alarm)
                    assert model.incidents.current is not None
                    self.assertEqual(
                        model.incidents.current.event.title,
                        "Dead-man switch disconnected",
                    )
                    self.assertEqual(
                        model.incidents.current.event.device, device.name
                    )
                    before = len(model.events)
                    self.apply_switch_snapshot(sensor, device, False)
                    self.assertEqual(len(model.events), before)
                    model.defuse()

    def test_fresh_baseline_does_not_invent_dead_man_loss(self) -> None:
        """
        Allow unchanged presence and switches already observed absent.

        :return: None.
        :rtype: None
        """

        model = self.model
        for sensor in ("USB", "Bluetooth", "Wi-Fi"):
            for connected in (False, True):
                with self.subTest(sensor=sensor, connected=connected):
                    model.set_armed(False)
                    device = Device(
                        "Fixture · Wi-Fi:en7"
                        if sensor == "Wi-Fi"
                        else f"Fixture {sensor}",
                        sensor,
                        "en7" if sensor == "Wi-Fi" else "fixture",
                        True,
                        DeviceIdentity(sensor, (("name", "Fixture"),)),
                    )
                    self.apply_switch_snapshot(sensor, device, True)
                    model.set_dead_man_switch(device.name, True)
                    self.apply_switch_snapshot(sensor, device, connected)
                    self.assertFalse(model.alarm)
                    model.set_armed(True)
                    self.apply_switch_snapshot(sensor, device, connected)
                    self.assertFalse(model.alarm)

    def test_first_wifi_scan_detects_switch_loss_to_approved_network(
        self,
    ) -> None:
        """
        Do not let an approved replacement conceal initial switch loss.

        :return: None.
        :rtype: None
        """

        model = self.model
        model.set_armed(False)
        other = (WiFiInterface("en7", True, True, "Other"),)
        home = (WiFiInterface("en7", True, True, "Fixture"),)
        model.apply_wifi_snapshot(other)
        model.set_trusted("Other · Wi-Fi:en7", True)
        model.apply_wifi_snapshot(home)
        name = "Fixture · Wi-Fi:en7"
        model.set_dead_man_switch(name, True)
        model.set_armed(True)
        model.apply_wifi_snapshot(other)
        self.assertTrue(model.alarm)
        assert model.incidents.current is not None
        self.assertEqual(model.incidents.current.event.device, name)

    def test_disabled_fixture_creates_no_hardware_sources(self) -> None:
        """
        Keep isolated and seeded windows free of real acquisition.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(seed_demo=True)
        try:
            observations = ObservationController(model, enabled=False)
            observations.start()
            observations.stop()
            observations.start()
            self.assertIsNone(observations.usb)
            self.assertIsNone(observations.bluetooth)
            self.assertIsNone(observations.wifi)
            self.assertIsNone(observations.power)
            self.assertEqual(model.observed_sensors, set())
            self.acquire.assert_not_called()
        finally:
            model.close()

    def test_initial_selection_controls_start_without_writing_settings(
        self,
    ) -> None:
        """
        Honor disabled sources and edits made before acquisition starts.

        :return: None.
        :rtype: None
        """

        self.model.set_sensor("USB", False)
        self.model.set_sensor("Wi-Fi", False)
        self.acquire.assert_not_called()
        self.observations.start()
        self.assertEqual(self.acquire.call_count, 2)
        usb = self.observations.usb
        wifi = self.observations.wifi
        assert usb is not None and wifi is not None
        self.assertFalse(usb.running)
        self.assertFalse(wifi.running)
        self.model.set_sensor("USB", True)
        self.assertTrue(usb.running)
        self.assertEqual(self.acquire.call_count, 3)

    def test_disabled_sources_ignore_late_snapshots_and_errors(
        self,
    ) -> None:
        """
        Preserve last-known inventory and each disabled source's state.

        :return: None.
        :rtype: None
        """

        self.observations.start()
        sources = (
            ("USB", self.observations.usb, usb_devices(snapshot())),
            (
                "Bluetooth",
                self.observations.bluetooth,
                BluetoothSnapshot(True, ()),
            ),
            (
                "Wi-Fi",
                self.observations.wifi,
                (WiFiInterface("en7", True, True, "Fixture"),),
            ),
            (
                "Power",
                self.observations.power,
                PowerSnapshot("AC Power", 80, "charging"),
            ),
        )
        for sensor, monitor, data in sources:
            assert monitor is not None
            monitor.updated.emit(data)
            self.model.set_sensor(sensor, False)
        events = tuple(self.model.events)
        devices = dict(self.model.devices)
        messages = dict(self.model.observation_messages)
        problems = self.problems.count()
        for sensor, monitor, data in sources:
            assert monitor is not None
            with self.subTest(sensor=sensor):
                monitor.updated.emit(data)
                monitor.failed.emit("late fixture failure")
                self.assertFalse(monitor.running)
                self.assertFalse(monitor.poll.isActive())
        self.assertEqual(self.model.devices, devices)
        self.assertEqual(tuple(self.model.events), events)
        self.assertEqual(self.model.observation_messages, messages)
        self.assertEqual(self.problems.count(), problems)

    def test_reactivation_does_not_invent_absent_devices(
        self,
    ) -> None:
        """
        Disconnected initial states are quiet; later changes alarm.

        :return: None.
        :rtype: None
        """

        self.observations.start()
        sources = (
            (
                "USB",
                self.observations.usb,
                usb_devices(snapshot()),
                (),
            ),
            (
                "Bluetooth",
                self.observations.bluetooth,
                BluetoothSnapshot(True, ()),
                BluetoothSnapshot(False, ()),
            ),
            (
                "Wi-Fi",
                self.observations.wifi,
                (WiFiInterface("en7", True, True, "Fixture"),),
                (WiFiInterface("en7", False, False, None),),
            ),
            (
                "Power",
                self.observations.power,
                PowerSnapshot("AC Power", 80, "charging"),
                PowerSnapshot("Battery Power", 79, "discharging"),
            ),
        )
        for sensor, monitor, initial, changed in sources:
            assert monitor is not None
            with self.subTest(sensor=sensor):
                monitor.updated.emit(initial)
                if self.model.alarm:
                    self.model.defuse()
                self.model.set_sensor(sensor, False)
                self.model.set_sensor(sensor, True)
                before = tuple(self.model.events)
                monitor.updated.emit(changed)
                self.assertEqual(tuple(self.model.events), before)
                self.assertFalse(self.model.alarm)
                monitor.updated.emit(initial)
                self.assertTrue(self.model.alarm)
                self.model.defuse()

    def test_failures_preserve_inventory_and_recover_independently(
        self,
    ) -> None:
        """
        Report failures without adopting empty inventory snapshots.

        :return: None.
        :rtype: None
        """

        self.observations.start()
        usb = self.observations.usb
        bluetooth = self.observations.bluetooth
        wifi = self.observations.wifi
        power = self.observations.power
        assert usb is not None and bluetooth is not None
        assert wifi is not None and power is not None
        usb.updated.emit(usb_devices(snapshot()))
        self.model.defuse()
        bluetooth.updated.emit(BluetoothSnapshot(True, ()))
        devices = dict(self.model.devices)
        events = tuple(self.model.events)
        for monitor in (usb, bluetooth, wifi, power):
            monitor.failed.emit("fixture failure")
        self.assertEqual(self.model.devices, devices)
        self.assertEqual(tuple(self.model.events), events)
        self.assertFalse(self.model.alarm)
        self.assertEqual(self.model.status, "Monitoring incomplete")
        self.assertEqual(self.problems.at(5), ["Power", "fixture failure"])
        usb.updated.emit(usb_devices(snapshot()))
        self.assertEqual(self.problems.at(6), ["USB", ""])
        self.assertEqual(
            self.model.observation_messages["Bluetooth"],
            "Bluetooth observation unavailable",
        )
        self.assertIn(
            "fixture failure", self.model.observation_messages["Wi-Fi"]
        )
        bluetooth.updated.emit(BluetoothSnapshot(True, ()))
        self.assertEqual(self.problems.at(7), ["Bluetooth", ""])
        self.assertNotIn(
            "unavailable", self.model.observation_messages["Bluetooth"]
        )

    def test_resume_restarts_sources_before_reconciling_inventory(
        self,
    ) -> None:
        """
        Reject paused in-flight scans and obtain new results.

        :return: None.
        :rtype: None
        """

        self.observations.start()
        usb = self.observations.usb
        assert usb is not None
        self.model.set_armed(False)
        usb.updated.emit(usb_devices(snapshot()))
        self.assertFalse(self.model.alarm)
        self.acquire.reset_mock()
        self.model.set_armed(True)
        self.assertEqual(self.acquire.call_count, 4)
        self.assertNotIn("USB", self.model.observation_baselines)
        self.assertEqual(self.model.status, "Loading sensor data")
        usb.updated.emit(usb_devices(snapshot()))
        self.assertTrue(self.model.alarm)

    def test_initial_loading_is_not_a_failure_or_success(self) -> None:
        """
        Wait for all enabled sources, surfacing real errors immediately.

        :return: None.
        :rtype: None
        """

        self.observations.start()
        self.assertEqual(self.model.status, "Loading sensor data")
        for sensor in self.model.sensors:
            self.assertEqual(self.model.observation_state(sensor), "waiting")
        usb = self.observations.usb
        bluetooth = self.observations.bluetooth
        wifi = self.observations.wifi
        power = self.observations.power
        assert usb is not None and bluetooth is not None
        assert wifi is not None and power is not None
        usb.updated.emit(())
        bluetooth.updated.emit(BluetoothSnapshot(False, ()))
        wifi.updated.emit((WiFiInterface("en7", False, False, None),))
        self.assertEqual(self.model.status, "Loading sensor data")
        power.failed.emit("fixture timeout")
        self.assertEqual(self.model.observation_state("Power"), "unavailable")
        self.assertEqual(self.model.status, "Monitoring incomplete")
        power.updated.emit(PowerSnapshot("AC Power", None, None))
        self.assertEqual(self.model.status, "Protection active")
        self.assertFalse(self.model.alarm)
        for sensor in self.model.sensors:
            self.assertEqual(self.model.observation_state(sensor), "ready")
        self.model.set_sensor("Power", False)
        self.assertEqual(self.model.observation_state("Power"), "excluded")

    def test_failed_first_scan_does_not_consume_startup_check(self) -> None:
        """
        An acquisition error cannot establish a trusted empty baseline.

        :return: None.
        :rtype: None
        """

        self.observations.start()
        usb = self.observations.usb
        assert usb is not None
        usb.failed.emit("fixture failure")
        self.assertFalse(self.model.alarm)
        self.assertEqual(self.model.status, "Monitoring incomplete")
        self.assertNotIn("USB", self.model.observation_baselines)
        usb.updated.emit(usb_devices(snapshot()))
        self.assertTrue(self.model.alarm)
        self.assertNotIn("USB", self.model.observation_failures)

    def test_shutdown_rejects_late_callbacks_and_restart(self) -> None:
        """
        Do not restart acquisition after its owner begins shutdown.

        :return: None.
        :rtype: None
        """

        self.observations.start()
        usb = self.observations.usb
        bluetooth = self.observations.bluetooth
        assert usb is not None and bluetooth is not None
        self.observations.stop()
        self.observations.stop()
        self.acquire.reset_mock()
        messages = dict(self.model.observation_messages)
        usb.updated.emit(usb_devices(snapshot()))
        bluetooth.failed.emit("late failure")
        self.observations.start()
        self.model.set_sensor("USB", False)
        self.model.set_sensor("USB", True)
        self.acquire.assert_not_called()
        self.assertEqual(self.model.devices, {})
        self.assertEqual(self.model.observation_messages, messages)
        self.assertEqual(self.problems.count(), 0)
        self.assertFalse(usb.poll.isActive())

    def test_shutdown_failure_still_retires_other_sources(self) -> None:
        """
        Surface cleanup failures without abandoning remaining monitors.

        :return: None.
        :rtype: None
        """

        usb = self.observations.usb
        bluetooth = self.observations.bluetooth
        wifi = self.observations.wifi
        power = self.observations.power
        assert usb is not None and bluetooth is not None
        assert wifi is not None and power is not None
        with (
            patch.object(usb, "stop", side_effect=RuntimeError("fixture")),
            patch.object(bluetooth, "stop") as stop_bluetooth,
            patch.object(wifi, "stop") as stop_wifi,
            patch.object(power, "stop") as stop_power,
            self.assertLogs("core.protection.observation", "CRITICAL") as logs,
            self.assertRaises(ExceptionGroup),
        ):
            self.observations.stop()
        stop_bluetooth.assert_called_once()
        stop_wifi.assert_called_once()
        stop_power.assert_called_once()
        self.assertNotIn("fixture", str(logs.output))
