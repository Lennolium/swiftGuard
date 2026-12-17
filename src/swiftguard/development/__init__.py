#!/usr/bin/env python3

"""
development/__init__.py: Synthetic fixtures for development and tests.
"""

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

from typing import Literal

SimulationKind = Literal["usb", "trusted_usb", "bluetooth", "wifi", "power"]

__all__ = ["SimulationKind"]
