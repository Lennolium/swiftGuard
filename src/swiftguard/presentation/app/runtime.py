#!/usr/bin/env python3

"""
app/runtime.py: Orderly signal and unexpected-error
shutdown.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

# Imports.
import logging
import signal
import sys
import threading
import traceback
from collections import deque
from collections.abc import Callable
from types import TracebackType
from typing import Final

from PySide6.QtCore import (
    QMessageLogContext,
    QObject,
    QTimer,
    QtMsgType,
    Signal,
    Slot,
    qInstallMessageHandler,
)
from PySide6.QtWidgets import QApplication

from presentation.views.crash_report import CrashReportDialog, exception_report

LOGGER = logging.getLogger(__name__)
QT_LOGGER = logging.getLogger("qt")
QT_LEVELS: Final = {
    QtMsgType.QtDebugMsg: logging.DEBUG,
    QtMsgType.QtInfoMsg: logging.INFO,
    QtMsgType.QtWarningMsg: logging.WARNING,
    QtMsgType.QtCriticalMsg: logging.ERROR,
    QtMsgType.QtFatalMsg: logging.CRITICAL,
}


def log_qt_message(
    kind: QtMsgType, context: QMessageLogContext, message: str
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

    def emit(self, record: logging.LogRecord) -> None:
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


class RuntimeLifecycle(QObject):
    """
    Route catchable termination and Python failures through Qt cleanup.
    """

    failed = Signal()

    def __init__(
        self, app: QApplication, cleanup: Callable[[bool], None]
    ) -> None:
        """
        Install owned hooks and a heartbeat for Python signal delivery.

        :param app: Application owning the GUI event loop.
        :type app: QApplication
        :param cleanup: Idempotent callback; false skips settings saves.
        :type cleanup: collections.abc.Callable[[bool], None]
        :return: None.
        :rtype: None
        """

        super().__init__(app)
        self.app = app
        self.cleanup = cleanup
        self.pending_signal = 0
        self.fatal_pending = False
        self.stopping = False
        self.exit_code = 0
        self.original_hook = sys.excepthook
        self.original_thread_hook = threading.excepthook
        self.report_dialog: CrashReportDialog | None = None
        self.report_closed = False
        self.report_text = ""
        self._failure_lock = threading.Lock()
        self.recent_log = RecentLog()
        logging.getLogger().addHandler(self.recent_log)
        self.handlers = {
            signum: signal.getsignal(signum)
            for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGQUIT)
        }
        for signum in self.handlers:
            signal.signal(signum, self.receive_signal)
        sys.excepthook = self.exception_hook
        threading.excepthook = self.thread_exception_hook
        self.original_qt_handler = qInstallMessageHandler(log_qt_message)
        self.failed.connect(self.fatal_error)
        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(100)
        self.heartbeat.timeout.connect(self.poll_signal)
        self.heartbeat.start()

    def receive_signal(self, signum: int, frame: object) -> None:
        """
        Record termination without calling Qt from a signal handler.

        :param signum: Catchable operating-system signal.
        :type signum: int
        :param frame: Interpreter frame, deliberately unused.
        :type frame: object
        :return: None.
        :rtype: None
        """

        self.pending_signal = signum

    def poll_signal(self) -> None:
        """
        Process recorded signals on the Qt main thread.

        :return: None.
        :rtype: None
        """

        if self.pending_signal and not self.stopping:
            signum = self.pending_signal
            self.pending_signal = 0
            LOGGER.warning(
                f"Termination requested: signal={signal.Signals(signum).name}"
            )
            self.shutdown(128 + signum, save_preferences=True)

    def exception_hook(
        self,
        exception_type: type[BaseException],
        exception: BaseException,
        trace: TracebackType | None,
    ) -> None:
        """
        Log locations only; keep exception text in a reviewable report.

        :param exception_type: Unhandled Python exception class.
        :type exception_type: type[BaseException]
        :param exception: Exception instance; never logged verbatim.
        :type exception: BaseException
        :param trace: Traceback, without sensitive locals.
        :type trace: types.TracebackType or None
        :return: None.
        :rtype: None
        """

        locations = "".join(
            f"  {frame.filename}:{frame.lineno} in {frame.name}\n"
            for frame in traceback.extract_tb(trace)
        )
        LOGGER.critical(
            f"Unhandled Python exception: {exception_type.__name__}\n"
            f"{locations}"
        )
        with self._failure_lock:
            if self.fatal_pending or self.stopping:
                return
            self.fatal_pending = True
            try:
                self.report_text = exception_report(
                    exception_type,
                    exception,
                    trace,
                    self.recent_log.snapshot(),
                )
            except Exception:  # noqa: BLE001 -- Fatal reporting boundary.
                LOGGER.critical("Exception report formatting failed")
                self.report_text = exception_type.__name__
        self.failed.emit()

    def thread_exception_hook(self, args: threading.ExceptHookArgs) -> None:
        """
        Route unhandled Python worker failures to the Qt main thread.

        :param args: Interpreter-provided thread exception information.
        :type args: threading.ExceptHookArgs
        :return: None.
        :rtype: None
        """

        if args.exc_type is not SystemExit and args.exc_value is not None:
            self.exception_hook(
                args.exc_type, args.exc_value, args.exc_traceback
            )

    @Slot()
    def fatal_error(self) -> None:
        """
        Stop protection explicitly and report that monitoring has ended.

        :return: None.
        :rtype: None
        """

        if self.stopping:
            return
        self.shutdown(1, save_preferences=False, exit_app=False)
        try:
            self.report_dialog = CrashReportDialog(self.report_text)
            self.report_dialog.finished.connect(self.report_finished)
            self.report_dialog.show()
            self.report_dialog.raise_()
        except Exception as error:  # noqa: BLE001 -- Fatal UI boundary.
            LOGGER.critical(
                f"Crash dialog failed: category={type(error).__name__}"
            )
            self.report_finished()

    def report_finished(self, result: int = 0) -> None:
        """
        Exit after sharing a draft or explicitly closing the report.

        :param result: Unused Qt dialog result.
        :type result: int
        :return: None.
        :rtype: None
        """

        self.report_closed = True
        self.app.exit(self.exit_code or 1)

    def finish_startup_failure(self) -> int:
        """
        Keep a startup report alive even before the normal event loop.

        :return: Fatal process exit code after the report is dismissed.
        :rtype: int
        """

        self.fatal_error()
        if not self.report_closed:
            self.app.exec()
        return self.exit_code or 1

    def shutdown(
        self, code: int, *, save_preferences: bool, exit_app: bool = True
    ) -> None:
        """
        Clean up once and end the event loop with an explicit exit code.

        :param code: Process exit status.
        :type code: int
        :param save_preferences: Save pending edits only on normal exit.
        :type save_preferences: bool
        :param exit_app: Exit now, or keep the crash report event loop.
        :type exit_app: bool
        :return: None.
        :rtype: None
        """

        if self.stopping:
            return
        self.stopping = True
        self.exit_code = code
        self.heartbeat.stop()
        try:
            self.cleanup(save_preferences)
        except Exception as error:  # noqa: BLE001
            LOGGER.critical(f"Shutdown cleanup failed: {type(error).__name__}")
            self.exit_code = 1
        finally:
            if exit_app:
                self.app.exit(self.exit_code)

    def restore(self) -> None:
        """
        Restore process hooks when the owned event loop has ended.

        :return: None.
        :rtype: None
        """

        self.heartbeat.stop()
        if sys.excepthook == self.exception_hook:
            sys.excepthook = self.original_hook
        if threading.excepthook == self.thread_exception_hook:
            threading.excepthook = self.original_thread_hook
        qInstallMessageHandler(self.original_qt_handler)
        logging.getLogger().removeHandler(self.recent_log)
        self.recent_log.close()
        for signum, handler in self.handlers.items():
            if signal.getsignal(signum) == self.receive_signal:
                signal.signal(signum, handler)
