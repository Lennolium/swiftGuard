#!/usr/bin/env python3

"""
storage/preferences.py: Typed current settings and device
approvals.

Decode current UI preferences and authorize observed devices by
structured attributes, never by displayed labels or event-history rows.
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
from dataclasses import dataclass, field, replace

from core.platform.shortcut import shortcut_parts
from core.protection.model import (
    Device,
    DeviceIdentity,
    Rule,
    current_response_action,
    default_sensors,
)

SMTP_FIELDS = (
    "smtp_host",
    "smtp_port",
    "smtp_security",
    "smtp_user",
    "smtp_password",
    "email_sender",
    "email_recipients",
)


def same_approval(
    first: DeviceIdentity | None, second: DeviceIdentity | None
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


@dataclass(frozen=True)
class Preferences:
    """
    Hold typed editable preferences and remembered approved devices.

    :param sensors: Monitoring selection.
    :type sensors: dict[str, bool]
    :param rule: Unified response selection, not response execution.
    :type rule: Rule
    :param approvals: Disconnected rows with structured authorizations.
    :type approvals: tuple[Device, ...]
    :param dead_man_switches: Remembered disconnect-alarm identities.
    :type dead_man_switches: tuple[Device, ...]
    :param forgotten_device_rows: Hidden disconnected row labels only.
    :type forgotten_device_rows: tuple[str, ...]
    :param appearance: Appearance mode.
    :type appearance: str
    :param language: Language mode.
    :type language: str
    :param require_auth: Authenticate defusal, pause and sensor
        deactivation.
    :type require_auth: bool
    :param require_access_auth: Authenticate app opening and exit.
    :type require_access_auth: bool
    :param require_critical_auth: Protect response and device edits.
    :type require_critical_auth: bool
    :param touch_id: Allow biometrics when available.
    :type touch_id: bool
    :param countdown_sound: Enable optional escalating countdown audio.
    :type countdown_sound: bool
    :param countdown_volume: Temporary output volume in percent, or None
        to leave the system volume unchanged.
    :type countdown_volume: int or None
    :param check_updates: Allow automatic weekly GitHub release checks.
    :type check_updates: bool
    :param last_update_check: UTC seconds of the latest update attempt.
    :type last_update_check: int
    :param hotkey_defuse: Canonical global defusal shortcut, or empty.
    :type hotkey_defuse: str
    :param hotkey_pause: Canonical global protection toggle, or empty.
    :type hotkey_pause: str
    :param smtp: Complete editable SMTP fields.
    :type smtp: dict[str, str]
    :param shred_enabled: Select future shredding without executing it.
    :type shred_enabled: bool
    :param shred_paths: Files and folders selected for future deletion.
    :type shred_paths: tuple[str, ...]
    :param shred_force: Permit bounded forced closure of user apps.
    :type shred_force: bool
    :param shred_access_notice_hidden: Hide the access guidance.
    :type shred_access_notice_hidden: bool
    :param shred_access_notice_seen: Initial guidance was acknowledged.
    :type shred_access_notice_seen: bool
    :param armed: Whether future incidents are enabled.
    :type armed: bool
    :param setup_completed: Whether initial review was finished.
    :type setup_completed: bool
    """

    sensors: dict[str, bool] = field(default_factory=default_sensors)
    rule: Rule = field(default_factory=Rule)
    approvals: tuple[Device, ...] = ()
    dead_man_switches: tuple[Device, ...] = ()
    forgotten_device_rows: tuple[str, ...] = ()
    appearance: str = "system"
    language: str = "system"
    require_auth: bool = False
    require_access_auth: bool = False
    require_critical_auth: bool = False
    touch_id: bool = False
    countdown_sound: bool = True
    countdown_volume: int | None = None
    check_updates: bool = False
    last_update_check: int = 0
    hotkey_defuse: str = ""
    hotkey_pause: str = ""
    shred_enabled: bool = False
    shred_paths: tuple[str, ...] = ()
    shred_force: bool = False
    shred_access_notice_hidden: bool = False
    shred_access_notice_seen: bool = False
    armed: bool = True
    setup_completed: bool = True
    smtp: dict[str, str] = field(
        default_factory=lambda: {
            **dict.fromkeys(SMTP_FIELDS, ""),
            "smtp_port": "587",
            "smtp_security": "STARTTLS",
        }
    )


def object_map(value: object) -> dict[str, object]:
    """
    Validate a JSON object without accepting nonstring keys.

    :param value: Decoded JSON value.
    :type value: object
    :return: Validated mapping.
    :rtype: dict[str, object]
    :raises ValueError: If the value is not a string-keyed mapping.
    """

    if not isinstance(value, dict) or any(
        not isinstance(key, str) for key in value
    ):
        raise ValueError("Settings section must be a JSON object")
    return dict(value)


def string(value: object) -> str:
    """
    Require a string setting, keeping empty strings distinct.

    :param value: Decoded value.
    :type value: object
    :return: Validated string.
    :rtype: str
    :raises ValueError: If the value is not a string.
    """

    if not isinstance(value, str):
        raise TypeError("Settings field must be a string")
    return value


def boolean(value: object) -> bool:
    """
    Require an actual boolean, not a truthy string or integer.

    :param value: Decoded value.
    :type value: object
    :return: Validated boolean.
    :rtype: bool
    :raises ValueError: If the value is not a boolean.
    """

    if type(value) is not bool:
        raise ValueError("Settings field must be a boolean")
    return value


def countdown_volume(value: object) -> int | None:
    """
    Validate an optional countdown output volume percentage.

    :param value: Decoded setting.
    :return: Percentage from zero to 100, or None to keep system volume.
    :rtype: int or None
    :raises ValueError: If the value is invalid.
    """

    if value is None:
        return None
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 0 <= value <= 100
    ):
        raise ValueError("Invalid countdown volume")
    return value


def hotkey(value: object) -> str:
    """
    Validate an optional canonical physical shortcut.

    :param value: Decoded shortcut value.
    :type value: object
    :return: Validated shortcut, or an empty string when disabled.
    :rtype: str
    :raises ValueError: If the shortcut is not supported.
    """

    shortcut = string(value)
    if shortcut:
        shortcut_parts(shortcut)
    return shortcut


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


def _decode_shred(
    extension: dict[str, object],
) -> tuple[dict[str, object], tuple[str, ...], bool, bool]:
    """
    Decode shredding fields used before the remaining preferences.

    :param extension: Current preferences section.
    :type extension: dict[str, object]
    :return: Raw section, paths, enabled flag and force flag.
    :rtype: tuple[dict[str, object], tuple[str, ...], bool, bool]
    """

    shred = object_map(extension.get("shred", {}))
    paths = shred.get("shred_paths", [])
    if not isinstance(paths, list):
        raise TypeError("Shredding paths must be a list")
    shred_paths = tuple(string(path) for path in paths)
    if any(not path or "\x00" in path for path in shred_paths):
        raise ValueError("Invalid shredding path")
    shred_enabled = boolean(shred.get("shred_enabled", False))
    shred_force = boolean(shred.get("shred_force", False))
    return shred, shred_paths, shred_enabled, shred_force


def _decode_forgotten(new: dict[str, object]) -> tuple[str, ...]:
    """
    Validate and normalize forgotten presentation rows.

    :param new: Current preferences section.
    :type new: dict[str, object]
    :return: Sorted unique row names.
    :rtype: tuple[str, ...]
    """

    forgotten = new.get("forgotten_device_rows", [])
    if not isinstance(forgotten, list):
        raise TypeError("Forgotten device rows must be a list")
    forgotten_rows = tuple(sorted({string(name) for name in forgotten}))
    if any(not name or "\x00" in name for name in forgotten_rows):
        raise ValueError("Invalid forgotten device row")
    return forgotten_rows


def _decode_sections(
    new: dict[str, object], defaults: Preferences
) -> tuple[dict[str, object], dict[str, object], int, dict[str, object]]:
    """
    Validate schema, sensor, rule and SMTP section structure.

    :param new: Current preferences section.
    :type new: dict[str, object]
    :param defaults: Defaults defining the required sensor set.
    :type defaults: Preferences
    :return: Sensors, rule, defuse period and SMTP fields.
    :rtype: tuple[dict[str, object], dict[str, object], int,
        dict[str, object]]
    """

    if type(new.get("version")) is not int or new["version"] != 1:
        raise ValueError("Unsupported preferences schema")
    sensors = object_map(new["sensors"])
    if set(sensors) != set(defaults.sensors):
        raise ValueError("Incomplete sensor configuration")
    rule = object_map(new["rule"])
    seconds = rule["grace_seconds"]
    if type(seconds) is not int:
        raise ValueError("Invalid defuse period")
    smtp_fields = object_map(new["smtp"])
    if set(smtp_fields) != set(SMTP_FIELDS):
        raise ValueError("Incomplete SMTP configuration")
    if smtp_fields["smtp_security"] not in (
        "TLS",
        "STARTTLS",
        "No encryption",
    ):
        raise ValueError("Unsupported SMTP encryption mode")
    return sensors, rule, seconds, smtp_fields


def _decode_approvals(
    new: dict[str, object],
) -> tuple[tuple[Device, ...], tuple[Device, ...]]:
    """
    Validate approvals and mutually exclusive dead-man switches.

    :param new: Current preferences section.
    :type new: dict[str, object]
    :return: Approved devices followed by dead-man switches.
    :rtype: tuple[tuple[Device, ...], tuple[Device, ...]]
    """

    approvals = new["approvals"]
    if not isinstance(approvals, list):
        raise TypeError("Approvals must be a list")
    switches = new.get("dead_man_switches", [])
    if not isinstance(switches, list):
        raise TypeError("Dead-man switches must be a list")
    selected_switches = tuple(approved_device(value) for value in switches)
    selected_approvals = tuple(approved_device(value) for value in approvals)
    if any(
        same_approval(switch.identity, approved.identity)
        for switch in selected_switches
        for approved in selected_approvals
    ):
        raise ValueError("Dead-man switch and approval are exclusive")
    return selected_approvals, selected_switches


def _decode_state(
    new: dict[str, object],
) -> tuple[int, bool, bool, int | None]:
    """
    Validate update time, setup consent, arming and countdown volume.

    :param new: Current preferences section.
    :type new: dict[str, object]
    :return: Update time, setup state, armed state and volume.
    :rtype: tuple[int, bool, bool, int or None]
    """

    last_update_check = new.get("last_update_check", 0)
    if type(last_update_check) is not int or last_update_check < 0:
        raise ValueError("Invalid update check time")
    setup_completed = boolean(new.get("setup_completed", True))
    armed = boolean(new.get("armed", True))
    if armed and not setup_completed:
        raise ValueError("Protection cannot be enabled before setup")
    volume = countdown_volume(new.get("countdown_volume"))
    if volume is not None and (volume == 0 or volume % 10):
        volume = None
    return last_update_check, setup_completed, armed, volume


def decode_preferences(document: dict[str, object]) -> Preferences:
    """
    Decode the current schema or defaults for a new empty document.

    :param document: Complete authenticated configuration document.
    :type document: dict[str, object]
    :return: Typed preferences.
    :rtype: Preferences
    :raises ValueError: If the document uses an unsupported schema or
        security-sensitive fields are malformed.
    :raises KeyError: If required schema fields are absent.
    """

    defaults = Preferences()
    if not document:
        return replace(defaults, armed=False, setup_completed=False)
    if "Redesign" not in document:
        raise ValueError("Unsupported settings schema")
    new = object_map(document["Redesign"])
    shred, shred_paths, shred_enabled, shred_force = _decode_shred(new)
    forgotten_rows = _decode_forgotten(new)
    sensors, rule, seconds, smtp_fields = _decode_sections(new, defaults)
    selected_approvals, selected_switches = _decode_approvals(new)
    last_update_check, setup_completed, armed, volume = _decode_state(new)
    return Preferences(
        sensors={key: boolean(value) for key, value in sensors.items()},
        rule=Rule(
            action=current_response_action(string(rule["action"])),
            email=boolean(rule["email"]),
            grace_seconds=seconds,
            webcam=boolean(rule["webcam"]),
        ),
        approvals=selected_approvals,
        dead_man_switches=selected_switches,
        forgotten_device_rows=forgotten_rows,
        appearance=string(new["appearance"]),
        language=string(new["language"]),
        require_auth=boolean(new["require_auth"]),
        require_access_auth=boolean(new.get("require_access_auth", False)),
        require_critical_auth=boolean(new.get("require_critical_auth", False)),
        touch_id=boolean(new["touch_id"]),
        countdown_sound=boolean(new.get("countdown_sound", False)),
        countdown_volume=volume,
        check_updates=boolean(new.get("check_updates", False)),
        last_update_check=last_update_check,
        hotkey_defuse=hotkey(new.get("hotkey_defuse", "")),
        hotkey_pause=hotkey(new.get("hotkey_pause", "")),
        smtp={key: string(value) for key, value in smtp_fields.items()},
        shred_enabled=shred_enabled,
        shred_paths=shred_paths,
        shred_force=shred_force,
        shred_access_notice_hidden=boolean(
            shred.get("access_notice_hidden", False)
        ),
        shred_access_notice_seen=boolean(
            shred.get("access_notice_seen", False)
        ),
        armed=armed,
        setup_completed=setup_completed,
    )


def encode_preferences(preferences: Preferences) -> dict[str, object]:
    """
    Encode only editable fields in a versioned extension section.

    :param preferences: Current typed settings.
    :type preferences: Preferences
    :return: JSON-compatible extension document.
    :rtype: dict[str, object]
    """

    return {
        "version": 1,
        "sensors": preferences.sensors,
        "rule": {
            "action": preferences.rule.action,
            "email": preferences.rule.email,
            "grace_seconds": preferences.rule.grace_seconds,
            "webcam": preferences.rule.webcam,
        },
        "approvals": [
            approval_record(device) for device in preferences.approvals
        ],
        "dead_man_switches": [
            approval_record(device) for device in preferences.dead_man_switches
        ],
        "forgotten_device_rows": list(preferences.forgotten_device_rows),
        "appearance": preferences.appearance,
        "language": preferences.language,
        "require_auth": preferences.require_auth,
        "require_access_auth": preferences.require_access_auth,
        "require_critical_auth": preferences.require_critical_auth,
        "touch_id": preferences.touch_id,
        "countdown_sound": preferences.countdown_sound,
        "countdown_volume": countdown_volume(preferences.countdown_volume),
        "check_updates": preferences.check_updates,
        "last_update_check": preferences.last_update_check,
        "armed": preferences.armed,
        "setup_completed": preferences.setup_completed,
        "hotkey_defuse": hotkey(preferences.hotkey_defuse),
        "hotkey_pause": hotkey(preferences.hotkey_pause),
        "smtp": preferences.smtp,
        "shred": {
            "shred_enabled": preferences.shred_enabled,
            "shred_paths": list(preferences.shred_paths),
            "shred_force": preferences.shred_force,
            "access_notice_hidden": preferences.shred_access_notice_hidden,
            "access_notice_seen": preferences.shred_access_notice_seen,
        },
    }
