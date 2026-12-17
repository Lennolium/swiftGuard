#!/usr/bin/env python3

"""
app/diagnostics.py: Recent application logs and Qt diagnostics.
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
import logging
from collections import deque
from typing import Final

from PySide6.QtCore import QMessageLogContext, QtMsgType

QT_LOGGER = logging.getLogger("qt")
QT_LEVELS: Final = {
    QtMsgType.QtDebugMsg: logging.DEBUG,
    QtMsgType.QtInfoMsg: logging.INFO,
    QtMsgType.QtWarningMsg: logging.WARNING,
    QtMsgType.QtCriticalMsg: logging.ERROR,
    QtMsgType.QtFatalMsg: logging.CRITICAL,
}


def log_qt_message(
    kind: QtMsgType,
    context: QMessageLogContext,
    message: str,
) -> None:
    """
    Route Qt diagnostics into the application log instead of stderr.

    :param kind: Qt severity.
    :type kind: QtMsgType
    :param context: Diagnostic origin; only its category is recorded.
    :type context: QMessageLogContext
    :param message: Qt diagnostic text.
    :type message: str
    :return: None.
    :rtype: None
    """

    QT_LOGGER.log(
        QT_LEVELS.get(kind, logging.WARNING),
        f"{context.category or 'default'}: {message}",
    )


class RecentLog(logging.Handler):
    """
    Retain bounded application-only diagnostics for local report review.
    """

    def __init__(self) -> None:
        """
        Capture no more than forty short records in memory.

        :return: None.
        :rtype: None
        """

        super().__init__(logging.INFO)
        self.records: deque[str] = deque(maxlen=40)

    def emit(
        self,
        record: logging.LogRecord,
    ) -> None:
        """
        Exclude unrelated libraries and exception payloads.

        :param record: Application log entry.
        :type record: logging.LogRecord
        :return: None.
        :rtype: None
        """

        if record.name.startswith(("core.", "presentation.", "development.")):
            self.records.append(
                f"{record.levelname} {record.name}: "
                f"{record.getMessage()[:300]}"
            )

    def snapshot(self) -> str:
        """
        Copy the ring under the handler's existing thread lock.

        :return: Recent in-memory text.
        :rtype: str
        """

        self.acquire()
        try:
            return "\n".join(self.records)
        finally:
            self.release()
