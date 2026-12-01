#!/usr/bin/env python3

"""
scripts/test_scanner_rules.py: Validate scanners using synthetic inputs.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import PROJECT_ROOT


class SemgrepFixtureInventoryTests(unittest.TestCase):
    """
    Require positive and negative coverage for every local rule.
    """

    def test_every_rule_has_positive_and_negative_fixtures(self) -> None:
        """
        Prevent untested additions or stale scanner fixture annotations.

        :return: None.
        :rtype: None
        """

        configuration = (
            PROJECT_ROOT / "scripts/analysis/semgrep.yml"
        ).read_text()
        identifiers = re.findall(
            r"^  - id: (.+)$", configuration, re.MULTILINE
        )
        self.assertEqual(len(identifiers), len(set(identifiers)))
        fixtures = Path(__file__).parent / "fixtures/semgrep"
        marked: dict[str, set[str]] = {"ruleid": set(), "ok": set()}
        for path in fixtures.rglob("*.txt"):
            for kind, names in re.findall(
                r"(?:#|//) (ruleid|ok): ([^\n]+)", path.read_text()
            ):
                marked[kind].update(name.strip() for name in names.split(","))
        self.assertEqual(set(identifiers), marked["ruleid"])
        self.assertEqual(set(identifiers), marked["ok"])


@unittest.skipUnless(
    os.environ.get("SWIFTGUARD_TEST_SCANNERS") == "1",
    "Set SWIFTGUARD_TEST_SCANNERS=1 to run local scanner fixtures",
)
class ScannerRuleTests(unittest.TestCase):
    """
    Check positive and negative fixtures without executing their code.
    """

    def test_semgrep_python_and_rust(self) -> None:
        """
        Detect all configured risky patterns and leave safe argv alone.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixtures = Path(__file__).parent / "fixtures/semgrep"
            expected: set[tuple[str, int, str]] = set()
            for path in fixtures.rglob("*.txt"):
                relative = path.relative_to(fixtures).with_suffix("")
                destination = root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, destination)
                for line, text in enumerate(
                    path.read_text().splitlines(), start=1
                ):
                    marker = re.search(r"(?:#|//) ruleid: (.+)", text)
                    if marker:
                        expected.update(
                            (relative.as_posix(), line + 1, name.strip())
                            for name in marker.group(1).split(",")
                        )
            for targets in (
                [str(root)],
                ["."],
                ["core", "presentation", "src", "common.py", "common.rs"],
            ):
                with self.subTest(targets=targets):
                    result = subprocess.run(
                        [
                            str(PROJECT_ROOT / ".venv-analysis/bin/semgrep"),
                            "scan",
                            "--config",
                            str(PROJECT_ROOT / "scripts/analysis/semgrep.yml"),
                            "--semgrepignore-v2",
                            "--project-root",
                            str(root),
                            "--metrics=off",
                            "--disable-version-check",
                            "--strict",
                            "--no-error",
                            "--json",
                            "--disable-nosem",
                            *targets,
                        ],
                        cwd=root,
                        check=True,
                        capture_output=True,
                        text=True,
                    )
                    findings = json.loads(result.stdout)
                    self.assertEqual(findings["errors"], [])
                    actual = {
                        (
                            (root / item["path"]).relative_to(root).as_posix(),
                            item["start"]["line"],
                            item["check_id"].split(".")[-1],
                        )
                        for item in findings["results"]
                    }
                    self.assertEqual(actual, expected)

    def test_gitleaks_redaction_and_public_fingerprint(self) -> None:
        """
        Detect a synthetic token, not the exact public fingerprint.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "src/swiftguard/scripts"
            source.mkdir(parents=True)
            (source / "build_production.py").write_text(
                'SIGN_OPTIONS = "runtime,hard,kill,restrict,library"\n'
                "DEFAULT_GPG_KEY = "
                '"F452A2521A91043CA02D4C065BE3C31EF9DFCEA7"\n'
                "MACHO_MAGICS = set()\n"
            )
            token = "ghp_" + "Ab1cD2eF3gH4iJ5kL6mN7oP8qR9sT0uV1wX2"
            (root / "fixture.txt").write_text(f"token = {token}\n")
            result = subprocess.run(
                [
                    "gitleaks",
                    "dir",
                    "--config",
                    str(PROJECT_ROOT / "scripts/analysis/gitleaks.toml"),
                    "--redact",
                    "--no-banner",
                    "--no-color",
                    "--ignore-gitleaks-allow",
                    "--exit-code",
                    "0",
                    "--report-format",
                    "json",
                    "--report-path",
                    "-",
                    str(root),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertNotIn(token, result.stdout + result.stderr)
            findings = json.loads(result.stdout)
            self.assertEqual(len(findings), 1)
            self.assertEqual(Path(findings[0]["File"]).name, "fixture.txt")
