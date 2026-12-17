#!/usr/bin/env python3

"""
scripts/crate_notices.py: Collect locked Cargo graph notices.

Retain notices for the helper's platform-specific locked crate graph.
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
import platform
import shutil
from pathlib import Path, PurePosixPath
from typing import Any

from scripts import build_common
from scripts.archive_notices import _notice_file


def _copy_rust_notices(
    helper: Path,
    destination: Path,
) -> None:
    """
    Collect notices from the helper's locked macOS Cargo graph.

    :param helper: Helper source root.
    :type helper: pathlib.Path
    :param destination: Notice collection directory.
    :type destination: pathlib.Path
    :return: None.
    :rtype: None
    """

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
        _copy_crate_notices(package, destination)


def _copy_crate_notices(
    package: dict[str, Any],
    destination: Path,
) -> None:
    """
    Copy the verified notice files for one registry crate.

    :param package: Cargo package metadata.
    :type package: dict[str, typing.Any]
    :param destination: Notice collection directory.
    :type destination: pathlib.Path
    :return: None.
    :rtype: None
    """

    if package["source"] is None:
        return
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
