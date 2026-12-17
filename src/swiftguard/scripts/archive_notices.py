#!/usr/bin/env python3

"""
scripts/archive_notices.py: Collect archive licenses.

Resolve archive attribution references and retain matching notice files.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import json
import posixpath
import shutil
import tarfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath


def _copy_notices(
    archive: Path,
    destination: Path,
) -> None:
    """
    Copy regular notice files and licenses referenced by Qt metadata.

    :param archive: Verified source archive.
    :type archive: pathlib.Path
    :param destination: Notice collection directory.
    :type destination: pathlib.Path
    :return: None.
    :rtype: None
    """

    with tarfile.open(archive, "r:*") as source:
        members = source.getmembers()
        names = {member.name: member for member in members}
        references = _attribution_references(source, members, names)
        count = _copy_notice_members(
            source, archive, members, destination, references
        )
    if not count:
        raise RuntimeError(f"No notices in source archive: {archive.name}")


def _attribution_references(
    source: tarfile.TarFile,
    members: list[tarfile.TarInfo],
    names: dict[str, tarfile.TarInfo],
) -> set[str]:
    """
    Resolve license file references in Qt attribution metadata.

    :param source: Open source archive.
    :type source: tarfile.TarFile
    :param members: Archive members to inspect.
    :type members: list[tarfile.TarInfo]
    :param names: Archive members indexed by name.
    :type names: dict[str, tarfile.TarInfo]
    :return: Referenced archive-relative license paths.
    :rtype: set[str]
    """

    references: set[str] = set()
    for member in members:
        if not member.name.endswith("/qt_attribution.json"):
            continue
        if not member.isfile() or member.size > 4 * 1024 * 1024:
            raise RuntimeError(f"Unsafe attribution: {member.name}")
        for reference in _attribution_paths(source, member):
            name = posixpath.normpath(
                posixpath.join(posixpath.dirname(member.name), reference)
            )
            if (
                name not in names
                or PurePosixPath(name).parts[0]
                != PurePosixPath(member.name).parts[0]
            ):
                raise RuntimeError(f"Missing attribution license: {reference}")
            references.add(name)
    return references


def _attribution_paths(
    source: tarfile.TarFile,
    member: tarfile.TarInfo,
) -> Iterator[str]:
    """
    Read license path fields from a verified attribution member.

    :param source: Open source archive.
    :type source: tarfile.TarFile
    :param member: Regular attribution file within the size limit.
    :type member: tarfile.TarInfo
    :return: Validated license path strings in metadata order.
    :rtype: collections.abc.Iterator[str]
    """

    stream = source.extractfile(member)
    if stream is None:
        raise RuntimeError(f"Missing attribution: {member.name}")
    with stream:
        data = json.loads(stream.read(), strict=False)
    for entry in data if isinstance(data, list) else [data]:
        paths = entry.get("LicenseFiles", [])
        if not isinstance(paths, list):
            raise TypeError(f"Invalid attribution: {member.name}")
        reference = entry.get("LicenseFile")
        if reference is not None:
            paths = [*paths, reference]
        for reference in paths:
            if not isinstance(reference, str) or not reference:
                raise RuntimeError(f"Invalid attribution: {member.name}")
            yield reference


def _copy_notice_members(
    source: tarfile.TarFile,
    archive: Path,
    members: list[tarfile.TarInfo],
    destination: Path,
    references: set[str],
) -> int:
    """
    Copy verified notices and referenced license files.

    :param source: Open source archive.
    :type source: tarfile.TarFile
    :param archive: Source archive path used in diagnostics.
    :type archive: pathlib.Path
    :param members: Archive members to inspect and copy.
    :type members: list[tarfile.TarInfo]
    :param destination: Notice collection directory.
    :type destination: pathlib.Path
    :param references: Validated attribution license paths.
    :type references: set[str]
    :return: Number of copied notice files.
    :rtype: int
    """

    count = 0
    for member in members:
        path = PurePosixPath(member.name)
        if not _notice_file(path) and member.name not in references:
            continue
        if member.isdir():
            continue
        if (
            path.is_absolute()
            or ".." in path.parts
            or not member.isfile()
            or member.size > 4 * 1024 * 1024
        ):
            raise RuntimeError(
                f"Unsafe notice in {archive.name}: {member.name}"
            )
        target = destination.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        stream = source.extractfile(member)
        if stream is None:
            raise RuntimeError(f"Missing notice data: {member.name}")
        with stream, target.open("xb") as output:
            shutil.copyfileobj(stream, output)
        count += 1
    return count


def _notice_file(path: PurePosixPath) -> bool:
    """
    Recognize license and attribution filenames.

    :param path: Archive-relative path.
    :type path: pathlib.PurePosixPath
    :return: Whether to retain the file.
    :rtype: bool
    """

    name = path.name.lower()
    return (
        name in {"qt_attribution.json", "unlicense"}
        or "LICENSES" in path.parts
        or name.startswith(
            ("license", "copying", "copyright", "notice", "authors")
        )
    )
