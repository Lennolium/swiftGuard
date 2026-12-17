#!/usr/bin/env python3

"""
protection/test_profiler_types.py: Test profiler discovery without
host hardware.
"""

import unittest
from unittest.mock import patch

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

from PySide6.QtCore import QByteArray, QObject, QProcess
from PySide6.QtTest import QSignalSpy

from core.protection.profiler_types import ProfilerTypes


class ProfilerTypesTests(unittest.TestCase):
    """
    Verify data-type selection and failed discovery.
    """

    def setUp(self) -> None:
        """
        Create an isolated discovery object.

        :return: None.
        :rtype: None
        """

        self.parent = QObject()
        self.types = ProfilerTypes(
            ("SPUSBHostDataType", "SPUSBDataType"), self.parent
        )
        self.selected = QSignalSpy(self.types.selected)
        self.failed = QSignalSpy(self.types.failed)

    def finish(
        self,
        payload: bytes,
        code: int = 0,
    ) -> None:
        """
        Deliver a synthetic profiler result.

        :return: None.
        :rtype: None
        """

        self.types.active = True
        with (
            patch.object(
                self.types.process,
                "readAllStandardOutput",
                return_value=QByteArray(payload),
            ),
            patch.object(
                self.types.process,
                "readAllStandardError",
                return_value=QByteArray(),
            ),
        ):
            self.types._finished(code, QProcess.ExitStatus.NormalExit)

    def test_selects_available_known_type_not_host_version(self) -> None:
        """
        Prefer the host type when available.

        :return: None.
        :rtype: None
        """

        self.finish(b"SPBluetoothDataType\nSPUSBDataType\n")
        self.assertEqual(self.selected.at(0), ["SPUSBDataType"])
        self.finish(b"SPUSBDataType\nSPUSBHostDataType\n")
        self.assertEqual(self.selected.at(1), ["SPUSBHostDataType"])
        self.assertEqual(self.failed.count(), 0)

    def test_rejects_unknown_invalid_or_failed_discovery(self) -> None:
        """
        Reject unrecognized, malformed and failed results.

        :return: None.
        :rtype: None
        """

        self.finish(b"SPUSBDataTypeExtra\n")
        self.finish(b"\xff")
        self.finish(b"SPUSBDataType\n", code=1)
        self.assertEqual(self.selected.count(), 0)
        self.assertEqual(self.failed.count(), 3)

    def test_rejects_late_result_after_stop(self) -> None:
        """
        Ignore results from a cancelled discovery.

        :return: None.
        :rtype: None
        """

        self.types.active = False
        with (
            patch.object(
                self.types.process,
                "readAllStandardOutput",
                return_value=QByteArray(b"SPUSBDataType\n"),
            ),
            patch.object(
                self.types.process,
                "readAllStandardError",
                return_value=QByteArray(),
            ),
        ):
            self.types._finished(0, QProcess.ExitStatus.NormalExit)
        self.assertEqual(self.selected.count(), 0)

    def test_bluetooth_discovery_requires_bluetooth_type(self) -> None:
        """
        Do not select USB types for Bluetooth.

        :return: None.
        :rtype: None
        """

        self.types.candidates = ("SPBluetoothDataType",)
        self.finish(b"SPUSBDataType\n")
        self.finish(b"SPUSBDataType\nSPBluetoothDataType\n")
        self.assertEqual(self.failed.count(), 1)
        self.assertEqual(self.selected.at(0), ["SPBluetoothDataType"])

    def test_timeout_cancels_and_ignores_late_completion(self) -> None:
        """
        Report timeout without accepting a late process result.

        :return: None.
        :rtype: None
        """

        self.types.active = True
        with patch.object(self.types.process, "kill") as kill:
            self.types._timeout()
        kill.assert_called_once()
        self.assertEqual(self.failed.count(), 1)
        self.assertFalse(self.types.active)
