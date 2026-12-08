#!/usr/bin/env python3

"""
protection/bluetooth_inventory.py: Decode profiler Bluetooth snapshots.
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
import re
from dataclasses import dataclass

from core.protection.devices import Device, DeviceIdentity
from core.protection.profiler_fields import identifier, text


@dataclass(frozen=True)
class BluetoothSnapshot:
    """
    Store controller state separately from connected and paired devices.

    :param enabled: Whether the Bluetooth controller is enabled.
    :type enabled: bool
    :param devices: Connected and remembered paired inventory.
    :type devices: tuple[Device, ...]
    """

    enabled: bool
    devices: tuple[Device, ...]


BluetoothSnapshot.__module__ = "core.protection.monitor"


def _add_bluetooth_device(
    name: object,
    details: object,
    *,
    connected: bool,
    enabled: bool,
    found: dict[str, Device],
) -> None:
    """
    Validate and add one Bluetooth identity to the inventory.

    :param name: Reported device name.
    :type name: object
    :param details: Decoded device properties.
    :type details: object
    :param connected: Whether the record is in the connected group.
    :type connected: bool
    :param enabled: Whether the controller is enabled.
    :type enabled: bool
    :param found: Device identities already encountered.
    :type found: dict[str, Device]
    :return: None.
    :rtype: None
    """

    if not isinstance(name, str) or not name.strip():
        raise ValueError("Bluetooth device name is missing")
    if not isinstance(details, dict):
        raise TypeError("Invalid Bluetooth device details")
    address = text(details, "device_address")
    normalized = address.replace("-", ":").casefold()
    if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", normalized):
        raise ValueError("Bluetooth identity is invalid or hidden")
    identity = f"{name.strip()} · Bluetooth:{normalized}"
    if identity in found:
        raise ValueError("Duplicate Bluetooth identity")
    if connected and not enabled:
        raise ValueError("Disabled controller reports connection")
    found[identity] = Device(
        identity,
        "Bluetooth",
        text(details, "device_minorType", required=False),
        connected,
        DeviceIdentity(
            "Bluetooth",
            (
                ("name", name.strip()),
                ("address", normalized),
                ("vendor_id", identifier(details, "device_vendorID")),
                ("product_id", identifier(details, "device_productID")),
                (
                    "serial_num",
                    text(details, "device_serialNumber", required=False),
                ),
                ("type", text(details, "device_minorType", required=False)),
            ),
        ),
    )


def _add_bluetooth_records(
    controller: dict[str, object],
    key: str,
    enabled: bool,
    found: dict[str, Device],
) -> None:
    """
    Validate one connected or disconnected profiler record group.

    :param controller: Decoded Bluetooth controller.
    :type controller: dict[str, object]
    :param key: Device group in the profiler report.
    :type key: str
    :param enabled: Whether the controller is enabled.
    :type enabled: bool
    :param found: Device identities already encountered.
    :type found: dict[str, Device]
    :return: None.
    :rtype: None
    """

    records = controller.get(key, [])
    if not isinstance(records, list):
        raise TypeError("Bluetooth device records must contain a list")
    for record in records:
        if not isinstance(record, dict):
            raise TypeError("Invalid Bluetooth device record")
        for name, details in record.items():
            _add_bluetooth_device(
                name,
                details,
                connected=key == "device_connected",
                enabled=enabled,
                found=found,
            )


def _bluetooth_controller(payload: bytes) -> tuple[dict[str, object], bool]:
    """
    Validate the Bluetooth profiler section and controller state.

    :param payload: Complete Bluetooth profiler XML property list.
    :type payload: bytes
    :return: Controller record and enabled state.
    :rtype: tuple[dict[str, object], bool]
    """

    data: object = plistlib.loads(payload)
    if not isinstance(data, list):
        raise TypeError("Bluetooth report must contain a list")
    if len(data) != 1 or not isinstance(data[0], dict):
        raise ValueError("Bluetooth report must contain one section")
    section = data[0]
    if section.get("_dataType") != "SPBluetoothDataType":
        raise ValueError("Unexpected Bluetooth data section")
    items = section.get("_items")
    if not isinstance(items, list) or len(items) != 1:
        raise ValueError("Bluetooth controller inventory is unavailable")
    controller = items[0]
    if not isinstance(controller, dict):
        raise TypeError("Invalid Bluetooth controller record")
    properties = controller.get("controller_properties")
    if not isinstance(properties, dict):
        raise TypeError("Bluetooth controller state is missing")
    state = properties.get("controller_state")
    if state not in ("attrib_on", "attrib_off"):
        raise ValueError("Unrecognized Bluetooth controller state")
    enabled = state == "attrib_on"
    return controller, enabled


def bluetooth_devices(payload: bytes) -> BluetoothSnapshot:
    """
    Decode Bluetooth controller and paired inventory from macOS XML.

    :param payload: Complete Bluetooth profiler XML property list.
    :type payload: bytes
    :return: Validated controller and connection snapshot.
    :rtype: BluetoothSnapshot
    :raises ValueError: If controller or device identity is invalid.
    :raises TypeError: If report containers have unexpected types.
    """

    controller, enabled = _bluetooth_controller(payload)
    found: dict[str, Device] = {}
    for key in ("device_connected", "device_not_connected"):
        _add_bluetooth_records(controller, key, enabled, found)
    return BluetoothSnapshot(enabled, tuple(found.values()))
