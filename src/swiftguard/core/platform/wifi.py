#!/usr/bin/env python3

"""
platform/wifi.py: Read WLAN identities in the authorized process.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
from collections.abc import Collection
from typing import Any, Protocol


class _WiFiInterface(Protocol):
    """
    Describe the CoreWLAN interface values used by the reader.
    """

    def interfaceName(self) -> object:
        """
        Read the native interface name.

        :return: Unvalidated interface name.
        :rtype: object
        """

        ...

    def powerOn(self) -> bool:
        """
        Read the radio power state.

        :return: Whether the radio is enabled.
        :rtype: bool
        """

        ...

    def interfaceMode(self) -> int:
        """
        Read the native interface mode.

        :return: Native mode value.
        :rtype: int
        """

        ...

    def ssid(self) -> object:
        """
        Read the current network identity.

        :return: Unvalidated network identity.
        :rtype: object
        """

        ...


class _WiFiClient(Protocol):
    """
    Describe the CoreWLAN client instance.
    """

    def interfaces(self) -> Collection[_WiFiInterface] | None:
        """
        Read the available native interfaces.

        :return: Interfaces, or None if unavailable.
        :rtype: Collection[_WiFiInterface] or None
        """

        ...


class _WiFiClientClass(Protocol):
    """
    Describe the dynamically loaded CoreWLAN client class.
    """

    def sharedWiFiClient(self) -> _WiFiClient:
        """
        Obtain the shared native client.

        :return: Shared CoreWLAN client.
        :rtype: _WiFiClient
        """

        ...


def _read_link(interface: _WiFiInterface) -> tuple[bool, bool, str | None]:
    """
    Read link state; query the SSID only when connected.

    :param interface: Native interface being observed.
    :type interface: _WiFiInterface
    :return: Radio state, link state and readable SSID.
    :rtype: tuple[bool, bool, str | None]
    :raises RuntimeError: If the mode or identity is invalid.
    """

    enabled = bool(interface.powerOn())
    mode = int(interface.interfaceMode()) if enabled else 0
    if mode not in (0, 1, 2, 3):
        raise RuntimeError("Unknown WLAN interface mode")
    connected = enabled and mode != 0
    ssid = interface.ssid() if connected else None
    if ssid is not None and not isinstance(ssid, str):
        raise RuntimeError("Invalid WLAN identity")
    if not ssid or ssid.casefold() in ("<redacted>", "redacted"):
        ssid = None
    return enabled, connected, ssid


def current_interfaces() -> tuple[tuple[str, bool, bool, str | None], ...]:
    """
    Query CoreWLAN without scans, connection changes or positioning.

    :return: Interface name, radio, link and readable SSID tuples.
    :rtype: tuple[tuple[str, bool, bool, str or None], ...]
    :raises RuntimeError: If physical interfaces cannot be established.
    """

    import objc

    with objc.autorelease_pool():
        namespace: dict[str, Any] = {}
        objc.loadBundle(
            "CoreWLAN",
            namespace,
            bundle_path="/System/Library/Frameworks/CoreWLAN.framework",
        )
        client_class: _WiFiClientClass = namespace["CWWiFiClient"]
        client = client_class.sharedWiFiClient()
        interfaces = client.interfaces()
        if interfaces is None or len(interfaces) == 0:
            raise RuntimeError("No WLAN interfaces")
        result = []
        names: set[str] = set()
        for interface in interfaces:
            name = interface.interfaceName()
            if not isinstance(name, str) or not name or name in names:
                raise RuntimeError("Invalid WLAN interface")
            names.add(name)
            result.append((name, *_read_link(interface)))
        return tuple(sorted(result))
