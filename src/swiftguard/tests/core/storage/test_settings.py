#!/usr/bin/env python3

"""
storage/test_settings.py: Verify encrypted settings persistence.

Use isolated files and an in-memory password store. Never access the
real Keychain or production configuration.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import base64
import hashlib
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet, InvalidToken

from core.exceptions import (
    ConfigurationIntegrityError,
    ConfigurationMissingError,
    configuration_emergency_reason,
)
from core.protection.model import Device, DeviceIdentity, ProtectionModel, Rule
from core.protection.monitor import usb_devices
from core.storage import device_approvals, preference_values
from core.storage import preferences as preference_module
from core.storage import settings as settings_module
from core.storage.keys import configuration_fernet_key
from core.storage.preferences import (
    Preferences,
    decode_preferences,
    encode_preferences,
)
from core.storage.settings import (
    CONFIGURATION_ACCOUNT,
    PENDING_ANCHOR_PREFIX,
    ConfigurationStore,
    SettingsTransferError,
    pending_anchor,
    read_settings,
)
from tests.core.protection.test_monitor import snapshot

FIRST_WRITES = [
    ("swiftGuard-hash", CONFIGURATION_ACCOUNT),
    ("swiftGuard-key", CONFIGURATION_ACCOUNT),
    ("swiftGuard-hash", CONFIGURATION_ACCOUNT),
]


class MemoryPasswords:
    """
    Keep fixture keys in memory and record every attempted key write.
    """

    def __init__(self) -> None:
        """
        Initialize an empty fixture store.

        :return: None.
        :rtype: None
        """

        self.values: dict[tuple[str, str], str] = {}
        self.writes: list[tuple[str, str]] = []
        self.fail_at: int | None = None

    def get_password(
        self,
        service: str,
        username: str,
    ) -> str | None:
        """
        Retrieve an existing fixture value.

        :param service: Fixture service name.
        :type service: str
        :param username: Fixture account name.
        :type username: str
        :return: Stored fixture value, if present.
        :rtype: str or None
        """

        return self.values.get((service, username))

    def set_password(
        self,
        service: str,
        username: str,
        password: str,
    ) -> None:
        """
        Record a fixture write without accessing the OS.

        :param service: Fixture service name.
        :type service: str
        :param username: Fixture account name.
        :type username: str
        :param password: Fixture secret value.
        :type password: str
        :return: None.
        :rtype: None
        :raises SettingsTransferError: At the selected write position.
        """

        self.writes.append((service, username))
        if len(self.writes) == self.fail_at:
            raise SettingsTransferError("fixture interruption")
        self.values[service, username] = password


class ConfigurationStoreTests(unittest.TestCase):
    """
    Exercise current settings persistence and fail-closed behavior.
    """

    def test_preference_public_import_identities(self) -> None:
        """
        Preserve the compatibility exports and record module identity.

        :return: None.
        :rtype: None
        """

        for name in (
            "Preferences",
            "approval_record",
            "approved_device",
            "decode_preferences",
            "encode_preferences",
            "same_approval",
        ):
            with self.subTest(name=name):
                self.assertIs(
                    getattr(preference_module, name),
                    getattr(settings_module, name),
                )
        self.assertEqual(Preferences.__module__, "core.storage.preferences")
        for module, names in (
            (
                device_approvals,
                ("approval_record", "approved_device", "same_approval"),
            ),
            (
                preference_values,
                (
                    "object_map",
                    "string",
                    "boolean",
                    "countdown_volume",
                    "hotkey",
                ),
            ),
        ):
            for name in names:
                with self.subTest(name=name):
                    self.assertIs(
                        getattr(preference_module, name), getattr(module, name)
                    )

    def test_switch_record_error_precedes_approval_record_error(self) -> None:
        """
        Preserve actual record validation precedence and error messages.

        :return: None.
        :rtype: None
        """

        encoded = encode_preferences(Preferences())
        encoded["approvals"] = [{"sensor": 7, "attributes": {}}]
        encoded["dead_man_switches"] = [None]
        with self.assertRaisesRegex(
            ValueError, "^Settings section must be a JSON object$"
        ):
            decode_preferences({"Redesign": encoded})
        encoded["dead_man_switches"] = []
        with self.assertRaisesRegex(
            TypeError, "^Settings field must be a string$"
        ):
            decode_preferences({"Redesign": encoded})

    def test_decoding_validation_order_and_plaintext_smtp(self) -> None:
        """
        Preserve failure precedence across preference decoding phases.

        :return: None.
        :rtype: None
        """

        encoded = encode_preferences(Preferences())
        shred = encoded["shred"]
        rule = encoded["rule"]
        smtp = encoded["smtp"]
        assert isinstance(shred, dict)
        assert isinstance(rule, dict)
        assert isinstance(smtp, dict)
        shred["shred_paths"] = [""]
        encoded["forgotten_device_rows"] = ["\x00"]
        encoded["version"] = True
        rule["grace_seconds"] = True
        smtp["smtp_security"] = "invalid"
        encoded["approvals"] = "invalid"
        encoded["last_update_check"] = -1
        cases = (
            (ValueError, "Invalid shredding path", shred, "shred_paths", []),
            (
                ValueError,
                "Invalid forgotten device row",
                encoded,
                "forgotten_device_rows",
                [],
            ),
            (
                ValueError,
                "Unsupported preferences schema",
                encoded,
                "version",
                1,
            ),
            (ValueError, "Invalid defuse period", rule, "grace_seconds", 15),
            (
                ValueError,
                "Unsupported SMTP encryption mode",
                smtp,
                "smtp_security",
                "No encryption",
            ),
            (TypeError, "Approvals must be a list", encoded, "approvals", []),
            (
                ValueError,
                "Invalid update check time",
                encoded,
                "last_update_check",
                0,
            ),
        )
        for error, message, target, key, valid in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(error, message):
                    decode_preferences({"Redesign": encoded})
                target[key] = valid
        self.assertEqual(
            decode_preferences({"Redesign": encoded}).smtp["smtp_security"],
            "No encryption",
        )

    def test_decoding_switches_before_approval_records(self) -> None:
        """
        Validate switch records before individual approval records.

        :return: None.
        :rtype: None
        """

        encoded = encode_preferences(Preferences())
        encoded["approvals"] = [None]
        encoded["dead_man_switches"] = [None]
        with patch(
            "core.storage.preferences.approved_device",
            side_effect=(ValueError("switch record"), ValueError("approval")),
        ) as decoder:
            with self.assertRaisesRegex(ValueError, "switch record"):
                decode_preferences({"Redesign": encoded})
            self.assertEqual(decoder.call_count, 1)

    def test_numeric_preferences_reject_boolean_and_coerced_values(
        self,
    ) -> None:
        """
        Keep schema, countdown and timestamp fields strictly integral.

        :return: None.
        :rtype: None
        """

        for field in ("version", "grace_seconds", "last_update_check"):
            for value in (True, False, 1.0, "1", None):
                encoded = encode_preferences(Preferences())
                target = (
                    encoded["rule"] if field == "grace_seconds" else encoded
                )
                target[field] = value
                with (
                    self.subTest(field=field, value=value),
                    self.assertRaises(ValueError),
                ):
                    decode_preferences({"Redesign": encoded})
        for seconds in (0, 120):
            preferences = replace(
                Preferences(), rule=Rule(grace_seconds=seconds)
            )
            self.assertEqual(
                decode_preferences(
                    {"Redesign": encode_preferences(preferences)}
                ),
                preferences,
            )

    def test_rule_countdown_rejects_non_integer_values(self) -> None:
        """
        Reject bools even when constructing rules without decoding.

        :return: None.
        :rtype: None
        """

        for value in (True, False, 1.0, "1", None, -1, 121):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Rule(grace_seconds=value)

    def test_state_updates_reject_numeric_boolean_substitutes(self) -> None:
        """
        Reject invalid consent and armed states before writing anything.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(setup_completed=True, armed=True)
        original = store.preferences
        before = self.path.read_bytes()
        writes = self.passwords.writes.copy()
        for field in ("armed", "setup_completed"):
            for value in (0, 1, 0.0, 1.0, "", "false"):
                with (
                    self.subTest(field=field, value=value),
                    self.assertRaises(ValueError),
                ):
                    store.update(**{field: value})
                self.assertEqual(store.preferences, original)
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual(self.passwords.writes, writes)
        store.update(armed=False)
        self.assertFalse(store.preferences.armed)
        store.update(setup_completed=False)
        self.assertFalse(store.preferences.setup_completed)

    def test_approval_requires_identity_even_without_assertions(self) -> None:
        """
        Refuse to resolve an unidentified device as approved.

        :return: None.
        :rtype: None
        """

        store = self.store()
        device = Device("Unknown", "USB", "", True)
        self.assertFalse(store.is_approved(device))
        with self.assertRaisesRegex(ValueError, "identity is required"):
            store.resolve_approval(device)

    def test_forgotten_device_rows_are_optional_and_strictly_typed(
        self,
    ) -> None:
        """
        Read old settings and reject malformed presentation filters.

        :return: None.
        :rtype: None
        """

        encoded = encode_preferences(Preferences())
        del encoded["forgotten_device_rows"]
        self.assertEqual(
            decode_preferences({"Redesign": encoded}).forgotten_device_rows,
            (),
        )
        for value in ("device", [1], [""], ["bad\x00name"]):
            with self.subTest(value=value):
                encoded["forgotten_device_rows"] = value
                with self.assertRaises((ValueError, TypeError)):
                    decode_preferences({"Redesign": encoded})
        encoded["forgotten_device_rows"] = ["B", "A", "B"]
        decoded = decode_preferences({"Redesign": encoded})
        self.assertEqual(decoded.forgotten_device_rows, ("A", "B"))
        self.assertEqual(decoded.approvals, ())
        self.assertEqual(decoded.dead_man_switches, ())

    def test_first_start_defaults_preserve_saved_choices(self) -> None:
        """
        Apply new defaults only when no authenticated document exists.

        :return: None.
        :rtype: None
        """

        from dataclasses import replace

        store = self.store()
        defaults = {
            "USB": True,
            "Bluetooth": False,
            "Wi-Fi": False,
            "Power": False,
        }
        self.assertEqual(store.preferences.sensors, defaults)
        model = ProtectionModel()
        try:
            self.assertEqual(model.sensors, defaults)
        finally:
            model.close()
        self.assertFalse(store.preferences.rule.email)
        self.assertFalse(store.preferences.require_auth)
        self.assertTrue(store.preferences.countdown_sound)
        self.assertFalse(store.preferences.armed)
        self.assertFalse(store.preferences.setup_completed)
        store.update(
            preferences=replace(
                store.preferences,
                rule=replace(store.preferences.rule, email=True),
                require_auth=True,
                countdown_sound=False,
                sensors={
                    **defaults,
                    "USB": False,
                    "Wi-Fi": True,
                    "Power": True,
                },
            )
        )
        restored = self.store()
        self.assertTrue(restored.preferences.rule.email)
        self.assertTrue(restored.preferences.require_auth)
        self.assertFalse(restored.preferences.countdown_sound)
        self.assertEqual(
            restored.preferences.sensors,
            {"USB": False, "Bluetooth": False, "Wi-Fi": True, "Power": True},
        )

    def setUp(self) -> None:
        """
        Create private temporary configuration paths and fixture keys.

        :return: None.
        :rtype: None
        """

        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.path = self.root / "settings" / "swiftguard.enc"
        self.passwords = MemoryPasswords()

    def test_dead_man_switch_persists_and_excludes_approval(self) -> None:
        """
        Commit policies atomically and retain disconnected rows.

        :return: None.
        :rtype: None
        """

        store = self.store()
        devices = usb_devices(snapshot())
        first = devices[0]
        second = Device(
            "Fixture network",
            "Wi-Fi",
            "en7",
            True,
            DeviceIdentity("Wi-Fi", (("name", "Fixture network"),)),
        )
        store.update(approval=(first, True))
        store.update(dead_man_switch=(first, True))
        self.assertFalse(store.is_approved(first))
        self.assertEqual(store.preferences.approvals, ())
        reloaded = self.store()
        self.assertEqual(
            reloaded.preferences.dead_man_switches,
            (replace(first, connected=False),),
        )
        reloaded.update(dead_man_switch=(second, True))
        self.assertEqual(len(reloaded.preferences.dead_man_switches), 2)
        reloaded.update(approval=(first, True))
        self.assertTrue(reloaded.is_approved(first))
        self.assertEqual(
            reloaded.preferences.dead_man_switches,
            (replace(second, connected=False),),
        )
        reloaded.update(dead_man_switch=(second, False))
        self.assertFalse(reloaded.is_approved(second))
        self.assertEqual(self.store().preferences.dead_man_switches, ())

    def store(self) -> ConfigurationStore:
        """
        Open the isolated current configuration.

        :return: Configuration store with in-memory key storage.
        :rtype: ConfigurationStore
        """

        return ConfigurationStore(self.path, self.passwords)

    def test_dead_man_switch_schema_and_failed_edit_fail_closed(self) -> None:
        """
        Reject conflicting policies and never publish an unsaved switch.

        :return: None.
        :rtype: None
        """

        device = usb_devices(snapshot())[0]
        for value in (None, {}, "device", [False]):
            extension = encode_preferences(Preferences())
            extension["dead_man_switches"] = value
            with (
                self.subTest(value=value),
                self.assertRaises((TypeError, ValueError, KeyError)),
            ):
                decode_preferences({"Redesign": extension})
        conflicting = encode_preferences(
            Preferences(approvals=(device,), dead_man_switches=(device,))
        )
        with self.assertRaises(ValueError):
            decode_preferences({"Redesign": conflicting})
        store = self.store()
        model = ProtectionModel(configuration_store=store)
        self.addCleanup(model.close)
        model.devices[device.name] = device
        model.set_trusted(device.name, True)
        with patch.object(store, "write", side_effect=OSError("fixture")):
            model.set_dead_man_switch(device.name, True)
        self.assertIn(device.name, model.trusted)
        self.assertNotIn(device.name, model.dead_man_switches)
        self.assertTrue(model.configuration_error)

    def test_dead_man_switch_restart_and_usb_port_changes(self) -> None:
        """
        Restore switches and match devices on another USB port.

        :return: None.
        :rtype: None
        """

        device = usb_devices(snapshot())[0]
        store = self.store()
        store.update(dead_man_switch=(device, True))
        model = ProtectionModel(configuration_store=self.store())
        self.addCleanup(model.close)
        self.assertIn(device.name, model.dead_man_switches)
        self.assertFalse(model.devices[device.name].connected)
        assert device.identity is not None
        attributes = dict(device.identity.attributes)
        attributes["location"] = "different port"
        moved = replace(
            device,
            name="Same device on new port",
            identity=DeviceIdentity("USB", tuple(attributes.items())),
        )
        model.enable_usb_observation()
        model.armed = True
        model.apply_usb_snapshot((moved,))
        self.assertIn(moved.name, model.dead_man_switches)
        self.assertFalse(model.alarm)
        model.apply_usb_snapshot(())
        self.assertTrue(model.alarm)

    def write_document(
        self,
        document: dict[str, object],
    ) -> bytes:
        """
        Replace the fixture ciphertext and its integrity anchor.

        :param document: JSON-compatible test document.
        :type document: dict[str, object]
        :return: Encrypted fixture bytes.
        :rtype: bytes
        """

        key = self.passwords.values["swiftGuard-key", CONFIGURATION_ACCOUNT]
        contents = Fernet(configuration_fernet_key(key)).encrypt(
            json.dumps(document).encode()
        )
        self.path.write_bytes(contents)
        self.passwords.values["swiftGuard-hash", CONFIGURATION_ACCOUNT] = (
            hashlib.blake2b(contents, person=b"swiftGuard-2024").hexdigest()
        )
        return contents

    def test_empty_configuration_uses_defaults_until_first_update(
        self,
    ) -> None:
        """
        Start with defaults without writes and persist only on change.

        :return: None.
        :rtype: None
        """

        store = self.store()
        self.assertEqual(
            store.preferences,
            replace(Preferences(), armed=False, setup_completed=False),
        )
        self.assertFalse(self.path.exists())
        self.assertEqual(self.passwords.writes, [])
        store.update(sensors={**store.preferences.sensors, "USB": False})
        restored = self.store()
        self.assertFalse(restored.preferences.sensors["USB"])
        self.assertEqual(self.passwords.writes, FIRST_WRITES)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)

    def test_initialize_publishes_defaults_once(self) -> None:
        """
        Anchor first-start defaults before the history key is used.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.initialize()
        self.assertEqual(self.passwords.writes, FIRST_WRITES)
        self.assertTrue(store.created)
        self.assertFalse(store.pending)
        self.assertEqual(len(store.history_key), 32)
        store.initialize()
        reopened = self.store()
        reopened.initialize()
        self.assertEqual(self.passwords.writes, FIRST_WRITES)
        self.assertFalse(reopened.created)
        self.assertEqual(reopened.history_key, store.history_key)
        self.assertEqual(
            reopened.preferences,
            replace(Preferences(), armed=False, setup_completed=False),
        )
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        store.update(sensors={**store.preferences.sensors, "USB": False})
        self.assertFalse(store.created)

    def test_interrupted_first_start_resumes_without_emergency(
        self,
    ) -> None:
        """
        Resume each first-start interruption with the committed root.

        :return: None.
        :rtype: None
        """

        position = {"anchor": 1, "root": 2, "digest": 3}
        for step in ("anchor", "root", "publish", "digest"):
            with self.subTest(step=step):
                self.passwords = MemoryPasswords()
                self.passwords.fail_at = position.get(step)
                self.path.unlink(missing_ok=True)
                with (
                    patch(
                        "core.storage.settings.os.link",
                        side_effect=(
                            OSError("fixture interruption")
                            if step == "publish"
                            else os.link
                        ),
                    ),
                    self.assertRaises((SettingsTransferError, OSError)),
                ):
                    self.store().initialize()
                self.passwords.fail_at = None
                root = self.passwords.get_password(
                    "swiftGuard-key", CONFIGURATION_ACCOUNT
                )
                self.assertEqual(self.path.exists(), step == "digest")
                resumed = self.store()
                self.assertEqual(resumed.pending, step != "anchor")
                resumed.initialize()
                self.assertFalse(resumed.pending)
                self.assertTrue(resumed.created)
                if root is not None:
                    self.assertEqual(resumed.key, root)
                reopened = self.store()
                self.assertEqual(
                    reopened.preferences,
                    replace(Preferences(), armed=False, setup_completed=False),
                )
                self.assertFalse(
                    list(self.path.parent.glob(".configuration-*"))
                )

    def test_pending_anchor_requires_matching_root(self) -> None:
        """
        Keep forged pending state and missing files fail-closed.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(sensors={**store.preferences.sensors, "USB": False})
        ciphertext = self.path.read_bytes()
        entry = ("swiftGuard-hash", CONFIGURATION_ACCOUNT)
        root = self.passwords.values["swiftGuard-key", CONFIGURATION_ACCOUNT]
        other = Fernet.generate_key().decode("ascii")
        for anchor in (
            pending_anchor(other),
            PENDING_ANCHOR_PREFIX,
            PENDING_ANCHOR_PREFIX + "ä",
        ):
            with self.subTest(anchor=anchor):
                self.passwords.values[entry] = anchor
                with self.assertRaises(ConfigurationIntegrityError) as caught:
                    self.store()
                self.assertEqual(
                    configuration_emergency_reason(caught.exception), "hash"
                )
                self.path.rename(self.path.with_suffix(".saved"))
                with self.assertRaises(ConfigurationMissingError) as missing:
                    self.store()
                self.assertEqual(
                    configuration_emergency_reason(missing.exception),
                    "missing",
                )
                self.path.with_suffix(".saved").rename(self.path)
        self.passwords.values[entry] = pending_anchor(root)
        self.path.write_bytes(
            Fernet(configuration_fernet_key(other)).encrypt(b"{}")
        )
        with self.assertRaises(SettingsTransferError) as foreign:
            self.store()
        self.assertIsNone(configuration_emergency_reason(foreign.exception))
        self.passwords.values.pop(("swiftGuard-key", CONFIGURATION_ACCOUNT))
        self.path.write_bytes(ciphertext)
        with self.assertRaises(SettingsTransferError) as keyless:
            self.store()
        self.assertIsNone(configuration_emergency_reason(keyless.exception))
        self.assertEqual(self.path.read_bytes(), ciphertext)
        self.passwords.values["swiftGuard-key", CONFIGURATION_ACCOUNT] = "bad"
        with self.assertRaises(SettingsTransferError):
            self.store()

    def test_storage_keys_are_separate_and_stable_across_reopen(self) -> None:
        """
        Reuse one root without interchanging storage encryption keys.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.initialize()
        root = self.passwords.values["swiftGuard-key", CONFIGURATION_ACCOUNT]
        history_key = store.history_key
        config_key = configuration_fernet_key(root)
        self.assertNotEqual(history_key, base64.urlsafe_b64decode(config_key))
        self.assertNotEqual(history_key, base64.urlsafe_b64decode(root))
        self.assertNotEqual(config_key, root.encode("ascii"))
        store.update(sensors={**store.preferences.sensors, "USB": False})
        reopened = self.store()
        self.assertEqual(reopened.history_key, history_key)
        self.assertEqual(reopened.key, root)
        self.assertEqual(
            set(self.passwords.values),
            {
                ("swiftGuard-key", CONFIGURATION_ACCOUNT),
                ("swiftGuard-hash", CONFIGURATION_ACCOUNT),
            },
        )
        ciphertext = self.path.read_bytes()
        self.assertEqual(
            Fernet(config_key).decrypt(ciphertext),
            read_settings(self.path, self.passwords),
        )
        for key_type, wrong_key in (
            ("root", root.encode("ascii")),
            ("history", base64.urlsafe_b64encode(history_key)),
        ):
            with (
                self.subTest(key_type=key_type),
                self.assertRaises(InvalidToken),
            ):
                Fernet(wrong_key).decrypt(ciphertext)

    def test_retired_sleep_selection_migrates_without_rewriting_on_read(
        self,
    ) -> None:
        """
        Load the retired selection as Hibernate without altering
        history.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(sensors={**store.preferences.sensors, "USB": False})
        original = replace(Preferences().rule, action="Sleep")
        document = encode_preferences(replace(Preferences(), rule=original))
        self.write_document({"Redesign": document})
        before = self.path.read_bytes()
        with self.assertLogs("core.protection.model", level="WARNING"):
            reopened = self.store()
        self.assertEqual(reopened.preferences.rule.action, "Hibernate")
        self.assertEqual(original.action, "Sleep")
        self.assertEqual(self.path.read_bytes(), before)

    def test_retired_lock_selection_migrates_without_enabling_power(
        self,
    ) -> None:
        """
        Read old screen-lock settings safely without rewriting history.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(sensors={**store.preferences.sensors, "USB": False})
        original = replace(Preferences().rule, action="Lock screen")
        document = encode_preferences(replace(Preferences(), rule=original))
        self.write_document({"Redesign": document})
        before = self.path.read_bytes()
        with self.assertLogs("core.protection.model", level="WARNING"):
            reopened = self.store()
        self.assertEqual(reopened.preferences.rule.action, "Log only")
        self.assertEqual(original.action, "Lock screen")
        self.assertEqual(self.path.read_bytes(), before)

    def test_redesign_schema_ignores_old_sections_and_preserves_unknowns(
        self,
    ) -> None:
        """
        Load Redesign v1 values and preserve unrelated document data.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(
            preferences=replace(
                store.preferences,
                sensors={**store.preferences.sensors, "USB": False},
                rule=replace(store.preferences.rule, action="Hibernate"),
            )
        )
        document = encode_preferences(store.preferences)
        full_document: dict[str, object] = {
            "Redesign": document,
            "Monitoring": {"usb_enabled": True, "action": "hibernate"},
            "E-Mail": {"smtp_password": "old-secret"},
            "Whitelist": {"usb": [{"allowed": True}]},
            "Shred": {"shred_enabled": True, "shred_paths": ["/old"]},
            "Unknown": {"retained": [1, None, "value"]},
        }
        self.write_document(full_document)
        reopened = self.store()
        self.assertFalse(reopened.preferences.sensors["USB"])
        self.assertEqual(reopened.preferences.rule.action, "Hibernate")
        self.assertFalse(reopened.preferences.shred_enabled)
        self.assertEqual(reopened.preferences.shred_paths, ())
        device = usb_devices(snapshot())[0]
        self.assertFalse(reopened.is_approved(device))
        reopened.update(
            sensors={**reopened.preferences.sensors, "Bluetooth": False}
        )
        persisted = self.store()
        self.assertEqual(
            persisted.document["Unknown"], {"retained": [1, None, "value"]}
        )
        self.assertEqual(
            persisted.document["Monitoring"], full_document["Monitoring"]
        )
        self.assertEqual(
            persisted.document["Whitelist"], full_document["Whitelist"]
        )
        self.assertFalse(persisted.preferences.sensors["Bluetooth"])
        self.assertNotIn(b"old-secret", self.path.read_bytes())

    def test_published_v1_settings_survive_load_edit_and_restart(self) -> None:
        """
        Preserve published settings and device policies across upgrades.

        :return: None.
        :rtype: None
        """

        # The v1.0.0 and v1.0.1 encoders have the same schema.
        extension: dict[str, object] = {
            "version": 1,
            "sensors": {
                "USB": True,
                "Bluetooth": True,
                "Wi-Fi": False,
                "Power": True,
            },
            "rule": {
                "action": "Hibernate",
                "email": True,
                "grace_seconds": 30,
                "webcam": True,
            },
            "approvals": [
                {
                    "name": "Fixture USB",
                    "sensor": "USB",
                    "description": "Fixture",
                    "attributes": {
                        "name": "Fixture USB",
                        "vendor_id": "1234",
                        "product_id": "abcd",
                        "serial_num": "serial-1",
                        "manufacturer": "Fixture",
                        "location": "0x00100000",
                    },
                },
                {
                    "name": "Fixture Bluetooth",
                    "sensor": "Bluetooth",
                    "description": "Fixture",
                    "attributes": {
                        "name": "Fixture Bluetooth",
                        "address": "00:11:22:33:44:55",
                        "vendor_id": "1234",
                        "product_id": "abcd",
                        "serial_num": "",
                        "type": "Keyboard",
                    },
                },
            ],
            "dead_man_switches": [
                {
                    "name": "Fixture network",
                    "sensor": "Wi-Fi",
                    "description": "Fixture",
                    "attributes": {"name": "Fixture network"},
                }
            ],
            "revoked": [
                {
                    "name": "Revoked network",
                    "sensor": "Wi-Fi",
                    "description": "Fixture",
                    "attributes": {"name": "Revoked network"},
                }
            ],
            "forgotten_device_rows": ["Hidden fixture"],
            "appearance": "system",
            "language": "de",
            "require_auth": True,
            "require_access_auth": True,
            "require_critical_auth": True,
            "touch_id": False,
            "countdown_sound": False,
            "countdown_volume": 50,
            "check_updates": False,
            "last_update_check": 0,
            "armed": True,
            "setup_completed": True,
            "hotkey_defuse": "",
            "hotkey_pause": "",
            "smtp": {
                "smtp_host": "smtp.example.test",
                "smtp_port": "587",
                "smtp_security": "STARTTLS",
                "smtp_user": "fixture",
                "smtp_password": "fixture-secret",
                "email_sender": "sender@example.test",
                "email_recipients": "recipient@example.test",
            },
            "shred": {
                "shred_enabled": True,
                "shred_paths": ["/fixture/path"],
                "shred_force": False,
                "access_notice_hidden": True,
                "access_notice_seen": True,
            },
        }
        self.assertEqual(
            set(extension) - {"revoked"},
            preference_module._RELEASE_1_FIELDS[""],
        )
        for section in ("sensors", "rule", "smtp", "shred"):
            value = extension[section]
            assert isinstance(value, dict)
            self.assertEqual(
                set(value), preference_module._RELEASE_1_FIELDS[section]
            )
        self.store().initialize()
        original = self.write_document({"Redesign": extension})
        writes = list(self.passwords.writes)
        store = self.store()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.passwords.writes, writes)
        self.assertEqual(len(store.preferences.approvals), 2)
        self.assertTrue(
            all(
                store.is_approved(device)
                for device in store.preferences.approvals
            )
        )
        self.assertEqual(len(store.preferences.dead_man_switches), 1)
        self.assertEqual(len(store.revoked), 1)
        self.assertFalse(store.is_approved(store.revoked[0]))
        before = store.preferences
        encoded = encode_preferences(before)
        for key, value in extension.items():
            if key == "revoked":
                continue
            with self.subTest(field=key):
                if isinstance(value, dict):
                    section = encoded[key]
                    self.assertIsInstance(section, dict)
                    for field, expected in value.items():
                        self.assertEqual(section[field], expected)
                else:
                    self.assertEqual(encoded[key], value)
        revoked = store.revoked
        store.update(preferences=replace(before, language="en"))
        reopened = self.store()
        self.assertEqual(reopened.preferences, replace(before, language="en"))
        self.assertEqual(reopened.revoked, revoked)
        self.assertTrue(
            all(reopened.is_approved(device) for device in before.approvals)
        )
        self.assertFalse(reopened.is_approved(revoked[0]))

    def test_unsupported_future_schema_is_not_overwritten(self) -> None:
        """
        Reject a newer schema without overwriting encrypted settings.

        :return: None.
        :rtype: None
        """

        self.store().initialize()
        extension = encode_preferences(Preferences())
        extension["version"] = 2
        original = self.write_document({"Redesign": extension})
        writes = list(self.passwords.writes)
        with self.assertRaises(SettingsTransferError):
            self.store()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.passwords.writes, writes)

    def test_release_defaults_only_fill_new_fields_without_mutation(
        self,
    ) -> None:
        """
        Fill new fields without changing saved or default inputs.

        :return: None.
        :rtype: None
        """

        defaults = encode_preferences(Preferences())
        defaults["future_option"] = {"enabled": False}
        for section in ("sensors", "rule", "smtp", "shred"):
            values = defaults[section]
            assert isinstance(values, dict)
            values["future_field"] = False
        saved = encode_preferences(Preferences())
        sensors = saved["sensors"]
        rule = saved["rule"]
        assert isinstance(sensors, dict)
        assert isinstance(rule, dict)
        sensors["USB"] = False
        sensors["future_field"] = True
        rule["email"] = True
        del saved["countdown_sound"]
        del saved["shred"]
        extended = preference_module._add_release_defaults(saved, defaults)
        self.assertEqual(extended["future_option"], {"enabled": False})
        self.assertNotIn("future_option", saved)
        self.assertNotIn("countdown_sound", extended)
        self.assertNotIn("shred", saved)
        self.assertEqual(extended["shred"], {"future_field": False})
        self.assertEqual(
            extended["sensors"], {**sensors, "future_field": True}
        )
        self.assertEqual(extended["rule"], {**rule, "future_field": False})
        extended["future_option"]["enabled"] = True
        self.assertEqual(defaults["future_option"], {"enabled": False})
        self.assertNotIn("future_field", rule)

    def test_release_defaults_never_repair_invalid_published_fields(
        self,
    ) -> None:
        """
        Reject invalid existing fields when new defaults are available.

        :return: None.
        :rtype: None
        """

        defaults = encode_preferences(Preferences())
        default_sensors = defaults["sensors"]
        assert isinstance(default_sensors, dict)
        default_sensors["future_sensor"] = False
        for invalid in (None, "invalid", [], {"USB": False}):
            with self.subTest(value=invalid):
                saved = encode_preferences(Preferences())
                saved["sensors"] = invalid
                with (
                    patch.object(
                        preference_module,
                        "encode_preferences",
                        return_value=defaults,
                    ),
                    self.assertRaises((ValueError, KeyError, TypeError)),
                ):
                    decode_preferences({"Redesign": saved})

    def test_new_smtp_field_defaults_on_encrypted_upgrade(self) -> None:
        """
        Preserve approvals and validate SMTP fields after an upgrade.

        :return: None.
        :rtype: None
        """

        store = self.store()
        device = usb_devices(snapshot())[0]
        store.update(approval=(device, True))
        before = self.path.read_bytes()
        with patch.object(
            preference_module,
            "SMTP_FIELDS",
            (*preference_module.SMTP_FIELDS, "future_smtp_field"),
        ):
            upgraded = self.store()
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(
                upgraded.preferences.smtp["future_smtp_field"], ""
            )
            self.assertTrue(upgraded.is_approved(device))
            upgraded.update(
                preferences=replace(upgraded.preferences, language="de")
            )
            reopened = self.store()
            self.assertEqual(
                reopened.preferences.smtp["future_smtp_field"], ""
            )
            self.assertEqual(reopened.preferences.language, "de")
            self.assertTrue(reopened.is_approved(device))
            reopened.update(
                preferences=replace(
                    reopened.preferences,
                    smtp={
                        **reopened.preferences.smtp,
                        "future_smtp_field": "user choice",
                    },
                )
            )
            reopened = self.store()
            self.assertEqual(
                reopened.preferences.smtp["future_smtp_field"], "user choice"
            )
            self.assertTrue(reopened.is_approved(device))
            section = reopened.document["Redesign"]
            assert isinstance(section, dict)
            smtp = section["smtp"]
            assert isinstance(smtp, dict)
            self.assertEqual(smtp["future_smtp_field"], "user choice")
            smtp["future_smtp_field"] = 1
            corrupted = self.write_document(reopened.document)
            with self.assertRaises(SettingsTransferError):
                self.store()
            self.assertEqual(self.path.read_bytes(), corrupted)

    def test_nonempty_old_only_schema_is_rejected_without_reset(self) -> None:
        """
        Reject old-only data rather than replacing it with defaults.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(sensors={**store.preferences.sensors, "USB": False})
        legacy_only = {
            "Monitoring": {"usb_enabled": True, "action": "hibernate"},
            "Whitelist": {"usb": [{"allowed": True}]},
            "E-Mail": {"smtp_password": "fixture secret"},
        }
        original = self.write_document(legacy_only)
        writes = list(self.passwords.writes)
        with self.assertRaises(SettingsTransferError):
            self.store()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.passwords.writes, writes)

    def test_empty_existing_document_cannot_reset_setup(self) -> None:
        """
        Reject empty existing settings instead of re-entering setup.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(sensors={**store.preferences.sensors, "USB": False})
        self.write_document({})
        with self.assertRaises(SettingsTransferError):
            self.store()

    def test_current_approvals_use_exact_structured_identity(self) -> None:
        """
        Persist current approvals and revoke only their exact identity.

        :return: None.
        :rtype: None
        """

        store = self.store()
        device = usb_devices(snapshot())[0]
        store.update(approval=(device, True))
        reopened = self.store()
        self.assertTrue(
            reopened.is_approved(replace(device, name="New label"))
        )
        self.assertFalse(
            reopened.is_approved(usb_devices(snapshot(serial="other"))[0])
        )
        self.assertFalse(
            reopened.is_approved(Device(device.name, "USB", "", True))
        )
        reopened.update(approval=(device, False))
        self.assertFalse(self.store().is_approved(device))

    def test_usb_approval_follows_device_across_ports_and_revocation(
        self,
    ) -> None:
        """
        Match stored USB approvals without the bus location.

        :return: None.
        :rtype: None
        """

        for serial in ("serial-1", ""):
            with self.subTest(serial=serial):
                store = self.store()
                original = usb_devices(snapshot(serial=serial))[0]
                assert original.identity is not None
                moved = replace(
                    original,
                    name="Moved device",
                    identity=replace(
                        original.identity,
                        attributes=tuple(
                            (key, "other-port" if key == "location" else value)
                            for key, value in original.identity.attributes
                        ),
                    ),
                )
                store.update(approval=(original, True))
                self.assertTrue(store.is_approved(moved))
                store.update(approval=(moved, False))
                self.assertFalse(self.store().is_approved(original))

    def test_shredding_preferences_round_trip_in_redesign_schema(self) -> None:
        """
        Persist editable shredding paths only in the current schema.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(
            preferences=replace(
                store.preferences,
                shred_enabled=True,
                shred_paths=("/private/fixture-file", "/private/folder"),
                shred_force=True,
                shred_access_notice_hidden=True,
            )
        )
        restored = self.store()
        self.assertTrue(restored.preferences.shred_enabled)
        self.assertTrue(restored.preferences.shred_force)
        self.assertTrue(restored.preferences.shred_access_notice_hidden)
        self.assertEqual(
            restored.preferences.shred_paths,
            ("/private/fixture-file", "/private/folder"),
        )
        self.assertNotIn(b"/private/fixture-file", self.path.read_bytes())

    def test_access_guidance_defaults_visible_and_requires_boolean(
        self,
    ) -> None:
        """
        Keep legacy preferences compatible without inferring access.

        :return: None.
        :rtype: None
        """

        from core.storage.preferences import decode_preferences

        document = encode_preferences(Preferences())
        shred = document["shred"]
        assert isinstance(shred, dict)
        del shred["access_notice_hidden"]
        self.assertFalse(
            decode_preferences(
                {"Redesign": document}
            ).shred_access_notice_hidden
        )
        for invalid in ("true", 1, None):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                shred["access_notice_hidden"] = invalid
                decode_preferences({"Redesign": document})

    def test_missing_or_changed_anchor_fails_closed(self) -> None:
        """
        Reject missing and mismatched integrity anchors.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(sensors={**store.preferences.sensors, "USB": False})
        ciphertext = self.path.read_bytes()
        entry = ("swiftGuard-hash", CONFIGURATION_ACCOUNT)
        original_anchor = self.passwords.values[entry]
        for anchor in (None, "wrong", "not-ascii-ä"):
            with self.subTest(anchor=anchor):
                if anchor is None:
                    self.passwords.values.pop(entry, None)
                else:
                    self.passwords.values[entry] = anchor
                with self.assertRaises(SettingsTransferError):
                    self.store()
        self.passwords.values[entry] = original_anchor
        self.assertEqual(self.path.read_bytes(), ciphertext)

    def test_missing_or_corrupt_key_and_malformed_json_are_not_reset(
        self,
    ) -> None:
        """
        Reject absent keys, wrong keys and malformed authenticated JSON.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(sensors={**store.preferences.sensors, "USB": False})
        ciphertext = self.path.read_bytes()
        key_entry = ("swiftGuard-key", CONFIGURATION_ACCOUNT)
        original_key = self.passwords.values[key_entry]
        self.passwords.values.pop(key_entry)
        with self.assertRaises(SettingsTransferError):
            self.store()
        self.passwords.values[key_entry] = Fernet.generate_key().decode()
        with self.assertRaises(SettingsTransferError):
            self.store()
        self.passwords.values[key_entry] = original_key
        for plaintext in (b"not-json", b"[]", b"\xff"):
            with self.subTest(plaintext=plaintext):
                malformed = Fernet(
                    configuration_fernet_key(original_key)
                ).encrypt(plaintext)
                self.path.write_bytes(malformed)
                self.passwords.values[
                    "swiftGuard-hash", CONFIGURATION_ACCOUNT
                ] = hashlib.blake2b(
                    malformed, person=b"swiftGuard-2024"
                ).hexdigest()
                with self.assertRaises(SettingsTransferError):
                    self.store()
        self.assertEqual(self.passwords.writes, FIRST_WRITES)
        self.assertNotEqual(self.path.read_bytes(), ciphertext)

    def test_bad_anchor_is_detected_before_decryption(self) -> None:
        """
        Report integrity failure before attempting decryption.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(sensors={**store.preferences.sensors, "USB": False})
        self.path.write_bytes(self.path.read_bytes()[:-1] + b"!")
        with self.assertRaises(ConfigurationIntegrityError):
            read_settings(self.path, self.passwords)

    def test_symlink_and_missing_file_with_keys_are_rejected(self) -> None:
        """
        Do not follow symlinks or initialize over missing keyed data.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(sensors={**store.preferences.sensors, "USB": False})
        alias = self.root / "alias.enc"
        alias.symlink_to(self.path)
        with self.assertRaises(OSError):
            read_settings(alias, self.passwords)
        self.path.unlink()
        with self.assertRaises(SettingsTransferError):
            self.store()
        self.assertEqual(self.passwords.writes, FIRST_WRITES)

    def test_competing_writers_and_deleted_configuration_fail_closed(
        self,
    ) -> None:
        """
        Reject stale writers and missing files without resetting keys.

        :return: None.
        :rtype: None
        """

        first = self.store()
        first.update(sensors={**first.preferences.sensors, "USB": False})
        second = self.store()
        first.update(sensors={**first.preferences.sensors, "Wi-Fi": True})
        ciphertext = self.path.read_bytes()
        with self.assertRaises(SettingsTransferError):
            second.update(
                sensors={**second.preferences.sensors, "Bluetooth": True}
            )
        self.assertEqual(self.path.read_bytes(), ciphertext)
        self.path.unlink()
        with self.assertRaises(SettingsTransferError):
            self.store()

    def test_anchor_write_failure_blocks_reopen_without_reset(self) -> None:
        """
        Surface interrupted file and Keychain writes without resetting.

        :return: None.
        :rtype: None
        """

        store = self.store()
        store.update(sensors={**store.preferences.sensors, "USB": False})
        store = self.store()
        original = store.preferences
        with (
            patch.object(
                self.passwords,
                "set_password",
                side_effect=SettingsTransferError("fixture Keychain failure"),
            ),
            self.assertRaises(SettingsTransferError),
        ):
            store.update(sensors={**original.sensors, "Bluetooth": True})
        self.assertEqual(store.preferences, original)
        self.assertTrue(store.failed)
        self.assertTrue(self.path.exists())
        with self.assertRaises(SettingsTransferError):
            self.store()

    def test_failed_save_does_not_publish_model_or_approval_changes(
        self,
    ) -> None:
        """
        Keep model state unchanged when settings cannot be committed.

        :return: None.
        :rtype: None
        """

        store = self.store()
        model = ProtectionModel(configuration_store=store)
        self.addCleanup(model.close)
        device = usb_devices(snapshot())[0]
        model.devices[device.name] = device
        failures: list[str] = []
        model.configuration_failed.connect(failures.append)
        with patch.object(
            store, "write", side_effect=OSError("fixture failure")
        ):
            model.set_sensor("USB", False)
            model.set_trusted(device.name, True)
        self.assertTrue(model.sensors["USB"])
        self.assertNotIn(device.name, model.trusted)
        self.assertEqual(model.events, [])
        self.assertEqual(len(failures), 2)
        self.assertTrue(store.failed)

    def test_live_development_does_not_seed_fixture_approvals(self) -> None:
        """
        Keep simulation separate from live devices and saved approvals.

        :return: None.
        :rtype: None
        """

        store = self.store()
        model = ProtectionModel(
            simulation_enabled=True, configuration_store=store
        )
        self.addCleanup(model.close)
        self.assertEqual(model.devices, {})
        self.assertEqual(model.events, [])
        model.enable_usb_observation()
        model.apply_usb_snapshot(usb_devices(snapshot()))
        live = dict(model.devices)
        model.simulate("trusted_usb")
        for key, device in live.items():
            self.assertEqual(model.devices[key], device)
        model.apply_usb_snapshot(usb_devices(snapshot()))
        self.assertTrue(model.devices["DataTraveler"].connected)
        model.set_trusted("Demo Device", True)
        self.assertEqual(store.preferences.approvals, ())
        self.assertEqual(self.passwords.writes, [])


if __name__ == "__main__":
    unittest.main()
