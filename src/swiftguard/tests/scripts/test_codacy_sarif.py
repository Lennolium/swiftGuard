#!/usr/bin/env python3

"""
scripts/test_codacy_sarif.py: Verify Codacy SARIF preparation.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.codacy_sarif import prepare
from scripts.scanner_reports import (
    JSONObject,
    JSONValue,
    json_array,
    json_object,
    json_string,
)
from tests import PROJECT_ROOT


def fixture(
    name: str,
    paths: list[str],
) -> JSONObject:
    """
    Create a Codacy-shaped run with indexed artifact references.

    :param name: Scanner name.
    :param paths: Findings' file paths.
    :return: SARIF run.
    :rtype: JSONObject
    """

    return {
        "tool": {"driver": {"name": name, "rules": []}},
        "invocations": [{"executionSuccessful": True}],
        "artifacts": [{"location": {"uri": path}} for path in paths],
        "results": [
            {
                "ruleId": "fixture",
                "message": {"text": path},
                "partialFingerprints": {
                    "primaryLocationLineHash": "codacy-hash",
                    "otherFingerprint": "preserved",
                },
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"index": index, "uri": path},
                            "region": {"startLine": 1},
                        }
                    }
                ],
            }
            for index, path in enumerate(paths)
        ],
    }


class CodacySarifTests(unittest.TestCase):
    """
    Preserve findings while combining and partitioning scanner runs.
    """

    def test_codacy_rule_index_sentinel_preserves_findings(self) -> None:
        """
        Replace Codacy's absent-rule index with its existing rule ID.

        :return: None.
        :rtype: None
        """

        run = fixture("Scanner", ["test.py"])
        result = json_object(json_array(run["results"])[0])
        result["ruleIndex"] = -1
        original = copy.deepcopy(run)
        prepared = prepare({"version": "2.1.0", "runs": [run]})
        output = json_object(json_array(prepared["runs"])[0])
        finding = json_object(json_array(output["results"])[0])
        expected = copy.deepcopy(result)
        del expected["ruleIndex"]
        json_object(expected["partialFingerprints"]).pop(
            "primaryLocationLineHash"
        )
        self.assertEqual(finding, expected)
        self.assertEqual(run, original)

    def test_invalid_rule_references_are_rejected(self) -> None:
        """
        Reject indices without rule descriptors or a usable rule ID.

        :return: None.
        :rtype: None
        """

        for index in (True, False, None, "-1", -1.0, -2, 0, 1):
            with self.subTest(index=index):
                run = fixture("Scanner", ["test.py"])
                json_object(json_array(run["results"])[0])["ruleIndex"] = index
                with self.assertRaises(ValueError):
                    prepare({"version": "2.1.0", "runs": [run]})
        for rule_id in (None, ""):
            with self.subTest(rule_id=rule_id):
                run = fixture("Scanner", ["test.py"])
                result = json_object(json_array(run["results"])[0])
                result["ruleIndex"] = -1
                if rule_id is None:
                    del result["ruleId"]
                else:
                    result["ruleId"] = rule_id
                with self.assertRaises(ValueError):
                    prepare({"version": "2.1.0", "runs": [run]})

    def test_runs_are_stable_and_references_are_valid(self) -> None:
        """
        Preserve findings and categories even when input order changes.

        :return: None.
        :rtype: None
        """

        runs = [
            fixture("Scanner", ["one.py"]),
            fixture("Scanner", ["two.py"]),
            fixture(
                "Prospector (reported by Codacy)",
                [f"file-{index}.py" for index in range(80)],
            ),
        ]
        report: JSONObject = {"version": "2.1.0", "runs": list(runs)}
        original = copy.deepcopy(report)
        prepared = prepare(report)
        self.assertEqual(report, original)
        reversed_report = prepare({"version": "2.1.0", "runs": runs[::-1]})

        def contents(data: JSONObject) -> dict[str, set[str]]:
            """
            Extract findings and validate artifact references.

            :param data: Prepared report.
            :return: Paths for each category.
            :rtype: dict[str, set[str]]
            """

            found: dict[str, set[str]] = {}
            for value in json_array(data["runs"]):
                run = json_object(value)
                category = json_string(
                    json_object(run["automationDetails"])["id"]
                )
                self.assertNotIn(category, found)
                found[category] = set()
                artifacts = [
                    json_object(value)
                    for value in json_array(run["artifacts"])
                ]
                for value in json_array(run["results"]):
                    result = json_object(value)
                    self.assertEqual(
                        result["partialFingerprints"],
                        {"otherFingerprint": "preserved"},
                    )
                    location = json_object(json_array(result["locations"])[0])
                    physical = json_object(location["physicalLocation"])
                    reference = json_object(physical["artifactLocation"])
                    index = reference["index"]
                    assert isinstance(index, int)
                    self.assertEqual(
                        json_object(artifacts[index]["location"])["uri"],
                        reference["uri"],
                    )
                    found[category].add(json_string(reference["uri"]))
            return found

        self.assertEqual(contents(prepared), contents(reversed_report))
        self.assertEqual(
            sum(
                len(json_array(json_object(run)["results"]))
                for run in json_array(prepared["runs"])
            ),
            82,
        )
        self.assertEqual(len(json_array(prepared["runs"])), 5)

    def test_invalid_or_unrepresentable_reports_fail(self) -> None:
        """
        Refuse unsupported metadata and unrepresentable findings.

        :return: None.
        :rtype: None
        """

        for failure in ("metadata", "index", "limit"):
            run = fixture("Scanner", ["test.py"])
            result = json_object(json_array(run["results"])[0])
            location = json_object(json_array(result["locations"])[0])
            physical = json_object(location["physicalLocation"])
            reference = json_object(physical["artifactLocation"])
            if failure == "metadata":
                run["addresses"] = []
            elif failure == "index":
                reference["index"] = 10
            else:
                run["results"] = [copy.deepcopy(result)] * 5001
            with self.assertRaises(ValueError):
                prepare({"version": "2.1.0", "runs": [run]})

    def test_malformed_field_types_are_rejected(self) -> None:
        """
        Reject wrong JSON shapes before remapping scanner findings.

        :return: None.
        :rtype: None
        """

        paths: tuple[tuple[str | int, ...], ...] = (
            ("runs",),
            ("runs", 0),
            ("runs", 0, "tool"),
            ("runs", 0, "tool", "driver", "name"),
            ("runs", 0, "artifacts"),
            ("runs", 0, "artifacts", 0, "location", "uri"),
            ("runs", 0, "invocations"),
            ("runs", 0, "results"),
            ("runs", 0, "results", 0, "locations"),
            ("runs", 0, "results", 0, "partialFingerprints"),
            (
                "runs",
                0,
                "results",
                0,
                "locations",
                0,
                "physicalLocation",
                "artifactLocation",
                "uri",
            ),
        )
        for path in paths:
            for invalid in (None, True, 7):
                with self.subTest(path=path, invalid=invalid):
                    report: JSONObject = {
                        "version": "2.1.0",
                        "runs": [fixture("Scanner", ["test.py"])],
                    }
                    target: JSONValue = report
                    for key in path[:-1]:
                        target = (
                            json_array(target)[key]
                            if isinstance(key, int)
                            else json_object(target)[key]
                        )
                    key = path[-1]
                    if isinstance(key, int):
                        json_array(target)[key] = invalid
                    else:
                        json_object(target)[key] = invalid
                    with self.assertRaises((ValueError, TypeError)):
                        prepare(report)
        with self.assertRaises(ValueError):
            prepare({"version": "2.1.0", "runs": [object()]})

    def test_cli_preserves_additional_metadata(self) -> None:
        """
        Exercise the CI entry point and preserve unmodified metadata.

        :return: None.
        :rtype: None
        """

        report: JSONObject = {
            "version": "2.1.0",
            "$schema": "fixture-schema",
            "runs": [fixture("Scanner", ["test.py"])],
        }
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / "in", Path(directory) / "out"
            source.write_text(json.dumps(report))
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scripts.codacy_sarif",
                    str(source),
                    str(output),
                ],
                cwd=PROJECT_ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(json.loads(output.read_text()), prepare(report))


if __name__ == "__main__":
    unittest.main()
