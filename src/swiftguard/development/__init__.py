#!/usr/bin/env python3

"""
development/__init__.py: Synthetic fixtures for development and tests.
"""

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
from typing import Literal

SimulationKind = Literal["usb", "trusted_usb", "bluetooth", "wifi", "power"]

__all__ = ["SimulationKind"]
