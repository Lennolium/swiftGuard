#!/usr/bin/env python3

"""
protection/monitor.py: Read-only macOS device, WLAN and power
observation.

Adapt the legacy monitor's system_profiler USB and Bluetooth extraction.
Keep acquisition asynchronous, bounded and separate from UI rendering.
No legacy modules, helper commands or alarm actions are invoked.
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
import plistlib
import re
import threading
from collections import Counter
from dataclasses import dataclass
from time import monotonic
from xml.parsers.expat import ExpatError

from PySide6.QtCore import (
    QObject,
    QProcess,
    QProcessEnvironment,
    Qt,
    QTimer,
    Signal,
)

from core.platform.clock import continuous_monotonic
from core.platform.location import LocationPermission
from core.platform.processes import retire_process
from core.platform.usb_notifications import (
    USBNotificationError,
    USBNotifications,
    USBRegistryEvent,
    USBRegistryIdentity,
)
from core.protection.model import Device, DeviceIdentity
from presentation.i18n import QT_TRANSLATE_NOOP

LOGGER = logging.getLogger(__name__)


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


@dataclass(frozen=True)
class PowerSnapshot:
    """
    Store external source, battery percentage and charging state.

    :param source: AC Power, Battery Power or UPS Power.
    :type source: str
    :param percent: Battery percentage, or None on batteryless systems.
    :type percent: int or None
    :param state: Reported battery state, or None without a battery.
    :type state: str or None
    """

    source: str
    percent: int | None
    state: str | None


def _add_wifi_interface(
    interface: object, found: dict[str, WiFiInterface]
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


def power_state(payload: bytes) -> PowerSnapshot:
    """
    Decode pmset source and battery status without changing settings.

    :param payload: UTF-8 output of pmset -g batt in the C locale.
    :type payload: bytes
    :return: Validated source and optional internal battery state.
    :rtype: PowerSnapshot
    :raises ValueError: If source or battery fields are unrecognized.
    :raises UnicodeDecodeError: If the output is not valid UTF-8.
    """

    lines = payload.decode("utf-8").splitlines()
    if not lines:
        raise ValueError("Missing power source")
    source_match = re.fullmatch(
        r"Now drawing from '(AC Power|Battery Power|UPS Power)'",
        lines[0].strip(),
    )
    if source_match is None:
        raise ValueError("Unrecognized power source")
    batteries = [line for line in lines[1:] if line.strip()]
    if not batteries:
        if source_match[1] != "AC Power":
            raise ValueError("Power source reports no battery")
        return PowerSnapshot(source_match[1], None, None)
    if len(batteries) != 1:
        raise ValueError("Multiple power sources require a dedicated adapter")
    match = re.search(
        r"\b(\d{1,3})%; (charging|discharging|charged|"
        r"finishing charge|AC attached|not charging);",
        batteries[0],
    )
    if match is None or not 0 <= int(match[1]) <= 100:
        raise ValueError("Invalid battery charge information")
    return PowerSnapshot(source_match[1], int(match[1]), match[2])


@dataclass(frozen=True)
class BluetoothSnapshot:
    """
    Store controller state separately from connected and paired devices.

    :param enabled: Whether the Bluetooth controller is enabled.
    :type enabled: bool
    :param devices: Connected and remembered paired inventory.
    :type devices: tuple[Device, ...]
    """

    enabled: bool
    devices: tuple[Device, ...]


def _add_bluetooth_device(
    name: object,
    details: object,
    *,
    connected: bool,
    enabled: bool,
    found: dict[str, Device],
) -> None:
    """
    Validate and add one Bluetooth identity to the inventory.

    :param name: Reported device name.
    :type name: object
    :param details: Decoded device properties.
    :type details: object
    :param connected: Whether the record is in the connected group.
    :type connected: bool
    :param enabled: Whether the controller is enabled.
    :type enabled: bool
    :param found: Device identities already encountered.
    :type found: dict[str, Device]
    :return: None.
    :rtype: None
    """

    if not isinstance(name, str) or not name.strip():
        raise ValueError("Bluetooth device name is missing")
    if not isinstance(details, dict):
        raise TypeError("Invalid Bluetooth device details")
    address = text(details, "device_address")
    normalized = address.replace("-", ":").casefold()
    if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", normalized):
        raise ValueError("Bluetooth identity is invalid or hidden")
    identity = f"{name.strip()} · Bluetooth:{normalized}"
    if identity in found:
        raise ValueError("Duplicate Bluetooth identity")
    if connected and not enabled:
        raise ValueError("Disabled controller reports connection")
    found[identity] = Device(
        identity,
        "Bluetooth",
        text(details, "device_minorType", required=False),
        connected,
        DeviceIdentity(
            "Bluetooth",
            (
                ("name", name.strip()),
                ("address", normalized),
                ("vendor_id", identifier(details, "device_vendorID")),
                ("product_id", identifier(details, "device_productID")),
                (
                    "serial_num",
                    text(details, "device_serialNumber", required=False),
                ),
                ("type", text(details, "device_minorType", required=False)),
            ),
        ),
    )


def _add_bluetooth_records(
    controller: dict[str, object],
    key: str,
    enabled: bool,
    found: dict[str, Device],
) -> None:
    """
    Validate one connected or disconnected profiler record group.

    :param controller: Decoded Bluetooth controller.
    :type controller: dict[str, object]
    :param key: Device group in the profiler report.
    :type key: str
    :param enabled: Whether the controller is enabled.
    :type enabled: bool
    :param found: Device identities already encountered.
    :type found: dict[str, Device]
    :return: None.
    :rtype: None
    """

    records = controller.get(key, [])
    if not isinstance(records, list):
        raise TypeError("Bluetooth device records must contain a list")
    for record in records:
        if not isinstance(record, dict):
            raise TypeError("Invalid Bluetooth device record")
        for name, details in record.items():
            _add_bluetooth_device(
                name,
                details,
                connected=key == "device_connected",
                enabled=enabled,
                found=found,
            )


def _bluetooth_controller(payload: bytes) -> tuple[dict[str, object], bool]:
    """
    Validate the Bluetooth profiler section and controller state.

    :param payload: Complete Bluetooth profiler XML property list.
    :type payload: bytes
    :return: Controller record and enabled state.
    :rtype: tuple[dict[str, object], bool]
    """

    data: object = plistlib.loads(payload)
    if not isinstance(data, list):
        raise TypeError("Bluetooth report must contain a list")
    if len(data) != 1 or not isinstance(data[0], dict):
        raise ValueError("Bluetooth report must contain one section")
    section = data[0]
    if section.get("_dataType") != "SPBluetoothDataType":
        raise ValueError("Unexpected Bluetooth data section")
    items = section.get("_items")
    if not isinstance(items, list) or len(items) != 1:
        raise ValueError("Bluetooth controller inventory is unavailable")
    controller = items[0]
    if not isinstance(controller, dict):
        raise TypeError("Invalid Bluetooth controller record")
    properties = controller.get("controller_properties")
    if not isinstance(properties, dict):
        raise TypeError("Bluetooth controller state is missing")
    state = properties.get("controller_state")
    if state not in ("attrib_on", "attrib_off"):
        raise ValueError("Unrecognized Bluetooth controller state")
    enabled = state == "attrib_on"
    return controller, enabled


def bluetooth_devices(payload: bytes) -> BluetoothSnapshot:
    """
    Decode Bluetooth controller and paired inventory from macOS XML.

    :param payload: Complete Bluetooth profiler XML property list.
    :type payload: bytes
    :return: Validated controller and connection snapshot.
    :rtype: BluetoothSnapshot
    :raises ValueError: If controller or device identity is invalid.
    :raises TypeError: If report containers have unexpected types.
    """

    controller, enabled = _bluetooth_controller(payload)
    found: dict[str, Device] = {}
    for key in ("device_connected", "device_not_connected"):
        _add_bluetooth_records(controller, key, enabled, found)
    return BluetoothSnapshot(enabled, tuple(found.values()))


def usb_devices(payload: bytes) -> tuple[Device, ...]:
    """
    Extract external USB identities from a system_profiler XML snapshot.

    :param payload: Complete XML property list returned by macOS.
    :type payload: bytes
    :return: Connected devices, keyed by serial and bus location.
    :rtype: tuple[Device, ...]
    :raises ValueError: If snapshot structure or identity is invalid.
    :raises TypeError: If a decoded record has an unexpected type.
    """

    data = plistlib.loads(payload)
    if not isinstance(data, list):
        raise TypeError("USB report must contain a list")
    if len(data) != 1 or not isinstance(data[0], dict):
        raise ValueError("USB report must contain one data section")
    if data[0].get("_dataType") != "SPUSBDataType":
        raise ValueError("USB report has an unexpected data section")
    if "_items" not in data[0]:
        raise ValueError("USB report is missing device inventory")
    found: dict[str, Device] = {}

    def visit(node: object) -> None:
        """
        Walk nested USB buses while validating device record structure.

        :param node: Profiler bus or device dictionary.
        :type node: object
        :return: None.
        :rtype: None
        """

        if not isinstance(node, dict):
            raise TypeError("USB record must contain a dictionary")
        if (
            "Built-in_Device" not in node
            and "vendor_id" in node
            and "product_id" in node
        ):
            vendor = text(node, "vendor_id").split(" ", 1)[0]
            product = text(node, "product_id").split(" ", 1)[0]
            location = text(node, "location_id")
            serial = text(node, "serial_num", required=False)
            name = text(node, "_name")
            identity = f"{name} · {vendor}:{product}:{serial}:{location}"
            if identity in found:
                raise ValueError("Duplicate USB identity in snapshot")
            found[identity] = Device(
                identity,
                "USB",
                text(node, "manufacturer", required=False),
                True,
                DeviceIdentity(
                    "USB",
                    (
                        ("name", name),
                        ("vendor_id", identifier(node, "vendor_id")),
                        ("product_id", identifier(node, "product_id")),
                        ("serial_num", serial),
                        (
                            "manufacturer",
                            text(node, "manufacturer", required=False),
                        ),
                        ("location", location),
                        *(
                            (
                                (
                                    "bcd_device",
                                    text(node, "bcd_device", required=False),
                                ),
                            )
                            if "bcd_device" in node
                            else ()
                        ),
                    ),
                ),
            )
        children = node.get("_items", [])
        if not isinstance(children, list):
            raise TypeError("USB child records must contain a list")
        for child in children:
            visit(child)

    for record in data:
        visit(record)
    return tuple(found.values())


def text(record: dict[str, object], key: str, *, required: bool = True) -> str:
    """
    Read a profiler string without inventing missing device identities.

    :param record: Device dictionary decoded from the property list.
    :type record: dict[str, object]
    :param key: Profiler field name.
    :type key: str
    :param required: Whether a nonempty field is required.
    :type required: bool
    :return: Trimmed field, or an empty optional field.
    :rtype: str
    :raises ValueError: If a required or supplied field is invalid.
    """

    value = record.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f"Invalid USB field: {key}")
    return value.strip()


def identifier(record: dict[str, object], key: str) -> str:
    """
    Normalize hexadecimal model identifiers like the legacy monitor.

    :param record: Profiler properties.
    :type record: dict[str, object]
    :param key: Optional model identifier property.
    :type key: str
    :return: Lowercase hexadecimal digits or original nonhex identifier.
    :rtype: str
    """

    value = text(record, key, required=False)
    match = re.search(r"0x([0-9a-fA-F]{4})", value)
    return match[1].lower() if match else value


class ProfilerMonitor(QObject):
    """
    Poll profiler snapshots without overlapping acquisitions.
    """

    updated = Signal(object)
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        """
        Prepare an idle monitor without querying devices.

        :param parent: Qt owner responsible for monitor lifetime.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.running = False
        self.sensor = "USB"
        self.process = QProcess(self)
        self.process.setProgram("/usr/sbin/system_profiler")
        self.process.setArguments(
            ["SPUSBDataType", "-xml", "-detailLevel", "full"]
        )
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("LC_ALL", "C")
        self.process.setProcessEnvironment(environment)
        self.process.finished.connect(self.completed)
        self.process.errorOccurred.connect(self.process_error)
        process = self.process
        self.destroyed.connect(lambda: retire_process(process))
        self.poll = QTimer(self)
        self.poll.setInterval(5000)
        self.poll.timeout.connect(self.acquire)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setInterval(10000)
        self.deadline.timeout.connect(self.timed_out)
        self.rejected = False
        self._restart_pending = False

    def start(self) -> None:
        """
        Begin observation and acquire the initial baseline immediately.

        :return: None.
        :rtype: None
        """

        self.running = True
        self._restart_pending = (
            self.rejected
            and self.process.state() != QProcess.ProcessState.NotRunning
        )
        self.poll.start()
        self.acquire()

    def acquire(self) -> None:
        """
        Start one profiler process when the previous poll has finished.

        :return: None.
        :rtype: None
        """

        if (
            not self.running
            or self.process.state() != QProcess.ProcessState.NotRunning
        ):
            return
        self.rejected = False
        self._restart_pending = False
        self.process.start()
        self.deadline.start()

    def report_error(self, message: str) -> None:
        """
        Log and expose failure without publishing empty inventory.

        :param message: Failure detail for the visible status.
        :type message: str
        :return: None.
        :rtype: None
        """

        if self.rejected or not self.running:
            return
        self.rejected = True
        LOGGER.error(f"{self.sensor} observation failed: {message}")
        self.failed.emit(message)

    def process_error(self, error: QProcess.ProcessError) -> None:
        """
        Surface a launch or process error to the controller.

        :param error: Qt process error category.
        :type error: QProcess.ProcessError
        :return: None.
        :rtype: None
        """

        self.deadline.stop()
        self.report_error(f"{error.name}: {self.process.errorString()}")
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()

    def timed_out(self) -> None:
        """
        Reject and terminate acquisitions exceeding ten seconds.

        :return: None.
        :rtype: None
        """

        self.report_error(
            f"{self.sensor} acquisition exceeded "
            f"{self.deadline.interval() // 1000} seconds"
        )
        self.process.kill()

    def completed(
        self, exit_code: int, exit_status: QProcess.ExitStatus
    ) -> None:
        """
        Publish a validated snapshot on the Qt main thread.

        :param exit_code: Profiler process exit code.
        :type exit_code: int
        :param exit_status: Normal or crashed termination category.
        :type exit_status: QProcess.ExitStatus
        :return: None.
        :rtype: None
        """

        self.deadline.stop()
        payload = bytes(self.process.readAllStandardOutput().data())
        errors = bytes(self.process.readAllStandardError().data())
        if not self.running or self.rejected:
            if self.running and self._restart_pending:
                self.acquire()
            return
        if exit_code != 0 or exit_status != QProcess.ExitStatus.NormalExit:
            self.report_error(
                f"Profiler exit {exit_code}: "
                f"{errors.decode('utf-8', errors='replace')}"
            )
            return
        try:
            devices = self.parse_snapshot(payload)
        except (
            ValueError,
            TypeError,
            plistlib.InvalidFileException,
            ExpatError,
            UnicodeDecodeError,
        ) as error:
            self.report_error(str(error))
            return
        self.updated.emit(devices)

    def parse_snapshot(self, payload: bytes) -> object:
        """
        Decode a successful acquisition using this adapter's parser.

        :param payload: Complete profiler XML output.
        :type payload: bytes
        :return: Validated sensor snapshot.
        :rtype: object
        """

        return usb_devices(payload)

    def stop(self) -> None:
        """
        Stop polling and kill the owned child without blocking Qt.

        :return: None.
        :rtype: None
        """

        self.running = False
        self.rejected = True
        self._restart_pending = False
        self.poll.stop()
        self.deadline.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()


class USBMonitor(ProfilerMonitor):
    """
    Reconcile IOKit changes with authoritative profiler snapshots.
    """

    uncertain = Signal()
    degraded = Signal()
    _native_failed = Signal(int)

    def __init__(self, parent: QObject | None = None) -> None:
        """
        Prepare event-driven observation and bounded polling fallback.

        :param parent: Qt owner responsible for monitor lifetime.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.poll.setInterval(2000)
        self._generation = 0
        self._native = USBNotifications(
            self._device_changed,
            lambda: self._native_failed.emit(self._generation),
        )
        self._native_failed.connect(
            self._notification_failed, Qt.ConnectionType.QueuedConnection
        )
        self._native_active = False
        self._events: list[USBRegistryEvent] = []
        self._inflight_events: list[USBRegistryEvent] = []
        self._pending = False
        self._last_snapshot: tuple[Device, ...] | None = None
        self._parsed_snapshot: tuple[Device, ...] | None = None
        self._event_deadline = QTimer(self)
        self._event_deadline.setSingleShot(True)
        self._event_deadline.setInterval(2000)
        self._event_deadline.timeout.connect(self._events_timed_out)
        self._wake_timer = QTimer(self)
        self._wake_timer.setInterval(5000)
        self._wake_timer.timeout.connect(self._check_wake)
        self._awake_at = 0.0
        self._continuous_at = 0.0

    def start(self) -> None:
        """
        Arm notifications before requesting the initial inventory.

        :return: None.
        :rtype: None
        """

        if self.running:
            return
        self._events.clear()
        self._event_deadline.stop()
        self._inflight_events.clear()
        self._pending = False
        self._last_snapshot = None
        self._awake_at = monotonic()
        self._continuous_at = continuous_monotonic()
        self._generation += 1
        try:
            self._native.start()
        except (
            USBNotificationError,
            OSError,
            ValueError,
            AttributeError,
        ) as error:
            LOGGER.error(
                "USB notifications unavailable: %s", type(error).__name__
            )
            self._native_active = False
            self.poll.setInterval(2000)
        else:
            self._native_active = True
            self.poll.setInterval(30_000)
        super().start()
        self._wake_timer.start()
        if not self._native_active:
            self.degraded.emit()

    def _fallback(self) -> None:
        """
        Retire a broken subscription and restore old polling.

        :return: None.
        :rtype: None
        """

        if not self.running or not self._native_active:
            return
        self._native_active = False
        self._generation += 1
        self._native.stop()
        self.poll.setInterval(2000)
        self.degraded.emit()
        self.acquire()

    def _notification_failed(self, generation: int) -> None:
        """
        Report an event-processing failure before reverting to polling.

        :param generation: Subscription that reported the failure.
        :type generation: int
        :return: None.
        :rtype: None
        """

        if (
            self.running
            and self._native_active
            and generation == self._generation
        ):
            self.uncertain.emit()
            self._fallback()

    def _check_wake(self) -> None:
        """
        Re-register and reconcile after a sleep-inclusive clock gap.

        :return: None.
        :rtype: None
        """

        awake = monotonic()
        continuous = continuous_monotonic()
        slept = (continuous - self._continuous_at) - (awake - self._awake_at)
        self._awake_at, self._continuous_at = awake, continuous
        if not self.running:
            return
        if self._native_active and not self._native.valid():
            LOGGER.error("USB notification iterator became invalid")
            self._fallback()
            return
        if slept < 2:
            return
        if self._native_active:
            self._generation += 1
            self._native.stop()
            try:
                self._native.start()
            except (
                USBNotificationError,
                OSError,
                ValueError,
                AttributeError,
            ) as error:
                LOGGER.error(
                    "USB notification restart failed: %s", type(error).__name__
                )
                self._fallback()
                return
        self.acquire()

    def _device_changed(self, event: USBRegistryEvent) -> None:
        """
        Preserve events that arrive while a profiler scan is running.

        :param event: Captured registry transition.
        :type event: USBRegistryEvent
        :return: None.
        :rtype: None
        """

        if not self.running:
            return
        if not self._event_deadline.isActive():
            self._event_deadline.start()
        if len(self._events) >= 256:
            self._native_failed.emit(self._generation)
            return
        self._events.append(event)
        self.acquire()

    def _events_timed_out(self) -> None:
        """
        Report unresolved changes without waiting for a quiet scan.

        :return: None.
        :rtype: None
        """

        if self.running and (self._events or self._inflight_events):
            LOGGER.warning("USB changes remained unverified for two seconds")
            self.uncertain.emit()

    def acquire(self) -> None:
        """
        Serialize snapshots and retain concurrent event notifications.

        :return: None.
        :rtype: None
        """

        if not self.running:
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self._pending = True
            return
        self._pending = False
        self._inflight_events, self._events = self._events, []
        self._parsed_snapshot = None
        super().acquire()
        if self.rejected:
            self.deadline.stop()

    def process_error(self, error: QProcess.ProcessError) -> None:
        """
        Account for events when a profiler process cannot be started.

        :param error: Qt process error category.
        :type error: QProcess.ProcessError
        :return: None.
        :rtype: None
        """

        super().process_error(error)
        if (
            error == QProcess.ProcessError.FailedToStart
            and self.running
            and not self._restart_pending
            and self._inflight_events
        ):
            self._inflight_events.clear()
            self.uncertain.emit()

    def parse_snapshot(self, payload: bytes) -> tuple[Device, ...]:
        """
        Retain a validated snapshot for event reconciliation.

        :param payload: Profiler property-list output.
        :type payload: bytes
        :return: Validated USB devices.
        :rtype: tuple[Device, ...]
        """

        self._parsed_snapshot = usb_devices(payload)
        return self._parsed_snapshot

    @staticmethod
    def _registry_identity(device: Device) -> USBRegistryIdentity | None:
        """
        Match a registry entry without changing approval identity.

        :param device: Profiler device.
        :type device: Device
        :return: Comparable instance identity, or None when invalid.
        :rtype: USBRegistryIdentity or None
        """

        if device.identity is None:
            return None
        attributes = dict(device.identity.attributes)
        try:
            return USBRegistryIdentity(
                int(attributes["vendor_id"], 16),
                int(attributes["product_id"], 16),
                int(attributes["location"].split(" ", 1)[0], 16),
                attributes["serial_num"],
            )
        except (KeyError, ValueError):
            return None

    @classmethod
    def _events_unresolved(
        cls,
        previous: tuple[Device, ...],
        current: tuple[Device, ...],
        events: list[USBRegistryEvent],
    ) -> bool:
        """
        Match each registry event against one inventory transition.

        :param previous: Last accepted profiler inventory.
        :type previous: tuple[Device, ...]
        :param current: Newly acquired profiler inventory.
        :type current: tuple[Device, ...]
        :param events: Events collected for this acquisition.
        :type events: list[USBRegistryEvent]
        :return: Whether any event cannot be accounted for.
        :rtype: bool
        """

        before: Counter[USBRegistryIdentity | None] = Counter(
            cls._registry_identity(device) for device in previous
        )
        after: Counter[USBRegistryIdentity | None] = Counter(
            cls._registry_identity(device) for device in current
        )
        changes: dict[str, Counter[USBRegistryIdentity | None]] = {
            "connected": after - before,
            "disconnected": before - after,
        }
        unresolved = False
        for event in events:
            available = changes[event.direction]
            if event.identity is None or available[event.identity] <= 0:
                unresolved = True
            else:
                available[event.identity] -= 1
        return unresolved

    def completed(
        self, exit_code: int, exit_status: QProcess.ExitStatus
    ) -> None:
        """
        Reconcile events and repeat interrupted snapshots.

        :param exit_code: Native process exit code.
        :type exit_code: int
        :param exit_status: Process completion classification.
        :type exit_status: QProcess.ExitStatus
        :return: None.
        :rtype: None
        """

        if not self.running or self._restart_pending:
            super().completed(exit_code, exit_status)
            return
        if (
            self.running
            and not self.rejected
            and self._events
            and exit_code == 0
            and exit_status == QProcess.ExitStatus.NormalExit
        ):
            self.rejected = True
            super().completed(exit_code, exit_status)
            self.rejected = False
            self._events = self._inflight_events + self._events
            self._inflight_events = []
            if len(self._events) > 256:
                self._events.clear()
                self.uncertain.emit()
                self._fallback()
            else:
                self.acquire()
            return
        super().completed(exit_code, exit_status)
        if not self.running:
            return
        snapshot = self._parsed_snapshot
        if snapshot is not None and not self.rejected:
            self._event_deadline.stop()
            unresolved = self._events_unresolved(
                self._last_snapshot or (), snapshot, self._inflight_events
            )
            self._last_snapshot = snapshot
            if unresolved:
                self.uncertain.emit()
            self._inflight_events.clear()
        elif self._inflight_events:
            self._event_deadline.stop()
            self._inflight_events.clear()
            self.uncertain.emit()
        if self._pending or self._events:
            self.acquire()

    def stop(self) -> None:
        """
        Retire callbacks and discard only work from the stopped session.

        :return: None.
        :rtype: None
        """

        self._native_active = False
        self._generation += 1
        self._wake_timer.stop()
        self._event_deadline.stop()
        self._native.stop()
        self._events.clear()
        self._inflight_events.clear()
        self._pending = False
        self._last_snapshot = None
        super().stop()


class BluetoothMonitor(ProfilerMonitor):
    """
    Reuse bounded asynchronous acquisition for Bluetooth inventory.
    """

    def __init__(self, parent: QObject | None = None) -> None:
        """
        Configure Bluetooth acquisition without privileged APIs.

        :param parent: Qt owner responsible for adapter lifetime.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.sensor = "Bluetooth"
        self.process.setArguments(
            ["SPBluetoothDataType", "-xml", "-detailLevel", "full"]
        )

    def parse_snapshot(self, payload: bytes) -> BluetoothSnapshot:
        """
        Decode controller availability and paired device connections.

        :param payload: Complete profiler Bluetooth XML output.
        :type payload: bytes
        :return: Validated Bluetooth snapshot.
        :rtype: BluetoothSnapshot
        """

        return bluetooth_devices(payload)


class WiFiReadSignals(QObject):
    """
    Deliver a retained native reader's result to the owning Qt thread.
    """

    completed = Signal(int, object, str)


class WiFiMonitor(QObject):
    """
    Gate asynchronous CoreWLAN acquisition on location authorization.
    """

    updated = Signal(object)
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        """
        Prepare inert permission and bounded, nonoverlapping reads.

        :param parent: Qt lifetime owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.running = False
        self._generation = 0
        self._busy = False
        self._signals = WiFiReadSignals()
        self._signals.completed.connect(
            self._completed, Qt.ConnectionType.QueuedConnection
        )
        self.location = LocationPermission(self)
        self.location.finished.connect(self._permission_finished)
        self.poll = QTimer(self)
        self.poll.setInterval(10000)
        self.poll.timeout.connect(self.acquire)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setInterval(20000)
        self.deadline.timeout.connect(self._timed_out)

    def start(self) -> None:
        """
        Request location access only when WLAN monitoring is enabled.

        :return: None.
        :rtype: None
        """

        self.running = True
        self.poll.start()
        if self.location.status() == Qt.PermissionStatus.Granted:
            self.acquire()
        else:
            self.deadline.start()
            self.location.request()

    def stop(self) -> None:
        """
        Reject late permission/read replies without blocking shutdown.

        :return: None.
        :rtype: None
        """

        self.running = False
        self._generation += 1
        self.poll.stop()
        self.deadline.stop()

    def _permission_finished(self, granted: bool, detail: str) -> None:
        """
        Start native acquisition only after authorization succeeds.

        :param granted: Whether location access was granted.
        :type granted: bool
        :param detail: Sanitized failure explanation.
        :type detail: str
        :return: None.
        :rtype: None
        """

        if not self.running:
            return
        self.deadline.stop()
        if granted:
            self.acquire()
        else:
            self._fail(detail)

    def acquire(self) -> None:
        """
        Run at most one native read, never on the protection/UI thread.

        :return: None.
        :rtype: None
        """

        if not self.running or self._busy or self.location.pending:
            return
        if self.location.status() != Qt.PermissionStatus.Granted:
            self._fail(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Wi-Fi identity unavailable: allow Location Services "
                    "and enable Wi-Fi monitoring again.",
                )
            )
            return
        generation = self._generation
        signals = self._signals
        self._busy = True
        self.deadline.start()

        def read() -> None:
            """
            Isolate native failures without leaking SSIDs into logs.

            :return: None.
            :rtype: None
            """

            try:
                from core.platform.wifi import current_interfaces

                snapshot = tuple(
                    WiFiInterface(*values) for values in current_interfaces()
                )
            except Exception:  # noqa: BLE001 -- Native bridge boundary.
                signals.completed.emit(generation, (), "native")
            else:
                signals.completed.emit(generation, snapshot, "")

        try:
            threading.Thread(
                target=read, name="swiftguard-wifi", daemon=True
            ).start()
        except RuntimeError:
            self._busy = False
            self.deadline.stop()
            self._fail(
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "Wi-Fi acquisition could not be started."
                )
            )

    def _completed(
        self, generation: int, snapshot: tuple[WiFiInterface, ...], error: str
    ) -> None:
        """
        Publish fresh authorized data, not results from stopped sources.

        :param generation: Acquisition lifecycle generation.
        :type generation: int
        :param snapshot: Native physical-interface snapshot.
        :type snapshot: tuple[WiFiInterface, ...]
        :param error: Sanitized native failure category.
        :type error: str
        :return: None.
        :rtype: None
        """

        self._busy = False
        if not self.running:
            return
        if generation != self._generation:
            self.acquire()
            return
        self.deadline.stop()
        if error or self.location.status() != Qt.PermissionStatus.Granted:
            self._fail(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Wi-Fi acquisition or location access failed.",
                )
            )
        elif any(item.connected and item.ssid is None for item in snapshot):
            self._fail(
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Connected Wi-Fi identity is unavailable. Check Location "
                    "Services; this is not proof of a network change.",
                )
            )
        else:
            self.updated.emit(snapshot)

    def _timed_out(self) -> None:
        """
        Expose stalled authorization or reads without overlapping work.

        :return: None.
        :rtype: None
        """

        self._generation += 1
        self._fail(
            QT_TRANSLATE_NOOP(
                "swiftGuard", "Wi-Fi authorization or acquisition timed out."
            )
        )

    def _fail(self, detail: str) -> None:
        """
        Report unavailable observation rather than a fabricated change.

        :param detail: Nonsecret failure category for presentation.
        :type detail: str
        :return: None.
        :rtype: None
        """

        LOGGER.warning(f"Wi-Fi monitoring unavailable: {detail}")
        self.failed.emit(detail)


class PowerMonitor(ProfilerMonitor):
    """
    Observe power through lightweight pmset rather than full profiling.
    """

    def __init__(self, parent: QObject | None = None) -> None:
        """
        Configure a read-only power query.

        :param parent: Qt lifetime owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.sensor = "Power"
        self.process.setProgram("/usr/bin/pmset")
        self.process.setArguments(["-g", "batt"])

    def parse_snapshot(self, payload: bytes) -> PowerSnapshot:
        """
        Decode source and battery information.

        :param payload: Complete pmset output.
        :type payload: bytes
        :return: Power snapshot.
        :rtype: PowerSnapshot
        """

        return power_state(payload)
