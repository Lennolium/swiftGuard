#!/usr/bin/env python3

"""
scripts/release_metadata.py: Allocate shared release metadata.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import ast
import json
import re
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

VERSION_PATTERN = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
BUILD_PATTERN = r"[1-9][0-9]{3}\.[1-9][0-9]*"


@dataclass(frozen=True)
class ReleaseMetadata:
    """
    Keep one release identity across sources, app and installer.
    """

    version: str
    build: str
    date: str


def read_metadata(root: Path) -> ReleaseMetadata:
    """
    Read and validate the central release identity without imports.

    :param root: Application source root.
    :type root: pathlib.Path
    :return: Validated release identity.
    :rtype: ReleaseMetadata
    """

    data = json.loads((root / "release-metadata.json").read_text("utf-8"))
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "build", "date"}
        or not all(isinstance(value, str) for value in data.values())
        or re.fullmatch(VERSION_PATTERN, data["version"]) is None
        or re.fullmatch(BUILD_PATTERN, data["build"]) is None
    ):
        raise ValueError("Invalid release metadata")
    date.fromisoformat(data["date"])
    return ReleaseMetadata(**data)


def prepare_metadata(
    root: Path,
    version: str | None,
    architecture: str,
    today: date,
    build: str | None = None,
) -> ReleaseMetadata:
    """
    Increment only ARM releases and synchronize first-party headers.

    Intel reuses the saved version, build and date without incrementing.
    Generated resources, dependencies and old build trees are excluded.
    Explicit build numbers override allocation on either architecture.

    :param root: Application source root.
    :type root: pathlib.Path
    :param version: Optional explicit release version.
    :type version: str or None
    :param architecture: Native build architecture.
    :type architecture: str
    :param today: Release allocation date.
    :type today: datetime.date
    :param build: Optional nondecreasing build number YEAR.COUNTER.
    :type build: str or None
    :return: Shared release identity.
    :rtype: ReleaseMetadata
    """

    previous = read_metadata(root)
    _validate_allocation(previous, version, architecture, build)
    metadata = _allocate_metadata(
        previous, version, architecture, today, build
    )
    _synchronize_headers(root, metadata)
    destination = root / "release-metadata.json"
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(asdict(metadata), indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(destination)
    return metadata


def _validate_allocation(
    previous: ReleaseMetadata,
    version: str | None,
    architecture: str,
    build: str | None,
) -> None:
    """
    Reject unsupported release overrides before modifying any files.

    :param previous: Saved release identity.
    :type previous: ReleaseMetadata
    :param version: Optional release version.
    :type version: str or None
    :param architecture: Requested build architecture.
    :type architecture: str
    :param build: Optional explicit build number.
    :type build: str or None
    :return: None.
    :rtype: None
    """

    if version is not None and re.fullmatch(VERSION_PATTERN, version) is None:
        raise ValueError("--version must have the form MAJOR.MINOR.PATCH")
    if architecture not in ("arm64", "x86_64"):
        raise ValueError("Unsupported release architecture")
    if build is not None:
        if re.fullmatch(BUILD_PATTERN, build) is None:
            raise ValueError("--build must have the form YEAR.COUNTER")
        if tuple(map(int, build.split("."))) < tuple(
            map(int, previous.build.split("."))
        ):
            raise ValueError("--build must not be older than the saved build")
    if (
        architecture == "x86_64"
        and version is not None
        and version != previous.version
    ):
        raise ValueError("Set a new --version on the ARM build first")


def _allocate_metadata(
    previous: ReleaseMetadata,
    version: str | None,
    architecture: str,
    today: date,
    build: str | None,
) -> ReleaseMetadata:
    """
    Allocate a validated override or the architecture-specific identity.

    :param previous: Saved release identity.
    :type previous: ReleaseMetadata
    :param version: Validated version override.
    :type version: str or None
    :param architecture: Validated build architecture.
    :type architecture: str
    :param today: Allocation date.
    :type today: datetime.date
    :param build: Validated build override.
    :type build: str or None
    :return: Identity to publish.
    :rtype: ReleaseMetadata
    """

    if build is not None:
        metadata = ReleaseMetadata(
            version or previous.version,
            build,
            previous.date
            if build == previous.build
            and (version is None or version == previous.version)
            else today.isoformat(),
        )
    elif architecture == "x86_64":
        metadata = previous
    else:
        year, counter = map(int, previous.build.split("."))
        if year > today.year:
            raise ValueError("Release year is newer than the system date")
        counter = counter + 1 if year == today.year else 1
        metadata = ReleaseMetadata(
            version or previous.version,
            f"{today.year}.{counter}",
            today.isoformat(),
        )
    return metadata


def _metadata_sources(root: Path) -> list[Path]:
    """
    Collect app and helper sources, excluding generated build trees.

    :param root: Application source root beside swiftguardhelper.
    :type root: pathlib.Path
    :return: Validated first-party Python source paths.
    :rtype: list[pathlib.Path]
    """

    sources: list[Path] = []
    for source_root, directories in (
        (
            root,
            (
                "core",
                "presentation",
                "development",
                "resources",
                "scripts",
                "tests",
            ),
        ),
        (root.parent / "swiftguardhelper", ("scripts", "tests")),
    ):
        if source_root.is_symlink():
            raise ValueError(f"Symlink in metadata source tree: {source_root}")
        files = list(source_root.glob("*.py"))
        for name in directories:
            directory = source_root / name
            if directory.is_symlink():
                raise ValueError(
                    f"Symlink in metadata source tree: {directory}"
                )
            files.extend(directory.rglob("*.py"))
        for path in sorted(files):
            if path.name == "resources_rc.py":
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(
                source_root.resolve()
            ):
                raise ValueError(f"Symlink in metadata source tree: {path}")
            sources.append(path)
    return sources


def _synchronize_headers(root: Path, metadata: ReleaseMetadata) -> None:
    """
    Validate all first-party headers before writing their replacements.

    :param root: Source tree containing first-party Python modules.
    :type root: pathlib.Path
    :param metadata: Allocated release identity.
    :type metadata: ReleaseMetadata
    :return: None.
    :rtype: None
    """

    replacements = {
        "__version__": metadata.version,
        "__build__": metadata.build,
        "__date__": metadata.date,
    }
    updates: list[tuple[Path, str]] = []
    for path in _metadata_sources(root):
        original = path.read_text("utf-8")
        updated = _replace_headers(original, replacements)
        if original != updated:
            updates.append((path, updated))
    for path, text in updates:
        path.write_text(text, encoding="utf-8")


def _replace_headers(original: str, replacements: dict[str, str]) -> str:
    """
    Replace only single-line literal metadata assignments.

    :param original: Python source text.
    :type original: str
    :param replacements: First-party metadata fields and values.
    :type replacements: dict[str, str]
    :return: Source with eligible assignments replaced.
    :rtype: str
    """

    lines = original.splitlines(keepends=True)
    for node in ast.parse(original).body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in replacements
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
            and node.lineno == node.end_lineno
        ):
            field = node.targets[0].id
            lines[node.lineno - 1] = f'{field} = "{replacements[field]}"\n'
    return "".join(lines)


def verify_metadata_headers(root: Path, metadata: ReleaseMetadata) -> None:
    """
    Reject source headers inconsistent with the committed release.

    :param root: Application source root.
    :type root: pathlib.Path
    :param metadata: Committed release identity.
    :type metadata: ReleaseMetadata
    :return: None.
    :rtype: None
    """

    expected = {
        "__version__": metadata.version,
        "__build__": metadata.build,
        "__date__": metadata.date,
    }
    for path in _metadata_sources(root):
        for node in ast.parse(path.read_text("utf-8")).body:
            _verify_header(node, expected, path)


def _verify_header(
    node: ast.stmt, expected: dict[str, str], path: Path
) -> None:
    """
    Reject a first-party metadata assignment with an unexpected value.

    :param node: Top-level Python source statement.
    :type node: ast.stmt
    :param expected: Required release header values.
    :type expected: dict[str, str]
    :param path: Source path for the failure diagnostic.
    :type path: pathlib.Path
    :return: None.
    :rtype: None
    """

    if (
        isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in expected
        and (
            not isinstance(node.value, ast.Constant)
            or not isinstance(node.value.value, str)
            or node.value.value != expected[node.targets[0].id]
        )
    ):
        raise ValueError(f"Inconsistent release metadata: {path}")
