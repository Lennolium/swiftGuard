#!/usr/bin/env python3

"""
storage/preferences.py: Typed current settings and device
approvals.

Decode current UI preferences and authorize observed devices by
structured attributes, never by displayed labels or event-history rows.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import copy
from dataclasses import dataclass, field, replace

from core.platform.shortcut import (
    shortcut_parts as shortcut_parts,  # noqa: PLC0414 -- Compatibility.
)
from core.protection.model import (
    Device,
    Rule,
    current_response_action,
    default_sensors,
)
from core.protection.model import (
    DeviceIdentity as DeviceIdentity,  # noqa: PLC0414 -- Compatibility.
)
from core.storage.device_approvals import (
    approval_record,
    approved_device,
    same_approval,
)
from core.storage.preference_sections import (
    _decode_forgotten,
    _decode_shred,
    _decode_state,
)
from core.storage.preference_values import (
    boolean,
    countdown_volume,
    hotkey,
    object_map,
    string,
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

# Frozen keys emitted by the v1.0.0 and v1.0.1 settings encoders.
_RELEASE_1_FIELDS = {
    "": frozenset(
        {
            "version",
            "sensors",
            "rule",
            "approvals",
            "dead_man_switches",
            "forgotten_device_rows",
            "appearance",
            "language",
            "require_auth",
            "require_access_auth",
            "require_critical_auth",
            "touch_id",
            "countdown_sound",
            "countdown_volume",
            "check_updates",
            "last_update_check",
            "armed",
            "setup_completed",
            "hotkey_defuse",
            "hotkey_pause",
            "smtp",
            "shred",
        }
    ),
    "sensors": frozenset({"USB", "Bluetooth", "Wi-Fi", "Power"}),
    "rule": frozenset({"action", "email", "grace_seconds", "webcam"}),
    "smtp": frozenset(
        {
            "smtp_host",
            "smtp_port",
            "smtp_security",
            "smtp_user",
            "smtp_password",
            "email_sender",
            "email_recipients",
        }
    ),
    "shred": frozenset(
        {
            "shred_enabled",
            "shred_paths",
            "shred_force",
            "access_notice_hidden",
            "access_notice_seen",
        }
    ),
}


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


def _add_release_defaults(
    saved: dict[str, object],
    defaults: dict[str, object],
) -> dict[str, object]:
    """
    Fill only fields introduced after the published schema-1 releases.

    :param saved: Existing schema-1 settings.
    :type saved: dict[str, object]
    :param defaults: Encoded defaults for the current release.
    :type defaults: dict[str, object]
    :return: Settings with defaults for newly introduced fields.
    :rtype: dict[str, object]
    """

    result = dict(saved)
    for key in defaults.keys() - _RELEASE_1_FIELDS[""]:
        if key not in result:
            result[key] = copy.deepcopy(defaults[key])
    for section in ("sensors", "rule", "smtp", "shred"):
        default_value = defaults.get(section)
        if not isinstance(default_value, dict):
            continue
        additions = default_value.keys() - _RELEASE_1_FIELDS[section]
        if not additions:
            continue
        if section not in result:
            if section != "shred":
                continue
            result[section] = {}
        saved_value = result[section]
        if isinstance(saved_value, dict):
            updated = dict(saved_value)
            for key in additions:
                if key not in updated:
                    updated[key] = copy.deepcopy(default_value[key])
            result[section] = updated
    return result


def _decode_sections(
    new: dict[str, object],
    defaults: Preferences,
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
    new = _add_release_defaults(
        object_map(document["Redesign"]), encode_preferences(defaults)
    )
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
