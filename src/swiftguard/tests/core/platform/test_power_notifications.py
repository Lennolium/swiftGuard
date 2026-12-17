#!/usr/bin/env python3

"""
platform/test_power_notifications.py: Test power-source events.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import unittest
from typing import Any
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from core.platform import power_notifications as power


class IO:
    """
    Io.
    """

    def __init__(self) -> None:
        """
        Initialize the instance.

        :return: None.
        :rtype: None
        """

        self.callback = None
        self.source = 17
        self.on_create = None

    def IOPSNotificationCreateRunLoopSource(
        self,
        callback: Any,
        context: Any,
    ) -> Any:
        """
        Create the mocked power notification source.

        :param callback: Callback.
        :type callback: Any
        :param context: Context.
        :type context: Any
        :return: Result.
        :rtype: Any
        """

        self.callback = callback
        if self.on_create:
            self.on_create(callback)
        return self.source


class CF:
    """
    Cf.
    """

    def __init__(self) -> None:
        """
        Initialize the instance.

        :return: None.
        :rtype: None
        """

        self.added = []
        self.removed = []
        self.released = []
        self.runloop = 23

    def CFRunLoopGetCurrent(self) -> Any:
        """
        Return the mocked owning run loop.

        :return: Result.
        :rtype: Any
        """

        return self.runloop

    def CFRunLoopAddSource(
        self,
        loop: Any,
        source: Any,
        mode: Any,
    ) -> None:
        """
        Record run-loop source installation.

        :param loop: Loop.
        :type loop: Any
        :param source: Source.
        :type source: Any
        :param mode: Mode.
        :type mode: Any
        :return: None.
        :rtype: None
        """

        self.added.append((loop, source, mode))

    def CFRunLoopRemoveSource(
        self,
        loop: Any,
        source: Any,
        mode: Any,
    ) -> None:
        """
        Record run-loop source removal.

        :param loop: Loop.
        :type loop: Any
        :param source: Source.
        :type source: Any
        :param mode: Mode.
        :type mode: Any
        :return: None.
        :rtype: None
        """

        self.removed.append((loop, source, mode))

    def CFRelease(
        self,
        source: Any,
    ) -> None:
        """
        Record native source release.

        :param source: Source.
        :type source: Any
        :return: None.
        :rtype: None
        """

        self.released.append(source)


class PowerNotificationTests(unittest.TestCase):
    """
    Test power notifications with isolated native mocks.
    """

    @classmethod
    def setUpClass(cls) -> None:
        """
        Create the shared Qt application.

        :return: None.
        :rtype: None
        """

        cls.app = QCoreApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """
        Set up isolated native mocks.

        :return: None.
        :rtype: None
        """

        self.events = []
        self.failures = []
        self.io, self.cf = IO(), CF()
        for item in (
            patch.object(power, "require_cocoa"),
            patch.object(
                power, "_libraries", return_value=(self.io, self.cf, 42)
            ),
        ):
            item.start()
            self.addCleanup(item.stop)
        self.adapter = power.PowerNotifications(
            lambda: self.events.append(True),
            lambda: self.failures.append(True),
        )
        self.addCleanup(self.adapter.stop)

    def test_common_mode_startup_callback_and_cleanup(self) -> None:
        """
        Verify common mode startup callback and cleanup.

        :return: None.
        :rtype: None
        """

        self.io.on_create = lambda callback: callback(None)
        self.adapter.start()
        self.assertEqual(self.events, [])
        self.app.processEvents()
        self.assertEqual(self.events, [True])
        self.assertEqual(self.cf.added, [(23, 17, 42)])
        self.assertTrue(self.adapter.valid())
        self.adapter.stop()
        self.assertEqual(self.cf.removed, [(23, 17, 42)])
        self.assertEqual(self.cf.released, [17])

    def test_source_creation_failure(self) -> None:
        """
        Verify source creation failure.

        :return: None.
        :rtype: None
        """

        self.io.source = None
        with self.assertRaises(RuntimeError):
            self.adapter.start()
        self.assertEqual(self.cf.released, [])
        self.assertFalse(self.adapter.valid())

    def test_source_add_failure_removes_and_releases_source(self) -> None:
        """
        Verify source add failure removes and releases source.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(
                self.cf, "CFRunLoopAddSource", side_effect=RuntimeError("test")
            ),
            self.assertRaises(RuntimeError),
        ):
            self.adapter.start()
        self.assertEqual(self.cf.removed, [(23, 17, 42)])
        self.assertEqual(self.cf.released, [17])

    def test_retired_callback_ignored_after_restart(self) -> None:
        """
        Verify retired callback ignored after restart.

        :return: None.
        :rtype: None
        """

        self.adapter.start()
        old = self.io.callback
        old(None)
        self.adapter.stop()
        self.adapter.start()
        old(None)
        self.app.processEvents()
        self.assertEqual(self.events, [])
