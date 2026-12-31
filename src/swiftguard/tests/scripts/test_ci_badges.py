#!/usr/bin/env python3

"""
scripts/test_ci_badges.py: Verify CI badge snapshot generation.
"""

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import json
import tempfile
import unittest
from pathlib import Path

from scripts.ci_badges import (
    SCANS,
    render,
    update_readmes,
    validate_badge_update,
)


class CIBadgeTests(unittest.TestCase):
    """
    Check coverage, findings and README validation.
    """

    def setUp(self) -> None:
        """
        Prepare isolated report and README fixtures.

        :return: None.
        :rtype: None
        """

        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.readme = root / "README.md"
        self.readme.write_text(
            "<!-- ci:coverage -->old<!-- /ci:coverage -->\n"
            "<!-- ci:coverage-quality -->old<!-- /ci:coverage-quality -->\n"
            "<!-- ci:analysis -->old<!-- /ci:analysis -->\n"
            "<!-- ci:date -->old<!-- /ci:date -->\n"
        )
        self.python = root / "python.json"
        self.rust = root / "rust.json"
        self.scans = root / "scans.json"
        self.python.write_text(
            json.dumps(
                {"totals": {"covered_lines": 90, "num_statements": 100}}
            )
        )
        self.rust.write_text(
            json.dumps(
                {"data": [{"totals": {"lines": {"covered": 40, "count": 50}}}]}
            )
        )
        self.counts = {key: 0 for keys in SCANS.values() for key in keys}
        self.scans.write_text(json.dumps(self.counts))

    def refresh(
        self,
        run_id: str = "123",
    ) -> bool:
        """
        Apply a snapshot to the fixture README.

        :param run_id: Source workflow run identifier.
        :return: Whether the README changed.
        :rtype: bool
        """

        text = render(
            self.readme,
            self.python,
            self.rust,
            self.scans,
            run_id,
            "2026-11-30",
            "en",
        )
        if text is not None:
            self.readme.write_text(text)
        return text is not None

    def test_weighted_coverage_findings_and_no_repeat_pr(self) -> None:
        """
        Verify weighted coverage, findings, and idempotence.

        :return: None.
        :rtype: None
        """

        self.counts["Trivy Cargo.lock"] = 2
        self.scans.write_text(json.dumps(self.counts))
        self.assertTrue(self.refresh())
        text = self.readme.read_text()
        self.assertIn("Coverage-86.7%25", text)
        self.assertEqual(text.count("Coverage-86.7%25"), 2)
        self.assertIn("Trivy-2%20findings-yellow", text)
        self.assertIn("Semgrep-passing-brightgreen", text)
        self.assertIn("Ruff%20sec-passing-brightgreen", text)
        self.assertFalse(self.refresh("456"))
        self.assertEqual(self.readme.read_text(), text)

    def test_coverage_color_matches_displayed_percentage(self) -> None:
        """
        Color the badge by the rounded percentage it displays.

        8,996 of 10,000 lines is 89.96 percent, which the badge
        displays as 90.0; it must not show that number in yellow.
        The same applies at the 75 percent boundary.

        :return: None.
        :rtype: None
        """

        for covered, expected in (
            (8596, "Coverage-90.0%25-brightgreen"),
            (7096, "Coverage-75.0%25-yellow"),
        ):
            with self.subTest(expected=expected):
                self.python.write_text(
                    json.dumps(
                        {
                            "totals": {
                                "covered_lines": covered,
                                "num_statements": 9500,
                            }
                        }
                    )
                )
                self.rust.write_text(
                    json.dumps(
                        {
                            "data": [
                                {
                                    "totals": {
                                        "lines": {
                                            "covered": 400,
                                            "count": 500,
                                        }
                                    }
                                }
                            ]
                        }
                    )
                )
                self.assertTrue(self.refresh())
                self.assertIn(expected, self.readme.read_text())

    def test_incomplete_or_invalid_reports_are_rejected(self) -> None:
        """
        Reject invalid results without changing the README.

        :return: None.
        :rtype: None
        """

        original = self.readme.read_text()
        del self.counts["Semgrep"]
        self.scans.write_text(json.dumps(self.counts))
        with self.assertRaises(ValueError):
            self.refresh()
        self.assertEqual(self.readme.read_text(), original)
        self.counts["Semgrep"] = -1
        self.scans.write_text(json.dumps(self.counts))
        with self.assertRaises(ValueError):
            self.refresh()
        self.assertEqual(self.readme.read_text(), original)
        with self.assertRaises(ValueError):
            self.refresh("bad/id")
        for invalid in (True, 1.5, "1"):
            self.counts["Semgrep"] = invalid
            self.scans.write_text(json.dumps(self.counts))
            with self.assertRaises(ValueError):
                self.refresh()
        self.scans.write_text('{"Semgrep": 0, "Semgrep": 1}')
        with self.assertRaisesRegex(ValueError, "Duplicate report key"):
            self.refresh()

    def test_only_generated_badge_sections_may_change(self) -> None:
        """
        Reject unrelated edits and missing or duplicated badge markers.

        :return: None.
        :rtype: None
        """

        original = self.readme.read_text()
        self.assertTrue(self.refresh())
        updated = self.readme.read_text()
        validate_badge_update(original, updated)
        for invalid in (
            updated + "\nUnrelated text",
            updated.replace("<!-- ci:date -->", ""),
            updated + "<!-- ci:date -->duplicate<!-- /ci:date -->",
        ):
            with self.subTest(updated=invalid), self.assertRaises(ValueError):
                validate_badge_update(original, invalid)
        with self.assertRaises(ValueError):
            validate_badge_update(
                original.replace("<!-- ci:date -->", ""), updated
            )

    def test_quality_badges_share_a_line_and_coverage_snapshot(self) -> None:
        """
        Keep both README coverage badges synchronized in the badge row.

        :return: None.
        :rtype: None
        """

        root = Path(__file__).resolve().parents[4]
        for name in ("README.md", "README.de.md"):
            with self.subTest(readme=name):
                text = (root / name).read_text(encoding="utf-8")
                row = next(
                    line
                    for line in text.splitlines()
                    if "ci:coverage-quality" in line
                )
                self.assertIn("CI%20checks", row)
                self.assertIn("label=CodeQL", row)
                self.assertIn("app.codacy.com/project/badge/Grade/", row)
                top = text.split("<!-- ci:coverage -->", 1)[1].split(
                    "<!-- /ci:coverage -->", 1
                )[0]
                quality = row.split("<!-- ci:coverage-quality -->", 1)[
                    1
                ].split("<!-- /ci:coverage-quality -->", 1)[0]
                self.assertEqual(top, quality)

    def test_validate_both_readmes_before_writing(self) -> None:
        """
        Validate both READMEs before writing either one.

        :return: None.
        :rtype: None
        """

        root = Path(self.temporary.name)
        second = root / "README.de.md"
        second.write_text("invalid")
        for path, target in (
            (self.python, root / "reports/coverage/python/coverage.json"),
            (self.rust, root / "reports/coverage/rust/coverage.json"),
            (self.scans, root / "reports/analysis/counts.json"),
        ):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(path.read_text())
        original = self.readme.read_text()
        with self.assertRaises(ValueError):
            update_readmes(
                ((self.readme, "en"), (second, "de")),
                root / "reports",
                "123",
                "2026-11-30",
            )
        self.assertEqual(self.readme.read_text(), original)


if __name__ == "__main__":
    unittest.main()
