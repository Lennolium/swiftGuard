#!/usr/bin/env python3

"""
scripts/build_third_party.py: Prepare separate sources and app notices.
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
import hashlib
import importlib.metadata
import json
import platform
import sys
import tarfile
from pathlib import Path

from scripts import (
    archive_notices,
    crate_notices,
    distribution_notices,
    source_comment_notices,
    source_downloads,
    upstream_sources,
)

_notice_file = archive_notices._notice_file
_copy_notices = archive_notices._copy_notices
_RUNTIME_DISTRIBUTIONS = distribution_notices._RUNTIME_DISTRIBUTIONS
_copy_distribution_notices = distribution_notices._copy_distribution_notices
_copy_rust_notices = crate_notices._copy_rust_notices
_copy_source_notices = source_comment_notices._copy_source_notices
SOURCES = upstream_sources.SOURCES
Source = upstream_sources.Source
_download = source_downloads._download
_source_opener = source_downloads._source_opener
SOURCE_ASSET = "third-party-sources.tar.gz"
_FFMPEG_LIBRARIES = (
    "libavcodec.63.dylib",
    "libavformat.63.dylib",
    "libavutil.61.dylib",
    "libswresample.7.dylib",
    "libswscale.10.dylib",
)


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


def verify_package(
    directory: Path,
    architecture: str,
) -> None:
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
    paths = _checksum_paths(
        (directory / "SHA256SUMS").read_text(encoding="ascii").splitlines(),
        expected,
    )
    for name in paths:
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Non-regular release file: {name}")


def _checksum_paths(
    lines: list[str],
    expected: set[str],
) -> list[str]:
    """
    Validate checksum entries and return listed relative paths.

    :param lines: Lines from the signed checksum manifest.
    :type lines: list[str]
    :param expected: Exact set of permitted release paths.
    :type expected: set[str]
    :return: Validated paths in manifest order.
    :rtype: list[str]
    """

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
    return paths


def assemble(
    packages: Path,
    release: Path,
) -> None:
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
        arm = packages / "package-arm64/third-party-sources"
        intel = packages / "package-x86_64/third-party-sources"
        _add_matching_sources(archive, arm, intel)
        for architecture, root in (("arm64", arm), ("x86_64", intel)):
            _add_build_info(archive, root, architecture)


def _add_matching_sources(
    archive: tarfile.TarFile,
    arm: Path,
    intel: Path,
) -> None:
    """
    Verify common source inventories before adding each file once.

    :param archive: Source archive being assembled.
    :type archive: tarfile.TarFile
    :param arm: ARM64 third-party source directory.
    :type arm: pathlib.Path
    :param intel: x86_64 third-party source directory.
    :type intel: pathlib.Path
    :return: None.
    :rtype: None
    """

    common = [source.name for source in SOURCES] + [
        "sources.json",
        "THIRD-PARTY-SOURCES.txt",
    ]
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


def _add_build_info(
    archive: tarfile.TarFile,
    root: Path,
    architecture: str,
) -> None:
    """
    Verify and add build provenance for one architecture.

    :param archive: Source archive being assembled.
    :type archive: tarfile.TarFile
    :param root: Architecture-specific source directory.
    :type root: pathlib.Path
    :param architecture: Expected package architecture.
    :type architecture: str
    :return: None.
    :rtype: None
    """

    path = root / f"build-info-{architecture}.json"
    if json.loads(path.read_text())["architecture"] != architecture:
        raise RuntimeError("Source build architecture mismatch")
    archive.add(path, arcname=path.name, recursive=False)


def prepare(
    bundle: Path,
    archives: Path,
    helper: Path,
) -> None:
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
        f"distributed separately as {SOURCE_ASSET} at "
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
        f"separately as {SOURCE_ASSET} at "
        "https://github.com/Lennolium/swiftGuard/releases/tag/"
        f"v{__version__} . "
        "See Contents/Resources/ACKNOWLEDGEMENTS.md for the inventory.\n",
        encoding="utf-8",
    )


def _check_versions(bundle: Path) -> None:
    """
    Require sources matching interpreter and native library versions.

    :param bundle: Compiled application.
    :type bundle: pathlib.Path
    :return: None.
    :rtype: None
    """

    _check_runtime_versions()
    _check_ffmpeg_libraries(bundle)


def _check_runtime_versions() -> None:
    """
    Require supported interpreter, package, and Qt versions.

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


def _check_ffmpeg_libraries(bundle: Path) -> None:
    """
    Require the expected FFmpeg libraries, license, and version.

    :param bundle: Compiled application.
    :type bundle: pathlib.Path
    :return: None.
    :rtype: None
    """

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


if __name__ == "__main__":
    main()
