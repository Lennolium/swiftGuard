#!/usr/bin/python3

"""
scripts/install_production.py: Deploy an approved local build.

The wrappers capture this code before approval and pass it to Python -c.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

# Imports.
import ctypes
import errno
import fcntl
import hashlib
import json
import os
import plistlib
import pwd
import re
import shutil
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import NoReturn, TypedDict

LABEL = "dev.lennolium.swiftguardhelper"
BASE = Path("/Library/Application Support/dev.lennolium.swiftguard")
APP = BASE / "swiftGuard.app"
HELPER = Path("/Library/PrivilegedHelperTools/swiftGuardhelper")
LEGACY_HELPER = HELPER.parent / LABEL
PLIST = Path("/Library/LaunchDaemons") / (LABEL + ".plist")
TRUST = BASE / "production-trust.json"
STATE = BASE / "helper-state"
RUNTIME = BASE / "helper-run"
ENV = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
MAX_ENTRIES = 100_000
MAX_BYTES = 8 << 30
EnrollmentRecord = tuple[str, int, int, bytes]
EnrollmentSnapshot = tuple[EnrollmentRecord, ...]


class Manifest(TypedDict):
    """
    Release manifest fields after complete validation.
    """

    version: int
    app_profile: str
    app_bundle: str
    app_cdhash: str
    helper_binary: str
    helper_cdhash: str
    helper_sha256: str


def fail(message: str) -> NoReturn:
    """
    Reject deployment with a diagnostic suitable for the installer.

    :param message: Fixed failure description.
    :type message: str
    :return: Never; always raises ValueError.
    :rtype: NoReturn
    :raises ValueError: For the rejected deployment.
    """

    raise ValueError(message)


def strict_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """
    Reject duplicate keys while decoding security-sensitive JSON.

    :param pairs: JSON object entries in their original order.
    :type pairs: list[tuple[str, object]]
    :return: Decoded object with unique keys.
    :rtype: dict[str, object]
    """

    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            fail("Duplicate JSON field")
        result[key] = value
    return result


def decode_manifest(data: bytes) -> Manifest:
    """
    Validate the bounded manifest and its fixed artifact identities.

    :param data: JSON manifest bytes.
    :type data: bytes
    :return: Validated manifest.
    :rtype: Manifest
    """

    if len(data) > 4096:
        fail("Manifest too large")
    manifest = validate_manifest_structure(
        json.loads(data, object_pairs_hook=strict_object)
    )
    validate_manifest_identity(manifest)
    digests = validate_manifest_digests(manifest)
    return {
        "version": 1,
        "app_profile": "certificate_pinned_v1",
        "app_bundle": "swiftGuard.app",
        "helper_binary": "swiftguardhelper",
        "app_cdhash": digests["app_cdhash"],
        "helper_cdhash": digests["helper_cdhash"],
        "helper_sha256": digests["helper_sha256"],
    }


def validate_manifest_structure(manifest: object) -> dict[str, object]:
    """
    Validate the manifest fields and version.

    :param manifest: Decoded manifest.
    :type manifest: object
    :return: Manifest with the exact required fields.
    :rtype: dict[str, object]
    """

    if not isinstance(manifest, dict) or set(manifest) != {
        "version",
        "app_profile",
        "app_bundle",
        "app_cdhash",
        "helper_binary",
        "helper_cdhash",
        "helper_sha256",
    }:
        fail("Unexpected manifest fields")
    if type(manifest["version"]) is not int or manifest["version"] != 1:
        fail("Unsupported manifest version")
    return manifest


def validate_manifest_identity(manifest: dict[str, object]) -> None:
    """
    Validate the fixed manifest profile and artifact names.

    :param manifest: Structurally validated manifest.
    :type manifest: dict[str, object]
    :return: None.
    :rtype: None
    """

    if manifest["app_profile"] != "certificate_pinned_v1":
        fail("Unsupported app identity profile")
    if (
        manifest["app_bundle"] != "swiftGuard.app"
        or manifest["helper_binary"] != "swiftguardhelper"
    ):
        fail("Unexpected artifact names")


def validate_manifest_digests(
    manifest: dict[str, object],
) -> dict[str, str]:
    """
    Validate the manifest identity digests.

    :param manifest: Structurally validated manifest.
    :type manifest: dict[str, object]
    :return: Validated identity digests.
    :rtype: dict[str, str]
    """

    digests: dict[str, str] = {}
    for field, length in (
        ("app_cdhash", 40),
        ("helper_cdhash", 40),
        ("helper_sha256", 64),
    ):
        digest = manifest[field]
        if not isinstance(digest, str) or not re.fullmatch(
            "[0-9a-f]{" + str(length) + "}", digest
        ):
            fail("Invalid identity digest")
        digests[field] = digest
    return digests


def check_acl_entry(
    lib: ctypes.CDLL,
    entry: ctypes.c_void_p,
) -> None:
    """
    Reject write-permitting or unverifiable ACL entries.

    :param lib: Configured macOS ACL library.
    :type lib: ctypes.CDLL
    :param entry: ACL entry pointer.
    :type entry: ctypes.c_void_p
    :return: None.
    :rtype: None
    """

    tag = ctypes.c_uint()
    permissions = ctypes.c_void_p()
    if (
        lib.acl_get_tag_type(entry, ctypes.byref(tag)) != 0
        or lib.acl_get_permset(entry, ctypes.byref(permissions)) != 0
    ):
        fail("Cannot read ACL permissions")
    if tag.value == 1:
        for bit in (2, 4, 5, 6, 8, 10, 12, 13):
            if lib.acl_get_perm_np(permissions, 1 << bit) != 0:
                fail("Write-permitting or unverifiable ACL")


def no_write_acl(fd: int) -> None:
    """
    Match the helper's fail-closed macOS extended write-ACL policy.

    :param fd: Open descriptor for the protected entry.
    :type fd: int
    :return: None.
    :rtype: None
    """

    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    pointer = ctypes.c_void_p
    lib.acl_get_fd_np.argtypes = [ctypes.c_int, ctypes.c_uint]
    lib.acl_get_fd_np.restype = pointer
    lib.acl_get_entry.argtypes = [
        pointer,
        ctypes.c_int,
        ctypes.POINTER(pointer),
    ]
    lib.acl_get_tag_type.argtypes = [pointer, ctypes.POINTER(ctypes.c_uint)]
    lib.acl_get_permset.argtypes = [pointer, ctypes.POINTER(pointer)]
    lib.acl_get_perm_np.argtypes = [pointer, ctypes.c_uint]
    lib.acl_free.argtypes = [pointer]
    acl = lib.acl_get_fd_np(fd, 0x100)
    if not acl:
        if ctypes.get_errno() == errno.ENOENT:
            return
        fail("Cannot verify extended ACL")
    try:
        index = 0
        while True:
            entry = pointer()
            if lib.acl_get_entry(acl, index, ctypes.byref(entry)) != 0:
                if ctypes.get_errno() == errno.EINVAL:
                    break
                fail("Cannot read extended ACL")
            index = -1
            check_acl_entry(lib, entry)
    finally:
        lib.acl_free(acl)


def trusted_fd(fd: int) -> os.stat_result:
    """
    Require a root-owned, non-writable regular file or directory.

    :param fd: Open descriptor to validate.
    :type fd: int
    :return: Verified file metadata.
    :rtype: os.stat_result
    """

    metadata = os.fstat(fd)
    if metadata.st_uid != 0 or metadata.st_mode & 0o022:
        fail("Non-root-owned or writable deployment path")
    if not stat.S_ISDIR(metadata.st_mode) and not (
        stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1
    ):
        fail("Unsafe deployment entry")
    no_write_acl(fd)
    return metadata


def open_path(
    path: str | Path,
    protected: bool = False,
    directory: bool = False,
) -> int:
    """
    Open every path component without following symbolic links.

    :param path: Canonical absolute path.
    :type path: str or pathlib.Path
    :param protected: Require root-protected path components.
    :type protected: bool
    :param directory: Require the final component to be a directory.
    :type directory: bool
    :return: Open descriptor; the caller must close it.
    :rtype: int
    """

    path = os.fspath(path)
    if not path.startswith("/") or any(
        part in ("", ".", "..") for part in path.split("/")[1:]
    ):
        fail("Noncanonical absolute path")
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        if protected:
            trusted_fd(fd)
        parts = path.split("/")[1:]
        for index, name in enumerate(parts):
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            if index < len(parts) - 1 or directory:
                flags |= os.O_DIRECTORY
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            if protected:
                trusted_fd(fd)
        return fd
    except BaseException:
        os.close(fd)
        raise


def check_path(
    path: str | Path,
    directory: bool = False,
) -> None:
    """
    Validate a protected path and close its verified descriptor.

    :param path: Canonical absolute path.
    :type path: str or pathlib.Path
    :param directory: Require a directory.
    :type directory: bool
    :return: None.
    :rtype: None
    """

    fd = open_path(path, protected=True, directory=directory)
    os.close(fd)


def read_bounded(
    fd: int,
    limit: int,
) -> bytes:
    """
    Read an open file, rejecting content beyond the given limit.

    :param fd: Open source descriptor.
    :type fd: int
    :param limit: Maximum number of bytes.
    :type limit: int
    :return: File contents.
    :rtype: bytes
    """

    with os.fdopen(os.dup(fd), "rb") as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        fail("Input too large")
    return data


def copy_regular_file(
    fd: int,
    metadata: os.stat_result,
    destination: Path,
    budget: list[int],
) -> None:
    """
    Copy one regular artifact with bounded size and fixed permissions.

    :param fd: Open source descriptor.
    :type fd: int
    :param metadata: Source metadata captured before copying.
    :type metadata: os.stat_result
    :param destination: Destination path.
    :type destination: pathlib.Path
    :param budget: Remaining entry and byte limits.
    :type budget: list[int]
    :return: None.
    :rtype: None
    """

    budget[1] -= metadata.st_size
    if budget[1] < 0:
        fail("Bundle byte limit exceeded")
    mode = 0o555 if metadata.st_mode & 0o111 else 0o444
    target = os.open(
        destination,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        mode,
    )
    try:
        with (
            os.fdopen(os.dup(fd), "rb") as source,
            os.fdopen(os.dup(target), "wb") as output,
        ):
            remaining = metadata.st_size
            while remaining:
                chunk = source.read(min(1 << 20, remaining))
                if not chunk:
                    fail("Artifact changed during copy")
                output.write(chunk)
                remaining -= len(chunk)
            if source.read(1):
                fail("Artifact grew during copy")
        os.fsync(target)
        trusted_fd(target)
    finally:
        os.close(target)


def copy_entry(
    source_parent: int,
    name: str,
    destination: Path,
    budget: list[int],
    depth: int = 0,
) -> None:
    """
    Copy a bounded artifact tree without following or accepting links.

    :param source_parent: Open source directory descriptor.
    :type source_parent: int
    :param name: Source entry name.
    :type name: str
    :param destination: Destination path.
    :type destination: pathlib.Path
    :param budget: Remaining entry and byte limits.
    :type budget: list[int]
    :param depth: Current tree depth.
    :type depth: int
    :return: None.
    :rtype: None
    """

    if depth > 64 or budget[0] <= 0:
        fail("Bundle entry/depth limit exceeded")
    budget[0] -= 1
    fd = os.open(
        name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=source_parent
    )
    try:
        metadata = os.fstat(fd)
        if stat.S_ISDIR(metadata.st_mode):
            destination.mkdir(mode=0o755)
            for child in os.listdir(fd):
                copy_entry(fd, child, destination / child, budget, depth + 1)
            check_path(destination, directory=True)
        elif stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1:
            copy_regular_file(fd, metadata, destination, budget)
        else:
            fail(
                "Bundle symlinks, hardlinks and special entries are prohibited"
            )
    finally:
        os.close(fd)


def run(*arguments: str) -> None:
    """
    Run a bounded deployment command with a sanitized environment.

    :param arguments: Executable and its arguments.
    :type arguments: tuple[str, ...]
    :return: None.
    :rtype: None
    """

    subprocess.run(
        arguments, check=True, env=ENV, stdin=subprocess.DEVNULL, timeout=180
    )


def sha256(path: str | Path) -> str:
    """
    Hash a verified protected file through its open descriptor.

    :param path: Canonical protected file path.
    :type path: str or pathlib.Path
    :return: Lowercase SHA-256 digest.
    :rtype: str
    """

    fd = open_path(path, protected=True)
    try:
        digest = hashlib.sha256()
        with os.fdopen(os.dup(fd), "rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                digest.update(block)
        return digest.hexdigest()
    finally:
        os.close(fd)


def write_new(
    path: str | Path,
    data: bytes,
    mode: int,
) -> None:
    """
    Create, sync and verify a protected file without following links.

    :param path: Destination path.
    :type path: str or pathlib.Path
    :param data: Bytes to write.
    :type data: bytes
    :param mode: File creation permissions.
    :type mode: int
    :return: None.
    :rtype: None
    """

    fd = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode
    )
    try:
        with os.fdopen(os.dup(fd), "wb") as output:
            output.write(data)
        os.fsync(fd)
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
        trusted_fd(fd)
    finally:
        os.close(fd)


def console_uid() -> int:
    """
    Resolve the active console account without trusting the environment.

    :return: Eligible console account UID.
    :rtype: int
    """

    system = ctypes.CDLL(
        "/System/Library/Frameworks/SystemConfiguration.framework/SystemConfiguration"
    )
    core = ctypes.CDLL(
        "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
    )
    pointer = ctypes.c_void_p
    system.SCDynamicStoreCopyConsoleUser.argtypes = [
        pointer,
        ctypes.POINTER(ctypes.c_uint),
        ctypes.POINTER(ctypes.c_uint),
    ]
    system.SCDynamicStoreCopyConsoleUser.restype = pointer
    core.CFRelease.argtypes = [pointer]
    uid, gid = ctypes.c_uint(), ctypes.c_uint()
    name = system.SCDynamicStoreCopyConsoleUser(
        None, ctypes.byref(uid), ctypes.byref(gid)
    )
    if not name:
        fail("No active console account")
    core.CFRelease(name)
    try:
        account = pwd.getpwuid(uid.value)
    except KeyError:
        fail("Console account does not exist")
    if (
        uid.value < 501
        or account.pw_uid != uid.value
        or account.pw_gid != gid.value
        or (
            account.pw_name in ("root", "loginwindow", "_mbsetupuser")
            or account.pw_name.startswith("_")
        )
    ):
        fail("Console account is not eligible")
    return uid.value


def validate_enrollment_record(
    record: object,
    kind: str,
    uid: int,
) -> None:
    """
    Validate one decoded enrollment record.

    :param record: Decoded enrollment record.
    :type record: object
    :param kind: Enrollment record kind.
    :type kind: str
    :param uid: Authorized console UID.
    :type uid: int
    :return: None.
    :rtype: None
    """

    fields = (
        {"version", "uid", "public_key"}
        if kind == "request-key"
        else {"version", "uid"}
    )
    if (
        not isinstance(record, dict)
        or set(record) != fields
        or (
            type(record["version"]) is not int
            or record["version"] != 1
            or type(record["uid"]) is not int
            or record["uid"] != uid
        )
    ):
        fail("Malformed enrollment record")
    if kind == "request-key":
        validate_enrollment_public_key(record["public_key"])


def validate_enrollment_public_key(public_key: object) -> None:
    """
    Validate the encoded enrollment public key.

    :param public_key: Decoded public key value.
    :type public_key: object
    :return: None.
    :rtype: None
    """

    if not isinstance(public_key, str) or not re.fullmatch(
        "04[0-9a-f]{128}", public_key
    ):
        fail("Malformed enrollment public key")


def enrollment_record_snapshot(
    path: Path,
    kind: str,
    uid: int,
) -> EnrollmentRecord:
    """
    Validate and snapshot one existing enrollment record.

    :param path: Enrollment record path.
    :type path: pathlib.Path
    :param kind: Enrollment record kind.
    :type kind: str
    :param uid: Authorized console UID.
    :type uid: int
    :return: Record kind, file identity, and original bytes.
    :rtype: EnrollmentRecord
    """

    fd = open_path(path, protected=True)
    try:
        metadata = os.fstat(fd)
        if metadata.st_mode & 0o077:
            fail("Unsafe enrollment record permissions")
        data = read_bounded(fd, 512)
        record = json.loads(data, object_pairs_hook=strict_object)
        validate_enrollment_record(record, kind, uid)
        return (kind, metadata.st_dev, metadata.st_ino, data)
    finally:
        os.close(fd)


def enrollment_snapshot(uid: int) -> EnrollmentSnapshot | None:
    """
    Check enrollment records without repairing interrupted state.

    :param uid: Authorized console UID.
    :type uid: int
    :return: Validated record snapshots, or None if absent.
    :rtype: EnrollmentSnapshot or None
    """

    if not os.path.lexists(STATE):
        return None
    check_path(STATE, directory=True)
    if STATE.stat().st_mode & 0o077:
        fail("Unsafe enrollment directory permissions")
    for name in (
        f"enrollment-pending-{uid}.json",
        f"request-key-pending-{uid}.json",
    ):
        if os.path.lexists(STATE / name):
            fail(
                "Interrupted enrollment requires explicit "
                "administrator recovery"
            )
    result: list[EnrollmentRecord] = []
    for kind in ("request-key", "enrollment-permit"):
        path = STATE / f"{kind}-{uid}.json"
        if not os.path.lexists(path):
            continue
        result.append(enrollment_record_snapshot(path, kind, uid))
    if len(result) > 1:
        fail("Conflicting enrollment key and permit")
    return tuple(result)


def authorize_enrollment(uid: int) -> None:
    """
    Authorize the console UID without replacing existing enrollment.

    :param uid: Authorized console UID.
    :type uid: int
    :return: None.
    :rtype: None
    """

    existing = enrollment_snapshot(uid)
    if existing:
        return
    if not os.path.lexists(STATE):
        STATE.mkdir(mode=0o700)
        check_path(STATE, directory=True)
        parent = open_path(STATE.parent, protected=True, directory=True)
        try:
            os.fsync(parent)
            fcntl.fcntl(parent, fcntl.F_FULLFSYNC)
        finally:
            os.close(parent)
    pending = STATE / f"enrollment-pending-{uid}.json"
    permit = STATE / f"enrollment-permit-{uid}.json"
    # A staging crash leaves a marker neither component clears.
    write_new(
        pending,
        json.dumps({"version": 1, "uid": uid}, sort_keys=True).encode()
        + b"\n",
        0o600,
    )
    fd = open_path(STATE, protected=True, directory=True)
    try:
        os.fsync(fd)
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
        os.rename(pending, permit)
        os.fsync(fd)
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
    finally:
        os.close(fd)


def all_enrollment_snapshot() -> (
    tuple[tuple[int, EnrollmentSnapshot | None], ...] | None
):
    """
    Validate and snapshot all enrollment records before replacement.

    :return: Per-user snapshots, or None if the directory is absent.
    :rtype: tuple[tuple[int, EnrollmentSnapshot or None], ...] or None
    """

    if not os.path.lexists(STATE):
        return None
    check_path(STATE, directory=True)
    if STATE.stat().st_mode & 0o077:
        fail("Unsafe enrollment directory permissions")
    users: set[int] = set()
    entries = os.listdir(STATE)
    if len(entries) > 1024:
        fail("Too many enrollment entries")
    for name in entries:
        if not name.startswith(("enrollment-", "request-key-")):
            continue
        match = re.fullmatch(
            "(request-key|enrollment-permit)-([1-9][0-9]*)\\.json", name
        )
        if match is None:
            fail(
                "Interrupted or unexpected enrollment entry requires "
                "administrator recovery"
            )
        uid = int(match[2])
        if uid < 501 or uid > 0xFFFFFFFF:
            fail("Invalid enrollment account")
        users.add(uid)
    return tuple((uid, enrollment_snapshot(uid)) for uid in sorted(users))


def journal_snapshot() -> tuple[int, int, int, str] | None:
    """
    Capture the protected replay journal's identity, length and digest.

    :return: Journal metadata and digest, or None if absent.
    :rtype: tuple[int, int, int, str] or None
    """

    if not os.path.lexists(STATE):
        return None
    check_path(STATE, directory=True)
    if STATE.stat().st_mode & 0o077:
        fail("Unsafe journal directory permissions")
    journal = STATE / "requests.journal"
    if not os.path.lexists(journal):
        return None
    fd = open_path(journal, protected=True)
    try:
        metadata = os.fstat(fd)
        if metadata.st_mode & 0o077:
            fail("Unsafe journal permissions")
        return (
            metadata.st_dev,
            metadata.st_ino,
            metadata.st_size,
            sha256(journal),
        )
    finally:
        os.close(fd)


def daemon_plist() -> bytes:
    """
    Serialize the fixed production launchd service configuration.

    :return: XML property-list bytes.
    :rtype: bytes
    """

    return plistlib.dumps(
        {
            "Label": LABEL,
            "ProgramArguments": [str(HELPER), "--serve"],
            "RunAtLoad": True,
            "KeepAlive": False,
            "ThrottleInterval": 10,
            "AssociatedBundleIdentifiers": ["dev.lennolium.swiftguard"],
            "ExitTimeOut": 40,
            "Umask": 63,
            "ProcessType": "Standard",
        }
    )


def development_plist() -> bytes:
    """
    Serialize the complete fixed development launchd configuration.

    :return: XML property-list bytes.
    :rtype: bytes
    """
    return plistlib.dumps(
        {
            "Label": LABEL,
            "ProgramArguments": [str(HELPER), "--serve-development"],
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "ThrottleInterval": 10,
            "ExitTimeOut": 40,
            "Umask": 63,
            "ProcessType": "Standard",
        }
    )


def install_development(
    source: str,
    approved_sha256: str,
) -> None:
    """
    Install the approved development helper without reading a template.

    :param source: Absolute path of the development helper.
    :type source: str
    :param approved_sha256: Digest captured before approval.
    :type approved_sha256: str
    :return: None.
    :rtype: None
    """
    if sys.platform != "darwin" or os.geteuid() != 0:
        fail("macOS and explicit administrator approval are required")
    if not re.fullmatch("[0-9a-f]{64}", approved_sha256):
        fail("Explicit approved helper digest required")
    os.umask(0o022)
    source_path = Path(source)
    parent = open_path(source_path.parent, directory=True)
    stages: list[Path] = []
    lock: int | None = None
    service_lock: int | None = None
    try:
        for directory in (BASE.parent, HELPER.parent, PLIST.parent):
            check_path(directory, directory=True)
        if not os.path.lexists(BASE):
            BASE.mkdir(mode=0o755)
        check_path(BASE, directory=True)
        lock = os.open(
            BASE / "production-install.lock",
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
            0o600,
        )
        trusted_fd(lock)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for target in (HELPER, LEGACY_HELPER, PLIST):
            if os.path.lexists(target):
                check_path(target)
        journal_snapshot()
        if os.path.lexists(RUNTIME):
            check_path(RUNTIME, directory=True)
            if os.path.lexists(RUNTIME / "service.lock"):
                check_path(RUNTIME / "service.lock")
        for directory in (HELPER.parent, PLIST.parent):
            stage = directory / (".swiftguard-stage-" + uuid.uuid4().hex)
            stage.mkdir(mode=0o700)
            stages.append(stage)
            check_path(stage, directory=True)
        helper_stage, plist_stage = stages
        staged_helper = helper_stage / "swiftguardhelper"
        copy_entry(parent, source_path.name, staged_helper, [1, MAX_BYTES])
        if not os.stat(staged_helper).st_mode & 0o111:
            fail("Helper is not executable")
        os.chmod(staged_helper, 0o755)
        check_path(staged_helper)
        if sha256(staged_helper) != approved_sha256:
            fail("Transferred helper digest differs from approved build")
        write_new(plist_stage / "daemon.plist", development_plist(), 0o644)
        active = subprocess.run(
            ["/bin/launchctl", "print", "system/" + LABEL],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=ENV,
            check=False,
            timeout=10,
        )
        if active.returncode == 0:
            run("/bin/launchctl", "bootout", "system/" + LABEL)
        if os.path.lexists(RUNTIME / "service.lock"):
            service_lock = open_path(RUNTIME / "service.lock", protected=True)
            deadline = time.monotonic() + 45
            while True:
                try:
                    fcntl.flock(service_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        fail("Service has not stopped; deployment aborted")
                    time.sleep(0.1)
        before = journal_snapshot()
        os.replace(staged_helper, HELPER)
        os.replace(plist_stage / "daemon.plist", PLIST)
        if os.path.lexists(LEGACY_HELPER):
            check_path(LEGACY_HELPER)
            os.rename(LEGACY_HELPER, helper_stage / "previous-helper")
        for directory in (HELPER.parent, PLIST.parent):
            fd = open_path(directory, protected=True, directory=True)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        if journal_snapshot() != before:
            fail("Journal changed unexpectedly; service remains stopped")
        if service_lock is not None:
            os.close(service_lock)
            service_lock = None
        run("/bin/launchctl", "bootstrap", "system", str(PLIST))
        run("/bin/launchctl", "print", "system/" + LABEL)
        print(
            "Development helper installed. "
            "Same-user development trust applies."
        )
    finally:
        os.close(parent)
        if service_lock is not None:
            os.close(service_lock)
        for stage in reversed(stages):
            shutil.rmtree(stage)
        if lock is not None:
            os.close(lock)


def read_approved_manifest(
    source: int,
    approved_manifest_sha256: str,
) -> Manifest:
    """
    Read and validate the approved release manifest.

    :param source: Open release directory descriptor.
    :type source: int
    :param approved_manifest_sha256: Approved manifest digest.
    :type approved_manifest_sha256: str
    :return: Validated manifest.
    :rtype: Manifest
    """

    manifest_fd = os.open(
        "production-manifest.json",
        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
        dir_fd=source,
    )
    try:
        if not stat.S_ISREG(os.fstat(manifest_fd).st_mode):
            fail("Manifest must be a regular file")
        manifest_bytes = read_bounded(manifest_fd, 4096)
        if (
            hashlib.sha256(manifest_bytes).hexdigest()
            != approved_manifest_sha256
        ):
            fail("Manifest changed after administrator approval")
        manifest = decode_manifest(manifest_bytes)
    finally:
        os.close(manifest_fd)
    return manifest


def check_install_targets() -> None:
    """
    Validate existing installation targets before staging.

    :return: None.
    :rtype: None
    """

    for target in (APP, HELPER, LEGACY_HELPER, PLIST, TRUST):
        if os.path.lexists(target):
            check_path(target, directory=(target == APP))
    if os.path.lexists(RUNTIME):
        check_path(RUNTIME, directory=True)
        if os.path.lexists(RUNTIME / "service.lock"):
            check_path(RUNTIME / "service.lock")


def stage_production_artifacts(
    source: int,
    manifest: Manifest,
    stages: list[Path],
) -> tuple[Path, Path]:
    """
    Create staging directories and copy the approved artifacts.

    :param source: Open release directory descriptor.
    :type source: int
    :param manifest: Validated manifest.
    :type manifest: Manifest
    :param stages: Staging directories to clean up.
    :type stages: list[pathlib.Path]
    :return: Staged app and helper paths.
    :rtype: tuple[pathlib.Path, pathlib.Path]
    """

    for parent in (BASE, HELPER.parent, PLIST.parent):
        stage = parent / (".swiftguard-stage-" + uuid.uuid4().hex)
        stage.mkdir(mode=0o700)
        check_path(stage, directory=True)
        stages.append(stage)
    app_stage, helper_stage, _plist_stage = stages
    staged_app = app_stage / "swiftGuard.app"
    staged_helper = helper_stage / "swiftguardhelper"
    budget = [MAX_ENTRIES, MAX_BYTES]
    copy_entry(source, manifest["app_bundle"], staged_app, budget)
    copy_entry(source, manifest["helper_binary"], staged_helper, budget)
    return staged_app, staged_helper


def validate_staged_production(
    manifest: Manifest,
    stages: list[Path],
    staged_app: Path,
    staged_helper: Path,
    uid: int,
) -> None:
    """
    Validate staged artifacts and prepare service configuration.

    :param manifest: Validated manifest.
    :type manifest: Manifest
    :param stages: Staging directories.
    :type stages: list[pathlib.Path]
    :param staged_app: Staged application path.
    :type staged_app: pathlib.Path
    :param staged_helper: Staged helper path.
    :type staged_helper: pathlib.Path
    :param uid: Authorized console UID.
    :type uid: int
    :return: None.
    :rtype: None
    """

    app_stage, _helper_stage, plist_stage = stages
    if sha256(staged_helper) != manifest["helper_sha256"]:
        fail("Transferred helper digest differs from approved manifest")
    if not os.stat(staged_helper).st_mode & 0o111:
        fail("Helper is not executable")
    for artifact, pin, verifier in (
        (
            staged_helper,
            manifest["helper_cdhash"],
            "--verify-production-helper",
        ),
        (
            staged_app,
            manifest["app_cdhash"],
            "--verify-production-install",
        ),
    ):
        run(
            "/usr/bin/codesign",
            "--verify",
            "--deep",
            "--strict",
            "-R",
            '=cdhash H"' + pin + '"',
            str(artifact),
        )
        # The digest authorizes this exact helper to run as root.
        # Reuse the daemon's tree, flags and entitlement checks.
        run(str(staged_helper), verifier, str(artifact), pin)
    info = staged_app / "Contents/Info.plist"
    fd = open_path(info, protected=True)
    try:
        properties = plistlib.loads(read_bounded(fd, 1 << 20))
    finally:
        os.close(fd)
    if (
        properties.get("CFBundleIdentifier") != "dev.lennolium.swiftguard"
        or properties.get("CFBundleExecutable") != "swiftGuard"
    ):
        fail("Unexpected app bundle identity")
    write_new(
        app_stage / "production-trust.json",
        json.dumps(
            {
                "version": 2,
                "app_profile": "certificate_pinned_v1",
                "app_bundle": str(APP),
                "app_cdhash": manifest["app_cdhash"],
                "helper_binary": str(HELPER),
                "service_uid": uid,
            },
            sort_keys=True,
        ).encode()
        + b"\n",
        0o644,
    )
    write_new(plist_stage / "daemon.plist", daemon_plist(), 0o644)


def stop_production_service(service_lock: list[int | None]) -> None:
    """
    Stop the service and retain its lock until publication.

    :param service_lock: Mutable slot for the service descriptor.
    :type service_lock: list[int or None]
    :return: None.
    :rtype: None
    """

    active = subprocess.run(
        ["/bin/launchctl", "print", "system/" + LABEL],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=ENV,
        check=False,
        timeout=10,
    )
    if active.returncode == 0:
        run("/bin/launchctl", "bootout", "system/" + LABEL)
    if os.path.lexists(RUNTIME):
        check_path(RUNTIME, directory=True)
        lock_file = RUNTIME / "service.lock"
        if os.path.lexists(lock_file):
            descriptor = open_path(lock_file, protected=True)
            service_lock[0] = descriptor
            deadline = time.monotonic() + 45
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        fail("Service has not stopped; deployment aborted")
                    time.sleep(0.1)


def publish_production(
    stages: list[Path],
    authorized_uid: int,
    service_lock: list[int | None],
) -> None:
    """
    Publish staged artifacts without rollback and preserve state.

    :param stages: Staging directories.
    :type stages: list[pathlib.Path]
    :param authorized_uid: Authorized console UID.
    :type authorized_uid: int
    :param service_lock: Mutable slot for the service descriptor.
    :type service_lock: list[int or None]
    :return: None.
    :rtype: None
    """

    app_stage, helper_stage, plist_stage = stages
    staged_app = app_stage / "swiftGuard.app"
    staged_helper = helper_stage / "swiftguardhelper"
    before = journal_snapshot()
    enrollment_before = all_enrollment_snapshot()
    # Each rename is atomic on its volume. Cross-artifact failure
    # stops launchd; trust is committed last without rollback.
    if os.path.lexists(APP):
        os.rename(APP, app_stage / "previous.app")
    os.rename(staged_app, APP)
    os.replace(staged_helper, HELPER)
    os.replace(plist_stage / "daemon.plist", PLIST)
    os.replace(app_stage / "production-trust.json", TRUST)
    if os.path.lexists(LEGACY_HELPER):
        check_path(LEGACY_HELPER)
        os.rename(LEGACY_HELPER, helper_stage / "previous-helper")
    for parent in (BASE, HELPER.parent, PLIST.parent):
        fd = open_path(parent, protected=True, directory=True)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    if journal_snapshot() != before:
        fail("Journal changed unexpectedly; service remains stopped")
    if (
        console_uid() != authorized_uid
        or all_enrollment_snapshot() != enrollment_before
    ):
        fail("Console account or enrollment changed; service remains stopped")
    authorize_enrollment(authorized_uid)
    if service_lock[0] is not None:
        os.close(service_lock[0])
        service_lock[0] = None


def install(
    release: str | Path,
    approved_manifest_sha256: str,
) -> None:
    """
    Install approved artifacts while preserving service state.

    :param release: Canonical release artifact directory.
    :type release: str or pathlib.Path
    :param approved_manifest_sha256: Approved manifest digest.
    :type approved_manifest_sha256: str
    :return: None.
    :rtype: None
    """

    if sys.platform != "darwin" or os.geteuid() != 0:
        fail("macOS and explicit administrator approval are required")
    if not re.fullmatch("[0-9a-f]{64}", approved_manifest_sha256):
        fail("Explicit approved manifest digest required")
    os.umask(0o022)
    source = open_path(release, directory=True)
    stages: list[Path] = []
    lock: int | None = None
    service_lock: list[int | None] = [None]
    try:
        manifest = read_approved_manifest(source, approved_manifest_sha256)
        for parent in (BASE.parent, HELPER.parent, PLIST.parent):
            check_path(parent, directory=True)
        if not os.path.lexists(BASE):
            BASE.mkdir(mode=0o755)
        check_path(BASE, directory=True)
        lock_path = BASE / "production-install.lock"
        lock = os.open(
            lock_path,
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
            0o600,
        )
        trusted_fd(lock)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check_install_targets()
        # Validate metadata now; snapshot after the daemon stops.
        journal_snapshot()
        authorized_uid = console_uid()
        all_enrollment_snapshot()
        staged_app, staged_helper = stage_production_artifacts(
            source, manifest, stages
        )
        validate_staged_production(
            manifest, stages, staged_app, staged_helper, authorized_uid
        )
        # Validate every artifact and target before stopping service.
        stop_production_service(service_lock)
        publish_production(stages, authorized_uid, service_lock)
        run("/bin/launchctl", "enable", "system/" + LABEL)
        run("/bin/launchctl", "bootstrap", "system", str(PLIST))
        run("/bin/launchctl", "print", "system/" + LABEL)
        print("Installed exact locally pinned build. Open: " + str(APP))
    finally:
        os.close(source)
        if service_lock[0] is not None:
            os.close(service_lock[0])
        for stage in reversed(stages):
            shutil.rmtree(stage)
        if lock is not None:
            os.close(lock)


if __name__ == "__main__":
    try:
        if sys.argv[0] != "-c":
            fail("Use the installer shell wrapper, not this file directly")
        if len(sys.argv) == 4 and sys.argv[1] == "--development":
            install_development(sys.argv[2], sys.argv[3])
        elif len(sys.argv) == 3:
            install(sys.argv[1], sys.argv[2])
        else:
            fail("Invalid installer arguments")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print("Installation failed: " + str(error), file=sys.stderr)
        sys.exit(1)
