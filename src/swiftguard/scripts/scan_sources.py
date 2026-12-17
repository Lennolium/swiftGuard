#!/usr/bin/env python3

"""
scripts/scan_sources.py: Stage nonignored repository files for scanning.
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
import shutil
from pathlib import Path
from typing import NoReturn

from pathspec import GitIgnoreSpec


def stage_scan_sources(
    repository: Path,
    destination: Path,
) -> None:
    """
    Copy scan inputs while honoring root and nested gitignore files.

    Never follow symlinks or traverse ignored directories. Keep the
    destination outside the repository to avoid scanning the snapshot.

    :param repository: Repository root to inventory.
    :type repository: pathlib.Path
    :param destination: Empty scan snapshot outside the repository.
    :type destination: pathlib.Path
    :return: None.
    :rtype: None
    :raises ValueError: A scan path escapes its intended boundary.
    """

    def walk_error(error: OSError) -> NoReturn:
        """
        Propagate inaccessible inputs rather than report a partial scan.

        :param error: Filesystem traversal failure.
        :type error: OSError
        :return: Never returns.
        :rtype: NoReturn
        """

        raise error

    repository = repository.resolve(strict=True)
    if destination.resolve().is_relative_to(repository):
        raise ValueError("Scan snapshot must be outside the repository")
    destination.mkdir(parents=True, exist_ok=True)
    specifications: dict[Path, list[tuple[Path, GitIgnoreSpec]]] = {}
    for current, directories, files in os.walk(
        repository, followlinks=False, onerror=walk_error
    ):
        directory = Path(current)
        inherited = list(specifications.get(directory.parent, []))
        _load_ignore(directory, inherited)
        specifications[directory] = inherited
        for name in [*directories, *files]:
            path = directory / name
            is_directory = name in directories
            if name == ".git":
                if is_directory:
                    directories.remove(name)
                continue
            if _ignored(path, is_directory, inherited):
                if is_directory:
                    directories.remove(name)
                continue
            if path.is_symlink():
                raise ValueError(f"Symlink in scan source: {path}")
            if not is_directory:
                target = destination / path.relative_to(repository)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)


def _load_ignore(
    directory: Path,
    specifications: list[tuple[Path, GitIgnoreSpec]],
) -> None:
    """
    Append local ignore rules without accepting a redirected rule file.

    :param directory: Current source directory.
    :type directory: pathlib.Path
    :param specifications: Inherited rules to extend in place.
    :type specifications: list[tuple[pathlib.Path, GitIgnoreSpec]]
    :return: None.
    :rtype: None
    """

    ignore = directory / ".gitignore"
    if ignore.is_symlink():
        raise ValueError("Symlinked gitignore file")
    if ignore.is_file():
        specifications.append(
            (
                directory,
                GitIgnoreSpec.from_lines(ignore.read_text().splitlines()),
            )
        )


def _ignored(
    path: Path,
    is_directory: bool,
    specifications: list[tuple[Path, GitIgnoreSpec]],
) -> bool:
    """
    Apply inherited ignore rules in order, preserving nested overrides.

    :param path: Source entry being considered.
    :type path: pathlib.Path
    :param is_directory: Whether the entry is a walked folder.
    :type is_directory: bool
    :param specifications: Ordered parent and local ignore rules.
    :type specifications: list[tuple[pathlib.Path, GitIgnoreSpec]]
    :return: Whether the last matching rule excludes the entry.
    :rtype: bool
    """

    ignored = False
    for base, spec in specifications:
        relative = path.relative_to(base).as_posix()
        match = spec.check_file(relative + ("/" if is_directory else ""))
        if match.include is not None:
            ignored = match.include
    return ignored
