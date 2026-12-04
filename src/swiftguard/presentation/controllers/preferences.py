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
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QSignalBlocker

from core.platform.authentication import AuthenticationService
from core.storage.preference_writer import PreferenceWriter
from presentation.app.hotkeys import Action
from presentation.i18n import QT_TRANSLATE_NOOP, bind, translate
from presentation.pages.settings import email_fields, smtp_text_fields

if TYPE_CHECKING:
    from PySide6.QtWidgets import QLabel

    from presentation.components.shortcut import (
        ShortcutRecorder,
        ShortcutRemoveButton,
    )
    from presentation.window import SwiftGuardWindow


class PreferencesController(QObject):
    """
    Translate widget edits without owning configuration transactions.
    """

    def __init__(
        self, window: SwiftGuardWindow, writer: PreferenceWriter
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
            tuple[tuple[bool, bool, bool], tuple[bool, bool, bool]] | None
        ) = None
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
        window.smtp_security.currentIndexChanged.connect(self.smtp_changed)
        window.require_defuse_auth.toggled.connect(self.authentication_changed)
        window.require_access_auth.toggled.connect(self.authentication_changed)
        window.allow_touch_id.toggled.connect(self.authentication_changed)
        window.countdown_sound.toggled.connect(
            lambda _: (
                self.writer.edit(
                    countdown_sound=window.countdown_sound.isChecked()
                )
                if not self.loading
                else None
            )
        )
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

    def restore(self, *, appearance: bool = True) -> None:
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
            for name, field in smtp_text_fields(window).items():
                with QSignalBlocker(field):
                    field.setText(preferences.smtp[name])
            with QSignalBlocker(window.smtp_security):
                window.smtp_security.setCurrentIndex(
                    window.smtp_security.findData(
                        preferences.smtp["smtp_security"]
                    )
                )
            if appearance:
                mode = preferences.appearance
                if mode in ("classic_light", "classic_dark"):
                    mode = "classic"
                index = window.appearance.findData(mode)
                with QSignalBlocker(window.appearance):
                    window.appearance.setCurrentIndex(index)
                window.change_appearance(index)
            window.languages.set_language(preferences.language)
            window.model.require_auth = preferences.require_auth
            window.model.require_access_auth = preferences.require_access_auth
            window.model.touch_id = preferences.touch_id
            window.refresh_authentication_options()
            window.refresh_email_configuration()
        finally:
            self.loading = False

    def smtp_changed(self, *_: object) -> None:
        """
        Snapshot related SMTP controls without exposing their contents.

        :param _: Ignored Qt change signal arguments.
        :type _: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        if self.loading:
            return
        self.writer.edit(smtp=email_fields(self.window))

    def countdown_volume_changed(self, _index: int) -> None:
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
        self.writer.edit(countdown_volume=None if value == -1 else value)

    def hotkey_changed(self, action: Action, shortcut: str) -> None:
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
        self, control: ShortcutRecorder, active: bool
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

    def clear_hotkey(self, action: Action) -> None:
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

    def authentication_changed(self, *_: object) -> None:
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
        )
        requested = (
            window.require_defuse_auth.isChecked(),
            window.require_access_auth.isChecked(),
            window.allow_touch_id.isChecked(),
        )
        if window.model.incidents.authentication_pending:
            self._set_authentication_controls(previous)
            return
        relaxing = (
            (previous[0] and not requested[0])
            or (previous[1] and not requested[1])
            or (any(previous[:2]) and not previous[2] and requested[2])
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
        self, values: tuple[bool, bool, bool]
    ) -> None:
        """
        Restore authentication controls without accepting pending edits.

        :param values: Defusal, access and biometric choices.
        :type values: tuple[bool, bool, bool]
        :return: None.
        :rtype: None
        """

        for control, checked in zip(
            (
                self.window.require_defuse_auth,
                self.window.require_access_auth,
                self.window.allow_touch_id,
            ),
            values,
            strict=True,
        ):
            with QSignalBlocker(control):
                control.setChecked(checked)

    def _authentication_completed(self, token: int, success: bool) -> None:
        """
        Revalidate the prior policy before applying an authorized edit.

        :param token: Native challenge identity.
        :type token: int
        :param success: Whether native authentication succeeded.
        :type success: bool
        :return: None.
        :rtype: None
        """

        if (
            token != self._authentication_serial
            or self._authentication_edit is None
        ):
            return
        previous, requested = self._authentication_edit
        self._authentication_edit = None
        model = self.window.model
        current = (
            model._authentication_required(False),
            model._authentication_required(True),
            model._touch_id_allowed(),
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
        self.writer.edit(
            require_auth=window.require_defuse_auth.isChecked(),
            require_access_auth=window.require_access_auth.isChecked(),
        )
        if window.allow_touch_id.isEnabled():
            self.writer.edit(touch_id=window.allow_touch_id.isChecked())

    def appearance_changed(self, *_: object) -> None:
        """
        Persist selected appearance modes, never OS-resolved palettes.

        :param _: Ignored Qt change signal arguments.
        :type _: tuple[object, ...]
        :return: None.
        :rtype: None
        """

        if not self.loading:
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
