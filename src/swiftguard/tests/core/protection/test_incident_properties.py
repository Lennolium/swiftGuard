#!/usr/bin/env python3

"""
protection/test_incident_properties.py: Generate countdown schedules.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import math
import unittest
from datetime import datetime
from typing import ClassVar
from unittest.mock import Mock

from hypothesis import given, settings
from hypothesis import strategies as st
from PySide6.QtWidgets import QApplication

from core.platform.authentication import AuthenticationService
from core.protection.incident import IncidentLifecycle, ResponseRequest
from core.protection.model import Event, Rule


class IncidentPropertyTests(unittest.TestCase):
    """
    Verify delayed wakeups never extend deadlines or replay expiry.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Retain the offscreen Qt application used by inert timer objects.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    @settings(max_examples=80, deadline=None, database=None)
    @given(
        grace=st.integers(min_value=0, max_value=60),
        steps=st.lists(st.integers(min_value=0, max_value=30), max_size=20),
        defuse=st.booleans(),
    )
    def test_delayed_ticks_and_defusal(
        self,
        grace: int,
        steps: list[int],
        defuse: bool,
    ) -> None:
        """
        Keep one-shot expiry and terminal defusal across schedules.

        :param grace: Initial grace period in seconds.
        :type grace: int
        :param steps: Nonnegative elapsed-time increments.
        :type steps: list[int]
        :param defuse: Request an unauthenticated fixture defusal.
        :type defuse: bool
        :return: None.
        :rtype: None
        """

        clock = [0.0]
        authentication = AuthenticationService()
        records = Mock()
        lifecycle = IncidentLifecycle(
            authentication,
            lambda access: False,
            lambda: False,
            records,
            clock=lambda: clock[0],
        )
        requests: list[ResponseRequest] = []
        lifecycle.response_requested.connect(requests.append)
        event = Event(
            datetime.now(),
            "Fixture",
            "Inert countdown",
            "USB",
            "",
            rule=Rule(grace_seconds=grace),
        )
        try:
            lifecycle.start(event, simulation=True)
            if defuse and lifecycle.active:
                lifecycle.request("defuse")
            for step in [*steps, grace + 1, 0, 1]:
                clock[0] += step
                lifecycle.tick()
                self.assertLessEqual(len(requests), 1)
                if lifecycle.active:
                    self.assertEqual(
                        lifecycle.remaining,
                        max(0, math.ceil(grace - clock[0])),
                    )
                if defuse and grace > 0:
                    self.assertEqual(lifecycle.phase, "defused")
                    self.assertEqual(requests, [])
            if not defuse or grace == 0:
                self.assertEqual(lifecycle.phase, "expired")
                self.assertEqual(len(requests), 1)
                self.assertIs(requests[0].incident.event, event)
                self.assertTrue(requests[0].incident.simulation)
        finally:
            lifecycle.close()
            lifecycle.deleteLater()
            authentication.deleteLater()
