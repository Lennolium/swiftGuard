#!/usr/bin/env python3

"""
scripts/scanner_reports.py: Validate structured scanner reports.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-29"
__status__ = "Development"

import json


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
    text: str, field: str | None = None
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
