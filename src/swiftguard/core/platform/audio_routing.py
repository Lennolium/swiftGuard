#!/usr/bin/env python3

"""
platform/audio_routing.py: Asynchronous countdown audio routing.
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
import atexit
import logging
import os
import queue
import sys
import threading

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtMultimedia import (
    QAudioDevice,
    QAudioOutput,
    QMediaDevices,
    QMediaPlayer,
)

from core.platform.audio_volume import VolumeOverride
from core.platform.core_audio import CoreAudio

if sys.platform == "darwin":
    # FFmpeg teardown can invert the Qt QObject mutex and Python GIL.
    os.environ["QT_MEDIA_BACKEND"] = "darwin"

LOGGER = logging.getLogger(__name__)
_SOUND = "/System/Library/Sounds/Submarine.aiff"


class AudioWorker(QObject):
    """
    Serialize device operations away from the protection thread.
    """

    ready = Signal(int, str)

    def __init__(self) -> None:
        """
        Start the serial device worker.

        :return: None.
        :rtype: None
        """

        super().__init__()
        self._queue: queue.Queue[
            tuple[int, int | None, tuple[str, ...], str] | None
        ] = queue.Queue()
        self._lock = threading.Lock()
        self._generation = 0
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        atexit.register(self._finish_at_exit)

    def start(
        self,
        volume: int | None,
        available: tuple[str, ...],
        default: str,
    ) -> int:
        """
        Queue setup for a new countdown and return its generation.

        :return: The new request generation.
        :rtype: int
        """

        with self._lock:
            self._generation += 1
            generation = self._generation
        self._queue.put((generation, volume, available, default))
        return generation

    def stop(self) -> None:
        """
        Cancel pending setup and queue restoration.

        :return: None.
        :rtype: None
        """

        with self._lock:
            self._generation += 1
        self._queue.put((0, None, (), ""))

    def close(self) -> None:
        """
        Queue restoration and terminate the worker.

        :return: None.
        :rtype: None
        """

        self.stop()
        self._queue.put(None)

    def _finish_at_exit(self) -> None:
        """
        Allow bounded restoration time during process exit.

        :return: None.
        :rtype: None
        """

        self.close()
        self._thread.join(timeout=1)
        if self._thread.is_alive():
            LOGGER.warning("Countdown audio cleanup did not finish")

    def _current(
        self,
        generation: int,
    ) -> bool:
        """
        Check whether a request remains active.

        :return: Whether the generation is current.
        :rtype: bool
        """

        with self._lock:
            return generation == self._generation

    def _run(self) -> None:
        """
        Serialize output setup and rollback without blocking the GUI.

        :return: None.
        :rtype: None
        """

        override: VolumeOverride | None = None
        while True:
            request = self._queue.get()
            if override is not None:
                override.restore()
                override = None
            if request is None:
                atexit.unregister(self._finish_at_exit)
                return
            generation, volume, available, default = request
            if not generation or not self._current(generation):
                continue
            uid, override = self._prepare(
                generation, volume, available, default
            )
            if self._current(generation):
                self.ready.emit(generation, uid)
            elif override is not None:
                override.restore()
                override = None

    def _prepare(
        self,
        generation: int,
        volume: int | None,
        available: tuple[str, ...],
        default: str,
    ) -> tuple[str, VolumeOverride | None]:
        """
        Select an output and attempt the optional volume transaction.

        :return: Selected UID and an active override, if successful.
        :rtype: tuple[str, VolumeOverride | None]
        """

        uid = default
        override: VolumeOverride | None = None
        try:
            core = CoreAudio()
            candidates, _ = core.outputs()
            uid = next(
                (name for _, name in candidates if name in available),
                default,
            )
            device = core.device_for_uid(uid)
            if volume is not None and self._current(generation):
                override = VolumeOverride(core.controls(device))
                override.apply(volume)
        except Exception:
            LOGGER.warning(
                "Countdown audio device setup failed", exc_info=True
            )
            if override is not None:
                override.restore()
            override = None
        return uid, override


class RoutedSoundPlayer(QObject):
    """
    Play on the chosen output without changing the default device.
    """

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Prepare lazy playback and its bounded tone timer.

        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self._worker: AudioWorker | None = None
        self._generation = 0
        self._active = False
        self._pending = False
        self._devices: dict[str, QAudioDevice] = {}
        self._output: QAudioOutput | None = None
        self._player: QMediaPlayer | None = None
        self._deadline = QTimer(self)
        self._deadline.setSingleShot(True)
        self._deadline.setInterval(700)
        self._deadline.timeout.connect(self._stop_playback)

    def begin(
        self,
        volume: int | None,
    ) -> None:
        """
        Start asynchronous output selection for a countdown.

        :return: None.
        :rtype: None
        """

        if sys.platform != "darwin":
            LOGGER.warning("Countdown audio unavailable on this platform")
            return
        if self._player is None:
            self._output = QAudioOutput(self)
            self._player = QMediaPlayer(self)
            self._player.setAudioOutput(self._output)
            self._player.errorOccurred.connect(self._error)
            self._player.setSource(QUrl.fromLocalFile(_SOUND))
        devices = QMediaDevices.audioOutputs()
        self._devices = {
            bytes(device.id().data()).decode("utf-8"): device
            for device in devices
        }
        default = bytes(QMediaDevices.defaultAudioOutput().id().data()).decode(
            "utf-8"
        )
        if self._worker is None:
            self._worker = AudioWorker()
            self._worker.ready.connect(self._ready)
        self._active = True
        self._generation = self._worker.start(
            volume, tuple(self._devices), default
        )

    def play(self) -> None:
        """
        Play or defer a tone until output selection finishes.

        :return: None.
        :rtype: None
        """

        if not self._active:
            return
        if self._generation:
            self._pending = True
            return
        if self._player is None:
            return
        self._player.stop()
        self._player.setPosition(0)
        self._player.play()
        self._deadline.start()

    def stop(self) -> None:
        """
        Stop playback and request restoration without waiting.

        :return: None.
        :rtype: None
        """

        self._active = False
        self._pending = False
        self._generation = 0
        self._deadline.stop()
        try:
            self._stop_playback()
        finally:
            if self._worker is not None:
                self._worker.stop()

    def close(self) -> None:
        """
        Stop audio and retire the background worker.

        :return: None.
        :rtype: None
        """

        try:
            self.stop()
        finally:
            if self._worker is not None:
                self._worker.close()

    def _ready(
        self,
        generation: int,
        uid: str,
    ) -> None:
        """
        Apply the selected output only to the current countdown.

        :return: None.
        :rtype: None
        """

        if (
            not self._active
            or generation != self._generation
            or self._output is None
        ):
            return
        if uid in self._devices:
            self._output.setDevice(self._devices[uid])
        else:
            LOGGER.warning("Countdown output unavailable; using default")
            self._output.setDevice(QMediaDevices.defaultAudioOutput())
        self._generation = 0
        if self._pending:
            self._pending = False
            self.play()

    def _stop_playback(self) -> None:
        """
        Stop an existing multimedia player.

        :return: None.
        :rtype: None
        """

        if self._player is not None:
            self._player.stop()

    def _error(
        self,
        error: QMediaPlayer.Error,
        _message: str,
    ) -> None:
        """
        Log playback failure and request restoration.

        :return: None.
        :rtype: None
        """

        if error != QMediaPlayer.Error.NoError and self._active:
            LOGGER.warning("Countdown audio playback failed")
            self.stop()
