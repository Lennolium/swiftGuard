#!/usr/bin/env python3

"""
protection/model.py: Model protection state with bounded local
event history.

Represent observed areas, authenticated device approvals, and response
preferences. Emit Qt signals for presentation updates without executing
real alarm actions.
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
import logging
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TypedDict, Unpack

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot

from core.config import MAX_EVENTS, MAX_GROUP_CHANGES
from core.platform.authentication import AuthenticationService
from core.protection.incident import (
    Incident,
    IncidentLifecycle,
    ResponseRequest,
    Transition,
)
from core.protection.responses import ResponseResult
from core.protection.usb_names import usb_display_name
from core.storage.event_store import HISTORY_ERRORS, EventStore
from core.storage.history_writer import HistoryWrite, HistoryWriter
from development import SimulationKind
from development.simulation import simulate as simulate_fixture

if TYPE_CHECKING:
    from core.protection.monitor import (
        BluetoothSnapshot,
        PowerSnapshot,
        WiFiInterface,
    )
    from core.storage.integrity import ConfigurationIntegrityMonitor
    from core.storage.settings import ConfigurationStore

    QT_TRANSLATE_NOOP: Callable[[str, str], str]
else:
    from PySide6.QtCore import QT_TRANSLATE_NOOP

LOGGER = logging.getLogger(__name__)


def default_sensors() -> dict[str, bool]:
    """
    Enable only USB monitoring for a new configuration.

    :return: Independent default sensor selection.
    :rtype: dict[str, bool]
    """

    return {
        "USB": True,
        "Bluetooth": False,
        QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi"): False,
        QT_TRANSLATE_NOOP("swiftGuard", "Power"): False,
    }


class RuleChanges(TypedDict, total=False):
    """
    Describe optional replacement values for each protection rule field.
    """

    name: str
    sensor: str
    trigger: str
    condition: str
    action: str
    email: bool
    grace_seconds: int
    webcam: bool


@dataclass(frozen=True)
class Event:
    """
    Store an immutable event and the protection context captured with
    it.

    :param time: Event creation time.
    :type time: datetime
    :param title: Canonical event title.
    :type title: str
    :param detail: Additional canonical description.
    :type detail: str
    :param sensor: Sensor identity or the system category.
    :type sensor: str
    :param result: Recorded outcome or settings summary.
    :type result: str
    :param alert: Whether the event represents an incident or response.
    :type alert: bool
    :param rule: Protection rule snapshot, if applicable.
    :type rule: Rule or None
    :param armed: Protection state at creation, if known.
    :type armed: bool or None
    :param monitored: Sensor monitoring state at creation, if known.
    :type monitored: bool or None
    :param device: Associated device identity, if any.
    :type device: str or None
    :param category: Settings category used to group editing bursts.
    :type category: str or None
    :param end_time: Most recent change time for a grouped settings
        event.
    :type end_time: datetime or None
    :param changes: Timestamped field names and values for grouped
        edits.
    :type changes: tuple[tuple[datetime, str, str], ...]
    """

    time: datetime
    title: str
    detail: str
    sensor: str
    result: str
    alert: bool = False
    rule: Rule | None = None
    armed: bool | None = None
    monitored: bool | None = None
    device: str | None = None
    category: str | None = None
    end_time: datetime | None = None
    changes: tuple[tuple[datetime, str, str], ...] = ()


def current_response_action(action: str) -> str:
    """
    Normalize retired selections without changing historical snapshots.

    :param action: Saved or explicitly edited response selection.
    :type action: str
    :return: Current response name using the helper's existing command.
    :rtype: str
    """

    if action == "Sleep":
        LOGGER.warning(
            "Retired Sleep selection migrated to Hibernate "
            "(helper uses pmset sleepnow)"
        )
        return "Hibernate"
    if action == "Lock screen":
        LOGGER.warning(
            "Unsupported Lock screen selection migrated to Log only; "
            "no power action enabled automatically"
        )
        return "Log only"
    return action


@dataclass(frozen=True)
class Rule:
    """
    Define an immutable trigger and its selected protection responses.

    :param name: Canonical rule name.
    :type name: str
    :param sensor: Sensor identity matched by the rule.
    :type sensor: str
    :param trigger: Canonical trigger description.
    :type trigger: str
    :param condition: Approval condition checked before raising an
        incident.
    :type condition: str
    :param action: Primary response for real or simulated incidents.
    :type action: str
    :param email: Whether email is selected as an additional response.
    :type email: bool
    :param grace_seconds: Integer defuse period from zero to 120
        seconds.
    :type grace_seconds: int
    :param webcam: Whether a webcam photo is selected as an additional
        response.
    :type webcam: bool
    """

    name: str = QT_TRANSLATE_NOOP("swiftGuard", "Unknown USB device")
    sensor: str = "USB"
    trigger: str = QT_TRANSLATE_NOOP("swiftGuard", "Device connected")
    condition: str = QT_TRANSLATE_NOOP("swiftGuard", "No matching approval")
    action: str = QT_TRANSLATE_NOOP("swiftGuard", "Hibernate")
    email: bool = False
    grace_seconds: int = 15
    webcam: bool = False

    def __post_init__(self) -> None:
        """
        Reject defuse periods that are not integers between zero and
        120.

        :raises ValueError: If the defuse period is invalid, including
            booleans.
        :return: None.
        :rtype: None
        """

        if (
            type(self.grace_seconds) is not int
            or not 0 <= self.grace_seconds <= 120
        ):
            raise ValueError("Defuse period must be between 0 and 120 seconds")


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


class ProtectionModel(QObject):
    """
    Maintain temporary UI-facing protection state and bounded event
    snapshots.
    """

    changed = Signal()
    event_added = Signal()
    countdown_changed = Signal()
    sensor_changed = Signal(str, bool)
    protection_enabled = Signal()
    configuration_failed = Signal(str)
    notification_requested = Signal(object, bool)
    local_response_requested = Signal(object)
    authentication_failed = Signal()
    shutdown_authorized = Signal()
    access_authorized = Signal()
    history_failed = Signal(str)

    def __init__(
        self,
        unified_reactions: bool = False,
        database_path: str | Path | None = None,
        *,
        seed_demo: bool = False,
        simulation_enabled: bool = False,
        configuration_store: ConfigurationStore | None = None,
        history_key: bytes | None = None,
    ) -> None:
        """
        Load retained history without resuming old incidents.

        :param unified_reactions: Apply responses across sensors and
            group settings edits instead of logging individual rule
            changes.
        :type unified_reactions: bool
        :param database_path: Local SQLite history path. ``None`` uses
            isolated in-memory storage.
        :type database_path: str or Path or None
        :param seed_demo: Explicitly seed developer/test-only synthetic
            devices and initial history, and enable simulated events.
            Existing history is never reseeded.
        :type seed_demo: bool
        :param simulation_enabled: Enable developer simulations without
            populating synthetic inventory or history at startup.
        :type simulation_enabled: bool
        :param configuration_store: Verified encrypted settings service.
        :type configuration_store: ConfigurationStore or None
        :param history_key: Explicit key for isolated storage tests.
        :type history_key: bytes or None
        :return: None.
        :rtype: None.
        """

        super().__init__()
        self._event_ids: list[int] = []
        self.unified_reactions = unified_reactions
        self.seed_demo = seed_demo
        self.simulation_enabled = seed_demo or simulation_enabled
        self.simulation_devices: set[str] = set()
        self.configuration_store = configuration_store
        storage_key = None
        if database_path is not None:
            storage_key = (
                configuration_store.history_key
                if configuration_store is not None
                else history_key
            )
        self.authentication = AuthenticationService(self)
        self.require_auth = False
        self.require_access_auth = False
        self.require_critical_auth = False
        self.touch_id = False
        self.configuration_error = ""
        self.history_error = ""
        self.local_response: ResponseResult | None = None
        self._closed = False
        self._toggle_origin: tuple[bool, int] | None = None
        self._sensor_change: tuple[str, bool, bool, int, bool, bool] | None = (
            None
        )
        self._sensor_revision = 0
        self._armed_revision = 0
        self.observed_sensors: set[str] = set()
        self.observation_baselines: set[str] = set()
        self.observation_failures: set[str] = set()
        self.observation_messages: dict[str, str] = {}
        self.wifi_state: tuple[WiFiInterface, ...] | None = None
        self.power_state: PowerSnapshot | None = None
        self.bluetooth_enabled: bool | None = None
        self.armed = True
        self.setup_required = False
        self._integrity_unacknowledged = False
        self.event_revision = 0
        self.sensors: dict[str, bool] = default_sensors()
        self.trusted: set[str] = set()
        self.dead_man_switches: set[str] = set()
        self.devices: dict[str, Device] = {}
        self.rule: Rule = Rule()
        self.events: list[Event] = []
        self.incidents = IncidentLifecycle(
            self.authentication,
            self._authentication_required,
            self._touch_id_allowed,
            self._record_incident_transition,
            self,
        )
        self.incidents.countdown_changed.connect(self.countdown_changed)
        self.incidents.authentication_failed.connect(
            self.authentication_failed
        )
        self.incidents.shutdown_authorized.connect(self.shutdown_authorized)
        self.incidents.access_authorized.connect(self.access_authorized)
        self.incidents.protection_toggle_authorized.connect(
            self._apply_authorized_toggle
        )
        self.incidents.sensor_change_authorized.connect(
            self._apply_authorized_sensor
        )
        self.incidents.acknowledged.connect(self._incident_acknowledged)
        self.incidents.response_requested.connect(self._notify_incident)
        history: list[tuple[int, Event]] = []
        identity = None
        seed_history = False
        try:
            seed_history = seed_demo and (
                database_path is None or not Path(database_path).exists()
            )
            with closing(
                EventStore(
                    database_path,
                    encryption_key=storage_key,
                    enforce_age=database_path is not None,
                )
            ) as event_store:
                history = event_store.recover_pending()
                identity = event_store.identity
        except HISTORY_ERRORS as error:
            if database_path is None:
                raise
            self._history_failed(type(error).__name__)
        self._event_ids = [identifier for identifier, _ in history]
        self.events = [event for _, event in history]
        self.history_writer = HistoryWriter(
            database_path,
            history,
            encryption_key=storage_key,
            identity=identity,
        )
        self.history_writer.failed.connect(
            self._history_failed, Qt.ConnectionType.QueuedConnection
        )
        self.history_writer.committed.connect(
            self._history_committed, Qt.ConnectionType.QueuedConnection
        )
        self._next_event_id = max(self._event_ids, default=0) + 1
        self.history_writer.start(unavailable=bool(self.history_error))
        if configuration_store is not None:
            self.armed = configuration_store.preferences.armed
            self.setup_required = (
                not configuration_store.preferences.setup_completed
            )
            self.sensors.update(configuration_store.preferences.sensors)
            self.rule = configuration_store.preferences.rule
            for device in configuration_store.preferences.approvals:
                self.devices[device.name] = device
                self.trusted.add(device.name)
            for device in configuration_store.preferences.dead_man_switches:
                self.devices[device.name] = device
                self.dead_man_switches.add(device.name)
                self.trusted.discard(device.name)
        if seed_demo:
            from development.fixtures import seed_demo_state

            seed_demo_state(
                self,
                seed_history=seed_history
                and not self.events
                and not self.history_error,
            )
        self.integrity_monitor: ConfigurationIntegrityMonitor | None = None
        if configuration_store is not None:
            from core.storage.integrity import ConfigurationIntegrityMonitor

            self.integrity_monitor = ConfigurationIntegrityMonitor(
                configuration_store, self
            )
            self.integrity_monitor.failed.connect(
                self.configuration_integrity_failed
            )

    def configuration_integrity_failed(self) -> None:
        """
        Keep verified protection running and expose a latched failure.

        Never reset settings, trust modified bytes or execute
        destructive responses because configuration verification failed.

        :return: None.
        :rtype: None
        """

        self.configuration_error = QT_TRANSLATE_NOOP(
            "swiftGuard",
            "Configuration verification failed. Changes are blocked; "
            "protection continues with the last verified settings.",
        )
        self._integrity_unacknowledged = True
        self.configuration_failed.emit(self.configuration_error)
        self.add_event(
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Configuration verification failed"
            ),
            self.configuration_error,
            result=QT_TRANSLATE_NOOP("swiftGuard", "Changes blocked"),
            alert=True,
        )

    def _persist_event(self, event: Event, index: int | None = None) -> None:
        """
        Publish live history and queue storage independently.

        :param event: Snapshot to append or replace.
        :type event: Event
        :param index: Existing settings row index, or append when
            absent.
        :type index: int or None
        :return: None.
        :rtype: None
        """

        if index is None:
            identifier = self._next_event_id
            self._next_event_id += 1
        else:
            identifier = self._event_ids[index]
        write = HistoryWrite(
            identifier, event, self.active_event if self.alarm else None
        )
        if write.event_charge is None:
            event = Event(
                event.time,
                QT_TRANSLATE_NOOP("swiftGuard", "History not saved"),
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "Event exceeds the history text limit."
                ),
                "System",
                "",
                alert=True,
            )
        if index is None:
            self._event_ids.append(identifier)
            self.events.append(event)
        else:
            self.events[index] = event
        self.history_writer.submit(write)
        if len(self.events) > MAX_EVENTS:
            overflow = len(self.events) - MAX_EVENTS
            del self._event_ids[:overflow]
            del self.events[:overflow]
            self.event_revision += 1

    @Slot(str)
    def _history_failed(self, reason: str) -> None:
        """
        Latch visible history failure without stopping live protection.

        :param reason: Sanitized worker failure category.
        :type reason: str
        :return: None.
        :rtype: None
        """

        if self._closed or self.history_error:
            return
        LOGGER.error(f"Live history incomplete: reason={reason}")
        self.history_error = QT_TRANSLATE_NOOP(
            "swiftGuard",
            "History could not be saved. Protection remains active; "
            "some events may be missing after restart.",
        )
        self.history_failed.emit(self.history_error)

    @Slot(int, object)
    def _history_committed(
        self, identifier: int, removed: tuple[tuple[int, Event], ...]
    ) -> None:
        """
        Reconcile durable pruning without replacing live snapshots.

        :param identifier: Logical identity of the committed row.
        :type identifier: int
        :param removed: Identities and snapshots pruned by storage.
        :type removed: tuple[tuple[int, Event], ...]
        :return: None.
        :rtype: None
        """

        del identifier
        if self._closed:
            return
        if removed:
            removed_events = dict(removed)
            retained = [
                (identifier, snapshot)
                for identifier, snapshot in zip(
                    self._event_ids, self.events, strict=True
                )
                if removed_events.get(identifier) != snapshot
            ]
            self._event_ids = [identifier for identifier, _ in retained]
            self.events[:] = [snapshot for _, snapshot in retained]
            self.event_revision += 1
            self.changed.emit()

    def close(self) -> None:
        """
        Stop timers and close history without inventing an incident
        outcome.

        Queued history drains best-effort outside the UI thread.
        Only committed pending incidents can be recovered on restart.

        :return: None.
        :rtype: None
        """

        if self._closed:
            return
        self._closed = True
        self.incidents.close()
        if self.integrity_monitor is not None:
            self.integrity_monitor.stop()
        self.history_writer.close()

    @property
    def alarm(self) -> bool:
        """
        Expose the lifecycle's active countdown for UI and observation.

        :return: Whether an incident is awaiting expiry or defusal.
        :rtype: bool
        """

        return self.incidents.active

    @property
    def countdown(self) -> int:
        """
        Read the remaining seconds from the sole countdown owner.

        :return: Nonnegative seconds remaining.
        :rtype: int
        """

        return self.incidents.remaining

    @property
    def outcome(self) -> Literal["critical", "defused"] | None:
        """
        Expose the visible incident outcome without duplicating state.

        :return: Expired or defused outcome until acknowledgement.
        :rtype: Literal["critical", "defused"] or None
        """

        return self.incidents.outcome

    @property
    def response_unacknowledged(self) -> bool:
        """
        Combine incident and integrity notice visibility.

        :return: Whether a persistent notice needs acknowledgement.
        :rtype: bool
        """

        return (
            self._integrity_unacknowledged
            or self.incidents.response_unacknowledged
        )

    @property
    def active_rule(self) -> Rule:
        """
        Read the captured rule, or the current rule before any incident.

        :return: Immutable selected protection rule.
        :rtype: Rule
        """

        current = self.incidents.current
        return current.rule if current is not None else self.rule

    @property
    def active_device(self) -> str | None:
        """
        Read the original incident device without following later edits.

        :return: Triggering device identity, if present.
        :rtype: str or None
        """

        event = self.active_event
        return event.device if event is not None else None

    @property
    def active_event(self) -> Event | None:
        """
        Read the immutable trigger retained by the lifecycle.

        :return: Original trigger, including after history retention.
        :rtype: Event or None
        """

        current = self.incidents.current
        return current.event if current is not None else None

    @property
    def active_simulation(self) -> bool:
        """
        Read the explicit simulation marker for the captured incident.

        :return: Whether the incident came from developer tools.
        :rtype: bool
        """

        current = self.incidents.current
        return current.simulation if current is not None else False

    @property
    def timer(self) -> QTimer:
        """
        Expose the diagnostic timer through its lifecycle owner.

        :return: Incident countdown timer.
        :rtype: QTimer
        """

        return self.incidents.timer

    @property
    def status(self) -> str:
        """
        Describe the incident, pause, or sensor state in priority order.

        :return: Canonical protection status text.
        :rtype: str
        """

        if self.alarm:
            return QT_TRANSLATE_NOOP("swiftGuard", "Incident detected")
        if self.configuration_error:
            return QT_TRANSLATE_NOOP(
                "swiftGuard", "Configuration verification failed"
            )
        if not self.armed:
            if self.setup_required:
                return QT_TRANSLATE_NOOP("swiftGuard", "Setup required")
            return QT_TRANSLATE_NOOP("swiftGuard", "Protection paused")
        if not any(self.sensors.values()):
            return QT_TRANSLATE_NOOP("swiftGuard", "No sensors active")
        if any(
            self.observation_state(sensor) == "unavailable"
            for sensor in self.sensors
        ):
            return QT_TRANSLATE_NOOP("swiftGuard", "Monitoring incomplete")
        if self.observation_pending:
            return QT_TRANSLATE_NOOP("swiftGuard", "Loading sensor data")
        return QT_TRANSLATE_NOOP("swiftGuard", "Protection active")

    def observation_state(self, sensor: str) -> str:
        """
        Distinguish initial acquisition from confirmed sensor failure.

        :param sensor: Canonical monitored-area name.
        :type sensor: str
        :return: Excluded, waiting, unavailable or ready state.
        :rtype: str
        """

        if not self.sensors[sensor]:
            return "excluded"
        if sensor in self.observation_failures:
            return "unavailable"
        if (
            sensor in self.observed_sensors
            and sensor not in self.observation_baselines
        ):
            return "waiting"
        return "ready"

    @property
    def observation_pending(self) -> bool:
        """
        Report enabled sources without a successful current acquisition.

        :return: Whether an enabled source is pending or unavailable.
        :rtype: bool
        """

        enabled = {
            sensor for sensor in self.observed_sensors if self.sensors[sensor]
        }
        return bool(
            enabled - self.observation_baselines
            or enabled & self.observation_failures
        )

    def enable_observation(self, sensor: str) -> None:
        """
        Enable an available adapter without activating alarm responses.

        :param sensor: USB, Bluetooth, Wi-Fi or Power.
        :type sensor: str
        :raises ValueError: If the adapter is unsupported.
        :raises RuntimeError: If synthetic fixtures are active.
        :return: None.
        :rtype: None
        """

        if sensor not in self.sensors:
            raise ValueError("Unknown observation sensor")
        if self.seed_demo:
            raise RuntimeError("Real observation cannot use demo fixtures")
        self.observed_sensors.add(sensor)
        self.observation_messages[sensor] = QT_TRANSLATE_NOOP(
            "swiftGuard", "Observation starting"
        )

    def reset_observation(self, sensor: str) -> None:
        """
        Require fresh identity reconciliation after protection resumes.

        :param sensor: Reactivated canonical sensor name.
        :type sensor: str
        :return: None.
        :rtype: None
        """

        self.observation_baselines.discard(sensor)
        if sensor == "Wi-Fi":
            self.wifi_state = None
        elif sensor == "Bluetooth":
            self.bluetooth_enabled = None
        elif sensor == "Power":
            self.power_state = None

    def apply_wifi_snapshot(self, snapshot: tuple[WiFiInterface, ...]) -> None:
        """
        Record radio/link changes and visible WLAN identities.

        :param snapshot: Complete physical interface snapshot.
        :type snapshot: tuple[WiFiInterface, ...]
        :return: None.
        :rtype: None
        """

        devices = tuple(
            Device(
                f"{interface.ssid} · Wi-Fi:{interface.name}",
                "Wi-Fi",
                interface.name,
                True,
                DeviceIdentity("Wi-Fi", (("name", interface.ssid),)),
            )
            for interface in snapshot
            if interface.connected and interface.ssid is not None
        )
        previous = self.wifi_state
        previous_switches = {
            name
            for name in self.dead_man_switches
            if self.devices[name].sensor == "Wi-Fi"
            and self.devices[name].connected
        }
        self.apply_observation("Wi-Fi", devices, record_changes=False)
        self.wifi_state = snapshot
        self.observation_messages["Wi-Fi"] = "\n".join(
            f"{interface.name}: "
            + (
                QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi is switched off")
                if not interface.enabled
                else QT_TRANSLATE_NOOP(
                    "swiftGuard", "Connected · network identity hidden"
                )
                if interface.connected and interface.ssid is None
                else interface.ssid
                or QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi disconnected")
            )
            for interface in snapshot
        )
        if previous is None:
            for interface in snapshot:
                if interface.connected and (
                    interface.ssid is None
                    or not any(
                        device.connected
                        and device.sensor == "Wi-Fi"
                        and device.description == interface.name
                        and device.name
                        in self.trusted | self.dead_man_switches
                        for device in self.devices.values()
                    )
                ):
                    self.handle_change(
                        QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi state changed"),
                        self.observation_messages["Wi-Fi"],
                        "Wi-Fi",
                    )
        elif previous != snapshot:
            changed = [
                interface
                for interface in snapshot
                if interface not in previous
            ]
            approved = bool(changed) and all(
                interface.connected
                and interface.ssid is not None
                and any(
                    device.name in self.trusted | self.dead_man_switches
                    and device.sensor == "Wi-Fi"
                    and device.identity is not None
                    and dict(device.identity.attributes)["name"]
                    == interface.ssid
                    for device in self.devices.values()
                )
                for interface in changed
            )
            lost_switches = [
                name
                for name in sorted(previous_switches)
                if not self.devices[name].connected
            ]
            for name in lost_switches:
                self.handle_change(
                    QT_TRANSLATE_NOOP(
                        "swiftGuard", "Dead-man switch disconnected"
                    ),
                    name,
                    "Wi-Fi",
                    device=name,
                )
            self.handle_change(
                QT_TRANSLATE_NOOP("swiftGuard", "Wi-Fi state changed"),
                self.observation_messages["Wi-Fi"],
                "Wi-Fi",
                approved=approved and not lost_switches,
                always_allowed=not lost_switches
                and bool(changed)
                and all(
                    interface.connected
                    and any(
                        device.name in self.dead_man_switches
                        and device.sensor == "Wi-Fi"
                        and device.identity is not None
                        and dict(device.identity.attributes)["name"]
                        == interface.ssid
                        for device in self.devices.values()
                    )
                    for interface in changed
                ),
            )
        self.changed.emit()

    def apply_power_snapshot(self, snapshot: PowerSnapshot) -> None:
        """
        Display charge; record external power connection changes.

        :param snapshot: Validated power source and battery state.
        :type snapshot: PowerSnapshot
        :raises RuntimeError: If power observation is not enabled.
        :return: None.
        :rtype: None
        """

        if "Power" not in self.observed_sensors:
            raise RuntimeError("Power observation is not enabled")
        previous = self.power_state
        source_labels = {
            "AC Power": QT_TRANSLATE_NOOP("swiftGuard", "AC Power"),
            "Battery Power": QT_TRANSLATE_NOOP("swiftGuard", "Battery Power"),
            "UPS Power": QT_TRANSLATE_NOOP("swiftGuard", "UPS Power"),
        }
        charge_labels = {
            "charging": QT_TRANSLATE_NOOP("swiftGuard", "Charging"),
            "discharging": QT_TRANSLATE_NOOP("swiftGuard", "Discharging"),
            "charged": QT_TRANSLATE_NOOP("swiftGuard", "Fully charged"),
            "finishing charge": QT_TRANSLATE_NOOP(
                "swiftGuard", "Finishing charge"
            ),
            "AC attached": QT_TRANSLATE_NOOP("swiftGuard", "AC attached"),
            "not charging": QT_TRANSLATE_NOOP("swiftGuard", "Not charging"),
        }
        detail = source_labels[snapshot.source]
        if snapshot.percent is not None:
            if snapshot.state is None:
                raise ValueError("Battery charge state is missing")
            detail += (
                f" · {snapshot.percent}% · {charge_labels[snapshot.state]}"
            )
        else:
            detail += " · " + QT_TRANSLATE_NOOP(
                "swiftGuard", "No battery installed"
            )
        self.power_state = snapshot
        self.observation_baselines.add("Power")
        self.observation_failures.discard("Power")
        self.observation_messages["Power"] = detail
        connected = snapshot.source != "Battery Power"
        if previous is not None and (
            (previous.source != "Battery Power") != connected
        ):
            self.handle_change(
                QT_TRANSLATE_NOOP("swiftGuard", "Charger plugged in")
                if connected
                else QT_TRANSLATE_NOOP("swiftGuard", "Charger unplugged"),
                detail,
                "Power",
            )
        self.changed.emit()

    def enable_usb_observation(self) -> None:
        """
        Enable real USB inventory without enabling any alarm actions.

        :raises RuntimeError: If synthetic fixtures are active.
        :return: None.
        :rtype: None
        """

        if self.seed_demo:
            raise RuntimeError("Real USB observation cannot use demo fixtures")
        self.observed_sensors.add("USB")
        self.observation_messages["USB"] = QT_TRANSLATE_NOOP(
            "swiftGuard", "USB observation starting"
        )

    def enable_bluetooth_observation(self) -> None:
        """
        Enable Bluetooth acquisition without enabling alarm responses.

        :raises RuntimeError: If synthetic inventory is active.
        :return: None.
        :rtype: None
        """

        if self.seed_demo:
            raise RuntimeError("Real observation cannot use demo fixtures")
        self.observed_sensors.add("Bluetooth")
        self.observation_messages["Bluetooth"] = QT_TRANSLATE_NOOP(
            "swiftGuard", "Bluetooth observation starting"
        )

    def apply_usb_snapshot(self, snapshot: tuple[Device, ...]) -> None:
        """
        Check startup USB identities, then record connection changes.

        :param snapshot: Complete successfully acquired USB inventory.
        :type snapshot: tuple[Device, ...]
        :raises ValueError: If the snapshot is inconsistent.
        :raises RuntimeError: If real observation is disabled.
        :return: None.
        :rtype: None
        """

        if any(not device.connected for device in snapshot):
            raise ValueError("USB snapshot must contain connected devices")
        self.apply_observation("USB", snapshot)

    def apply_bluetooth_snapshot(self, snapshot: BluetoothSnapshot) -> None:
        """
        Check connected identities and subsequent radio transitions.

        :param snapshot: Validated radio state and paired inventory.
        :type snapshot: BluetoothSnapshot
        :return: None.
        :rtype: None
        """

        previous = self.bluetooth_enabled
        self.apply_observation("Bluetooth", snapshot.devices)
        self.bluetooth_enabled = snapshot.enabled
        if not snapshot.enabled:
            self.observation_messages["Bluetooth"] = QT_TRANSLATE_NOOP(
                "swiftGuard", "Bluetooth is switched off"
            )
        if previous is not None and previous != snapshot.enabled:
            self.handle_change(
                QT_TRANSLATE_NOOP("swiftGuard", "Bluetooth state changed"),
                QT_TRANSLATE_NOOP("swiftGuard", "Bluetooth is switched on")
                if snapshot.enabled
                else QT_TRANSLATE_NOOP(
                    "swiftGuard", "Bluetooth is switched off"
                ),
                "Bluetooth",
            )
        self.changed.emit()

    def apply_observation(
        self,
        sensor: str,
        snapshot: tuple[Device, ...],
        *,
        record_changes: bool = True,
    ) -> None:
        """
        Reconcile one sensor without disconnecting other sensor devices.

        :param sensor: Explicitly enabled observation adapter.
        :type sensor: str
        :param snapshot: Complete connected and remembered inventory.
        :type snapshot: tuple[Device, ...]
        :param record_changes: Record device connection transitions.
        :type record_changes: bool
        :return: None.
        :rtype: None
        :raises ValueError: If inventory identities are inconsistent.
        :raises RuntimeError: If the adapter is not enabled.
        """

        if sensor not in self.observed_sensors:
            raise RuntimeError(f"{sensor} observation is not enabled")
        current = {device.name: device for device in snapshot}
        if len(current) != len(snapshot) or any(
            device.sensor != sensor for device in snapshot
        ):
            raise ValueError("Invalid observation inventory")
        previous = {
            name
            for name, device in self.devices.items()
            if device.sensor == sensor
            and device.connected
            and name not in self.simulation_devices
        }
        connected_now = {
            name for name, device in current.items() if device.connected
        }
        replacements: set[str] = set()
        if sensor == "Bluetooth":
            from core.storage.preferences import same_approval

            replacements = {
                name
                for name in previous & connected_now
                if self.devices[name].identity != current[name].identity
                and not same_approval(
                    self.devices[name].identity, current[name].identity
                )
            }
        if record_changes and sensor in self.observation_baselines:
            for name in sorted(replacements & self.dead_man_switches):
                old = self.devices[name]
                self.devices[name] = replace(old, connected=False)
                self.handle_change(
                    QT_TRANSLATE_NOOP(
                        "swiftGuard", "Dead-man switch disconnected"
                    ),
                    old.display_name
                    + " · "
                    + QT_TRANSLATE_NOOP("swiftGuard", "Dead-man switch"),
                    sensor,
                    device=name,
                )
        updated = {
            name: (
                replace(device, connected=False)
                if device.sensor == sensor
                and name not in self.simulation_devices
                else device
            )
            for name, device in self.devices.items()
        }
        updated.update(current)
        self.devices = updated
        if self.configuration_store is None:
            self.trusted.difference_update(replacements)
            self.dead_man_switches.difference_update(replacements)
        self.refresh_approvals()
        self.observation_failures.discard(sensor)
        self.observation_messages[sensor] = (
            QT_TRANSLATE_NOOP("swiftGuard", "USB observation only")
            if sensor == "USB"
            else QT_TRANSLATE_NOOP("swiftGuard", "Observation only")
        )
        if record_changes:
            transitions = sorted(
                (previous ^ connected_now) | replacements
                if sensor in self.observation_baselines
                else connected_now - self.trusted - self.dead_man_switches
            )
            if transitions:
                LOGGER.info(
                    f"Observed device transitions: sensor={sensor} "
                    f"connected={len(connected_now - previous)} "
                    f"disconnected={len(previous - connected_now)}"
                )
            for name in transitions:
                connected = name in connected_now
                self.handle_change(
                    QT_TRANSLATE_NOOP("swiftGuard", "Device connected")
                    if connected
                    else QT_TRANSLATE_NOOP(
                        "swiftGuard", "Dead-man switch disconnected"
                    )
                    if name in self.dead_man_switches
                    else QT_TRANSLATE_NOOP(
                        "swiftGuard", "Device disconnected"
                    ),
                    self.devices[name].display_name
                    + " · "
                    + (
                        QT_TRANSLATE_NOOP("swiftGuard", "Dead-man switch")
                        if name in self.dead_man_switches
                        else QT_TRANSLATE_NOOP("swiftGuard", "Approved")
                        if name in self.trusted
                        else QT_TRANSLATE_NOOP("swiftGuard", "Not approved")
                    ),
                    sensor,
                    device=name,
                    approved=connected and name in self.dead_man_switches,
                )
        self.observation_baselines.add(sensor)
        self.changed.emit()

    def usb_observation_failed(self, detail: str) -> None:
        """
        Keep the last inventory and expose a failed acquisition visibly.

        :param detail: Logged acquisition error for the UI status.
        :type detail: str
        :return: None.
        :rtype: None
        """

        self.observation_messages["USB"] = QT_TRANSLATE_NOOP(
            "swiftGuard", "USB observation unavailable"
        )
        self.observation_failures.add("USB")
        self.changed.emit()

    @property
    def ready_count(self) -> int:
        """
        Count the enabled sensor categories.

        :return: Number of active sensors.
        :rtype: int
        """

        return sum(self.sensors.values())

    def add_event(
        self,
        title: str,
        detail: str,
        sensor: str = QT_TRANSLATE_NOOP("swiftGuard", "System"),
        result: str = QT_TRANSLATE_NOOP("swiftGuard", "Recorded"),
        alert: bool = False,
        rule: Rule | None = None,
        device: str | None = None,
    ) -> None:
        """
        Append a timestamped state snapshot and emit both event
        notifications.

        :param title: Canonical event title.
        :type title: str
        :param detail: Additional event description.
        :type detail: str
        :param sensor: Sensor identity, or the system category by
            default.
        :type sensor: str
        :param result: Recorded outcome text.
        :type result: str
        :param alert: Whether to mark the event as an alert.
        :type alert: bool
        :param rule: Rule snapshot; use the current rule when omitted.
        :type rule: Rule or None
        :param device: Associated device identity, if any.
        :type device: str or None
        :return: None.
        :rtype: None
        """

        self._persist_event(
            Event(
                datetime.now(),
                title,
                detail,
                sensor,
                result,
                alert,
                rule=rule if rule is not None else self.rule,
                armed=self.armed,
                monitored=self.sensors.get(sensor),
                device=device,
            )
        )
        self.changed.emit()
        self.event_added.emit()

    def set_armed(self, armed: bool) -> None:
        """
        Pause future monitoring without clearing a pending incident.

        :param armed: Requested protection state.
        :type armed: bool
        :return: None.
        :rtype: None
        """

        if armed and self.setup_required:
            self.add_event(
                QT_TRANSLATE_NOOP("swiftGuard", "Setup required"),
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Review devices and finish setup in the main window.",
                ),
            )
            return
        if not armed and self.armed and self._authentication_required():
            self._request_toggle("pause")
        else:
            self._apply_armed(armed)

    def complete_setup(self) -> None:
        """
        Persist initial-review consent together with activation.

        :return: None.
        :rtype: None
        """

        if not self._closed and self.setup_required:
            self._apply_armed(True, complete_setup=True)

    def request_hotkey_toggle(self) -> None:
        """
        Authorize a global toggle without defusing an active incident.

        :return: None.
        :rtype: None
        """

        if self._closed or self.incidents.authentication_pending:
            return
        if self.setup_required:
            self.set_armed(True)
            return
        self._request_toggle(
            "hotkey_pause" if self.armed else "toggle_protection"
        )

    def _request_toggle(
        self, operation: Literal["pause", "hotkey_pause", "toggle_protection"]
    ) -> None:
        """
        Bind a requested change to the original protection revision.

        :param operation: Pause or global shortcut authorization policy.
        :type operation: str
        :return: None.
        :rtype: None
        """

        if not self._closed and not self.incidents.authentication_pending:
            self._toggle_origin = (self.armed, self._armed_revision)
            self.incidents.request(operation)

    def _apply_authorized_toggle(self) -> None:
        """
        Reject a stale toggle when protection changed during the prompt.

        :return: None.
        :rtype: None
        """

        original, self._toggle_origin = self._toggle_origin, None
        if (
            not self._closed
            and original is not None
            and original == (self.armed, self._armed_revision)
        ):
            self._apply_armed(not original[0])

    def _apply_armed(
        self, armed: bool, *, complete_setup: bool = False
    ) -> None:
        """
        Record a protection state after its authentication gate.

        :param armed: Authorized protection state.
        :type armed: bool
        :param complete_setup: Explicit initial review consent.
        :type complete_setup: bool
        :return: None.
        :rtype: None
        """

        if armed == self.armed:
            return
        if (
            self.configuration_store is not None
            and not self.commit_configuration(
                armed=armed,
                setup_completed=True if complete_setup else None,
            )
        ):
            self.changed.emit()
            return
        self.armed = armed
        if complete_setup:
            self.setup_required = False
        if armed:
            for sensor, enabled in self.sensors.items():
                if enabled:
                    self.reset_observation(sensor)
            self.protection_enabled.emit()
        self._armed_revision += 1
        LOGGER.info(f"Protection state changed: armed={armed}")
        self.incidents.clear_defused_notice()
        self.add_event(
            QT_TRANSLATE_NOOP("swiftGuard", "Protection enabled")
            if armed
            else QT_TRANSLATE_NOOP("swiftGuard", "Protection paused"),
            QT_TRANSLATE_NOOP("swiftGuard", "Protection state changed"),
        )

    def request_sensor_change(self, sensor: str, enabled: bool) -> None:
        """
        Authenticate sensor deactivation; apply activation directly.

        :param sensor: Existing sensor identity.
        :type sensor: str
        :param enabled: Requested monitoring state.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        if self._closed or self.incidents.authentication_pending:
            return
        previous = self.sensors[sensor]
        if previous == enabled:
            return
        if enabled:
            self.set_sensor(sensor, enabled)
            return
        self._sensor_change = (
            sensor,
            previous,
            enabled,
            self._sensor_revision,
            self._authentication_required(False),
            self._touch_id_allowed(),
        )
        self.incidents.request("sensor")

    def _apply_authorized_sensor(self) -> None:
        """
        Apply a sensor edit only if its original state remains current.

        :return: None.
        :rtype: None
        """

        change = self._sensor_change
        self._sensor_change = None
        if change is not None:
            sensor, previous, enabled, revision, required, touch_id = change
            if (
                self.sensors[sensor] == previous
                and self._sensor_revision == revision
                and self._authentication_required(False) == required
                and self._touch_id_allowed() == touch_id
            ):
                self.set_sensor(sensor, enabled)

    def set_sensor(self, sensor: str, enabled: bool) -> None:
        """
        Apply an authorized sensor state and record actual changes.

        User-facing requests must use ``request_sensor_change``.

        :param sensor: Existing sensor identity.
        :type sensor: str
        :param enabled: Whether to monitor the sensor.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        if self.sensors[sensor] == enabled:
            return
        if self.configuration_store is not None:
            sensors = {**self.sensors, sensor: enabled}
            if not self.commit_configuration(sensors=sensors):
                self.changed.emit()
                return
        self.sensors[sensor] = enabled
        self._sensor_revision += 1
        if enabled:
            self.reset_observation(sensor)
        self.sensor_changed.emit(sensor, enabled)
        if self.unified_reactions:
            self.record_setting(
                "sensors",
                sensor,
                QT_TRANSLATE_NOOP("swiftGuard", "Monitored")
                if enabled
                else QT_TRANSLATE_NOOP("swiftGuard", "Excluded"),
            )
            return
        state = (
            "enabled" if enabled else QT_TRANSLATE_NOOP("swiftGuard", "paused")
        )
        self.add_event(
            f"{sensor}: {state}",
            QT_TRANSLATE_NOOP("swiftGuard", "Monitoring area changed"),
            sensor,
        )

    def set_trusted(self, device: str, trusted: bool) -> None:
        """
        Change approval for a known device and record any actual change.

        :param device: Device identity from the demo inventory.
        :type device: str
        :param trusted: Whether the device should be approved.
        :type trusted: bool
        :raises ValueError: If the identity is unknown.
        :return: None.
        :rtype: None
        """

        if device not in self.devices:
            raise ValueError(f"Unknown device identity: {device}")
        if (device in self.trusted) == trusted:
            return
        if (
            self.configuration_store is not None
            and device not in self.simulation_devices
            and not self.commit_configuration(
                approval=(self.devices[device], trusted)
            )
        ):
            self.changed.emit()
            return
        if trusted:
            self.trusted.add(device)
            self.dead_man_switches.discard(device)
        else:
            self.trusted.discard(device)
        self.refresh_approvals()
        if self.unified_reactions:
            self.record_setting(
                "approvals",
                QT_TRANSLATE_NOOP("swiftGuard", "Approval"),
                QT_TRANSLATE_NOOP("swiftGuard", "Approved")
                if trusted
                else QT_TRANSLATE_NOOP("swiftGuard", "Approval revoked"),
                device=device,
            )
            return
        self.add_event(
            QT_TRANSLATE_NOOP("swiftGuard", "Device approval changed"),
            device,
            self.devices[device].sensor,
            QT_TRANSLATE_NOOP("swiftGuard", "Allowed")
            if trusted
            else QT_TRANSLATE_NOOP("swiftGuard", "Not approved"),
            device=device,
        )

    def set_dead_man_switch(self, device: str, enabled: bool) -> None:
        """
        Persist a disconnect alarm instead of ordinary device approval.

        :param device: Known inventory identity.
        :type device: str
        :param enabled: Whether disconnect should trigger protection.
        :type enabled: bool
        :return: None.
        :rtype: None
        :raises ValueError: If the device is unknown.
        """

        if device not in self.devices:
            raise ValueError(f"Unknown device identity: {device}")
        if (device in self.dead_man_switches) == enabled:
            return
        if (
            self.configuration_store is not None
            and device not in self.simulation_devices
            and not self.commit_configuration(
                dead_man_switch=(self.devices[device], enabled)
            )
        ):
            self.changed.emit()
            return
        if enabled:
            self.dead_man_switches.add(device)
            self.trusted.discard(device)
        else:
            self.dead_man_switches.discard(device)
        self.refresh_approvals()
        self.record_setting(
            "approvals",
            QT_TRANSLATE_NOOP("swiftGuard", "Dead-man switch"),
            QT_TRANSLATE_NOOP("swiftGuard", "Enabled")
            if enabled
            else QT_TRANSLATE_NOOP("swiftGuard", "Disabled"),
            device=device,
        )

    def save_rule(self, **values: Unpack[RuleChanges]) -> None:
        """
        Replace changed rule fields and record individual or grouped
        settings.

        :param values: Rule field names mapped to their replacement
            values.
        :type values: Unpack[RuleChanges]
        :return: None.
        :rtype: None
        """

        if "action" in values:
            values["action"] = current_response_action(values["action"])
        if all(
            getattr(self.rule, key) == value for key, value in values.items()
        ):
            return
        previous = self.rule
        rule = replace(self.rule, **values)
        if (
            self.configuration_store is not None
            and not self.commit_configuration(rule=rule)
        ):
            self.changed.emit()
            return
        self.rule = rule
        if self.unified_reactions:
            labels: dict[str, str] = {
                "action": QT_TRANSLATE_NOOP("swiftGuard", "Action"),
                "email": QT_TRANSLATE_NOOP("swiftGuard", "Email"),
                "grace_seconds": QT_TRANSLATE_NOOP(
                    "swiftGuard", "Defuse period"
                ),
                "webcam": QT_TRANSLATE_NOOP("swiftGuard", "Webcam photo"),
            }
            for key, value in values.items():
                if getattr(previous, key) != value:
                    description = (
                        (
                            QT_TRANSLATE_NOOP("swiftGuard", "On")
                            if value
                            else QT_TRANSLATE_NOOP("swiftGuard", "Off")
                        )
                        if isinstance(value, bool)
                        else (
                            f"{value} s"
                            if key == "grace_seconds"
                            else str(value)
                        )
                    )
                    self.record_setting(
                        "responses", labels.get(key, key), description
                    )
        else:
            self.add_event(
                QT_TRANSLATE_NOOP("swiftGuard", "Rule updated"), self.rule.name
            )

    def record_preference(
        self, name: str, value: object, timestamp: datetime
    ) -> None:
        """
        Record only approved non-sensitive preference changes.

        :param name: Allowlisted preference field.
        :param value: Boolean switch or countdown volume.
        :param timestamp: Time of the accepted user edit.
        :return: None.
        :rtype: None
        """

        response_labels = {
            "shred_enabled": QT_TRANSLATE_NOOP(
                "swiftGuard", "Shred selected files"
            ),
            "shred_force": QT_TRANSLATE_NOOP(
                "swiftGuard", "Close file-blocking apps"
            ),
            "countdown_sound": QT_TRANSLATE_NOOP(
                "swiftGuard", "Play countdown sound"
            ),
            "countdown_volume": QT_TRANSLATE_NOOP(
                "swiftGuard", "Countdown volume"
            ),
        }
        security_labels = {
            "require_auth": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Authentication to defuse, pause or disable sensors",
            ),
            "require_access_auth": QT_TRANSLATE_NOOP(
                "swiftGuard", "Authentication to open or quit"
            ),
            "require_critical_auth": QT_TRANSLATE_NOOP(
                "swiftGuard", "Authentication for critical settings"
            ),
            "touch_id": QT_TRANSLATE_NOOP("swiftGuard", "Touch ID"),
        }
        if name not in response_labels and name not in security_labels:
            raise ValueError("Unsupported audited preference")
        if name == "countdown_volume":
            if value is not None and (
                type(value) is not int or not 0 <= value <= 100
            ):
                raise ValueError("Invalid audited countdown volume")
            description = (
                QT_TRANSLATE_NOOP("swiftGuard", "Keep system volume")
                if value is None
                else f"{value}%"
            )
        else:
            if type(value) is not bool:
                raise TypeError("Invalid audited preference switch")
            description = (
                QT_TRANSLATE_NOOP("swiftGuard", "On")
                if value
                else QT_TRANSLATE_NOOP("swiftGuard", "Off")
            )
        self.record_setting(
            "responses" if name in response_labels else "security",
            (response_labels | security_labels)[name],
            description,
            timestamp=timestamp,
        )

    def record_setting(
        self,
        category: Literal["responses", "sensors", "approvals", "security"],
        field: str,
        value: str,
        device: str | None = None,
        *,
        timestamp: datetime | None = None,
    ) -> None:
        """
        Append or merge a settings edit into a matching 60-second
        editing burst.

        Non-settings events end a burst; consecutive defuse-period edits
        replace the previous value. Notify listeners and increment the
        history revision. A group reaching 256 changes starts a new
        event instead of growing indefinitely; both rows remain subject
        to 30-day/5,000-event retention.

        :param category: Response, sensor, approval or security group.
        :type category: Literal["responses", "sensors", "approvals",
            "security"]
        :param field: Canonical name of the edited setting.
        :type field: str
        :param value: Displayable canonical value of the setting.
        :type value: str
        :param device: Device identity for approval edits, otherwise
            absent.
        :type device: str or None
        :param timestamp: Original time of the persisted edit.
        :type timestamp: datetime or None
        :return: None.
        :rtype: None
        """

        now = timestamp if timestamp is not None else datetime.now()
        # End bursts after 60 seconds or a non-settings event.
        index: int | None = None
        for candidate in reversed(range(len(self.events))):
            event = self.events[candidate]
            if event.category is None:
                break
            if (
                event.category == category
                and event.device == device
                and event.armed == self.armed
                and len(event.changes) < MAX_GROUP_CHANGES
                and (now - (event.end_time or event.time)).total_seconds()
                <= 60
            ):
                index = candidate
                break
        title = {
            "responses": QT_TRANSLATE_NOOP(
                "swiftGuard", "Protection responses changed"
            ),
            "sensors": QT_TRANSLATE_NOOP("swiftGuard", "Sensors changed"),
            "approvals": QT_TRANSLATE_NOOP(
                "swiftGuard", "Device approval changed"
            ),
            "security": QT_TRANSLATE_NOOP(
                "swiftGuard", "Security settings changed"
            ),
        }[category]
        if index is None:
            updated = Event(
                now,
                title,
                device or "",
                self.devices[device].sensor
                if device
                else QT_TRANSLATE_NOOP("swiftGuard", "System"),
                QT_TRANSLATE_NOOP("swiftGuard", "Settings updated"),
                rule=None if device else self.rule,
                armed=self.armed,
                category=category,
                device=device,
                end_time=now,
                changes=((now, field, value),),
            )
        else:
            event = self.events[index]
            changes: list[tuple[datetime, str, str]] = list(event.changes)
            if (
                field == "Defuse period"
                and changes
                and changes[-1][1] == field
            ):
                changes[-1] = (now, field, value)
            else:
                changes.append((now, field, value))
            updated = replace(
                event,
                end_time=now,
                changes=tuple(changes),
                rule=None if device else self.rule,
            )
        self._persist_event(
            replace(
                updated,
                result=f"{device} · {value}"
                if device
                else f"{field}: {value}",
            ),
            index=index,
        )
        self.event_revision += 1
        self.changed.emit()
        if index is None:
            self.event_added.emit()

    def simulate(self, kind: SimulationKind) -> None:
        """
        Run a synthetic sensor event only in explicit developer/test
        fixture mode.

        :param kind: ``usb``, ``trusted_usb``, ``bluetooth``, ``wifi``,
            or ``power``.
        :type kind: SimulationKind
        :raises RuntimeError: If synthetic fixtures were not explicitly
            enabled.
        :raises KeyError: If the simulation kind is unknown.
        :return: None.
        :rtype: None
        """

        if not self.simulation_enabled:
            raise RuntimeError("Simulation is available only in fixture mode")
        if not self.seed_demo:
            from development.fixtures import install_simulation_devices

            install_simulation_devices(self)
        simulate_fixture(self, kind)

    def commit_configuration(
        self,
        *,
        sensors: dict[str, bool] | None = None,
        rule: Rule | None = None,
        approval: tuple[Device, bool] | None = None,
        dead_man_switch: tuple[Device, bool] | None = None,
        armed: bool | None = None,
        setup_completed: bool | None = None,
    ) -> bool:
        """
        Save security edits before changing visible model state.

        :param sensors: Changed sensor selection, if any.
        :type sensors: dict[str, bool] or None
        :param rule: Changed response selection, if any.
        :type rule: Rule or None
        :param approval: Device and requested authorization state.
        :type approval: tuple[Device, bool] or None
        :param dead_man_switch: Device and disconnect-alarm selection.
        :type dead_man_switch: tuple[Device, bool] or None
        :param armed: Persistent protection state, if changed.
        :type armed: bool or None
        :return: Whether the encrypted configuration was committed.
        :rtype: bool
        """

        from core.storage.settings import SettingsTransferError

        if self.configuration_store is None:
            raise RuntimeError("Configuration store is unavailable")
        try:
            self.configuration_store.update(
                sensors=sensors,
                rule=rule,
                approval=approval,
                dead_man_switch=dead_man_switch,
                armed=armed,
                setup_completed=setup_completed,
            )
        except (SettingsTransferError, OSError):
            LOGGER.exception("Encrypted configuration could not be saved")
            self.configuration_error = QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Configuration could not be saved. Restart to verify it.",
            )
            self.configuration_failed.emit(self.configuration_error)
            return False
        return True

    def refresh_approvals(self) -> None:
        """
        Reconcile real-device UI approvals from authenticated settings.

        Preserve ephemeral simulation approvals independently of real
        inventory and clear stale disconnected-row approval badges.

        :return: None.
        :rtype: None
        """

        if self.configuration_store is None:
            return
        from core.storage.settings import same_approval

        switches = self.configuration_store.preferences.dead_man_switches
        for name, device in self.devices.items():
            if name in self.simulation_devices:
                continue
            if any(
                same_approval(item.identity, device.identity)
                for item in switches
            ):
                self.dead_man_switches.add(name)
            else:
                self.dead_man_switches.discard(name)
            if self.configuration_store.is_approved(device):
                self.trusted.add(name)
            else:
                self.trusted.discard(name)

    def _tick(self) -> None:
        """
        Forward diagnostic ticks to the sole incident clock owner.

        :return: None.
        :rtype: None
        """

        self.incidents.tick()

    def handle_change(
        self,
        title: str,
        detail: str,
        sensor: str,
        *,
        device: str | None = None,
        simulation: bool = False,
        approved: bool = False,
        always_allowed: bool = False,
    ) -> None:
        """
        Apply approvals and arm a countdown without extending incidents.

        :param title: Trigger title.
        :type title: str
        :param detail: Trigger details, never configuration secrets.
        :type detail: str
        :param sensor: Triggering monitored area.
        :type sensor: str
        :param device: Associated identity if available.
        :type device: str or None
        :param simulation: Whether developer tools generated the change.
        :type simulation: bool
        :param approved: Whether a network transition matches approvals.
        :type approved: bool
        :param always_allowed: Explicit dead-man-switch connection.
        :type always_allowed: bool
        :return: None.
        :rtype: None
        """

        switch_loss = (
            device is not None
            and device in self.dead_man_switches
            and not self.devices[device].connected
        )
        trigger = (
            QT_TRANSLATE_NOOP("swiftGuard", "Dead-man switch disconnected")
            if switch_loss
            else (
                QT_TRANSLATE_NOOP("swiftGuard", "Charger plugged in")
                if title == "Charger plugged in"
                else QT_TRANSLATE_NOOP("swiftGuard", "Charger unplugged")
            )
            if sensor == "Power"
            else QT_TRANSLATE_NOOP("swiftGuard", "Network changed")
            if sensor == "Wi-Fi"
            else QT_TRANSLATE_NOOP("swiftGuard", "Device connected")
        )
        event_rule = (
            replace(self.rule, sensor=sensor, trigger=trigger)
            if self.unified_reactions or switch_loss
            else self.rule
        )
        result = ""
        if not self.armed or not self.sensors[sensor]:
            result = QT_TRANSLATE_NOOP("swiftGuard", "Recorded only · paused")
        elif (
            always_allowed
            or (
                device is not None
                and device in self.dead_man_switches
                and self.devices[device].connected
            )
            or (
                (approved or device in self.trusted)
                and self.rule.condition == "No matching approval"
            )
        ):
            result = QT_TRANSLATE_NOOP("swiftGuard", "Allowed")
        elif self.alarm or self.incidents.response_committed:
            result = QT_TRANSLATE_NOOP("swiftGuard", "Incident already active")
        elif not (
            switch_loss
            or self.unified_reactions
            or (self.rule.sensor == sensor and self.rule.trigger == trigger)
        ):
            result = QT_TRANSLATE_NOOP("swiftGuard", "No matching rule")
        if result:
            LOGGER.info(
                f"Monitored change recorded: sensor={sensor} "
                f"simulated={simulation} reason={result}"
            )
            self.add_event(
                title, detail, sensor, result, rule=event_rule, device=device
            )
            return
        self.incidents.start(
            Event(
                datetime.now(),
                title,
                detail,
                sensor,
                QT_TRANSLATE_NOOP("swiftGuard", "Defuse countdown running")
                if event_rule.grace_seconds
                else QT_TRANSLATE_NOOP(
                    "swiftGuard", "Instant response · no defuse period"
                ),
                True,
                rule=event_rule,
                armed=self.armed,
                monitored=self.sensors.get(sensor),
                device=device,
            ),
            simulation,
        )

    def defuse(self) -> None:
        """
        Request authentication without stopping the incident countdown.

        :return: None.
        :rtype: None
        """

        self.incidents.request("defuse")

    def _authentication_required(self, access: bool = False) -> bool:
        """
        Read the verified encrypted preference at each entry point.

        :param access: Use the separate opening/quitting preference.
        :type access: bool
        :return: Whether the operation needs native authentication.
        :rtype: bool
        """

        if self.configuration_store is not None:
            preferences = self.configuration_store.preferences
            return (
                preferences.require_access_auth or self.require_access_auth
                if access
                else preferences.require_auth or self.require_auth
            )
        return self.require_access_auth if access else self.require_auth

    def request_shutdown(self) -> None:
        """
        Require access or active-countdown defusal authentication.

        :return: None.
        :rtype: None
        """

        self.incidents.request("quit")

    def acknowledge_outcome(self) -> None:
        """
        Authenticate dismissal of an expired, non-defused incident.

        :return: None.
        :rtype: None
        """

        self.incidents.request(
            "acknowledge", notice_pending=self._integrity_unacknowledged
        )

    def request_access(self) -> None:
        """
        Authenticate a tray opening without exposing the main window.

        :return: None.
        :rtype: None
        """

        self.incidents.request("open")

    def _touch_id_allowed(self) -> bool:
        """
        Read the verified biometric preference at request time.

        :return: Whether native authentication may use Touch ID.
        :rtype: bool
        """

        return (
            self.configuration_store.preferences.touch_id
            if self.configuration_store is not None
            else self.touch_id
        )

    def _incident_acknowledged(self) -> None:
        """
        Dismiss the integrity note alongside the authorized outcome.

        :return: None.
        :rtype: None
        """

        self._integrity_unacknowledged = False
        self.changed.emit()

    def _record_incident_transition(
        self, incident: Incident, transition: Transition
    ) -> None:
        """
        Publish transitions and queue storage without gating responses.

        :param incident: Original immutable trigger and response rule.
        :type incident: Incident
        :param transition: Accepted lifecycle transition to record.
        :type transition: Transition
        :return: None.
        :rtype: None
        """

        rule = incident.rule
        if transition == "started":
            LOGGER.warning(
                f"Protection incident started: id={incident.identifier} "
                f"sensor={rule.sensor} simulated={incident.simulation} "
                f"countdown_seconds={rule.grace_seconds} "
                f"selected_action={rule.action} "
                f"email_requested={rule.email} webcam_requested={rule.webcam}"
            )
            self._persist_event(incident.event)
            self.changed.emit()
            self.event_added.emit()
            return
        if transition == "expired":
            LOGGER.error(
                "Protection countdown expired: "
                f"id={incident.identifier} sensor={rule.sensor} "
                f"simulated={incident.simulation} "
                f"selected_action={rule.action} "
                f"email_requested={rule.email} "
                f"webcam_requested={rule.webcam}; "
                "local_action_executed=False "
                "reason=execution_not_confirmed"
            )
            self.add_event(
                f"Demo response: {rule.action}"
                if incident.simulation
                else QT_TRANSLATE_NOOP("swiftGuard", "Protection response"),
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Countdown expired. Local execution is not yet confirmed.",
                ),
                rule.sensor,
                QT_TRANSLATE_NOOP("swiftGuard", "Response requested"),
                True,
                rule=rule,
                device=incident.event.device,
            )
            return
        LOGGER.info(
            "Protection incident defused: "
            f"id={incident.identifier} sensor={rule.sensor} "
            f"simulated={incident.simulation} "
            f"selected_action={rule.action}; "
            "local_action_executed=False notification_requested=False"
        )
        self.add_event(
            QT_TRANSLATE_NOOP("swiftGuard", "Incident defused"),
            QT_TRANSLATE_NOOP("swiftGuard", "Protection remains active"),
            rule=rule,
            device=incident.event.device,
        )

    def _notify_incident(self, request: ResponseRequest) -> None:
        """
        Dispatch local execution and mail without awaiting either.

        :param request: Expiry snapshot with explicit backend status.
        :type request: ResponseRequest
        :return: None.
        :rtype: None
        """

        self.local_response_requested.emit(request)
        incident = request.incident
        if incident.rule.email:
            LOGGER.info(
                f"Alarm notification requested: id={incident.identifier} "
                f"sensor={incident.rule.sensor} "
                f"simulated={incident.simulation}"
            )
            self.notification_requested.emit(
                incident.event, incident.simulation
            )
        else:
            LOGGER.info("Alarm notification skipped: email disabled")

    @property
    def local_response_text(self) -> str:
        """
        Expose execution evidence for the current incident only.

        :return: Translatable local response state.
        :rtype: str
        """

        result = self.local_response
        if (
            result is None
            or self.incidents.current is None
            or result.request.incident.identifier
            != self.incidents.current.identifier
        ):
            return QT_TRANSLATE_NOOP("swiftGuard", "Local response requested")
        return self._response_label(result)

    @staticmethod
    def _response_label(result: ResponseResult) -> str:
        """
        Describe one result independently of the visible incident.

        :param result: Correlated local execution evidence.
        :type result: ResponseResult
        :return: Canonical translatable status label.
        :rtype: str
        """

        if result.status == "submitted":
            return (
                QT_TRANSLATE_NOOP("swiftGuard", "Shutdown requested")
                if result.request.incident.rule.action == "Shut down"
                else QT_TRANSLATE_NOOP("swiftGuard", "Sleep requested")
            )
        if result.reason == "empty_selection":
            return QT_TRANSLATE_NOOP("swiftGuard", "Shredding skipped")
        if result.component == "shred" and result.reason == "missing_targets":
            return QT_TRANSLATE_NOOP("swiftGuard", "Shredding incomplete")
        return {
            "requested": QT_TRANSLATE_NOOP(
                "swiftGuard", "Local response requested"
            ),
            "executed": QT_TRANSLATE_NOOP(
                "swiftGuard", "Local response executed"
            ),
            "failed": QT_TRANSLATE_NOOP("swiftGuard", "Local response failed"),
            "unavailable": QT_TRANSLATE_NOOP(
                "swiftGuard", "Local response unavailable"
            ),
            "simulated": QT_TRANSLATE_NOOP(
                "swiftGuard", "Simulation · no local action executed"
            ),
            "unknown": QT_TRANSLATE_NOOP(
                "swiftGuard", "Local response outcome unknown"
            ),
            "skipped": QT_TRANSLATE_NOOP(
                "swiftGuard", "Log only · no primary action requested"
            ),
        }[result.status]

    def record_local_response(self, result: ResponseResult) -> None:
        """
        Publish execution evidence separately from countdown expiry.

        :param result: Correlated immutable coordinator result.
        :type result: ResponseResult
        :return: None.
        :rtype: None
        """

        if self._closed:
            return
        if result.component == "primary":
            self.local_response = result
        detail = {
            "pending": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Local execution requested; awaiting confirmation.",
            ),
            "confirmed": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper completed the selected action.",
            ),
            "not_connected": QT_TRANSLATE_NOOP(
                "swiftGuard", "The helper is not connected."
            ),
            "simulation": QT_TRANSLATE_NOOP(
                "swiftGuard", "Simulation only; no local action was executed."
            ),
            "timeout": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper did not respond in time.",
            ),
            "superseded": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "A newer incident replaced this response.",
            ),
            "adapter_error": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper could not complete the selected action.",
            ),
            "invalid_result": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper returned an invalid response.",
            ),
            "accepted": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper accepted the power command.",
            ),
            "uncertain": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper did not report a complete result.",
            ),
            "denied": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper policy does not permit this operation.",
            ),
            "unsupported": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper does not support this selected action.",
            ),
            "log_only": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Log only is selected; no primary action was requested.",
            ),
            "empty_selection": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "No files or folders were selected for shredding.",
            ),
            "missing_targets": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "One or more selected files or folders no longer exist.",
            ),
            "io_error": QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper could not access or modify the selected files "
                "or folders.",
            ),
            "busy": QT_TRANSLATE_NOOP(
                "swiftGuard", "The helper is busy with another operation."
            ),
            "capacity": QT_TRANSLATE_NOOP(
                "swiftGuard", "The helper reached its request limit."
            ),
        }[result.reason]
        if result.component == "primary" and result.reason == "io_error":
            detail = QT_TRANSLATE_NOOP(
                "swiftGuard",
                "The helper could not complete the selected action.",
            )
        if result.reason == "accepted":
            detail = (
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Shutdown was requested as a protection response.",
                )
                if result.request.incident.rule.action == "Shut down"
                else QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Sleep was requested as a protection response.",
                )
            )
        incident = result.request.incident
        self.add_event(
            (
                QT_TRANSLATE_NOOP("swiftGuard", "Live developer shredding")
                if result.request.live_test
                else QT_TRANSLATE_NOOP("swiftGuard", "Shredding response")
            )
            if result.component == "shred"
            else (
                QT_TRANSLATE_NOOP("swiftGuard", "Live developer response")
                if result.request.live_test
                else QT_TRANSLATE_NOOP(
                    "swiftGuard", "Local protection response"
                )
            ),
            detail,
            incident.rule.sensor,
            self._response_label(result),
            True,
            rule=incident.rule,
            device=incident.event.device,
        )
