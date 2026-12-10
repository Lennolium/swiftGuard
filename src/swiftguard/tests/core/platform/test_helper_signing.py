#!/usr/bin/env python3

"""
platform/test_helper_signing.py: Isolate signing and native key storage.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import asyncio
import json
import struct
import sys
import unittest
from threading import BoundedSemaphore, Event, get_ident
from time import sleep
from unittest.mock import AsyncMock, Mock, patch

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from core.platform import helper_client, helper_identity, helper_signing
from core.platform.helper_signing import (
    DOMAIN,
    MAX_PAYLOAD,
    NativeSigningKey,
    SignedSession,
    SigningError,
)


def native_fixture() -> Mock:
    """
    Create a fake Security framework without accessing any real key.

    :return: Native API double with successful, bounded return values.
    :rtype: unittest.mock.Mock
    """

    native = Mock()
    for name in (
        "kSecClass",
        "kSecClassKey",
        "kSecAttrApplicationTag",
        "kSecAttrLabel",
        "kSecAttrKeyType",
        "kSecAttrKeyTypeECSECPrimeRandom",
        "kSecAttrKeyClass",
        "kSecAttrKeyClassPrivate",
        "kSecReturnRef",
        "kSecMatchLimit",
        "kSecMatchLimitOne",
        "kSecUseAuthenticationUI",
        "kSecUseAuthenticationUIFail",
        "kSecAttrKeySizeInBits",
        "kSecPrivateKeyAttrs",
        "kSecAttrIsPermanent",
        "kSecAttrIsExtractable",
        "kSecAttrIsSensitive",
        "kSecKeyAlgorithmECDSASignatureMessageX962SHA256",
    ):
        setattr(native, name, name)
    native.errSecSuccess = 0
    native.errSecItemNotFound = -25300
    native.SecItemCopyMatching.return_value = (0, "private-ref")
    native.SecItemUpdate.return_value = 0
    native.SecKeyCopyAttributes.return_value = {
        native.kSecAttrKeyType: native.kSecAttrKeyTypeECSECPrimeRandom,
        native.kSecAttrKeySizeInBits: 256,
        native.kSecAttrKeyClass: native.kSecAttrKeyClassPrivate,
        native.kSecAttrIsExtractable: False,
        native.kSecAttrLabel: helper_signing.KEY_LABEL,
    }
    native.SecKeyCopyPublicKey.return_value = "public-ref"
    native.SecKeyCopyExternalRepresentation.return_value = (
        b"\x04" + bytes(64),
        None,
    )
    native.SecKeyCreateRandomKey.return_value = ("private-ref", None)
    native.SecKeyCreateSignature.return_value = (b"\x30" + bytes(70), None)
    return native


class NativeSigningTests(unittest.TestCase):
    """
    Prove key lookup failures cannot silently create replacement keys.
    """

    def setUp(self) -> None:
        """
        Patch only framework access and process identity.

        :return: None.
        :rtype: None
        """

        self.native = native_fixture()
        for context in (
            patch.dict(sys.modules, {"Security": self.native}),
            patch.object(helper_signing.sys, "platform", "darwin"),
            patch.object(helper_signing.os, "getuid", return_value=501),
            patch.object(helper_signing.os, "geteuid", return_value=501),
        ):
            context.start()
            self.addCleanup(context.stop)

    def test_existing_key_never_exports_private_material(self) -> None:
        """
        Export only the public key and use the native signing operation.

        :return: None.
        :rtype: None
        """

        key = NativeSigningKey.load()
        self.assertEqual(len(key.public_key), 65)
        key.sign(b"session-bound payload")
        self.native.SecKeyCreateRandomKey.assert_not_called()
        self.native.SecKeyCopyExternalRepresentation.assert_called_once_with(
            "public-ref", None
        )
        self.native.SecKeyCreateSignature.assert_called_once_with(
            "private-ref",
            self.native.kSecKeyAlgorithmECDSASignatureMessageX962SHA256,
            b"session-bound payload",
            None,
        )
        query = self.native.SecItemCopyMatching.call_args.args[0]
        self.assertEqual(
            query[self.native.kSecAttrApplicationTag],
            b"dev.lennolium.swiftguard.helper-signing.v1.501",
        )
        self.assertEqual(
            query[self.native.kSecUseAuthenticationUI],
            self.native.kSecUseAuthenticationUIFail,
        )

    def test_only_absent_key_allows_native_creation(self) -> None:
        """
        Require nonexportability at the effective top-level attributes.

        :return: None.
        :rtype: None
        """

        self.native.SecItemCopyMatching.return_value = (-25300, None)
        NativeSigningKey.load()
        attributes = self.native.SecKeyCreateRandomKey.call_args.args[0]
        self.assertIs(attributes[self.native.kSecAttrIsExtractable], False)
        self.assertIs(attributes[self.native.kSecAttrIsSensitive], True)
        self.assertNotIn("kSecAttrTokenID", attributes)
        private = attributes[self.native.kSecPrivateKeyAttrs]
        self.assertIs(private[self.native.kSecAttrIsPermanent], True)
        self.assertEqual(
            private[self.native.kSecAttrLabel], helper_signing.KEY_LABEL
        )
        self.native.SecItemDelete.assert_not_called()

    def test_invalid_key_is_rejected_before_relabel_or_public_export(
        self,
    ) -> None:
        """
        Stop native key processing at the first invalid property.

        :return: None.
        :rtype: None
        """

        self.native.SecKeyCopyAttributes.return_value = None
        with self.assertRaisesRegex(SigningError, "attributes"):
            NativeSigningKey.load()
        self.native.SecItemUpdate.assert_not_called()
        self.native.SecKeyCopyPublicKey.assert_not_called()
        self.native.SecKeyCopyExternalRepresentation.assert_not_called()
        self.native.SecKeyCreateRandomKey.assert_not_called()

    def test_existing_key_is_relabelled_without_replacement(self) -> None:
        """
        Change only the display label, never the existing key identity.

        :return: None.
        :rtype: None
        """

        self.native.SecKeyCopyAttributes.return_value.pop(
            self.native.kSecAttrLabel
        )
        NativeSigningKey.load()
        self.native.SecItemUpdate.assert_called_once()
        query, attributes = self.native.SecItemUpdate.call_args.args
        self.assertEqual(
            query[self.native.kSecAttrApplicationTag],
            b"dev.lennolium.swiftguard.helper-signing.v1.501",
        )
        self.assertEqual(
            attributes,
            {self.native.kSecAttrLabel: helper_signing.KEY_LABEL},
        )
        self.native.SecKeyCreateRandomKey.assert_not_called()
        self.native.SecItemDelete.assert_not_called()
        self.native.SecItemUpdate.return_value = -25308
        with self.assertLogs(helper_signing.LOGGER, level="WARNING"):
            NativeSigningKey.load()

    def test_denied_locked_or_missing_reference_does_not_replace(
        self,
    ) -> None:
        """
        Fail closed on all lookup errors other than item-not-found.

        :return: None.
        :rtype: None
        """

        for status, reference in (
            (-25308, None),
            (-25293, None),
            (-34018, None),
            (0, None),
        ):
            with self.subTest(status=status):
                self.native.SecItemCopyMatching.return_value = (
                    status,
                    reference,
                )
                with self.assertRaises(SigningError):
                    NativeSigningKey.load()
        self.native.SecKeyCreateRandomKey.assert_not_called()

    def test_actual_key_properties_are_verified(self) -> None:
        """
        Reject ignored export restrictions and unexpected key types.

        :return: None.
        :rtype: None
        """

        original = self.native.SecKeyCopyAttributes.return_value.copy()
        for name, value in (
            ("kSecAttrIsExtractable", True),
            ("kSecAttrIsExtractable", 1),
            ("kSecAttrIsExtractable", None),
            ("kSecAttrIsExtractable", ""),
            ("kSecAttrIsExtractable", []),
            ("kSecAttrIsExtractable", "false"),
            ("kSecAttrIsExtractable", "0"),
            ("kSecAttrKeyType", "RSA"),
            ("kSecAttrKeyClass", "public"),
            ("kSecAttrKeySizeInBits", 384),
        ):
            with self.subTest(attribute=name, value=value):
                attributes = {**original, getattr(self.native, name): value}
                self.native.SecKeyCopyAttributes.return_value = attributes
                with self.assertRaises(SigningError):
                    NativeSigningKey.load()
        self.native.SecKeyCreateRandomKey.assert_not_called()

    def test_nonextractability_accepts_native_false_equality(self) -> None:
        """
        Preserve native false equality without accepting truthiness.

        :return: None.
        :rtype: None
        """

        attributes = self.native.SecKeyCopyAttributes.return_value
        for value in (False, 0):
            with self.subTest(value=value):
                attributes[self.native.kSecAttrIsExtractable] = value
                key = NativeSigningKey.load()
                self.assertEqual(len(key.public_key), 65)
        self.native.SecKeyCreateRandomKey.assert_not_called()

    def test_creation_export_and_signing_errors_deny_transport(self) -> None:
        """
        Never turn native failures into unsigned production requests.

        :return: None.
        :rtype: None
        """

        self.native.SecItemCopyMatching.return_value = (-25300, None)
        self.native.SecKeyCreateRandomKey.return_value = (None, "denied")
        with self.assertRaises(SigningError):
            NativeSigningKey.load()
        self.native.SecItemCopyMatching.return_value = (0, "private-ref")
        self.native.SecKeyCopyExternalRepresentation.return_value = (
            None,
            "denied",
        )
        with self.assertRaises(SigningError):
            NativeSigningKey.load()
        self.native.SecKeyCopyExternalRepresentation.return_value = (
            b"\x04" + bytes(64),
            None,
        )
        key = NativeSigningKey.load()
        self.native.SecKeyCreateSignature.return_value = (None, "denied")
        with self.assertRaises(SigningError):
            key.sign(b"request")

    def test_root_cannot_create_a_user_identity(self) -> None:
        """
        Keep installation and user Keychain provisioning separate.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(helper_signing.os, "geteuid", return_value=0),
            self.assertRaises(SigningError),
        ):
            NativeSigningKey.load()
        self.native.SecItemCopyMatching.assert_not_called()


class SignedSessionTests(unittest.IsolatedAsyncioTestCase):
    """
    Verify real in-memory ECDSA transcripts without the Keychain.
    """

    async def test_signatures_bind_exact_payload_challenge_and_sequence(
        self,
    ) -> None:
        """
        Verify real signatures and monotonically signed frames.

        :return: None.
        :rtype: None
        """

        private = ec.generate_private_key(ec.SECP256R1())
        public = private.public_key().public_bytes(
            serialization.Encoding.X962,
            serialization.PublicFormat.UncompressedPoint,
        )
        key = Mock(spec=NativeSigningKey)
        key.public_key = public
        key.sign.side_effect = lambda value: private.sign(
            value, ec.ECDSA(hashes.SHA256())
        )
        challenge = bytes(range(32))
        session = SignedSession(challenge, key)
        for sequence in range(2):
            raw = b'{"protocol":2,"command":{"name":"LOGIN"}}'
            envelope = json.loads(await session.encode(raw))
            self.assertEqual(
                set(envelope),
                {"signing", "sequence", "public_key", "payload", "signature"},
            )
            self.assertEqual(envelope["sequence"], sequence)
            self.assertEqual(bytes.fromhex(envelope["payload"]), raw)
            private.public_key().verify(
                bytes.fromhex(envelope["signature"]),
                DOMAIN + challenge + sequence.to_bytes(8, "big") + raw,
                ec.ECDSA(hashes.SHA256()),
            )

    async def test_signing_is_off_loop_and_admission_is_bounded(
        self,
    ) -> None:
        """
        Refuse another call after a bounded wait behind a native prompt.

        :return: None.
        :rtype: None
        """

        self.assertNotEqual(
            await helper_signing._off_loop(get_ident), get_ident()
        )
        with (
            patch.object(helper_signing, "_SLOT") as slot,
            patch.object(helper_identity, "SLOT_WAIT_SECONDS", 0.05),
        ):
            slot.acquire.return_value = False
            with self.assertRaises(SigningError):
                await helper_signing._off_loop(lambda: None)
            slot.release.assert_not_called()

    async def test_concurrent_signing_waits_for_worker(self) -> None:
        """
        Serialize concurrent signing instead of rejecting it.

        :return: None.
        :rtype: None
        """

        active: list[int] = []
        overlapping: list[bool] = []

        def sign() -> None:
            """
            Record overlapping execution of the simulated signing work.

            :return: None.
            :rtype: None
            """

            active.append(1)
            overlapping.append(len(active) > 1)
            sleep(0.02)
            active.pop()

        await asyncio.gather(
            *(helper_signing._off_loop(sign) for _ in range(5))
        )
        self.assertEqual(overlapping, [False] * 5)

    async def test_cancelled_native_signing_keeps_its_slot(self) -> None:
        """
        A cancelled caller cannot free a still-running native operation.

        :return: None.
        :rtype: None
        """

        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = Event()
        slot = BoundedSemaphore(1)

        def blocked_sign() -> None:
            """
            Hold the simulated native operation until released.

            :return: None.
            :rtype: None
            """

            loop.call_soon_threadsafe(started.set)
            release.wait(5)

        with patch.object(helper_signing, "_SLOT", slot):
            first = asyncio.create_task(helper_signing._off_loop(blocked_sign))
            second = None
            try:
                await asyncio.wait_for(started.wait(), 1)
                first.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await first
                second = asyncio.create_task(
                    helper_signing._off_loop(lambda: "done")
                )
                await asyncio.sleep(helper_identity.SLOT_POLL_SECONDS * 2)
                self.assertFalse(second.done())
            finally:
                release.set()
            assert second is not None
            self.assertEqual(await asyncio.wait_for(second, 2), "done")

    async def test_invalid_sizes_fail_before_private_key_use(self) -> None:
        """
        Bound both wire expansion and unsigned 64-bit counters.

        :return: None.
        :rtype: None
        """

        key = Mock(spec=NativeSigningKey)
        for challenge in (b"", bytes(31), bytes(33)):
            with self.assertRaises(SigningError):
                SignedSession(challenge, key)
        session = SignedSession(bytes(32), key)
        for payload in (b"", bytes(MAX_PAYLOAD + 1)):
            with self.assertRaises(SigningError):
                await session.encode(payload)
        session._sequence = 1 << 64
        with self.assertRaises(SigningError):
            await session.encode(b"request")
        key.sign.assert_not_called()


class SigningHandshakeTests(unittest.IsolatedAsyncioTestCase):
    """
    Isolate production connection ordering without real helper traffic.
    """

    async def test_verified_peer_precedes_key_access_and_signed_login(
        self,
    ) -> None:
        """
        Authenticate the helper before challenge or Keychain access.

        :return: None.
        :rtype: None
        """

        events: list[str] = []
        challenge = bytes(range(32))
        body = json.dumps(
            {"signing": 1, "challenge": challenge.hex(), "sequence": 0}
        ).encode()
        reader = asyncio.StreamReader()
        reader.feed_data(struct.pack(">I", len(body)) + body)
        writer = Mock()
        client = helper_client.HelperClient()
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

        async def verify(*arguments: object) -> None:
            """
            Record a successful inert peer validation.

            :param arguments: Ignored native validation arguments.
            :type arguments: object
            :return: None.
            :rtype: None
            """

            events.append("verified")

        async def open_session(value: bytes) -> Mock:
            """
            Refuse an incorrect challenge or premature Keychain access.

            :param value: Parsed helper challenge.
            :type value: bytes
            :return: Inert signing session.
            :rtype: unittest.mock.Mock
            """

            self.assertEqual(events, ["verified"])
            self.assertEqual(value, challenge)
            events.append("signing")
            return Mock()

        with (
            patch.object(
                helper_client, "expected_helper", return_value="a" * 40
            ),
            patch.object(helper_client, "_check_path"),
            patch.object(helper_client, "_peer_uid", return_value=0),
            patch.object(
                asyncio,
                "open_unix_connection",
                new=AsyncMock(return_value=(reader, writer)),
            ),
            patch.object(
                helper_client, "authenticate_server", side_effect=verify
            ),
            patch.object(SignedSession, "open", side_effect=open_session),
        ):
            await client.connect()
        self.assertEqual(events, ["verified", "signing"])
        client.request.assert_awaited_once_with("LOGIN")
        client.close()
        self.assertIsNone(client._signer)

    async def test_invalid_challenges_never_access_keychain(self) -> None:
        """
        Reject downgrade, duplicate fields and ambiguous numeric types.

        :return: None.
        :rtype: None
        """

        valid = {"signing": 1, "challenge": "a" * 64, "sequence": 0}
        invalid: list[bytes] = [
            json.dumps({**valid, field: value}).encode()
            for field, value in (
                ("signing", True),
                ("signing", 2),
                ("sequence", False),
                ("sequence", 1),
                ("challenge", "A" * 64),
                ("challenge", "a" * 62),
                ("unexpected", 1),
            )
        ]
        invalid += [b'{"signing":1,"signing":1}', b"null"]
        with (
            patch.object(
                helper_client, "expected_helper", return_value="a" * 40
            ),
            patch.object(helper_client, "_check_path"),
            patch.object(helper_client, "_peer_uid", return_value=0),
            patch.object(
                helper_client, "authenticate_server", new_callable=AsyncMock
            ),
            patch.object(
                SignedSession, "open", new_callable=AsyncMock
            ) as opening,
        ):
            for body in invalid:
                reader = asyncio.StreamReader()
                reader.feed_data(struct.pack(">I", len(body)) + body)
                writer = Mock()
                with (
                    self.subTest(challenge=body),
                    patch.object(
                        asyncio,
                        "open_unix_connection",
                        new=AsyncMock(return_value=(reader, writer)),
                    ),
                    self.assertRaises(helper_client.ProtocolError),
                ):
                    await helper_client.HelperClient().connect()
                writer.write.assert_not_called()
            opening.assert_not_awaited()

    async def test_signing_failure_never_dispatches_unsigned_request(
        self,
    ) -> None:
        """
        Report pre-dispatch failure without an uncertain-action claim.

        :return: None.
        :rtype: None
        """

        client = helper_client.HelperClient()
        writer = Mock()
        client._reader = asyncio.StreamReader()
        client._writer = writer
        client._identity_verified = True
        signer = Mock(spec=SignedSession)
        signer.encode = AsyncMock(side_effect=SigningError("denied"))
        client._signer = signer
        with self.assertRaises(helper_client.ProtocolError):
            await client.request("HIBERNATE")
        writer.write.assert_not_called()
        writer.close.assert_called_once()

    async def test_signed_wire_is_the_only_dispatched_payload(self) -> None:
        """
        Frame the signed envelope, not the inner unsigned command.

        :return: None.
        :rtype: None
        """

        identifier = "a" * 32
        response = json.dumps(
            {
                "protocol": 2,
                "id": identifier,
                "command": "STATUS",
                "outcome": "completed",
                "code": "ok",
                "data": {},
            }
        ).encode()
        reader = asyncio.StreamReader()
        reader.feed_data(struct.pack(">I", len(response)) + response)
        writer = Mock()
        writer.drain = AsyncMock()
        client = helper_client.HelperClient()
        client._reader = reader
        client._writer = writer
        client._identity_verified = True
        signer = Mock(spec=SignedSession)
        signer.encode = AsyncMock(return_value=b"signed-envelope")
        client._signer = signer
        reply = await client.request("STATUS", request_id=identifier)
        self.assertEqual(reply["command"], "STATUS")
        writer.write.assert_called_once_with(
            struct.pack(">I", len(b"signed-envelope")) + b"signed-envelope"
        )
        unsigned = json.loads(signer.encode.await_args.args[0])
        self.assertEqual(unsigned["command"]["name"], "STATUS")
        client.close()
