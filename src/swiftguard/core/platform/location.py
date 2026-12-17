#!/usr/bin/env python3

"""
platform/location.py: Request WLAN access through native Core Location.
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
import logging
import sys
from collections.abc import Callable
from functools import cache
from typing import Any, Protocol

from PySide6.QtCore import QObject, Qt, Signal

from presentation.i18n import QT_TRANSLATE_NOOP

LOGGER = logging.getLogger(__name__)
USAGE_KEYS = (
    "NSLocationUsageDescription",
    "NSLocationWhenInUseUsageDescription",
)
LOCATION_DENIED = QT_TRANSLATE_NOOP(
    "swiftGuard",
    "Wi-Fi monitoring needs Location Services. Allow access in macOS "
    "System Settings > Privacy & Security > Location Services.",
)
LOCATION_BUNDLE = QT_TRANSLATE_NOOP(
    "swiftGuard",
    "Location permission requires an app usage description. "
    "For development, launch with scripts.run_development.",
)
LOCATION_NATIVE = QT_TRANSLATE_NOOP(
    "swiftGuard",
    "Location authorization could not be checked or requested.",
)


def has_usage_descriptions() -> bool:
    """
    Require all location purpose strings before native access.

    :return: Whether every required description is present.
    :rtype: bool
    """

    from Foundation import NSBundle

    for key in USAGE_KEYS:
        description = NSBundle.mainBundle().objectForInfoDictionaryKey_(key)
        if not isinstance(description, str) or not description.strip():
            LOGGER.error(
                "Location access blocked: missing usage description key=%s",
                key,
            )
            return False
    return True


class _LocationDelegate(Protocol):
    """
    Represent the native authorization callback delegate.
    """

    callback: Callable[[int], None]


class _LocationManager(Protocol):
    """
    Describe the native location authorization operations.
    """

    def authorizationStatus(self) -> int:
        """
        Read the native authorization status.

        :return: Native authorization status.
        :rtype: int
        """

        ...

    def setDelegate_(
        self,
        delegate: _LocationDelegate,
    ) -> None:
        """
        Set the authorization delegate.

        :param delegate: Native callback delegate.
        :type delegate: _LocationDelegate
        :return: None.
        :rtype: None
        """

        ...

    def requestWhenInUseAuthorization(self) -> None:
        """
        Request when-in-use location authorization.

        :return: None.
        :rtype: None
        """

        ...


class _LocationManagerAllocation(Protocol):
    """
    Represent an allocated native location manager.
    """

    def init(self) -> _LocationManager:
        """
        Initialize the native location manager.

        :return: Initialized manager.
        :rtype: _LocationManager
        """

        ...


class _LocationManagerClass(Protocol):
    """
    Represent the native location manager class.
    """

    def alloc(self) -> _LocationManagerAllocation:
        """
        Allocate a native location manager.

        :return: Uninitialized manager.
        :rtype: _LocationManagerAllocation
        """

        ...


class _LocationDelegateAllocation(Protocol):
    """
    Represent an allocated native authorization delegate.
    """

    def init(self) -> _LocationDelegate:
        """
        Initialize the native authorization delegate.

        :return: Initialized delegate.
        :rtype: _LocationDelegate
        """

        ...


class _LocationDelegateClass(Protocol):
    """
    Represent the native authorization delegate class.
    """

    def alloc(self) -> _LocationDelegateAllocation:
        """
        Allocate a native authorization delegate.

        :return: Uninitialized delegate.
        :rtype: _LocationDelegateAllocation
        """

        ...


@cache
def _native_types() -> tuple[_LocationManagerClass, _LocationDelegateClass]:
    """
    Load Cocoa lazily, without requesting a location.

    :return: Native manager and authorization-only delegate classes.
    :rtype: tuple[_LocationManagerClass, _LocationDelegateClass]
    """

    import objc
    from Foundation import NSObject

    namespace: dict[str, Any] = {}
    objc.loadBundle(
        "CoreLocation",
        namespace,
        bundle_path="/System/Library/Frameworks/CoreLocation.framework",
    )

    class SwiftGuardLocationDelegate(NSObject):
        """
        Forward authorization changes without receiving coordinates.
        """

        @objc.typedSelector(b"v@:@")
        def locationManagerDidChangeAuthorization_(
            self,
            manager: _LocationManager,
        ) -> None:
            """
            Deliver authorization changes through a retained signal.

            :param manager: Native source of the authorization callback.
            :type manager: _LocationManager
            :return: None.
            :rtype: None
            """

            self.callback(int(manager.authorizationStatus()))

    return namespace["CLLocationManager"], SwiftGuardLocationDelegate


def _permission_status(value: int) -> Qt.PermissionStatus:
    """
    Map the SDK authorization enum, denying unknown future states.

    :param value: CLAuthorizationStatus value from Core Location.
    :type value: int
    :return: Platform-independent permission status.
    :rtype: Qt.PermissionStatus
    """

    if value == 0:
        return Qt.PermissionStatus.Undetermined
    if value in (3, 4):
        return Qt.PermissionStatus.Granted
    return Qt.PermissionStatus.Denied


class LocationPermission(QObject):
    """
    Request permission only on demand, without collecting any location.
    """

    finished = Signal(bool, str)
    _reply = Signal(int)

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Prepare a lazy permission request without native side effects.

        :param parent: Qt lifetime owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.pending = False
        self._manager: _LocationManager | None = None
        self._delegate: _LocationDelegate | None = None
        self._status_error = ""
        self._last_status: int | None = None
        self._reply.connect(
            self._completed, Qt.ConnectionType.QueuedConnection
        )

    def status(self) -> Qt.PermissionStatus:
        """
        Check current authorization without displaying a system prompt.

        :return: Current native authorization mapped to Qt statuses.
        :rtype: Qt.PermissionStatus
        """

        self._status_error = ""
        if sys.platform != "darwin":
            self._status_error = LOCATION_NATIVE
            return Qt.PermissionStatus.Denied
        try:
            if not has_usage_descriptions():
                self._status_error = LOCATION_BUNDLE
                return Qt.PermissionStatus.Denied
            if self._manager is None:
                manager, _ = _native_types()
                self._manager = manager.alloc().init()
            value = int(self._manager.authorizationStatus())
            self._log_status(value)
            return _permission_status(value)
        except Exception:  # noqa: BLE001 -- Native permission boundary.
            LOGGER.warning("Native location authorization check failed")
            self._status_error = LOCATION_NATIVE
            return Qt.PermissionStatus.Denied

    def request(self) -> None:
        """
        Ask once when undecided, or report existing denial explicitly.

        :return: None.
        :rtype: None
        """

        if self.pending:
            return
        status = self.status()
        if status != Qt.PermissionStatus.Undetermined:
            self._report_decision(status)
            return
        try:
            if not has_usage_descriptions():
                self.finished.emit(False, LOCATION_BUNDLE)
                return
            if self._manager is None:
                manager, _ = _native_types()
                self._manager = manager.alloc().init()
            if self._delegate is None:
                _, delegate = _native_types()
                self._delegate = delegate.alloc().init()
                self._delegate.callback = self._reply.emit
            self.pending = True
            self._manager.setDelegate_(self._delegate)
            LOGGER.info(
                "Requesting native Location When in Use authorization "
                "for Wi-Fi monitoring; macOS controls prompt presentation"
            )
            self._manager.requestWhenInUseAuthorization()
        except Exception:  # noqa: BLE001 -- Native request failures deny.
            LOGGER.warning("Native location authorization request failed")
            self.pending = False
            self.finished.emit(False, LOCATION_NATIVE)

    def _report_decision(
        self,
        status: Qt.PermissionStatus,
    ) -> None:
        """
        Report an existing OS decision without requesting access.

        :param status: Previously determined authorization status.
        :type status: Qt.PermissionStatus
        :return: None.
        :rtype: None
        """

        granted = status == Qt.PermissionStatus.Granted
        if not granted and not self._status_error:
            LOGGER.warning(
                "Location authorization unavailable; no system prompt "
                "can be requested for an already decided authorization. "
                "Check macOS Location Services settings."
            )
        self.finished.emit(
            granted, "" if granted else self._status_error or LOCATION_DENIED
        )

    def _log_status(
        self,
        value: int,
    ) -> None:
        """
        Record only authorization transitions, never geographic data.

        :param value: Native authorization enum.
        :type value: int
        :return: None.
        :rtype: None
        """

        if value == self._last_status:
            return
        self._last_status = value
        state = {
            0: "not_determined",
            1: "restricted",
            2: "denied",
            3: "authorized_always",
            4: "authorized_when_in_use",
        }.get(value, "unknown")
        LOGGER.info("Location authorization: state=%s", state)

    def _completed(
        self,
        value: int,
    ) -> None:
        """
        Forward the native result without retaining geographic data.

        :param value: Native authorization enum.
        :type value: int
        :return: None.
        :rtype: None
        """

        self._log_status(value)
        status = _permission_status(value)
        if status == Qt.PermissionStatus.Undetermined:
            return
        self.pending = False
        granted = status == Qt.PermissionStatus.Granted
        self.finished.emit(granted, "" if granted else LOCATION_DENIED)
