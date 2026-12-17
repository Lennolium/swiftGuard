#!/usr/bin/env python3

"""
support/qt_messages.py: Filter unsupported offscreen window operations.
"""

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import os
import sys
from collections.abc import Callable

from PySide6.QtCore import (
    QMessageLogContext,
    QtMsgType,
    qFormatLogMessage,
    qInstallMessageHandler,
)

Handler = Callable[[QtMsgType, QMessageLogContext, str], None]
OFFSCREEN_WARNINGS = frozenset(
    {
        "This plugin does not support raise()",
        "This plugin does not support propagateSizeHints()",
    }
)


def message_handler(previous: Handler | None) -> Handler:
    """
    Preserve all diagnostics except two known offscreen-only warnings.

    :param previous: Existing Qt diagnostic handler, if installed.
    :type previous: Handler or None
    :return: Narrow test-only forwarding handler.
    :rtype: Handler
    """

    def handle(
        kind: QtMsgType,
        context: QMessageLogContext,
        message: str,
    ) -> None:
        """
        Forward unrelated warnings and every critical or fatal message.

        :param kind: Qt severity.
        :type kind: QtMsgType
        :param context: Original diagnostic location.
        :type context: QMessageLogContext
        :param message: Original Qt message.
        :type message: str
        :return: None.
        :rtype: None
        """

        if kind == QtMsgType.QtWarningMsg and message in OFFSCREEN_WARNINGS:
            return
        if previous is not None:
            previous(kind, context, message)
        else:
            sys.stderr.write(qFormatLogMessage(kind, context, message) + "\n")

    return handle


def install_offscreen_filter() -> None:
    """
    Install the filter only for explicitly offscreen test processes.

    :return: None.
    :rtype: None
    """

    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        previous = qInstallMessageHandler(None)
        qInstallMessageHandler(message_handler(previous))
