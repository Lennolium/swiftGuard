#!/usr/bin/env python3

"""
scripts/distribution_notices.py: Copy distribution notices.

Retain installed distributions' license files as verbatim notices.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import importlib.metadata
import shutil
from pathlib import Path, PurePosixPath

from scripts.archive_notices import _notice_file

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
