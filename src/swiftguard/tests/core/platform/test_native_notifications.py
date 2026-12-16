#!/usr/bin/env python3

"""
platform/test_native_notifications.py: Test queued event delivery.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.41"
__date__ = "2026-12-13"
__status__ = "Development"

import threading
import unittest
from typing import Any
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from core.platform import _native_notifications as native


class DeliveryTests(unittest.TestCase):
    """
    Test bounded and retired notification delivery.
    """

    @classmethod
    def setUpClass(cls) -> None:
        """
        Create the shared Qt application.

        :return: None.
        :rtype: None
        """

        cls.app = QCoreApplication.instance() or QApplication([])

    def test_overflow_fails_once_and_discards_incomplete_history(self) -> None:
        """
        Verify overflow fails once and discards incomplete history.

        :return: None.
        :rtype: None
        """

        received, failures = [], []
        delivery = native.Delivery(received.append, lambda: failures.append(1))
        delivery.start()
        with patch.object(native, "_LIMIT", 2):
            delivery.put(1)
            delivery.put(2)
            delivery.put(3)
            delivery.put(4)
        self.app.processEvents()
        self.assertEqual(received, [])
        self.assertEqual(failures, [1])
        self.assertFalse(delivery.valid())
        delivery.stop()

    def test_stop_during_delivery_discards_later_events(self) -> None:
        """
        Verify stop during delivery discards later events.

        :return: None.
        :rtype: None
        """

        received = []

        def changed(value: Any) -> None:
            """
            Record an event and stop delivery.

            :param value: Value.
            :type value: Any
            :return: None.
            :rtype: None
            """

            received.append(value)
            delivery.stop()

        delivery = native.Delivery(changed, lambda: None)
        delivery.start()
        delivery.put(1)
        delivery.put(2)
        self.app.processEvents()
        self.assertEqual(received, [1])

    def test_wrong_thread_cannot_stop(self) -> None:
        """
        Verify wrong thread cannot stop.

        :return: None.
        :rtype: None
        """

        errors = []
        delivery = native.Delivery(lambda value: None, lambda: None)
        delivery.start()

        def stop() -> None:
            """
            Stop and retire notification delivery.

            :return: None.
            :rtype: None
            """

            try:
                delivery.stop()
            except RuntimeError as error:
                errors.append(str(error))

        worker = threading.Thread(target=stop)
        worker.start()
        worker.join()
        self.assertEqual(len(errors), 1)
        self.assertTrue(delivery.valid())
        delivery.stop()

    def test_raising_failure_handler_does_not_repeat(self) -> None:
        """
        Verify raising failure handler does not repeat.

        :return: None.
        :rtype: None
        """

        def fail() -> None:
            """
            Report notification failure.

            :return: None.
            :rtype: None
            """

            raise RuntimeError("test")

        delivery = native.Delivery(lambda value: None, fail)
        delivery.start()
        delivery.fail()
        with self.assertLogs(native.__name__, level="ERROR"):
            self.app.processEvents()
        delivery.stop()
