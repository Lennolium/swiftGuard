#!/usr/bin/env python3

"""
scripts/ci_badges.py: Update README snapshots from a successful CI run.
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
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import quote

SCANS = {
    "Ruff sec": ("Ruff security",),
    "Semgrep": ("Semgrep",),
    "Gitleaks": ("Gitleaks dir", "Gitleaks git"),
    "Pysa": ("Pysa (scoped models)",),
    "PMD CPD": ("PMD CPD python", "PMD CPD rust"),
    "Trivy": ("Trivy Python environment", "Trivy Cargo.lock"),
}
RUN_URL = "https://github.com/Lennolium/swiftGuard/actions/runs/"


def _integer(
    value: object,
    maximum: int,
) -> int:
    """
    Validate a bounded integer without accepting booleans.

    :param value: Untrusted count.
    :param maximum: Maximum accepted count.
    :return: Validated count.
    :rtype: int
    """

    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 0 <= value <= maximum
    ):
        raise ValueError("Invalid CI count")
    return value


def _replace(
    text: str,
    name: str,
    content: str,
) -> str:
    """
    Replace exactly one marked badge section.

    :param text: README contents.
    :param name: Marker name.
    :param content: Replacement contents.
    :return: Updated README.
    :rtype: str
    """

    pattern = rf"(<!-- ci:{name} -->).*?(<!-- /ci:{name} -->)"
    matches = list(re.finditer(pattern, text, re.DOTALL))
    if len(matches) != 1:
        raise ValueError(f"Invalid CI badge markers: {name}")
    match = matches[0]
    return text[: match.end(1)] + content + text[match.start(2) :]


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """
    Reject duplicate JSON keys rather than silently accepting them.

    :param pairs: JSON object entries.
    :return: Object with unique keys.
    :rtype: dict[str, object]
    """

    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate report key: {key}")
        result[key] = value
    return result


def validate_badge_update(
    original: str,
    updated: str,
) -> None:
    """
    Reject changes outside the four generated CI badge sections.

    :param original: Committed README contents.
    :param updated: Generated README contents.
    :return: None.
    :rtype: None
    """

    for name in ("coverage", "coverage-quality", "analysis", "date"):
        original = _replace(original, name, "")
        updated = _replace(updated, name, "")
    if original != updated:
        raise ValueError("Badge update changed content outside CI markers")


def _coverage(
    python_report: Path,
    rust_report: Path,
) -> tuple[str, str]:
    """
    Calculate weighted Python and Rust coverage.

    :param python_report: Python coverage report.
    :param rust_report: Rust coverage report.
    :return: Formatted percentage and badge color.
    :rtype: tuple[str, str]
    """

    python = json.loads(python_report.read_text())["totals"]
    rust = json.loads(rust_report.read_text())["data"][0]["totals"]["lines"]
    python_covered = _integer(python["covered_lines"], 10_000_000)
    python_total = _integer(python["num_statements"], 10_000_000)
    rust_covered = _integer(rust["covered"], 10_000_000)
    rust_total = _integer(rust["count"], 10_000_000)
    total = python_total + rust_total
    if (
        not python_total
        or not rust_total
        or (python_covered > python_total or rust_covered > rust_total)
    ):
        raise ValueError("Invalid coverage totals")
    value = (python_covered + rust_covered) / total * 100
    percent = f"{value:.1f}"
    displayed = float(percent)
    color = (
        "brightgreen"
        if displayed >= 90
        else "yellow"
        if displayed >= 75
        else "red"
    )
    return percent, color


def _scan_counts(scan_report: Path) -> dict[str, int]:
    """
    Validate and combine counts for the displayed scanner scopes.

    :param scan_report: Analysis counts.
    :return: Counts by badge label.
    :rtype: dict[str, int]
    """

    findings = json.loads(
        scan_report.read_text(), object_pairs_hook=_unique_pairs
    )
    expected = {key for keys in SCANS.values() for key in keys}
    if not isinstance(findings, dict) or set(findings) != expected:
        raise ValueError("Incomplete analysis report")
    return {
        label: sum(_integer(findings[key], 1_000_000) for key in keys)
        for label, keys in SCANS.items()
    }


def render(
    readme: Path,
    python_report: Path,
    rust_report: Path,
    scan_report: Path,
    run_id: str,
    run_date: str,
    language: str,
) -> str | None:
    """
    Render validated results when displayed metrics change.

    :param readme: README to update.
    :param python_report: Python coverage report.
    :param rust_report: Rust coverage report.
    :param scan_report: Analysis counts.
    :param run_id: Source workflow run identifier.
    :param run_date: Source workflow run date.
    :param language: README language.
    :return: Updated text or None if metrics did not change.
    :rtype: str or None
    """

    if not re.fullmatch(r"[1-9][0-9]{0,19}", run_id):
        raise ValueError("Invalid CI run ID")
    day = date.fromisoformat(run_date)
    if language not in ("en", "de"):
        raise ValueError("Invalid README language")
    percent, color = _coverage(python_report, rust_report)
    counts = _scan_counts(scan_report)
    original = readme.read_text(encoding="utf-8")
    _replace(original, "date", "")
    link = RUN_URL + run_id
    coverage = (
        f'<a href="{link}"><img src="https://img.shields.io/badge/'
        f'Coverage-{percent}%25-{color}?style=flat-square" '
        f'alt="ARM coverage snapshot: {percent} percent"></a>'
    )
    badges = (
        "\n"
        + "\n".join(
            f'<a href="{link}"><img src="https://img.shields.io/badge/'
            f"{quote(label, safe='')}-"
            f"{'passing' if not count else f'{count}%20findings'}-"
            f'{"yellow" if count else "brightgreen"}?style=flat-square" '
            f'alt="{label}: {count} findings"></a>'
            for label, count in counts.items()
        )
        + "\n"
    )
    updated = _replace(original, "coverage", coverage)
    updated = _replace(updated, "coverage-quality", coverage)
    updated = _replace(updated, "analysis", badges)
    # A new run alone must not create another badge-only PR.
    if re.sub(re.escape(RUN_URL) + r"[0-9]+", RUN_URL, updated) == re.sub(
        re.escape(RUN_URL) + r"[0-9]+", RUN_URL, original
    ):
        return None
    date_text = (
        f"Coverage and findings are snapshots from CI on {day.isoformat()}. "
        "Coverage combines Python statements and Rust lines, weighted on ARM."
        if language == "en"
        else f"Coverage und Befunde sind Momentaufnahmen des CI-Laufs vom "
        f"{day.isoformat()}. Die Coverage kombiniert Python-Anweisungen und "
        "Rust-Zeilen, gewichtet auf ARM."
    )
    return _replace(updated, "date", date_text)


def update_readmes(
    readmes: tuple[tuple[Path, str], ...],
    reports: Path,
    run_id: str,
    run_date: str,
) -> None:
    """
    Validate all README updates before writing any of them.

    :param readmes: README paths and languages.
    :param reports: Downloaded artifact directory.
    :param run_id: Source workflow run identifier.
    :param run_date: Source workflow run date.
    :return: None.
    :rtype: None
    """

    updates = [
        (
            path,
            render(
                path,
                reports / "coverage" / "python" / "coverage.json",
                reports / "coverage" / "rust" / "coverage.json",
                reports / "analysis" / "counts.json",
                run_id,
                run_date,
                language,
            ),
        )
        for path, language in readmes
    ]
    for path, text in updates:
        if text is not None:
            path.write_text(text, encoding="utf-8")


def main() -> None:
    """
    Update both README files from downloaded CI artifacts.

    :return: None.
    :rtype: None
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-date", required=True)
    args = parser.parse_args()
    update_readmes(
        ((Path("README.md"), "en"), (Path("README.de.md"), "de")),
        args.reports,
        args.run_id,
        args.run_date,
    )


if __name__ == "__main__":
    main()
