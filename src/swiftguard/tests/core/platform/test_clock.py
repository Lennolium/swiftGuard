#!/usr/bin/env python3

"""
platform/test_clock.py: Verify macOS continuous tick conversion.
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
import unittest
from typing import Protocol
from unittest.mock import patch

from core.platform.clock import _macos_clock


class Timebase(Protocol):
    """
    Expose the native clock conversion output fields.
    """

    numer: int
    denom: int


class TimebaseReference(Protocol):
    """
    Describe the structure retained by ctypes.byref.
    """

    @property
    def _obj(self) -> Timebase:
        """
        Return the writable timebase structure.

        :return: Native-style conversion output.
        :rtype: Timebase
        """

        ...


class Function:
    """
    Provide ctypes-style signatures for an inert fixture.
    """

    def __init__(
        self,
        result: int,
        *,
        timebase: bool = False,
    ) -> None:
        """
        Store the native return value and optional timebase mutation.

        :param result: Native return value.
        :type result: int
        :param timebase: Whether to populate the output structure.
        :type timebase: bool
        :return: None.
        :rtype: None
        """

        self.result = result
        self.timebase = timebase

    def __call__(
        self,
        *args: TimebaseReference,
    ) -> int:
        """
        Emulate a ctypes call without accessing the operating system.

        :param args: Native-style call arguments.
        :type args: TimebaseReference
        :return: Configured native result.
        :rtype: int
        """

        if self.timebase:
            target = args[0]._obj
            target.numer = 125
            target.denom = 3
        return self.result


class ContinuousClockTests(unittest.TestCase):
    """
    Exercise conversion without changing system time or sleep.
    """

    def test_mach_timebase_converts_ticks_to_seconds(self) -> None:
        """
        Convert ticks using the system-provided non-unit timebase.

        :return: None.
        :rtype: None
        """

        class System:
            """
            Supply valid continuous ticks and a non-unit ratio.
            """

            mach_continuous_time = Function(24_000_000)
            mach_timebase_info = Function(0, timebase=True)

        with patch("core.platform.clock.ctypes.CDLL", return_value=System()):
            clock = _macos_clock()
        self.assertAlmostEqual(clock(), 1.0)

    def test_timebase_failure_is_not_silently_ignored(self) -> None:
        """
        Refuse an invalid native clock.

        :return: None.
        :rtype: None
        """

        class System:
            """
            Supply a failed native timebase lookup.
            """

            mach_continuous_time = Function(0)
            mach_timebase_info = Function(1)

        with (
            patch("core.platform.clock.ctypes.CDLL", return_value=System()),
            self.assertRaises(RuntimeError),
        ):
            _macos_clock()
