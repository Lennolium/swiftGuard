#!/usr/bin/env python3

"""
storage/device_approvals.py: Structured device authorization records.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

from core.protection.devices import Device, DeviceIdentity
from core.protection.devices import (
    same_approval as same_approval,  # noqa: PLC0414 -- Compatibility.
)
from core.storage.preference_values import object_map, string


def approval_record(device: Device) -> dict[str, object]:
    """
    Serialize an authorization independently of connection state.

    :param device: Approved real device.
    :type device: Device
    :return: Structured JSON record.
    :rtype: dict[str, object]
    :raises ValueError: If no real identifying attributes exist.
    """

    if device.identity is None or device.identity.sensor != device.sensor:
        raise ValueError("Synthetic or unidentified devices cannot be saved")
    return {
        "name": device.name,
        "sensor": device.sensor,
        "description": device.description,
        "attributes": dict(device.identity.attributes),
    }


def approved_device(value: object) -> Device:
    """
    Decode one remembered authorization with exact identity attributes.

    :param value: Serialized approval record.
    :type value: object
    :return: Disconnected device with structured identity.
    :rtype: Device
    :raises ValueError: If the record lacks supported attributes.
    """

    record = object_map(value)
    sensor = string(record["sensor"])
    attributes = object_map(record["attributes"])
    expected = {
        "USB": {
            "name",
            "vendor_id",
            "product_id",
            "serial_num",
            "manufacturer",
            "location",
        },
        "Bluetooth": {
            "name",
            "address",
            "vendor_id",
            "product_id",
            "serial_num",
            "type",
        },
        "Wi-Fi": {"name"},
    }
    keys = set(attributes)
    if sensor == "USB":
        keys.discard("bcd_device")
    if sensor not in expected or keys != expected[sensor]:
        raise ValueError("Unsupported device identity attributes")
    identity = DeviceIdentity(
        sensor,
        tuple((key, string(value)) for key, value in attributes.items()),
    )
    if not dict(identity.attributes)["name"]:
        raise ValueError("Device identity name is missing")
    return Device(
        string(record["name"]),
        sensor,
        string(record["description"]),
        False,
        identity,
    )
