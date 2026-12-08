#!/usr/bin/env python3

"""
protection/response_records.py: Define response records and protocol.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from core.protection.incident import ResponseRequest

Status = Literal[
    "requested",
    "executed",
    "failed",
    "unavailable",
    "simulated",
    "submitted",
    "unknown",
    "skipped",
]
Reason = Literal[
    "pending",
    "confirmed",
    "not_connected",
    "simulation",
    "timeout",
    "adapter_error",
    "superseded",
    "invalid_result",
    "accepted",
    "uncertain",
    "denied",
    "unsupported",
    "log_only",
    "empty_selection",
    "missing_targets",
    "io_error",
    "busy",
    "capacity",
]


@dataclass(frozen=True)
class ResponseResult:
    """
    Separate the immutable requested action from its execution evidence.

    :param request: Original incident and selected response snapshot.
    :type request: ResponseRequest
    :param status: Explicit requested or terminal execution status.
    :type status: Status
    :param reason: Sanitized outcome category, never native error text.
    :type reason: Reason
    :param component: Primary response or separately tracked shredding.
    :type component: Literal["primary", "shred"]
    :param deleted_paths: Confirmed targets, never history text.
    :type deleted_paths: tuple[str, ...]
    """

    request: ResponseRequest
    status: Status
    reason: Reason
    component: Literal["primary", "shred"] = "primary"
    deleted_paths: tuple[str, ...] = ()


class ResponseAdapter(Protocol):
    """
    Define a nonblocking, cancellable local execution boundary.
    """

    def start(
        self,
        request: ResponseRequest,
        completed: Callable[[Status, Reason], None],
    ) -> None:
        """
        Start asynchronously; success requires execution confirmation.

        :param request: Immutable action context.
        :type request: ResponseRequest
        :param completed: One-shot callback, callable from any thread.
        :type completed: Callable[[Status, Reason], None]
        :return: None.
        :rtype: None
        """

    def cancel(self) -> None:
        """
        Retire pending work without waiting or claiming it was undone.

        :return: None.
        :rtype: None
        """


# Keep the original public class paths for representations and pickle.
ResponseResult.__module__ = "core.protection.responses"
ResponseAdapter.__module__ = "core.protection.responses"
