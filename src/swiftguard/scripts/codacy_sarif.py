#!/usr/bin/env python3

"""
scripts/codacy_sarif.py: Prepare Codacy SARIF for GitHub code scanning.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-30"
__status__ = "Development"

import argparse
import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any


def _remap_location(
    location: dict[str, Any], artifacts: list[dict[str, Any]], offset: int
) -> None:
    """
    Validate and remap one physical artifact reference.

    :param location: Finding location.
    :param artifacts: Original run artifacts.
    :param offset: Offset within the combined artifact list.
    :return: None.
    :rtype: None
    """

    if set(location) != {"physicalLocation"}:
        raise ValueError("Unsupported SARIF location metadata")
    physical = location["physicalLocation"]
    if set(physical) != {"artifactLocation", "region"}:
        raise ValueError("Unsupported physical location")
    reference = physical["artifactLocation"]
    index = reference["index"]
    if (
        isinstance(index, bool)
        or not isinstance(index, int)
        or not 0 <= index < len(artifacts)
        or reference["uri"] != artifacts[index]["location"]["uri"]
    ):
        raise ValueError("Invalid SARIF artifact reference")
    reference["index"] = index + offset


def _remap_result(
    result: dict[str, Any], artifacts: list[dict[str, Any]], offset: int
) -> tuple[dict[str, Any], str]:
    """
    Preserve a finding while remapping its artifact references.

    :param result: Codacy finding.
    :param artifacts: Original run artifacts.
    :param offset: Offset within the combined artifact list.
    :return: Remapped finding and primary URI.
    :rtype: tuple[dict[str, Any], str]
    """

    item = copy.deepcopy(result)
    if set(item) - {
        "ruleIndex",
        "ruleId",
        "message",
        "level",
        "locations",
        "partialFingerprints",
    }:
        raise ValueError("Unsupported SARIF result metadata")
    # GitHub must calculate its own line hash from source.
    if "partialFingerprints" in item:
        item["partialFingerprints"].pop("primaryLocationLineHash", None)
    locations = item["locations"]
    if not locations:
        raise ValueError("SARIF result has no location")
    uri = locations[0]["physicalLocation"]["artifactLocation"]["uri"]
    for location in locations:
        _remap_location(location, artifacts, offset)
    return item, uri


def _validate_metadata(name: str, runs: list[dict[str, Any]]) -> None:
    """
    Reject incompatible scanner metadata before combining runs.

    :param name: Scanner name.
    :param runs: Original runs.
    :return: None.
    :rtype: None
    """

    first = runs[0]
    if any(
        run["tool"] != first["tool"]
        or run["invocations"] != first["invocations"]
        for run in runs
    ):
        raise ValueError(f"Inconsistent SARIF metadata for {name}")


def _merge_runs(
    name: str, runs: list[dict[str, Any]], slug: str
) -> list[dict[str, Any]]:
    """
    Combine one scanner's runs and partition its findings.

    :param name: Scanner name.
    :param runs: Original runs.
    :param slug: Stable category name.
    :return: Combined scanner runs.
    :rtype: list[dict[str, Any]]
    """

    first = runs[0]
    _validate_metadata(name, runs)
    shards = 4 if name == "Prospector (reported by Codacy)" else 1
    combined = []
    for shard in range(shards):
        entry = copy.deepcopy(first)
        entry["artifacts"] = []
        entry["results"] = []
        entry["automationDetails"] = {"id": f"codacy/{slug}/{shard}/"}
        combined.append(entry)
    for run in runs:
        offset = len(combined[0]["artifacts"])
        for entry in combined:
            entry["artifacts"].extend(copy.deepcopy(run["artifacts"]))
        for result in run["results"]:
            item, uri = _remap_result(result, run["artifacts"], offset)
            shard = (
                int.from_bytes(
                    hashlib.sha256(uri.encode("utf-8")).digest()[:8], "big"
                )
                % shards
            )
            combined[shard]["results"].append(item)
    if any(len(entry["results"]) > 5000 for entry in combined):
        raise ValueError(f"SARIF category exceeds GitHub limit: {name}")
    return combined


def _group_runs(report: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """
    Validate and group the original Codacy scanner runs.

    :param report: Codacy SARIF report.
    :return: Runs grouped by tool name.
    :rtype: dict[str, list[dict[str, Any]]]
    """

    if report.get("version") != "2.1.0" or not report.get("runs"):
        raise ValueError("Invalid or empty SARIF report")
    groups: dict[str, list[dict[str, Any]]] = {}
    for run in report["runs"]:
        if set(run) != {"tool", "artifacts", "results", "invocations"}:
            raise ValueError("Unexpected SARIF run structure")
        driver = run["tool"]["driver"]
        if set(run["tool"]) != {"driver"} or driver.get("rules") != []:
            raise ValueError("Unsupported SARIF tool metadata")
        groups.setdefault(driver["name"], []).append(run)
    return groups


def prepare(report: dict[str, Any]) -> dict[str, Any]:
    """
    Combine compatible tool runs with stable, bounded categories.

    :param report: Codacy SARIF report.
    :return: SARIF report accepted by GitHub code scanning.
    :rtype: dict[str, Any]
    """

    groups = _group_runs(report)
    output = copy.deepcopy(report)
    output["runs"] = []
    categories: set[str] = set()
    for name in sorted(groups):
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if not slug or slug in categories:
            raise ValueError(f"Ambiguous SARIF tool name: {name}")
        categories.add(slug)
        output["runs"].extend(_merge_runs(name, groups[name], slug))
    if len(output["runs"]) > 20:
        raise ValueError("SARIF exceeds GitHub's 20-run upload limit")
    return output


def main() -> None:
    """
    Prepare the Codacy report for GitHub upload.

    :return: None.
    :rtype: None
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = json.loads(args.input.read_text(encoding="utf-8"))
    prepared = prepare(report)
    args.output.write_text(json.dumps(prepared), encoding="utf-8")


if __name__ == "__main__":
    main()
