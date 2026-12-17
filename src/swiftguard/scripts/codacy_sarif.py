#!/usr/bin/env python3

"""
scripts/codacy_sarif.py: Prepare Codacy SARIF for GitHub code scanning.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import argparse
import copy
import hashlib
import json
import re
from pathlib import Path

from scripts.scanner_reports import (
    JSONObject,
    JSONValue,
    json_array,
    json_object,
    json_string,
)


def _remap_location(
    location: JSONObject,
    artifacts: list[JSONObject],
    offset: int,
) -> str:
    """
    Validate and remap one physical artifact reference.

    :param location: Finding location.
    :param artifacts: Original run artifacts.
    :param offset: Offset within the combined artifact list.
    :return: Validated artifact URI.
    :rtype: str
    """

    if set(location) != {"physicalLocation"}:
        raise ValueError("Unsupported SARIF location metadata")
    physical = json_object(location["physicalLocation"])
    if set(physical) != {"artifactLocation", "region"}:
        raise ValueError("Unsupported physical location")
    json_object(physical["region"])
    reference = json_object(physical["artifactLocation"])
    index = reference["index"]
    uri = json_string(reference["uri"])
    if (
        isinstance(index, bool)
        or not isinstance(index, int)
        or not 0 <= index < len(artifacts)
        or uri != json_object(artifacts[index]["location"])["uri"]
    ):
        raise ValueError("Invalid SARIF artifact reference")
    reference["index"] = index + offset
    return uri


def _remap_result(
    result: JSONObject,
    artifacts: list[JSONObject],
    offset: int,
) -> tuple[JSONObject, str]:
    """
    Preserve a finding while remapping its artifact references.

    :param result: Codacy finding.
    :param artifacts: Original run artifacts.
    :param offset: Offset within the combined artifact list.
    :return: Remapped finding and primary URI.
    :rtype: tuple[JSONObject, str]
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
        fingerprints = json_object(item["partialFingerprints"])
        for value in fingerprints.values():
            json_string(value)
        fingerprints.pop("primaryLocationLineHash", None)
    if "ruleId" in item:
        json_string(item["ruleId"])
    if "level" in item:
        json_string(item["level"])
    if "ruleIndex" in item:
        rule_index = item["ruleIndex"]
        if (
            isinstance(rule_index, bool)
            or not isinstance(rule_index, int)
            or rule_index != -1
            or not item.get("ruleId")
        ):
            raise ValueError("Invalid SARIF rule index")
        # Codacy uses -1 when only ruleId identifies the rule.
        del item["ruleIndex"]
    json_object(item["message"])
    locations = json_array(item["locations"])
    if not locations:
        raise ValueError("SARIF result has no location")
    uris = [
        _remap_location(json_object(location), artifacts, offset)
        for location in locations
    ]
    return item, uris[0]


def _validate_metadata(
    name: str,
    runs: list[JSONObject],
) -> None:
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
    name: str,
    runs: list[JSONObject],
    slug: str,
) -> list[JSONObject]:
    """
    Combine one scanner's runs and partition its findings.

    :param name: Scanner name.
    :param runs: Original runs.
    :param slug: Stable category name.
    :return: Combined scanner runs.
    :rtype: list[JSONObject]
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
        offset = len(json_array(combined[0]["artifacts"]))
        artifacts = [
            json_object(artifact) for artifact in json_array(run["artifacts"])
        ]
        for entry in combined:
            json_array(entry["artifacts"]).extend(copy.deepcopy(artifacts))
        for result in json_array(run["results"]):
            item, uri = _remap_result(json_object(result), artifacts, offset)
            shard = (
                int.from_bytes(
                    hashlib.sha256(uri.encode("utf-8")).digest()[:8], "big"
                )
                % shards
            )
            json_array(combined[shard]["results"]).append(item)
    if any(len(json_array(entry["results"])) > 5000 for entry in combined):
        raise ValueError(f"SARIF category exceeds GitHub limit: {name}")
    return combined


def _group_runs(report: JSONObject) -> dict[str, list[JSONObject]]:
    """
    Validate and group the original Codacy scanner runs.

    :param report: Codacy SARIF report.
    :return: Runs grouped by tool name.
    :rtype: dict[str, list[JSONObject]]
    """

    if report.get("version") != "2.1.0" or not report.get("runs"):
        raise ValueError("Invalid or empty SARIF report")
    groups: dict[str, list[JSONObject]] = {}
    for value in json_array(report["runs"]):
        run = json_object(value)
        if set(run) != {"tool", "artifacts", "results", "invocations"}:
            raise ValueError("Unexpected SARIF run structure")
        tool = json_object(run["tool"])
        driver = json_object(tool["driver"])
        if set(tool) != {"driver"} or driver.get("rules") != []:
            raise ValueError("Unsupported SARIF tool metadata")
        for invocation in json_array(run["invocations"]):
            json_object(invocation)
        for artifact in json_array(run["artifacts"]):
            location = json_object(json_object(artifact)["location"])
            json_string(location["uri"])
        json_array(run["results"])
        groups.setdefault(json_string(driver["name"]), []).append(run)
    return groups


def prepare(report: object) -> JSONObject:
    """
    Combine compatible tool runs with stable, bounded categories.

    :param report: Codacy SARIF report.
    :return: SARIF report accepted by GitHub code scanning.
    :rtype: JSONObject
    """

    document = json_object(report)
    groups = _group_runs(document)
    output = copy.deepcopy(document)
    output_runs: list[JSONValue] = []
    output["runs"] = output_runs
    categories: set[str] = set()
    for name in sorted(groups):
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if not slug or slug in categories:
            raise ValueError(f"Ambiguous SARIF tool name: {name}")
        categories.add(slug)
        output_runs.extend(_merge_runs(name, groups[name], slug))
    if len(output_runs) > 20:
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
