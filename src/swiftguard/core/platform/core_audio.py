#!/usr/bin/env python3

"""
platform/core_audio.py: Device-specific CoreAudio access.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
import ctypes
import sys
from ctypes import c_float, c_int32, c_uint32, c_void_p

from core.platform.audio_volume import Control


def _fourcc(value: str) -> int:
    """
    Encode a CoreAudio four-character selector.

    :return: The selector as a big-endian integer.
    :rtype: int
    """

    return int.from_bytes(value.encode("ascii"), "big")


class _Address(ctypes.Structure):
    """
    Address.
    """

    _fields_ = [
        ("selector", c_uint32),
        ("scope", c_uint32),
        ("element", c_uint32),
    ]


class CoreAudioError(OSError):
    """
    A CoreAudio property could not be accessed.
    """


class CoreAudio:
    """
    Read output identities and modify an explicitly chosen device.
    """

    def __init__(self) -> None:
        """
        Load the native frameworks and declare their C signatures.

        :return: None.
        :rtype: None
        """

        if sys.platform != "darwin":
            raise CoreAudioError("CoreAudio is unavailable")
        self.audio = ctypes.CDLL(
            "/System/Library/Frameworks/CoreAudio.framework/CoreAudio"
        )
        self.cf = ctypes.CDLL(
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        )
        addr = ctypes.POINTER(_Address)
        size = ctypes.POINTER(c_uint32)
        self.audio.AudioObjectGetPropertyDataSize.argtypes = [
            c_uint32,
            addr,
            c_uint32,
            c_void_p,
            size,
        ]
        self.audio.AudioObjectGetPropertyDataSize.restype = c_int32
        self.audio.AudioObjectGetPropertyData.argtypes = [
            c_uint32,
            addr,
            c_uint32,
            c_void_p,
            size,
            c_void_p,
        ]
        self.audio.AudioObjectGetPropertyData.restype = c_int32
        self.audio.AudioObjectSetPropertyData.argtypes = [
            c_uint32,
            addr,
            c_uint32,
            c_void_p,
            c_uint32,
            c_void_p,
        ]
        self.audio.AudioObjectSetPropertyData.restype = c_int32
        self.cf.CFStringGetCString.argtypes = [
            c_void_p,
            ctypes.c_char_p,
            ctypes.c_long,
            c_uint32,
        ]
        self.cf.CFStringGetCString.restype = ctypes.c_bool
        self.cf.CFRelease.argtypes = [c_void_p]
        self.cf.CFRelease.restype = None

    @staticmethod
    def _address(selector: str, scope: str = "glob") -> _Address:
        """
        Build a master-element CoreAudio property address.

        :return: The native property address.
        :rtype: _Address
        """

        return _Address(_fourcc(selector), _fourcc(scope), 0)

    def _read(
        self,
        device: int,
        selector: str,
        scope: str,
        value: c_uint32 | c_float | c_void_p | ctypes.Array[c_uint32],
    ) -> None:
        """
        Read a fixed-size property or raise on an invalid result.

        :return: None.
        :rtype: None
        """

        address = self._address(selector, scope)
        size = c_uint32(ctypes.sizeof(value))
        status = self.audio.AudioObjectGetPropertyData(
            device,
            ctypes.byref(address),
            0,
            None,
            ctypes.byref(size),
            ctypes.byref(value),
        )
        if status != 0:
            raise CoreAudioError(f"CoreAudio {selector} read failed: {status}")
        if size.value != ctypes.sizeof(value):
            raise CoreAudioError(f"Invalid CoreAudio {selector} size")

    def _uint(self, device: int, selector: str, scope: str = "glob") -> int:
        """
        Read a 32-bit property.

        :return: The property value.
        :rtype: int
        """

        value = c_uint32()
        self._read(device, selector, scope, value)
        return value.value

    def _array(
        self, device: int, selector: str, scope: str = "glob"
    ) -> list[int]:
        """
        Read a bounded array of CoreAudio object identifiers.

        :return: The object identifiers.
        :rtype: list[int]
        """

        address = self._address(selector, scope)
        size = c_uint32()
        status = self.audio.AudioObjectGetPropertyDataSize(
            device, ctypes.byref(address), 0, None, ctypes.byref(size)
        )
        if status != 0 or size.value % ctypes.sizeof(c_uint32):
            raise CoreAudioError(f"CoreAudio {selector} size failed: {status}")
        if size.value > 65536:
            raise CoreAudioError("CoreAudio device list exceeds limit")
        values = (c_uint32 * (size.value // ctypes.sizeof(c_uint32)))()
        self._read(device, selector, scope, values)
        return list(values)

    def uid(self, device: int) -> str:
        """
        Read and release a device UID returned by CoreAudio.

        :return: The device UID.
        :rtype: str
        """

        value = c_void_p()
        self._read(device, "uid ", "glob", value)
        if not value.value:
            raise CoreAudioError("CoreAudio device has no UID")
        try:
            buffer = ctypes.create_string_buffer(4096)
            if not self.cf.CFStringGetCString(
                value, buffer, len(buffer), 0x08000100
            ):
                raise CoreAudioError("Invalid CoreAudio device UID")
            return buffer.value.decode("utf-8")
        finally:
            self.cf.CFRelease(value)

    def outputs(self) -> tuple[list[tuple[int, str]], int]:
        """
        Find separately addressable built-in speaker outputs.

        :return: Speaker identities and the default device ID.
        :rtype: tuple[list[tuple[int, str]], int]
        """

        default = self._uint(1, "dOut")
        found = []
        for device in self._array(1, "dev#"):
            try:
                if self._uint(device, "tran") != _fourcc("bltn"):
                    continue
                streams = self._array(device, "stm#", "outp")
                if not streams:
                    continue
                source = self._uint(device, "ssrc", "outp")
                if source != _fourcc("ispk"):
                    continue
                found.append((device, self.uid(device)))
            except CoreAudioError:
                continue
        return found, default

    def device_for_uid(self, uid: str) -> int:
        """
        Resolve an output UID to a current device ID.

        :return: The matching device ID.
        :rtype: int
        """

        for device in self._array(1, "dev#"):
            try:
                if self.uid(device) == uid:
                    return device
            except CoreAudioError:
                continue
        raise CoreAudioError("Audio output device is unavailable")

    def controls(self, device: int) -> CoreAudioControls:
        """
        Create controls pinned to a device UID.

        :return: Device-specific master controls.
        :rtype: CoreAudioControls
        """

        return CoreAudioControls(self, device, self.uid(device))


class CoreAudioControls:
    """
    Master output controls on a single CoreAudio device.
    """

    def __init__(self, audio: CoreAudio, device: int, uid: str) -> None:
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

    def read(self, control: Control) -> float:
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

    def write(self, control: Control, value: float) -> None:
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
