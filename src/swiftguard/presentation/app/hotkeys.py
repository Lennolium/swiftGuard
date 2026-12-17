#!/usr/bin/env python3

"""
app/hotkeys.py: Coordinate preferences and native hotkeys.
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
from collections.abc import Callable
from typing import Literal

from PySide6.QtCore import QObject, Signal

from core.platform.hotkeys import CarbonHotkeys, HotkeyBackend, HotkeyError
from core.platform.shortcut import shortcut_parts
from core.storage.preference_writer import PreferenceWriter
from core.storage.preferences import hotkey

LOGGER = logging.getLogger(__name__)
Action = Literal["defuse", "pause"]


class GlobalHotkeys(QObject):
    """
    Keep registrations alive independently of window visibility.
    """

    changed = Signal()

    def __init__(
        self,
        writer: PreferenceWriter,
        defuse: Callable[[], None],
        pause: Callable[[], None],
        parent: QObject | None = None,
        *,
        backend: HotkeyBackend | None = None,
    ) -> None:
        """
        Create an inert owner; registrations begin with start.

        :param writer: Shared authenticated preference writer.
        :type writer: PreferenceWriter
        :param defuse: Model entry point enforcing defusal policy.
        :type defuse: Callable[[], None]
        :param pause: Model entry point enforcing toggle policy.
        :type pause: Callable[[], None]
        :param parent: Optional Qt lifetime owner.
        :type parent: QObject or None
        :param backend: Injectable native registration boundary.
        :type backend: HotkeyBackend or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.writer = writer
        self.backend = backend if backend is not None else CarbonHotkeys()
        self._callbacks = {"defuse": defuse, "pause": pause}
        self._handles: dict[Action, object] = {}
        self._registered: dict[Action, str] = {}
        self.errors: dict[Action, str] = {}
        self._closed = False
        self._started = False
        self.capture: Callable[[str], None] | None = None

    def start(self) -> None:
        """
        Try each verified configured shortcut once at startup.

        :return: None.
        :rtype: None
        """

        if self._closed or self._started:
            return
        self._started = True
        for action in ("defuse", "pause"):
            shortcut = getattr(self.writer.preferences, f"hotkey_{action}")
            if shortcut:
                self._register_initial(action, shortcut)
        self.changed.emit()

    def _register_initial(
        self,
        action: Action,
        shortcut: str,
    ) -> None:
        """
        Register a stored selection without changing persistence.

        :param action: Model operation associated with the shortcut.
        :type action: Action
        :param shortcut: Verified canonical key chord.
        :type shortcut: str
        :return: None.
        :rtype: None
        """

        if any(
            shortcut_parts(shortcut) == shortcut_parts(value)
            for value in self._registered.values()
        ):
            self.errors[action] = "duplicate"
            return
        try:
            handle = self.backend.register(
                shortcut, lambda: self._activate(action, shortcut)
            )
        except HotkeyError:
            self.errors[action] = "registration"
            LOGGER.warning("Global hotkey registration failed")
            return
        self._handles[action] = handle
        self._registered[action] = shortcut

    def _activate(
        self,
        action: Action,
        shortcut: str,
    ) -> None:
        """
        Reject callbacks from stale or uncommitted registrations.

        :param action: Requested model operation.
        :type action: Action
        :param shortcut: Key chord captured at registration time.
        :type shortcut: str
        :return: None.
        :rtype: None
        """

        if not self._closed and self._registered.get(action) == shortcut:
            if self.capture is not None:
                self.capture(shortcut)
            else:
                self._callbacks[action]()

    def select(
        self,
        action: Action,
        shortcut: str,
    ) -> bool:
        """
        Register, verify persistence, and retire the old choice.

        :param action: Model operation to configure.
        :type action: Action
        :param shortcut: Supported key chord or empty to disable.
        :type shortcut: str
        :return: Whether registration and persistence were accepted.
        :rtype: bool
        """

        if self._closed:
            return False
        try:
            hotkey(shortcut)
        except (TypeError, ValueError):
            self.errors[action] = "registration"
            self.changed.emit()
            return False
        other: Action = "pause" if action == "defuse" else "defuse"
        other_shortcut = getattr(self.writer.preferences, f"hotkey_{other}")
        if (
            shortcut
            and other_shortcut
            and (shortcut_parts(shortcut) == shortcut_parts(other_shortcut))
        ):
            self.errors[action] = "duplicate"
            self.changed.emit()
            return False
        if self._selection_unchanged(action, shortcut):
            self.errors.pop(action, None)
            self.changed.emit()
            return True
        new_handle = None
        if shortcut:
            try:
                new_handle = self.backend.register(
                    shortcut, lambda: self._activate(action, shortcut)
                )
            except HotkeyError:
                self.errors[action] = "registration"
                LOGGER.warning("Global hotkey registration failed")
                self.changed.emit()
                return False
        return self._commit_registration(action, shortcut, new_handle)

    def _selection_unchanged(
        self,
        action: Action,
        shortcut: str,
    ) -> bool:
        """
        Compare the candidate with the registered and persisted choice.

        :param action: Model operation being configured.
        :type action: Action
        :param shortcut: Candidate key chord, or empty to disable.
        :type shortcut: str
        :return: Whether registration and persistence already agree.
        :rtype: bool
        """

        registered = self._registered.get(action, "")
        return bool(
            (
                (not shortcut and not registered)
                or (
                    shortcut
                    and registered
                    and shortcut_parts(shortcut) == shortcut_parts(registered)
                )
            )
            and registered
            == getattr(self.writer.preferences, f"hotkey_{action}")
        )

    def _commit_registration(
        self,
        action: Action,
        shortcut: str,
        new_handle: object | None,
    ) -> bool:
        """
        Persist a registered choice before retiring its predecessor.

        :param action: Model operation being configured.
        :type action: Action
        :param shortcut: Candidate key chord, or empty to disable.
        :type shortcut: str
        :param new_handle: Candidate native registration, if any.
        :type new_handle: object or None
        :return: Whether persistence succeeded.
        :rtype: bool
        """

        if action == "defuse":
            self.writer.edit(hotkey_defuse=shortcut)
        else:
            self.writer.edit(hotkey_pause=shortcut)
        if not self.writer.flush():
            if new_handle is not None:
                try:
                    self.backend.unregister(new_handle)
                except HotkeyError:
                    LOGGER.error("Global hotkey rollback failed")
                    self.errors[action] = "cleanup"
            self.changed.emit()
            return False
        old_handle = self._handles.pop(action, None)
        self._registered.pop(action, None)
        self.errors.pop(action, None)
        if old_handle is not None:
            try:
                self.backend.unregister(old_handle)
            except HotkeyError:
                self.errors[action] = "cleanup"
                LOGGER.error("Global hotkey unregistration failed")
        if new_handle is not None:
            self._handles[action] = new_handle
            self._registered[action] = shortcut
        self.changed.emit()
        return True

    def close(self) -> None:
        """
        Disable native callbacks and release registrations once.

        :return: None.
        :rtype: None
        :raises HotkeyError: If native cleanup fails.
        """

        if self._closed:
            return
        self._closed = True
        self.capture = None
        self.backend.close()
        self._handles.clear()
        self._registered.clear()
