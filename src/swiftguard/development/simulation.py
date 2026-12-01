#!/usr/bin/env python3

"""
development/simulation.py: Synthetic sensor scenario execution.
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
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from development import SimulationKind

if TYPE_CHECKING:
    QT_TRANSLATE_NOOP: Callable[[str, str], str]
    from core.protection.model import ProtectionModel
else:
    from PySide6.QtCore import QT_TRANSLATE_NOOP


def simulate(model: ProtectionModel, kind: SimulationKind) -> None:
    """
    Simulate a sensor event and apply fixture approvals and response
    rules.

    :param model: Fixture-enabled UI-facing model.
    :type model: ProtectionModel
    :param kind: ``usb``, ``trusted_usb``, ``bluetooth``, ``wifi``, or
        ``power``.
    :type kind: SimulationKind
    :raises KeyError: If the simulation kind is unknown.
    :return: None.
    :rtype: None
    """

    device_name = {
        "usb": "Demo Device",
        "trusted_usb": "DataTraveler",
        "bluetooth": "Demo Headphones",
        "wifi": "Demo Network",
    }.get(kind)
    if device_name:
        if kind == "wifi":
            for name, device in model.devices.items():
                if (
                    device.sensor == "Wi-Fi"
                    and name in model.simulation_devices
                ):
                    model.devices[name] = replace(device, connected=False)
        model.devices[device_name] = replace(
            model.devices[device_name], connected=True
        )
        if (
            kind == "trusted_usb"
            and not model.seed_demo
            and device_name in model.simulation_devices
        ):
            model.trusted.add(device_name)
    sensor = {
        "usb": "USB",
        "trusted_usb": "USB",
        "wifi": QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi"),
        "bluetooth": "Bluetooth",
        "power": QT_TRANSLATE_NOOP("swiftGuard", "Power"),
    }[kind]
    title, detail = {
        "usb": (
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Unapproved USB storage device connected"
            ),
            QT_TRANSLATE_NOOP("swiftGuard", "USB Storage · not approved"),
        ),
        "trusted_usb": (
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Approved USB storage device connected"
            ),
            QT_TRANSLATE_NOOP("swiftGuard", "DataTraveler · USB storage"),
        ),
        "bluetooth": (
            QT_TRANSLATE_NOOP("swiftGuard", "Bluetooth device connected"),
            "Demo Headphones",
        ),
        "power": (
            QT_TRANSLATE_NOOP("swiftGuard", "Charger unplugged"),
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Switched to battery power · 84 %"
            ),
        ),
        "wifi": (
            QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi changed"),
            QT_TRANSLATE_NOOP("swiftGuard", "Guest Network · not approved"),
        ),
    }[kind]
    model.handle_change(
        title, detail, sensor, device=device_name, simulation=True
    )
