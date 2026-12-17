#!/usr/bin/env python3

"""
scripts/release_headers.py: Inspect and replace first-party metadata.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import ast
from pathlib import Path


def metadata_sources(root: Path) -> list[Path]:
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


def replace_headers(
    original: str,
    replacements: dict[str, str],
) -> str:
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


def verify_header(
    node: ast.stmt,
    expected: dict[str, str],
    path: Path,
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
