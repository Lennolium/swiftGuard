#!/usr/bin/env python3

"""
platform/bluetooth_notifications.py: Capture Bluetooth transitions.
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
import re
import threading
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import objc
from Foundation import NSBundle, NSNotificationCenter, NSObject

from ._native_notifications import Delivery, require_cocoa

_ADDRESS = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}")
_MAX_DEVICES = 4096
_LOGGER = logging.getLogger(__name__)
_POWER_NOTIFICATIONS = (
    ("IOBluetoothHostControllerPoweredOnNotification", b"poweredOn:"),
    ("IOBluetoothHostControllerPoweredOffNotification", b"poweredOff:"),
)


@dataclass(frozen=True)
class BluetoothEvent:
    """
    A captured transition, not an authorization decision.

    Device events carry an address; controller power events do not.
    """

    direction: Literal["connected", "disconnected", "power_on", "power_off"]
    address: str | None


class _Pending:
    """
    Mark a registration in progress.
    """


class _BluetoothObserver(NSObject):
    """
    Forward native device notifications to the active adapter.
    """

    def connected_device_(
        self,
        notification: object,
        device: Any,
    ) -> None:
        """
        Handle a native Bluetooth connection.

        :param notification: Native connection notification.
        :type notification: object
        :param device: Connected native device.
        :type device: Any
        :return: None.
        :rtype: None
        """

        owner = self.owner()
        if owner is not None:
            owner._connected(self, device)

    def disconnected_device_(
        self,
        notification: Any,
        device: Any,
    ) -> None:
        """
        Handle a native Bluetooth disconnection.

        :param notification: Native disconnect registration.
        :type notification: Any
        :param device: Disconnected native device.
        :type device: Any
        :return: None.
        :rtype: None
        """

        owner = self.owner()
        if owner is not None:
            owner._disconnected(self, notification, device)

    def poweredOn_(
        self,
        notification: object,
    ) -> None:
        """
        Capture a controller power-on notification.

        :param notification: Native notification.
        :type notification: object
        :return: None.
        :rtype: None
        """

        owner = self.owner()
        if owner is not None:
            owner._power(self, "power_on")

    def poweredOff_(
        self,
        notification: object,
    ) -> None:
        """
        Capture a controller power-off notification.

        :param notification: Native notification.
        :type notification: object
        :return: None.
        :rtype: None
        """

        owner = self.owner()
        if owner is not None:
            owner._power(self, "power_off")


def _device_class() -> Any:
    """
    Load the IOBluetooth device class.

    :return: IOBluetoothDevice runtime class.
    :rtype: Any
    """

    namespace: dict[str, Any] = {}
    objc.loadBundle(
        "IOBluetooth",
        namespace,
        bundle_path="/System/Library/Frameworks/IOBluetooth.framework",
    )
    return namespace["IOBluetoothDevice"]


def _address(device: Any) -> str:
    """
    Validate and normalize a device address.

    :param device: Native Bluetooth device.
    :type device: Any
    :return: Lowercase colon-separated device address.
    :rtype: str
    """

    value = device.addressString()
    if not isinstance(value, str):
        raise TypeError("Bluetooth address unavailable")
    address = value.strip().replace("-", ":").casefold()
    if not _ADDRESS.fullmatch(address):
        raise ValueError("Bluetooth address invalid")
    return address


class BluetoothNotifications:
    """
    Capture transitions and retain disconnect registrations.
    """

    def __init__(
        self,
        changed: Callable[[BluetoothEvent], None],
        failed: Callable[[], None],
    ) -> None:
        """
        Prepare inert callbacks and registration state.

        :param changed: Consume captured device transitions.
        :type changed: Callable[[BluetoothEvent], None]
        :param failed: Handle subscription or delivery failure.
        :type failed: Callable[[], None]
        :return: None.
        :rtype: None
        """

        self._delivery = Delivery(changed, failed)
        self._lock = threading.RLock()
        self._observer: Any = None
        self._connection: Any = None
        self._center: Any = None
        self._devices: dict[str, Any] = {}
        self._running = False

    def start(self) -> None:
        """
        Register connections before enumerating connected devices.

        The connectedDevices selector is present in the runtime but not
        declared in the public SDK. Failure requires polling fallback.

        :return: None.
        :rtype: None
        """

        require_cocoa()
        description = NSBundle.mainBundle().objectForInfoDictionaryKey_(
            "NSBluetoothAlwaysUsageDescription"
        )
        if not isinstance(description, str) or not description.strip():
            _LOGGER.warning(
                "Bluetooth event monitoring requires "
                "NSBluetoothAlwaysUsageDescription in the app bundle"
            )
            raise RuntimeError("Bluetooth usage description unavailable")
        self._delivery.start()
        try:
            device_class = _device_class()
            self._observer = _BluetoothObserver.alloc().init()
            self._observer.owner = weakref.ref(self)
            self._running = True
            self._center = NSNotificationCenter.defaultCenter()
            if self._center is None:
                raise RuntimeError("Bluetooth notification center unavailable")
            for name, selector in _POWER_NOTIFICATIONS:
                self._center.addObserver_selector_name_object_(
                    self._observer, selector, name, None
                )
            token = device_class.registerForConnectNotifications_selector_(
                self._observer, b"connected:device:"
            )
            if token is None:
                raise RuntimeError("Bluetooth connection registration failed")
            self._connection = token
            devices = device_class.connectedDevices()
            if devices is None:
                raise RuntimeError("Bluetooth connected devices unavailable")
            for count, device in enumerate(devices, 1):
                if count > _MAX_DEVICES:
                    raise RuntimeError("Bluetooth inventory limit exceeded")
                if device.isConnected():
                    address = self._watch(device, self._observer)
                    with self._lock:
                        current = self._devices.get(address)
                    if current is not None and not device.isConnected():
                        with self._lock:
                            token = None
                            if self._devices.get(address) is current:
                                token = self._devices.pop(address)
                            if token is not None:
                                self._delivery.put(
                                    BluetoothEvent("disconnected", address)
                                )
                        if token is not None and not isinstance(
                            token, _Pending
                        ):
                            token.unregister()
            if not self._delivery.valid():
                raise RuntimeError("Bluetooth registration failed")
        except BaseException:
            self.stop()
            raise

    def _watch(
        self,
        device: Any,
        observer: Any,
    ) -> str:
        """
        Register for a device's disconnect notification.

        :param device: Native connected device to watch.
        :type device: Any
        :param observer: Observer owning this registration generation.
        :type observer: Any
        :return: Normalized device address.
        :rtype: str
        """

        address = _address(device)
        with self._lock:
            if not self._running or observer is not self._observer:
                raise RuntimeError("Bluetooth notifications stopped")
            if address in self._devices:
                return address
            if len(self._devices) >= _MAX_DEVICES:
                raise RuntimeError("Bluetooth device limit exceeded")
            pending = _Pending()
            self._devices[address] = pending
        try:
            token = device.registerForDisconnectNotification_selector_(
                observer, b"disconnected:device:"
            )
            if token is None:
                raise RuntimeError("Bluetooth disconnect registration failed")
        except BaseException:
            with self._lock:
                if self._devices.get(address) is pending:
                    self._devices.pop(address)
            raise
        with self._lock:
            retained = (
                self._running
                and observer is self._observer
                and self._devices.get(address) is pending
            )
            if retained:
                self._devices[address] = token
        if not retained:
            token.unregister()
        return address

    def _connected(
        self,
        observer: Any,
        device: Any,
    ) -> None:
        """
        Capture and subscribe to a connected device.

        :param observer: Observer that received the callback.
        :type observer: Any
        :param device: Native connected device.
        :type device: Any
        :return: None.
        :rtype: None
        """

        with self._lock:
            if not self._running or observer is not self._observer:
                return
            try:
                address = _address(device)
                self._delivery.put(BluetoothEvent("connected", address))
            except Exception:  # noqa: BLE001 -- Native callback boundary.
                self._delivery.fail()
                return
        try:
            self._watch(device, observer)
        except Exception:  # noqa: BLE001 -- Native callback boundary.
            with self._lock:
                if self._running and observer is self._observer:
                    self._delivery.fail()

    def _power(
        self,
        observer: Any,
        direction: Literal["power_on", "power_off"],
    ) -> None:
        """
        Queue the controller transition without querying hardware.

        :param observer: Observer that received the callback.
        :type observer: Any
        :param direction: Captured controller power transition.
        :type direction: str
        :return: None.
        :rtype: None
        """

        with self._lock:
            if not self._running or observer is not self._observer:
                return
            try:
                self._delivery.put(BluetoothEvent(direction, None))
            except Exception:  # noqa: BLE001 -- Native callback boundary.
                self._delivery.fail()

    def _disconnected(
        self,
        observer: Any,
        notification: Any,
        device: Any,
    ) -> None:
        """
        Capture a subscribed device's disconnect.

        :param observer: Observer that received the callback.
        :type observer: Any
        :param notification: Native disconnect registration.
        :type notification: Any
        :param device: Native disconnected device.
        :type device: Any
        :return: None.
        :rtype: None
        """

        with self._lock:
            if not self._running or observer is not self._observer:
                return
            try:
                address = _address(device)
                if address not in self._devices:
                    return
                current = self._devices.get(address)
                if (
                    not isinstance(current, _Pending)
                    and current != notification
                ):
                    return
                token = self._devices.pop(address, None)
                self._delivery.put(BluetoothEvent("disconnected", address))
            except Exception:  # noqa: BLE001 -- Native callback boundary.
                self._delivery.fail()
                return
        if token is not None and not isinstance(token, _Pending):
            try:
                token.unregister()
            except Exception:  # noqa: BLE001 -- Native callback boundary.
                with self._lock:
                    if self._running and observer is self._observer:
                        self._delivery.fail()

    def valid(self) -> bool:
        """
        Report whether registration and delivery remain usable.

        :return: Whether registration and delivery remain active.
        :rtype: bool
        """

        return (
            self._connection is not None
            and self._center is not None
            and self._delivery.valid()
        )

    def stop(self) -> None:
        """
        Retire delivery and release native registrations.

        :return: None.
        :rtype: None
        """

        self._delivery.stop()
        with self._lock:
            self._running = False
            tokens = [self._connection, *self._devices.values()]
            self._connection = None
            self._devices.clear()
            center, self._center = self._center, None
            observer = self._observer
            self._observer = None
        if center is not None and observer is not None:
            try:
                center.removeObserver_(observer)
            except Exception as error:  # noqa: BLE001
                _LOGGER.error(
                    "Bluetooth observer cleanup failed: %s",
                    type(error).__name__,
                )
        for token in tokens:
            if token is not None and not isinstance(token, _Pending):
                try:
                    token.unregister()
                except Exception as error:  # noqa: BLE001
                    _LOGGER.error(
                        "Bluetooth cleanup failed: %s", type(error).__name__
                    )
