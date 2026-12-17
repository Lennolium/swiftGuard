#!/usr/bin/env python3

"""
protection/usb_inventory.py: Decode recursively nested USB snapshots.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import plistlib
import re
from dataclasses import dataclass

from core.protection.devices import Device, DeviceIdentity
from core.protection.profiler_fields import identifier, text


@dataclass
class USBInventoryCounts:
    """
    Count profiler record categories without retaining device metadata.
    """

    accepted: int = 0
    builtin: int = 0
    missing_vendor: int = 0
    missing_product: int = 0
    unidentified_leaves: int = 0


def usb_devices(
    payload: bytes,
    *,
    counts: USBInventoryCounts | None = None,
) -> tuple[Device, ...]:
    """
    Extract external USB identities from a system_profiler XML snapshot.

    :param payload: Complete XML property list returned by macOS.
    :type payload: bytes
    :param counts: Optional aggregate counters populated during parsing.
    :type counts: USBInventoryCounts or None
    :return: Connected devices with available instance attributes.
    :rtype: tuple[Device, ...]
    :raises ValueError: If snapshot structure or identity is invalid.
    :raises TypeError: If a decoded record has an unexpected type.
    """

    data = plistlib.loads(payload)
    if not isinstance(data, list):
        raise TypeError("USB report must contain a list")
    if len(data) != 1 or not isinstance(data[0], dict):
        raise ValueError("USB report must contain one data section")
    data_type = data[0].get("_dataType")
    if data_type not in ("SPUSBDataType", "SPUSBHostDataType"):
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
        if data_type == "SPUSBHostDataType":
            hardware = node.get("USBKeyHardwareType")
            # Non-removable devices, such as controllers built
            # into an external hub, are monitored like removable
            # ones; built-in handling would exclude them.
            if hardware is not None and hardware not in (
                "Built-in",
                "Removable",
                "Non-removable",
            ):
                raise ValueError(
                    f"Unrecognized USB hardware type: {str(hardware)[:40]!r}"
                )
            if hardware == "Built-in":
                node = {**node, "Built-in_Device": "Yes"}
            elif hardware in ("Removable", "Non-removable"):
                aliases = {
                    "vendor_id": "USBDeviceKeyVendorID",
                    "product_id": "USBDeviceKeyProductID",
                    "serial_num": "USBDeviceKeySerialNumber",
                    "manufacturer": "USBDeviceKeyVendorName",
                    "location_id": "USBKeyLocationID",
                    "bcd_device": "USBDeviceKeyProductVersion",
                }
                node = {
                    **node,
                    **{
                        old: node[new]
                        for old, new in aliases.items()
                        if new in node
                    },
                }
                if "vendor_id" not in node or "product_id" not in node:
                    raise ValueError("USB host device identity is incomplete")
                for key in ("vendor_id", "product_id"):
                    if not re.fullmatch(r"0x[0-9a-fA-F]{4}", text(node, key)):
                        raise ValueError(f"Invalid USB host field: {key}")
                location = text(node, "location_id", required=False)
                if location and not re.fullmatch(
                    r"0x[0-9a-fA-F]{1,8}(?:\s*/\s*\d+)?", location
                ):
                    raise ValueError("Invalid USB host field: location_id")
                if (
                    text(node, "serial_num", required=False).casefold()
                    == "not provided"
                ):
                    node["serial_num"] = ""
            elif any(
                key in node
                for key in ("USBDeviceKeyVendorID", "USBDeviceKeyProductID")
            ):
                raise ValueError("USB host device type is missing")
        if counts is not None:
            if "Built-in_Device" in node:
                counts.builtin += 1
            elif "vendor_id" in node and "product_id" not in node:
                counts.missing_product += 1
            elif "product_id" in node and "vendor_id" not in node:
                counts.missing_vendor += 1
            elif (
                "vendor_id" not in node
                and "product_id" not in node
                and not node.get("_items")
                and "_dataType" not in node
            ):
                counts.unidentified_leaves += 1
        if (
            "Built-in_Device" not in node
            and "vendor_id" in node
            and "product_id" in node
        ):
            vendor = text(node, "vendor_id").split(" ", 1)[0]
            product = text(node, "product_id").split(" ", 1)[0]
            location = text(node, "location_id", required=False)
            serial = text(node, "serial_num", required=False)
            name = text(node, "_name", required=False) or "USB device"
            location_match = re.fullmatch(
                r"(0x[0-9a-fA-F]{1,8})\s*/\s*\d+", location
            )
            instance_location = (
                location_match.group(1) if location_match else location
            )
            identity = (
                f"{name} · {vendor}:{product}:{serial}:{instance_location}"
            )
            if identity in found and location:
                raise ValueError("Duplicate USB identity in snapshot")
            base_identity = identity
            instance = 2
            while identity in found:
                identity = f"{base_identity} · instance {instance}"
                instance += 1
            device = Device(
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
            if (
                identity != base_identity
                and device.identity != found[base_identity].identity
            ):
                raise ValueError("Ambiguous duplicate USB identity")
            found[identity] = device
            if counts is not None:
                counts.accepted += 1
        children = node.get("_items", [])
        if not isinstance(children, list):
            raise TypeError("USB child records must contain a list")
        for child in children:
            visit(child)

    for record in data:
        visit(record)
    return tuple(found.values())
