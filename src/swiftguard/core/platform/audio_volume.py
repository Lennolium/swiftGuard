#!/usr/bin/env python3

"""
platform/audio_volume.py: Reversible, device-specific volume overrides.

The caller serializes access and runs device operations away from the
countdown and presentation threads.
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
import math
from typing import Literal, Protocol

LOGGER = logging.getLogger(__name__)
Control = Literal["volume", "mute"]


class OutputControls(Protocol):
    """
    Access controls on one identified output device.
    """

    def read(
        self,
        control: Control,
    ) -> float:
        """
        Read one device control.

        :return: The current control value.
        :rtype: float
        """

        ...

    def write(
        self,
        control: Control,
        value: float,
    ) -> None:
        """
        Write one device control.

        :return: None.
        :rtype: None
        """

        ...


class VolumeOverride:
    """
    Track only changes made by one temporary volume override.
    """

    def __init__(
        self,
        output: OutputControls,
    ) -> None:
        """
        Prepare a transaction for one output device.

        :return: None.
        :rtype: None
        """

        self.output = output
        self._changes: dict[Control, tuple[float, float]] = {}
        self._active = False

    def apply(
        self,
        percent: int,
    ) -> None:
        """
        Snapshot controls before changing either volume or mute.

        :return: None.
        :rtype: None
        """

        if (
            not isinstance(percent, int)
            or isinstance(percent, bool)
            or not 0 <= percent <= 100
        ):
            raise ValueError("Invalid countdown volume")
        if self._active:
            raise RuntimeError("Volume override already active")
        original_volume = self.output.read("volume")
        original_mute = self.output.read("mute")
        if (
            not math.isfinite(original_volume)
            or not 0 <= original_volume <= 1
            or original_mute not in (0, 1)
        ):
            raise ValueError("Invalid output control state")
        self._active = True
        try:
            self._set("volume", original_volume, percent / 100)
            self._set("mute", original_mute, 0)
        except Exception:
            self.restore()
            raise

    def _set(
        self,
        control: Control,
        original: float,
        target: float,
    ) -> None:
        """
        Record a change before writing and capture the actual value.

        :return: None.
        :rtype: None
        """

        if original == target:
            return
        self._changes[control] = (original, target)
        self.output.write(control, target)
        actual = self.output.read(control)
        self._changes[control] = (original, actual)

    def restore(self) -> None:
        """
        Restore only values that have not changed since our write.

        :return: None.
        :rtype: None
        """

        for control, (original, applied) in reversed(self._changes.items()):
            try:
                if self.output.read(control) == applied:
                    self.output.write(control, original)
            except Exception:
                LOGGER.exception(
                    "Could not restore countdown audio %s", control
                )
        self._changes.clear()
        self._active = False
