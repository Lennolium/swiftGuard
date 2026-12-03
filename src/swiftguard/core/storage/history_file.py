#!/usr/bin/env python3

"""
storage/history_file.py: Open SQLite in a verified private directory.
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
import select
import sqlite3
import stat
import sys
from contextlib import ExitStack
from pathlib import Path


def _private_file(name: str, directory: int) -> os.stat_result:
    """
    Verify the directory entry without opening or modifying its target.

    :param name: Database or SQLite sidecar basename.
    :type name: str
    :param directory: Pinned private parent directory.
    :type directory: int
    :return: Verified regular file metadata.
    :rtype: os.stat_result
    :raises OSError: If the entry is missing or unsafe.
    """

    info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_nlink != 1
        or stat.S_IMODE(info.st_mode) != 0o600
    ):
        raise OSError("History requires a private, singly linked regular file")
    return info


def open_history(
    path: Path, identity: tuple[int, int] | None
) -> tuple[sqlite3.Connection, tuple[int, int]]:
    """
    Pin the private namespace before SQLite opens its file by name.

    :param path: Persistent history database.
    :type path: pathlib.Path
    :param identity: Required startup device/inode for the live writer.
    :type identity: tuple[int, int] or None
    :return: Verified connection and file identity.
    :rtype: tuple[sqlite3.Connection, tuple[int, int]]
    :raises OSError: If the path is unsafe or changes during open.
    :raises sqlite3.Error: If SQLite cannot open the verified file.
    """

    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with ExitStack() as stack:
        directory = os.open(
            path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        )
        stack.callback(os.close, directory)
        parent = os.fstat(directory)
        if parent.st_uid != os.geteuid() or parent.st_mode & 0o077:
            raise OSError("History requires a private owned directory")
        try:
            _private_file(path.name, directory)
        except FileNotFoundError:
            if identity is not None:
                raise
            os.close(
                os.open(
                    path.name,
                    os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=directory,
                )
            )
        target = path.absolute()
        watcher = None
        if sys.platform == "darwin":
            # The volume/file-ID directory survives ancestor renames. A
            # vnode watch also catches replacing and restoring a name
            # between the file checks (including SQLite journal names).
            target = (
                Path("/.vol")
                / str(parent.st_dev)
                / str(parent.st_ino)
                / path.name
            )
            watcher = select.kqueue()
            stack.callback(watcher.close)
            watcher.control(
                [
                    select.kevent(
                        directory,
                        filter=select.KQ_FILTER_VNODE,
                        flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                        fflags=select.KQ_NOTE_WRITE
                        | select.KQ_NOTE_ATTRIB
                        | select.KQ_NOTE_DELETE
                        | select.KQ_NOTE_RENAME,
                    )
                ],
                0,
                0,
            )
        expected = _private_file(path.name, directory)
        actual = (expected.st_dev, expected.st_ino)
        if identity is not None and actual != identity:
            raise OSError("History database replaced before writer startup")
        for suffix in ("-journal", "-wal", "-shm"):
            try:
                _private_file(path.name + suffix, directory)
            except FileNotFoundError:
                continue
        if not os.path.samestat(parent, target.parent.stat()):
            raise OSError("History directory identity changed")
        with ExitStack() as failure:
            connection = sqlite3.connect(
                target.as_uri() + "?mode=rw", timeout=5, uri=True
            )
            failure.callback(connection.close)
            if (
                not os.path.samestat(parent, path.parent.lstat())
                or not os.path.samestat(
                    expected, _private_file(path.name, directory)
                )
                or (watcher is not None and watcher.control(None, 1, 0))
            ):
                raise OSError("History namespace changed during open")
            failure.pop_all()
            return connection, actual
