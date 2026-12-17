#!/usr/bin/env python3

"""
platform/authentication.py: Authenticate with macOS without storing
secrets.

Use fresh LocalAuthentication contexts and deliver native replies
through Qt's queued connection. Password-only requests use Security
access control, never a Keychain item or an application password dialog.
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
from typing import Protocol

from PySide6.QtCore import QObject, Qt, Signal

LOGGER = logging.getLogger(__name__)


class _AuthenticationContext(Protocol):
    """
    Represent the retained native authentication context.
    """

    def invalidate(self) -> None:
        """
        Cancel the native authentication context.

        :return: None.
        :rtype: None
        """

        ...


class AuthenticationService(QObject):
    """
    Hold one cancellable native challenge without blocking Qt timers.
    """

    completed = Signal(int, bool)
    active_changed = Signal(bool)
    _reply = Signal(int, bool)

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Initialize the native request lifetime and queued reply bridge.

        :param parent: Qt owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self._context: _AuthenticationContext | None = None
        self._token: int | None = None
        self._reply.connect(self._complete, Qt.ConnectionType.QueuedConnection)

    def available(self) -> bool:
        """
        Check device-owner authentication without a credential prompt.

        macOS reports unavailable authentication, including a missing
        account password, through its policy capability and error.

        :return: Whether macOS can authenticate the device owner.
        :rtype: bool
        """

        if sys.platform != "darwin":
            return False
        context = None
        try:
            import LocalAuthentication as native

            context = native.LAContext.new()
            available, error = context.canEvaluatePolicy_error_(
                native.LAPolicyDeviceOwnerAuthentication, None
            )
            return bool(available) and error is None
        except Exception:  # noqa: BLE001 -- Capability errors deny activation.
            LOGGER.warning("Native authentication capability check failed")
            return False
        finally:
            if context is not None:
                try:
                    context.invalidate()
                except Exception:  # noqa: BLE001 -- No challenge was issued.
                    LOGGER.warning("Capability context invalidation failed")

    def touch_id_available(self) -> bool:
        """
        Probe biometrics without presenting a challenge.

        :return: Whether an enrolled Touch ID sensor is usable.
        :rtype: bool
        """

        if sys.platform != "darwin":
            return False
        try:
            import LocalAuthentication as native

            context = native.LAContext.new()
            available, error = context.canEvaluatePolicy_error_(
                native.LAPolicyDeviceOwnerAuthenticationWithBiometrics,
                None,
            )
            result = (
                bool(available)
                and error is None
                and context.biometryType() == native.LABiometryTypeTouchID
            )
            context.invalidate()
            return result
        except Exception:  # noqa: BLE001 -- Native failures must deny access.
            LOGGER.warning("Touch ID capability check failed")
            return False

    def request(
        self,
        token: int,
        touch_id: bool,
        reason: str,
    ) -> None:
        """
        Start a fresh native challenge, denying unsupported platforms.

        :param token: Unique request identity.
        :type token: int
        :param touch_id: Allow system biometrics and password fallback.
        :type touch_id: bool
        :param reason: Nonsecret explanation shown by macOS.
        :type reason: str
        :return: None.
        :rtype: None
        """

        self.cancel()
        self._token = token
        LOGGER.info(f"Native authentication requested: biometrics={touch_id}")
        self.active_changed.emit(True)
        try:
            if sys.platform != "darwin":
                raise RuntimeError("Native authentication unavailable")
            import LocalAuthentication as native

            context = native.LAContext.new()
            self._context = context
            context.setTouchIDAuthenticationAllowableReuseDuration_(0)
            available, error = context.canEvaluatePolicy_error_(
                native.LAPolicyDeviceOwnerAuthentication, None
            )
            if not available or error is not None:
                raise RuntimeError("Native authentication unavailable")

            def reply(
                success: bool,
                failure: object,
            ) -> None:
                """
                Forward only an error-free native success through Qt.

                :param success: Native authentication result.
                :type success: bool
                :param failure: Native error or None.
                :type failure: object
                :return: None.
                :rtype: None
                """

                self._reply.emit(token, bool(success) and failure is None)

            if touch_id:
                context.evaluatePolicy_localizedReason_reply_(
                    native.LAPolicyDeviceOwnerAuthentication, reason, reply
                )
            else:
                import Security

                access, error = Security.SecAccessControlCreateWithFlags(
                    None,
                    Security.kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
                    Security.kSecAccessControlDevicePasscode,
                    None,
                )
                if access is None or error is not None:
                    raise RuntimeError("Password authentication unavailable")
                context.evaluateAccessControl_operation_localizedReason_reply_(
                    access,
                    native.LAAccessControlOperationUseItem,
                    reason,
                    reply,
                )
        except Exception:  # noqa: BLE001 -- Native failures must deny access.
            LOGGER.warning("Native authentication could not be started")
            self._reply.emit(token, False)

    def _complete(
        self,
        token: int,
        success: bool,
    ) -> None:
        """
        Discard stale replies and consume each live result only once.

        :param token: Identity returned by the native callback.
        :type token: int
        :param success: Verified native success without an error.
        :type success: bool
        :return: None.
        :rtype: None
        """

        if token != self._token:
            return
        LOGGER.info(f"Native authentication completed: success={success}")
        self.cancel()
        self.completed.emit(token, success)

    def cancel(self) -> None:
        """
        Invalidate the active context and ignore subsequent callbacks.

        :return: None.
        :rtype: None
        """

        active = self._token is not None
        self._token = None
        context, self._context = self._context, None
        if context is not None:
            try:
                context.invalidate()
            except Exception:  # noqa: BLE001 -- Replies remain invalidated.
                LOGGER.warning("Native authentication invalidation failed")
        if active:
            self.active_changed.emit(False)
