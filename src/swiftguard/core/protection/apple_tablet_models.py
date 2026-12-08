#!/usr/bin/env python3

"""
protection/apple_tablet_models.py: Apple tablet model identifiers.

This immutable table provides descriptive USB model names only.
Unknown revisions retain the name reported by macOS.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

from collections.abc import Mapping
from types import MappingProxyType

APPLE_TABLET_MODELS: Mapping[str, str] = MappingProxyType(
    {
        "1.1": "iPad",
        "1.2": "iPad 3G",
        "2.1": "iPad 2",
        "2.2": "iPad 2",
        "2.3": "iPad 2",
        "2.4": "iPad 2",
        "2.5": "iPad mini",
        "2.6": "iPad mini",
        "2.7": "iPad mini",
        "3.1": "iPad (3rd generation)",
        "3.2": "iPad (3rd generation)",
        "3.3": "iPad (3rd generation)",
        "3.4": "iPad (4th generation)",
        "3.5": "iPad (4th generation)",
        "3.6": "iPad (4th generation)",
        "4.1": "iPad Air",
        "4.2": "iPad Air",
        "4.3": "iPad Air",
        "4.4": "iPad mini 2",
        "4.5": "iPad mini 2",
        "4.6": "iPad mini 2",
        "4.7": "iPad mini 3",
        "4.8": "iPad mini 3",
        "4.9": "iPad mini 3",
        "5.1": "iPad mini 4",
        "5.2": "iPad mini 4",
        "5.3": "iPad Air 2",
        "5.4": "iPad Air 2",
        "6.3": "iPad Pro 9.7",
        "6.4": "iPad Pro 9.7",
        "6.7": "iPad Pro 12.9",
        "6.8": "iPad Pro 12.9",
        "6.11": "iPad (5th generation)",
        "6.12": "iPad (5th generation)",
        "7.1": "iPad Pro 12.9 (2nd generation)",
        "7.2": "iPad Pro 12.9 (2nd generation)",
        "7.3": "iPad Pro 10.5",
        "7.4": "iPad Pro 10.5",
        "7.5": "iPad (6th generation)",
        "7.6": "iPad (6th generation)",
        "7.11": "iPad (7th generation)",
        "7.12": "iPad (7th generation)",
        "8.1": "iPad Pro 11",
        "8.2": "iPad Pro 11",
        "8.3": "iPad Pro 11",
        "8.4": "iPad Pro 11",
        "8.5": "iPad Pro 12.9 (3rd generation)",
        "8.6": "iPad Pro 12.9 (3rd generation)",
        "8.7": "iPad Pro 12.9 (3rd generation)",
        "8.8": "iPad Pro 12.9 (3rd generation)",
        "8.9": "iPad Pro 11 (2nd generation)",
        "8.10": "iPad Pro 11 (2nd generation)",
        "8.11": "iPad Pro 12.9 (4th generation)",
        "8.12": "iPad Pro 12.9 (4th generation)",
        "11.1": "iPad mini (5th generation)",
        "11.2": "iPad mini (5th generation)",
        "11.3": "iPad Air (3rd generation)",
        "11.4": "iPad Air (3rd generation)",
        "11.6": "iPad (8th generation)",
        "11.7": "iPad (8th generation)",
        "12.1": "iPad (9th generation)",
        "12.2": "iPad (9th generation)",
        "13.1": "iPad Air (4th generation)",
        "13.2": "iPad Air (4th generation)",
        "13.4": "iPad Pro 11 (3rd generation)",
        "13.5": "iPad Pro 11 (3rd generation)",
        "13.6": "iPad Pro 11 (3rd generation)",
        "13.7": "iPad Pro 11 (3rd generation)",
        "13.8": "iPad Pro 12.9 (5th generation)",
        "13.9": "iPad Pro 12.9 (5th generation)",
        "13.10": "iPad Pro 12.9 (5th generation)",
        "13.11": "iPad Pro 12.9 (5th generation)",
        "13.16": "iPad Air (5th generation)",
        "13.17": "iPad Air (5th generation)",
        "13.18": "iPad (10th generation)",
        "13.19": "iPad (10th generation)",
        "14.1": "iPad mini (6th generation)",
        "14.2": "iPad mini (6th generation)",
        "14.3": "iPad Pro 11 (4th generation)",
        "14.4": "iPad Pro 11 (4th generation)",
        "14.5": "iPad Pro 12.9 (6th generation)",
        "14.6": "iPad Pro 12.9 (6th generation)",
        "14.8": "iPad Air 11 (M2)",
        "14.9": "iPad Air 11 (M2)",
        "14.10": "iPad Air 13 (M2)",
        "14.11": "iPad Air 13 (M2)",
        "15.3": "iPad Air 11 (M3)",
        "15.4": "iPad Air 11 (M3)",
        "15.5": "iPad Air 13 (M3)",
        "15.6": "iPad Air 13 (M3)",
        "15.7": "iPad (A16)",
        "15.8": "iPad (A16)",
        "16.1": "iPad mini (A17 Pro)",
        "16.2": "iPad mini (A17 Pro)",
        "16.3": "iPad Pro 11 (M4)",
        "16.4": "iPad Pro 11 (M4)",
        "16.5": "iPad Pro 13 (M4)",
        "16.6": "iPad Pro 13 (M4)",
        "16.8": "iPad Air 11 (M4)",
        "16.9": "iPad Air 11 (M4)",
        "16.10": "iPad Air 13 (M4)",
        "16.11": "iPad Air 13 (M4)",
        "17.1": "iPad Pro 11 (M5)",
        "17.2": "iPad Pro 11 (M5)",
        "17.3": "iPad Pro 13 (M5)",
        "17.4": "iPad Pro 13 (M5)",
        "19.1": "iPad mini (A20 Pro)",
        "19.2": "iPad mini (A20 Pro)",
    }
)
