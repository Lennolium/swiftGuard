#!/usr/bin/env python3

"""
protection/test_monitor.py: Verify USB parsing and read-only
observation.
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
import plistlib
import unittest
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtCore import QByteArray, QProcess
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.protection.model import Device, ProtectionModel
from core.protection.monitor import (
    BluetoothMonitor,
    PowerMonitor,
    PowerSnapshot,
    USBMonitor,
    WiFiMonitor,
    bluetooth_devices,
    power_state,
    usb_devices,
    wifi_interfaces,
)
from ui import SwiftGuardWindow


def snapshot(*, serial: str = "serial-1") -> bytes:
    """
    Build a profiler fixture with a hub and external USB device.

    :param serial: Serial distinguishing devices with identical labels.
    :type serial: str
    :return: XML snapshot matching the legacy profiler structure.
    :rtype: bytes
    """

    return plistlib.dumps(
        [
            {
                "_dataType": "SPUSBDataType",
                "_items": [
                    {
                        "_name": "USB Bus",
                        "_items": [
                            {
                                "_name": "Drive",
                                "vendor_id": "0x1234 (Vendor)",
                                "product_id": "0x5678",
                                "serial_num": serial,
                                "location_id": "0x00100000 / 1",
                                "manufacturer": "Vendor",
                            },
                            {
                                "_name": "Built-in",
                                "Built-in_Device": "Yes",
                                "vendor_id": "0x1234",
                                "product_id": "0x0001",
                            },
                        ],
                    }
                ],
            }
        ]
    )


class USBMonitorTests(unittest.TestCase):
    """
    Verify observation without executing real profiler commands.
    """

    app: ClassVar[QApplication]

    def setUp(self) -> None:
        """
        Prevent native USB subscriptions during isolated fixtures.

        :return: None.
        :rtype: None
        """

        native = patch(
            "core.platform.usb_notifications.USBNotifications.start"
        )
        native.start()
        self.addCleanup(native.stop)
        event_native = patch(
            "core.protection.sensor_events.SensorEvents.start"
        )
        event_native.start()
        self.addCleanup(event_native.stop)

    def test_usb_interval_does_not_change_other_sensor_intervals(self) -> None:
        """
        Keep the shorter USB polling interval specific to USB.

        :return: None.
        :rtype: None
        """

        for monitor_type, interval in (
            (USBMonitor, 2000),
            (BluetoothMonitor, 5000),
            (WiFiMonitor, 10000),
            (PowerMonitor, 5000),
        ):
            with self.subTest(sensor=monitor_type.__name__):
                monitor = monitor_type()
                try:
                    self.assertEqual(monitor.poll.interval(), interval)
                    self.assertFalse(monitor.poll.isActive())
                finally:
                    monitor.deleteLater()

    def test_default_and_developer_sensor_tiles_control_polling(self) -> None:
        """
        Start only USB by default and control monitoring through the UI.

        :return: None.
        :rtype: None
        """

        for developer_mode in (False, True):
            with (
                self.subTest(developer_mode=developer_mode),
                patch("core.protection.monitor.ProfilerMonitor.acquire"),
                patch("core.protection.monitor.WiFiMonitor.acquire"),
                patch("core.platform.location.LocationPermission.request"),
                patch("core.platform.location.LocationPermission.status"),
            ):
                window = SwiftGuardWindow(developer_mode=developer_mode)
                try:
                    self.assertEqual(window.model.ready_count, 1)
                    self.assertEqual(window.model.events, [])
                    self.assertEqual(window.model.devices, {})
                    for monitor, enabled in (
                        (window.session.observations.usb, True),
                        (window.session.observations.bluetooth, False),
                        (window.session.observations.wifi, False),
                        (window.session.observations.power, False),
                    ):
                        assert monitor is not None
                        self.assertEqual(monitor.running, enabled)
                        self.assertEqual(monitor.poll.isActive(), enabled)
                    monitor = window.session.observations.usb
                    assert monitor is not None
                    monitor.updated.emit(usb_devices(snapshot()))
                    window.sensor_controls["USB"].click()
                    self.assertFalse(window.model.sensors["USB"])
                    self.assertFalse(monitor.running)
                    self.assertFalse(monitor.poll.isActive())
                    retained = dict(window.model.devices)
                    events = list(window.model.events)
                    monitor.updated.emit(())
                    self.assertEqual(window.model.devices, retained)
                    self.assertEqual(window.model.events, events)
                    window.sensor_controls["USB"].click()
                    self.assertTrue(monitor.running)
                    self.assertNotIn("USB", window.model.observation_baselines)
                    events = list(window.model.events)
                    monitor.updated.emit(())
                    self.assertEqual(window.model.events, events)
                    self.assertEqual(
                        window.model.simulation_enabled, developer_mode
                    )
                finally:
                    window.close()
                    window.deleteLater()

    def test_wifi_nonstandard_interface_hidden_identity_and_off(self) -> None:
        """
        Use actual interfaces and expose hidden SSIDs explicitly.

        :return: None.
        :rtype: None
        """

        report = [
            {
                "_dataType": "SPAirPortDataType",
                "_items": [
                    {
                        "spairport_airport_interfaces": [
                            {
                                "_name": "en7",
                                "spairport_status_information": (
                                    "spairport_status_connected"
                                ),
                                "spairport_current_network_information": {
                                    "_name": "<redacted>"
                                },
                            },
                            {"_name": "awdl0"},
                        ],
                    }
                ],
            }
        ]
        hidden = wifi_interfaces(plistlib.dumps(report))
        self.assertEqual(len(hidden), 1)
        self.assertEqual(hidden[0].name, "en7")
        self.assertTrue(hidden[0].connected)
        self.assertIsNone(hidden[0].ssid)
        interface = report[0]["_items"][0]["spairport_airport_interfaces"][0]
        interface["spairport_status_information"] = "spairport_status_off"
        off = wifi_interfaces(plistlib.dumps(report))
        self.assertFalse(off[0].enabled)
        model = ProtectionModel()
        try:
            model.sensors["Wi-Fi"] = True
            model.enable_observation("Wi-Fi")
            model.apply_wifi_snapshot(hidden)
            self.assertEqual(model.devices, {})
            self.assertEqual(len(model.events), 1)
            self.assertEqual(model.events[0].result, "No matching rule")
            model.apply_wifi_snapshot(off)
            self.assertEqual(len(model.events), 2)
            self.assertEqual(model.events[0].sensor, "Wi-Fi")
            self.assertFalse(model.alarm)
        finally:
            model.close()
        interface["spairport_status_information"] = "unknown"
        with self.assertRaises(ValueError):
            wifi_interfaces(plistlib.dumps(report))

    def test_wifi_inventory_order_and_duplicate_validation(self) -> None:
        """
        Ignore virtual interfaces and reject duplicate physical names.

        :return: None.
        :rtype: None
        """

        interfaces = [
            {
                "_name": "en9",
                "spairport_status_information": "spairport_status_on",
            },
            {"_name": "awdl0"},
            {
                "_name": "en1",
                "spairport_status_information": "spairport_status_off",
            },
        ]
        report = [
            {
                "_dataType": "SPAirPortDataType",
                "_items": [{"spairport_airport_interfaces": interfaces}],
            }
        ]
        self.assertEqual(
            [item.name for item in wifi_interfaces(plistlib.dumps(report))],
            ["en1", "en9"],
        )
        interfaces.append(
            {
                "_name": "en9",
                "spairport_status_information": "spairport_status_connected",
            }
        )
        with self.assertRaisesRegex(ValueError, "Duplicate WLAN interface"):
            wifi_interfaces(plistlib.dumps(report))
        interfaces[-1]["spairport_status_information"] = "invalid"
        with self.assertRaisesRegex(
            ValueError, "Unrecognized WLAN radio state"
        ):
            wifi_interfaces(plistlib.dumps(report))

    def test_power_source_charge_and_batteryless_states(self) -> None:
        """
        Record source transitions, not every charge percentage point.

        :return: None.
        :rtype: None
        """

        ac = power_state(
            b"Now drawing from 'AC Power'\n"
            b" -InternalBattery-0 (id=1)\t80%; charging; 0:20 remaining\n"
        )
        battery = power_state(
            b"Now drawing from 'Battery Power'\n"
            b" -InternalBattery-0 (id=1)\t79%; discharging; 3:20 remaining\n"
        )
        desktop = power_state(b"Now drawing from 'AC Power'\n")
        self.assertIsNone(desktop.percent)
        model = ProtectionModel()
        try:
            model.enable_observation("Power")
            model.apply_power_snapshot(ac)
            self.assertEqual(model.events, [])
            model.apply_power_snapshot(
                power_state(
                    b"Now drawing from 'AC Power'\n"
                    b" -InternalBattery-0 (id=1)\t81%; charging; "
                    b"0:19 remaining\n"
                )
            )
            self.assertEqual(model.events, [])
            model.apply_power_snapshot(battery)
            self.assertEqual(len(model.events), 1)
            self.assertEqual(model.events[0].sensor, "Power")
            self.assertFalse(model.timer.isActive())
        finally:
            model.close()
        for invalid in (
            b"",
            b"Now drawing from 'Unknown'\n",
            b"Now drawing from 'Battery Power'\n",
            b"Now drawing from 'AC Power'\nBattery 101%; charging;\n",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                power_state(invalid)

    def test_power_charging_completion_and_pauses_never_trigger(self) -> None:
        """
        Refresh charging status without incidents or history entries.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(unified_reactions=True)
        try:
            model.enable_observation("Power")
            model.apply_power_snapshot(
                PowerSnapshot("AC Power", 99, "charging")
            )
            for source, percent, state in (
                ("AC Power", 100, "charged"),
                ("AC Power", 100, "not charging"),
                ("AC Power", 99, "finishing charge"),
                ("AC Power", 99, "AC attached"),
                ("AC Power", 98, "discharging"),
                ("AC Power", 98, "charging"),
                ("AC Power", None, None),
                ("UPS Power", 98, "charged"),
                ("AC Power", 98, "not charging"),
            ):
                reading = PowerSnapshot(source, percent, state)
                with self.subTest(reading=reading):
                    model.apply_power_snapshot(reading)
                    self.assertEqual(model.power_state, reading)
                    self.assertEqual(model.events, [])
                    self.assertFalse(model.alarm)
                    self.assertFalse(model.timer.isActive())
        finally:
            model.close()

    def test_power_connection_directions_trigger_with_matching_titles(
        self,
    ) -> None:
        """
        Alarm on battery/external transitions, never first readings.

        :return: None.
        :rtype: None
        """

        battery = PowerSnapshot("Battery Power", 80, "discharging")
        for source in ("AC Power", "UPS Power"):
            external = PowerSnapshot(source, 80, "not charging")
            for before, after, title in (
                (external, battery, "Charger unplugged"),
                (battery, external, "Charger plugged in"),
            ):
                with self.subTest(source=source, title=title):
                    model = ProtectionModel(unified_reactions=True)
                    try:
                        model.set_sensor("Power", True)
                        model.save_rule(grace_seconds=30, email=False)
                        model.enable_observation("Power")
                        previous_events = list(model.events)
                        model.apply_power_snapshot(before)
                        self.assertEqual(model.events, previous_events)
                        self.assertFalse(model.alarm)
                        model.apply_power_snapshot(after)
                        self.assertTrue(model.alarm)
                        incident = model.incidents.current
                        assert incident is not None
                        self.assertEqual(incident.event.title, title)
                        self.assertEqual(incident.rule.trigger, title)
                        count = len(model.events)
                        model.apply_power_snapshot(after)
                        self.assertEqual(len(model.events), count)
                        self.assertIs(model.incidents.current, incident)
                    finally:
                        model.close()

    def test_power_alarm_notice_names_connection_direction(self) -> None:
        """
        Show the localized connection event, not a generic warning.

        :return: None.
        :rtype: None
        """

        with (
            patch("core.protection.monitor.ProfilerMonitor.start"),
            patch("core.protection.monitor.WiFiMonitor.start"),
        ):
            window = SwiftGuardWindow()
        try:
            with patch("core.protection.monitor.ProfilerMonitor.start"):
                window.model.set_sensor("Power", True)
            window.model.enable_observation("Power")
            window.model.save_rule(grace_seconds=30, email=False)
            for language, connected, disconnected in (
                ("en", "Charger plugged in", "Charger unplugged"),
                ("de", "Netzteil angeschlossen", "Netzteil getrennt"),
            ):
                window.languages.set_language(language)
                window.model.apply_power_snapshot(
                    PowerSnapshot("AC Power", 100, "charged")
                )
                window.model.apply_power_snapshot(
                    PowerSnapshot("Battery Power", 100, "discharging")
                )
                self.assertEqual(window.alarm_message.text(), disconnected)
                window.model.defuse()
                window.model.apply_power_snapshot(
                    PowerSnapshot("AC Power", 100, "not charging")
                )
                self.assertEqual(window.alarm_message.text(), connected)
                window.model.defuse()
        finally:
            window.close()
            window.deleteLater()

    def test_all_sensor_ui_header_and_independent_failures(self) -> None:
        """
        Keep the protection header and show errors on devices.

        :return: None.
        :rtype: None
        """

        with (
            patch("core.protection.monitor.ProfilerMonitor.start"),
            patch("core.protection.monitor.WiFiMonitor.start"),
        ):
            window = SwiftGuardWindow()
        try:
            window.languages.set_language("en")
            with (
                patch("core.protection.monitor.ProfilerMonitor.start"),
                patch("core.protection.monitor.WiFiMonitor.start"),
            ):
                for sensor in ("Bluetooth", "Wi-Fi", "Power"):
                    window.model.set_sensor(sensor, True)
            self.assertEqual(window.model.ready_count, 4)
            self.assertEqual(window.model.status, "Loading sensor data")
            wifi = window.session.observations.wifi
            assert wifi is not None
            self.assertIsNotNone(window.session.observations.power)
            wifi.failed.emit("permission unavailable")
            window.model.apply_power_snapshot(
                power_state(b"Now drawing from 'AC Power'\n")
            )
            self.assertIn(
                "permission unavailable", window.observation_status.text()
            )
            self.assertIn(
                "No battery installed", window.observation_status.text()
            )
            self.assertEqual(window.model.status, "Monitoring incomplete")
            window.model.set_armed(False)
            self.assertEqual(window.model.status, "Protection paused")
        finally:
            window.close()
            window.deleteLater()

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse the application shared by the UI and persistence tests.

        :return: None.
        :rtype: None
        """

        instance = QApplication.instance()
        if instance is None:
            instance = QApplication([])
        assert isinstance(instance, QApplication)
        cls.app = instance

    def test_parser_recurses_excludes_internal_and_keeps_identity(
        self,
    ) -> None:
        """
        Extract external inventory and distinguish equal device names.

        :return: None.
        :rtype: None
        """

        first = usb_devices(snapshot())
        second = usb_devices(snapshot(serial="serial-2"))
        self.assertEqual(len(first), 1)
        self.assertTrue(first[0].connected)
        self.assertEqual(first[0].sensor, "USB")
        self.assertNotEqual(first[0].name, second[0].name)
        self.assertEqual(first, usb_devices(snapshot()))

    def test_inventory_types_keep_monitor_import_and_pickle_identity(
        self,
    ) -> None:
        """
        Preserve legacy classes when pure inventory code is extracted.

        :return: None.
        :rtype: None
        """

        from core.protection.bluetooth_inventory import BluetoothSnapshot
        from core.protection.devices import Device, DeviceIdentity
        from core.protection.monitor import (
            BluetoothSnapshot as PublicBluetoothSnapshot,
        )
        from core.protection.monitor import (
            Device as PublicDevice,
        )
        from core.protection.monitor import (
            DeviceIdentity as PublicDeviceIdentity,
        )
        from core.protection.monitor import (
            PowerSnapshot as PublicPowerSnapshot,
        )
        from core.protection.monitor import WiFiInterface
        from core.protection.power_inventory import PowerSnapshot
        from core.protection.wifi_inventory import (
            WiFiInterface as InventoryWiFiInterface,
        )

        self.assertIs(PublicBluetoothSnapshot, BluetoothSnapshot)
        self.assertIs(PublicDevice, Device)
        self.assertIs(PublicDeviceIdentity, DeviceIdentity)
        self.assertIs(PublicPowerSnapshot, PowerSnapshot)
        self.assertIs(WiFiInterface, InventoryWiFiInterface)
        for value_type, value in (
            (BluetoothSnapshot, BluetoothSnapshot(True, ())),
            (PowerSnapshot, PowerSnapshot("AC Power", 80, "charging")),
            (WiFiInterface, WiFiInterface("en7", True, True, "Fixture")),
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    value_type.__module__, "core.protection.monitor"
                )
                self.assertEqual(pickle.loads(pickle.dumps(value)), value)

    def test_bluetooth_inventory_and_sensor_isolation(self) -> None:
        """
        Preserve USB state while reconciling paired Bluetooth devices.

        :return: None.
        :rtype: None
        """

        payload = plistlib.dumps(
            [
                {
                    "_dataType": "SPBluetoothDataType",
                    "_items": [
                        {
                            "controller_properties": {
                                "controller_state": "attrib_on"
                            },
                            "device_connected": [
                                {
                                    "Headphones": {
                                        "device_address": "AA:BB:CC:DD:EE:FF"
                                    }
                                }
                            ],
                            "device_not_connected": [
                                {
                                    "Headphones": {
                                        "device_address": "AA:BB:CC:DD:EE:00"
                                    }
                                }
                            ],
                        }
                    ],
                }
            ]
        )
        result = bluetooth_devices(payload)
        self.assertTrue(result.enabled)
        self.assertEqual(len(result.devices), 2)
        self.assertEqual(sum(d.connected for d in result.devices), 1)
        model = ProtectionModel()
        try:
            model.enable_usb_observation()
            model.enable_bluetooth_observation()
            usb = usb_devices(snapshot())
            model.apply_usb_snapshot(usb)
            model.apply_observation("Bluetooth", result.devices)
            self.assertEqual(len(model.events), 2)
            self.assertTrue(model.alarm)
            model.apply_usb_snapshot(())
            self.assertTrue(model.devices[result.devices[0].name].connected)
            self.assertEqual(model.events[-1].sensor, "USB")
            model.apply_observation("Bluetooth", ())
            self.assertEqual(model.events[-1].sensor, "Bluetooth")
            self.assertTrue(model.alarm)
            self.assertEqual(model.active_rule.sensor, "USB")
        finally:
            model.close()

    def test_bluetooth_off_invalid_state_and_redacted_identity(self) -> None:
        """
        Accept off but reject incomplete controller or identity data.

        :return: None.
        :rtype: None
        """

        data = [
            {
                "_dataType": "SPBluetoothDataType",
                "_items": [
                    {
                        "controller_properties": {
                            "controller_state": "attrib_off"
                        }
                    }
                ],
            }
        ]
        result = bluetooth_devices(plistlib.dumps(data))
        self.assertFalse(result.enabled)
        self.assertEqual(result.devices, ())
        data[0]["_items"][0]["controller_properties"]["controller_state"] = (
            "unknown"
        )
        with self.assertRaises(ValueError):
            bluetooth_devices(plistlib.dumps(data))
        data[0]["_items"][0]["controller_properties"]["controller_state"] = (
            "attrib_on"
        )
        data[0]["_items"][0]["device_connected"] = [
            {"Headphones": {"device_address": "<redacted>"}}
        ]
        with self.assertRaises(ValueError):
            bluetooth_devices(plistlib.dumps(data))

    def test_bluetooth_duplicate_and_disabled_connection_validation(
        self,
    ) -> None:
        """
        Reject duplicate identities and off-radio connections.

        :return: None.
        :rtype: None
        """

        details = {"device_address": "AA-BB-CC-DD-EE-FF"}
        controller = {
            "controller_properties": {"controller_state": "attrib_on"},
            "device_connected": [{" Headphones ": details}],
            "device_not_connected": [
                {"Headphones": {"device_address": "aa:bb:cc:dd:ee:ff"}}
            ],
        }
        report = [{"_dataType": "SPBluetoothDataType", "_items": [controller]}]
        with self.assertRaisesRegex(
            ValueError, "Duplicate Bluetooth identity"
        ):
            bluetooth_devices(plistlib.dumps(report))
        controller["device_not_connected"] = []
        controller["controller_properties"]["controller_state"] = "attrib_off"
        with self.assertRaisesRegex(
            ValueError, "Disabled controller reports connection"
        ):
            bluetooth_devices(plistlib.dumps(report))

    def test_bluetooth_ui_recovery_and_adapter_arguments(self) -> None:
        """
        Clear Bluetooth errors independently from successful USB polls.

        :return: None.
        :rtype: None
        """

        with (
            patch("core.protection.monitor.ProfilerMonitor.start"),
            patch("core.protection.monitor.WiFiMonitor.start"),
        ):
            window = SwiftGuardWindow()
        try:
            window.languages.set_language("en")
            with (
                patch("core.protection.monitor.ProfilerMonitor.start"),
                patch("core.protection.monitor.WiFiMonitor.start"),
            ):
                for sensor in ("Bluetooth", "Wi-Fi", "Power"):
                    window.model.set_sensor(sensor, True)
            monitor = window.session.observations.bluetooth
            self.assertIsInstance(monitor, BluetoothMonitor)
            assert monitor is not None
            self.assertEqual(
                monitor.process.arguments()[0], "SPBluetoothDataType"
            )
            monitor.failed.emit("Bluetooth failure")
            usb = window.session.observations.usb
            assert usb is not None
            usb.updated.emit(())
            self.assertIn(
                "Bluetooth observation unavailable",
                window.observation_status.text(),
            )
            self.assertEqual(
                window.bluetooth_observation_note.toolTip(),
                "Bluetooth failure",
            )
            off = monitor.parse_snapshot(
                plistlib.dumps(
                    [
                        {
                            "_dataType": "SPBluetoothDataType",
                            "_items": [
                                {
                                    "controller_properties": {
                                        "controller_state": "attrib_off"
                                    }
                                }
                            ],
                        }
                    ]
                )
            )
            monitor.updated.emit(off)
            self.assertIn(
                "Bluetooth is switched off", window.observation_status.text()
            )
            self.assertEqual(window.model.status, "Loading sensor data")
            self.assertEqual(window.bluetooth_observation_note.toolTip(), "")
            self.assertFalse(window.model.alarm)
        finally:
            window.close()
            window.deleteLater()

    def test_invalid_report_is_not_an_empty_success(self) -> None:
        """
        Reject malformed, unrelated and identity-incomplete snapshots.

        :return: None.
        :rtype: None
        """

        for data in ([], [{}], [{"_dataType": "SPBluetoothDataType"}]):
            with self.subTest(data=data), self.assertRaises(ValueError):
                usb_devices(plistlib.dumps(data))
        data = plistlib.loads(snapshot())
        data[0]["_items"][0]["_items"][0]["location_id"] = 42
        with self.assertRaises(ValueError):
            usb_devices(plistlib.dumps(data))

    def test_external_hub_and_children_are_observed_independently(
        self,
    ) -> None:
        """
        Record child and hub transitions from nested profiler reports.

        :return: None.
        :rtype: None
        """

        hub = {
            "_name": "External Hub",
            "vendor_id": "0x1234",
            "product_id": "0x0001",
            "serial_num": "hub",
            "location_id": "0x00100000 / 1",
        }
        drive = {
            "_name": "Drive",
            "vendor_id": "0x1234",
            "product_id": "0x0002",
            "serial_num": "drive",
            "location_id": "0x00110000 / 2",
        }

        def inventory(nodes: list[dict[str, object]]) -> tuple[Device, ...]:
            """
            Build an inventory from synthetic USB nodes.

            :return: Parsed devices.
            :rtype: tuple[Device, ...]
            """

            return usb_devices(
                plistlib.dumps(
                    [{"_dataType": "SPUSBDataType", "_items": nodes}]
                )
            )

        model = ProtectionModel()
        try:
            model.armed = False
            model.enable_usb_observation()
            hub_only = inventory([hub])
            with_drive = inventory([{**hub, "_items": [drive]}])
            self.assertEqual(len(hub_only), 1)
            self.assertEqual(len(with_drive), 2)
            model.apply_usb_snapshot(hub_only)
            model.apply_usb_snapshot(with_drive)
            self.assertEqual(model.events[-1].title, "Device connected")
            self.assertIn("Drive", model.events[-1].detail)
            model.apply_usb_snapshot(hub_only)
            self.assertEqual(model.events[-1].title, "Device disconnected")
            self.assertIn("Drive", model.events[-1].detail)
            model.apply_usb_snapshot(())
            self.assertEqual(model.events[-1].title, "Device disconnected")
            self.assertIn("External Hub", model.events[-1].detail)
            model.apply_usb_snapshot(with_drive)
            before = len(model.events)
            model.apply_usb_snapshot(())
            disconnected = model.events[before:]
            self.assertEqual(len(disconnected), 2)
            self.assertTrue(
                all(
                    event.title == "Device disconnected"
                    for event in disconnected
                )
            )
            self.assertTrue(
                any("External Hub" in event.detail for event in disconnected)
            )
            self.assertTrue(
                any("Drive" in event.detail for event in disconnected)
            )
        finally:
            model.close()

    def test_usb_profiler_device_number_is_not_an_instance_identity(
        self,
    ) -> None:
        """
        Ignore renumbering while detecting USB identity changes.

        :return: None.
        :rtype: None
        """

        original = usb_devices(snapshot())[0]
        renumbered = usb_devices(
            snapshot().replace(b"0x00100000 / 1", b"0x00100000 / 7")
        )[0]
        without_number = usb_devices(
            snapshot().replace(b"0x00100000 / 1", b"0x00100000")
        )[0]
        moved = usb_devices(
            snapshot().replace(b"0x00100000 / 1", b"0x00200000 / 1")
        )[0]
        other_serial = usb_devices(snapshot(serial="serial-2"))[0]
        self.assertEqual(original.name, renumbered.name)
        self.assertEqual(original.name, without_number.name)
        self.assertNotEqual(original.name, moved.name)
        self.assertNotEqual(original.name, other_serial.name)
        assert renumbered.identity is not None
        self.assertEqual(
            dict(renumbered.identity.attributes)["location"],
            "0x00100000 / 7",
        )

        model = ProtectionModel()
        try:
            model.armed = False
            model.enable_usb_observation()
            model.apply_usb_snapshot((original,))
            before = len(model.events)
            model.apply_usb_snapshot((renumbered,))
            model.apply_usb_snapshot((without_number,))
            self.assertEqual(len(model.events), before)
            model.apply_usb_snapshot((moved,))
            self.assertEqual(
                {event.title for event in model.events[before:]},
                {"Device connected", "Device disconnected"},
            )
        finally:
            model.close()

    def test_usb_duplicate_port_with_different_device_numbers_is_rejected(
        self,
    ) -> None:
        """
        Reject duplicate ports with different profiler numbers.

        :return: None.
        :rtype: None
        """

        report = plistlib.loads(snapshot())
        nodes = report[0]["_items"][0]["_items"]
        nodes.append({**nodes[0], "location_id": "0x00100000 / 2"})
        with self.assertRaisesRegex(ValueError, "Duplicate USB identity"):
            usb_devices(plistlib.dumps(report))

    def test_usb_host_nested_device_and_incomplete_identity(self) -> None:
        """
        Parse host records without inventing instance identities.

        :return: None.
        :rtype: None
        """

        drive = {
            "_name": "External Drive",
            "USBKeyHardwareType": "Removable",
            "USBDeviceKeyVendorID": "0x1234",
            "USBDeviceKeyProductID": "0x5678",
            "USBDeviceKeySerialNumber": "serial-1",
            "USBDeviceKeyVendorName": "Vendor",
            "USBKeyLocationID": "0x00110000",
        }
        hub = {
            "_name": "Hub",
            "USBKeyHardwareType": "Removable",
            "USBDeviceKeyVendorID": "0x4321",
            "USBDeviceKeyProductID": "0x8765",
            "USBDeviceKeySerialNumber": "hub-1",
            "USBKeyLocationID": "0x00100000",
            "_items": [drive],
        }
        bus = {
            "_name": "USB Bus",
            "USBKeyHardwareType": "Built-in",
            "_items": [hub],
        }
        report = [{"_dataType": "SPUSBHostDataType", "_items": [bus]}]
        devices = usb_devices(plistlib.dumps(report))
        self.assertEqual(len(devices), 2)
        self.assertEqual(devices[1].display_name, "Vendor External Drive")
        self.assertEqual(
            dict(devices[1].identity.attributes)["serial_num"], "serial-1"
        )
        model = ProtectionModel()
        try:
            model.armed = False
            model.enable_usb_observation()
            model.apply_usb_snapshot(devices)
            before = len(model.events)
            model.apply_usb_snapshot(())
            self.assertEqual(len(model.events[before:]), 2)
            self.assertTrue(
                all(
                    event.title == "Device disconnected"
                    for event in model.events[before:]
                )
            )
        finally:
            model.close()
        drive["USBDeviceKeyVendorID"] = "0x1234-invalid"
        with self.assertRaises(ValueError):
            usb_devices(plistlib.dumps(report))
        drive["USBDeviceKeyVendorID"] = "0x1234"
        drive["USBDeviceKeySerialNumber"] = "Not Provided"
        del drive["USBKeyLocationID"]
        del hub["USBKeyLocationID"]
        missing = usb_devices(plistlib.dumps(report))
        self.assertEqual(len(missing), 2)
        assert missing[1].identity is not None
        attributes = dict(missing[1].identity.attributes)
        self.assertEqual(attributes["serial_num"], "")
        self.assertEqual(attributes["location"], "")

    def test_usb_host_non_removable_device_is_monitored(self) -> None:
        """
        Monitor non-removable hub children; reject unknown types.

        :return: None.
        :rtype: None
        """

        controller = {
            "_name": "Hub Controller",
            "USBKeyHardwareType": "Non-removable",
            "USBDeviceKeyVendorID": "0x1234",
            "USBDeviceKeyProductID": "0x0003",
            "USBDeviceKeySerialNumber": "Not Provided",
            "USBKeyLocationID": "0x00110000",
        }
        hub = {
            "_name": "Hub",
            "USBKeyHardwareType": "Removable",
            "USBDeviceKeyVendorID": "0x1234",
            "USBDeviceKeyProductID": "0x0001",
            "USBKeyLocationID": "0x00100000",
            "_items": [controller],
        }
        bus = {
            "_name": "USB Bus",
            "USBKeyHardwareType": "Built-in",
            "_items": [hub],
        }
        report = [{"_dataType": "SPUSBHostDataType", "_items": [bus]}]
        devices = usb_devices(plistlib.dumps(report))
        self.assertEqual(
            [device.display_name for device in devices],
            ["Hub", "Hub Controller"],
        )
        assert devices[1].identity is not None
        attributes = dict(devices[1].identity.attributes)
        self.assertEqual(attributes["product_id"], "0003")
        self.assertEqual(attributes["serial_num"], "")
        del controller["USBDeviceKeyProductID"]
        with self.assertRaises(ValueError):
            usb_devices(plistlib.dumps(report))
        controller["USBDeviceKeyProductID"] = "0x0003"
        controller["USBKeyHardwareType"] = "Mystery"
        with self.assertRaisesRegex(ValueError, "'Mystery'"):
            usb_devices(plistlib.dumps(report))

    def test_usb_host_serial_approval_is_not_a_wildcard(self) -> None:
        """
        Match missing serial only to an approved missing serial.

        :return: None.
        :rtype: None
        """

        from core.protection.devices import same_approval
        from core.storage.device_approvals import (
            approval_record,
            approved_device,
        )

        node = {
            "_name": "Drive",
            "USBKeyHardwareType": "Removable",
            "USBDeviceKeyVendorID": "0x1234",
            "USBDeviceKeyProductID": "0x5678",
            "USBDeviceKeySerialNumber": "serial-1",
        }
        report = [{"_dataType": "SPUSBHostDataType", "_items": [node]}]
        original = usb_devices(plistlib.dumps(report))[0]
        restored = approved_device(approval_record(original))
        node["USBDeviceKeySerialNumber"] = "Not Provided"
        absent = usb_devices(plistlib.dumps(report))[0]
        node["USBDeviceKeySerialNumber"] = "serial-2"
        different = usb_devices(plistlib.dumps(report))[0]
        self.assertFalse(same_approval(restored.identity, absent.identity))
        self.assertFalse(same_approval(restored.identity, different.identity))
        self.assertTrue(same_approval(absent.identity, absent.identity))
        self.assertFalse(same_approval(absent.identity, original.identity))
        for replacement in (absent, different):
            with self.subTest(replacement=replacement.name):
                model = ProtectionModel(unified_reactions=True)
                try:
                    model.armed = False
                    model.enable_usb_observation()
                    model.apply_usb_snapshot((original,))
                    model.trusted.add(original.name)
                    model.armed = True
                    self.assertFalse(model.alarm)
                    model.apply_usb_snapshot((replacement,))
                    self.assertTrue(model.alarm)
                finally:
                    model.close()

    def test_usb_host_identical_devices_without_location(self) -> None:
        """
        Retain indistinguishable records without inventing a location.

        :return: None.
        :rtype: None
        """

        node = {
            "_name": "Drive",
            "USBKeyHardwareType": "Removable",
            "USBDeviceKeyVendorID": "0x1234",
            "USBDeviceKeyProductID": "0x5678",
        }
        report = [{"_dataType": "SPUSBHostDataType", "_items": [node, node]}]
        devices = usb_devices(plistlib.dumps(report))
        self.assertEqual(len(devices), 2)
        self.assertNotEqual(devices[0].name, devices[1].name)
        self.assertEqual(devices[0].identity, devices[1].identity)
        self.assertEqual(
            usb_devices(plistlib.dumps([{**report[0], "_items": [node]}]))[0],
            devices[0],
        )
        del node["_name"]
        minimal = usb_devices(
            plistlib.dumps([{**report[0], "_items": [node]}])
        )
        self.assertEqual(minimal[0].display_name, "USB device")
        assert minimal[0].identity is not None
        self.assertEqual(
            dict(minimal[0].identity.attributes)["serial_num"], ""
        )

    def test_initial_unknown_usb_starts_one_countdown(self) -> None:
        """
        Reconcile startup inventory without extending its incident.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel()
        try:
            model.enable_usb_observation()
            devices = usb_devices(snapshot())
            model.apply_usb_snapshot(devices)
            self.assertEqual(len(model.events), 1)
            self.assertTrue(model.alarm)
            identifier = model.incidents.current
            model.apply_usb_snapshot(devices)
            self.assertEqual(len(model.events), 1)
            self.assertIs(model.incidents.current, identifier)
            model.apply_usb_snapshot(())
            self.assertEqual(model.events[-1].title, "Device disconnected")
            self.assertTrue(
                model.events[-1].detail.endswith(" · Not approved")
            )
            self.assertFalse(model.devices[devices[0].name].connected)
            model.apply_usb_snapshot(devices)
            self.assertEqual(model.events[-1].title, "Device connected")
            self.assertTrue(
                model.events[-1].detail.endswith(" · Not approved")
            )
            self.assertTrue(model.alarm)
            self.assertTrue(model.timer.isActive())
            self.assertTrue(model.events[0].alert)
            self.assertEqual(
                model.events[-1].result, "Incident already active"
            )
            model.usb_observation_failed("profiler failed")
            self.assertEqual(
                model.observation_messages["USB"],
                "USB observation unavailable",
            )
            self.assertEqual(model.status, "Incident detected")
            self.assertTrue(model.devices[devices[0].name].connected)
            model.apply_usb_snapshot(devices)
            self.assertEqual(
                model.observation_messages["USB"], "USB observation only"
            )
        finally:
            model.close()

    def test_development_cannot_mix_with_real_inventory(self) -> None:
        """
        Reject real observation in a synthetic fixture model.

        :return: None.
        :rtype: None
        """

        model = ProtectionModel(seed_demo=True)
        try:
            with self.assertRaises(RuntimeError):
                model.enable_usb_observation()
        finally:
            model.close()

    def test_timeout_does_not_publish_inventory_or_overlap_processes(
        self,
    ) -> None:
        """
        Surface timeout once and reject overlapping acquisitions.

        :return: None.
        :rtype: None
        """

        monitor = USBMonitor()
        failed = QSignalSpy(monitor.failed)
        updated = QSignalSpy(monitor.updated)
        monitor.running = True
        with (
            patch.object(
                monitor.process,
                "state",
                return_value=QProcess.ProcessState.Running,
            ),
            patch.object(monitor.process, "start") as start,
            patch.object(monitor.process, "kill") as kill,
            self.assertLogs("core.protection.monitor", level="ERROR"),
        ):
            monitor.acquire()
            start.assert_not_called()
            monitor.timed_out()
            monitor.process_error(QProcess.ProcessError.Crashed)
            self.assertGreaterEqual(kill.call_count, 1)
        self.assertEqual(failed.count(), 1)
        self.assertEqual(updated.count(), 0)
        monitor.stop()

    def test_invalid_xml_is_reported_without_publishing_inventory(
        self,
    ) -> None:
        """
        Report malformed profiler output through the error signal.

        :return: None.
        :rtype: None
        """

        monitor = USBMonitor()
        monitor.running = True
        failed = QSignalSpy(monitor.failed)
        updated = QSignalSpy(monitor.updated)
        with (
            patch.object(
                monitor.process,
                "readAllStandardOutput",
                return_value=QByteArray(b"<?xml version='1.0'?><plist>"),
            ),
            patch.object(
                monitor.process,
                "readAllStandardError",
                return_value=QByteArray(),
            ),
            self.assertLogs("core.protection.monitor", level="ERROR"),
        ):
            monitor.completed(0, QProcess.ExitStatus.NormalExit)
        self.assertEqual(failed.count(), 1)
        self.assertEqual(updated.count(), 0)
        monitor.stop()

    def test_device_rows_follow_live_snapshot_without_rebuilding_page(
        self,
    ) -> None:
        """
        Update connection sections without helper actions.

        :return: None.
        :rtype: None
        """

        with (
            patch("core.protection.monitor.ProfilerMonitor.start"),
            patch("core.protection.monitor.WiFiMonitor.start"),
        ):
            window = SwiftGuardWindow()
        try:
            monitor = window.session.observations.usb
            assert monitor is not None
            devices = usb_devices(snapshot())
            window.model.apply_usb_snapshot(devices)
            self.assertIn(devices[0].name, window.device_rows)
            original = window.device_rows[devices[0].name]
            window.model.apply_usb_snapshot(())
            self.assertIs(window.device_rows[devices[0].name], original)
            self.assertIs(
                original.parentWidget(), window.device_sections[False][0]
            )
            self.assertTrue(window.model.alarm)
            monitor.failed.emit("test error")
            self.assertEqual(
                window.usb_observation_note.toolTip(), "test error"
            )
        finally:
            window.close()
            window.deleteLater()
