#!/usr/bin/env python3

"""
scripts/upstream_sources.py: Identify pinned upstream source archives.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

from dataclasses import dataclass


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
