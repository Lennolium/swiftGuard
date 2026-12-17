#!/usr/bin/env python3

"""
platform/test_audio.py: Verify bounded, model-independent countdown
tones.

Use fake processes and a manual monotonic clock, never real playback.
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
import ast
import inspect
import unittest
from typing import ClassVar, cast
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QProcess
from PySide6.QtWidgets import QApplication

from core.platform import audio
from core.platform.audio import (
    CountdownSound,
    SoundPlayer,
    escalating_intervals,
)


class FakeProcess(QProcess):
    """
    Emulate process states with real Qt ownership and signals.
    """

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Record commands without launching any child.

        :param parent: Qt lifecycle owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.current_state = QProcess.ProcessState.NotRunning
        self.starts = 0
        self.kills = 0
        self.deletions = 0

    def state(self) -> QProcess.ProcessState:
        """
        Return the manually controlled backend state.

        :return: Fake backend state.
        :rtype: QProcess.ProcessState
        """

        return self.current_state

    def start(
        self,
        *_args: object,
        **_kwargs: object,
    ) -> None:
        """
        Simulate an asynchronous launch that has not finished starting.

        :param _args: Ignored positional process launch arguments.
        :type _args: object
        :param _kwargs: Ignored keyword process launch arguments.
        :type _kwargs: object
        :return: None.
        :rtype: None
        """

        self.starts += 1
        self.current_state = QProcess.ProcessState.Starting

    def kill(self) -> None:
        """
        Record termination without synchronously changing state.

        :return: None.
        :rtype: None
        """

        self.kills += 1

    def deleteLater(self) -> None:
        """
        Record deferred deletion and preserve Qt lifecycle behavior.

        :return: None.
        :rtype: None
        """

        self.deletions += 1
        super().deleteLater()

    def complete(
        self,
        code: int = 0,
        status: QProcess.ExitStatus = QProcess.ExitStatus.NormalExit,
    ) -> None:
        """
        Deliver completion only when explicitly requested by a test.

        :param code: Fake backend exit code.
        :type code: int
        :param status: Fake backend exit status.
        :type status: QProcess.ExitStatus
        :return: None.
        :rtype: None
        """

        self.current_state = QProcess.ProcessState.NotRunning
        self.finished.emit(code, status)


class FakeClock:
    """
    Supply elapsed milliseconds without sleeping or advancing real time.
    """

    def __init__(self) -> None:
        """
        Prepare an invalid clock at zero.

        :return: None.
        :rtype: None
        """

        self.now = 0
        self.valid = False

    def start(self) -> None:
        """
        Reset elapsed milliseconds for a new countdown.

        :return: None.
        :rtype: None
        """

        self.now = 0
        self.valid = True

    def invalidate(self) -> None:
        """
        Mark a stopped countdown's clock invalid.

        :return: None.
        :rtype: None
        """

        self.valid = False

    def elapsed(self) -> int:
        """
        Return explicitly assigned milliseconds.

        :return: Fake monotonic elapsed milliseconds.
        :rtype: int
        """

        return self.now


class AudioTests(unittest.TestCase):
    """
    Exercise sound playback without hardware, waits or model callbacks.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse the Qt application without opening a window.

        :return: None.
        :rtype: None
        """

        cls.app = cast(
            QApplication, QApplication.instance() or QApplication([])
        )

    def setUp(self) -> None:
        """
        Replace every process and clock before constructing the player.

        :return: None.
        :rtype: None
        """

        self.owner = QObject()
        self.process_patch = patch("core.platform.audio.QProcess", FakeProcess)
        self.platform_patch = patch(
            "core.platform.audio.sys.platform", "darwin"
        )
        self.clock_patch = patch(
            "core.platform.audio.QElapsedTimer", FakeClock
        )
        self.process_patch.start()
        self.platform_patch.start()
        self.clock_patch.start()
        self.addCleanup(self.process_patch.stop)
        self.addCleanup(self.platform_patch.stop)
        self.addCleanup(self.clock_patch.stop)
        self.player = SoundPlayer(self.owner)
        self.process = cast(FakeProcess, self.player.process)

    def tearDown(self) -> None:
        """
        Finish fake children before releasing their Qt owners.

        :return: None.
        :rtype: None
        """

        self.player.stop()
        self.process.complete()
        for process in tuple(audio._RETIRING):
            cast(FakeProcess, process).complete()
        self.owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def clock(
        self,
        sound: CountdownSound,
    ) -> FakeClock:
        """
        Return the fake clock installed by the test fixture.

        :param sound: Scheduler using the patched clock.
        :type sound: CountdownSound
        :return: Its manually controlled clock.
        :rtype: FakeClock
        """

        clock = sound.clock
        assert isinstance(clock, FakeClock)
        return clock

    def test_intervals_are_bounded_exact_and_escalating(self) -> None:
        """
        Cover every supported duration and key legacy timing examples.

        :return: None.
        :rtype: None
        """

        examples = {
            0: (),
            1: (1,),
            5: (1, 1, 1, 1, 1),
            30: (15, 7, 3, 1, 1, 1, 1, 1),
            120: (60, 30, 15, 7, 3, 1, 1, 1, 1, 1),
        }
        for total, expected in examples.items():
            with self.subTest(total=total):
                self.assertEqual(escalating_intervals(total), expected)
        for total in range(121):
            gaps = escalating_intervals(total)
            self.assertEqual(sum(gaps), total)
            self.assertTrue(all(gap > 0 for gap in gaps))
            self.assertEqual(gaps, tuple(sorted(gaps, reverse=True)))
            self.assertLessEqual(len(gaps), 10)
            if total >= 5:
                self.assertEqual(gaps[-5:], (1,) * 5)

    def test_invalid_durations_are_rejected(self) -> None:
        """
        Reject unbounded or fractional countdown durations.

        :return: None.
        :rtype: None
        """

        for total in (-1, 121, 1000000):
            with self.subTest(total=total), self.assertRaises(ValueError):
                escalating_intervals(total)
        for candidate in (True, 1.5, "30", None):
            with self.subTest(total=candidate), self.assertRaises(TypeError):
                escalating_intervals(cast(int, candidate))

    def test_player_uses_one_owned_nonblocking_process(self) -> None:
        """
        Drop overlapping Starting and Running requests, then reuse it.

        :return: None.
        :rtype: None
        """

        self.assertIs(self.process.parent(), self.player)
        self.assertEqual(len(self.player.findChildren(QProcess)), 1)
        self.assertEqual(self.process.program(), "/usr/bin/afplay")
        self.assertEqual(
            self.process.arguments(),
            ["-t", "0.7", "-q", "0", "/System/Library/Sounds/Submarine.aiff"],
        )
        self.assertTrue(self.player.ready)
        self.assertIsNone(self.player.error)
        self.player.play()
        self.assertFalse(self.player.ready)
        self.assertTrue(self.player.deadline.isActive())
        self.assertEqual(self.player.deadline.interval(), 1500)
        self.player.play()
        self.process.current_state = QProcess.ProcessState.Running
        self.player.play()
        self.assertEqual(self.process.starts, 1)
        self.process.complete()
        self.assertTrue(self.player.ready)
        self.assertFalse(self.player.deadline.isActive())
        self.player.play()
        self.assertEqual(self.process.starts, 2)
        self.assertEqual(len(self.player.findChildren(QProcess)), 1)

    def test_unavailable_platform_logs_once_without_starting(self) -> None:
        """
        Make unsupported platforms explicitly silent without spawning.

        :return: None.
        :rtype: None
        """

        with (
            patch("core.platform.audio.sys.platform", "linux"),
            self.assertLogs("core.platform.audio", level="WARNING") as logs,
        ):
            self.player.play()
            self.player.play()
        self.assertEqual(self.process.starts, 0)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("unavailable", logs.output[0])
        self.assertFalse(self.player.ready)
        self.assertEqual(self.player.error, "unavailable on this platform")
        self.assertFalse(self.player.deadline.isActive())

    def test_timeout_disables_playback_and_retains_running_child(self) -> None:
        """
        Kill once asynchronously and sanitize subsequent crash results.

        :return: None.
        :rtype: None
        """

        self.player.play()
        with self.assertLogs("core.platform.audio", level="WARNING") as logs:
            self.player.deadline.timeout.emit()
            self.process.errorOccurred.emit(QProcess.ProcessError.Crashed)
            self.process.complete(9, QProcess.ExitStatus.CrashExit)
            self.player.play()
        self.assertEqual(len(logs.output), 1)
        self.assertIn("timed out", logs.output[0])
        self.assertFalse(self.player.ready)
        self.assertEqual(self.player.error, "timed out")
        self.assertGreaterEqual(self.process.kills, 1)
        self.assertEqual(self.process.starts, 1)
        self.assertEqual(self.process.deletions, 0)
        self.assertIs(self.process.parent(), self.player)
        self.assertFalse(self.player.deadline.isActive())

    def test_errors_are_sanitized_once_and_disable_playback(self) -> None:
        """
        Never log backend text or expose a playback result signal.

        :return: None.
        :rtype: None
        """

        self.player.play()
        self.process.setErrorString("secret\nforged diagnostic")
        with self.assertLogs("core.platform.audio", level="WARNING") as logs:
            self.process.errorOccurred.emit(
                QProcess.ProcessError.FailedToStart
            )
            self.process.errorOccurred.emit(QProcess.ProcessError.Crashed)
            self.process.complete(1, QProcess.ExitStatus.CrashExit)
            self.player.play()
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn("secret", logs.output[0])
        self.assertNotIn("forged", logs.output[0])
        self.assertEqual(self.player.error, "failed")
        self.assertEqual(self.process.starts, 1)
        meta = self.player.metaObject()
        own_signals = [
            meta.method(index)
            for index in range(meta.methodOffset(), meta.methodCount())
            if meta.method(index).methodType()
            == meta.method(index).MethodType.Signal
        ]
        self.assertEqual(own_signals, [])

    def test_nonzero_exit_is_a_single_failure(self) -> None:
        """
        Treat an unsuccessful normal exit as best-effort audio failure.

        :return: None.
        :rtype: None
        """

        self.player.play()
        with self.assertLogs("core.platform.audio", level="WARNING") as logs:
            self.process.complete(1)
            self.player.play()
        self.assertEqual(len(logs.output), 1)
        self.assertEqual(self.process.starts, 1)

    def test_stop_keeps_process_alive_and_can_restart_after_exit(self) -> None:
        """
        Ignore expected kill errors without deleting a running child.

        :return: None.
        :rtype: None
        """

        self.player.play()
        self.player.stop()
        self.assertEqual(self.process.kills, 1)
        self.assertEqual(self.process.deletions, 0)
        self.assertFalse(self.player.deadline.isActive())
        with self.assertNoLogs("core.platform.audio", level="WARNING"):
            self.process.errorOccurred.emit(QProcess.ProcessError.Crashed)
            self.player.play()
            self.assertEqual(self.process.starts, 1)
            self.process.complete(9, QProcess.ExitStatus.CrashExit)
        self.player.play()
        self.assertEqual(self.process.starts, 2)

    def test_owner_deletion_retires_only_until_process_finishes(self) -> None:
        """
        Detach a running child before Qt destroys its parent hierarchy.

        :return: None.
        :rtype: None
        """

        owner = QObject()
        player = SoundPlayer(owner)
        process = cast(FakeProcess, player.process)
        player.play()
        player.stop()
        owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertIsNone(process.parent())
        self.assertIn(process, audio._RETIRING)
        self.assertEqual(process.kills, 2)
        self.assertEqual(process.deletions, 0)
        process.complete(9, QProcess.ExitStatus.CrashExit)
        self.assertNotIn(process, audio._RETIRING)
        self.assertEqual(process.deletions, 1)

    def test_retired_failed_launch_is_released_without_finished(self) -> None:
        """
        Handle an orphaned Starting child that never emits finished.

        :return: None.
        :rtype: None
        """

        owner = QObject()
        player = SoundPlayer(owner)
        process = cast(FakeProcess, player.process)
        player.play()
        owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        process.current_state = QProcess.ProcessState.NotRunning
        process.errorOccurred.emit(QProcess.ProcessError.FailedToStart)
        self.assertNotIn(process, audio._RETIRING)
        self.assertEqual(process.deletions, 1)

    def test_late_timeout_kill_survives_owner_until_finished(self) -> None:
        """
        Retain a stalled killed child across late signals and deletion.

        :return: None.
        :rtype: None
        """

        owner = QObject()
        player = SoundPlayer(owner)
        process = cast(FakeProcess, player.process)
        player.play()
        process.current_state = QProcess.ProcessState.Running
        with self.assertLogs("core.platform.audio", level="WARNING") as logs:
            player.deadline.timeout.emit()
            player.deadline.timeout.emit()
        self.assertEqual(len(logs.output), 1)
        self.assertEqual(player.error, "timed out")
        self.assertFalse(player.deadline.isActive())
        self.assertEqual(process.deletions, 0)
        owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertIsNone(process.parent())
        self.assertIn(process, audio._RETIRING)
        process.errorOccurred.emit(QProcess.ProcessError.Crashed)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertIn(process, audio._RETIRING)
        self.assertEqual(process.deletions, 0)
        self.assertEqual(process.starts, 1)
        self.assertGreaterEqual(process.kills, 2)
        process.complete(9, QProcess.ExitStatus.CrashExit)
        self.assertNotIn(process, audio._RETIRING)
        self.assertEqual(process.deletions, 1)

    def test_shared_owner_can_destroy_player_before_scheduler(self) -> None:
        """
        Support UI ownership order without calling a deleted backend.

        :return: None.
        :rtype: None
        """

        owner = QObject()
        player = SoundPlayer(owner)
        sound = CountdownSound(player, owner)
        process = cast(FakeProcess, player.process)
        sound.start(30)
        sound.stop()
        owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertIn(process, audio._RETIRING)
        self.assertIsNone(process.parent())
        self.assertEqual(process.deletions, 0)
        process.complete(9, QProcess.ExitStatus.CrashExit)
        self.assertNotIn(process, audio._RETIRING)
        self.assertEqual(process.deletions, 1)

    def test_schedule_starts_immediately_without_expiry_tone(self) -> None:
        """
        Verify complete schedules using a fake elapsed clock.

        :return: None.
        :rtype: None
        """

        for total in (0, 1, 5, 30, 120):
            with self.subTest(total=total):
                player = Mock(spec=SoundPlayer)
                sound = CountdownSound(player, self.owner)
                sound.start(total)
                self.assertEqual(player.play.call_count, int(total > 0))
                elapsed = 0
                intervals = escalating_intervals(total)
                for interval in intervals:
                    self.assertEqual(sound.timer.interval(), interval * 1000)
                    elapsed += interval * 1000
                    self.clock(sound).now = elapsed
                    sound.timer.timeout.emit()
                self.assertEqual(player.play.call_count, len(intervals))
                self.assertFalse(sound.timer.isActive())
                self.assertFalse(self.clock(sound).valid)

    def test_delayed_ui_coalesces_beats_without_timer_drift(self) -> None:
        """
        Never replay a backlog or accumulate callback timing drift.

        :return: None.
        :rtype: None
        """

        player = Mock(spec=SoundPlayer)
        sound = CountdownSound(player, self.owner)
        sound.start(30)
        self.clock(sound).now = 26300
        sound.timer.timeout.emit()
        self.assertEqual(player.play.call_count, 2)
        self.assertEqual(sound.timer.interval(), 700)
        self.clock(sound).now = 27020
        sound.timer.timeout.emit()
        self.assertEqual(player.play.call_count, 3)
        self.assertEqual(sound.timer.interval(), 980)
        self.clock(sound).now = 100000
        sound.timer.timeout.emit()
        self.assertEqual(player.play.call_count, 3)
        self.assertFalse(sound.timer.isActive())
        sound.timer.timeout.emit()
        self.assertEqual(player.play.call_count, 3)

    def test_early_callback_does_not_play_a_tone(self) -> None:
        """
        Rearm against elapsed time when a timer fires prematurely.

        :return: None.
        :rtype: None
        """

        player = Mock(spec=SoundPlayer)
        sound = CountdownSound(player, self.owner)
        sound.start(30)
        self.clock(sound).now = 14900
        sound.timer.timeout.emit()
        self.assertEqual(player.play.call_count, 1)
        self.assertEqual(sound.timer.interval(), 100)

    def test_stalled_backend_drops_beats_without_schedule_changes(
        self,
    ) -> None:
        """
        Continue the audio clock independently of backend completion.

        :return: None.
        :rtype: None
        """

        sound = CountdownSound(self.player, self.owner)
        sound.start(5)
        for now in (1000, 2000, 3000):
            self.clock(sound).now = now
            sound.timer.timeout.emit()
        self.assertEqual(self.process.starts, 1)
        self.assertEqual(sound.timer.interval(), 1000)
        self.process.complete()
        self.clock(sound).now = 4000
        sound.timer.timeout.emit()
        self.assertEqual(self.process.starts, 2)
        self.clock(sound).now = 5000
        sound.timer.timeout.emit()
        self.assertEqual(self.process.starts, 2)
        self.assertFalse(sound.timer.isActive())

    def test_backend_failure_does_not_cancel_audio_schedule(self) -> None:
        """
        Contain playback errors without an alarm or countdown callback.

        :return: None.
        :rtype: None
        """

        sound = CountdownSound(self.player, self.owner)
        sound.start(5)
        with self.assertLogs("core.platform.audio", level="WARNING"):
            self.player.deadline.timeout.emit()
        self.clock(sound).now = 1000
        sound.timer.timeout.emit()
        self.assertTrue(sound.timer.isActive())
        self.assertEqual(sound.timer.interval(), 1000)
        self.assertEqual(self.process.starts, 1)
        self.assertEqual(self.clock(sound).now, 1000)

    def test_player_exceptions_do_not_interrupt_countdown(self) -> None:
        """
        Contain unexpected backend exceptions while retaining the clock.

        :return: None.
        :rtype: None
        """

        player = Mock(spec=SoundPlayer)
        player.begin.side_effect = RuntimeError("unavailable")
        player.play.side_effect = RuntimeError("unavailable")
        player.stop.side_effect = RuntimeError("unavailable")
        sound = CountdownSound(player, self.owner)
        with self.assertLogs("core.platform.audio", level="ERROR"):
            sound.start(5, 75)
            self.clock(sound).now = 1000
            sound.timer.timeout.emit()
            sound.stop()
        self.assertFalse(sound.timer.isActive())
        self.assertEqual(player.play.call_count, 2)
        player.stop.side_effect = None

    def test_stop_zero_restart_and_owner_cleanup_cancel_tones(self) -> None:
        """
        Ignore stale callbacks after stopping or deleting a scheduler.

        :return: None.
        :rtype: None
        """

        player = Mock(spec=SoundPlayer)
        sound = CountdownSound(player, self.owner)
        sound.start(30)
        sound.stop()
        sound.timer.timeout.emit()
        self.assertEqual(player.play.call_count, 1)
        sound.start(5)
        self.assertEqual(sound.timer.interval(), 1000)
        sound.start(0)
        sound.timer.timeout.emit()
        self.assertEqual(player.play.call_count, 2)
        self.assertFalse(sound.timer.isActive())
        player.stop.reset_mock()
        sound.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        player.stop.assert_called_once_with()

    def test_audio_module_has_no_blocking_calls_or_model_imports(self) -> None:
        """
        Guard against waits, volume helpers and alarm-state coupling.

        :return: None.
        :rtype: None
        """

        tree = ast.parse(inspect.getsource(audio))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = (
                    node.func.attr
                    if isinstance(node.func, ast.Attribute)
                    else getattr(node.func, "id", "")
                )
                self.assertFalse(name.startswith("waitFor"))
                self.assertNotIn(name, ("sleep", "run", "execute", "system"))
            if isinstance(node, ast.ImportFrom):
                self.assertNotIn(
                    node.module,
                    ("core.protection.model", "core.storage.settings"),
                )


if __name__ == "__main__":
    unittest.main()
