#!/usr/bin/env python3

"""
scripts/readme_badges.py: Update README badges from a completed build.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import os
import re
import tempfile
from pathlib import Path
from urllib.parse import quote

from scripts.release_metadata import VERSION_PATTERN, ReleaseMetadata


def update_readme(
    readme: Path,
    bundle: Path,
    metadata: ReleaseMetadata,
    architecture: str,
) -> None:
    """
    Update version and app size after a verified release build.

    :param readme: Repository README to update.
    :type readme: pathlib.Path
    :param bundle: Completed application bundle.
    :type bundle: pathlib.Path
    :param metadata: Validated release identity.
    :type metadata: ReleaseMetadata
    :param architecture: Architecture of this bundle.
    :type architecture: str
    :return: None.
    :rtype: None
    """

    if readme.is_symlink():
        raise ValueError("README must not be a symlink")
    if re.fullmatch(VERSION_PATTERN, metadata.version) is None:
        raise ValueError("Invalid version for README badge")
    if architecture not in ("arm64", "x86_64") or not bundle.is_dir():
        raise ValueError("Invalid application bundle or architecture")

    version = quote(metadata.version, safe=".")
    original = readme.read_text(encoding="utf-8")
    replacements = {
        "version": (
            f'<img src="https://img.shields.io/badge/Version-{version}'
            f'-brightgreen?style=flat-square" alt="Source version '
            f'{metadata.version}">'
        ),
    }
    if architecture == "arm64":
        size = _bundle_size(bundle)
        if size <= 0:
            raise ValueError("Application bundle is empty")
        size_mib = round(size / (1024 * 1024), 1)
        size_label = quote(f"{size_mib:g} MiB", safe="")
        replacements["app-size"] = (
            '<a href="#installation"><img src="https://img.shields.io/'
            f'badge/App%20size-{size_label}-yellow?style=flat-square" '
            f'alt="App size: {size_mib:g} MiB"></a>'
        )
    updated = original
    for name, value in replacements.items():
        pattern = rf"(<!-- build:{name} -->).*?(<!-- /build:{name} -->)"
        matches = list(re.finditer(pattern, updated))
        if len(matches) != 1:
            raise ValueError(f"README badge markers invalid: {name}")
        match = matches[0]
        updated = updated[: match.end(1)] + value + updated[match.start(2) :]
    if updated != original:
        _replace_readme(readme, updated)


def _bundle_size(bundle: Path) -> int:
    """
    Sum bundle entry sizes without following directory links.

    :param bundle: Validated application bundle.
    :type bundle: pathlib.Path
    :return: Total file-entry bytes.
    :rtype: int
    """

    def fail_walk(error: OSError) -> None:
        """
        Propagate traversal failures rather than report a partial size.

        :param error: Failed bundle traversal.
        :type error: OSError
        :return: None.
        :rtype: None
        """

        raise error

    return sum(
        (Path(directory) / name).lstat().st_size
        for directory, _, files in os.walk(
            bundle, followlinks=False, onerror=fail_walk
        )
        for name in files
    )


def _replace_readme(
    readme: Path,
    updated: str,
) -> None:
    """
    Atomically publish updated badges while preserving README modes.

    :param readme: Existing non-symlink README.
    :type readme: pathlib.Path
    :param updated: Fully validated replacement text.
    :type updated: str
    :return: None.
    :rtype: None
    """

    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=readme.parent, delete=False
        ) as output:
            temporary = Path(output.name)
            output.write(updated)
        temporary.chmod(readme.stat().st_mode & 0o777)
        temporary.replace(readme)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
