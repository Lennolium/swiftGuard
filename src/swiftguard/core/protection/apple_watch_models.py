#!/usr/bin/env python3

"""
protection/apple_watch_models.py: Apple Watch model identifiers.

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

APPLE_WATCH_MODELS: Mapping[str, str] = MappingProxyType(
    {
        "1.1": "Apple Watch 38",
        "1.2": "Apple Watch 42",
        "2.6": "Apple Watch Series 1 38",
        "2.7": "Apple Watch Series 1 42",
        "2.3": "Apple Watch Series 2 38",
        "2.4": "Apple Watch Series 2 42",
        "3.1": "Apple Watch Series 3 38 (Cellular)",
        "3.2": "Apple Watch Series 3 42 (Cellular)",
        "3.3": "Apple Watch Series 3 38",
        "3.4": "Apple Watch Series 3 42",
        "4.1": "Apple Watch Series 4 40",
        "4.2": "Apple Watch Series 4 44",
        "4.3": "Apple Watch Series 4 40 (Cellular)",
        "4.4": "Apple Watch Series 4 44 (Cellular)",
        "5.1": "Apple Watch Series 5 40",
        "5.2": "Apple Watch Series 5 44",
        "5.3": "Apple Watch Series 5 40 (Cellular)",
        "5.4": "Apple Watch Series 5 44 (Cellular)",
        "5.9": "Apple Watch SE 40",
        "5.10": "Apple Watch SE 44",
        "5.11": "Apple Watch SE 40 (Cellular)",
        "5.12": "Apple Watch SE 44 (Cellular)",
        "6.1": "Apple Watch Series 6 40",
        "6.2": "Apple Watch Series 6 44",
        "6.3": "Apple Watch Series 6 40 (Cellular)",
        "6.4": "Apple Watch Series 6 44 (Cellular)",
        "6.6": "Apple Watch Series 7 41",
        "6.7": "Apple Watch Series 7 45",
        "6.8": "Apple Watch Series 7 41 (Cellular)",
        "6.9": "Apple Watch Series 7 45 (Cellular)",
        "6.10": "Apple Watch SE (2nd generation) 40",
        "6.11": "Apple Watch SE (2nd generation) 44",
        "6.12": "Apple Watch SE (2nd generation) 40 (Cellular)",
        "6.13": "Apple Watch SE (2nd generation) 44 (Cellular)",
        "6.14": "Apple Watch Series 8 41",
        "6.15": "Apple Watch Series 8 45",
        "6.16": "Apple Watch Series 8 41 (Cellular)",
        "6.17": "Apple Watch Series 8 45 (Cellular)",
        "6.18": "Apple Watch Ultra",
        "7.1": "Apple Watch Series 9 41",
        "7.2": "Apple Watch Series 9 45",
        "7.3": "Apple Watch Series 9 41 (Cellular)",
        "7.4": "Apple Watch Series 9 45 (Cellular)",
        "7.5": "Apple Watch Ultra 2",
        "7.8": "Apple Watch Series 10",
        "7.9": "Apple Watch Series 10",
        "7.10": "Apple Watch Series 10",
        "7.11": "Apple Watch Series 10",
        "7.12": "Apple Watch Ultra 3",
        "7.13": "Apple Watch SE (3rd generation)",
        "7.14": "Apple Watch SE (3rd generation)",
        "7.15": "Apple Watch SE (3rd generation)",
        "7.16": "Apple Watch SE (3rd generation)",
        "7.17": "Apple Watch Series 11",
        "7.18": "Apple Watch Series 11",
        "7.19": "Apple Watch Series 11",
        "7.20": "Apple Watch Series 11",
        "8.1": "Apple Watch Ultra 4",
        "8.2": "Apple Watch Series 12",
        "8.3": "Apple Watch Series 12",
        "8.4": "Apple Watch Series 12",
        "8.5": "Apple Watch Series 12",
    }
)
