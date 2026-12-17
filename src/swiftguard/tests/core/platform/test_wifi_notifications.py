#!/usr/bin/env python3

"""
platform/test_wifi_notifications.py: Isolated CoreWLAN delegate tests.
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

from core.platform import wifi_notifications as wifi


class Client:
    """
    Client.
    """

    def __init__(self) -> None:
        """
        Initialize the instance.

        :return: None.
        :rtype: None
        """

        self.delegate = None
        self.started = []
        self.stopped = []
        self.fail_at = None
        self.on_start = None

    def setDelegate_(
        self,
        delegate: Any,
    ) -> None:
        """
        Set the mocked CoreWLAN delegate.

        :param delegate: Delegate.
        :type delegate: Any
        :return: None.
        :rtype: None
        """

        self.delegate = delegate

    def startMonitoringEventWithType_error_(
        self,
        event: Any,
        error: Any,
    ) -> Any:
        """
        Register a mocked Wi-Fi event.

        :param event: Event.
        :type event: Any
        :param error: Error.
        :type error: Any
        :return: Result.
        :rtype: Any
        """

        if self.on_start:
            self.on_start(self.delegate)
            self.on_start = None
        if event == self.fail_at:
            return False, "error"
        self.started.append(event)
        return True, None

    def stopMonitoringEventWithType_error_(
        self,
        event: Any,
        error: Any,
    ) -> Any:
        """
        Unregister a mocked Wi-Fi event.

        :param event: Event.
        :type event: Any
        :param error: Error.
        :type error: Any
        :return: Result.
        :rtype: Any
        """

        self.stopped.append(event)
        return True, None


class WiFiNotificationTests(unittest.TestCase):
    """
    Test Wi-Fi notifications with an isolated native client.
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
        self.client = Client()
        for item in (
            patch.object(wifi, "require_cocoa"),
            patch.object(wifi, "has_usage_descriptions", return_value=True),
            patch.object(wifi, "_client", return_value=self.client),
        ):
            item.start()
            self.addCleanup(item.stop)
        self.adapter = wifi.WiFiNotifications(
            lambda: self.events.append(True),
            lambda: self.failures.append(True),
        )
        self.addCleanup(self.adapter.stop)

    def test_missing_location_metadata_blocks_native_registration(
        self,
    ) -> None:
        """
        Avoid CoreWLAN when required location metadata is absent.

        :return: None.
        :rtype: None
        """

        wifi.has_usage_descriptions.return_value = False
        with self.assertRaisesRegex(RuntimeError, "usage descriptions"):
            self.adapter.start()
        wifi._client.assert_not_called()

    def test_all_events_are_queued(self) -> None:
        """
        Verify all events are queued.

        :return: None.
        :rtype: None
        """

        self.client.on_start = lambda delegate: (
            delegate.powerStateDidChangeForWiFiInterfaceWithName_("en0")
        )
        self.adapter.start()
        delegate = self.client.delegate
        for method in (
            "ssidDidChangeForWiFiInterfaceWithName_",
            "bssidDidChangeForWiFiInterfaceWithName_",
            "linkDidChangeForWiFiInterfaceWithName_",
            "modeDidChangeForWiFiInterfaceWithName_",
        ):
            getattr(delegate, method)("en0")
        self.assertEqual(self.events, [])
        self.app.processEvents()
        self.assertEqual(len(self.events), 5)
        self.assertEqual(self.client.started, [1, 2, 3, 5, 7])
        self.assertTrue(self.adapter.valid())

    def test_interruption_triggers_failure(self) -> None:
        """
        Verify interruption triggers failure.

        :return: None.
        :rtype: None
        """

        self.adapter.start()
        self.client.delegate.ssidDidChangeForWiFiInterfaceWithName_("en0")
        self.client.delegate.clientConnectionInterrupted()
        self.assertFalse(self.adapter.valid())
        self.assertEqual(self.failures, [])
        self.app.processEvents()
        self.assertEqual(self.events, [True])
        self.assertEqual(self.failures, [True])

    def test_partial_registration_cleanup(self) -> None:
        """
        Verify partial registration cleanup.

        :return: None.
        :rtype: None
        """

        self.client.fail_at = 3
        with self.assertRaises(RuntimeError):
            self.adapter.start()
        self.assertEqual(self.client.stopped, [1, 2])
        self.assertIsNone(self.client.delegate)

    def test_invalidation_fails_and_retired_delegate_is_ignored(self) -> None:
        """
        Verify invalidation fails and retired delegate is ignored.

        :return: None.
        :rtype: None
        """

        self.adapter.start()
        delegate = self.client.delegate
        delegate.clientConnectionInvalidated()
        self.app.processEvents()
        self.assertEqual(self.failures, [True])
        self.assertFalse(self.adapter.valid())
        self.adapter.stop()
        self.adapter.start()
        delegate.ssidDidChangeForWiFiInterfaceWithName_("en0")
        delegate.clientConnectionInvalidated()
        self.app.processEvents()
        self.assertEqual(self.failures, [True])
        self.assertEqual(self.events, [])
