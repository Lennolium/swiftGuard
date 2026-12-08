#!/usr/bin/env python3

"""
protection/usb_inventory.py: Decode recursively nested USB snapshots.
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

from core.protection.devices import Device, DeviceIdentity
from core.protection.profiler_fields import identifier, text


def usb_devices(payload: bytes) -> tuple[Device, ...]:
    """
    Extract external USB identities from a system_profiler XML snapshot.

    :param payload: Complete XML property list returned by macOS.
    :type payload: bytes
    :return: Connected devices, keyed by serial and bus location.
    :rtype: tuple[Device, ...]
    :raises ValueError: If snapshot structure or identity is invalid.
    :raises TypeError: If a decoded record has an unexpected type.
    """

    data = plistlib.loads(payload)
    if not isinstance(data, list):
        raise TypeError("USB report must contain a list")
    if len(data) != 1 or not isinstance(data[0], dict):
        raise ValueError("USB report must contain one data section")
    if data[0].get("_dataType") != "SPUSBDataType":
        raise ValueError("USB report has an unexpected data section")
    if "_items" not in data[0]:
        raise ValueError("USB report is missing device inventory")
    found: dict[str, Device] = {}

    def visit(node: object) -> None:
        """
        Walk nested USB buses while validating device record structure.

        :param node: Profiler bus or device dictionary.
        :type node: object
        :return: None.
        :rtype: None
        """

        if not isinstance(node, dict):
            raise TypeError("USB record must contain a dictionary")
        if (
            "Built-in_Device" not in node
            and "vendor_id" in node
            and "product_id" in node
        ):
            vendor = text(node, "vendor_id").split(" ", 1)[0]
            product = text(node, "product_id").split(" ", 1)[0]
            location = text(node, "location_id")
            serial = text(node, "serial_num", required=False)
            name = text(node, "_name")
            identity = f"{name} · {vendor}:{product}:{serial}:{location}"
            if identity in found:
                raise ValueError("Duplicate USB identity in snapshot")
            found[identity] = Device(
                identity,
                "USB",
                text(node, "manufacturer", required=False),
                True,
                DeviceIdentity(
                    "USB",
                    (
                        ("name", name),
                        ("vendor_id", identifier(node, "vendor_id")),
                        ("product_id", identifier(node, "product_id")),
                        ("serial_num", serial),
                        (
                            "manufacturer",
                            text(node, "manufacturer", required=False),
                        ),
                        ("location", location),
                        *(
                            (
                                (
                                    "bcd_device",
                                    text(node, "bcd_device", required=False),
                                ),
                            )
                            if "bcd_device" in node
                            else ()
                        ),
                    ),
                ),
            )
        children = node.get("_items", [])
        if not isinstance(children, list):
            raise TypeError("USB child records must contain a list")
        for child in children:
            visit(child)

    for record in data:
        visit(record)
    return tuple(found.values())
