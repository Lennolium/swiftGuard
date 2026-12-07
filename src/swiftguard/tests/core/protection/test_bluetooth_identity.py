#!/usr/bin/env python3

"""
protection/test_bluetooth_identity.py: Verify identity reassessment.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import plistlib
import unittest
from dataclasses import replace
from typing import ClassVar

from PySide6.QtWidgets import QApplication

from core.protection.model import Device, DeviceIdentity, ProtectionModel
from core.protection.monitor import bluetooth_devices, usb_devices
from core.storage.preferences import Preferences
from core.storage.settings import ConfigurationStore


def bluetooth_device(**changes: str) -> Device:
    """
    Parse a synthetic device with selected attribute changes.

    :return: Parsed fixture.
    :rtype: Device
    """

    details = {
        "device_address": "aa:bb:cc:dd:ee:ff",
        "device_vendorID": "0x1234",
        "device_productID": "0x5678",
        "device_serialNumber": "original",
        "device_minorType": "Headphones",
    }
    details.update(changes)
    payload = [
        {
            "_dataType": "SPBluetoothDataType",
            "_items": [
                {
                    "controller_properties": {"controller_state": "attrib_on"},
                    "device_connected": [{"Fixture": details}],
                }
            ],
        }
    ]
    return bluetooth_devices(plistlib.dumps(payload)).devices[0]


class BluetoothIdentityTests(unittest.TestCase):
    """
    Verify identity replacements follow approval policy.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Create the shared Qt application.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def model(
        self,
        *,
        approvals: tuple[Device, ...] = (),
        switches: tuple[Device, ...] = (),
        revoked: tuple[Device, ...] = (),
    ) -> ProtectionModel:
        """
        Build a log-only model with in-memory preferences.

        :return: Isolated protection model.
        :rtype: ProtectionModel
        """

        store = ConfigurationStore.__new__(ConfigurationStore)
        store.preferences = Preferences(
            approvals=approvals, dead_man_switches=switches
        )
        store.revoked = revoked
        store.approval_cache = {}
        model = ProtectionModel(unified_reactions=True)
        model.rule = replace(model.rule, action="Log only", grace_seconds=5)
        model.configuration_store = store
        model.enable_bluetooth_observation()
        model.enable_usb_observation()
        model.sensors["Bluetooth"] = True
        self.addCleanup(model.close)
        return model

    def test_same_key_reassesses_each_approval_attribute(self) -> None:
        """
        Detect changed approval attributes, not cosmetic metadata.

        :return: None.
        :rtype: None
        """

        original = bluetooth_device()
        for field, value in (
            ("device_vendorID", "0xabcd"),
            ("device_productID", "0xabcd"),
            ("device_serialNumber", "replacement"),
            ("device_minorType", "Keyboard"),
        ):
            with self.subTest(field=field):
                changed = bluetooth_device(**{field: value})
                self.assertEqual(original.name, changed.name)
                model = self.model(approvals=(original,))
                model.apply_observation("Bluetooth", (original,))
                before = len(model.events)
                model.apply_observation("Bluetooth", (original,))
                model.apply_observation(
                    "Bluetooth", (replace(original, description="display"),)
                )
                self.assertEqual(len(model.events), before)
                self.assertFalse(model.alarm)
                model.apply_observation("Bluetooth", (changed,))
                self.assertNotIn(changed.name, model.trusted)
                self.assertTrue(model.alarm)
                assert model.incidents.current is not None
                self.assertEqual(
                    model.incidents.current.event.title, "Device connected"
                )
                model.defuse()
                before = len(model.events)
                model.apply_observation("Bluetooth", (changed,))
                self.assertEqual(len(model.events), before)

    def test_changed_identity_uses_approvals_and_revocations(self) -> None:
        """
        Apply replacement approvals and revocations.

        :return: None.
        :rtype: None
        """

        original = bluetooth_device()
        changed = bluetooth_device(device_serialNumber="replacement")
        for revoked in ((), (changed,)):
            with self.subTest(revoked=bool(revoked)):
                model = self.model(
                    approvals=(original, changed), revoked=revoked
                )
                model.apply_observation("Bluetooth", (original,))
                model.apply_observation("Bluetooth", (changed,))
                self.assertEqual(changed.name in model.trusted, not revoked)
                self.assertEqual(model.alarm, bool(revoked))
                self.assertEqual(
                    model.events[-1].result,
                    "Defuse countdown running" if revoked else "Allowed",
                )

    def test_missing_identity_is_not_silently_trusted(self) -> None:
        """
        Reject inherited trust when identity disappears.

        :return: None.
        :rtype: None
        """

        original = bluetooth_device()
        unknown = replace(original, identity=None)
        model = self.model(approvals=(original,))
        model.apply_observation("Bluetooth", (original,))
        model.apply_observation("Bluetooth", (unknown,))
        self.assertNotIn(unknown.name, model.trusted)
        self.assertTrue(model.alarm)

    def test_storeless_replacement_does_not_inherit_name_policy(self) -> None:
        """
        Clear stale policy without persistent settings.

        :return: None.
        :rtype: None
        """

        original = bluetooth_device()
        changed = bluetooth_device(device_serialNumber="replacement")
        for switch in (False, True):
            with self.subTest(switch=switch):
                model = ProtectionModel(unified_reactions=True)
                self.addCleanup(model.close)
                model.rule = replace(
                    model.rule, action="Log only", grace_seconds=5
                )
                model.enable_bluetooth_observation()
                model.sensors["Bluetooth"] = True
                model.armed = False
                model.apply_observation("Bluetooth", (original,))
                if switch:
                    model.set_dead_man_switch(original.name, True)
                else:
                    model.set_trusted(original.name, True)
                model.armed = True
                model.apply_observation("Bluetooth", (changed,))
                self.assertNotIn(changed.name, model.trusted)
                self.assertNotIn(changed.name, model.dead_man_switches)
                self.assertTrue(model.alarm)
                assert model.incidents.current is not None
                self.assertEqual(
                    model.incidents.current.event.title,
                    "Dead-man switch disconnected"
                    if switch
                    else "Device connected",
                )

    def test_fresh_baseline_preserves_observed_switch_loss(self) -> None:
        """
        Distinguish known switch replacement from initial inventory.

        :return: None.
        :rtype: None
        """

        original = bluetooth_device()
        changed = bluetooth_device(device_serialNumber="replacement")
        for observed in (False, True):
            with self.subTest(observed=observed):
                model = self.model(switches=(original,), approvals=(changed,))
                if observed:
                    model.apply_observation("Bluetooth", (original,))
                    model.reset_observation("Bluetooth")
                before = len(model.events)
                model.apply_observation("Bluetooth", (changed,))
                self.assertEqual(model.alarm, observed)
                self.assertEqual(len(model.events) > before, observed)
                self.assertIn(changed.name, model.trusted)
                if observed:
                    assert model.incidents.current is not None
                    self.assertEqual(
                        model.incidents.current.event.title,
                        "Dead-man switch disconnected",
                    )

    def test_reassessment_obeys_pause_sensor_and_policy(self) -> None:
        """
        Preserve reaction policy during reassessment.

        :return: None.
        :rtype: None
        """

        original = bluetooth_device()
        changed = bluetooth_device(device_serialNumber="replacement")
        for state in ("paused", "sensor disabled", "any change"):
            with self.subTest(state=state):
                model = self.model(approvals=(original, changed))
                model.apply_observation("Bluetooth", (original,))
                if state == "paused":
                    model.armed = False
                elif state == "sensor disabled":
                    model.sensors["Bluetooth"] = False
                else:
                    model.rule = replace(model.rule, condition="Any change")
                model.apply_observation("Bluetooth", (changed,))
                self.assertEqual(model.alarm, state == "any change")
                if state != "any change":
                    self.assertEqual(
                        model.events[-1].result, "Recorded only · paused"
                    )

    def test_switch_loss_precedes_replacement_approval(self) -> None:
        """
        Report switch loss before approving a replacement.

        :return: None.
        :rtype: None
        """

        original = bluetooth_device()
        changed = bluetooth_device(device_serialNumber="replacement")
        for replacement_policy in ("unapproved", "approved", "switch"):
            with self.subTest(policy=replacement_policy):
                model = self.model(
                    approvals=(changed,)
                    if replacement_policy == "approved"
                    else (),
                    switches=(original, changed)
                    if replacement_policy == "switch"
                    else (original,),
                )
                model.apply_observation("Bluetooth", (original,))
                self.assertFalse(model.alarm)
                model.apply_observation("Bluetooth", (changed,))
                self.assertTrue(model.alarm)
                assert model.incidents.current is not None
                self.assertEqual(
                    model.incidents.current.event.title,
                    "Dead-man switch disconnected",
                )
                self.assertEqual(
                    changed.name in model.trusted,
                    replacement_policy == "approved",
                )
                self.assertEqual(
                    changed.name in model.dead_man_switches,
                    replacement_policy == "switch",
                )

    def test_switch_loss_respects_pause_and_disabled_sensor(self) -> None:
        """
        Preserve paused protection on switch replacement.

        :return: None.
        :rtype: None
        """

        original = bluetooth_device()
        changed = bluetooth_device(device_serialNumber="replacement")
        for state in ("paused", "sensor disabled"):
            with self.subTest(state=state):
                model = self.model(switches=(original,))
                model.apply_observation("Bluetooth", (original,))
                if state == "paused":
                    model.armed = False
                else:
                    model.sensors["Bluetooth"] = False
                model.apply_observation("Bluetooth", (changed,))
                self.assertFalse(model.alarm)
                self.assertEqual(
                    [event.title for event in model.events[-2:]],
                    ["Dead-man switch disconnected", "Device connected"],
                )
                self.assertTrue(
                    all(
                        event.result == "Recorded only · paused"
                        for event in model.events[-2:]
                    )
                )

    def test_usb_serialless_shared_approval_and_cosmetic_changes(self) -> None:
        """
        Preserve USB approvals across ports and cosmetic changes.

        :return: None.
        :rtype: None
        """

        nodes = [
            {
                "_name": "Fixture stick",
                "vendor_id": "0x1234",
                "product_id": "0x5678",
                "location_id": location,
                "manufacturer": "Fixture",
            }
            for location in ("0x01000000 / 1", "0x02000000 / 2")
        ]
        payload = [{"_dataType": "SPUSBDataType", "_items": nodes}]
        first, second = usb_devices(plistlib.dumps(payload))
        model = self.model(approvals=(first,))
        model.apply_usb_snapshot((first,))
        model.apply_usb_snapshot((first, second))
        self.assertEqual(first.display_name, second.display_name)
        self.assertIn(second.name, model.trusted)
        self.assertFalse(model.alarm)
        self.assertEqual(model.events[-1].result, "Allowed")
        assert first.identity is not None
        attributes = dict(first.identity.attributes)
        attributes.update(location="changed", manufacturer="changed")
        cosmetic = replace(
            first, identity=DeviceIdentity("USB", tuple(attributes.items()))
        )
        before = len(model.events)
        model.apply_usb_snapshot((cosmetic, second))
        self.assertEqual(len(model.events), before)
        self.assertFalse(model.alarm)
