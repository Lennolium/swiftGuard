#!/usr/bin/env python3

"""
protection/response_preview.py: Provide an inert local response adapter.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer

from core.protection.incident import ResponseRequest
from core.protection.response_records import Reason, Status


class PreviewResponseAdapter(QObject):
    """
    Report simulations or an unconnected backend without OS actions.
    """

    def __init__(
        self,
        parent: QObject | None = None,
    ) -> None:
        """
        Own a cancellable zero-delay callback.

        :param parent: Optional lifetime owner.
        :type parent: QObject or None
        :return: None.
        :rtype: None
        """

        super().__init__(parent)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._finish)
        self._pending: (
            tuple[ResponseRequest, Callable[[Status, Reason], None]] | None
        ) = None

    def start(
        self,
        request: ResponseRequest,
        completed: Callable[[Status, Reason], None],
    ) -> None:
        """
        Schedule an explicit non-execution result.

        :param request: Immutable action context.
        :type request: ResponseRequest
        :param completed: Callback receiving the placeholder outcome.
        :type completed: Callable[[Status, Reason], None]
        :return: None.
        :rtype: None
        """

        self._pending = request, completed
        self.timer.start(0)

    def _finish(self) -> None:
        """
        Deliver simulation or unavailable, never executed.

        :return: None.
        :rtype: None
        """

        pending, self._pending = self._pending, None
        if pending is not None:
            request, completed = pending
            completed(
                "simulated" if request.incident.simulation else "unavailable",
                "simulation"
                if request.incident.simulation
                else "not_connected",
            )

    def cancel(self) -> None:
        """
        Drop the callback without a nested event loop or process wait.

        :return: None.
        :rtype: None
        """

        self.timer.stop()
        self._pending = None


# Keep the original public class path for introspection.
PreviewResponseAdapter.__module__ = "core.protection.responses"
