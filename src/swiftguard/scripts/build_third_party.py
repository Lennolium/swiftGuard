#!/usr/bin/env python3

"""
scripts/build_third_party.py: Prepare separate sources and app notices.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import argparse
import hashlib
import importlib.metadata
import json
import platform
import posixpath
import re
import shutil
import sys
import tarfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


@dataclass(frozen=True)
class Source:
    """
    An immutable public upstream source archive.
    """

    name: str
    url: str
    sha256: str


_QT = "https://download.qt.io/archive/qt/6.12/6.12.1/submodules/"
_PYSIDE = (
    "https://download.qt.io/official_releases/QtForPython/pyside6/"
    "PySide6-6.12.1-src/"
)
SOURCES = (
    Source(
        "qtbase-everywhere-src-6.12.1.tar.xz",
        _QT + "qtbase-everywhere-src-6.12.1.tar.xz",
        "cd837bb9fd631e20439a04eaa0c2f252f19ad92fdf5adf10229d0fbc2fab2d53",
    ),
    Source(
        "qtimageformats-everywhere-src-6.12.1.tar.xz",
        _QT + "qtimageformats-everywhere-src-6.12.1.tar.xz",
        "20a40732228cf0734c5b2335d4a816c1cab97dcdcc6d13073c0b1065e1c6c608",
    ),
    Source(
        "qtmultimedia-everywhere-src-6.12.1.tar.xz",
        _QT + "qtmultimedia-everywhere-src-6.12.1.tar.xz",
        "5a125bc2bede8c6512296e0f3204a9922741fd144fcae7d4a66b3c007bb125e3",
    ),
    Source(
        "qtsvg-everywhere-src-6.12.1.tar.xz",
        _QT + "qtsvg-everywhere-src-6.12.1.tar.xz",
        "6a7157a9a0556a129ae6582c7fbe57a0d6c0b83083cfcbd38d5d4a93b30c46e1",
    ),
    Source(
        "pyside-setup-everywhere-src-6.12.1.tar.xz",
        _PYSIDE + "pyside-setup-everywhere-src-6.12.1.tar.xz",
        "0aa1cc6fccad1a3d326c01a793597d2c7cc9c81a9da2c2dd37e5d0bab04f2300",
    ),
    Source(
        "ffmpeg-9.0.2.tar.gz",
        "https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.gz",
        "84960df915059e8754fef2cd7c9afeb614062b1b5458ec471eecee619ee04e98",
    ),
    Source(
        "qt5-v6.12.1.tar.gz",
        "https://github.com/qt/qt5/archive/refs/tags/v6.12.1.tar.gz",
        "9e6189575c0763eba3b977bbc458fe04ba6ea7423def9e98194fef6a933c6909",
    ),
    Source(
        "Python-3.15.2.tar.xz",
        "https://www.python.org/ftp/python/3.15.2/Python-3.15.2.tar.xz",
        "8b5536d280142ecf6cdfe15d12a21ba1c65e300bbf7b28a8d0cdb849575797de",
    ),
    Source(
        "apsw_sqlite3mc-3.54.1.0.tar.gz",
        "https://files.pythonhosted.org/packages/b1/93/"
        "f63a302f455831347ee2bc65b81bbe706f888ef404f1452b2fb26cc50a42/"
        "apsw_sqlite3mc-3.54.1.0.tar.gz",
        "240e50b0a07b052d857907a047afd7b6bc3532bdb1b364e56d08feadbb60fa67",
    ),
    Source(
        "SQLite3MultipleCiphers-2.7.1.tar.gz",
        "https://github.com/utelle/SQLite3MultipleCiphers/"
        "archive/refs/tags/v2.7.1.tar.gz",
        "d776f672968267371c411c427b65720673edce37ebfb8c65fa668b07841d8a64",
    ),
)
SOURCE_ASSET = "swiftGuard-third-party-sources.tar.gz"
_FFMPEG_LIBRARIES = (
    "libavcodec.63.dylib",
    "libavformat.63.dylib",
    "libavutil.61.dylib",
    "libswresample.7.dylib",
    "libswscale.10.dylib",
)
_RUNTIME_DISTRIBUTIONS = (
    "cryptography",
    "email-validator",
    "keyring",
    "apsw-sqlite3mc",
    "cffi",
    "pycparser",
    "dnspython",
    "idna",
    "jaraco.classes",
    "jaraco.context",
    "jaraco.functools",
    "more-itertools",
    "pyobjc-core",
    "pyobjc-framework-Cocoa",
    "pyobjc-framework-LocalAuthentication",
    "pyobjc-framework-Security",
    "Nuitka",
)


def _check_versions(bundle: Path) -> None:
    """
    Require sources matching interpreter and native library versions.

    :param bundle: Compiled application.
    :type bundle: pathlib.Path
    :return: None.
    :rtype: None
    """

    from PySide6.QtCore import qVersion

    if sys.version_info[:3] != (3, 15, 2):
        raise RuntimeError(f"Uncovered Python version: {sys.version}")
    if importlib.metadata.version("apsw-sqlite3mc") != "3.54.1.0":
        raise RuntimeError("Uncovered APSW version")
    for package in (
        "PySide6",
        "PySide6_Essentials",
        "PySide6_Addons",
        "shiboken6",
    ):
        version = importlib.metadata.version(package)
        if version != "6.12.1":
            raise RuntimeError(f"Uncovered {package} version: {version}")
    if qVersion() != "6.12.1":
        raise RuntimeError(f"Uncovered Qt version: {qVersion()}")
    binaries = bundle / "Contents/MacOS"
    for name in _FFMPEG_LIBRARIES:
        path = binaries / name
        if path.is_symlink() or not path.is_file():
            raise RuntimeError(f"Missing FFmpeg library: {path}")
        if b"LGPL version 2.1 or later" not in path.read_bytes():
            raise RuntimeError(f"Unexpected FFmpeg license: {path}")
    if (
        b"FFmpeg version 9.0.2"
        not in (binaries / "libavformat.63.dylib").read_bytes()
    ):
        raise RuntimeError("Uncovered FFmpeg version")


def _source_opener() -> urllib.request.OpenerDirector:
    """
    Allow only HTTPS transport, including redirect destinations.

    :return: Opener without HTTP, FTP or local-file handlers.
    :rtype: urllib.request.OpenerDirector
    """

    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.HTTPSHandler(),
        urllib.request.HTTPRedirectHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
        urllib.request.UnknownHandler(),
    ):
        opener.add_handler(handler)
    return opener


def _download(source: Source, destination: Path) -> None:
    """
    Download bounded archive bytes and require the pinned digest.

    :param source: Upstream source identity.
    :type source: Source
    :param destination: New archive path.
    :type destination: pathlib.Path
    :return: None.
    :rtype: None
    """

    digest = hashlib.sha256()
    size = 0
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    try:
        with (
            _source_opener().open(source.url, timeout=120) as response,
            destination.open("xb") as output,
        ):
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > 200 * 1024 * 1024:
                    raise RuntimeError(
                        f"Source archive too large: {source.name}"
                    )
                digest.update(chunk)
                output.write(chunk)
        if digest.hexdigest() != source.sha256:
            raise RuntimeError(f"Source checksum mismatch: {source.name}")
    except (OSError, RuntimeError):
        destination.unlink(missing_ok=True)
        raise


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


def _copy_notices(archive: Path, destination: Path) -> None:
    """
    Copy regular notice files and licenses referenced by Qt metadata.

    :param archive: Verified source archive.
    :type archive: pathlib.Path
    :param destination: Notice collection directory.
    :type destination: pathlib.Path
    :return: None.
    :rtype: None
    """

    count = 0
    with tarfile.open(archive, "r:*") as source:
        members = source.getmembers()
        names = {member.name: member for member in members}
        references: set[str] = set()
        for member in members:
            if not member.name.endswith("/qt_attribution.json"):
                continue
            if not member.isfile() or member.size > 4 * 1024 * 1024:
                raise RuntimeError(f"Unsafe attribution: {member.name}")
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
                        raise RuntimeError(
                            f"Invalid attribution: {member.name}"
                        )
                    name = posixpath.normpath(
                        posixpath.join(
                            posixpath.dirname(member.name), reference
                        )
                    )
                    if (
                        name not in names
                        or PurePosixPath(name).parts[0]
                        != PurePosixPath(member.name).parts[0]
                    ):
                        raise RuntimeError(
                            f"Missing attribution license: {reference}"
                        )
                    references.add(name)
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
    if not count:
        raise RuntimeError(f"No notices in source archive: {archive.name}")


def _copy_distribution_notices(destination: Path) -> None:
    """
    Retain installed Python distribution license files verbatim.

    :param destination: Notice collection directory.
    :type destination: pathlib.Path
    :return: None.
    :rtype: None
    """

    for name in _RUNTIME_DISTRIBUTIONS:
        distribution = importlib.metadata.distribution(name)
        for file in distribution.files or ():
            path = PurePosixPath(str(file))
            if not _notice_file(path) or ".dist-info" not in str(path):
                continue
            if path.is_absolute() or ".." in path.parts:
                raise RuntimeError(f"Unsafe distribution notice: {file}")
            source = Path(str(distribution.locate_file(file)))
            if source.is_symlink() or not source.is_file():
                raise RuntimeError(f"Missing distribution notice: {source}")
            target = destination / "python" / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


def _copy_rust_notices(helper: Path, destination: Path) -> None:
    """
    Collect notices from the helper's locked macOS Cargo graph.

    :param helper: Helper source root.
    :type helper: pathlib.Path
    :param destination: Notice collection directory.
    :type destination: pathlib.Path
    :return: None.
    :rtype: None
    """

    from scripts import build_common

    target = {
        "arm64": "aarch64-apple-darwin",
        "x86_64": "x86_64-apple-darwin",
    }[platform.machine()]
    metadata = json.loads(
        build_common.run(
            [
                "cargo",
                "metadata",
                "--offline",
                "--locked",
                "--format-version",
                "1",
                "--filter-platform",
                target,
            ],
            helper,
            root=helper,
            quiet=True,
        )
    )
    for package in metadata["packages"]:
        if package["source"] is None:
            continue
        root = Path(package["manifest_path"]).parent
        notices = [
            path
            for path in root.iterdir()
            if _notice_file(PurePosixPath(path.name))
        ]
        license_file = package.get("license_file")
        if license_file is not None:
            notices.append(root / license_file)
        if not notices:
            raise RuntimeError(f"No crate notices: {package['name']}")
        for source in set(notices):
            if (
                source.is_symlink()
                or not source.is_file()
                or not source.resolve().is_relative_to(root.resolve())
            ):
                raise RuntimeError(f"Unsafe crate notice: {source}")
            target_path = (
                destination
                / "rust"
                / f"{package['name']}-{package['version']}"
                / source.relative_to(root)
            )
            target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target_path)


def _copy_source_notices(archive: Path, destination: Path) -> None:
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
            comments = [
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
            if comments:
                target = destination.joinpath(*path.parts).with_suffix(
                    path.suffix + ".notices.txt"
                )
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"\n\n".join(comments) + b"\n")


def _manifest() -> list[dict[str, str]]:
    """
    Describe original archive names, URLs and pinned digests.

    :return: Source inventory.
    :rtype: list[dict[str, str]]
    """

    return [
        {"file": source.name, "url": source.url, "sha256": source.sha256}
        for source in SOURCES
    ]


def _build_info(bundle: Path) -> dict[str, object]:
    """
    Record build versions and embedded FFmpeg configuration.

    :param bundle: Compiled application.
    :type bundle: pathlib.Path
    :return: Architecture-specific build information.
    :rtype: dict[str, object]
    """

    configurations: dict[str, list[str]] = {}
    for name in _FFMPEG_LIBRARIES:
        data = (bundle / "Contents/MacOS" / name).read_bytes()
        configurations[name] = sorted(
            {
                value.decode("ascii")
                for value in data.split(b"\0")
                if value.startswith(b"--")
                and b"--enable-shared" in value
                and value.isascii()
            }
        )
        if not configurations[name]:
            raise RuntimeError(f"Missing FFmpeg build configuration: {name}")
    return {
        "architecture": platform.machine(),
        "python": sys.version,
        "macos": platform.mac_ver()[0],
        "packages": {
            name: importlib.metadata.version(name)
            for name in (
                "PySide6",
                "PySide6_Essentials",
                "PySide6_Addons",
                "shiboken6",
                "apsw-sqlite3mc",
                "cryptography",
                "Nuitka",
            )
        },
        "ffmpeg_configurations": configurations,
    }


def prepare(bundle: Path, archives: Path, helper: Path) -> None:
    """
    Keep sources outside the app; add only notices before signing.

    :param bundle: Compiled application.
    :type bundle: pathlib.Path
    :param archives: New source directory outside the application.
    :type archives: pathlib.Path
    :param helper: Helper source root.
    :type helper: pathlib.Path
    :return: None.
    :rtype: None
    """

    _check_versions(bundle)
    if archives.resolve().is_relative_to(bundle.resolve()):
        raise ValueError("Source archives must be outside the app bundle")
    resources = bundle / "Contents/Resources"
    if not resources.resolve().is_relative_to(bundle.resolve()):
        raise RuntimeError(f"External bundle resources: {resources}")
    root = resources / "ThirdParty"
    root.mkdir(mode=0o755)
    notices = root / "Notices"
    archives.mkdir()
    notices.mkdir()
    for source in SOURCES:
        path = archives / source.name
        _download(source, path)
        _copy_notices(path, notices)
        if source.name.startswith(
            ("SQLite3MultipleCiphers-", "ffmpeg-", "Python-")
        ):
            _copy_source_notices(path, notices)
    _copy_distribution_notices(notices)
    _copy_rust_notices(helper, notices)
    manifest = json.dumps(_manifest(), indent=2) + "\n"
    (archives / "sources.json").write_text(manifest, encoding="utf-8")
    (root / "sources.json").write_text(manifest, encoding="utf-8")
    (archives / f"build-info-{platform.machine()}.json").write_text(
        json.dumps(_build_info(bundle), indent=2) + "\n",
        encoding="utf-8",
    )
    (archives / "THIRD-PARTY-SOURCES.txt").write_text(
        f"These upstream source archives accompany swiftGuard {__version__}. "
        "sources.json records their original URLs and SHA-256 hashes. "
        "QtBase, QtImageFormats, QtMultimedia, QtSvg and PySide use 6.12.1; "
        "FFmpeg uses 9.0.2. Python and SQLite cipher sources also preserve "
        "their third-party notices. This is a conservative source collection, "
        "not a claim that every component was compiled into the app.\n\n"
        "Qt's qt5-v6.12.1 archive contains coin/provisioning, including "
        "common/macos/install-ffmpeg-macos.sh, common/shared/"
        "ffmpeg_config_options.txt and common/unix/"
        "ffmpeg-installation-utils.sh. Use build-info-arm64.json and "
        "build-info-x86_64.json for the observed wheel versions and embedded "
        "FFmpeg configurations. Qt and PySide build instructions are in the "
        "respective source archives. swiftGuard's own build instructions, "
        "source and Cargo.lock are in the release's tagged GitHub source "
        "tree; see docs/reference/BUILD-REFERENCE.md and INSTALL.md. "
        "Rebuild with your own signing keys; private release keys are not "
        "needed or provided.\n\n"
        "The app includes verbatim notices under Contents/Resources/"
        "ThirdParty/Notices and ACKNOWLEDGEMENTS.md. Source archives are "
        "distributed separately as " + SOURCE_ASSET + " at "
        "https://github.com/Lennolium/swiftGuard/releases/tag/"
        f"v{__version__} . "
        "Exact wheel source revisions and downstream modifications must "
        "still be checked against upstream build provenance before "
        "publication; this inventory is not a compliance certification.\n",
        encoding="utf-8",
    )
    (root / "README.txt").write_text(
        "Notices contains verbatim third-party license and attribution "
        "files. sources.json identifies the source archives provided "
        "separately as " + SOURCE_ASSET + " at "
        "https://github.com/Lennolium/swiftGuard/releases/tag/"
        f"v{__version__} . "
        "See Contents/Resources/ACKNOWLEDGEMENTS.md for the inventory.\n",
        encoding="utf-8",
    )


def verify_package(directory: Path, architecture: str) -> None:
    """
    Validate signed checksum paths before shell verification.

    :param directory: Downloaded architecture artifact directory.
    :type directory: pathlib.Path
    :param architecture: Expected package architecture.
    :type architecture: str
    :return: None.
    :rtype: None
    """

    expected = {
        f"swiftGuard-{architecture}.pkg",
        *(f"third-party-sources/{source.name}" for source in SOURCES),
        "third-party-sources/sources.json",
        "third-party-sources/THIRD-PARTY-SOURCES.txt",
        f"third-party-sources/build-info-{architecture}.json",
    }
    lines = (directory / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    paths: list[str] = []
    for line in lines:
        digest, separator, name = line.partition("  ")
        if (
            separator != "  "
            or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest)
            or name not in expected
        ):
            raise ValueError("Unexpected release checksum entry")
        paths.append(name)
    if len(paths) != len(expected) or set(paths) != expected:
        raise ValueError("Incomplete or duplicate release checksums")
    for name in paths:
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Non-regular release file: {name}")


def assemble(packages: Path, release: Path) -> None:
    """
    Merge architecture inventories into one source download.

    :param packages: Parent of both downloaded artifact directories.
    :type packages: pathlib.Path
    :param release: Final release output directory.
    :type release: pathlib.Path
    :return: None.
    :rtype: None
    """

    with tarfile.open(release / SOURCE_ASSET, "x:gz") as archive:
        common = [source.name for source in SOURCES] + [
            "sources.json",
            "THIRD-PARTY-SOURCES.txt",
        ]
        arm = packages / "package-arm64/third-party-sources"
        intel = packages / "package-x86_64/third-party-sources"
        for name in common:
            first, second = arm / name, intel / name
            with first.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            with second.open("rb") as stream:
                other = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != other:
                raise RuntimeError(f"Architecture source mismatch: {name}")
            pinned = next(
                (source.sha256 for source in SOURCES if source.name == name),
                None,
            )
            if pinned is not None and digest != pinned:
                raise RuntimeError(f"Source checksum mismatch: {name}")
            if (
                name == "sources.json"
                and json.loads(first.read_text()) != _manifest()
            ):
                raise RuntimeError("Unexpected source manifest")
            archive.add(first, arcname=name, recursive=False)
        for architecture, root in (("arm64", arm), ("x86_64", intel)):
            path = root / f"build-info-{architecture}.json"
            if json.loads(path.read_text())["architecture"] != architecture:
                raise RuntimeError("Source build architecture mismatch")
            archive.add(path, arcname=path.name, recursive=False)


def main() -> None:
    """
    Verify signed artifact paths or assemble separate sources.

    :return: None.
    :rtype: None
    """

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("verify-package")
    verify.add_argument("directory", type=Path)
    verify.add_argument("architecture", choices=("arm64", "x86_64"))
    assembly = commands.add_parser("assemble")
    assembly.add_argument("packages", type=Path)
    assembly.add_argument("release", type=Path)
    args = parser.parse_args()
    if args.command == "verify-package":
        verify_package(args.directory, args.architecture)
    else:
        assemble(args.packages, args.release)


if __name__ == "__main__":
    main()
