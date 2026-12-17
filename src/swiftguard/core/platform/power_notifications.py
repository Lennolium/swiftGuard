#!/usr/bin/env python3

"""
platform/power_notifications.py: Observe IOKit power-source events.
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
import sys
import threading
from collections.abc import Callable
from typing import Any

from ._native_notifications import Delivery, require_cocoa

_CALLBACK = ctypes.CFUNCTYPE(None, ctypes.c_void_p)


def _libraries() -> tuple[Any, Any, ctypes.c_void_p]:
    """
    Load and configure the native power APIs.

    :return: IOKit, CoreFoundation and common run-loop mode.
    :rtype: tuple[Any, Any, ctypes.c_void_p]
    """

    if sys.platform != "darwin":
        raise RuntimeError("IOKit unavailable")
    io = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
    cf = ctypes.CDLL(
        "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
    )
    io.IOPSNotificationCreateRunLoopSource.argtypes = [
        _CALLBACK,
        ctypes.c_void_p,
    ]
    io.IOPSNotificationCreateRunLoopSource.restype = ctypes.c_void_p
    cf.CFRunLoopGetCurrent.restype = ctypes.c_void_p
    cf.CFRunLoopAddSource.argtypes = [ctypes.c_void_p] * 3
    cf.CFRunLoopRemoveSource.argtypes = [ctypes.c_void_p] * 3
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    cf.CFRunLoopAddSource.restype = None
    cf.CFRunLoopRemoveSource.restype = None
    cf.CFRelease.restype = None
    return io, cf, ctypes.c_void_p.in_dll(cf, "kCFRunLoopCommonModes")


class PowerNotifications:
    """
    Retain a power-source callback and its run-loop source.
    """

    def __init__(
        self,
        changed: Callable[[], None],
        failed: Callable[[], None],
    ) -> None:
        """
        Prepare inert callbacks and native resource state.

        :param changed: Handle an observed power-source change.
        :type changed: Callable[[], None]
        :param failed: Handle subscription or delivery failure.
        :type failed: Callable[[], None]
        :return: None.
        :rtype: None
        """

        self._delivery: Delivery[None] = Delivery(lambda _: changed(), failed)
        self._callback: Any = None
        self._generation: object | None = None
        self._lock = threading.Lock()
        self._cf: Any = None
        self._mode: Any = None
        self._source: Any = None
        self._runloop: Any = None
        self._added = False

    def start(self) -> None:
        """
        Install the source in common run-loop modes.

        :return: None.
        :rtype: None
        """

        require_cocoa()
        self._delivery.start()
        try:
            generation = object()
            with self._lock:
                self._generation = generation
            self._callback = _CALLBACK(
                lambda context: self._event(generation, context)
            )
            io, self._cf, self._mode = _libraries()
            self._runloop = self._cf.CFRunLoopGetCurrent()
            if not self._runloop:
                raise RuntimeError("Power run loop unavailable")
            self._source = io.IOPSNotificationCreateRunLoopSource(
                self._callback, None
            )
            if not self._source:
                raise RuntimeError("Power notification registration failed")
            self._added = True
            self._cf.CFRunLoopAddSource(
                self._runloop, self._source, self._mode
            )
            if not self._delivery.valid():
                raise RuntimeError("Power notification startup failed")
        except BaseException:
            self.stop()
            raise

    def _event(
        self,
        generation: object,
        _context: int,
    ) -> None:
        """
        Queue a native notification.

        :param generation: Identity of the source registration.
        :type generation: object
        :param _context: Unused IOKit callback context.
        :type _context: int
        :return: None.
        :rtype: None
        """

        try:
            with self._lock:
                if generation is self._generation:
                    self._delivery.put(None)
        except Exception:  # noqa: BLE001 -- Native callback boundary.
            self._delivery.fail()

    def valid(self) -> bool:
        """
        Report whether source and delivery are active.

        :return: Whether the source and delivery remain active.
        :rtype: bool
        """

        return self._added and self._delivery.valid()

    def stop(self) -> None:
        """
        Remove and release the owned source.

        :return: None.
        :rtype: None
        """

        self._delivery.stop()
        with self._lock:
            self._generation = None
        if self._source and self._cf is not None:
            if self._added:
                self._cf.CFRunLoopRemoveSource(
                    self._runloop, self._source, self._mode
                )
            self._cf.CFRelease(self._source)
        self._source = None
        self._runloop = None
        self._cf = None
        self._mode = None
        self._added = False
        self._callback = None
