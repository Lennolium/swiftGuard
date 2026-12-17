#!/usr/bin/env python3

"""
platform/wifi_notifications.py: Observe CoreWLAN events.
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
import threading
import weakref
from collections.abc import Callable
from typing import Any

import objc
from Foundation import NSObject

from ._native_notifications import Delivery, require_cocoa
from .location import has_usage_descriptions

_EVENTS = (1, 2, 3, 5, 7)
_LOGGER = logging.getLogger(__name__)


class _WiFiDelegate(NSObject):
    """
    Forward CoreWLAN callbacks to the active adapter.
    """

    def powerStateDidChangeForWiFiInterfaceWithName_(
        self,
        name: object,
    ) -> None:
        """
        Handle a native Wi-Fi change callback.

        :param name: Name of the affected Wi-Fi interface.
        :type name: object
        :return: None.
        :rtype: None
        """

        self._notify(False)

    def ssidDidChangeForWiFiInterfaceWithName_(
        self,
        name: object,
    ) -> None:
        """
        Handle a native Wi-Fi change callback.

        :param name: Name of the affected Wi-Fi interface.
        :type name: object
        :return: None.
        :rtype: None
        """

        self._notify(False)

    def bssidDidChangeForWiFiInterfaceWithName_(
        self,
        name: object,
    ) -> None:
        """
        Handle a native Wi-Fi change callback.

        :param name: Name of the affected Wi-Fi interface.
        :type name: object
        :return: None.
        :rtype: None
        """

        self._notify(False)

    def linkDidChangeForWiFiInterfaceWithName_(
        self,
        name: object,
    ) -> None:
        """
        Handle a native Wi-Fi change callback.

        :param name: Name of the affected Wi-Fi interface.
        :type name: object
        :return: None.
        :rtype: None
        """

        self._notify(False)

    def modeDidChangeForWiFiInterfaceWithName_(
        self,
        name: object,
    ) -> None:
        """
        Handle a native Wi-Fi change callback.

        :param name: Name of the affected Wi-Fi interface.
        :type name: object
        :return: None.
        :rtype: None
        """

        self._notify(False)

    def clientConnectionInterrupted(self) -> None:
        """
        Handle interruption of the Wi-Fi service.

        :return: None.
        :rtype: None
        """

        self._notify(True)

    def clientConnectionInvalidated(self) -> None:
        """
        Handle invalidation of the Wi-Fi service.

        :return: None.
        :rtype: None
        """

        self._notify(True)

    @objc.python_method
    def _notify(
        self,
        failed: bool,
    ) -> None:
        """
        Forward a delegate notification to its owner.

        :param failed: Whether the native service is unavailable.
        :type failed: bool
        :return: None.
        :rtype: None
        """

        owner = self.owner()
        if owner is not None:
            owner._event(self, failed)


def _client() -> Any:
    """
    Create a dedicated CoreWLAN client.

    :return: Dedicated native Wi-Fi client.
    :rtype: Any
    """

    namespace: dict[str, Any] = {}
    objc.loadBundle(
        "CoreWLAN",
        namespace,
        bundle_path="/System/Library/Frameworks/CoreWLAN.framework",
    )
    for selector in (
        b"startMonitoringEventWithType:error:",
        b"stopMonitoringEventWithType:error:",
    ):
        objc.registerMetaDataForSelector(
            b"CWWiFiClient",
            selector,
            {
                "retval": {"type": objc._C_NSBOOL},
                "arguments": {
                    2: {"type": objc._C_NSInteger},
                    3: {"type": b"o^@"},
                },
            },
        )
    return namespace["CWWiFiClient"].alloc().init()


class WiFiNotifications:
    """
    Own a dedicated CoreWLAN client and its event delegate.
    """

    def __init__(
        self,
        changed: Callable[[], None],
        failed: Callable[[], None],
    ) -> None:
        """
        Prepare inert callbacks and registration state.

        :param changed: Handle an observed Wi-Fi change.
        :type changed: Callable[[], None]
        :param failed: Handle subscription or delivery failure.
        :type failed: Callable[[], None]
        :return: None.
        :rtype: None
        """

        self._delivery: Delivery[None] = Delivery(lambda _: changed(), failed)
        self._client: Any = None
        self._delegate: Any = None
        self._registered: list[int] = []
        self._lock = threading.RLock()

    def start(self) -> None:
        """
        Subscribe to power, identity, link and mode events.

        :return: None.
        :rtype: None
        """

        require_cocoa()
        if not has_usage_descriptions():
            raise RuntimeError("Wi-Fi location usage descriptions unavailable")
        self._delivery.start()
        try:
            self._client = _client()
            if self._client is None:
                raise RuntimeError("CoreWLAN client unavailable")
            self._delegate = _WiFiDelegate.alloc().init()
            self._delegate.owner = weakref.ref(self)
            self._client.setDelegate_(self._delegate)
            for event in _EVENTS:
                ok, _error = self._client.startMonitoringEventWithType_error_(
                    event, None
                )
                if not ok:
                    raise RuntimeError("CoreWLAN registration failed")
                self._registered.append(event)
            if not self._delivery.valid():
                raise RuntimeError("CoreWLAN invalidated during startup")
        except BaseException:
            self.stop()
            raise

    def _event(
        self,
        delegate: Any,
        failed: bool,
    ) -> None:
        """
        Queue a native notification.

        :param delegate: Delegate that received the native callback.
        :type delegate: Any
        :param failed: Whether the subscription has failed.
        :type failed: bool
        :return: None.
        :rtype: None
        """

        with self._lock:
            if delegate is not self._delegate:
                return
            try:
                if failed:
                    self._delivery.fail()
                else:
                    self._delivery.put(None)
            except Exception:  # noqa: BLE001 -- Native callback boundary.
                self._delivery.fail()

    def valid(self) -> bool:
        """
        Report whether all registrations remain active.

        :return: Whether all subscriptions and delivery remain active.
        :rtype: bool
        """

        return len(self._registered) == len(_EVENTS) and self._delivery.valid()

    def stop(self) -> None:
        """
        Retire callbacks and release registrations.

        :return: None.
        :rtype: None
        """

        with self._lock:
            self._delivery.stop()
            client, self._client = self._client, None
            registered, self._registered = self._registered, []
            self._delegate = None
        if client is not None:
            for event in registered:
                try:
                    ok, _error = client.stopMonitoringEventWithType_error_(
                        event, None
                    )
                    if not ok:
                        _LOGGER.error("Wi-Fi deregistration failed")
                except Exception as error:  # noqa: BLE001
                    _LOGGER.error(
                        "Wi-Fi cleanup failed: %s", type(error).__name__
                    )
            try:
                client.setDelegate_(None)
            except Exception as error:  # noqa: BLE001
                _LOGGER.error(
                    "Wi-Fi delegate cleanup failed: %s", type(error).__name__
                )
