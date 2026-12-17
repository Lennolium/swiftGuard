#!/usr/bin/env python3

"""
protection/wifi_inventory.py: Decode profiler WLAN snapshots.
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
from dataclasses import dataclass

from core.protection.profiler_fields import text


@dataclass(frozen=True)
class WiFiInterface:
    """
    Keep radio/link state even when macOS hides the connected SSID.

    :param name: Physical network interface reported by macOS.
    :type name: str
    :param enabled: Whether the radio is enabled.
    :type enabled: bool
    :param connected: Whether the interface has a WLAN connection.
    :type connected: bool
    :param ssid: Visible network name, or None for a hidden identity.
    :type ssid: str or None
    """

    name: str
    enabled: bool
    connected: bool
    ssid: str | None


WiFiInterface.__module__ = "core.protection.monitor"


def _add_wifi_interface(
    interface: object,
    found: dict[str, WiFiInterface],
) -> None:
    """
    Validate and add one physical interface to the inventory.

    :param interface: Decoded profiler interface record.
    :type interface: object
    :param found: Physical interfaces already encountered.
    :type found: dict[str, WiFiInterface]
    :return: None.
    :rtype: None
    """

    if not isinstance(interface, dict):
        raise TypeError("Invalid WLAN interface")
    name = text(interface, "_name")
    if name.startswith(("awdl", "llw")):
        return
    state = text(interface, "spairport_status_information")
    if state not in (
        "spairport_status_off",
        "spairport_status_on",
        "spairport_status_connected",
    ):
        raise ValueError("Unrecognized WLAN radio state")
    if name in found:
        raise ValueError("Duplicate WLAN interface")
    connected = state == "spairport_status_connected"
    ssid: str | None = None
    if connected:
        network = interface.get("spairport_current_network_information")
        if not isinstance(network, dict):
            raise ValueError("Missing connected WLAN information")
        ssid = text(network, "_name")
        if ssid.casefold() in ("<redacted>", "redacted"):
            ssid = None
    found[name] = WiFiInterface(
        name, state != "spairport_status_off", connected, ssid
    )


def _wifi_inventory(payload: bytes) -> list[object]:
    """
    Validate the top-level WLAN profiler inventory.

    :param payload: AirPort profiler XML output.
    :type payload: bytes
    :return: Decoded inventory records.
    :rtype: list[object]
    """

    data: object = plistlib.loads(payload)
    if not isinstance(data, list):
        raise TypeError("WLAN report must contain a list")
    if (
        len(data) != 1
        or not isinstance(data[0], dict)
        or data[0].get("_dataType") != "SPAirPortDataType"
    ):
        raise ValueError("Unexpected WLAN data section")
    items = data[0].get("_items")
    if not isinstance(items, list):
        raise TypeError("Missing WLAN inventory")
    return items


def wifi_interfaces(payload: bytes) -> tuple[WiFiInterface, ...]:
    """
    Decode WLAN interfaces without tracking nearby scan results.

    :param payload: AirPort profiler XML output.
    :type payload: bytes
    :return: Validated radio, connection and visible SSID states.
    :rtype: tuple[WiFiInterface, ...]
    :raises ValueError: If controller or connection data is incomplete.
    :raises TypeError: If decoded containers have unexpected types.
    """

    items = _wifi_inventory(payload)
    found: dict[str, WiFiInterface] = {}
    for item in items:
        if not isinstance(item, dict):
            raise TypeError("Invalid WLAN record")
        interfaces = item.get("spairport_airport_interfaces")
        if not isinstance(interfaces, list):
            raise TypeError("Missing WLAN interfaces")
        for interface in interfaces:
            _add_wifi_interface(interface, found)
    if not found:
        raise ValueError("No physical WLAN interface reported")
    return tuple(found[name] for name in sorted(found))
