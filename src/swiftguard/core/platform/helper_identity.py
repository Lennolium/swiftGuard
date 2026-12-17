#!/usr/bin/env python3

"""
platform/helper_identity.py: Authenticate the production helper peer.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import ctypes
import errno
import os
import re
import socket
import stat
import struct
import sys
from concurrent.futures import Future
from concurrent.futures.thread import ThreadPoolExecutor
from pathlib import Path
from threading import BoundedSemaphore
from typing import TypeVar

from core.platform import _production_identity

HELPER_PATH = Path("/Library/PrivilegedHelperTools/swiftGuardhelper")
LOCAL_PEERTOKEN = 0x006
SOL_LOCAL = 0
REQUIRED_STATUS = 0x1 | 0x100 | 0x200 | 0x800 | 0x2000 | 0x10000
FORBIDDEN_STATUS = 0x2 | 0x4 | 0x10000000
FORBIDDEN_ENTITLEMENTS = (
    "com.apple.security.cs.disable-library-validation",
    "com.apple.security.cs.allow-dyld-environment-variables",
    "com.apple.security.cs.allow-unsigned-executable-memory",
    "com.apple.security.cs.disable-executable-page-protection",
    "com.apple.security.cs.allow-jit",
    "com.apple.security.cs.debugger",
    "com.apple.security.get-task-allow",
    "get-task-allow",
)
_T = TypeVar("_T")
# Qt/Python 3.15 can leave the public executor export unresolved.
# Import its concrete module and never queue another blocked check.
_WORKER = ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="helper-identity"
)
_SLOT = BoundedSemaphore(1)
# A concurrent connection waits this long for the single native slot;
# callers bound it further with their own connection deadlines.
SLOT_WAIT_SECONDS = 5.0
SLOT_POLL_SECONDS = 0.01


class IdentityError(Exception):
    """
    Reject missing production identity or an unverified server.
    """


async def acquire_slot(slot: BoundedSemaphore) -> bool:
    """
    Wait briefly for a native slot without blocking the event loop.

    Polling keeps at most one native check running and never parks a
    blocked thread. Waiting is cancellable and has a fixed deadline.

    :param slot: Single-admission semaphore of one native worker.
    :type slot: threading.BoundedSemaphore
    :return: Whether the slot was acquired before the deadline.
    :rtype: bool
    """

    import asyncio

    loop = asyncio.get_running_loop()
    deadline = loop.time() + SLOT_WAIT_SECONDS
    if slot.acquire(blocking=False):
        return True
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            return False
        await asyncio.sleep(min(SLOT_POLL_SECONDS, remaining))
        if loop.time() >= deadline:
            return False
        if slot.acquire(blocking=False):
            return True


async def authenticate_server(
    connection: socket.socket,
    digest: str,
) -> None:
    """
    Offload validation with one native operation and no unbounded queue.

    :param connection: Connected transport socket, not owned here.
    :type connection: socket.socket
    :param digest: Validated expected helper CDHash.
    :type digest: str
    :return: None.
    :rtype: None
    """

    import asyncio

    if not await acquire_slot(_SLOT):
        raise IdentityError("Helper authentication worker is busy")
    try:
        duplicate = connection.dup()
        try:
            future = _WORKER.submit(verify_server, duplicate, digest)
        except BaseException:
            duplicate.close()
            raise
    except BaseException:
        _SLOT.release()
        raise

    def completed(result: Future[None]) -> None:
        """
        Release admission even if cancelled before native execution.

        :param result: Completed native authentication operation.
        :type result: concurrent.futures.Future[None]
        :return: None.
        :rtype: None
        """

        if result.cancelled():
            duplicate.close()
        _SLOT.release()

    future.add_done_callback(completed)
    await asyncio.wrap_future(future)


def compiled_application() -> bool:
    """
    Detect compilation independently of caller transport options.

    :return: Whether the application is frozen or compiled.
    :rtype: bool
    """

    return "__compiled__" in globals() or bool(getattr(sys, "frozen", False))


def expected_helper() -> str | None:
    """
    Read compiled identity and reject incomplete production builds.

    :return: Exact helper CDHash, or None for source development only.
    :rtype: str | None
    """

    production = _production_identity.PRODUCTION
    if type(production) is not bool:
        raise IdentityError("Invalid production identity")
    if not production:
        if compiled_application():
            raise IdentityError(
                "Compiled application lacks production identity"
            )
        return None
    digest = _production_identity.HELPER_CDHASH
    if (
        not isinstance(digest, str)
        or re.fullmatch(r"[0-9a-f]{40}", digest) is None
        or _production_identity.HELPER_PATH != str(HELPER_PATH)
    ):
        raise IdentityError("Invalid production helper pin")
    return digest


def _reject_extended_acl(path: Path) -> None:
    """
    Reject every Darwin extended ACL, including harmless grants.

    :param path: Nonsymlink installation component to inspect read-only.
    :type path: pathlib.Path
    :return: None.
    :rtype: None
    """

    try:
        library = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        get_acl = library.acl_get_link_np
        get_acl.argtypes = [ctypes.c_char_p, ctypes.c_int]
        get_acl.restype = ctypes.c_void_p
        get_entry = library.acl_get_entry
        get_entry.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        get_entry.restype = ctypes.c_int
        free_acl = library.acl_free
        free_acl.argtypes = [ctypes.c_void_p]
        free_acl.restype = ctypes.c_int
        # Darwin ACL_TYPE_EXTENDED and ACL_FIRST_ENTRY from sys/acl.h.
        ctypes.set_errno(0)
        acl = get_acl(os.fsencode(path), 0x00000100)
        if not acl:
            # Darwin reports ENOENT for an absent extended ACL too.
            # A missing path or symlink must not count as an empty ACL.
            if ctypes.get_errno() == errno.ENOENT:
                metadata = path.lstat()
                if not stat.S_ISLNK(metadata.st_mode):
                    return
            raise IdentityError("Cannot verify helper installation ACL")
        try:
            entry = ctypes.c_void_p()
            result = get_entry(acl, 0, ctypes.byref(entry))
            if result != 0:
                raise IdentityError("Helper installation ACL is not empty")
        finally:
            if free_acl(acl) != 0:
                raise IdentityError("Cannot release helper installation ACL")
    except (OSError, AttributeError, TypeError, ValueError):
        raise IdentityError("Native ACL verification unavailable") from None


def _protected_binary(path: Path) -> tuple[int, int, int, int, int]:
    """
    Reject symlinks and user-replaceable helper installation components.

    :param path: Fixed helper executable path.
    :type path: pathlib.Path
    :return: Identity and modification snapshot of the installed binary.
    :rtype: tuple[int, int, int, int, int]
    """

    for candidate in (*reversed(path.parents), path):
        metadata = candidate.lstat()
        expected = stat.S_ISREG if candidate == path else stat.S_ISDIR
        if (
            not expected(metadata.st_mode)
            or metadata.st_uid != 0
            or metadata.st_mode & 0o022
        ):
            raise IdentityError("Helper installation is not root-controlled")
        _reject_extended_acl(candidate)
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    )


def _peer_token(connection: socket.socket) -> bytes:
    """
    Obtain the kernel audit token of this connected Unix-socket server.

    :param connection: Owned duplicate of the authenticated connection.
    :type connection: socket.socket
    :return: Exact 32-byte audit token including PID version.
    :rtype: bytes
    """

    token = connection.getsockopt(SOL_LOCAL, LOCAL_PEERTOKEN, 32)
    if len(token) != 32:
        raise IdentityError("Missing helper audit token")
    values = struct.unpack("=8I", token)
    if values[1] != 0 or values[5] == 0:
        raise IdentityError("Unexpected helper audit identity")
    return token


def _runtime_status(token: bytes) -> None:
    """
    Check process flags using the same audit token, not PID alone.

    :param token: Kernel-provided server audit token.
    :type token: bytes
    :return: None.
    :rtype: None
    """

    library = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    function = library.csops_audittoken
    function.argtypes = [
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
    ]
    function.restype = ctypes.c_int
    status = ctypes.c_uint32()
    audit = ctypes.create_string_buffer(token, 32)
    pid = struct.unpack("=8I", token)[5]
    result = function(
        pid, 0, ctypes.byref(status), ctypes.sizeof(status), audit
    )
    if (
        result != 0
        or status.value & REQUIRED_STATUS != REQUIRED_STATUS
        or status.value & FORBIDDEN_STATUS
    ):
        raise IdentityError("Helper hardened runtime is invalid")


def _validate_signature(
    token: bytes,
    digest: str,
) -> None:
    """
    Own an autorelease pool on the non-Cocoa authentication worker.

    :param token: Exact kernel server audit token.
    :type token: bytes
    :param digest: Embedded expected helper CDHash.
    :type digest: str
    :return: None.
    :rtype: None
    """

    import objc

    with objc.autorelease_pool():
        _validate_native_signature(token, digest)


def _validate_native_signature(
    token: bytes,
    digest: str,
) -> None:
    """
    Bind dynamic and on-disk signature validation to the actual peer.

    :param token: Kernel audit token including process generation.
    :type token: bytes
    :param digest: Exact helper CDHash embedded during production build.
    :type digest: str
    :return: None.
    :rtype: None
    """

    import Security
    from Foundation import NSData

    def checked(result: tuple[int, _T | None]) -> _T:
        """
        Unwrap an owned PyObjC Security Copy/Create result.

        :param result: OSStatus and bridged output object.
        :type result: tuple[int, _T | None]
        :return: Non-null native object.
        :rtype: _T
        """

        status, value = result
        if status != 0 or value is None:
            raise IdentityError("Helper signature verification failed")
        return value

    code = checked(
        Security.SecCodeCopyGuestWithAttributes(
            None,
            {
                Security.kSecGuestAttributeAudit: NSData.dataWithBytes_length_(
                    token, len(token)
                )
            },
            0,
            None,
        )
    )
    path = checked(Security.SecCodeCopyPath(code, 0, None))
    if str(path.path()) != str(HELPER_PATH):
        raise IdentityError("Unexpected helper executable path")
    requirement = checked(
        Security.SecRequirementCreateWithString(f'cdhash H"{digest}"', 0, None)
    )
    if Security.SecCodeCheckValidity(code, 0, requirement) != 0:
        raise IdentityError("Helper dynamic signature does not match pin")
    static_code = checked(Security.SecCodeCopyStaticCode(code, 0, None))
    information = checked(
        Security.SecCodeCopySigningInformation(
            static_code, Security.kSecCSSigningInformation, None
        )
    )
    signature_flags = information.get(Security.kSecCodeInfoFlags)
    required = REQUIRED_STATUS & ~0x1
    if (
        not isinstance(signature_flags, int)
        or signature_flags & required != required
        or signature_flags & FORBIDDEN_STATUS
    ):
        raise IdentityError("Helper signature flags are invalid")
    entitlements = information.get(Security.kSecCodeInfoEntitlementsDict, {})
    if not hasattr(entitlements, "get") or any(
        entitlements.get(name, False) is not False
        for name in FORBIDDEN_ENTITLEMENTS
    ):
        raise IdentityError("Helper has permissive runtime entitlements")
    # Validate all architectures/nested code of this dynamic guest.
    flags = (1 << 0) | (1 << 3) | (1 << 4)
    if (
        Security.SecStaticCodeCheckValidity(static_code, flags, requirement)
        != 0
    ):
        raise IdentityError("Helper installed signature does not match pin")


def verify_server(
    connection: socket.socket,
    digest: str,
) -> None:
    """
    Authenticate before LOGIN; always retire the owned socket duplicate.

    :param connection: Owned duplicate, safe across timeout/close.
    :type connection: socket.socket
    :param digest: Validated build-time expected helper CDHash.
    :type digest: str
    :return: None.
    :rtype: None
    """

    try:
        with connection:
            snapshot = _protected_binary(HELPER_PATH)
            token = _peer_token(connection)
            _runtime_status(token)
            _validate_signature(token, digest)
            _runtime_status(token)
            if (
                _peer_token(connection) != token
                or _protected_binary(HELPER_PATH) != snapshot
            ):
                raise IdentityError("Helper changed during authentication")
    except IdentityError:
        raise
    except (OSError, ImportError, AttributeError, TypeError, ValueError):
        raise IdentityError("Native helper verification unavailable") from None
