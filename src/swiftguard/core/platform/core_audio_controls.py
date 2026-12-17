#!/usr/bin/env python3

"""
platform/core_audio_controls.py: UID-pinned CoreAudio output controls.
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
from ctypes import c_float, c_uint32
from typing import TYPE_CHECKING

from core.platform.audio_volume import Control

if TYPE_CHECKING:
    from core.platform.core_audio import CoreAudio


class CoreAudioError(OSError):
    """
    A CoreAudio property could not be accessed.
    """


class CoreAudioControls:
    """
    Master output controls on a single CoreAudio device.
    """

    def __init__(
        self,
        audio: CoreAudio,
        device: int,
        uid: str,
    ) -> None:
        """
        Pin the controls to a device and its current UID.

        :return: None.
        :rtype: None
        """

        self.audio = audio
        self.device = device
        self.uid = uid

    def _verify_device(self) -> None:
        """
        Reject a device ID that has been reassigned.

        :return: None.
        :rtype: None
        """

        if self.audio.uid(self.device) != self.uid:
            raise CoreAudioError("Audio output identity changed")

    def read(
        self,
        control: Control,
    ) -> float:
        """
        Read one master output control.

        :return: The current control value.
        :rtype: float
        """

        self._verify_device()
        value = c_float() if control == "volume" else c_uint32()
        selector = "volm" if control == "volume" else "mute"
        self.audio._read(self.device, selector, "outp", value)
        return float(value.value)

    def write(
        self,
        control: Control,
        value: float,
    ) -> None:
        """
        Set one master output control after verifying identity.

        :return: None.
        :rtype: None
        """

        self._verify_device()
        data = c_float(value) if control == "volume" else c_uint32(int(value))
        address = self.audio._address(
            "volm" if control == "volume" else "mute", "outp"
        )
        status = self.audio.audio.AudioObjectSetPropertyData(
            self.device,
            ctypes.byref(address),
            0,
            None,
            ctypes.sizeof(data),
            ctypes.byref(data),
        )
        if status != 0:
            raise CoreAudioError(f"CoreAudio {control} write failed: {status}")
