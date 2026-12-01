#!/usr/bin/env python3

"""
scripts/scan_sources.py: Stage nonignored repository files for scanning.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import os
import shutil
from pathlib import Path
from typing import NoReturn

from pathspec import GitIgnoreSpec


def stage_scan_sources(repository: Path, destination: Path) -> None:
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
        ignore = directory / ".gitignore"
        if ignore.is_symlink():
            raise ValueError("Symlinked gitignore file")
        if ignore.is_file():
            inherited.append(
                (
                    directory,
                    GitIgnoreSpec.from_lines(ignore.read_text().splitlines()),
                )
            )
        specifications[directory] = inherited
        for name in [*directories, *files]:
            path = directory / name
            is_directory = name in directories
            if name == ".git":
                if is_directory:
                    directories.remove(name)
                continue
            ignored = False
            for base, spec in inherited:
                relative = path.relative_to(base).as_posix()
                match = spec.check_file(
                    relative + ("/" if is_directory else "")
                )
                if match.include is not None:
                    ignored = match.include
            if ignored:
                if is_directory:
                    directories.remove(name)
                continue
            if path.is_symlink():
                raise ValueError(f"Symlink in scan source: {path}")
            if not is_directory:
                target = destination / path.relative_to(repository)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
