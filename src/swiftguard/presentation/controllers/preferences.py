#!/usr/bin/env python3

"""
controllers/preferences.py: Bind controls to pending
preferences.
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
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import (
    QContextMenuEvent,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
)
from PySide6.QtWidgets import QApplication, QLineEdit

from core.platform.authentication import AuthenticationService
from core.platform.clock import continuous_monotonic
from core.protection.incident import Incident
from core.protection.model import Device, Rule
from core.storage.preference_writer import PreferenceWriter
from core.storage.preferences import Preferences
from presentation.app.hotkeys import Action
from presentation.i18n import QT_TRANSLATE_NOOP, bind, translate
from presentation.pages.settings import email_fields, smtp_text_fields
from presentation.styling.themes import normalize_appearance

if TYPE_CHECKING:
    from PySide6.QtWidgets import QLabel

    from presentation.components.shortcut import (
        ShortcutRecorder,
        ShortcutRemoveButton,
    )
    from presentation.window import SwiftGuardWindow


type CriticalState = tuple[
    Preferences,
    Rule,
    frozenset[str],
    frozenset[str],
    tuple[tuple[str, Device], ...],
    bool,
    bool,
    Incident | None,
]


class PreferencesController(QObject):
    """
    Translate widget edits without owning configuration transactions.
    """

    CRITICAL_ACCESS_SECONDS = 120

    def __init__(
        self,
        window: SwiftGuardWindow,
        writer: PreferenceWriter,
    ) -> None:
        """
        Restore controls and submit only the fields edited by the user.

        :param window: Window providing editable settings controls.
        :type window: SwiftGuardWindow
        :param writer: Application-owned pending preference edits.
        :type writer: PreferenceWriter
        :return: None.
        :rtype: None
        """

        super().__init__(window)
        self.window = window
        self.loading = False
        self.writer = writer
        self.authentication = AuthenticationService(self)
        self.authentication.completed.connect(self._authentication_completed)
        self.authentication.active_changed.connect(
            lambda active: window.authentication_state_changed(
                active, policy=True
            )
        )
        self._authentication_serial = 0
        self._authentication_incident = window.model.incidents.current
        self._authentication_edit: (
            tuple[
                tuple[bool, bool, bool, bool],
                tuple[bool, bool, bool, bool],
            ]
            | None
        ) = None
        self._critical_edit: Callable[[], None] | None = None
        self._critical_snapshot: CriticalState | None = None
        self._critical_deadline = 0.0
        self._critical_grant: tuple[bool, Incident | None] | None = None
        self._critical_timer = QTimer(self)
        self._critical_timer.setSingleShot(True)
        self._critical_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._critical_timer.timeout.connect(self.revoke_critical_access)
        self._critical_focus_timer = QTimer(self)
        self._critical_focus_timer.setSingleShot(True)
        self._critical_focus_timer.setInterval(0)
        self._critical_focus_timer.timeout.connect(self.window_deactivated)
        window.model.changed.connect(self._validate_critical_access)
        self.shortcuts: dict[
            Action, tuple[ShortcutRecorder, ShortcutRemoveButton, QLabel]
        ] = {
            "defuse": (
                window.hotkey_defuse,
                window.hotkey_defuse_remove,
                window.hotkey_defuse_status,
            ),
            "pause": (
                window.hotkey_pause,
                window.hotkey_pause_remove,
                window.hotkey_pause_status,
            ),
        }
        self.writer.failed.connect(self.save_failed)
        if window.model.configuration_store is not None:
            self.restore(appearance=False)
        for field in smtp_text_fields(window).values():
            field.textChanged.connect(self.smtp_changed)
            field.installEventFilter(self)
        window.smtp_security.currentIndexChanged.connect(self.smtp_changed)
        self._sync_smtp_access()
        window.require_defuse_auth.toggled.connect(self.authentication_changed)
        window.require_access_auth.toggled.connect(self.authentication_changed)
        window.require_critical_auth.toggled.connect(
            self.authentication_changed
        )
        window.allow_touch_id.toggled.connect(self.authentication_changed)
        window.countdown_sound.toggled.connect(self.countdown_sound_changed)
        window.countdown_volume.currentIndexChanged.connect(
            self.countdown_volume_changed
        )
        window.check_updates.toggled.connect(
            lambda _: (
                self.writer.edit(
                    check_updates=window.check_updates.isChecked()
                )
                if not self.loading
                else None
            )
        )
        window.languages.changed.connect(
            lambda: (
                self.writer.edit(language=window.languages.mode)
                if not self.loading
                else None
            )
        )
        window.appearance.currentIndexChanged.connect(self.appearance_changed)
        window.theme_choice.currentIndexChanged.connect(
            self.appearance_changed
        )
        for action, (choice, remove, status) in self.shortcuts.items():
            remove.clicked.connect(
                lambda _checked=False, name=action: self.clear_hotkey(name)
            )
            choice.shortcutChanged.connect(
                lambda shortcut, name=action: self.hotkey_changed(
                    name, shortcut
                )
            )
            choice.recordingChanged.connect(
                lambda active, control=choice: self.hotkey_recording(
                    control, active
                )
            )
            choice.invalid.connect(
                lambda source, label=status: bind(label, "text", source)
            )
        window.session.hotkeys.changed.connect(self.refresh_hotkeys)
        self.refresh_hotkeys()

    def eventFilter(
        self,
        watched: QObject,
        event: QEvent,
    ) -> bool:
        """
        Request access before editing a protected SMTP text field.

        :param watched: Object receiving the event.
        :type watched: QObject
        :param event: Incoming Qt event.
        :type event: QEvent
        :return: Whether the event was consumed.
        :rtype: bool
        """

        if not isinstance(watched, QLineEdit) or self.loading:
            return super().eventFilter(watched, event)
        kind = event.type()
        if kind in (
            QEvent.Type.FocusIn,
            QEvent.Type.KeyPress,
            QEvent.Type.InputMethod,
            QEvent.Type.Drop,
            QEvent.Type.ContextMenu,
            QEvent.Type.MouseButtonPress,
        ):
            self._sync_smtp_access()
        if not watched.isReadOnly():
            return super().eventFilter(watched, event)
        if self._handle_locked_smtp_event(watched, event):
            return True
        return super().eventFilter(watched, event)

    def _handle_locked_smtp_event(
        self,
        field: QLineEdit,
        event: QEvent,
    ) -> bool:
        """
        Handle editing attempts without changing a locked field.

        :param field: SMTP text field.
        :type field: QLineEdit
        :param event: Incoming Qt event.
        :type event: QEvent
        :return: Whether the event was consumed.
        :rtype: bool
        """

        if event.type() == QEvent.Type.ContextMenu and isinstance(
            event, QContextMenuEvent
        ):
            self._smtp_context_menu(field, event)
            return True
        editing_event = self._smtp_editing_event(event)
        middle_click = (
            event.type() == QEvent.Type.MouseButtonPress
            and isinstance(event, QMouseEvent)
            and event.button() == Qt.MouseButton.MiddleButton
        )
        if editing_event or middle_click:
            self.request_critical_change(lambda: None, lambda: None)
        return editing_event or middle_click

    def _smtp_context_menu(
        self,
        field: QLineEdit,
        event: QContextMenuEvent,
    ) -> None:
        """
        Offer read-only actions and an explicit authorization action.

        :param field: SMTP text field.
        :type field: QLineEdit
        :param event: Context menu event.
        :type event: QContextMenuEvent
        :return: None.
        :rtype: None
        """

        menu = field.createStandardContextMenu()
        menu.addSeparator()
        unlock = menu.addAction(
            translate(
                "swiftGuard", "Authenticate to change security settings."
            )
        )
        selected = menu.exec(event.globalPos())
        menu.deleteLater()
        if selected is unlock:
            self.request_critical_change(lambda: None, lambda: None)

    @staticmethod
    def _smtp_editing_event(event: QEvent) -> bool:
        """
        Identify input that can change an SMTP text field.

        :param event: Incoming Qt event.
        :type event: QEvent
        :return: Whether the input could modify text.
        :rtype: bool
        """

        if event.type() in (
            QEvent.Type.InputMethod,
            QEvent.Type.Drop,
        ):
            return True
        if event.type() != QEvent.Type.KeyPress or not isinstance(
            event, QKeyEvent
        ):
            return False
        if event.matches(QKeySequence.StandardKey.Copy) or event.matches(
            QKeySequence.StandardKey.SelectAll
        ):
            return False
        return (
            bool(event.text() and event.text().isprintable())
            or event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete)
            or any(
                event.matches(shortcut)
                for shortcut in (
                    QKeySequence.StandardKey.Cut,
                    QKeySequence.StandardKey.Paste,
                    QKeySequence.StandardKey.Undo,
                    QKeySequence.StandardKey.Redo,
                )
            )
        )

    def _sync_smtp_access(self) -> None:
        """
        Lock SMTP text controls unless critical edits are authorized.

        :return: None.
        :rtype: None
        """

        model = self.window.model
        locked = (
            self._critical_edit is not None
            or self._authentication_edit is not None
            or model.incidents.authentication_pending
            or bool(model.configuration_error)
            or model._closed
            or (
                self.critical_authentication_required()
                and (
                    self._critical_grant
                    != (model._touch_id_allowed(), model.incidents.current)
                    or continuous_monotonic() >= self._critical_deadline
                    or self._critical_incident_blocks_edits()
                )
            )
        )
        for field in smtp_text_fields(self.window).values():
            field.setReadOnly(locked)

    def restore(
        self,
        *,
        appearance: bool = True,
    ) -> None:
        """
        Restore verified settings without generating edits or prompts.

        :param appearance: Restore selection after a failed commit;
            startup already resolved any explicit theme override.
        :type appearance: bool
        :return: None.
        :rtype: None
        """

        window = self.window
        preferences = self.writer.preferences
        self.loading = True
        try:
            for control, checked in (
                (window.require_defuse_auth, preferences.require_auth),
                (window.require_access_auth, preferences.require_access_auth),
                (
                    window.require_critical_auth,
                    preferences.require_critical_auth,
                ),
                (window.allow_touch_id, preferences.touch_id),
                (window.countdown_sound, preferences.countdown_sound),
                (window.check_updates, preferences.check_updates),
            ):
                with QSignalBlocker(control):
                    control.setChecked(checked)
            window.countdown_volume.setVisible(preferences.countdown_sound)
            with QSignalBlocker(window.countdown_volume):
                volume = preferences.countdown_volume
                window.countdown_volume.setCurrentIndex(
                    window.countdown_volume.findData(
                        -1 if volume is None else volume
                    )
                )
            self._restore_smtp(preferences.smtp)
            if appearance:
                mode = normalize_appearance(preferences.appearance)
                index = window.appearance.findData(mode)
                with QSignalBlocker(window.appearance):
                    window.appearance.setCurrentIndex(index)
                window.change_appearance(index)
            window.languages.set_language(preferences.language)
            window.model.require_auth = preferences.require_auth
            window.model.require_access_auth = preferences.require_access_auth
            window.model.require_critical_auth = (
                preferences.require_critical_auth
            )
            window.model.touch_id = preferences.touch_id
            window.refresh_authentication_options()
            window.refresh_email_configuration()
        finally:
            self.loading = False

    def smtp_changed(
        self,
        *_: object,
    ) -> None:
        """
        Authorize SMTP edits without exposing their contents.

        :param _: Ignored Qt change signal arguments.
        :type _: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        if self.loading:
            return
        requested = email_fields(self.window)
        sender = self.sender()
        if sender is self.window.smtp_security and requested["smtp_port"] in (
            "587",
            "465",
            "25",
        ):
            requested["smtp_port"] = {
                "TLS": "465",
                "STARTTLS": "587",
                "No encryption": "25",
            }[requested["smtp_security"]]
        if requested == self.writer.preferences.smtp:
            return
        field = sender if isinstance(sender, QLineEdit) else None
        cursor = field.cursorPosition() if field is not None else 0
        selection = (
            (field.selectionStart(), field.selectionLength())
            if field is not None
            else (-1, 0)
        )
        self.request_critical_change(
            lambda: self._apply_smtp(requested, field, cursor, selection),
            lambda: self._restore_smtp(self.writer.preferences.smtp),
        )

    def _restore_smtp(
        self,
        values: dict[str, str],
    ) -> None:
        """
        Restore SMTP controls without emitting edits.

        :param values: Accepted SMTP values.
        :type values: dict[str, str]
        :return: None.
        :rtype: None
        """

        window = self.window
        for name, field in smtp_text_fields(window).items():
            if field.text() != values[name]:
                with QSignalBlocker(field):
                    if self.loading or field.isReadOnly():
                        field.setText(values[name])
                    else:
                        field.selectAll()
                        field.insert(values[name])
        with QSignalBlocker(window.smtp_security):
            window.smtp_security.setCurrentIndex(
                window.smtp_security.findData(values["smtp_security"])
            )
        window.refresh_email_configuration()

    def _apply_smtp(
        self,
        values: dict[str, str],
        field: QLineEdit | None,
        cursor: int,
        selection: tuple[int, int],
    ) -> None:
        """
        Apply an authorized SMTP snapshot and synchronize its controls.

        :param values: Authorized SMTP values.
        :type values: dict[str, str]
        :param field: Text control that initiated the edit, if any.
        :type field: QLineEdit or None
        :param cursor: Cursor position after the requested edit.
        :type cursor: int
        :param selection: Selection start and length after the edit.
        :type selection: tuple[int, int]
        :return: None.
        :rtype: None
        """

        self.writer.edit(smtp=values)
        if email_fields(self.window) != self.writer.preferences.smtp:
            self._restore_smtp(self.writer.preferences.smtp)
            if field is not None:
                start, length = selection
                if start >= 0:
                    if cursor == start:
                        field.setSelection(start + length, -length)
                    else:
                        field.setSelection(start, length)
                else:
                    field.setCursorPosition(cursor)

    def countdown_volume_changed(
        self,
        _index: int,
    ) -> None:
        """
        Store the selected volume for the next countdown.

        :return: None.
        :rtype: None
        """

        if self.loading:
            return
        value = self.window.countdown_volume.currentData()
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or not -1 <= value <= 100
        ):
            raise ValueError("Invalid countdown volume selection")
        requested = None if value == -1 else value
        if requested == self.writer.preferences.countdown_volume:
            return
        self.request_critical_change(
            lambda: self.writer.edit(countdown_volume=requested),
            self.restore,
        )

    def countdown_sound_changed(
        self,
        enabled: bool,
    ) -> None:
        """
        Authenticate countdown audio edits and restore pending controls.

        :param enabled: Requested audio state.
        :type enabled: bool
        :return: None.
        :rtype: None
        """

        if self.loading or enabled == self.writer.preferences.countdown_sound:
            return
        self.request_critical_change(
            lambda: self.writer.edit(countdown_sound=enabled),
            self.restore,
        )

    def critical_authentication_required(self) -> bool:
        """
        Combine persisted and pending policy without allowing opt-out.

        :return: Whether critical edits need authentication.
        :rtype: bool
        """

        store = self.window.model.configuration_store
        return self.window.model.require_critical_auth or (
            store is not None and store.preferences.require_critical_auth
        )

    def _critical_state(self) -> CriticalState:
        """
        Snapshot policy and edit targets to reject stale authorization.

        :return: Current configuration and incident state.
        :rtype: CriticalState
        """

        model = self.window.model
        return (
            self.writer.preferences,
            model.rule,
            frozenset(model.trusted),
            frozenset(model.dead_man_switches),
            tuple(model.devices.items()),
            self.critical_authentication_required(),
            model._touch_id_allowed(),
            model.incidents.current,
        )

    def request_critical_change(
        self,
        apply: Callable[[], None],
        restore: Callable[[], None],
    ) -> None:
        """
        Authorize edits within a short, non-renewing settings session.

        :param apply: Deferred edit after current-state validation.
        :type apply: collections.abc.Callable[[], None]
        :param restore: Restore controls while authorization is pending.
        :type restore: collections.abc.Callable[[], None]
        :return: None.
        :rtype: None
        """

        model = self.window.model
        if self.loading:
            return
        if (
            self._critical_edit is not None
            or self._authentication_edit is not None
            or model.incidents.authentication_pending
            or model.configuration_error
            or model._closed
        ):
            restore()
            return
        if not self.critical_authentication_required():
            apply()
            return
        if self._critical_incident_blocks_edits():
            restore()
            logging.getLogger(__name__).warning(
                "Critical settings edit blocked during incident"
            )
            return
        if self.critical_changes_allowed():
            apply()
            return
        restore()
        self._authentication_serial += 1
        self._critical_snapshot = self._critical_state()
        self._critical_edit = apply
        self._sync_smtp_access()
        self.authentication.request(
            self._authentication_serial,
            model._touch_id_allowed(),
            translate(
                "swiftGuard", "Authenticate to change security settings."
            ),
        )

    def _critical_incident_blocks_edits(self) -> bool:
        """
        Keep critical settings locked during an active response.

        :return: Whether incident handling prevents settings edits.
        :rtype: bool
        """

        model = self.window.model
        return (
            model.alarm
            or model.incidents.response_committed
            or model.outcome == "critical"
        )

    def critical_changes_allowed(self) -> bool:
        """
        Check the sleep-inclusive deadline without extending access.

        :return: Whether protected controls may apply changes now.
        :rtype: bool
        """

        model = self.window.model
        if not self.critical_authentication_required():
            return not model.configuration_error and not model._closed
        if (
            model.configuration_error
            or model._closed
            or model.incidents.authentication_pending
            or self._critical_incident_blocks_edits()
        ):
            self.revoke_critical_access()
            return False
        if (
            self._critical_grant
            == (model._touch_id_allowed(), model.incidents.current)
            and continuous_monotonic() < self._critical_deadline
        ):
            return True
        self.revoke_critical_access()
        return False

    def _validate_critical_access(self) -> None:
        """
        Retire a grant when protection or incident state changes.

        :return: None.
        :rtype: None
        """

        if self._critical_grant is not None:
            self.critical_changes_allowed()
        self._sync_smtp_access()

    def revoke_critical_access(
        self,
        *,
        cancel_pending: bool = False,
    ) -> None:
        """
        Lock the selection panel and optionally retire its challenge.

        :param cancel_pending: Reject callbacks when hiding or stopping.
        :type cancel_pending: bool
        :return: None.
        :rtype: None
        """

        if self._critical_grant is not None:
            self.window.shred_selection_revision += 1
        self._critical_deadline = 0.0
        self._critical_grant = None
        self._critical_timer.stop()
        self._sync_smtp_access()
        if cancel_pending and self._critical_edit is not None:
            self._authentication_serial += 1
            self._critical_edit = None
            self._critical_snapshot = None
            self.authentication.cancel()
            self._sync_smtp_access()
        if self.critical_authentication_required():
            self.window.boxes["shredding"].hide()
            self.window.sync_open_buttons()

    def window_deactivated(self) -> None:
        """
        Keep access only while focus stays in the application cluster.

        :return: None.
        :rtype: None
        """

        if self.window.authentication_active:
            return
        active = QApplication.activeWindow()
        while active is not None:
            if active is self.window or active in self.window.boxes.values():
                return
            active = active.parentWidget()
        self.revoke_critical_access(cancel_pending=True)

    def defer_window_deactivation(self) -> None:
        """
        Check focus after Qt finishes switching the active window.

        :return: None.
        :rtype: None
        """

        self._critical_focus_timer.start()

    def hotkey_changed(
        self,
        action: Action,
        shortcut: str,
    ) -> None:
        """
        Apply one shortcut and restore its selection on failure.

        :param action: Model operation whose shortcut was edited.
        :type action: Action
        :param shortcut: Captured canonical chord or empty to disable.
        :type shortcut: str
        :return: None.
        :rtype: None
        """

        if self.loading:
            return
        self.window.session.hotkeys.select(action, shortcut)
        self.refresh_hotkeys()

    def hotkey_recording(
        self,
        control: ShortcutRecorder,
        active: bool,
    ) -> None:
        """
        Route existing native shortcuts into capture, never protection.

        :param control: Focused recorder receiving registered chords.
        :type control: ShortcutRecorder
        :param active: Whether explicit shortcut recording is active.
        :type active: bool
        :return: None.
        :rtype: None
        """

        self.window.session.hotkeys.capture = (
            control.accept_shortcut if active else None
        )

    def clear_hotkey(
        self,
        action: Action,
    ) -> None:
        """
        Remove a saved shortcut through verified persistence.

        :param action: Model operation whose binding should be removed.
        :type action: Action
        :return: None.
        :rtype: None
        """

        choice, _, _ = self.shortcuts[action]
        choice.cancel_recording()
        self.hotkey_changed(action, "")
        choice.setFocus()

    def refresh_hotkeys(self) -> None:
        """
        Display saved selections and sanitized native errors.

        :return: None.
        :rtype: None
        """

        for action, (choice, remove, status) in self.shortcuts.items():
            preferences = self.writer.preferences
            value = (
                preferences.hotkey_defuse
                if action == "defuse"
                else preferences.hotkey_pause
            )
            choice.set_shortcut(value)
            remove.setVisible(bool(value))
            error = self.window.session.hotkeys.errors.get(action)
            if error == "duplicate":
                source = QT_TRANSLATE_NOOP(
                    "swiftGuard", "This shortcut is already selected."
                )
            elif error == "registration":
                source = QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Shortcut could not be registered; it may be in use "
                    "or unavailable on this system.",
                )
            elif error == "cleanup":
                source = QT_TRANSLATE_NOOP(
                    "swiftGuard",
                    "Shortcut cleanup failed. Restart swiftGuard.",
                )
            else:
                source = ""
            bind(status, "text", source)

    def authentication_changed(
        self,
        *_: object,
    ) -> None:
        """
        Guard opt-outs and apply accepted authentication control edits.

        :param _: Ignored Qt change signal arguments.
        :type _: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        if self.loading:
            return
        window = self.window
        previous = (
            window.model._authentication_required(False),
            window.model._authentication_required(True),
            window.model._touch_id_allowed(),
            self.critical_authentication_required(),
        )
        requested = (
            window.require_defuse_auth.isChecked(),
            window.require_access_auth.isChecked(),
            window.allow_touch_id.isChecked(),
            window.require_critical_auth.isChecked(),
        )
        if (
            window.model.incidents.authentication_pending
            or self._critical_edit is not None
        ):
            self._set_authentication_controls(previous)
            return
        relaxing = (
            (previous[0] and not requested[0])
            or (previous[1] and not requested[1])
            or (any(previous[:2]) and not previous[2] and requested[2])
            or (previous[3] and not requested[3])
            or (previous[3] and not previous[2] and requested[2])
        )
        if self._authentication_edit is not None or relaxing:
            self._set_authentication_controls(previous)
            if self._authentication_edit is not None:
                return
            if (
                window.model.alarm
                or window.model.incidents.response_committed
                or window.model.outcome == "critical"
            ):
                logging.getLogger(__name__).warning(
                    "Authentication policy relaxation blocked during incident"
                )
                return
            self._authentication_serial += 1
            self._authentication_incident = window.model.incidents.current
            self._authentication_edit = (previous, requested)
            self._sync_smtp_access()
            self.authentication.request(
                self._authentication_serial,
                previous[2],
                translate(
                    "swiftGuard",
                    QT_TRANSLATE_NOOP(
                        "swiftGuard",
                        "Authenticate to change security settings.",
                    ),
                ),
            )
            return
        self._apply_authentication_controls()

    def _set_authentication_controls(
        self,
        values: tuple[bool, bool, bool, bool],
    ) -> None:
        """
        Restore authentication controls without accepting pending edits.

        :param values: Defusal, access, biometric and critical choices.
        :type values: tuple[bool, bool, bool, bool]
        :return: None.
        :rtype: None
        """

        for control, checked in zip(
            (
                self.window.require_defuse_auth,
                self.window.require_access_auth,
                self.window.allow_touch_id,
                self.window.require_critical_auth,
            ),
            values,
            strict=True,
        ):
            with QSignalBlocker(control):
                control.setChecked(checked)

    def _authentication_completed(
        self,
        token: int,
        success: bool,
    ) -> None:
        """
        Revalidate the prior policy before applying an authorized edit.

        :param token: Native challenge identity.
        :type token: int
        :param success: Whether native authentication succeeded.
        :type success: bool
        :return: None.
        :rtype: None
        """

        if token == self._authentication_serial and self._critical_edit:
            apply = self._critical_edit
            self._critical_edit = None
            model = self.window.model
            if (
                success
                and self._critical_state() == self._critical_snapshot
                and not self._critical_incident_blocks_edits()
                and not model.incidents.authentication_pending
                and not model.configuration_error
                and not model._closed
            ):
                self._critical_grant = (
                    model._touch_id_allowed(),
                    model.incidents.current,
                )
                self._critical_deadline = (
                    continuous_monotonic() + self.CRITICAL_ACCESS_SECONDS
                )
                self._critical_timer.start(self.CRITICAL_ACCESS_SECONDS * 1000)
                self._sync_smtp_access()
                apply()
            else:
                logging.getLogger(__name__).warning(
                    "Critical settings edit denied or no longer applicable"
                )
                self._sync_smtp_access()
            self._critical_snapshot = None
            return
        if (
            token != self._authentication_serial
            or self._authentication_edit is None
        ):
            return
        previous, requested = self._authentication_edit
        self._authentication_edit = None
        self._sync_smtp_access()
        model = self.window.model
        current = (
            model._authentication_required(False),
            model._authentication_required(True),
            model._touch_id_allowed(),
            self.critical_authentication_required(),
        )
        if (
            not success
            or current != previous
            or model.alarm
            or model.incidents.current != self._authentication_incident
            or model.incidents.response_committed
            or model.outcome == "critical"
            or model.configuration_error
        ):
            logging.getLogger(__name__).warning(
                "Authentication policy edit denied or no longer applicable"
            )
            return
        self._set_authentication_controls(requested)
        self._apply_authentication_controls()

    def stop(self) -> None:
        """
        Cancel pending policy authorization before window shutdown.

        :return: None.
        :rtype: None
        """

        self._authentication_serial += 1
        self._authentication_edit = None
        self._critical_edit = None
        self._critical_snapshot = None
        self._critical_focus_timer.stop()
        self.revoke_critical_access()
        self.authentication.cancel()

    def _apply_authentication_controls(self) -> None:
        """
        Persist accepted policy controls using the existing writer.

        :return: None.
        :rtype: None
        """

        window = self.window
        for control, access in (
            (window.require_defuse_auth, False),
            (window.require_access_auth, True),
        ):
            if (
                not control.isChecked()
                and window.model._authentication_required(access)
                and (
                    window.model.alarm
                    or (not access and window.model.outcome == "critical")
                )
            ):
                with QSignalBlocker(control):
                    control.setChecked(True)
        window.refresh_authentication_options()
        window.model.require_auth = window.require_defuse_auth.isChecked()
        window.model.require_access_auth = (
            window.require_access_auth.isChecked()
        )
        window.model.touch_id = window.allow_touch_id.isChecked()
        window.model.require_critical_auth = (
            window.require_critical_auth.isChecked()
        )
        self.revoke_critical_access()
        self.writer.edit(
            require_auth=window.require_defuse_auth.isChecked(),
            require_access_auth=window.require_access_auth.isChecked(),
            require_critical_auth=window.require_critical_auth.isChecked(),
        )
        if window.allow_touch_id.isEnabled():
            self.writer.edit(touch_id=window.allow_touch_id.isChecked())

    def appearance_changed(
        self,
        index: int,
    ) -> None:
        """
        Persist selected appearance modes, never OS-resolved palettes.

        :param index: Selected index from the emitting control.
        :type index: int
        :return: None.
        :rtype: None
        """

        if (
            not self.loading
            and index >= 0
            and (
                self.sender() is not self.window.appearance
                or self.window.appearance.itemData(index)
                == self.window.appearance_mode
            )
        ):
            self.writer.edit(appearance=self.window.appearance_mode)

    def save_failed(self) -> None:
        """
        Roll controls back and expose the existing configuration latch.

        :return: None.
        :rtype: None
        """

        self.restore()
        self.window.refresh_devices()
        self.window.configuration_failed(
            QT_TRANSLATE_NOOP(
                "swiftGuard",
                "Configuration could not be saved. Restart to verify it.",
            )
        )
