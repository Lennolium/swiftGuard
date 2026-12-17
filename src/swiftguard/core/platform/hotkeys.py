#!/usr/bin/env python3

"""
platform/hotkeys.py: Register explicit macOS global hotkeys without
observing arbitrary keyboard events.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

# Imports.
import ctypes
import logging
import sys
from collections.abc import Callable
from typing import Protocol

from core.platform.shortcut import shortcut_parts

LOGGER = logging.getLogger(__name__)
_FAILED_HANDLERS: list[CarbonHotkeys] = []


class HotkeyError(Exception):
    """
    A native registration or cleanup failed.
    """


class HotkeyBackend(Protocol):
    """
    Native operations used by the session hotkey owner.
    """

    def register(
        self,
        shortcut: str,
        callback: Callable[[], None],
    ) -> object:
        """
        Register one supported shortcut or raise HotkeyError.

        :param shortcut: Canonical supported physical key chord.
        :type shortcut: str
        :param callback: Handler invoked for the registered chord.
        :type callback: Callable[[], None]
        :return: Opaque registration identity.
        :rtype: object
        """

    def unregister(
        self,
        handle: object,
    ) -> None:
        """
        Release one native registration.

        :param handle: Identity returned by register.
        :type handle: object
        :return: None.
        :rtype: None
        """

    def close(self) -> None:
        """
        Release the event handler.

        :return: None.
        :rtype: None
        """


class _EventType(ctypes.Structure):
    """
    Match Carbon's EventTypeSpec structure.
    """

    _fields_ = [("event_class", ctypes.c_uint32), ("kind", ctypes.c_uint32)]


class _HotkeyID(ctypes.Structure):
    """
    Match Carbon's EventHotKeyID structure.
    """

    _fields_ = [
        ("signature", ctypes.c_uint32),
        ("identifier", ctypes.c_uint32),
    ]


_HANDLER = ctypes.CFUNCTYPE(
    ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
)


class CarbonHotkeys:
    """
    Own a Carbon event handler and exclusive hotkey registrations.
    """

    def __init__(self) -> None:
        """
        Do not touch Carbon until a shortcut is enabled.

        :return: None.
        :rtype: None
        """

        self._carbon: ctypes.CDLL | None = None
        self._handler_ref = ctypes.c_void_p()
        self._callback = _HANDLER(self._dispatch)
        self._next_id = 0
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._handles: dict[int, ctypes.c_void_p] = {}

    def _initialize(self) -> ctypes.CDLL:
        """
        Load and install the handler on the Qt main event loop.

        :return: Initialized Carbon library.
        :rtype: ctypes.CDLL
        :raises HotkeyError: If Carbon or its handler is unavailable.
        """

        if self._carbon is not None:
            return self._carbon
        if sys.platform != "darwin":
            raise HotkeyError("unsupported")
        try:
            carbon = ctypes.CDLL(
                "/System/Library/Frameworks/Carbon.framework/Carbon"
            )
        except OSError as error:
            raise HotkeyError("unavailable") from error
        carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        carbon.InstallEventHandler.argtypes = [
            ctypes.c_void_p,
            _HANDLER,
            ctypes.c_uint32,
            ctypes.POINTER(_EventType),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        carbon.InstallEventHandler.restype = ctypes.c_int32
        carbon.RegisterEventHotKey.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            _HotkeyID,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        carbon.RegisterEventHotKey.restype = ctypes.c_int32
        carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
        carbon.UnregisterEventHotKey.restype = ctypes.c_int32
        carbon.RemoveEventHandler.argtypes = [ctypes.c_void_p]
        carbon.RemoveEventHandler.restype = ctypes.c_int32
        carbon.GetEventParameter.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        carbon.GetEventParameter.restype = ctypes.c_int32
        event = _EventType(0x6B657962, 6)
        result = carbon.InstallEventHandler(
            carbon.GetApplicationEventTarget(),
            self._callback,
            1,
            ctypes.byref(event),
            None,
            ctypes.byref(self._handler_ref),
        )
        if result:
            raise HotkeyError("handler")
        self._carbon = carbon
        return carbon

    def _dispatch(
        self,
        _next: int,
        event: int,
        _data: int,
    ) -> int:
        """
        Dispatch only registered hotkey IDs, never raw key events.

        :param _next: Unused next-handler pointer.
        :type _next: int
        :param event: Carbon event reference.
        :type event: int
        :param _data: Unused handler context pointer.
        :type _data: int
        :return: Carbon status indicating handled or unrecognized.
        :rtype: int
        """

        if self._carbon is None:
            return -9874
        identity = _HotkeyID()
        result = self._carbon.GetEventParameter(
            event,
            0x2D2D2D2D,
            0x686B6964,
            None,
            ctypes.sizeof(identity),
            None,
            ctypes.byref(identity),
        )
        if result or identity.signature != 0x73576764:
            return -9874
        callback = self._callbacks.get(identity.identifier)
        if callback is None:
            return -9874
        try:
            callback()
        except Exception as error:  # noqa: BLE001 -- ctypes boundary.
            LOGGER.error(
                f"Global hotkey action failed: {type(error).__name__}"
            )
        return 0

    def register(
        self,
        shortcut: str,
        callback: Callable[[], None],
    ) -> object:
        """
        Register an exclusive validated physical chord.

        :param shortcut: Canonical supported physical key chord.
        :type shortcut: str
        :param callback: Handler invoked for this chord only.
        :type callback: Callable[[], None]
        :return: Opaque registration identity.
        :rtype: object
        :raises HotkeyError: If native registration fails.
        :raises ValueError: If the chord is unsupported.
        """

        code, modifiers = shortcut_parts(shortcut)
        carbon = self._initialize()
        self._next_id += 1
        identity = _HotkeyID(0x73576764, self._next_id)
        handle = ctypes.c_void_p()
        result = carbon.RegisterEventHotKey(
            code,
            modifiers,
            identity,
            carbon.GetApplicationEventTarget(),
            1,
            ctypes.byref(handle),
        )
        if result:
            raise HotkeyError("registration")
        self._callbacks[identity.identifier] = callback
        self._handles[identity.identifier] = handle
        return identity.identifier

    def unregister(
        self,
        handle: object,
    ) -> None:
        """
        Remove dispatch before releasing the native registration.

        :param handle: Identity returned by register.
        :type handle: object
        :return: None.
        :rtype: None
        :raises HotkeyError: If the identity or native release fails.
        """

        if not isinstance(handle, int) or handle not in self._handles:
            raise HotkeyError("unknown")
        self._callbacks.pop(handle, None)
        native_handle = self._handles[handle]
        if self._carbon is None:
            raise HotkeyError("unregister")
        if self._carbon.UnregisterEventHotKey(native_handle):
            raise HotkeyError("unregister")
        del self._handles[handle]

    def close(self) -> None:
        """
        Release all registrations and the installed event handler.

        :return: None.
        :rtype: None
        :raises HotkeyError: If any native release fails.
        """

        failed = False
        for handle in list(self._handles):
            try:
                self.unregister(handle)
            except HotkeyError:
                failed = True
        if self._carbon is not None and self._handler_ref.value:
            if self._carbon.RemoveEventHandler(self._handler_ref):
                failed = True
                # Carbon may still call this ctypes trampoline.
                _FAILED_HANDLERS.append(self)
            else:
                self._handler_ref = ctypes.c_void_p()
        if failed:
            raise HotkeyError("cleanup")
