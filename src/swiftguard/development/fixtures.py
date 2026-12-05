#!/usr/bin/env python3

"""
development/fixtures.py: Synthetic device and event fixtures.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

# Imports.
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    QT_TRANSLATE_NOOP: Callable[[str, str], str]
    from core.protection.model import Device, ProtectionModel
else:
    from PySide6.QtCore import QT_TRANSLATE_NOOP

    from core.protection.model import Device, ProtectionModel


def install_simulation_devices(model: ProtectionModel) -> None:
    """
    Add only explicit simulation targets without trusting real devices.

    :param model: Live developer model receiving isolated fixture rows.
    :type model: ProtectionModel
    :return: None.
    :rtype: None
    """

    for name, sensor in (
        ("Demo Device", "USB"),
        ("DataTraveler", "USB"),
        ("Demo Headphones", "Bluetooth"),
        ("Demo Network", "Wi-Fi"),
    ):
        if name not in model.devices:
            model.devices[name] = Device(name, sensor, "Simulation", False)
            model.simulation_devices.add(name)


def seed_demo_state(model: ProtectionModel, *, seed_history: bool) -> None:
    """
    Install synthetic inventory and optionally seed history for a
    dev/test model.

    :param model: Fixture-enabled UI-facing model.
    :type model: ProtectionModel
    :param seed_history: Whether this model has no previously stored
        history.
    :type seed_history: bool
    :return: None.
    :rtype: None
    """

    model.devices = {
        name: Device(name, sensor, description, connected)
        for name, sensor, description, connected in (
            (
                "Magic Keyboard",
                "Bluetooth",
                QT_TRANSLATE_NOOP("swiftGuard", "Keyboard"),
                True,
            ),
            (
                "DataTraveler",
                "USB",
                QT_TRANSLATE_NOOP("swiftGuard", "Storage"),
                True,
            ),
            (
                "Studio Display",
                "USB",
                QT_TRANSLATE_NOOP("swiftGuard", "Display"),
                True,
            ),
            (
                "MX Master",
                "Bluetooth",
                QT_TRANSLATE_NOOP("swiftGuard", "Mouse"),
                True,
            ),
            (
                "USB-C Dock",
                "USB",
                QT_TRANSLATE_NOOP("swiftGuard", "Docking station"),
                True,
            ),
            (
                "Office",
                QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi"),
                QT_TRANSLATE_NOOP("swiftGuard", "Current network"),
                True,
            ),
            (
                "Backup SSD",
                "USB",
                QT_TRANSLATE_NOOP("swiftGuard", "Storage"),
                False,
            ),
            (
                "Travel Mouse",
                "Bluetooth",
                QT_TRANSLATE_NOOP("swiftGuard", "Mouse"),
                False,
            ),
            (
                "Home",
                QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi"),
                QT_TRANSLATE_NOOP("swiftGuard", "Remembered network"),
                False,
            ),
            (
                "YubiKey",
                "USB",
                QT_TRANSLATE_NOOP("swiftGuard", "Security key"),
                False,
            ),
            (
                "Demo Device",
                "USB",
                QT_TRANSLATE_NOOP("swiftGuard", "Unknown device"),
                False,
            ),
            (
                "Demo Headphones",
                "Bluetooth",
                QT_TRANSLATE_NOOP("swiftGuard", "Headphones"),
                False,
            ),
            (
                "Demo Network",
                QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi"),
                QT_TRANSLATE_NOOP("swiftGuard", "Unknown network"),
                False,
            ),
        )
    }
    model.trusted = {"Magic Keyboard", "DataTraveler"}
    model.simulation_devices = set(model.devices)
    if model.unified_reactions:
        model.trusted.update(
            (
                "Studio Display",
                "MX Master",
                "USB-C Dock",
                "Backup SSD",
                "Travel Mouse",
                "Home",
                "YubiKey",
            )
        )
    if not seed_history:
        return

    from core.protection.model import Event

    started = datetime.now() - timedelta(minutes=30)
    events = (
        Event(
            started,
            QT_TRANSLATE_NOOP("swiftGuard", "Protection enabled"),
            QT_TRANSLATE_NOOP("swiftGuard", "Monitoring started")
            if model.unified_reactions
            else QT_TRANSLATE_NOOP("swiftGuard", "Travel profile"),
            QT_TRANSLATE_NOOP("swiftGuard", "System"),
            QT_TRANSLATE_NOOP("swiftGuard", "Recorded"),
            rule=model.rule,
            armed=True,
        ),
        Event(
            started + timedelta(minutes=8),
            QT_TRANSLATE_NOOP("swiftGuard", "Keyboard connected"),
            QT_TRANSLATE_NOOP("swiftGuard", "Magic Keyboard · Bluetooth"),
            "Bluetooth",
            QT_TRANSLATE_NOOP("swiftGuard", "Allowed"),
            rule=model.rule,
            armed=True,
            monitored=True,
            device="Magic Keyboard",
        ),
        Event(
            started + timedelta(minutes=22),
            QT_TRANSLATE_NOOP("swiftGuard", "USB device connected"),
            QT_TRANSLATE_NOOP("swiftGuard", "DataTraveler · USB storage"),
            "USB",
            QT_TRANSLATE_NOOP("swiftGuard", "Allowed"),
            rule=model.rule,
            armed=True,
            monitored=True,
            device="DataTraveler",
        ),
    )
    for event in events:
        model._persist_event(event)
