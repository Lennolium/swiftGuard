#!/usr/bin/env python3

"""
protection/devices.py: Represent device identities and display labels.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

from dataclasses import dataclass

from core.protection.usb_names import usb_display_name


@dataclass(frozen=True)
class DeviceIdentity:
    """
    Keep sensor-specific identifying attributes separate from UI labels.

    :param sensor: USB, Bluetooth or Wi-Fi.
    :type sensor: str
    :param attributes: Named normalized properties from the sensor.
    :type attributes: tuple[tuple[str, str], ...]
    """

    sensor: str
    attributes: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        """
        Canonicalize property order for durable equality comparisons.

        :return: None.
        :rtype: None
        :raises ValueError: If duplicate property names are supplied.
        """

        if len(dict(self.attributes)) != len(self.attributes):
            raise ValueError("Duplicate device identity attributes")
        object.__setattr__(self, "attributes", tuple(sorted(self.attributes)))


@dataclass(frozen=True)
class Device:
    """
    Store an immutable device label, identity and connection state.

    :param name: Device label used to index presentation rows.
    :type name: str
    :param sensor: Associated sensor identity.
    :type sensor: str
    :param description: Canonical device description.
    :type description: str
    :param connected: Whether the device is currently connected.
    :type connected: bool
    :param identity: Structured identity, absent for synthetic fixtures.
    :type identity: DeviceIdentity or None
    """

    name: str
    sensor: str
    description: str
    connected: bool
    identity: DeviceIdentity | None = None

    @property
    def display_name(self) -> str:
        """
        Resolve USB metadata without changing the observation identity.

        :return: Product display label or original non-USB identity.
        :rtype: str
        """

        if self.sensor != "USB" or self.identity is None:
            return self.name
        attributes = dict(self.identity.attributes)
        name = attributes.get("name", "")
        if not name:
            return attributes.get("manufacturer") or attributes.get(
                "serial_num", self.name
            )
        return usb_display_name(
            name,
            attributes.get("manufacturer", ""),
            attributes.get("vendor_id", ""),
            attributes.get("bcd_device", ""),
        )


# Preserve legacy import paths for representations and pickle.
DeviceIdentity.__module__ = "core.protection.model"
Device.__module__ = "core.protection.model"


def same_approval(
    first: DeviceIdentity | None,
    second: DeviceIdentity | None,
) -> bool:
    """
    Match device policies independently of USB ports and labels.

    :param first: First structured identity.
    :type first: DeviceIdentity or None
    :param second: Second structured identity.
    :type second: DeviceIdentity or None
    :return: Whether both identities select the same device policy.
    :rtype: bool
    """

    if first is None or second is None or first.sensor != second.sensor:
        return False
    if first.sensor != "USB":
        return first == second
    left = dict(first.attributes)
    right = dict(second.attributes)
    fields = ("vendor_id", "product_id", "serial_num")
    return bool(left.get("vendor_id") and left.get("product_id")) and all(
        key in left and key in right and left[key] == right[key]
        for key in fields
    )
