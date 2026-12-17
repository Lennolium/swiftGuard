#!/usr/bin/env python3

"""
platform/audio.py: Best-effort countdown tones independent of alarm
state.

Never wait for playback or let audio results drive the countdown model.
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
from typing import Protocol

from PySide6.QtCore import QElapsedTimer, QObject, QProcess, Qt, QTimer

LOGGER = logging.getLogger(__name__)
_RETIRING: set[QProcess] = set()


class CountdownPlayer(Protocol):
    """
    Describe the nonblocking countdown playback interface.
    """

    def begin(
        self,
        volume: int | None,
    ) -> None:
        """
        Prepare playback with an optional output volume.

        :return: None.
        :rtype: None
        """

    def play(self) -> None:
        """
        Start a tone without waiting for it.

        :return: None.
        :rtype: None
        """

    def stop(self) -> None:
        """
        Stop playback without waiting for it.

        :return: None.
        :rtype: None
        """


def _retire(process: QProcess) -> None:
    """
    Keep a killed child alive beyond owner deletion until it exits.

    :param process: Owned playback process being orphaned.
    :type process: QProcess
    :return: None.
    :rtype: None
    """

    if process.state() == QProcess.ProcessState.NotRunning:
        return
    process.setParent(None)
    _RETIRING.add(process)

    def release(*_: object) -> None:
        """
        Delete only after the backend has actually stopped.

        :param _: Ignored process completion or error arguments.
        :type _: object
        :return: None.
        :rtype: None
        """

        if process.state() == QProcess.ProcessState.NotRunning:
            _RETIRING.discard(process)
            process.deleteLater()

    process.finished.connect(release)
    process.errorOccurred.connect(release)
    process.kill()


def escalating_intervals(total: int) -> tuple[int, ...]:
    """
    Halve remaining gaps, reserving the last five seconds for ticks.

    :param total: Countdown duration from zero through 120 seconds.
    :type total: int
    :return: Positive gaps summing exactly to the duration.
    :rtype: tuple[int, ...]
    :raises TypeError: If duration is not an integer.
    :raises ValueError: If duration is outside the supported range.
    """

    if type(total) is not int:
        raise TypeError("Countdown duration must be an integer")
    if not 0 <= total <= 120:
        raise ValueError("Countdown duration must be within 0..120")
    remaining = total
    gaps = []
    while remaining:
        gap = min(remaining // 2, remaining - 5) if remaining > 5 else 1
        gaps.append(gap)
        remaining -= gap
    return tuple(gaps)


class SoundPlayer(QObject):
    """
    Own one asynchronous, bounded macOS sound process without signals.
    """

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Prepare a silent backend without starting a process.

        :param parent: Lifecycle owner, normally the UI controller.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self._disabled = False
        self._failure: str | None = None
        self._stopping = False
        self.process = QProcess(self)
        self.process.setProgram("/usr/bin/afplay")
        self.process.setArguments(
            ["-t", "0.7", "-q", "0", "/System/Library/Sounds/Submarine.aiff"]
        )
        self.process.setStandardOutputFile(QProcess.nullDevice())
        self.process.setStandardErrorFile(QProcess.nullDevice())
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setTimerType(Qt.TimerType.PreciseTimer)
        self.deadline.setInterval(1500)
        self.deadline.timeout.connect(self._timed_out)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        process = self.process
        self.destroyed.connect(lambda: _retire(process))

    @property
    def ready(self) -> bool:
        """
        Report backend availability without providing an alarm signal.

        :return: Whether a new tone can currently be started.
        :rtype: bool
        """

        return (
            sys.platform == "darwin"
            and not self._disabled
            and self.process.state() == QProcess.ProcessState.NotRunning
        )

    @property
    def error(self) -> str | None:
        """
        Expose only the first sanitized audio failure category.

        :return: Internal category, or None before any failure.
        :rtype: str or None
        """

        return self._failure

    def play(self) -> None:
        """
        Start one tone, dropping requests while another is outstanding.

        :return: None.
        :rtype: None
        """

        if self._disabled:
            return
        if sys.platform != "darwin":
            self._fail("unavailable on this platform")
            return
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        self._stopping = False
        self.deadline.start()
        self.process.start()

    def begin(
        self,
        volume: int | None,
    ) -> None:
        """
        Retain system volume for the process-based alert.

        :return: None.
        :rtype: None
        """

    def stop(self) -> None:
        """
        Cancel the deadline and request termination without waiting.

        Keep the process owned and alive until it reports completion.

        :return: None.
        :rtype: None
        """

        self._stopping = True
        self.deadline.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()

    def _fail(
        self,
        reason: str,
    ) -> None:
        """
        Log one internal failure category and disable further playback.

        :param reason: Trusted category, never backend output.
        :type reason: str
        :return: None.
        :rtype: None
        """

        if not self._disabled:
            self._disabled = True
            self._failure = reason
            LOGGER.warning(f"Countdown audio {reason}")

    def _timed_out(self) -> None:
        """
        Kill a stalled backend after the absolute playback budget.

        :return: None.
        :rtype: None
        """

        self._fail("timed out")
        self.stop()

    def _error(
        self,
        _error: QProcess.ProcessError,
    ) -> None:
        """
        Discard backend diagnostics and contain playback failures.

        :param _error: Untrusted process failure category.
        :type _error: QProcess.ProcessError
        :return: None.
        :rtype: None
        """

        if not self._stopping:
            self._fail("failed")
        self.stop()

    def _finished(
        self,
        exit_code: int,
        exit_status: QProcess.ExitStatus,
    ) -> None:
        """
        Release the deadline without publishing any alarm results.

        :param exit_code: Backend exit code.
        :type exit_code: int
        :param exit_status: Normal or crashed backend exit.
        :type exit_status: QProcess.ExitStatus
        :return: None.
        :rtype: None
        """

        self.deadline.stop()
        if not self._stopping and (
            exit_code != 0 or exit_status != QProcess.ExitStatus.NormalExit
        ):
            self._fail("failed")


class CountdownSound(QObject):
    """
    Schedule best-effort tones against an independent monotonic clock.
    """

    def __init__(
        self,
        player: CountdownPlayer,
        parent: QObject | None = None,
    ) -> None:
        """
        Prepare an owned timer without changing the player's owner.

        :param player: Playback backend, with no result dependency.
        :type player: SoundPlayer
        :param parent: Lifecycle owner, normally the UI controller.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.player = player
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self._deadlines: tuple[int, ...] = ()
        self._index = 0
        self.destroyed.connect(player.stop)

    def start(
        self,
        total: int,
        volume: int | None = None,
    ) -> None:
        """
        Play immediately, then schedule absolute cumulative deadlines.

        :param total: Countdown duration from zero through 120 seconds.
        :type total: int
        :return: None.
        :rtype: None
        :raises TypeError: If duration is not an integer.
        :raises ValueError: If duration is outside the supported range.
        """

        intervals = escalating_intervals(total)
        self.stop()
        if not intervals:
            return
        self._call_player(lambda: self.player.begin(volume))
        elapsed = 0
        deadlines = []
        for interval in intervals:
            elapsed += interval * 1000
            deadlines.append(elapsed)
        self._deadlines = tuple(deadlines)
        self.clock.start()
        self._call_player(self.player.play)
        self._schedule()

    def stop(self) -> None:
        """
        Cancel all future tones and stop playback without model access.

        :return: None.
        :rtype: None
        """

        self.timer.stop()
        self._deadlines = ()
        self._index = 0
        self.clock.invalidate()
        self._call_player(self.player.stop)

    @staticmethod
    def _call_player(operation: Callable[[], None]) -> None:
        """
        Contain audio failures without interrupting protection.

        :return: None.
        :rtype: None
        """

        try:
            operation()
        except Exception:
            LOGGER.exception("Countdown audio operation failed")

    def _schedule(self) -> None:
        """
        Arm the next absolute deadline rather than a relative gap.

        :return: None.
        :rtype: None
        """

        remaining = self._deadlines[self._index] - self.clock.elapsed()
        self.timer.start(max(1, remaining))

    def _tick(self) -> None:
        """
        Coalesce overdue beats, dropping all tones at or after expiry.

        :return: None.
        :rtype: None
        """

        if not self._deadlines:
            return
        now = self.clock.elapsed()
        if now >= self._deadlines[-1]:
            self.stop()
            return
        due = False
        while self._deadlines[self._index] <= now:
            self._index += 1
            due = True
        if due:
            self._call_player(self.player.play)
        self._schedule()
