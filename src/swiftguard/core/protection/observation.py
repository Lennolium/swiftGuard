#!/usr/bin/env python3

"""
protection/observation.py: Own sensor acquisition independently of
windows.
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

from PySide6.QtCore import QObject, Signal

from core.protection.model import Device, ProtectionModel
from core.protection.monitor import (
    BluetoothMonitor,
    BluetoothSnapshot,
    PowerMonitor,
    PowerSnapshot,
    ProfilerMonitor,
    USBMonitor,
    WiFiInterface,
    WiFiMonitor,
)
from presentation.i18n import QT_TRANSLATE_NOOP

LOGGER = logging.getLogger(__name__)


class ObservationController(QObject):
    """
    Own monitor lifetimes, baseline resets and accepted sensor results.
    """

    problem_changed = Signal(str, str)

    def __init__(
        self,
        model: ProtectionModel,
        *,
        enabled: bool = True,
    ) -> None:
        """
        Prepare inert acquisition or a hardware-free fixture controller.

        :param model: Protection state receiving validated measurements.
        :type model: ProtectionModel
        :param enabled: Create live monitors, never for seeded fixtures.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        super().__init__(model)
        self._model = model
        self._started = False
        self._closed = False
        self._usb_fallback = False
        self._event_fallbacks: set[str] = set()
        self.usb: USBMonitor | None = None
        self.bluetooth: BluetoothMonitor | None = None
        self.wifi: WiFiMonitor | None = None
        self.power: PowerMonitor | None = None
        if not enabled:
            return
        model.enable_usb_observation()
        model.enable_bluetooth_observation()
        model.enable_observation("Wi-Fi")
        model.enable_observation("Power")
        self.usb = USBMonitor(self)
        self.bluetooth = BluetoothMonitor(self)
        self.wifi = WiFiMonitor(self)
        self.power = PowerMonitor(self)
        self.usb.updated.connect(self._usb_received)
        self.usb.uncertain.connect(self._usb_uncertain)
        self.usb.degraded.connect(self._usb_degraded)
        self.bluetooth.updated.connect(self._bluetooth_received)
        self.wifi.updated.connect(self._wifi_received)
        self.power.updated.connect(self._power_received)
        for sensor, event_monitor in (
            ("Bluetooth", self.bluetooth),
            ("Wi-Fi", self.wifi),
            ("Power", self.power),
        ):
            event_monitor.degraded.connect(
                lambda name=sensor: self._event_degraded(name)
            )
        for sensor, monitor in self._monitors().items():
            if monitor is None:
                raise RuntimeError(f"{sensor} monitor is unavailable")
            monitor.failed.connect(
                lambda detail, name=sensor: self._failed(name, detail)
            )
        model.sensor_changed.connect(self._sensor_changed)
        model.protection_enabled.connect(self._protection_enabled)

    def start(self) -> None:
        """
        Start each enabled source once after presentation is ready.

        :return: None.
        :rtype: None
        """

        if self._closed or self._started:
            return
        self._started = True
        for sensor, enabled in self._model.sensors.items():
            self._sensor_changed(sensor, enabled)

    def stop(self) -> None:
        """
        Retire all sources and reject late results or sensor changes.

        :return: None.
        :rtype: None
        :raises ExceptionGroup: If retiring any source failed.
        """

        if self._closed:
            return
        self._closed = True
        failures: list[Exception] = []
        for monitor in self._monitors().values():
            if monitor is None:
                continue
            try:
                monitor.stop()
            except Exception as error:  # noqa: BLE001
                LOGGER.critical(
                    f"Observation cleanup failed: {type(error).__name__}"
                )
                failures.append(error)
        if failures:
            raise ExceptionGroup("Observation cleanup failed", failures)

    def _monitors(self) -> dict[str, ProfilerMonitor | WiFiMonitor | None]:
        """
        Match canonical model sensor names to owned acquisition sources.

        :return: Monitor lookup, empty-valued in hardware-free fixtures.
        :rtype: dict[str, ProfilerMonitor or WiFiMonitor or None]
        """

        return {
            "USB": self.usb,
            "Bluetooth": self.bluetooth,
            "Wi-Fi": self.wifi,
            "Power": self.power,
        }

    def _sensor_changed(
        self,
        sensor: str,
        enabled: bool,
    ) -> None:
        """
        Restart acquisition and require reconciliation on reactivation.

        :param sensor: Canonical sensor category.
        :type sensor: str
        :param enabled: Committed monitoring selection.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        if self._closed or not self._started:
            return
        monitor = self._monitors()[sensor]
        if monitor is None:
            return
        if enabled:
            if sensor == "USB":
                self._usb_fallback = False
            self._event_fallbacks.discard(sensor)
            self._model.reset_observation(sensor)
            self._model.observation_messages[sensor] = QT_TRANSLATE_NOOP(
                "swiftGuard", "Observation starting"
            )
            monitor.start()
        else:
            monitor.stop()
            self._model.observation_messages[sensor] = QT_TRANSLATE_NOOP(
                "swiftGuard", "Sensor disabled · last known state"
            )

    def _protection_enabled(self) -> None:
        """
        Discard paused acquisitions and request fresh inventory.

        :return: None.
        :rtype: None
        """

        if self._closed or not self._started:
            return
        for sensor, monitor in self._monitors().items():
            if monitor is not None and self._model.sensors[sensor]:
                monitor.stop()
                self._sensor_changed(sensor, True)

    def _accepts(
        self,
        sensor: str,
    ) -> bool:
        """
        Ignore late signals from stopped or disabled acquisition.

        :param sensor: Canonical emitting sensor category.
        :type sensor: str
        :return: Whether this result may update protection state.
        :rtype: bool
        """

        return (
            self._started and not self._closed and self._model.sensors[sensor]
        )

    def _usb_received(
        self,
        snapshot: tuple[Device, ...],
    ) -> None:
        """
        Publish USB inventory and clear its previous acquisition error.

        :param snapshot: Validated USB inventory.
        :type snapshot: tuple[Device, ...]
        :return: None.
        :rtype: None
        """

        if self._accepts("USB"):
            self._model.apply_usb_snapshot(snapshot)
            if self._usb_fallback:
                self._show_usb_fallback()
            else:
                self.problem_changed.emit("USB", "")

    def _usb_uncertain(self) -> None:
        """
        Treat an unmatched registry transition as unverified evidence.

        :return: None.
        :rtype: None
        """

        if self._accepts("USB"):
            self._model.handle_change(
                QT_TRANSLATE_NOOP("swiftGuard", "Unverified USB change"),
                QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "USB change could not be matched to the device inventory",
                ),
                "USB",
            )

    def _show_usb_fallback(self) -> None:
        """
        Keep the fallback visible after successful polling snapshots.

        :return: None.
        :rtype: None
        """

        message = QT_TRANSLATE_NOOP(
            "swiftGuard", "USB notifications unavailable · polling fallback"
        )
        self._model.observation_messages["USB"] = message
        self._model.changed.emit()
        self.problem_changed.emit("USB", message)

    def _usb_degraded(self) -> None:
        """
        Inform users when the original polling fallback is active.

        :return: None.
        :rtype: None
        """

        if self._accepts("USB"):
            self._usb_fallback = True
            self._show_usb_fallback()

    def _bluetooth_received(
        self,
        snapshot: BluetoothSnapshot,
    ) -> None:
        """
        Publish Bluetooth inventory and explicit controller-off status.

        :param snapshot: Validated Bluetooth inventory.
        :type snapshot: BluetoothSnapshot
        :return: None.
        :rtype: None
        """

        if self._accepts("Bluetooth"):
            self._model.apply_bluetooth_snapshot(snapshot)
            if "Bluetooth" in self._event_fallbacks:
                self._show_event_fallback("Bluetooth")
            else:
                self.problem_changed.emit("Bluetooth", "")

    def _wifi_received(
        self,
        snapshot: tuple[WiFiInterface, ...],
    ) -> None:
        """
        Publish physical WLAN radio and connection state.

        :param snapshot: Validated WLAN interfaces.
        :type snapshot: tuple[WiFiInterface, ...]
        :return: None.
        :rtype: None
        """

        if self._accepts("Wi-Fi"):
            self._model.apply_wifi_snapshot(snapshot)
            if "Wi-Fi" in self._event_fallbacks:
                self._show_event_fallback("Wi-Fi")

    def _power_received(
        self,
        snapshot: PowerSnapshot,
    ) -> None:
        """
        Publish validated power-source and battery state.

        :param snapshot: Validated power-source state.
        :type snapshot: PowerSnapshot
        :return: None.
        :rtype: None
        """

        if self._accepts("Power"):
            self._model.apply_power_snapshot(snapshot)
            if "Power" in self._event_fallbacks:
                self._show_event_fallback("Power")

    def _show_event_fallback(
        self,
        sensor: str,
    ) -> None:
        """
        Show fallback without replacing the latest sensor reading.

        :param sensor: Sensor using fast polling.
        :type sensor: str
        :return: None.
        :rtype: None
        """

        message = QT_TRANSLATE_NOOP(
            "swiftGuard", "Event notifications unavailable · polling fallback"
        )
        current = self._model.observation_messages.get(sensor, "")
        if message not in current:
            self._model.observation_messages[sensor] = (
                f"{current}\n{message}" if current else message
            )
        self._model.changed.emit()
        self.problem_changed.emit(sensor, message)

    def _event_degraded(
        self,
        sensor: str,
    ) -> None:
        """
        Surface a transition to the original polling cadence.

        :param sensor: Sensor with an unavailable event subscription.
        :type sensor: str
        :return: None.
        :rtype: None
        """

        if self._accepts(sensor):
            self._event_fallbacks.add(sensor)
            self._show_event_fallback(sensor)

    def _failed(
        self,
        sensor: str,
        detail: str,
    ) -> None:
        """
        Retain inventory and expose independent acquisition errors.

        :param sensor: Failed acquisition source.
        :type sensor: str
        :param detail: Sanitized failure already logged by its source.
        :type detail: str
        :return: None.
        :rtype: None
        """

        if not self._accepts(sensor):
            return
        self._model.observation_failures.add(sensor)
        if sensor == "USB":
            self._model.usb_observation_failed(detail)
        else:
            self._model.observation_messages[sensor] = (
                QT_TRANSLATE_NOOP(
                    "swiftGuard", "Bluetooth observation unavailable"
                )
                if sensor == "Bluetooth"
                else QT_TRANSLATE_NOOP(
                    "swiftGuard", "Wi-Fi observation unavailable"
                )
                if sensor == "Wi-Fi"
                else QT_TRANSLATE_NOOP(
                    "swiftGuard", "Power observation unavailable"
                )
            )
            if sensor != "Bluetooth":
                self._model.observation_messages[sensor] += ": " + detail
            self._model.changed.emit()
        self.problem_changed.emit(sensor, detail)
