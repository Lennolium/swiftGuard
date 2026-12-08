#!/usr/bin/env python3

"""
protection/apple_mobile_models.py: Apple phone and iPod identifiers.

Immutable tables provide descriptive USB model names only.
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

APPLE_MOBILE_MODELS: Mapping[str, Mapping[str, str]] = MappingProxyType(
    {
        "iphone": MappingProxyType(
            {
                "1.1": "iPhone",
                "1.2": "iPhone 3G",
                "2.1": "iPhone 3GS",
                "3.1": "iPhone 4",
                "3.2": "iPhone 4",
                "3.3": "iPhone 4",
                "4.1": "iPhone 4S",
                "5.1": "iPhone 5",
                "5.2": "iPhone 5",
                "5.3": "iPhone 5c",
                "5.4": "iPhone 5c",
                "6.1": "iPhone 5s",
                "6.2": "iPhone 5s",
                "7.1": "iPhone 6 Plus",
                "7.2": "iPhone 6",
                "8.1": "iPhone 6s",
                "8.2": "iPhone 6s Plus",
                "8.4": "iPhone SE",
                "9.1": "iPhone 7",
                "9.2": "iPhone 7 Plus",
                "9.3": "iPhone 7",
                "9.4": "iPhone 7 Plus",
                "10.1": "iPhone 8",
                "10.2": "iPhone 8 Plus",
                "10.3": "iPhone X",
                "10.4": "iPhone 8",
                "10.5": "iPhone 8 Plus",
                "10.6": "iPhone X",
                "11.2": "iPhone XS",
                "11.4": "iPhone XS Max",
                "11.6": "iPhone XS Max",
                "11.8": "iPhone XR",
                "12.1": "iPhone 11",
                "12.3": "iPhone 11 Pro",
                "12.5": "iPhone 11 Pro Max",
                "12.8": "iPhone SE (2nd generation)",
                "13.1": "iPhone 12 mini",
                "13.2": "iPhone 12",
                "13.3": "iPhone 12 Pro",
                "13.4": "iPhone 12 Pro Max",
                "14.2": "iPhone 13 Pro",
                "14.3": "iPhone 13 Pro Max",
                "14.4": "iPhone 13 mini",
                "14.5": "iPhone 13",
                "14.6": "iPhone SE (3rd generation)",
                "14.7": "iPhone 14",
                "14.8": "iPhone 14 Plus",
                "15.2": "iPhone 14 Pro",
                "15.3": "iPhone 14 Pro Max",
                "15.4": "iPhone 15",
                "15.5": "iPhone 15 Plus",
                "16.1": "iPhone 15 Pro",
                "16.2": "iPhone 15 Pro Max",
                "17.1": "iPhone 16 Pro",
                "17.2": "iPhone 16 Pro Max",
                "17.3": "iPhone 16",
                "17.4": "iPhone 16 Plus",
                "17.5": "iPhone 16e",
                "18.1": "iPhone 17 Pro",
                "18.2": "iPhone 17 Pro Max",
                "18.3": "iPhone 17",
                "18.4": "iPhone Air",
                "18.5": "iPhone 17e",
                "19.2": "iPhone 18 Pro",
                "19.3": "iPhone 18 Pro Max",
                "19.7": "iPhone 18 Pro Max",
                "19.4": "iPhone Duo",
            }
        ),
        "ipod": MappingProxyType(
            {
                "1.1": "iPod touch (1st generation)",
                "2.1": "iPod touch (2nd generation)",
                "3.1": "iPod touch (3rd generation)",
                "4.1": "iPod touch (4th generation)",
                "5.1": "iPod touch (5th generation)",
                "7.1": "iPod touch (6th generation)",
                "9.1": "iPod touch (7th generation)",
            }
        ),
    }
)
