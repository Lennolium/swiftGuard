#!/usr/bin/env python3

"""
platform/test_core_audio.py: Test device classification.
"""

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-30"
__status__ = "Development"

# Imports.
import unittest
from unittest.mock import patch

from core.platform.core_audio import (
    CoreAudio,
    CoreAudioControls,
    CoreAudioError,
    _fourcc,
)


class CoreAudioTests(unittest.TestCase):
    """
    Coreaudiotests.
    """

    def setUp(self) -> None:
        """
        Prepare isolated test fixtures.

        :return: None.
        :rtype: None
        """

        self.audio = CoreAudio.__new__(CoreAudio)

    def test_only_built_in_speaker_sources_are_selected(self) -> None:
        """
        Verify only built in speaker sources are selected.

        :return: None.
        :rtype: None
        """

        def uint(device: int, selector: str, scope: str = "glob") -> int:
            """
            Uint.

            :return: Result of the operation.
            :rtype: int
            """

            if selector == "dOut":
                return 4
            if selector == "tran":
                return _fourcc("virt" if device == 4 else "bltn")
            if selector == "ssrc":
                if device == 3:
                    raise CoreAudioError("unavailable source")
                return _fourcc("ispk" if device == 1 else "hdpn")
            raise AssertionError((device, selector, scope))

        def array(
            device: int, selector: str, scope: str = "glob"
        ) -> list[int]:
            """
            Array.

            :return: Result of the operation.
            :rtype: list[int]
            """

            if selector == "dev#":
                return [1, 2, 3, 4, 5]
            return [] if device == 5 else [device * 10]

        with (
            patch.object(self.audio, "_uint", side_effect=uint),
            patch.object(self.audio, "_array", side_effect=array),
            patch.object(self.audio, "uid", side_effect=lambda n: str(n)),
        ):
            self.assertEqual(self.audio.outputs(), ([(1, "1")], 4))

    def test_changed_device_identity_rejects_control_access(self) -> None:
        """
        Verify changed device identity rejects control access.

        :return: None.
        :rtype: None
        """

        output = CoreAudioControls(self.audio, 1, "original")
        with patch.object(self.audio, "uid", return_value="replacement"):
            with self.assertRaises(CoreAudioError):
                output.read("volume")
            with self.assertRaises(CoreAudioError):
                output.write("mute", 0)
