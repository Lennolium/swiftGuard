#!/usr/bin/env python3

"""
support/test_qt_messages.py: Preserve actionable Qt test diagnostics.
"""

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.36"
__date__ = "2026-12-01"
__status__ = "Development"

import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QMessageLogContext, QtMsgType

from tests.support.qt_messages import (
    OFFSCREEN_WARNINGS,
    install_offscreen_filter,
    message_handler,
)


class QtMessageTests(unittest.TestCase):
    """
    Suppress only the documented unsupported offscreen operations.
    """

    def test_only_exact_warning_messages_are_filtered(self) -> None:
        """
        Keep other warnings and critical messages visible.

        :return: None.
        :rtype: None
        """

        previous = Mock()
        handler = message_handler(previous)
        context = QMessageLogContext()
        for message in OFFSCREEN_WARNINGS:
            handler(QtMsgType.QtWarningMsg, context, message)
        previous.assert_not_called()
        for kind, message in (
            (QtMsgType.QtWarningMsg, "Unexpected Qt warning"),
            (QtMsgType.QtCriticalMsg, next(iter(OFFSCREEN_WARNINGS))),
        ):
            handler(kind, context, message)
            previous.assert_called_with(kind, context, message)
        with patch("tests.support.qt_messages.sys.stderr") as stderr:
            message_handler(None)(
                QtMsgType.QtWarningMsg, context, "Keep this diagnostic"
            )
        self.assertIn("Keep this diagnostic", stderr.write.call_args.args[0])

    def test_non_offscreen_execution_keeps_the_native_handler(self) -> None:
        """
        Do not silence any messages on native window platforms.

        :return: None.
        :rtype: None
        """

        with (
            patch.dict("os.environ", {"QT_QPA_PLATFORM": "cocoa"}),
            patch("tests.support.qt_messages.qInstallMessageHandler") as qt,
        ):
            install_offscreen_filter()
        qt.assert_not_called()
