#!/usr/bin/env python3

"""
platform/test_hotkeys.py: Isolated global shortcut regressions.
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
import unittest
from collections.abc import Callable
from dataclasses import replace
from typing import ClassVar, cast
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from core.platform.hotkeys import CarbonHotkeys, HotkeyError, _HotkeyID
from core.platform.shortcut import shortcut_parts
from core.storage.preference_writer import PreferenceWriter
from core.storage.preferences import (
    Preferences,
    decode_preferences,
    encode_preferences,
)
from core.storage.settings import ConfigurationStore
from presentation.app.hotkeys import GlobalHotkeys
from presentation.components.shortcut import ShortcutRecorder
from presentation.window import SwiftGuardWindow

F1 = "Ctrl+Shift+Cmd+F1"
F2 = "Ctrl+Shift+Cmd+F2"
F3 = "Ctrl+Shift+Cmd+F3"


class FakeBackend:
    """
    Track native operations without registering anything.
    """

    def __init__(self) -> None:
        """
        Create an isolated backend.

        :return: None.
        :rtype: None
        """

        self.callbacks: dict[str, Callable[[], None]] = {}
        self.rejected: set[str] = set()
        self.removed: list[str] = []
        self.closed = False

    def register(
        self,
        shortcut: str,
        callback: Callable[[], None],
    ) -> object:
        """
        Register a simulated shortcut.

        :param shortcut: Canonical simulated key chord.
        :type shortcut: str
        :param callback: Captured model callback.
        :type callback: Callable[[], None]
        :return: Simulated registration identity.
        :rtype: object
        """

        if shortcut in self.rejected or shortcut in self.callbacks:
            raise HotkeyError("collision")
        self.callbacks[shortcut] = callback
        return shortcut

    def unregister(
        self,
        handle: object,
    ) -> None:
        """
        Drop a simulated shortcut.

        :param handle: Simulated registration identity.
        :type handle: object
        :return: None.
        :rtype: None
        """

        assert isinstance(handle, str)
        del self.callbacks[handle]
        self.removed.append(handle)

    def close(self) -> None:
        """
        Release simulated registrations.

        :return: None.
        :rtype: None
        """

        self.callbacks.clear()
        self.closed = True


class HotkeyTests(unittest.TestCase):
    """
    Exercise actions, rollback and preference validation.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Create a Qt event loop without opening windows.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def setUp(self) -> None:
        """
        Create a private writer and fake native service.

        :return: None.
        :rtype: None
        """

        self.writer = PreferenceWriter(None)
        self.backend = FakeBackend()
        self.defuse = Mock()
        self.pause = Mock()
        self.owner = GlobalHotkeys(
            self.writer, self.defuse, self.pause, backend=self.backend
        )
        self.addCleanup(self.owner.close)
        self.addCleanup(self.writer.close)

    def test_select_dispatch_replace_disable_and_close(self) -> None:
        """
        Only committed, live registrations can invoke actions.

        :return: None.
        :rtype: None
        """

        self.owner.start()
        self.assertTrue(self.owner.select("defuse", F1))
        old_callback = self.backend.callbacks[F1]
        old_callback()
        self.defuse.assert_called_once()
        self.assertTrue(self.owner.select("defuse", F2))
        old_callback()
        self.defuse.assert_called_once()
        self.backend.callbacks[F2]()
        self.assertEqual(self.defuse.call_count, 2)
        self.assertEqual(self.writer.preferences.hotkey_defuse, F2)
        self.assertEqual(self.backend.removed, [F1])
        self.assertTrue(self.owner.select("defuse", ""))
        self.assertNotIn(F2, self.backend.callbacks)
        self.owner.close()
        old_callback()
        self.assertEqual(self.defuse.call_count, 2)
        self.assertTrue(self.backend.closed)

    def test_duplicate_collision_and_invalid_shortcuts(self) -> None:
        """
        Reject conflicts and unsupported or reserved shortcuts.

        :return: None.
        :rtype: None
        """

        self.assertTrue(self.owner.select("defuse", F1))
        self.assertFalse(self.owner.select("pause", F1))
        self.assertEqual(self.owner.errors["pause"], "duplicate")
        self.backend.rejected.add(F2)
        self.assertFalse(self.owner.select("defuse", F2))
        self.assertEqual(self.writer.preferences.hotkey_defuse, F1)
        self.assertIn(F1, self.backend.callbacks)
        self.assertFalse(self.owner.select("pause", "Cmd+Space"))
        self.assertFalse(self.owner.select("pause", "Ctrl+Alt+Cmd+F5"))
        self.assertEqual(self.writer.preferences.hotkey_pause, "")

    def test_selecting_current_shortcut_does_not_reregister(self) -> None:
        """
        An already committed selection retains its native registration.

        :return: None.
        :rtype: None
        """

        self.assertTrue(self.owner.select("defuse", F1))
        callback = self.backend.callbacks[F1]
        with patch.object(
            self.backend, "register", wraps=self.backend.register
        ) as register:
            self.assertTrue(self.owner.select("defuse", F1))
            register.assert_not_called()
        self.assertIs(self.backend.callbacks[F1], callback)
        callback()
        self.defuse.assert_called_once()

    def test_startup_error_and_disable_failed_registration(self) -> None:
        """
        Expose a stored collision and permit clearing that choice.

        :return: None.
        :rtype: None
        """

        self.writer.edit(hotkey_defuse=F1, hotkey_pause=F1)
        self.owner.start()
        self.assertEqual(self.owner.errors["pause"], "duplicate")
        self.assertTrue(self.owner.select("pause", ""))
        self.assertEqual(self.writer.preferences.hotkey_pause, "")
        self.assertNotIn("pause", self.owner.errors)
        self.backend.callbacks[F1]()
        self.defuse.assert_called_once()
        self.pause.assert_not_called()

    def test_failure_does_not_activate_unverified_shortcut(self) -> None:
        """
        Failed commits retain the old shortcut.

        :return: None.
        :rtype: None
        """

        store = Mock()
        store.preferences = Preferences()
        store.failed = False

        def update(*, preferences: Preferences) -> None:
            """
            Record a verified preference update.

            :param preferences: Accepted simulated preferences.
            :type preferences: Preferences
            :return: None.
            :rtype: None
            """

            store.preferences = preferences

        store.update.side_effect = update
        writer = PreferenceWriter(cast(ConfigurationStore, store))
        owner = GlobalHotkeys(
            writer, self.defuse, self.pause, backend=self.backend
        )
        self.addCleanup(owner.close)
        self.addCleanup(writer.close)
        self.assertTrue(owner.select("defuse", F1))
        store.update.side_effect = OSError("private")
        with self.assertLogs("core.storage.preference_writer", "ERROR"):
            self.assertFalse(owner.select("defuse", F2))
        self.assertEqual(writer.preferences.hotkey_defuse, F1)
        self.assertIn(F1, self.backend.callbacks)
        self.assertNotIn(F2, self.backend.callbacks)
        self.backend.callbacks[F1]()
        self.defuse.assert_called_once()

    def test_candidate_remains_inactive_during_failed_rollback(self) -> None:
        """
        Failed commit and rollback leave only the old action live.

        :return: None.
        :rtype: None
        """

        self.assertTrue(self.owner.select("defuse", F1))

        def fail_flush() -> bool:
            """
            Exercise callbacks before rejecting the candidate.

            :return: Unsuccessful persistence.
            :rtype: bool
            """

            self.backend.callbacks[F2]()
            self.defuse.assert_not_called()
            self.backend.callbacks[F1]()
            self.defuse.assert_called_once()
            return False

        with (
            patch.object(self.writer, "flush", side_effect=fail_flush),
            patch.object(
                self.backend, "unregister", side_effect=HotkeyError("busy")
            ),
            self.assertLogs("presentation.app.hotkeys", "ERROR"),
        ):
            self.assertFalse(self.owner.select("defuse", F2))
        self.assertEqual(self.owner.errors["defuse"], "cleanup")
        self.backend.callbacks[F2]()
        self.defuse.assert_called_once()
        self.backend.callbacks[F1]()
        self.assertEqual(self.defuse.call_count, 2)

    def test_schema_round_trip_and_reject_other_chords(self) -> None:
        """
        Old settings default to disabled and reject unsafe chords.

        :return: None.
        :rtype: None
        """

        original = replace(Preferences(), hotkey_defuse=F2, hotkey_pause=F3)
        record = encode_preferences(original)
        self.assertEqual(
            decode_preferences({"Redesign": record}).hotkey_defuse, F2
        )
        del record["hotkey_defuse"]
        del record["hotkey_pause"]
        self.assertEqual(
            decode_preferences({"Redesign": record}).hotkey_defuse, ""
        )
        for value in ("Cmd+Space", "Ctrl+Shift+Cmd+F13", 3):
            record["hotkey_defuse"] = value
            with self.assertRaises((ValueError, TypeError)):
                decode_preferences({"Redesign": record})

    def test_carbon_bridge_with_fake_library(self) -> None:
        """
        Check Carbon dispatch without invoking native APIs.

        :return: None.
        :rtype: None
        """

        library = Mock()
        library.GetApplicationEventTarget.return_value = 42

        def install(*args: object) -> int:
            """
            Set a synthetic event handler reference.

            :param args: Mock Carbon installation arguments.
            :type args: tuple[object, ...]
            :return: Successful Carbon status.
            :rtype: int
            """

            ctypes.cast(args[5], ctypes.POINTER(ctypes.c_void_p))[0] = 77
            return 0

        def register(*args: object) -> int:
            """
            Set a synthetic registration reference.

            :param args: Mock Carbon registration arguments.
            :type args: tuple[object, ...]
            :return: Successful Carbon status.
            :rtype: int
            """

            ctypes.cast(args[5], ctypes.POINTER(ctypes.c_void_p))[0] = 88
            return 0

        def parameter(*args: object) -> int:
            """
            Return the identity of the registered hotkey.

            :param args: Mock Carbon event parameter arguments.
            :type args: tuple[object, ...]
            :return: Successful Carbon status.
            :rtype: int
            """

            identity = ctypes.cast(args[6], ctypes.POINTER(_HotkeyID))[0]
            identity.signature = 0x73576764
            identity.identifier = 1
            return 0

        library.InstallEventHandler.side_effect = install
        library.RegisterEventHotKey.side_effect = register
        library.GetEventParameter.side_effect = parameter
        library.UnregisterEventHotKey.return_value = 0
        library.RemoveEventHandler.return_value = 0
        with (
            patch("core.platform.hotkeys.sys.platform", "darwin"),
            patch("core.platform.hotkeys.ctypes.CDLL", return_value=library),
        ):
            backend = CarbonHotkeys()
            callback = Mock()
            handle = backend.register(F1, callback)
            args = library.RegisterEventHotKey.call_args.args
            self.assertEqual(args[0], 122)
            self.assertEqual(args[1], (1 << 8) | (1 << 9) | (1 << 12))
            self.assertEqual(args[4], 1)
            self.assertEqual(backend._dispatch(0, 7, 0), 0)
            callback.assert_called_once()
            backend.unregister(handle)
            self.assertEqual(backend._dispatch(0, 7, 0), -9874)
            handle = backend.register("Ctrl+Alt+Z@16", callback)
            args = library.RegisterEventHotKey.call_args.args
            self.assertEqual(args[0], 16)
            self.assertEqual(args[1], (1 << 12) | (1 << 11))
            backend.unregister(handle)
            backend.close()
            library.RemoveEventHandler.assert_called_once()

    def test_recorded_three_key_chords_and_physical_conflicts(self) -> None:
        """
        Persist reduced chords and compare physical rather than labels.

        :return: None.
        :rtype: None
        """

        chord = "Ctrl+Alt+D@2"
        self.assertEqual(shortcut_parts(chord), (2, (1 << 12) | (1 << 11)))
        self.assertTrue(self.owner.select("defuse", chord))
        record = encode_preferences(self.writer.preferences)
        self.assertEqual(
            decode_preferences({"Redesign": record}).hotkey_defuse, chord
        )
        self.assertFalse(self.owner.select("pause", "Ctrl+Alt+D"))
        self.assertFalse(self.owner.select("pause", "Ctrl+Alt+Z@2"))
        self.assertEqual(self.owner.errors["pause"], "duplicate")
        self.assertTrue(self.owner.select("defuse", "Ctrl+Alt+D"))
        self.assertEqual(len(self.backend.callbacks), 1)
        self.backend.callbacks[chord]()
        self.defuse.assert_called_once()
        for invalid in (
            "D@2",
            "Cmd+D@2",
            "Shift+Cmd+3@20",
            "Alt+Cmd+D@2",
            "Ctrl+Cmd+Q@12",
            "Ctrl+Alt+Cmd+F5@96",
            "Ctrl+Alt+D@255",
            "Ctrl+Alt+Z@120",
            "Alt+Shift+Cmd+Q@12",
            "Shift+Cmd+Q@0",
        ):
            with self.subTest(shortcut=invalid), self.assertRaises(ValueError):
                shortcut_parts(invalid)

    def test_keyboard_recording_validation_cancel_clear_and_focus_loss(
        self,
    ) -> None:
        """
        Capture actual key events and retain settings on cancellation.

        :return: None.
        :rtype: None
        """

        recorder = ShortcutRecorder()
        self.addCleanup(recorder.close)
        recorder.show()
        recorder.setFocus()
        self.app.processEvents()
        changed = QSignalSpy(recorder.shortcutChanged)
        errors = QSignalSpy(recorder.invalid)
        recorder.set_shortcut(F1)
        recorder.toggle_recording()
        QTest.keyClick(recorder, Qt.Key.Key_D)
        self.assertEqual(changed.count(), 0)
        self.assertTrue(recorder.recording)
        self.assertTrue(errors.at(errors.count() - 1)[0])
        QTest.keyClick(recorder, Qt.Key.Key_Escape)
        self.assertFalse(recorder.recording)
        self.assertEqual(recorder.shortcut_value, F1)
        recorder.toggle_recording()
        # Qt swaps Control and Meta to match Command on macOS.
        with patch("presentation.components.shortcut.sys.platform", "darwin"):
            event = QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_D,
                Qt.KeyboardModifier.MetaModifier
                | Qt.KeyboardModifier.AltModifier,
                0,
                2,
                0,
                "d",
            )
            QApplication.sendEvent(recorder, event)
        self.assertFalse(recorder.recording)
        self.assertEqual(changed.at(0), ["Ctrl+Alt+D@2"])
        recorder.set_shortcut("Ctrl+Alt+D@2")
        recorder.toggle_recording()
        recorder.clearFocus()
        self.app.processEvents()
        self.assertFalse(recorder.recording)
        self.assertEqual(changed.count(), 1)
        recorder.toggle_recording()
        QTest.keyClick(recorder, Qt.Key.Key_Backspace)
        self.assertEqual(changed.at(1), [""])

    def test_registered_shortcut_during_capture_never_runs_action(
        self,
    ) -> None:
        """
        Existing native bindings feed recording instead of defusing.

        :return: None.
        :rtype: None
        """

        self.assertTrue(self.owner.select("defuse", F1))
        recorded = Mock()
        self.owner.capture = recorded
        self.backend.callbacks[F1]()
        recorded.assert_called_once_with(F1)
        self.defuse.assert_not_called()
        self.owner.capture = None
        self.backend.callbacks[F1]()
        self.defuse.assert_called_once()

    def test_settings_and_hidden_window_use_session_backend(self) -> None:
        """
        Expose errors and invoke model paths with a hidden window.

        :return: None.
        :rtype: None
        """

        with (
            patch(
                "presentation.app.hotkeys.CarbonHotkeys",
                return_value=self.backend,
            ),
            patch(
                "core.platform.authentication.AuthenticationService.available",
                return_value=False,
            ),
            patch(
                "core.platform.authentication."
                "AuthenticationService.touch_id_available",
                return_value=False,
            ),
            patch(
                "presentation.controllers.autostart.AutostartService.enabled",
                return_value=False,
            ),
            patch("core.protection.model.ProtectionModel.defuse") as defuse,
            patch(
                "core.protection.model.ProtectionModel.request_hotkey_toggle"
            ) as pause,
        ):
            window = SwiftGuardWindow(monitoring=False)
            try:
                window.hide()
                self.assertTrue(window.hotkey_defuse_remove.isHidden())
                self.assertTrue(window.hotkey_pause_remove.isHidden())
                window.hotkey_defuse.toggle_recording()
                window.hotkey_defuse.accept_shortcut(F1)
                self.assertFalse(window.hotkey_defuse_remove.isHidden())
                self.assertTrue(window.hotkey_pause_remove.isHidden())
                window.hotkey_pause.toggle_recording()
                window.hotkey_pause.accept_shortcut(F1)
                self.assertEqual(window.hotkey_pause.shortcut_value, "")
                self.assertTrue(window.hotkey_pause_status.text())
                self.assertEqual(
                    window.hotkey_pause.property("i18n_accessibleName"),
                    "Pause / resume protection",
                )
                with patch(
                    "presentation.i18n.translate", return_value="Translated"
                ):
                    window.retranslate_ui()
                    self.assertEqual(
                        window.hotkey_pause_status.text(), "Translated"
                    )
                    self.assertEqual(
                        window.hotkey_pause.accessibleName(), "Translated"
                    )
                window.retranslate_ui()
                window.hotkey_pause.toggle_recording()
                window.hotkey_pause.accept_shortcut(F2)
                self.backend.rejected.add(F3)
                window.hotkey_pause.toggle_recording()
                window.hotkey_pause.accept_shortcut(F3)
                self.assertEqual(window.hotkey_pause.shortcut_value, F2)
                self.assertIn(
                    "registered",
                    window.hotkey_pause_status.property("i18n_text"),
                )
                window.hotkey_pause.toggle_recording()
                self.backend.callbacks[F1]()
                self.assertFalse(window.hotkey_pause.recording)
                self.assertIsNone(window.session.hotkeys.capture)
                defuse.assert_not_called()
                self.assertEqual(window.hotkey_pause.shortcut_value, F2)
                self.backend.callbacks[F1]()
                self.backend.callbacks[F2]()
                defuse.assert_called_once()
                pause.assert_called_once()
                old_callback = self.backend.callbacks[F1]
                window.hotkey_defuse.toggle_recording()
                QTest.mouseClick(
                    window.hotkey_defuse_remove, Qt.MouseButton.LeftButton
                )
                self.assertFalse(window.hotkey_defuse.recording)
                self.assertIsNone(window.session.hotkeys.capture)
                self.assertEqual(window.hotkey_defuse.shortcut_value, "")
                self.assertEqual(
                    window.session.preferences.preferences.hotkey_defuse, ""
                )
                self.assertTrue(window.hotkey_defuse_remove.isHidden())
                self.assertFalse(window.hotkey_pause_remove.isHidden())
                self.assertNotIn(F1, self.backend.callbacks)
                old_callback()
                defuse.assert_called_once()
                QTest.keyClick(window.hotkey_pause_remove, Qt.Key.Key_Space)
                self.assertEqual(window.hotkey_pause.shortcut_value, "")
                self.assertTrue(window.hotkey_pause_remove.isHidden())
                self.assertNotIn(F2, self.backend.callbacks)
            finally:
                window.shutdown_resources()
                window.model.history_writer.worker_thread.join(2)
                self.assertFalse(
                    window.model.history_writer.worker_thread.is_alive()
                )
                window.deleteLater()


if __name__ == "__main__":
    unittest.main()
