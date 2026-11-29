#!/usr/bin/env python3

"""
platform/clock.py: Monotonic incident time including macOS system sleep.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-29"
__status__ = "Development"

# Imports.
import ctypes
import sys
from collections.abc import Callable
from time import monotonic


class _Timebase(ctypes.Structure):
    """
    Mirror the native Mach tick-to-nanosecond ratio.
    """

    _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]


def _macos_clock() -> Callable[[], float]:
    """
    Resolve the continuous clock and its exact tick-to-nanosecond ratio.

    :return: Callable returning sleep-inclusive monotonic seconds.
    :rtype: Callable[[], float]
    :raises RuntimeError: If macOS cannot provide its timebase.
    """

    system = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    continuous = system.mach_continuous_time
    continuous.argtypes = []
    continuous.restype = ctypes.c_uint64
    timebase_info = system.mach_timebase_info
    timebase_info.argtypes = [ctypes.POINTER(_Timebase)]
    timebase_info.restype = ctypes.c_int
    timebase = _Timebase()
    if timebase_info(ctypes.byref(timebase)) != 0 or not (
        timebase.numer and timebase.denom
    ):
        raise RuntimeError("Cannot initialize macOS continuous clock")
    factor = timebase.numer / timebase.denom / 1_000_000_000
    return lambda: continuous() * factor


continuous_monotonic = (
    _macos_clock() if sys.platform == "darwin" else monotonic
)
