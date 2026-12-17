#!/usr/bin/env python3

"""
support/timing.py: Advance injected incident time without real waits.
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
from core.protection.incident import IncidentLifecycle
from core.protection.model import ProtectionModel


class Clock:
    """
    Supply controllable monotonic seconds for lifecycle tests.
    """

    def __init__(
        self,
        now: float = 0.0,
    ) -> None:
        """
        Capture an initial timestamp without altering wall time.

        :param now: Initial monotonic seconds.
        :type now: float
        :return: None.
        :rtype: None
        """

        self.now = now

    def __call__(self) -> float:
        """
        Read the injected monotonic time.

        :return: Current seconds.
        :rtype: float
        """

        return self.now


def advance_countdown(
    owner: ProtectionModel | IncidentLifecycle,
    seconds: float = 1.0,
) -> None:
    """
    Advance the lifecycle clock seam and deliver a delayed timer wakeup.

    :param owner: Model or standalone lifecycle under test.
    :type owner: ProtectionModel or IncidentLifecycle
    :param seconds: Elapsed monotonic seconds.
    :type seconds: float
    :return: None.
    :rtype: None
    """

    lifecycle = (
        owner.incidents if isinstance(owner, ProtectionModel) else owner
    )
    if not isinstance(lifecycle._clock, Clock):
        lifecycle._clock = Clock(lifecycle._clock())
    lifecycle._clock.now += seconds
    lifecycle.tick()
