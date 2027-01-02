#!/usr/bin/env python3

"""
protection/profiler_fields.py: Validate profiler text and identifiers.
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


def text(
    record: dict[str, object],
    key: str,
    *,
    required: bool = True,
) -> str:
    """
    Read a profiler string without inventing missing device identities.

    :param record: Device dictionary decoded from the property list.
    :type record: dict[str, object]
    :param key: Profiler field name.
    :type key: str
    :param required: Whether a nonempty field is required.
    :type required: bool
    :return: Trimmed field, or an empty optional field.
    :rtype: str
    :raises ValueError: If a required or supplied field is invalid.
    """

    value = record.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f"Invalid USB field: {key}")
    return value.strip()


def identifier(
    record: dict[str, object],
    key: str,
) -> str:
    """
    Normalize hexadecimal model identifiers like the legacy monitor.

    :param record: Profiler properties.
    :type record: dict[str, object]
    :param key: Optional model identifier property.
    :type key: str
    :return: Lowercase hexadecimal digits or original nonhex identifier.
    :rtype: str
    """

    value = text(record, key, required=False)
    match = re.search(r"(?<![0-9A-Za-z_])0[xX]([0-9a-fA-F]{4})(?![0-9A-Za-z])", value)
    return match[1].lower() if match else value
