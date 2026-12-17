#!/usr/bin/env python3

"""
protection/monitor.py: Read-only macOS device, WLAN and power
observation.

Adapt the legacy monitor's system_profiler USB and Bluetooth extraction.
Keep acquisition asynchronous, bounded and separate from UI rendering.
No legacy modules, helper commands or alarm actions are invoked.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import logging
import plistlib
import threading
from collections import Counter
from collections.abc import Callable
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

from core.platform.bluetooth_notifications import BluetoothNotifications
from core.platform.clock import continuous_monotonic
from core.platform.location import LocationPermission
from core.platform.power_notifications import PowerNotifications
from core.platform.processes import retire_process
from core.platform.usb_notifications import (
    USBNotificationError,
    USBNotifications,
    USBRegistryEvent,
)
from core.platform.wifi_notifications import WiFiNotifications
from core.protection.bluetooth_inventory import (
    BluetoothSnapshot,
    _add_bluetooth_device,  # noqa: F401
    _add_bluetooth_records,  # noqa: F401
    _bluetooth_controller,  # noqa: F401
    bluetooth_devices,
)
from core.protection.devices import Device, DeviceIdentity  # noqa: F401
from core.protection.power_inventory import PowerSnapshot, power_state
from core.protection.profiler_fields import identifier, text  # noqa: F401
from core.protection.profiler_types import ProfilerTypes
from core.protection.sensor_events import EventSource, SensorEvents
from core.protection.usb_inventory import USBInventoryCounts, usb_devices
from core.protection.wifi_inventory import (
    WiFiInterface,
    _add_wifi_interface,  # noqa: F401
    _wifi_inventory,  # noqa: F401
    wifi_interfaces,  # noqa: F401
)
from presentation.i18n import QT_TRANSLATE_NOOP

LOGGER = logging.getLogger(__name__)


class ProfilerMonitor(QObject):
    """
    Poll profiler snapshots without overlapping acquisitions.
    """

    updated = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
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
        self._types: ProfilerTypes | None = None
        self._selected_type: str | None = None

    def configure_types(
        self,
        candidates: tuple[str, ...],
    ) -> None:
        """
        Configure asynchronous profiler type discovery.

        :return: None.
        :rtype: None
        """

        self._types = ProfilerTypes(candidates, self)
        self._types.selected.connect(self._type_selected)
        self._types.failed.connect(self.report_error)

    def _type_selected(
        self,
        selected: str,
    ) -> None:
        """
        Start the snapshot after successful discovery.

        :return: None.
        :rtype: None
        """

        if not self.running:
            return
        self._selected_type = selected
        self.process.setArguments([selected, "-xml", "-detailLevel", "full"])
        LOGGER.info("%s profiler data type: %s", self.sensor, selected)
        self.acquire()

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
        if self._types is not None and self._selected_type is None:
            self.rejected = False
            self._types.start()
            return
        self.rejected = False
        self._restart_pending = False
        self.process.start()
        self.deadline.start()

    def report_error(
        self,
        message: str,
    ) -> None:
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

    def process_error(
        self,
        error: QProcess.ProcessError,
    ) -> None:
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
        self,
        exit_code: int,
        exit_status: QProcess.ExitStatus,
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

    def parse_snapshot(
        self,
        payload: bytes,
    ) -> object:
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
        if self._types is not None:
            self._types.stop()
            self._selected_type = None
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()


class USBMonitor(ProfilerMonitor):
    """
    Reconcile IOKit changes with authoritative profiler snapshots.
    """

    uncertain = Signal()
    degraded = Signal()
    _native_failed = Signal(int)

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Prepare event-driven observation and bounded polling fallback.

        :param parent: Qt owner responsible for monitor lifetime.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.configure_types(("SPUSBHostDataType", "SPUSBDataType"))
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
        self._diagnostic_counts: USBInventoryCounts | None = None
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
        self._diagnostic_counts = None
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
            self.poll.setInterval(120_000)
        LOGGER.info(
            "USB monitoring started: native_events=%s interval_seconds=%d",
            self._native_active,
            self.poll.interval() // 1000,
        )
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
        LOGGER.warning("USB notifications failed; using polling fallback")
        self._native_active = False
        self._generation += 1
        self._native.stop()
        self.poll.setInterval(2000)
        self.degraded.emit()
        self.acquire()

    def report_error(
        self,
        message: str,
    ) -> None:
        """
        Retry failed USB observations at the fallback cadence.

        :return: None.
        :rtype: None
        """

        self.poll.setInterval(2000)
        super().report_error(message)

    def _notification_failed(
        self,
        generation: int,
    ) -> None:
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

    def _device_changed(
        self,
        event: USBRegistryEvent,
    ) -> None:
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
        if self._types is not None and self._selected_type is None:
            super().acquire()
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

    def process_error(
        self,
        error: QProcess.ProcessError,
    ) -> None:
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

    def parse_snapshot(
        self,
        payload: bytes,
    ) -> tuple[Device, ...]:
        """
        Retain a validated snapshot for event reconciliation.

        :param payload: Profiler property-list output.
        :type payload: bytes
        :return: Validated USB devices.
        :rtype: tuple[Device, ...]
        """

        counts = USBInventoryCounts()
        try:
            data = plistlib.loads(payload)
            if self._selected_type is not None and (
                not isinstance(data, list)
                or len(data) != 1
                or not isinstance(data[0], dict)
                or data[0].get("_dataType") != self._selected_type
            ):
                raise ValueError("Unexpected USB profiler data type")
            self._parsed_snapshot = usb_devices(payload, counts=counts)
        except (
            ValueError,
            TypeError,
            plistlib.InvalidFileException,
            ExpatError,
            UnicodeDecodeError,
        ):
            LOGGER.warning(
                "USB inventory rejected: accepted_before_error=%d",
                counts.accepted,
            )
            raise
        if counts != self._diagnostic_counts or self._inflight_events:
            LOGGER.info(
                "USB inventory: accepted=%d builtin=%d "
                "missing_vendor=%d missing_product=%d unidentified_leaves=%d",
                counts.accepted,
                counts.builtin,
                counts.missing_vendor,
                counts.missing_product,
                counts.unidentified_leaves,
            )
            self._diagnostic_counts = counts
        return self._parsed_snapshot

    @staticmethod
    def _registry_identity(
        device: Device,
    ) -> tuple[int, int, int | None, str] | None:
        """
        Match a registry entry without changing approval identity.

        :param device: Profiler device.
        :type device: Device
        :return: Comparable instance identity, or None when invalid.
        :rtype: tuple[int, int, int or None, str] or None
        """

        if device.identity is None:
            return None
        attributes = dict(device.identity.attributes)
        try:
            location = attributes.get("location", "")
            return (
                int(attributes["vendor_id"], 16),
                int(attributes["product_id"], 16),
                int(location.split(" ", 1)[0], 16) if location else None,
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

        before = Counter(cls._registry_identity(device) for device in previous)
        after = Counter(cls._registry_identity(device) for device in current)
        changes = {
            "connected": after - before,
            "disconnected": before - after,
        }
        unresolved = False
        missing_identity = 0
        unmatched = 0
        pending: list[USBRegistryEvent] = []
        for event in events:
            available = changes[event.direction]
            if event.identity is None:
                unresolved = True
                missing_identity += 1
            else:
                identity = event.identity
                exact = (
                    identity.vendor,
                    identity.product,
                    identity.location,
                    identity.serial,
                )
                if available[exact] > 0:
                    available[exact] -= 1
                else:
                    pending.append(event)

        def matches(
            event: USBRegistryEvent,
            candidate: tuple[int, int, int | None, str] | None,
        ) -> bool:
            """
            Compare a location-free transition to a registry event.

            :return: Whether all available identifying fields agree.
            :rtype: bool
            """

            identity = event.identity
            if identity is None or candidate is None:
                return False
            vendor, product, location, serial = candidate
            return (
                location is None
                and vendor == identity.vendor
                and product == identity.product
                and (not serial or serial == identity.serial)
            )

        for event in pending:
            available = changes[event.direction]
            candidates = [
                candidate
                for candidate, count in available.items()
                if count > 0 and matches(event, candidate)
            ]
            if (
                len(candidates) == 1
                and available[candidates[0]] == 1
                and sum(
                    other.direction == event.direction
                    and matches(other, candidates[0])
                    for other in pending
                )
                == 1
            ):
                available[candidates[0]] -= 1
            else:
                unresolved = True
                unmatched += 1
        if events:
            LOGGER.info(
                "USB reconciliation: previous=%d current=%d "
                "connected_events=%d disconnected_events=%d "
                "missing_identity=%d unmatched=%d",
                len(previous),
                len(current),
                sum(event.direction == "connected" for event in events),
                sum(event.direction == "disconnected" for event in events),
                missing_identity,
                unmatched,
            )
        return unresolved

    def completed(
        self,
        exit_code: int,
        exit_status: QProcess.ExitStatus,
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
            if self._native_active:
                self.poll.setInterval(120_000)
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


class EventProfilerMonitor(ProfilerMonitor):
    """
    Reconcile event-triggered subprocess reads without overlap.
    """

    degraded = Signal()

    def __init__(
        self,
        sensor: str,
        create: Callable[
            [Callable[..., None], Callable[[], None]], EventSource
        ],
        parent: QObject | None = None,
    ) -> None:
        """
        Prepare event-driven reads with the existing fast fallback.

        :param sensor: Nonsecret sensor name.
        :type sensor: str
        :param create: Construct a native event subscription.
        :type create: Callable
        :param parent: Qt owner responsible for monitor lifetime.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.sensor = sensor
        self._event_pending = False
        self._events = SensorEvents(
            self, sensor, self.poll, 5000, create, self._event_changed
        )
        self._events.degraded.connect(self.degraded)
        self.updated.connect(self._read_succeeded)

    def start(self) -> None:
        """
        Register events before acquiring the initial inventory.

        :return: None.
        :rtype: None
        """

        if self.running:
            return
        self._event_pending = False
        self._events.start()
        super().start()

    def _event_changed(
        self,
        args: tuple[object, ...],
    ) -> None:
        """
        Request an acquisition after a sensor transition.

        :param args: Event metadata, when supplied by the source.
        :type args: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        if not self.running:
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self._event_pending = True
        else:
            self.acquire()

    def report_error(
        self,
        message: str,
    ) -> None:
        """
        Retry a failed acquisition at the original polling cadence.

        :param message: Failure detail for the visible status.
        :type message: str
        :return: None.
        :rtype: None
        """

        self.poll.setInterval(5000)
        super().report_error(message)

    def _read_succeeded(
        self,
        snapshot: object,
    ) -> None:
        """
        Restore reconciliation cadence after a validated read.

        :param snapshot: Successfully decoded sensor data.
        :type snapshot: object
        :return: None.
        :rtype: None
        """

        if self.running and self._events.active:
            self.poll.setInterval(120_000)

    def completed(
        self,
        exit_code: int,
        exit_status: QProcess.ExitStatus,
    ) -> None:
        """
        Repeat once if an event arrived during acquisition.

        :param exit_code: Native process exit code.
        :type exit_code: int
        :param exit_status: Process completion classification.
        :type exit_status: QProcess.ExitStatus
        :return: None.
        :rtype: None
        """

        super().completed(exit_code, exit_status)
        if self.running and self._event_pending:
            self._event_pending = False
            self.acquire()

    def stop(self) -> None:
        """
        Retire the subscription and the owned process.

        :return: None.
        :rtype: None
        """

        self._events.stop()
        self._event_pending = False
        super().stop()


class BluetoothMonitor(EventProfilerMonitor):
    """
    Reuse bounded asynchronous acquisition for Bluetooth inventory.
    """

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Configure Bluetooth acquisition without privileged APIs.

        :param parent: Qt owner responsible for adapter lifetime.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__("Bluetooth", BluetoothNotifications, parent)
        self.configure_types(("SPBluetoothDataType",))
        self.process.setArguments(
            ["SPBluetoothDataType", "-xml", "-detailLevel", "full"]
        )

    def parse_snapshot(
        self,
        payload: bytes,
    ) -> BluetoothSnapshot:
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
    degraded = Signal()

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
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
        self._event_pending = False
        self._signals = WiFiReadSignals()
        self._signals.completed.connect(
            self._completed, Qt.ConnectionType.QueuedConnection
        )
        self.location = LocationPermission(self)
        self.location.finished.connect(self._permission_finished)
        self.poll = QTimer(self)
        self.poll.setInterval(10000)
        self.poll.timeout.connect(self.acquire)
        self._events = SensorEvents(
            self,
            "Wi-Fi",
            self.poll,
            10000,
            WiFiNotifications,
            self._event_changed,
        )
        self._events.degraded.connect(self.degraded)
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

        if self.running:
            return
        self.running = True
        self._event_pending = False
        self._events.start()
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
        self._events.stop()
        self._event_pending = False
        self.poll.stop()
        self.deadline.stop()

    def _event_changed(
        self,
        args: tuple[object, ...],
    ) -> None:
        """
        Refresh after an event, including while a read is in flight.

        :param args: Native event metadata, if provided.
        :type args: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        if not self.running:
            return
        if self._busy or self.location.pending:
            self._event_pending = True
        else:
            self.acquire()

    def _permission_finished(
        self,
        granted: bool,
        detail: str,
    ) -> None:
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
            self._event_pending = False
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
        self,
        generation: int,
        snapshot: tuple[WiFiInterface, ...],
        error: str,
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
            if self._events.active:
                self.poll.setInterval(120_000)
            self.updated.emit(snapshot)
        if self.running and self._event_pending:
            self._event_pending = False
            self.acquire()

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

    def _fail(
        self,
        detail: str,
    ) -> None:
        """
        Report unavailable observation rather than a fabricated change.

        :param detail: Nonsecret failure category for presentation.
        :type detail: str
        :return: None.
        :rtype: None
        """

        self.poll.setInterval(10000)
        LOGGER.warning(f"Wi-Fi monitoring unavailable: {detail}")
        self.failed.emit(detail)


class PowerMonitor(EventProfilerMonitor):
    """
    Observe power through lightweight pmset rather than full profiling.
    """

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Configure a read-only power query.

        :param parent: Qt lifetime owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__("Power", PowerNotifications, parent)
        self.process.setProgram("/usr/bin/pmset")
        self.process.setArguments(["-g", "batt"])

    def parse_snapshot(
        self,
        payload: bytes,
    ) -> PowerSnapshot:
        """
        Decode source and battery information.

        :param payload: Complete pmset output.
        :type payload: bytes
        :return: Power snapshot.
        :rtype: PowerSnapshot
        """

        return power_state(payload)
