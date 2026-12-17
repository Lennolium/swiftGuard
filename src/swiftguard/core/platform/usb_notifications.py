#!/usr/bin/env python3

"""
platform/usb_notifications.py: Observe USB registry changes with IOKit.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import ctypes
import logging
import plistlib
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from PySide6.QtGui import QGuiApplication

LOGGER = logging.getLogger(__name__)
_CALLBACK = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)


@dataclass(frozen=True)
class USBRegistryIdentity:
    """
    Bind one registry service to a profiler instance, not an approval.

    :param vendor: USB vendor ID.
    :type vendor: int
    :param product: USB product ID.
    :type product: int
    :param location: Registry location for snapshot reconciliation.
    :type location: int
    :param serial: Device-supplied serial number, if present.
    :type serial: str
    """

    vendor: int
    product: int
    location: int
    serial: str


@dataclass(frozen=True)
class USBRegistryEvent:
    """
    Describe an observed service change without granting trust.

    :param direction: Connected or disconnected registry service.
    :type direction: str
    :param identity: Captured identity, absent if unavailable.
    :type identity: USBRegistryIdentity or None
    """

    direction: Literal["connected", "disconnected"]
    identity: USBRegistryIdentity | None


class USBNotificationError(RuntimeError):
    """
    Report IOKit setup or event processing failure.
    """


class USBNotifications:
    """
    Retain native iterators and callbacks on their owning run loop.
    """

    def __init__(
        self,
        changed: Callable[[USBRegistryEvent], None],
        failed: Callable[[], None],
    ) -> None:
        """
        Prepare inert callbacks without accessing the registry.

        :param changed: Deliver each subsequent device event.
        :type changed: Callable[[USBRegistryEvent], None]
        :param failed: Report native processing failure.
        :type failed: Callable[[], None]
        :return: None.
        :rtype: None
        """

        self._changed = changed
        self._failed = failed
        self._io: ctypes.CDLL | None = None
        self._cf: ctypes.CDLL | None = None
        self._port: int | None = None
        self._runloop: int | None = None
        self._source: int | None = None
        self._iterators: list[int] = []
        self._devices: dict[int, USBRegistryIdentity | None] = {}
        self._initial = True
        self._arrival = _CALLBACK(self._arrived)
        self._removal = _CALLBACK(self._removed)

    def _libraries(self) -> None:
        """
        Resolve native APIs with explicit pointer and ownership types.

        :return: None.
        :rtype: None
        :raises USBNotificationError: If frameworks cannot be loaded.
        """

        if sys.platform != "darwin":
            raise USBNotificationError("IOKit is unavailable")
        try:
            io = ctypes.CDLL(
                "/System/Library/Frameworks/IOKit.framework/IOKit"
            )
            cf = ctypes.CDLL(
                "/System/Library/Frameworks/CoreFoundation.framework/"
                "CoreFoundation"
            )
        except OSError as error:
            raise USBNotificationError("IOKit is unavailable") from error
        io.IONotificationPortCreate.argtypes = [ctypes.c_uint32]
        io.IONotificationPortCreate.restype = ctypes.c_void_p
        io.IONotificationPortGetRunLoopSource.argtypes = [ctypes.c_void_p]
        io.IONotificationPortGetRunLoopSource.restype = ctypes.c_void_p
        io.IONotificationPortDestroy.argtypes = [ctypes.c_void_p]
        io.IOServiceMatching.argtypes = [ctypes.c_char_p]
        io.IOServiceMatching.restype = ctypes.c_void_p
        io.IOServiceAddMatchingNotification.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_void_p,
            _CALLBACK,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        io.IOServiceAddMatchingNotification.restype = ctypes.c_int
        io.IOIteratorNext.argtypes = [ctypes.c_uint32]
        io.IOIteratorNext.restype = ctypes.c_uint32
        io.IOIteratorIsValid.argtypes = [ctypes.c_uint32]
        io.IOIteratorIsValid.restype = ctypes.c_bool
        io.IOObjectRelease.argtypes = [ctypes.c_uint32]
        io.IOObjectRelease.restype = ctypes.c_int
        io.IORegistryEntryGetRegistryEntryID.argtypes = [
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint64),
        ]
        io.IORegistryEntryGetRegistryEntryID.restype = ctypes.c_int
        io.IORegistryEntryCreateCFProperties.argtypes = [
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        io.IORegistryEntryCreateCFProperties.restype = ctypes.c_int
        cf.CFRunLoopGetCurrent.restype = ctypes.c_void_p
        cf.CFRunLoopAddSource.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        cf.CFRunLoopRemoveSource.argtypes = cf.CFRunLoopAddSource.argtypes
        cf.CFPropertyListCreateData.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.c_void_p,
        ]
        cf.CFPropertyListCreateData.restype = ctypes.c_void_p
        cf.CFDataGetLength.argtypes = [ctypes.c_void_p]
        cf.CFDataGetLength.restype = ctypes.c_long
        cf.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
        cf.CFDataGetBytePtr.restype = ctypes.c_void_p
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        self._io, self._cf = io, cf

    def start(self) -> None:
        """
        Register, drain and arm both notifications before returning.

        :return: None.
        :rtype: None
        :raises USBNotificationError: If either subscription fails.
        """

        if self._port is not None:
            raise USBNotificationError("IOKit already started")
        app = QGuiApplication.instance()
        if (
            not isinstance(app, QGuiApplication)
            or app.platformName() != "cocoa"
        ):
            raise USBNotificationError("Cocoa event loop unavailable")
        self._libraries()
        if self._io is None or self._cf is None:
            raise USBNotificationError("IOKit libraries unavailable")
        io, cf = self._io, self._cf
        try:
            self._port = io.IONotificationPortCreate(0)
            if not self._port:
                raise USBNotificationError("IOKit port creation failed")
            self._runloop = cf.CFRunLoopGetCurrent()
            self._source = io.IONotificationPortGetRunLoopSource(self._port)
            if not self._runloop or not self._source:
                raise USBNotificationError("IOKit run loop unavailable")
            mode = ctypes.c_void_p.in_dll(cf, "kCFRunLoopCommonModes")
            cf.CFRunLoopAddSource(self._runloop, self._source, mode)
            for kind, callback in (
                (b"IOServiceFirstMatch", self._arrival),
                (b"IOServiceTerminate", self._removal),
            ):
                matching = io.IOServiceMatching(b"IOUSBHostDevice")
                if not matching:
                    raise USBNotificationError("IOKit matching unavailable")
                iterator = ctypes.c_uint32()
                result = io.IOServiceAddMatchingNotification(
                    self._port,
                    kind,
                    matching,
                    callback,
                    None,
                    ctypes.byref(iterator),
                )
                if result or not iterator.value:
                    raise USBNotificationError("IOKit registration failed")
                self._iterators.append(iterator.value)
                self._drain(iterator.value, callback is self._arrival)
            self._initial = False
        except BaseException:
            self.stop()
            raise

    def valid(self) -> bool:
        """
        Check that both retained native iterators remain valid.

        :return: Whether both subscriptions are still usable.
        :rtype: bool
        """

        return (
            self._io is not None
            and len(self._iterators) == 2
            and all(
                self._io.IOIteratorIsValid(item) for item in self._iterators
            )
        )

    def _identity(
        self,
        entry: int,
    ) -> USBRegistryIdentity | None:
        """
        Capture bounded registry metadata for later reconciliation.

        :param entry: Retained IOKit registry object.
        :type entry: int
        :return: Identity, or None when fields cannot be verified.
        :rtype: USBRegistryIdentity or None
        """

        if self._io is None or self._cf is None:
            raise USBNotificationError("IOKit libraries unavailable")
        properties = ctypes.c_void_p()
        if self._io.IORegistryEntryCreateCFProperties(
            entry, ctypes.byref(properties), None, 0
        ):
            return None
        if not properties.value:
            return None
        try:
            data = self._cf.CFPropertyListCreateData(
                None, properties, 100, 0, None
            )
            if not data:
                return None
            try:
                size = self._cf.CFDataGetLength(data)
                if not 0 < size <= 1_048_576:
                    return None
                raw = ctypes.string_at(self._cf.CFDataGetBytePtr(data), size)
                record = plistlib.loads(raw)
            finally:
                self._cf.CFRelease(data)
        finally:
            self._cf.CFRelease(properties)
        if not isinstance(record, dict):
            return None
        vendor, product, location = (
            record.get("idVendor"),
            record.get("idProduct"),
            record.get("locationID"),
        )
        serial = record.get("USB Serial Number", "")
        if (
            type(vendor) is not int
            or type(product) is not int
            or type(location) is not int
            or not isinstance(serial, str)
        ):
            return None
        return USBRegistryIdentity(vendor, product, location, serial.strip())

    def _drain(
        self,
        iterator: int,
        connected: bool,
    ) -> None:
        """
        Consume every object, rearming the native notification.

        :param iterator: Notification-owned IOKit iterator.
        :type iterator: int
        :param connected: Whether this is the arrival iterator.
        :type connected: bool
        :return: None.
        :rtype: None
        """

        if self._io is None:
            raise USBNotificationError("IOKit library unavailable")
        while entry := self._io.IOIteratorNext(iterator):
            try:
                identifier = ctypes.c_uint64()
                if self._io.IORegistryEntryGetRegistryEntryID(
                    entry, ctypes.byref(identifier)
                ):
                    raise USBNotificationError("IOKit entry ID unavailable")
                if self._initial and not connected:
                    continue
                if connected:
                    if len(self._devices) >= 4096:
                        raise USBNotificationError("IOKit inventory limit")
                    identity = self._identity(entry)
                    self._devices[identifier.value] = identity
                else:
                    identity = self._devices.pop(identifier.value, None)
                if not self._initial:
                    self._changed(
                        USBRegistryEvent(
                            "connected" if connected else "disconnected",
                            identity,
                        )
                    )
            finally:
                self._io.IOObjectRelease(entry)

    def _dispatch(
        self,
        iterator: int,
        connected: bool,
    ) -> None:
        """
        Prevent Python exceptions escaping a native callback.

        :param iterator: IOKit notification iterator.
        :type iterator: int
        :param connected: Whether the callback represents arrivals.
        :type connected: bool
        :return: None.
        :rtype: None
        """

        try:
            self._drain(iterator, connected)
        except Exception as error:  # noqa: BLE001 -- Native callback.
            LOGGER.error("USB notification failed: %s", type(error).__name__)
            self._failed()

    def _arrived(
        self,
        _context: int,
        iterator: int,
    ) -> None:
        """
        Drain connected-device notifications.

        :param _context: Unused native callback context.
        :type _context: int
        :param iterator: IOKit notification iterator.
        :type iterator: int
        :return: None.
        :rtype: None
        """

        self._dispatch(iterator, True)

    def _removed(
        self,
        _context: int,
        iterator: int,
    ) -> None:
        """
        Drain disconnected-device notifications.

        :param _context: Unused native callback context.
        :type _context: int
        :param iterator: IOKit notification iterator.
        :type iterator: int
        :return: None.
        :rtype: None
        """

        self._dispatch(iterator, False)

    def stop(self) -> None:
        """
        Release notification resources on their owner run loop.

        :return: None.
        :rtype: None
        """

        if self._io is not None and self._cf is not None:
            if self._source and self._runloop:
                mode = ctypes.c_void_p.in_dll(
                    self._cf, "kCFRunLoopCommonModes"
                )
                self._cf.CFRunLoopRemoveSource(
                    self._runloop, self._source, mode
                )
            for iterator in self._iterators:
                self._io.IOObjectRelease(iterator)
            if self._port:
                self._io.IONotificationPortDestroy(self._port)
        self._iterators.clear()
        self._devices.clear()
        self._port = None
        self._source = None
        self._runloop = None
        self._initial = True
