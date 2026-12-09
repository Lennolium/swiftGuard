#!/usr/bin/env python3

"""
platform/integrity_response.py: Request sleep on proven config loss.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import logging
from uuid import uuid4

from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from core.platform.helper import (
    STATUS_TIMEOUT_SECONDS,
    response_outcome,
    validated_health,
)
from core.platform.helper_client import (
    HelperClient,
    ProtocolError,
    UncertainOutcome,
)
from core.platform.helper_identity import compiled_application

LOGGER = logging.getLogger(__name__)


async def request_integrity_sleep() -> str:
    """
    Authenticate independently of settings and request only HIBERNATE.

    :return: Submitted, unconfirmed, unavailable or failed outcome.
    :rtype: str
    """

    if not compiled_application():
        LOGGER.error("Integrity sleep unavailable outside production app")
        return "unavailable"
    client = HelperClient()
    dispatched = False
    try:
        await client.connect()
        health = validated_health(
            await client.request("STATUS", timeout=STATUS_TIMEOUT_SECONDS)
        )
        if not health.hibernate:
            LOGGER.error("Integrity sleep denied by helper policy")
            return "unavailable"
        dispatched = True
        response = await client.request(
            "HIBERNATE", request_id=uuid4().hex, timeout=20
        )
        outcome, _reason = response_outcome(response)
        LOGGER.warning(f"Integrity sleep response: outcome={outcome}")
        if outcome == "submitted":
            return "submitted"
        if outcome == "unavailable":
            return "unavailable"
        return "unconfirmed" if outcome == "unknown" else "failed"
    except UncertainOutcome:
        LOGGER.error("Integrity sleep outcome unknown; never replaying")
        return "unconfirmed"
    except (OSError, ValueError, ProtocolError, EOFError) as error:
        LOGGER.error(
            f"Integrity sleep failed: {type(error).__name__}; "
            "no_automatic_replay=True"
        )
        return "unconfirmed" if dispatched else "unavailable"
    finally:
        client.close()


class IntegritySleepSignals(QObject):
    """
    Deliver the worker result without retaining or touching its dialog.
    """

    finished = Signal(str)


class IntegritySleepTask(QRunnable):
    """
    Own one bounded emergency request outside the GUI event loop.
    """

    def __init__(self) -> None:
        """
        Prepare inert work with no settings or configurable actions.

        :return: None.
        :rtype: None
        """

        super().__init__()
        self.signals = IntegritySleepSignals()

    @Slot()
    def run(self) -> None:
        """
        Perform one authenticated attempt and publish its outcome.

        :return: None.
        :rtype: None
        """

        import asyncio

        try:
            result = asyncio.run(
                asyncio.wait_for(request_integrity_sleep(), timeout=30)
            )
        except Exception as error:  # noqa: BLE001
            # Report unexpected failures rather than losing results.
            LOGGER.error(
                f"Integrity sleep worker failed: {type(error).__name__}; "
                "no_automatic_replay=True"
            )
            result = "unconfirmed"
        self.signals.finished.emit(result)
