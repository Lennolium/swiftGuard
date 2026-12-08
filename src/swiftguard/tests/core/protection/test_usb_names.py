#!/usr/bin/env python3

"""
protection/test_usb_names.py: Verify descriptive names and stable trust.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import hashlib
import json
import plistlib
import unittest
from typing import ClassVar

from PySide6.QtWidgets import QApplication

from core.protection.model import ProtectionModel
from core.protection.monitor import usb_devices
from core.protection.usb_names import APPLE_MODELS, usb_display_name
from core.storage.preferences import (
    approval_record,
    approved_device,
    same_approval,
)
from presentation.i18n import device_label, interface_text


class USBNameTests(unittest.TestCase):
    """
    Resolve display metadata without changing authorization identifiers.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for isolated signals without hardware acquisition.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def test_product_names_and_conservative_fallbacks(self) -> None:
        """
        Resolve revisions only for known families and the Apple vendor.

        :return: None.
        :rtype: None
        """

        for name, manufacturer, vendor, revision, expected in (
            (
                "DataTraveler 3.0",
                "Kingston",
                "0951",
                "",
                "Kingston DataTraveler 3.0",
            ),
            ("Kingston Drive", "Kingston", "0951", "", "Kingston Drive"),
            ("Drive", "", "1234", "", "Drive"),
            ("iPhone", "Apple Inc.", "05ac", "14.02", "iPhone 13 Pro"),
            ("iPhone", "Apple Inc.", "05ac", "14.2", "iPhone 13 Pro"),
            ("iPhone", "Apple Inc.", "05ac", "99.99", "iPhone"),
            ("iPhone", "Apple Inc.", "05ac", "not-a-version", "iPhone"),
            ("iPhone", "Other", "1234", "14.02", "Other iPhone"),
            ("Camera", "Apple Inc.", "05ac", "14.02", "Apple Inc. Camera"),
            ("iPad", "Apple Inc.", "05ac", "16.05", "iPad Pro 13 (M4)"),
            (
                "iPad",
                "Apple Inc.",
                "05ac",
                "8.10",
                "iPad Pro 11 (2nd generation)",
            ),
            (
                "iPod",
                "Apple Inc.",
                "05ac",
                "9.01",
                "iPod touch (7th generation)",
            ),
            ("Watch", "Apple Inc.", "05ac", "7.12", "Apple Watch Ultra 3"),
            ("iPhone", "", "05ac", "18.05", "iPhone 17e"),
        ):
            with self.subTest(name=name, revision=revision):
                self.assertEqual(
                    usb_display_name(name, manufacturer, vendor, revision),
                    expected,
                )

    def test_apple_model_table_matches_original_mapping(self) -> None:
        """
        Preserve every model key, value, and insertion position.

        :return: None
        :rtype: None
        """

        serialized = json.dumps(
            APPLE_MODELS, separators=(",", ":"), ensure_ascii=False
        ).encode()
        self.assertEqual(
            hashlib.sha256(serialized).hexdigest(),
            "45251dc098588e057bcb90d2b91e7bf277366f6d3f9e950927924db4c0bb8246",
        )

    def test_usb_snapshot_history_and_approval_round_trip(self) -> None:
        """
        Keep raw identity and approvals while logging readable names.

        :return: None.
        :rtype: None
        """

        node = {
            "_name": "iPhone",
            "vendor_id": "0x05ac (Apple Inc.)",
            "product_id": "0x12a8",
            "serial_num": "fixture",
            "location_id": "0x02100000 / 1",
            "manufacturer": "Apple Inc.",
            "bcd_device": "14.02",
        }
        payload = [{"_dataType": "SPUSBDataType", "_items": [node]}]
        device = usb_devices(plistlib.dumps(payload))[0]
        self.assertIn("0x02100000", device.name)
        self.assertEqual(device_label(device), "iPhone 13 Pro")
        restored = approved_device(approval_record(device))
        self.assertEqual(restored.display_name, "iPhone 13 Pro")
        node["location_id"] = "0x03100000 / 2"
        moved = usb_devices(plistlib.dumps(payload))[0]
        self.assertNotEqual(device.name, moved.name)
        self.assertTrue(same_approval(restored.identity, moved.identity))
        model = ProtectionModel(unified_reactions=True)
        try:
            model.enable_usb_observation()
            model.apply_usb_snapshot((device,))
            event = next(e for e in model.events if e.device == device.name)
            self.assertIn("iPhone 13 Pro", event.detail)
            self.assertNotIn("02100000", event.detail)
            self.assertEqual(event.device, device.name)
        finally:
            model.close()

    def test_legacy_history_hides_only_usb_location(self) -> None:
        """
        Preserve serial and vendor evidence while omitting port details.

        :return: None.
        :rtype: None
        """

        self.assertEqual(
            interface_text(
                "Drive · 0x0951:0x1666:serial:0x01100000 / 1 · Approved"
            ),
            "Drive · 0951:1666:serial · Approved",
        )
        self.assertEqual(
            interface_text("Headphones · Bluetooth:AA:BB:CC:DD:EE:FF"),
            "Headphones · Bluetooth:AA:BB:CC:DD:EE:FF",
        )
