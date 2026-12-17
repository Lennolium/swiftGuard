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
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import re

from .apple_mobile_models import APPLE_MOBILE_MODELS as _APPLE_MOBILE_MODELS
from .apple_tablet_models import APPLE_TABLET_MODELS as _APPLE_TABLET_MODELS
from .apple_watch_models import APPLE_WATCH_MODELS as _APPLE_WATCH_MODELS

APPLE_MODELS: dict[str, dict[str, str]] = {
    "iphone": dict(_APPLE_MOBILE_MODELS["iphone"]),
    "ipod": dict(_APPLE_MOBILE_MODELS["ipod"]),
    "ipad": dict(_APPLE_TABLET_MODELS),
    "watch": dict(_APPLE_WATCH_MODELS),
}


def usb_display_name(
    name: str,
    manufacturer: str,
    vendor: str,
    revision: str = "",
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
