#!/usr/bin/env python3

"""
platform/test_helper_identity.py: Isolate peer authentication.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import asyncio
import ctypes
import errno
import os
import socket
import stat
import struct
import sys
import unittest
from pathlib import Path
from threading import BoundedSemaphore, get_ident
from time import sleep
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from core.platform import helper_client
from core.platform import helper_identity as identity
from core.platform.helper_client import SOCKET, HelperClient, ProtocolError

PIN = "a" * 40
TOKEN = struct.pack("=8I", 0, 0, 0, 0, 0, 123, 0, 456)


class ProductionIdentityTests(unittest.TestCase):
    """
    Test pin policy and native validation with inert doubles.
    """

    def test_production_marker_requires_a_boolean(self) -> None:
        """
        Reject numeric and truthy substitutes for the build trust mode.

        :return: None.
        :rtype: None
        """

        for value in (0, 1, None, "", "false", "true"):
            with (
                self.subTest(value=value),
                patch.object(
                    identity._production_identity, "PRODUCTION", value
                ),
                self.assertRaisesRegex(
                    identity.IdentityError, "Invalid production identity"
                ),
            ):
                identity.expected_helper()

    def test_build_identity_cannot_silently_downgrade(self) -> None:
        """
        Require a valid production pin in every compiled build.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(identity, "__compiled__", True, create=True),
            self.assertRaises(identity.IdentityError),
        ):
            identity.expected_helper()
        with patch.object(identity._production_identity, "PRODUCTION", True):
            for value in ("", "A" * 40, "a" * 39, "a" * 64, None):
                with (
                    self.subTest(value=value),
                    patch.object(
                        identity._production_identity, "HELPER_CDHASH", value
                    ),
                    self.assertRaises(identity.IdentityError),
                ):
                    identity.expected_helper()
            with patch.object(
                identity._production_identity, "HELPER_CDHASH", PIN
            ):
                self.assertEqual(identity.expected_helper(), PIN)
                with (
                    patch.object(
                        identity._production_identity,
                        "HELPER_PATH",
                        "/Library/PrivilegedHelperTools/"
                        "dev.lennolium.swiftguardhelper",
                    ),
                    self.assertRaises(identity.IdentityError),
                ):
                    identity.expected_helper()
        self.assertIsNone(identity.expected_helper())

    def test_audit_token_requires_exact_length_root_and_process(self) -> None:
        """
        Reject truncated or non-root kernel audit tokens.

        :return: None.
        :rtype: None
        """

        peer = Mock()
        for token in (
            b"",
            TOKEN[:-1],
            struct.pack("=8I", 0, 501, 0, 0, 0, 123, 0, 456),
            bytes(32),
        ):
            peer.getsockopt.return_value = token
            with self.assertRaises(identity.IdentityError):
                identity._peer_token(peer)
        peer.getsockopt.return_value = TOKEN
        self.assertEqual(identity._peer_token(peer), TOKEN)
        peer.getsockopt.assert_called_with(0, 6, 32)

    def test_installation_rejects_replacement_and_symlinks(self) -> None:
        """
        Require root ownership and real protected binary ancestors.

        :return: None.
        :rtype: None
        """

        def metadata(path: Path) -> SimpleNamespace:
            """
            Return an immutable-looking, root-owned filesystem record.

            :param path: Requested path.
            :type path: pathlib.Path
            :return: Synthetic lstat result.
            :rtype: types.SimpleNamespace
            """

            mode = (
                stat.S_IFREG | 0o755
                if path == identity.HELPER_PATH
                else stat.S_IFDIR | 0o755
            )
            return SimpleNamespace(
                st_mode=mode,
                st_uid=0,
                st_dev=1,
                st_ino=2,
                st_size=3,
                st_mtime_ns=4,
                st_ctime_ns=5,
            )

        chain = (*reversed(identity.HELPER_PATH.parents), identity.HELPER_PATH)
        with (
            patch.object(Path, "lstat", metadata),
            patch.object(identity, "_reject_extended_acl") as acl,
        ):
            identity._protected_binary(identity.HELPER_PATH)
            self.assertEqual(
                [call.args[0] for call in acl.call_args_list], list(chain)
            )
        for unsafe in chain:
            with (
                self.subTest(acl_path=unsafe),
                patch.object(Path, "lstat", metadata),
                patch.object(
                    identity,
                    "_reject_extended_acl",
                    side_effect=lambda path, unsafe=unsafe: (
                        self._deny_acl() if path == unsafe else None
                    ),
                ),
                self.assertRaises(identity.IdentityError),
            ):
                identity._protected_binary(identity.HELPER_PATH)
        for uid, mode in (
            (501, stat.S_IFREG | 0o755),
            (0, stat.S_IFREG | 0o775),
            (0, stat.S_IFLNK | 0o777),
            (0, stat.S_IFDIR | 0o775),
        ):
            record = SimpleNamespace(st_uid=uid, st_mode=mode)
            with (
                patch.object(Path, "lstat", return_value=record),
                self.assertRaises(identity.IdentityError),
            ):
                identity._protected_binary(identity.HELPER_PATH)

    def _deny_acl(self) -> None:
        """
        Raise the deterministic synthetic ACL rejection.

        :return: Never returns.
        :rtype: None
        """

        raise identity.IdentityError("ACL present")

    def test_native_acl_results_fail_closed_and_release_memory(self) -> None:
        """
        Reject grants, read failures, missing APIs and release failures.

        :return: None.
        :rtype: None
        """

        for handle, entry, freed, allowed in (
            (123, 0, 0, True),
            (123, 1, 0, False),
            (123, -1, 0, False),
            (None, 0, 0, False),
            (123, 0, -1, False),
        ):
            library = Mock()
            library.acl_get_link_np.return_value = handle
            library.acl_get_entry.return_value = entry
            library.acl_free.return_value = freed
            with (
                self.subTest(handle=handle, entry=entry, freed=freed),
                patch.object(identity.ctypes, "CDLL", return_value=library),
            ):
                if allowed:
                    identity._reject_extended_acl(identity.HELPER_PATH)
                else:
                    with self.assertRaises(identity.IdentityError):
                        identity._reject_extended_acl(identity.HELPER_PATH)
            library.acl_get_link_np.assert_called_once_with(
                os.fsencode(identity.HELPER_PATH), 0x100
            )
            if handle:
                library.acl_free.assert_called_once_with(handle)
            else:
                library.acl_free.assert_not_called()
        with (
            patch.object(identity.ctypes, "CDLL", return_value=object()),
            self.assertRaises(identity.IdentityError),
        ):
            identity._reject_extended_acl(identity.HELPER_PATH)
        library = Mock()
        library.acl_get_link_np.return_value = None
        for error, mode, allowed in (
            (errno.ENOENT, stat.S_IFREG | 0o755, True),
            (errno.ENOENT, stat.S_IFLNK | 0o777, False),
            (errno.EACCES, stat.S_IFREG | 0o755, False),
            (errno.ENOTSUP, stat.S_IFREG | 0o755, False),
        ):
            with (
                self.subTest(errno=error, mode=mode),
                patch.object(identity.ctypes, "CDLL", return_value=library),
                patch.object(identity.ctypes, "get_errno", return_value=error),
                patch.object(
                    Path,
                    "lstat",
                    return_value=SimpleNamespace(st_mode=mode),
                ),
            ):
                if allowed:
                    identity._reject_extended_acl(identity.HELPER_PATH)
                else:
                    with self.assertRaises(identity.IdentityError):
                        identity._reject_extended_acl(identity.HELPER_PATH)
        with (
            patch.object(identity.ctypes, "CDLL", return_value=library),
            patch.object(
                identity.ctypes, "get_errno", return_value=errno.ENOENT
            ),
            patch.object(Path, "lstat", side_effect=FileNotFoundError),
            self.assertRaises(identity.IdentityError),
        ):
            identity._reject_extended_acl(identity.HELPER_PATH)

    def test_token_signature_and_file_changes_fail_closed(self) -> None:
        """
        Recheck identity after validation and close the duplicate.

        :return: None.
        :rtype: None
        """

        for failure in ("none", "token", "file", "acl", "signature", "native"):
            peer = MagicMock()
            with (
                self.subTest(failure=failure),
                patch.object(
                    identity,
                    "_protected_binary",
                    side_effect=[
                        (1, 2),
                        identity.IdentityError("ACL added")
                        if failure == "acl"
                        else (1, 3)
                        if failure == "file"
                        else (1, 2),
                    ],
                ),
                patch.object(
                    identity,
                    "_peer_token",
                    side_effect=[
                        TOKEN,
                        b"x" * 32 if failure == "token" else TOKEN,
                    ],
                ),
                patch.object(identity, "_runtime_status") as runtime,
                patch.object(identity, "_validate_signature") as signature,
            ):
                if failure == "signature":
                    signature.side_effect = identity.IdentityError("denied")
                if failure == "native":
                    signature.side_effect = ImportError("unavailable")
                if failure == "none":
                    identity.verify_server(peer, PIN)
                    self.assertEqual(runtime.call_count, 2)
                    signature.assert_called_once_with(TOKEN, PIN)
                else:
                    with self.assertRaises(identity.IdentityError):
                        identity.verify_server(peer, PIN)
                peer.__exit__.assert_called_once()

    def test_hardened_flags_are_bound_to_the_audit_token(self) -> None:
        """
        Require every hardened flag and reject debugger relaxation.

        :return: None.
        :rtype: None
        """

        for flags, result, allowed in (
            (identity.REQUIRED_STATUS, 0, True),
            (identity.REQUIRED_STATUS & ~0x10000, 0, False),
            (identity.REQUIRED_STATUS | 0x4, 0, False),
            (identity.REQUIRED_STATUS | 0x2, 0, False),
            (identity.REQUIRED_STATUS | 0x10000000, 0, False),
            (identity.REQUIRED_STATUS, -1, False),
        ):
            library = Mock()

            def status(
                pid: int,
                operation: int,
                output: object,
                size: int,
                audit: ctypes.Array[ctypes.c_char],
                *,
                expected_flags: int = flags,
                expected_result: int = result,
            ) -> int:
                """
                Fill only the inert native call's status output.

                :param pid: Token-bound process identifier.
                :type pid: int
                :param operation: Status operation selector.
                :type operation: int
                :param output: Output status pointer.
                :type output: object
                :param size: Output byte length.
                :type size: int
                :param audit: Original audit token buffer.
                :type audit: ctypes.Array[ctypes.c_char]
                :param expected_flags: Fixture process flags.
                :type expected_flags: int
                :param expected_result: Fixture native result.
                :type expected_result: int
                :return: Synthetic native status.
                :rtype: int
                """

                self.assertEqual((pid, operation, size), (123, 0, 4))
                self.assertEqual(audit.raw, TOKEN)
                ctypes.cast(
                    output, ctypes.POINTER(ctypes.c_uint32)
                ).contents.value = expected_flags
                return expected_result

            library.csops_audittoken.side_effect = status
            with patch.object(identity.ctypes, "CDLL", return_value=library):
                if allowed:
                    identity._runtime_status(TOKEN)
                else:
                    with self.assertRaises(identity.IdentityError):
                        identity._runtime_status(TOKEN)

    def test_signature_is_audit_bound_and_exactly_pinned(self) -> None:
        """
        Reject changed paths, signatures and permissive entitlements.

        :return: None.
        :rtype: None
        """

        for failure in (
            "none",
            "path",
            "dynamic",
            "static",
            "entitlement",
            "ad_hoc",
            "missing_flags",
            "missing_runtime",
        ):
            security = MagicMock()
            foundation = MagicMock()
            foundation.NSData.dataWithBytes_length_.return_value = TOKEN
            security.kSecGuestAttributeAudit = "audit"
            security.kSecCodeInfoEntitlementsDict = "entitlements"
            security.kSecCodeInfoFlags = "flags"
            security.kSecCSSigningInformation = 2
            security.SecCodeCopyGuestWithAttributes.return_value = (0, "peer")
            url = Mock()
            url.path.return_value = (
                "/other" if failure == "path" else str(identity.HELPER_PATH)
            )
            security.SecCodeCopyPath.return_value = (0, url)
            security.SecRequirementCreateWithString.return_value = (0, "pin")
            security.SecCodeCheckValidity.return_value = (
                -1 if failure == "dynamic" else 0
            )
            security.SecCodeCopyStaticCode.return_value = (0, "static")
            entitlements = (
                {identity.FORBIDDEN_ENTITLEMENTS[0]: True}
                if failure == "entitlement"
                else {}
            )
            security.SecCodeCopySigningInformation.return_value = (
                0,
                {
                    "entitlements": entitlements,
                    "flags": (
                        None
                        if failure == "missing_flags"
                        else identity.REQUIRED_STATUS & ~0x10000
                        if failure == "missing_runtime"
                        else identity.REQUIRED_STATUS | 0x2
                        if failure == "ad_hoc"
                        else identity.REQUIRED_STATUS
                    ),
                },
            )
            security.SecStaticCodeCheckValidity.return_value = (
                -1 if failure == "static" else 0
            )
            with (
                self.subTest(failure=failure),
                patch.dict(
                    sys.modules,
                    {
                        "Security": security,
                        "Foundation": foundation,
                        "objc": MagicMock(),
                    },
                ),
            ):
                if failure == "none":
                    identity._validate_signature(TOKEN, PIN)
                    security.SecCodeCopyGuestWithAttributes.assert_called_once_with(
                        None, {"audit": TOKEN}, 0, None
                    )
                    security.SecRequirementCreateWithString.assert_called_once_with(
                        f'cdhash H"{PIN}"', 0, None
                    )
                else:
                    with self.assertRaises(identity.IdentityError):
                        identity._validate_signature(TOKEN, PIN)


class ProductionConnectTests(unittest.IsolatedAsyncioTestCase):
    """
    Never open real helper sockets or send helper requests.
    """

    async def test_native_worker_is_off_loop_and_admission_is_bounded(
        self,
    ) -> None:
        """
        Avoid Qt's lazy executor export and bound concurrent work.

        :return: None.
        :rtype: None
        """

        peer = Mock()
        owner_thread = get_ident()
        worker_threads: list[int] = []

        def verify(
            connection: socket.socket,
            digest: str,
        ) -> None:
            """
            Record only the native worker's thread and call inputs.

            :param connection: Owned inert socket duplicate.
            :type connection: socket.socket
            :param digest: Expected helper pin.
            :type digest: str
            :return: None.
            :rtype: None
            """

            worker_threads.append(get_ident())
            self.assertIs(connection, peer.dup.return_value)
            self.assertEqual(digest, PIN)
            connection.close()

        with (
            patch.object(identity, "verify_server", side_effect=verify),
            patch.object(asyncio, "to_thread", side_effect=TypeError),
        ):
            await identity.authenticate_server(peer, PIN)
        self.assertEqual(len(worker_threads), 1)
        self.assertNotEqual(worker_threads[0], owner_thread)
        peer.dup.return_value.close.assert_called_once()
        with (
            patch.object(identity, "_SLOT") as slot,
            patch.object(identity, "SLOT_WAIT_SECONDS", 0.05),
        ):
            slot.acquire.return_value = False
            with self.assertRaises(identity.IdentityError):
                await identity.authenticate_server(peer, PIN)
            slot.release.assert_not_called()
            self.assertGreater(slot.acquire.call_count, 1)
        peer.dup.assert_called_once()

    async def test_overlapping_connection_waits_for_the_native_slot(
        self,
    ) -> None:
        """
        Delay a second connection until the running check releases.

        :return: None.
        :rtype: None
        """

        slot = BoundedSemaphore(1)
        slot.acquire()
        asyncio.get_running_loop().call_later(0.05, slot.release)
        self.assertTrue(await identity.acquire_slot(slot))
        self.assertFalse(slot.acquire(blocking=False))
        with patch.object(identity, "SLOT_WAIT_SECONDS", 0.05):
            self.assertFalse(await identity.acquire_slot(slot))

    async def test_connection_burst_verifies_every_server(self) -> None:
        """
        Serialize a self-test burst instead of refusing all but one.

        :return: None.
        :rtype: None
        """

        active: list[int] = []
        overlapped: list[bool] = []

        def verify(
            connection: Mock,
            digest: str,
        ) -> None:
            """
            Simulate a short native check and record any overlap.

            :param connection: Owned inert socket duplicate.
            :type connection: unittest.mock.Mock
            :param digest: Expected helper pin.
            :type digest: str
            :return: None.
            :rtype: None
            """

            active.append(1)
            overlapped.append(len(active) > 1)
            sleep(0.02)
            active.pop()
            connection.close()

        with patch.object(identity, "verify_server", side_effect=verify):
            await asyncio.gather(
                *(identity.authenticate_server(Mock(), PIN) for _ in range(5))
            )
        self.assertEqual(overlapped, [False] * 5)

    async def test_cancelled_slot_wait_never_starts_verification(self) -> None:
        """
        A cancelled connection cannot use a later available slot.

        :return: None.
        :rtype: None
        """

        slot = BoundedSemaphore(1)
        slot.acquire()
        peer = Mock()
        with patch.object(identity, "_SLOT", slot):
            task = asyncio.create_task(identity.authenticate_server(peer, PIN))
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            slot.release()
            await asyncio.sleep(identity.SLOT_POLL_SECONDS * 2)
            peer.dup.assert_not_called()
            self.assertTrue(slot.acquire(blocking=False))
            slot.release()

    async def test_expired_slot_wait_does_not_acquire_late(self) -> None:
        """
        A delayed event loop cannot admit work after the deadline.

        :return: None.
        :rtype: None
        """

        slot = BoundedSemaphore(1)
        slot.acquire()

        def delayed_release() -> None:
            """
            Release the slot after blocking the loop past its deadline.

            :return: None.
            :rtype: None
            """

            sleep(0.03)
            slot.release()

        with patch.object(identity, "SLOT_WAIT_SECONDS", 0.01):
            task = asyncio.create_task(identity.acquire_slot(slot))
            await asyncio.sleep(0)
            asyncio.get_running_loop().call_later(0.001, delayed_release)
            self.assertFalse(await task)
        self.assertTrue(slot.acquire(blocking=False))
        slot.release()

    async def test_concurrent_request_cannot_skip_authentication(self) -> None:
        """
        Gate the transport while native signature validation waits.

        :return: None.
        :rtype: None
        """

        client = HelperClient()
        writer = Mock()
        started = asyncio.Event()

        async def pending(*arguments: object) -> None:
            """
            Hold inert verification until connect is cancelled.

            :param arguments: Ignored native validation call arguments.
            :type arguments: object
            :return: Never completes normally.
            :rtype: None
            """

            started.set()
            await asyncio.Future()

        with (
            patch.object(helper_client, "expected_helper", return_value=PIN),
            patch.object(helper_client, "_check_path"),
            patch.object(helper_client, "_peer_uid", return_value=0),
            patch.object(
                asyncio,
                "open_unix_connection",
                new=AsyncMock(return_value=(Mock(), writer)),
            ),
            patch.object(
                helper_client, "authenticate_server", side_effect=pending
            ),
        ):
            task = asyncio.create_task(client.connect())
            await started.wait()
            try:
                with self.assertRaises(ProtocolError):
                    await client.request("STATUS")
                writer.write.assert_not_called()
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            writer.close.assert_called_once()

    async def test_production_validation_precedes_login(self) -> None:
        """
        Never send even LOGIN to an unauthenticated production peer.

        :return: None.
        :rtype: None
        """

        for rejected in (False, True):
            client = HelperClient()
            writer = Mock()
            writer.get_extra_info.return_value = Mock()
            client.request = AsyncMock(
                return_value={
                    "outcome": "completed",
                    "code": "ok",
                    "data": {
                        "simulation": False,
                        "version": helper_client.__version__,
                        "build": helper_client.__build__,
                    },
                }
            )
            with (
                self.subTest(rejected=rejected),
                patch.object(
                    helper_client, "expected_helper", return_value=PIN
                ),
                patch.object(helper_client, "_check_path"),
                patch.object(helper_client, "_peer_uid", return_value=0),
                patch.object(
                    asyncio,
                    "open_unix_connection",
                    new=AsyncMock(return_value=(Mock(), writer)),
                ),
                patch.object(
                    helper_client,
                    "authenticate_server",
                    new_callable=AsyncMock,
                ) as verify,
            ):
                if rejected:
                    verify.side_effect = identity.IdentityError("bad pin")
                    with self.assertRaises(ProtocolError):
                        await client.connect()
                    client.request.assert_not_awaited()
                    writer.close.assert_called_once()
                else:
                    challenge = (
                        b'{"signing":1,"challenge":"'
                        + b"a" * 64
                        + b'","sequence":0}'
                    )
                    reader = asyncio.StreamReader()
                    reader.feed_data(
                        struct.pack(">I", len(challenge)) + challenge
                    )
                    with (
                        patch.object(
                            asyncio,
                            "open_unix_connection",
                            new=AsyncMock(return_value=(reader, writer)),
                        ),
                        patch.object(
                            helper_client.SignedSession,
                            "open",
                            new_callable=AsyncMock,
                        ),
                    ):
                        await client.connect()
                    verify.assert_called_once()
                    client.request.assert_awaited_once_with("LOGIN")
                    client.close()

    async def test_authentication_deadline_never_sends_login(self) -> None:
        """
        Retire a timed-out connection before any protocol request.

        :return: None.
        :rtype: None
        """

        client = HelperClient()
        writer = Mock()
        client.request = AsyncMock()
        with (
            patch.object(helper_client, "expected_helper", return_value=PIN),
            patch.object(helper_client, "_check_path"),
            patch.object(helper_client, "_peer_uid", return_value=0),
            patch.object(
                asyncio,
                "open_unix_connection",
                new=AsyncMock(return_value=(Mock(), writer)),
            ),
            patch.object(
                helper_client,
                "authenticate_server",
                new=AsyncMock(side_effect=TimeoutError),
            ),
            self.assertRaises(ProtocolError),
        ):
            await client.connect()
        client.request.assert_not_awaited()
        writer.close.assert_called_once()

    async def test_missing_pin_never_opens_a_socket(self) -> None:
        """
        Reject broken compiled identity before touching a server.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(
                helper_client,
                "expected_helper",
                side_effect=identity.IdentityError("missing pin"),
            ),
            patch.object(
                asyncio, "open_unix_connection", new_callable=AsyncMock
            ) as connect,
        ):
            with self.assertRaises(ProtocolError):
                await HelperClient().connect()
            connect.assert_not_awaited()

    async def test_production_simulation_only_exempts_fixture_endpoint(
        self,
    ) -> None:
        """
        Do not let a caller flag downgrade the production connection.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(helper_client, "expected_helper", return_value=PIN),
            patch.object(helper_client, "_check_path") as check,
            patch.object(
                helper_client, "authenticate_server", new_callable=AsyncMock
            ) as verify,
        ):
            for path, simulation in ((SOCKET, True), (Path("/other"), False)):
                with self.assertRaises(ProtocolError):
                    await HelperClient(path, simulation=simulation).connect()
            check.assert_not_called()
            verify.assert_not_called()
            with (
                patch.object(
                    helper_client, "compiled_application", return_value=True
                ),
                self.assertRaises(ProtocolError),
            ):
                await HelperClient(Path("/fixture"), simulation=True).connect()
            writer = Mock()
            client = HelperClient(Path("/fixture"), simulation=True)
            client.request = AsyncMock(
                return_value={
                    "outcome": "completed",
                    "code": "ok",
                    "data": {"simulation": True},
                }
            )
            with (
                patch.object(
                    asyncio,
                    "open_unix_connection",
                    new=AsyncMock(return_value=(Mock(), writer)),
                ),
                patch.object(
                    helper_client, "_peer_uid", return_value=os.geteuid()
                ),
            ):
                await client.connect()
                verify.assert_not_called()
                client.close()

    async def test_development_still_uses_existing_root_peer_check(
        self,
    ) -> None:
        """
        Preserve development without accepting non-root live peers.

        :return: None.
        :rtype: None
        """

        for uid in (0, 501):
            client = HelperClient()
            writer = Mock()
            client.request = AsyncMock(
                return_value={
                    "outcome": "completed",
                    "code": "ok",
                    "data": {
                        "simulation": False,
                        "version": helper_client.__version__,
                        "build": helper_client.__build__,
                    },
                }
            )
            with (
                patch.object(
                    helper_client, "expected_helper", return_value=None
                ),
                patch.object(helper_client, "_check_path"),
                patch.object(helper_client, "_peer_uid", return_value=uid),
                patch.object(
                    asyncio,
                    "open_unix_connection",
                    new=AsyncMock(return_value=(Mock(), writer)),
                ),
                patch.object(
                    helper_client,
                    "authenticate_server",
                    new_callable=AsyncMock,
                ) as verify,
            ):
                if uid:
                    with self.assertRaises(ProtocolError):
                        await client.connect()
                    client.request.assert_not_awaited()
                else:
                    await client.connect()
                    client.close()
                verify.assert_not_called()

    async def test_release_mismatch_retires_login_before_actions(self) -> None:
        """
        Reject missing, mistyped or mismatched release fields at login.

        :return: None.
        :rtype: None
        """

        for field, value in (
            ("version", "0.2.0"),
            ("build", "old"),
            ("build", None),
            ("version", 1),
        ):
            client = HelperClient()
            writer = Mock()
            data: dict[str, object] = {
                "simulation": False,
                "version": helper_client.__version__,
                "build": helper_client.__build__,
            }
            if value is None:
                data.pop(field)
            else:
                data[field] = value
            client.request = AsyncMock(
                return_value={
                    "outcome": "completed",
                    "code": "ok",
                    "data": data,
                }
            )
            with (
                self.subTest(field=field, value=value),
                patch.object(
                    helper_client, "expected_helper", return_value=None
                ),
                patch.object(helper_client, "_check_path"),
                patch.object(helper_client, "_peer_uid", return_value=0),
                patch.object(
                    asyncio,
                    "open_unix_connection",
                    new=AsyncMock(return_value=(Mock(), writer)),
                ),
                self.assertRaises(ProtocolError),
            ):
                await client.connect()
            client.request.assert_awaited_once_with("LOGIN")
            writer.close.assert_called_once()
            self.assertFalse(client._identity_verified)
            self.assertIsNone(client._writer)


@unittest.skipUnless(sys.platform == "darwin", "macOS Security framework")
class NativeIdentityTests(unittest.TestCase):
    """
    Use the current test process and an anonymous socket pair.
    """

    def test_native_dynamic_guest_rejects_unexpected_executable(self) -> None:
        """
        Exercise native audit-token bridging without helper requests.

        :return: None.
        :rtype: None
        """

        peer, other = socket.socketpair()
        with peer, other:
            token = peer.getsockopt(0, identity.LOCAL_PEERTOKEN, 32)
            with self.assertRaises(identity.IdentityError):
                identity._validate_signature(token, PIN)
