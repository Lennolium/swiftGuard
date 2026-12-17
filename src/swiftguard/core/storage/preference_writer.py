#!/usr/bin/env python3

"""
storage/preference_writer.py: Coalesce edits over current stored
settings.

Keep pending fields separate from authenticated preferences so unrelated
commits remain authoritative. Persistence failures discard edits and
permanently block this writer without publishing uncommitted settings.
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
from dataclasses import replace
from datetime import datetime
from typing import TypedDict, Unpack

from PySide6.QtCore import QObject, QTimer, Signal

from core.exceptions import SettingsTransferError, configuration_failure_reason
from core.storage.preferences import Preferences
from core.storage.settings import ConfigurationStore

LOGGER = logging.getLogger(__name__)
AUDITED_FIELDS = frozenset(
    {
        "countdown_sound",
        "countdown_volume",
        "shred_enabled",
        "shred_force",
        "require_auth",
        "require_access_auth",
        "require_critical_auth",
        "touch_id",
    }
)


class PreferenceChanges(TypedDict, total=False):
    """
    Limit UI edits to fields owned by the preference presentation.
    """

    appearance: str
    language: str
    require_auth: bool
    require_access_auth: bool
    require_critical_auth: bool
    touch_id: bool
    countdown_sound: bool
    countdown_volume: int | None
    check_updates: bool
    last_update_check: int
    hotkey_defuse: str
    hotkey_pause: str
    shred_enabled: bool
    shred_paths: tuple[str, ...]
    shred_force: bool
    shred_access_notice_hidden: bool
    shred_access_notice_seen: bool
    forgotten_device_rows: tuple[str, ...]
    smtp: dict[str, str]


class PreferenceWriter(QObject):
    """
    Own trailing UI writes without owning a second durable snapshot.
    """

    failed = Signal()
    audited = Signal(str, object, object)

    def __init__(
        self,
        store: ConfigurationStore | None,
        parent: QObject | None = None,
    ) -> None:
        """
        Initialize an inert writer or isolated in-memory preferences.

        :param store: Authenticated settings authority, if available.
        :type store: ConfigurationStore or None
        :param parent: Optional Qt lifetime owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self._store = store
        self._memory = Preferences() if store is None else None
        self._changes: PreferenceChanges = {}
        self._audit: list[tuple[str, object, datetime]] = []
        self._blocked = False
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self.flush)

    @property
    def preferences(self) -> Preferences:
        """
        Overlay pending edits on the latest authoritative preferences.

        :return: Current editable view with an independent SMTP mapping.
        :rtype: Preferences
        """

        if self._store is not None:
            current = self._store.preferences
        else:
            if self._memory is None:
                raise RuntimeError("In-memory preferences are unavailable")
            current = self._memory
        merged = replace(current, **self._changes)
        return replace(merged, smtp=dict(merged.smtp))

    @property
    def pending(self) -> bool:
        """
        Report whether UI edits await a durable commit.

        :return: Whether any fields are pending.
        :rtype: bool
        """

        return bool(self._changes)

    def edit(
        self,
        **changes: Unpack[PreferenceChanges],
    ) -> None:
        """
        Merge supplied fields and restart the trailing write deadline.

        :param changes: Explicit UI edits, never a complete snapshot.
        :type changes: Unpack[PreferenceChanges]
        :return: None.
        :rtype: None
        """

        if self._closed or self._blocked or not changes:
            return
        if self._store is not None and self._store.failed:
            self._fail()
            return
        if "smtp" in changes:
            changes["smtp"] = dict(changes["smtp"])
        if len(self._audit) >= 256 and not self.flush():
            return
        previous = self.preferences
        audit = [
            (name, value, datetime.now())
            for name, value in changes.items()
            if name in AUDITED_FIELDS and getattr(previous, name) != value
        ]
        if self._store is None:
            if self._memory is None:
                raise RuntimeError("In-memory preferences are unavailable")
            self._memory = replace(self._memory, **changes)
            for name, value, timestamp in audit:
                self.audited.emit(name, value, timestamp)
            return
        self._audit.extend(audit)
        self._changes.update(changes)
        self._timer.start()

    def flush(self) -> bool:
        """
        Synchronously commit edits over the latest store preferences.

        :return: Whether the writer is healthy and edits are committed.
        :rtype: bool
        """

        self._timer.stop()
        if self._closed or self._blocked:
            return False
        if self._store is not None and self._store.failed:
            self._fail()
            return False
        if not self._changes:
            return True
        if self._store is None:
            raise RuntimeError("Preference store is unavailable")
        try:
            self._store.update(preferences=self.preferences)
        except (SettingsTransferError, OSError) as error:
            self._fail(error)
            return False
        self._changes = {}
        audit, self._audit = self._audit, []
        for name, value, timestamp in audit:
            self.audited.emit(name, value, timestamp)
        return True

    def close(
        self,
        save: bool = True,
    ) -> bool:
        """
        Flush normal shutdown edits or discard them on fatal shutdown.

        :param save: Whether pending edits may be committed.
        :type save: bool
        :return: Whether normal shutdown committed successfully.
        :rtype: bool
        """

        result = self.flush() if save else False
        self._closed = True
        self._timer.stop()
        self._changes = {}
        self._audit = []
        return result

    def _fail(
        self,
        error: SettingsTransferError | OSError | None = None,
    ) -> None:
        """
        Latch one failure without overwriting an existing store reason.

        :param error: Known failure, without logging its text.
        :type error: SettingsTransferError or OSError or None
        :return: None.
        :rtype: None
        """

        self._timer.stop()
        self._changes = {}
        self._audit = []
        if self._blocked:
            return
        self._blocked = True
        if self._store is not None and not self._store.failed:
            self._store.failed = True
            if error is not None:
                self._store.failure_reason = configuration_failure_reason(
                    error
                )
        category = configuration_failure_reason(error) if error else "blocked"
        LOGGER.error(f"Preference commit failed: reason={category}")
        self.failed.emit()
