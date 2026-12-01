#!/usr/bin/env python3

"""
scripts/test_codacy_sarif.py: Verify Codacy SARIF preparation.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.36"
__date__ = "2026-12-01"
__status__ = "Development"

import copy
import unittest
from typing import Any

from scripts.codacy_sarif import prepare


def fixture(name: str, paths: list[str]) -> dict[str, Any]:
    """
    Create a Codacy-shaped run with indexed artifact references.

    :param name: Scanner name.
    :param paths: Findings' file paths.
    :return: SARIF run.
    :rtype: dict[str, Any]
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
        report = {"version": "2.1.0", "runs": runs}
        original = copy.deepcopy(report)
        prepared = prepare(report)
        self.assertEqual(report, original)
        reversed_report = prepare({"version": "2.1.0", "runs": runs[::-1]})

        def contents(data: dict[str, Any]) -> dict[str, set[str]]:
            """
            Extract findings and validate artifact references.

            :param data: Prepared report.
            :return: Paths for each category.
            :rtype: dict[str, set[str]]
            """

            found = {}
            for run in data["runs"]:
                category = run["automationDetails"]["id"]
                self.assertNotIn(category, found)
                found[category] = set()
                for result in run["results"]:
                    self.assertEqual(
                        result["partialFingerprints"],
                        {"otherFingerprint": "preserved"},
                    )
                    reference = result["locations"][0]["physicalLocation"][
                        "artifactLocation"
                    ]
                    self.assertEqual(
                        run["artifacts"][reference["index"]]["location"][
                            "uri"
                        ],
                        reference["uri"],
                    )
                    found[category].add(reference["uri"])
            return found

        self.assertEqual(contents(prepared), contents(reversed_report))
        self.assertEqual(
            sum(len(run["results"]) for run in prepared["runs"]), 82
        )
        self.assertEqual(len(prepared["runs"]), 5)

    def test_invalid_or_unrepresentable_reports_fail(self) -> None:
        """
        Refuse unsupported metadata and unrepresentable findings.

        :return: None.
        :rtype: None
        """

        run = fixture("Scanner", ["test.py"])
        report = {"version": "2.1.0", "runs": [run]}
        for change in (
            lambda value: value["runs"][0].update({"addresses": []}),
            lambda value: value["runs"][0]["results"][0]["locations"][0][
                "physicalLocation"
            ]["artifactLocation"].update({"index": 10}),
            lambda value: value["runs"][0]["results"].extend(
                [copy.deepcopy(value["runs"][0]["results"][0])] * 5000
            ),
        ):
            altered = copy.deepcopy(report)
            change(altered)
            with self.assertRaises(ValueError):
                prepare(altered)


if __name__ == "__main__":
    unittest.main()
