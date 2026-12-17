#!/usr/bin/env python3

"""
scripts/scanner_reports.py: Validate structured scanner reports.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import json
from typing import TypeGuard

JSONValue = (
    str
    | int
    | float
    | bool
    | None
    | list["JSONValue"]
    | dict[str, "JSONValue"]
)
JSONObject = dict[str, JSONValue]


def _is_json(value: object) -> TypeGuard[JSONValue]:
    """
    Check JSON values without allowing arbitrary Python objects.

    :param value: Untrusted decoded value.
    :type value: object
    :return: Whether every nested value is representable as JSON.
    :rtype: bool
    """

    if value is None or isinstance(value, (str, int, float, bool)):
        return True
    if isinstance(value, list):
        return all(_is_json(item) for item in value)
    if isinstance(value, dict):
        return all(
            isinstance(key, str) and _is_json(item)
            for key, item in value.items()
        )
    return False


def json_object(value: object) -> JSONObject:
    """
    Require a string-keyed JSON object, preserving unknown fields.

    :param value: Decoded report or nested object.
    :type value: object
    :return: Validated object.
    :rtype: JSONObject
    :raises ValueError: The value is not a JSON object.
    """

    if not _is_json(value) or not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def json_array(value: JSONValue) -> list[JSONValue]:
    """
    Require an array rather than iterating a string or object.

    :param value: Decoded array field.
    :type value: JSONValue
    :return: Validated array.
    :rtype: list[JSONValue]
    :raises TypeError: The field is not an array.
    """

    if not isinstance(value, list):
        raise TypeError("Expected a JSON array")
    return value


def json_string(value: JSONValue) -> str:
    """
    Require a string without coercing other JSON values.

    :param value: Decoded string field.
    :type value: JSONValue
    :return: Validated string.
    :rtype: str
    :raises TypeError: The field is not a string.
    """

    if not isinstance(value, str):
        raise TypeError("Expected a JSON string")
    return value


def finding_array(value: object) -> list[dict[str, object]]:
    """
    Validate structured findings without accepting malformed reports.

    :param value: Decoded scanner finding array.
    :type value: object
    :return: Validated finding objects.
    :rtype: list[dict[str, object]]
    :raises ValueError: A report does not contain finding objects.
    """

    if not isinstance(value, list) or not all(
        isinstance(item, dict) for item in value
    ):
        raise ValueError("Scanner report must contain a finding array")
    return value


def json_findings(
    text: str,
    field: str | None = None,
) -> list[dict[str, object]]:
    """
    Reject scanner errors instead of implying a successful clean scan.

    :param text: Scanner JSON output.
    :type text: str
    :param field: Finding field, or None for a root array.
    :type field: str or None
    :return: Validated findings.
    :rtype: list[dict[str, object]]
    :raises ValueError: The report contains scanner errors.
    """

    report = json.loads(text)
    if field is not None:
        if not isinstance(report, dict) or report.get("errors"):
            raise ValueError("Scanner report contains errors")
        report = report[field]
    return finding_array(report)
