#!/usr/bin/env python3

"""
protection/usb_names.py: Resolve descriptive USB names.

Model identifiers are descriptive metadata, never authentication.
References: https://iosref.com/hardware-strings and
https://gist.github.com/adamawolf/3048717
Unknown revisions retain the name reported by macOS.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-29"
__status__ = "Development"

import re

APPLE_MODELS: dict[str, dict[str, str]] = {
    "iphone": {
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
    },
    "ipod": {
        "1.1": "iPod touch (1st generation)",
        "2.1": "iPod touch (2nd generation)",
        "3.1": "iPod touch (3rd generation)",
        "4.1": "iPod touch (4th generation)",
        "5.1": "iPod touch (5th generation)",
        "7.1": "iPod touch (6th generation)",
        "9.1": "iPod touch (7th generation)",
    },
    "ipad": {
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
    },
    "watch": {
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
    },
}


def usb_display_name(
    name: str, manufacturer: str, vendor: str, revision: str = ""
) -> str:
    """
    Resolve Apple revisions and prefix a nonduplicate manufacturer.

    :param name: Original profiler product name.
    :type name: str
    :param manufacturer: Optional device-supplied manufacturer.
    :type manufacturer: str
    :param vendor: Normalized USB vendor identifier.
    :type vendor: str
    :param revision: Optional profiler bcd_device string, never a float.
    :type revision: str
    :return: Descriptive name without port identifiers.
    :rtype: str
    """

    family = name.casefold().strip()
    family = {"ipod touch": "ipod", "apple watch": "watch"}.get(family, family)
    if vendor.lower().removeprefix("0x") in ("05ac", "apple_vendor_id"):
        match = re.fullmatch(r"(\d{1,2})\.(\d{1,2})", revision.strip())
        if match:
            key = f"{int(match[1])}.{int(match[2])}"
            name = APPLE_MODELS.get(family, {}).get(key, name)
    manufacturer = manufacturer.strip()
    if (
        not manufacturer
        or name.casefold().startswith(manufacturer.casefold())
        or (
            manufacturer.casefold() in ("apple", "apple inc.", "apple inc")
            and name.casefold().startswith(
                ("iphone", "ipad", "ipod", "apple watch")
            )
        )
    ):
        return name
    return f"{manufacturer} {name}".strip()
