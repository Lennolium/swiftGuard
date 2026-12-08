#!/usr/bin/env python3

"""
core/test_config.py: Stable application-data and logging destinations.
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
import pickle
import subprocess
import sys
import unittest
from dataclasses import FrozenInstanceError, fields
from datetime import datetime
from pathlib import Path
from typing import get_type_hints
from unittest.mock import patch

from PySide6.QtCore import QStandardPaths

from core.config import (
    APPLICATION_ID,
    application_data_directory,
    application_log_directory,
    configuration_path,
    history_database_path,
)
from core.protection.model import (
    Device,
    DeviceIdentity,
    Event,
    Rule,
    current_response_action,
    default_sensors,
)
from core.storage.event_store import _encode
from core.storage.preferences import Preferences, encode_preferences


class ModelRecordContractTests(unittest.TestCase):
    """
    Preserve public record paths and canonical storage encodings.
    """

    def test_approval_decoder_does_not_import_protection_model(self) -> None:
        """
        Keep identity policy and its codec below the live state owner.

        :return: None.
        :rtype: None
        """

        script = (
            "import sys\n"
            "from core.storage.device_approvals import same_approval\n"
            "assert 'core.protection.model' not in sys.modules\n"
            "from core.protection.devices import same_approval as canonical\n"
            "from core.storage.preferences import same_approval as legacy\n"
            "from core.storage.settings import same_approval as settings\n"
            "assert same_approval is canonical is legacy is settings\n"
        )
        subprocess.run(  # noqa: S603
            [sys.executable, "-B", "-c", script],
            check=True,
            capture_output=True,
            text=True,
        )

    def test_record_contracts(self) -> None:
        """
        Keep record fields, resolved types and pickle identities stable.

        :return: None.
        :rtype: None
        """

        identity = DeviceIdentity("USB", (("z", "2"), ("a", "1")))
        device = Device("device", "USB", "description", True, identity)
        event = Event(
            datetime(2024, 1, 2, 3, 4, 5),
            "title",
            "detail",
            "USB",
            "result",
            rule=Rule(),
        )
        for value in (identity, device, Rule(), event):
            with self.subTest(value=value):
                self.assertEqual(
                    type(value).__module__, "core.protection.model"
                )
                self.assertEqual(
                    pickle.loads(pickle.dumps(value)),  # noqa: S301, RUF100
                    value,
                )
        self.assertEqual(identity.attributes, (("a", "1"), ("z", "2")))
        self.assertEqual(
            [field.name for field in fields(Rule)],
            [
                "name",
                "sensor",
                "trigger",
                "condition",
                "action",
                "email",
                "grace_seconds",
                "webcam",
            ],
        )
        self.assertEqual(get_type_hints(Event)["rule"], Rule | None)
        self.assertEqual(
            get_type_hints(Device)["identity"], DeviceIdentity | None
        )
        with self.assertRaises(FrozenInstanceError):
            device.name = "changed"
        with self.assertRaises(ValueError):
            DeviceIdentity("USB", (("name", "a"), ("name", "b")))
        for invalid in (True, -1, 121):
            with (
                self.subTest(grace_seconds=invalid),
                self.assertRaises(ValueError),
            ):
                Rule(grace_seconds=invalid)
        first = default_sensors()
        second = default_sensors()
        self.assertEqual(
            list(first.items()),
            [
                ("USB", True),
                ("Bluetooth", False),
                ("Wi-Fi", False),
                ("Power", False),
            ],
        )
        first["USB"] = False
        self.assertTrue(second["USB"])
        with patch("core.protection.model.LOGGER") as logger:
            self.assertEqual(current_response_action("Sleep"), "Hibernate")
            logger.warning.assert_called_once()
        self.assertEqual(
            encode_preferences(Preferences())["rule"],
            {
                "action": "Hibernate",
                "email": False,
                "grace_seconds": 15,
                "webcam": False,
            },
        )
        self.assertEqual(
            _encode(event),
            '{"time":"2024-01-02T03:04:05","title":"title",'
            '"detail":"detail","sensor":"USB","result":"result","alert":false,'
            '"rule":{"name":"Unknown USB device","sensor":"USB",'
            '"trigger":"Device connected","condition":"No matching approval",'
            '"action":"Hibernate","email":false,"grace_seconds":15,'
            '"webcam":false},"armed":null,"monitored":null,"device":null,'
            '"category":null,"end_time":null,"changes":[]}',
        )

    def test_record_import_orders(self) -> None:
        """
        Share the same records across legacy and leaf import orders.

        :return: None.
        :rtype: None
        """

        orders = (
            (
                "core.protection.devices",
                "core.protection.rules",
                "core.protection.events",
                "core.protection.model",
                "core.storage.preferences",
            ),
            (
                "core.storage.preferences",
                "core.protection.events",
                "core.protection.devices",
                "core.protection.rules",
            ),
            (
                "core.protection.events",
                "core.storage.event_store",
                "core.protection.model",
                "core.storage.preferences",
            ),
            (
                "core.protection.model",
                "core.protection.rules",
                "core.protection.devices",
                "core.protection.events",
            ),
        )
        for order in orders:
            with self.subTest(order=order):
                script = (
                    "import importlib\n"
                    f"order = {order!r}\n"
                    "for name in order:\n"
                    "    importlib.import_module(name)\n"
                    "from core.protection import devices, events, model, "
                    "rules\n"
                    "from core.storage import preferences\n"
                    "for name in ('DeviceIdentity', 'Device'):\n"
                    "    assert getattr(model, name) is "
                    "getattr(devices, name)\n"
                    "    assert getattr(preferences, name) is "
                    "getattr(devices, name)\n"
                    "for name in ('Rule', 'RuleChanges'):\n"
                    "    assert getattr(model, name) is getattr(rules, name)\n"
                    "assert events.Event is model.Event\n"
                    "assert preferences.Rule is model.Rule\n"
                )
                subprocess.run(  # noqa: S603
                    [sys.executable, "-B", "-c", script],
                    check=True,
                    capture_output=True,
                    text=True,
                )


class ApplicationPathTests(unittest.TestCase):
    """
    Resolve paths without creating files or changing app identity.
    """

    def test_data_uses_generic_base_and_stable_identifier(self) -> None:
        """
        Keep the display name out of settings and history paths.

        :return: None.
        :rtype: None
        """

        with patch(
            "core.config.QStandardPaths.writableLocation",
            return_value="/fixture/Library/Application Support",
        ) as location:
            data = application_data_directory()
        location.assert_called_once_with(
            QStandardPaths.StandardLocation.GenericDataLocation
        )
        self.assertEqual(
            data, Path("/fixture/Library/Application Support") / APPLICATION_ID
        )
        self.assertEqual(
            configuration_path(data), data / "settings" / "swiftguard.enc"
        )
        self.assertEqual(
            history_database_path(data), data / "history" / "events.sqlite3"
        )
        self.assertEqual(
            history_database_path(data, development=True),
            data / "development" / "events.sqlite3",
        )

    def test_logs_use_macos_library_logs_or_platform_data(self) -> None:
        """
        Keep logs separate from application support on macOS.

        :return: None.
        :rtype: None
        """

        with (
            patch("core.config.sys.platform", "darwin"),
            patch("core.config.Path.home", return_value=Path("/fixture")),
        ):
            self.assertEqual(
                application_log_directory(),
                Path("/fixture/Library/Logs/dev.lennolium.swiftguard"),
            )
        with (
            patch("core.config.sys.platform", "linux"),
            patch(
                "core.config.application_data_directory",
                return_value=Path("/fixture/data"),
            ),
        ):
            self.assertEqual(
                application_log_directory(), Path("/fixture/data/logs")
            )


if __name__ == "__main__":
    unittest.main()
