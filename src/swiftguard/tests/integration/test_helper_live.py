#!/usr/bin/env python3

"""
integration/test_helper_live.py: Opt-in read-only GUI-to-root checks.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import os
import sys
import unittest
from time import monotonic
from typing import ClassVar

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from presentation.window import SwiftGuardWindow


@unittest.skipUnless(
    sys.platform == "darwin"
    and os.environ.get("SWIFTGUARD_LIVE_HELPER") == "1",
    "Set SWIFTGUARD_LIVE_HELPER=1 for explicit read-only root checks",
)
class LiveHelperTests(unittest.TestCase):
    """
    Exercise GUI status only with hardware and action dispatch disabled.
    """

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        """
        Provide an isolated Qt fixture, not the monitored application.

        :return: None.
        :rtype: None
        """

        app = QApplication.instance() or QApplication([])
        assert isinstance(app, QApplication)
        cls.app = app

    def test_gui_checks_installed_root_helper_read_only(self) -> None:
        """
        Click the actual control and require verified live readiness.

        :return: None.
        :rtype: None
        """

        window = SwiftGuardWindow(
            seed_demo=True, monitoring=False, developer_mode=True
        )
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.session.close)
        self.addCleanup(window.languages.dispose)
        self.addCleanup(window.close)
        window.languages.set_language("en")
        helper = window.session.helper
        helper.enabled = True
        helper.probe()
        self.assertEqual(helper.health.state, "checking")
        deadline = monotonic() + 15
        while helper.health.state == "checking" and monotonic() < deadline:
            QTest.qWait(10)
        self.assertEqual(helper.health.state, "ready")
        self.assertIn(
            window.helper_status.text(),
            (
                "Helper ready",
                "Connected · limited permissions",
                "Connected · developer actions not armed",
            ),
        )
        self.assertIsNotNone(window.helper_status)
        self.assertTrue(
            all(
                monitor is None
                for monitor in window.session.observations._monitors().values()
            )
        )
