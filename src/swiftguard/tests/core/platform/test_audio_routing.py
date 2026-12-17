#!/usr/bin/env python3

"""
platform/test_audio_routing.py: Test countdown routing and cancellation.
"""

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

# Imports.
import subprocess
import sys
import threading
import unittest
from collections.abc import Callable
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core.platform.audio_routing import AudioWorker
from core.platform.audio_volume import Control
from tests.core.platform.test_audio_volume import FakeOutput


class FakeCoreAudio:
    """
    Fakecoreaudio.
    """

    def __init__(self) -> None:
        """
        Initialize the instance.

        :return: None.
        :rtype: None
        """

        self.output = FakeOutput()
        self.outputs_started = threading.Event()
        self.continue_outputs = threading.Event()
        self.continue_outputs.set()
        self.chosen: list[str] = []
        self.internal: list[tuple[int, str]] = [(1, "internal")]

    def outputs(self) -> tuple[list[tuple[int, str]], int]:
        """
        Outputs.

        :return: Result of the operation.
        :rtype: tuple[list[tuple[int, str]], int]
        """

        self.outputs_started.set()
        if not self.continue_outputs.wait(3):
            raise TimeoutError("Test did not release output query")
        return self.internal, 2

    def device_for_uid(
        self,
        uid: str,
    ) -> int:
        """
        Device for uid.

        :return: Result of the operation.
        :rtype: int
        """

        self.chosen.append(uid)
        return 1 if uid == "internal" else 2

    def controls(
        self,
        _device: int,
    ) -> FakeOutput:
        """
        Controls.

        :return: Result of the operation.
        :rtype: FakeOutput
        """

        return self.output


class BlockingOutput(FakeOutput):
    """
    Blockingoutput.
    """

    def __init__(self) -> None:
        """
        Initialize the instance.

        :return: None.
        :rtype: None
        """

        super().__init__()
        self.started = threading.Event()
        self.resume = threading.Event()

    def write(
        self,
        control: Control,
        value: float,
    ) -> None:
        """
        Write.

        :return: None.
        :rtype: None
        """

        if control == "volume" and value == 0.8:
            self.started.set()
            if not self.resume.wait(3):
                raise TimeoutError("Test did not release volume write")
        super().write(control, value)


class AudioWorkerTests(unittest.TestCase):
    """
    Audioworkertests.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Prepare shared test fixtures.

        :return: None.
        :rtype: None
        """

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """
        Prepare isolated test fixtures.

        :return: None.
        :rtype: None
        """

        self.core = FakeCoreAudio()
        self.patch = patch(
            "core.platform.audio_routing.CoreAudio", return_value=self.core
        )
        self.patch.start()
        self.worker = AudioWorker()
        self.ready: list[tuple[int, str]] = []
        self.worker.ready.connect(
            lambda gen, uid: self.ready.append((gen, uid))
        )

    def tearDown(self) -> None:
        """
        Release isolated test fixtures.

        :return: None.
        :rtype: None
        """

        self.core.continue_outputs.set()
        self.worker.close()
        self.worker._thread.join(timeout=3)
        self.assertFalse(self.worker._thread.is_alive())
        self.patch.stop()

    def wait_for(
        self,
        condition: Callable[[], bool],
    ) -> None:
        """
        Wait for.

        :return: None.
        :rtype: None
        """

        for _ in range(100):
            if condition():
                return
            QTest.qWait(10)
        self.fail("Audio worker did not finish in time")

    def test_internal_output_is_selected_and_restored(self) -> None:
        """
        Verify internal output is selected and restored.

        :return: None.
        :rtype: None
        """

        generation = self.worker.start(
            75, ("internal", "external"), "external"
        )
        self.wait_for(lambda: bool(self.ready))
        self.assertEqual(self.ready, [(generation, "internal")])
        self.assertEqual(self.core.output.values, {"volume": 0.75, "mute": 0})
        self.worker.stop()
        self.wait_for(lambda: len(self.core.output.writes) == 4)
        self.assertEqual(self.core.output.values, {"volume": 0.3, "mute": 1})

    @unittest.skipUnless(sys.platform == "darwin", "macOS media backend")
    def test_native_backend_is_selected_before_playback(self) -> None:
        """
        Override FFmpeg before any multimedia objects are constructed.

        :return: None.
        :rtype: None
        """

        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                (
                    "import os; os.environ['QT_MEDIA_BACKEND'] = 'ffmpeg'; "
                    "import core.platform.audio_routing; "
                    "assert os.environ['QT_MEDIA_BACKEND'] == 'darwin'"
                ),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_fallback_keeps_volume_when_not_requested(self) -> None:
        """
        Verify fallback keeps volume when not requested.

        :return: None.
        :rtype: None
        """

        self.worker.start(None, ("external",), "external")
        self.wait_for(lambda: bool(self.ready))
        self.assertEqual(self.ready[0][1], "external")
        self.assertEqual(self.core.output.writes, [])

    def test_stop_during_device_discovery_never_changes_volume(self) -> None:
        """
        Verify stop during device discovery never changes volume.

        :return: None.
        :rtype: None
        """

        self.core.continue_outputs.clear()
        self.worker.start(80, ("internal",), "internal")
        self.assertTrue(self.core.outputs_started.wait(2))
        self.worker.stop()
        self.core.continue_outputs.set()
        self.worker.close()
        self.worker._thread.join(timeout=3)
        self.assertFalse(self.worker._thread.is_alive())
        self.assertEqual(self.core.output.writes, [])
        self.assertEqual(self.ready, [])

    def test_restart_restores_previous_override_before_next(self) -> None:
        """
        Verify restart restores previous override before next.

        :return: None.
        :rtype: None
        """

        self.worker.start(75, ("internal",), "internal")
        self.wait_for(lambda: len(self.ready) == 1)
        self.worker.stop()
        self.worker.start(50, ("internal",), "internal")
        self.wait_for(lambda: len(self.ready) == 2)
        self.assertEqual(self.core.output.values, {"volume": 0.5, "mute": 0})
        self.worker.stop()
        self.wait_for(lambda: self.core.output.values["volume"] == 0.3)
        self.assertEqual(self.core.output.values["mute"], 1)

    def test_stop_during_override_restores_before_exiting(self) -> None:
        """
        Verify stop during override restores before exiting.

        :return: None.
        :rtype: None
        """

        output = BlockingOutput()
        self.core.output = output
        self.addCleanup(output.resume.set)
        self.worker.start(80, ("internal",), "internal")
        self.assertTrue(output.started.wait(2))
        self.worker.stop()
        output.resume.set()
        self.worker.close()
        self.worker._thread.join(timeout=3)
        self.assertFalse(self.worker._thread.is_alive())
        self.assertEqual(output.values, {"volume": 0.3, "mute": 1})
        self.assertEqual(self.ready, [])

    def test_failed_controls_fall_back_to_playback(self) -> None:
        """
        Verify failed controls fall back to playback.

        :return: None.
        :rtype: None
        """

        self.core.output.fail = "mute"
        with self.assertLogs("core.platform.audio_routing", level="WARNING"):
            self.worker.start(75, ("internal",), "internal")
            self.wait_for(lambda: bool(self.ready))
        self.assertEqual(self.ready[0][1], "internal")
        self.assertEqual(self.core.output.values, {"volume": 0.3, "mute": 1})
