#!/usr/bin/env python3

"""
platform/test_bluetooth_notifications.py: Test Bluetooth events.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import threading
import unittest
from typing import Any
from unittest.mock import MagicMock, patch

from Foundation import NSNotificationCenter
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from core.platform import bluetooth_notifications as bt


class Token:
    """
    Token.
    """

    def __init__(self) -> None:
        """
        Initialize the instance.

        :return: None.
        :rtype: None
        """

        self.unregistered = 0

    def unregister(self) -> None:
        """
        Record native notification unregistration.

        :return: None.
        :rtype: None
        """

        self.unregistered += 1


class Device:
    """
    Device.
    """

    def __init__(
        self,
        address: Any = "AA-BB-CC-DD-EE-FF",
        connected: Any = True,
    ) -> None:
        """
        Initialize the instance.

        :param address: Address.
        :type address: Any
        :param connected: Connected.
        :type connected: Any
        :return: None.
        :rtype: None
        """

        self.address = address
        self.connected = connected
        self.token = Token()
        self.observer = None
        self.on_register = None
        self.fail = False

    def addressString(self) -> Any:
        """
        Return the mocked device address.

        :return: Result.
        :rtype: Any
        """

        return self.address

    def isConnected(self) -> Any:
        """
        Return the mocked device connection state.

        :return: Result.
        :rtype: Any
        """

        return self.connected

    def registerForDisconnectNotification_selector_(
        self,
        observer: Any,
        selector: Any,
    ) -> Any:
        """
        Register a mocked Bluetooth notification.

        :param observer: Observer.
        :type observer: Any
        :param selector: Selector.
        :type selector: Any
        :return: Result.
        :rtype: Any
        """

        assert selector == b"disconnected:device:"
        self.observer = observer
        if self.on_register:
            self.on_register(observer, self)
        return None if self.fail else self.token


class DeviceClass:
    """
    Deviceclass.
    """

    def __init__(
        self,
        connected: Any = (),
    ) -> None:
        """
        Initialize the instance.

        :param connected: Connected.
        :type connected: Any
        :return: None.
        :rtype: None
        """

        self.connected = connected
        self.token = Token()
        self.observer = None
        self.on_register = None

    def registerForConnectNotifications_selector_(
        self,
        observer: Any,
        selector: Any,
    ) -> Any:
        """
        Register a mocked Bluetooth notification.

        :param observer: Observer.
        :type observer: Any
        :param selector: Selector.
        :type selector: Any
        :return: Result.
        :rtype: Any
        """

        assert selector == b"connected:device:"
        self.observer = observer
        if self.on_register:
            self.on_register(observer)
        return self.token

    def connectedDevices(self) -> Any:
        """
        Return the mocked connected-device inventory.

        :return: Result.
        :rtype: Any
        """

        return self.connected


class BluetoothNotificationTests(unittest.TestCase):
    """
    Test Bluetooth notifications with isolated native mocks.
    """

    @classmethod
    def setUpClass(cls) -> None:
        """
        Create the shared Qt application.

        :return: None.
        :rtype: None
        """

        cls.app = QCoreApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """
        Set up isolated native mocks.

        :return: None.
        :rtype: None
        """

        self.events = []
        self.failures = []
        self.device = Device()
        self.native = DeviceClass([self.device])
        self.center = NSNotificationCenter.alloc().init()
        self.center_proxy = MagicMock(wraps=self.center)
        self.patches = [
            patch.object(bt, "require_cocoa"),
            patch.object(bt, "NSBundle"),
            patch.object(bt, "_device_class", return_value=self.native),
            patch.object(bt, "NSNotificationCenter"),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.usage = (
            bt.NSBundle.mainBundle.return_value.objectForInfoDictionaryKey_
        )
        self.usage.return_value = "Bluetooth monitoring"
        bt.NSNotificationCenter.defaultCenter.return_value = self.center_proxy
        self.adapter = bt.BluetoothNotifications(
            self.events.append, lambda: self.failures.append(True)
        )
        self.addCleanup(self.adapter.stop)

    def test_missing_usage_description_fails_before_native_access(
        self,
    ) -> None:
        """
        Reject missing metadata before calling privacy-sensitive APIs.

        :return: None.
        :rtype: None
        """

        for value in (None, "", "  "):
            with self.subTest(value=value):
                self.usage.return_value = value
                with self.assertRaisesRegex(
                    RuntimeError, "Bluetooth usage description unavailable"
                ):
                    self.adapter.start()
                bt._device_class.assert_not_called()

    def flush(self) -> None:
        """
        Process queued Qt notifications.

        :return: None.
        :rtype: None
        """

        self.app.processEvents()

    def test_existing_devices_and_transient_events_are_queued(self) -> None:
        """
        Verify existing devices and transient events are queued.

        :return: None.
        :rtype: None
        """

        self.adapter.start()
        self.assertTrue(self.adapter.valid())
        observer = self.native.observer
        observer.disconnected_device_(self.device.token, self.device)
        observer.connected_device_(None, self.device)
        self.assertEqual(self.events, [])
        self.flush()
        self.assertEqual(
            self.events,
            [
                bt.BluetoothEvent("disconnected", "aa:bb:cc:dd:ee:ff"),
                bt.BluetoothEvent("connected", "aa:bb:cc:dd:ee:ff"),
            ],
        )
        self.assertEqual(self.device.token.unregistered, 1)

    def test_controller_power_transitions_are_queued_in_order(self) -> None:
        """
        Capture both local power notifications without reading hardware.

        :return: None.
        :rtype: None
        """

        self.adapter.start()
        for name in (
            "IOBluetoothHostControllerPoweredOffNotification",
            "IOBluetoothHostControllerPoweredOnNotification",
        ):
            self.center.postNotificationName_object_(name, None)
        self.assertEqual(self.events, [])
        self.flush()
        self.assertEqual(
            self.events,
            [
                bt.BluetoothEvent("power_off", None),
                bt.BluetoothEvent("power_on", None),
            ],
        )
        self.assertTrue(self.adapter.valid())

    def test_power_registration_callback_during_start_is_queued(self) -> None:
        """
        Capture synchronous notifications during observer registration.

        :return: None.
        :rtype: None
        """

        def register(
            observer: Any,
            selector: bytes,
            name: str,
            obj: Any,
        ) -> None:
            """
            Register and deliver a synthetic notification.

            :param observer: Native observer.
            :type observer: Any
            :param selector: Objective-C callback selector.
            :type selector: bytes
            :param name: Notification name.
            :type name: str
            :param obj: Observed object filter.
            :type obj: Any
            :return: None.
            :rtype: None
            """

            self.center.addObserver_selector_name_object_(
                observer, selector, name, obj
            )
            self.center.postNotificationName_object_(name, None)

        self.center_proxy.addObserver_selector_name_object_.side_effect = (
            register
        )
        self.adapter.start()
        self.assertEqual(self.events, [])
        self.flush()
        self.assertEqual(
            self.events,
            [
                bt.BluetoothEvent("power_on", None),
                bt.BluetoothEvent("power_off", None),
            ],
        )

    def test_controller_power_callback_from_worker_is_queued(self) -> None:
        """
        Deliver a worker-thread notification on the Qt owner thread.

        :return: None.
        :rtype: None
        """

        self.adapter.start()
        owner_thread = threading.get_ident()
        threads = []
        self.adapter._delivery._changed = lambda event: threads.append(
            threading.get_ident()
        )
        worker = threading.Thread(
            target=self.center.postNotificationName_object_,
            args=("IOBluetoothHostControllerPoweredOffNotification", None),
        )
        worker.start()
        worker.join()
        self.assertEqual(threads, [])
        self.flush()
        self.assertEqual(threads, [owner_thread])

    def test_power_observers_removed_on_partial_registration_failure(
        self,
    ) -> None:
        """
        Remove an installed observer when a later registration fails.

        :return: None.
        :rtype: None
        """

        def register(
            observer: Any,
            selector: bytes,
            name: str,
            obj: Any,
        ) -> None:
            """
            Fail after installing the second synthetic registration.

            :param observer: Native observer.
            :type observer: Any
            :param selector: Objective-C callback selector.
            :type selector: bytes
            :param name: Notification name.
            :type name: str
            :param obj: Observed object filter.
            :type obj: Any
            :return: None.
            :rtype: None
            """

            self.center.addObserver_selector_name_object_(
                observer, selector, name, obj
            )
            if selector == b"poweredOff:":
                raise RuntimeError("registration failed")

        self.center_proxy.addObserver_selector_name_object_.side_effect = (
            register
        )
        with self.assertRaises(RuntimeError):
            self.adapter.start()
        self.center_proxy.removeObserver_.assert_called_once()
        self.assertFalse(self.adapter.valid())
        self.center.postNotificationName_object_(
            "IOBluetoothHostControllerPoweredOffNotification", None
        )
        self.flush()
        self.assertEqual(self.events, [])

    def test_power_observers_retire_on_stop_and_restart(self) -> None:
        """
        Drop queued and stale controller power notifications.

        :return: None.
        :rtype: None
        """

        self.adapter.start()
        old = self.native.observer
        self.center.postNotificationName_object_(
            "IOBluetoothHostControllerPoweredOffNotification", None
        )
        self.adapter.stop()
        self.adapter.start()
        old.poweredOn_(None)
        self.flush()
        self.assertEqual(self.events, [])
        self.center.postNotificationName_object_(
            "IOBluetoothHostControllerPoweredOnNotification", None
        )
        self.flush()
        self.assertEqual(self.events, [bt.BluetoothEvent("power_on", None)])

    def test_startup_callback_and_reentrant_disconnect_keep_order(
        self,
    ) -> None:
        """
        Verify startup callback and reentrant disconnect keep order.

        :return: None.
        :rtype: None
        """

        self.native.connected = []
        self.device.on_register = lambda obs, dev: obs.disconnected_device_(
            dev.token, dev
        )
        self.native.on_register = lambda obs: obs.connected_device_(
            None, self.device
        )
        self.adapter.start()
        self.flush()
        self.assertEqual(
            [event.direction for event in self.events],
            ["connected", "disconnected"],
        )
        self.assertEqual(self.device.token.unregistered, 1)

    def test_partial_start_failure_releases_registrations(self) -> None:
        """
        Verify partial start failure releases registrations.

        :return: None.
        :rtype: None
        """

        self.device.fail = True
        with self.assertRaises(RuntimeError):
            self.adapter.start()
        self.assertEqual(self.native.token.unregistered, 1)
        self.center_proxy.removeObserver_.assert_called_once()
        self.assertFalse(self.adapter.valid())

    def test_connected_inventory_unavailable_releases_registration(
        self,
    ) -> None:
        """
        Fail safely when the connected-device inventory is unavailable.

        :return: None.
        :rtype: None
        """

        self.native.connected = None
        with self.assertRaises(RuntimeError):
            self.adapter.start()
        self.assertEqual(self.native.token.unregistered, 1)
        self.assertFalse(self.adapter.valid())

    def test_missing_connected_devices_selector_releases_registration(
        self,
    ) -> None:
        """
        Retire the connection registration if the selector is missing.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(
                self.native, "connectedDevices", side_effect=AttributeError
            ),
            self.assertRaises(AttributeError),
        ):
            self.adapter.start()
        self.assertEqual(self.native.token.unregistered, 1)
        self.assertFalse(self.adapter.valid())

    def test_bad_address_reports_failure_not_a_guessed_identity(self) -> None:
        """
        Verify bad address reports failure not a guessed identity.

        :return: None.
        :rtype: None
        """

        self.adapter.start()
        self.device.address = "hidden"
        self.native.observer.connected_device_(None, self.device)
        self.flush()
        self.assertEqual(self.events, [])
        self.assertEqual(self.failures, [True])
        self.assertFalse(self.adapter.valid())

    def test_callbacks_retired_after_stop_and_restart(self) -> None:
        """
        Verify callbacks retired after stop and restart.

        :return: None.
        :rtype: None
        """

        self.adapter.start()
        old = self.native.observer
        old.connected_device_(None, self.device)
        self.adapter.stop()
        self.adapter.start()
        old.connected_device_(None, self.device)
        self.flush()
        self.assertEqual(self.events, [])

    def test_background_callback_delivers_on_owner_thread(self) -> None:
        """
        Verify background callback delivers on owner thread.

        :return: None.
        :rtype: None
        """

        self.adapter.start()
        caller = threading.get_ident()
        threads = []
        self.adapter._delivery._changed = lambda event: threads.append(
            threading.get_ident()
        )
        worker = threading.Thread(
            target=self.native.observer.connected_device_,
            args=(None, self.device),
        )
        worker.start()
        worker.join()
        self.assertEqual(threads, [])
        self.flush()
        self.assertEqual(threads, [caller])

    def test_disconnect_registration_failure_is_reported(self) -> None:
        """
        Verify disconnect registration failure is reported.

        :return: None.
        :rtype: None
        """

        self.native.connected = []
        self.adapter.start()
        self.device.fail = True
        self.native.observer.connected_device_(None, self.device)
        self.flush()
        self.assertEqual(len(self.events), 1)
        self.assertEqual(self.failures, [True])

    def test_disconnect_during_initial_enumeration_is_captured(self) -> None:
        """
        Verify disconnect during initial enumeration is captured.

        :return: None.
        :rtype: None
        """

        self.device.on_register = lambda observer, device: setattr(
            device, "connected", False
        )
        self.adapter.start()
        self.flush()
        self.assertEqual(
            self.events,
            [bt.BluetoothEvent("disconnected", "aa:bb:cc:dd:ee:ff")],
        )
        self.assertEqual(self.device.token.unregistered, 1)

    def test_stop_does_not_wait_for_pending_registration(self) -> None:
        """
        Verify stop does not wait for pending registration.

        :return: None.
        :rtype: None
        """

        self.native.connected = []
        self.adapter.start()
        entered, release = threading.Event(), threading.Event()

        def registering(
            observer: Any,
            device: Any,
        ) -> None:
            """
            Pause a mocked native registration.

            :param observer: Observer.
            :type observer: Any
            :param device: Device.
            :type device: Any
            :return: None.
            :rtype: None
            """

            entered.set()
            release.wait(5)

        self.device.on_register = registering
        worker = threading.Thread(
            target=self.native.observer.connected_device_,
            args=(None, self.device),
        )
        worker.start()
        self.assertTrue(entered.wait(5))
        try:
            self.adapter.stop()
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.device.token.unregistered, 1)
        self.flush()
        self.assertEqual(self.events, [])
