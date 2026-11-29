#!/usr/bin/env python3

"""
protection/shred_estimate.py: Bounded metadata-only shredding estimates.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-29"
__status__ = "Development"

# Imports.
import logging
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

ASSUMED_BYTES_PER_SECOND = 50 * 1024 * 1024
MAX_ENTRIES = 256
MAX_DEPTH = 64
MAX_PATHS = 32
SCAN_SECONDS = 3


@dataclass(frozen=True)
class Estimate:
    """
    Approximate logical size and overwrite/readback work.
    """

    size: int
    work: int
    files: int

    @property
    def seconds(self) -> float:
        """
        Return an assumed duration, not a completion guarantee.

        :return: Estimated seconds using assumed throughput.
        :rtype: float
        """

        return self.work / ASSUMED_BYTES_PER_SECOND + self.files * 0.05


def scan(paths: tuple[str, ...]) -> dict[str, Estimate | None]:
    """
    Read bounded metadata without reading file contents.

    :param paths: Selected top-level paths.
    :type paths: tuple[str, ...]
    :return: Per-path estimates; None means the scan was incomplete.
    :rtype: dict[str, Estimate or None]
    """

    deadline = monotonic() + SCAN_SECONDS
    count = 0
    result: dict[str, Estimate | None] = {}
    seen: set[tuple[int, int]] = set()
    roots = [Path(path) for path in paths]
    if len(paths) > MAX_PATHS:
        return dict.fromkeys(paths)
    for index, (original, path) in enumerate(zip(paths, roots, strict=True)):
        if any(
            index != other_index
            and (
                path == other or path in other.parents or other in path.parents
            )
            for other_index, other in enumerate(roots)
        ):
            result[original] = None
            continue
        size = work = files = 0
        try:
            root = os.lstat(path)
            device = root.st_dev
            stack = [(path, 0)]
            while stack:
                if monotonic() >= deadline or count >= MAX_ENTRIES:
                    raise ValueError("scan budget exceeded")
                current, depth = stack.pop()
                metadata = os.lstat(current)
                count += 1
                identity = (metadata.st_dev, metadata.st_ino)
                if (
                    depth > MAX_DEPTH
                    or metadata.st_dev != device
                    or identity in seen
                    or metadata.st_uid != os.geteuid()
                ):
                    raise ValueError("unsupported metadata")
                seen.add(identity)
                if stat.S_ISDIR(metadata.st_mode):
                    descriptor = os.open(
                        current, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                    )
                    try:
                        opened = os.fstat(descriptor)
                        if (opened.st_dev, opened.st_ino) != identity:
                            raise ValueError("directory changed during scan")
                        with os.scandir(descriptor) as entries:
                            for entry in entries:
                                if len(stack) + count >= MAX_ENTRIES:
                                    raise ValueError("scan budget exceeded")
                                stack.append((current / entry.name, depth + 1))
                    finally:
                        os.close(descriptor)
                elif stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1:
                    size += metadata.st_size
                    passes = 3 if metadata.st_size < 100 * 1024 * 1024 else 1
                    work += metadata.st_size * (passes + 1)
                    files += 1
                else:
                    raise ValueError("unsupported file type")
            result[original] = Estimate(size, work, files)
        except (OSError, ValueError) as error:
            logging.getLogger(__name__).warning(
                "Shredding metadata estimate incomplete: category=%s",
                type(error).__name__,
            )
            result[original] = None
    return result
