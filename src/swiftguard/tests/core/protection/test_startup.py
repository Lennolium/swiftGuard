#!/usr/bin/env python3

"""
protection/test_startup.py: Verify setup and startup reconciliation.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QMessageBox

from core.protection.model import Device, DeviceIdentity, ProtectionModel
from core.protection.monitor import (
    BluetoothSnapshot,
    PowerSnapshot,
    WiFiInterface,
    usb_devices,
)
from core.storage.preferences import (
    Preferences,
    decode_preferences,
    encode_preferences,
)
from core.storage.settings import ConfigurationStore, SettingsTransferError
from tests.core.protection.test_monitor import snapshot
from tests.core.storage.test_settings import MemoryPasswords


class StartupTests(unittest.TestCase):
    """
    Exercise state transitions with private storage and fake sensors.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt without starting hardware or platform services.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Allocate private ciphertext and an in-memory password backend.

        :return: None.
        :rtype: None
        """

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "settings.enc"
        self.passwords = MemoryPasswords()
        self.store = ConfigurationStore(self.path, self.passwords)

    def model(
        self,
        *,
        persisted: bool = False,
    ) -> ProtectionModel:
        """
        Construct a non-executing model and register cleanup.

        :param persisted: Use the private authenticated settings store.
        :type persisted: bool
        :return: Model without hardware or response transports.
        :rtype: ProtectionModel
        """

        model = ProtectionModel(
            unified_reactions=True,
            configuration_store=self.store if persisted else None,
        )
        if not persisted:
            model.sensors.update(dict.fromkeys(model.sensors, True))
        model.require_auth = False
        model.save_rule(email=False, grace_seconds=15)
        self.addCleanup(model.close)
        return model

    def observe(
        self,
        model: ProtectionModel,
        sensor: str,
        *,
        connected: bool = True,
    ) -> tuple[Device, ...]:
        """
        Supply a synthetic connected or disconnected sensor snapshot.

        :param model: Target protection model.
        :type model: ProtectionModel
        :param sensor: Identity-based sensor to exercise.
        :type sensor: str
        :param connected: Whether the synthetic identity is connected.
        :type connected: bool
        :return: Current connected or remembered devices.
        :rtype: tuple[Device, ...]
        """

        if sensor not in model.observed_sensors:
            model.enable_observation(sensor)
        if sensor == "USB":
            devices = usb_devices(snapshot()) if connected else ()
            model.apply_usb_snapshot(devices)
        elif sensor == "Bluetooth":
            device = Device(
                "Fixture headphones",
                "Bluetooth",
                "Fixture",
                connected,
                DeviceIdentity(
                    "Bluetooth",
                    (
                        ("name", "Fixture headphones"),
                        ("address", "aa:bb:cc:dd:ee:ff"),
                        ("vendor_id", ""),
                        ("product_id", ""),
                        ("serial_num", ""),
                        ("type", ""),
                    ),
                ),
            )
            devices = (device,)
            model.apply_bluetooth_snapshot(BluetoothSnapshot(True, devices))
        else:
            model.apply_wifi_snapshot(
                (
                    WiFiInterface(
                        "en7",
                        True,
                        connected,
                        "Fixture WLAN" if connected else None,
                    ),
                )
            )
            devices = tuple(
                device
                for device in model.devices.values()
                if device.sensor == sensor
            )
        return devices

    def test_unknown_startup_identity_alarms_once(self) -> None:
        """
        Reject unknown initial inventories without repeated incidents.

        :return: None.
        :rtype: None
        """

        for sensor in ("USB", "Bluetooth", "Wi-Fi"):
            with self.subTest(sensor=sensor):
                model = self.model()
                self.observe(model, sensor)
                self.assertTrue(model.alarm)
                incident = model.incidents.current
                count = len(model.events)
                self.observe(model, sensor)
                self.assertIs(model.incidents.current, incident)
                self.assertEqual(len(model.events), count)
                model.close()

    def test_only_saved_approvals_allow_connected_startup(self) -> None:
        """
        Reuse saved identities, not yesterday's connected inventory.

        :return: None.
        :rtype: None
        """

        for sensor in ("USB", "Bluetooth", "Wi-Fi"):
            with self.subTest(sensor=sensor):
                preview = self.model()
                devices = self.observe(preview, sensor)
                self.store.update(
                    preferences=replace(
                        Preferences(),
                        require_auth=False,
                        sensors=dict.fromkeys(Preferences().sensors, True),
                        approvals=(replace(devices[0], connected=False),),
                    )
                )
                restarted = self.model(persisted=True)
                self.observe(restarted, sensor)
                self.assertFalse(restarted.alarm)
                self.assertFalse(restarted.setup_required)
                preview.close()
                restarted.close()

    def test_resume_rechecks_unchanged_unapproved_identity(self) -> None:
        """
        Never turn paused inventory into an implicit approval.

        :return: None.
        :rtype: None
        """

        for sensor in ("USB", "Bluetooth", "Wi-Fi"):
            with self.subTest(sensor=sensor):
                model = self.model()
                model.set_armed(False)
                self.observe(model, sensor)
                self.assertFalse(model.alarm)
                model.set_armed(True)
                self.assertTrue(model.observation_pending)
                self.observe(model, sensor)
                self.assertTrue(model.alarm)
                model.close()

    def test_reenabled_sensor_rechecks_present_unknown_identity(self) -> None:
        """
        Reconcile the first result after a sensor is enabled again.

        :return: None.
        :rtype: None
        """

        for sensor in ("USB", "Bluetooth", "Wi-Fi"):
            with self.subTest(sensor=sensor):
                model = self.model()
                model.set_sensor(sensor, False)
                self.observe(model, sensor)
                self.assertFalse(model.alarm)
                model.set_sensor(sensor, True)
                self.observe(model, sensor)
                self.assertTrue(model.alarm)
                model.close()

    def test_disconnected_and_remembered_identities_are_quiet(self) -> None:
        """
        Ignore absent USB, paired Bluetooth and disconnected Wi-Fi.

        :return: None.
        :rtype: None
        """

        for sensor in ("USB", "Bluetooth", "Wi-Fi"):
            with self.subTest(sensor=sensor):
                model = self.model()
                before = tuple(model.events)
                self.observe(model, sensor, connected=False)
                self.assertFalse(model.alarm)
                self.assertEqual(tuple(model.events), before)
                model.close()

    def test_hidden_connected_wifi_cannot_be_implicitly_trusted(self) -> None:
        """
        An unavailable network identity is not a matching approval.

        :return: None.
        :rtype: None
        """

        model = self.model()
        model.enable_observation("Wi-Fi")
        model.apply_wifi_snapshot((WiFiInterface("en7", True, True, None),))
        self.assertTrue(model.alarm)
        self.assertEqual(model.devices, {})

    def test_power_startup_is_quiet_but_later_transition_alarms(self) -> None:
        """
        Keep power independent of identity-based startup reconciliation.

        :return: None.
        :rtype: None
        """

        for source, state in (
            ("AC Power", "charging"),
            ("Battery Power", "discharging"),
        ):
            with self.subTest(source=source):
                model = self.model()
                model.enable_observation("Power")
                model.apply_power_snapshot(PowerSnapshot(source, 80, state))
                self.assertFalse(model.alarm)
                model.apply_power_snapshot(PowerSnapshot(source, 79, state))
                self.assertFalse(model.alarm)
                other = (
                    PowerSnapshot("Battery Power", 79, "discharging")
                    if source == "AC Power"
                    else PowerSnapshot("AC Power", 79, "charging")
                )
                model.apply_power_snapshot(other)
                self.assertTrue(model.alarm)
                model.close()

    def test_setup_survives_edits_and_restarts_until_explicit_completion(
        self,
    ) -> None:
        """
        Persist setup separately from ordinary settings and approvals.

        :return: None.
        :rtype: None
        """

        model = self.model(persisted=True)
        self.assertFalse(model.armed)
        self.assertTrue(model.setup_required)
        devices = self.observe(model, "USB")
        self.assertFalse(model.alarm)
        model.set_trusted(devices[0].name, True)
        model.set_armed(True)
        self.assertFalse(model.armed)
        with patch.object(model.authentication, "request") as authenticate:
            model.request_hotkey_toggle()
            authenticate.assert_not_called()
        self.assertFalse(model.armed)
        self.store = ConfigurationStore(self.path, self.passwords)
        restarted = self.model(persisted=True)
        self.assertTrue(restarted.setup_required)
        self.assertFalse(restarted.armed)
        restarted.complete_setup()
        self.assertTrue(restarted.armed)
        self.assertFalse(restarted.setup_required)
        self.assertTrue(self.store.preferences.setup_completed)
        self.store = ConfigurationStore(self.path, self.passwords)
        next_start = self.model(persisted=True)
        self.assertTrue(next_start.armed)
        self.observe(next_start, "USB")
        self.assertFalse(next_start.alarm)
        next_start.set_armed(False)
        self.store = ConfigurationStore(self.path, self.passwords)
        paused_start = self.model(persisted=True)
        self.assertFalse(paused_start.armed)
        self.assertFalse(paused_start.setup_required)

    def test_failed_setup_commit_never_arms(self) -> None:
        """
        Saving consent must succeed before activation is published.

        :return: None.
        :rtype: None
        """

        model = self.model(persisted=True)
        with patch.object(self.store, "write", side_effect=OSError("fixture")):
            model.complete_setup()
        self.assertFalse(model.armed)
        self.assertTrue(model.setup_required)
        self.assertTrue(model.configuration_error)

    def test_existing_schema_preserves_armed_state_without_setup_flag(
        self,
    ) -> None:
        """
        Migrate existing settings without pausing protection.

        :return: None.
        :rtype: None
        """

        for armed in (False, True):
            section = encode_preferences(replace(Preferences(), armed=armed))
            del section["setup_completed"]
            restored = decode_preferences({"Redesign": section})
            self.assertTrue(restored.setup_completed)
            self.assertEqual(restored.armed, armed)
        section["setup_completed"] = False
        with self.assertRaises(ValueError):
            decode_preferences({"Redesign": section})

    def test_missing_configuration_with_keys_is_not_a_new_install(
        self,
    ) -> None:
        """
        Reject removal of existing settings rather than resetting setup.

        :return: None.
        :rtype: None
        """

        self.store.update(preferences=Preferences())
        self.path.unlink()
        with self.assertRaises(SettingsTransferError):
            ConfigurationStore(self.path, self.passwords)

    def test_setup_ui_requires_confirmation_and_is_localized(self) -> None:
        """
        Keep cancel inert and persist only the explicit finish action.

        :return: None.
        :rtype: None
        """

        from presentation.window import SwiftGuardWindow

        window = SwiftGuardWindow(
            configuration_store=self.store,
            monitoring=False,
        )
        try:
            window.languages.set_language("en")
            self.assertIn("Setup required", window.status.text())
            self.assertEqual(window.pause.text(), "Finish setup and enable")
            self.assertTrue(window.note.wordWrap())
            window.languages.set_language("de")
            self.assertEqual(window.status.text(), "Einrichtung erforderlich")
            self.assertIn("Schutz nicht aktiv", window.note.text())
            self.assertIn("Einrichtung abschließen", window.pause.text())
            window.show()
            self.app.processEvents()
            self.assertLessEqual(
                window.status.fontMetrics().horizontalAdvance(
                    window.status.text()
                ),
                window.status.width(),
            )
            window.languages.set_language("en")
            with patch.object(window, "setup_tray"):
                window.tray_ready = True
                window.start()
                self.assertTrue(window.isVisible())
            window.toggle_protection()
            dialog = window.findChild(QMessageBox)
            assert dialog is not None
            dialog.done(QMessageBox.StandardButton.No)
            self.assertFalse(window.model.armed)
            window.toggle_protection()
            dialog = window._setup_dialog
            assert dialog is not None
            dialog.done(QMessageBox.StandardButton.Yes)
            self.assertTrue(window.model.armed)
            self.assertTrue(self.store.preferences.setup_completed)
            self.assertEqual(self.store.preferences.approvals, ())
        finally:
            window.shutdown_resources()
            window.deleteLater()

    def test_completed_setup_does_not_whitelist_devices_on_next_launch(
        self,
    ) -> None:
        """
        Repeated launches never learn approvals implicitly.

        :return: None.
        :rtype: None
        """

        self.store.update(armed=True, setup_completed=True)
        for _ in range(3):
            self.store = ConfigurationStore(self.path, self.passwords)
            model = self.model(persisted=True)
            self.observe(model, "USB")
            self.assertTrue(model.alarm)
            self.assertEqual(self.store.preferences.approvals, ())
            model.close()
