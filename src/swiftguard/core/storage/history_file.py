#!/usr/bin/env python3

"""
storage/history_file.py: Open SQLite in a verified private directory.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import os
import select
import stat
import sys
from contextlib import ExitStack
from pathlib import Path

import apsw


def _key_connection(
    connection: apsw.Connection,
    key: bytes,
) -> apsw.Connection:
    """
    Enable authenticated encryption before accessing database content.

    :param connection: Newly opened APSW connection.
    :type connection: apsw.Connection
    :param key: Domain-separated 256-bit history key.
    :type key: bytes
    :return: Configured connection.
    :rtype: apsw.Connection
    :raises ValueError: If the key length is invalid.
    :raises apsw.Error: If required cipher features are unavailable.
    """

    if len(key) != 32:
        raise ValueError("History encryption key must be 256 bits")
    if connection.pragma("cipher", "sqlcipher") != "sqlcipher":
        raise apsw.Error("SQLCipher-compatible cipher is unavailable")
    cipher_options = (
        ("legacy", 0),
        ("kdf_iter", 256_000),
        ("kdf_algorithm", 2),
        ("hmac_use", 1),
        ("hmac_algorithm", 2),
        ("hmac_algorithm_compat", 1),
    )
    for name, value in cipher_options:
        if connection.pragma(name, value) != str(value):
            raise apsw.Error(f"History cipher option rejected: {name}")
    if connection.pragma("hexkey", key.hex()) != "ok":
        raise apsw.Error("History encryption key was rejected")
    connection.pragma("temp_store", 2)
    if connection.pragma("temp_store") != 2:
        raise apsw.Error("History temporary storage is not memory-only")
    connection.set_busy_timeout(5000)
    return connection


def _private_file(
    name: str,
    directory: int,
) -> os.stat_result:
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


def _roll_back_journal(
    name: str,
    directory: int,
    target: Path,
    identity: tuple[int, int] | None,
    key: bytes,
) -> None:
    """
    Let SQLite restore an interrupted transaction before pinning.

    Rollback deletes the journal, so it must finish before the
    namespace watch starts. Page HMACs reject journal pages that were
    not written with this key.

    :param name: Database basename.
    :type name: str
    :param directory: Pinned private parent directory.
    :type directory: int
    :param target: Pinned database path passed to SQLite.
    :type target: pathlib.Path
    :param identity: Required startup device/inode for the live writer.
    :type identity: tuple[int, int] or None
    :param key: Purpose-derived, 256-bit history encryption key.
    :type key: bytes
    :return: None.
    :rtype: None
    :raises OSError: If an entry is unsafe or the database changes.
    :raises apsw.Error: If the journal cannot be authenticated.
    """

    try:
        _private_file(name + "-journal", directory)
    except FileNotFoundError:
        return
    before = _private_file(name, directory)
    if identity is not None and (before.st_dev, before.st_ino) != identity:
        raise OSError("History database replaced before writer startup")
    connection = apsw.Connection(
        target.as_uri() + "?mode=rw",
        flags=apsw.SQLITE_OPEN_READWRITE | apsw.SQLITE_OPEN_URI,
        statementcachesize=0,
    )
    try:
        _key_connection(connection, key).pragma("user_version")
    finally:
        connection.close()
    if not os.path.samestat(before, _private_file(name, directory)):
        raise OSError("History database replaced during recovery")


def open_history(
    path: Path,
    identity: tuple[int, int] | None,
    key: bytes,
) -> tuple[apsw.Connection, tuple[int, int]]:
    """
    Pin the private namespace before SQLite opens its file by name.

    :param path: Persistent history database.
    :type path: pathlib.Path
    :param identity: Required startup device/inode for the live writer.
    :type identity: tuple[int, int] or None
    :param key: Purpose-derived, 256-bit history encryption key.
    :type key: bytes
    :return: Verified encrypted connection and file identity.
    :rtype: tuple[apsw.Connection, tuple[int, int]]
    :raises OSError: If the path is unsafe or changes during open.
    :raises apsw.Error: If SQLCipher cannot open the verified file.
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
        if sys.platform == "darwin":
            # The volume/file-ID directory survives ancestor renames.
            target = (
                Path("/.vol")
                / str(parent.st_dev)
                / str(parent.st_ino)
                / path.name
            )
        _roll_back_journal(path.name, directory, target, identity, key)
        watcher = None
        if sys.platform == "darwin":
            # A vnode watch catches replacing and restoring a name
            # between the file checks (including SQLite journal names).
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
            connection = _key_connection(
                apsw.Connection(
                    target.as_uri() + "?mode=rw",
                    flags=apsw.SQLITE_OPEN_READWRITE | apsw.SQLITE_OPEN_URI,
                    statementcachesize=0,
                ),
                key,
            )
            failure.callback(connection.close)
            connection.pragma("user_version")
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
