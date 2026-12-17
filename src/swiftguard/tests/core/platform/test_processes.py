#!/usr/bin/env python3

"""
platform/test_processes.py: Verify asynchronous child-process
retirement.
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
from typing import ClassVar
from unittest.mock import patch

from PySide6.QtCore import QObject, QProcess
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from core.platform import processes
from core.protection.monitor import USBMonitor


class DelayedProcess(QProcess):
    """
    Delay child exit deterministically without launching a real process.
    """

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Prepare a fake child with independently controlled completion.

        :param parent: Qt owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.running = False
        self.starts = 0
        self.kills = 0

    def state(self) -> QProcess.ProcessState:
        """
        Return simulated process state without querying the OS.

        :return: Running until explicitly completed.
        :rtype: QProcess.ProcessState
        """

        return (
            QProcess.ProcessState.Running
            if self.running
            else QProcess.ProcessState.NotRunning
        )

    def start(
        self,
        *_: object,
        **__: object,
    ) -> None:
        """
        Simulate acquisition without hardware access.

        :param _: Ignored positional process options.
        :type _: object
        :param __: Ignored keyword process options.
        :type __: object
        :return: None.
        :rtype: None
        """

        self.running = True
        self.starts += 1

    def kill(self) -> None:
        """
        Record termination without synchronously delivering exit.

        :return: None.
        :rtype: None
        """

        self.kills += 1

    def finish(self) -> None:
        """
        Deliver delayed exit on the owning Qt thread.

        :return: None.
        :rtype: None
        """

        self.running = False
        self.finished.emit(9, QProcess.ExitStatus.CrashExit)


class ProcessTests(unittest.TestCase):
    """
    Keep stopped acquisition and retired child lifetimes separate.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Reuse Qt for deterministic child lifecycle signals.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def test_retirement_keeps_running_child_alive_without_wait(self) -> None:
        """
        Retain a killed process beyond owner teardown until exit.

        :return: None.
        :rtype: None
        """

        owner = QObject()
        process = DelayedProcess(owner)
        process.start()
        with patch.object(process, "waitForFinished") as wait:
            processes.retire_process(process)
            processes.retire_process(process)
            wait.assert_not_called()
        self.assertIsNone(process.parent())
        self.assertEqual(process.kills, 1)
        self.assertIn(process, processes._RETIRING)
        owner.deleteLater()
        process.finish()
        self.assertNotIn(process, processes._RETIRING)

    def test_sensor_restart_waits_for_old_exit_without_old_results(
        self,
    ) -> None:
        """
        Ignore cancelled acquisition and resume a fresh quiet baseline.

        :return: None.
        :rtype: None
        """

        with patch("core.protection.monitor.QProcess", DelayedProcess):
            monitor = USBMonitor()
        self.addCleanup(monitor.deleteLater)
        self.addCleanup(monitor.stop)
        process = monitor.process
        assert isinstance(process, DelayedProcess)
        assert monitor._types is not None
        updated = QSignalSpy(monitor.updated)
        failed = QSignalSpy(monitor.failed)
        with (
            patch.object(monitor._native, "start"),
            patch.object(monitor._native, "stop"),
            patch.object(monitor._types, "start") as discover,
            patch.object(process, "waitForFinished") as wait,
        ):
            monitor.start()
            discover.assert_called_once()
            monitor._types.selected.emit("SPUSBDataType")
            self.assertEqual(process.starts, 1)
            monitor.stop()
            monitor.start()
            wait.assert_not_called()
            self.assertEqual(process.starts, 1)
            process.finish()
            self.assertEqual(updated.count(), 0)
            self.assertEqual(failed.count(), 0)
            self.assertEqual(process.starts, 1)
            self.assertEqual(discover.call_count, 2)
            monitor._types.selected.emit("SPUSBDataType")
            self.assertEqual(process.starts, 2)
            monitor.stop()
            process.finish()
            self.assertEqual(updated.count(), 0)
