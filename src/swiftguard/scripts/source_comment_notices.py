#!/usr/bin/env python3

"""
scripts/source_comment_notices.py: Retain source license comments.

Extract qualifying copyright and license comments from source archives.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import re
import tarfile
from pathlib import Path, PurePosixPath


def _copy_source_notices(
    archive: Path,
    destination: Path,
) -> None:
    """
    Retain copyright and license comments embedded in C source.

    :param archive: Verified source archive.
    :type archive: pathlib.Path
    :param destination: Notice collection directory.
    :type destination: pathlib.Path
    :return: None.
    :rtype: None
    """

    with tarfile.open(archive, "r:*") as source:
        for member in source.getmembers():
            path = PurePosixPath(member.name)
            if path.suffix not in {".c", ".h"} or not member.isfile():
                continue
            if (
                path.is_absolute()
                or ".." in path.parts
                or member.size > 32 * 1024 * 1024
            ):
                raise RuntimeError(f"Unsafe notice source: {member.name}")
            stream = source.extractfile(member)
            if stream is None:
                raise RuntimeError(f"Missing notice source: {member.name}")
            with stream:
                content = stream.read()
            comments = _license_comments(content)
            if comments:
                target = destination.joinpath(*path.parts).with_suffix(
                    path.suffix + ".notices.txt"
                )
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"\n\n".join(comments) + b"\n")


def _license_comments(content: bytes) -> list[bytes]:
    """
    Return C block comments containing copyright or license terms.

    :param content: Source file bytes.
    :type content: bytes
    :return: Copyright and license comment blocks.
    :rtype: list[bytes]
    """

    return [
        match.group()
        for match in re.finditer(
            rb"^[ \t]*/\*.*?\*/",
            content,
            re.DOTALL | re.MULTILINE,
        )
        if any(
            marker in match.group().lower()
            for marker in (
                b"copyright",
                b"permission is hereby granted",
                b"redistribution and use",
            )
        )
    ]
