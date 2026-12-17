#!/usr/bin/env python3

"""
platform/helper_signing.py: Sign requests with a native Keychain key.

Use the classic macOS Keychain deliberately: Secure Enclave persistence
requires entitlements unavailable to our Developer-ID-free distribution.
Never derive this identity from the configuration encryption key.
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
import logging
import os
import sys
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures.thread import ThreadPoolExecutor
from threading import BoundedSemaphore
from typing import TypeVar

from core.platform.helper_identity import acquire_slot

DOMAIN = b"swiftGuard/helper-request/v1\0"
KEY_LABEL = "swiftGuard Helper Request Signing"
LOGGER = logging.getLogger(__name__)
MAX_PAYLOAD = 32_000
_T = TypeVar("_T")
_WORKER = ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="helper-signing"
)
_SLOT = BoundedSemaphore(1)


class SigningError(Exception):
    """
    Deny production transport when its signing identity is unavailable.
    """


async def _off_loop(operation: Callable[[], _T]) -> _T:
    """
    Admit one native Keychain operation without an unbounded queue.

    :param operation: Native operation executed on the dedicated worker.
    :type operation: typing.Callable[[], _T]
    :return: Native operation result.
    :rtype: _T
    """

    import asyncio

    if not await acquire_slot(_SLOT):
        raise SigningError("Helper signing worker is busy")
    try:
        future = _WORKER.submit(operation)
    except BaseException:
        _SLOT.release()
        raise

    def completed(result: Future[_T]) -> None:
        """
        Release admission even if the awaiting connection was retired.

        :param result: Completed native operation.
        :type result: concurrent.futures.Future[_T]
        :return: None.
        :rtype: None
        """

        _SLOT.release()

    future.add_done_callback(completed)
    return await asyncio.wrap_future(future)


class NativeSigningKey:
    """
    Retain a nonexportable software P-256 private-key reference.
    """

    def __init__(
        self,
        reference: object,
        public_key: bytes,
    ) -> None:
        """
        Keep the private reference and its exportable public identity.

        :param reference: Native SecKey reference, never private bytes.
        :type reference: object
        :param public_key: Uncompressed X9.63 P-256 public key.
        :type public_key: bytes
        :return: None.
        :rtype: None
        """

        if len(public_key) != 65 or public_key[0] != 4:
            raise SigningError("Invalid helper signing public key")
        self._reference = reference
        self.public_key = public_key

    @classmethod
    def load(cls) -> NativeSigningKey:
        """
        Load or create only this user's dedicated classic Keychain key.

        Only a genuinely absent item permits creation. Locked, denied or
        otherwise inaccessible keys never trigger identity replacement.

        :return: Validated persistent signing identity.
        :rtype: NativeSigningKey
        :raises SigningError: If native key access or validation fails.
        """

        if (
            sys.platform != "darwin"
            or os.geteuid() < 500
            or os.getuid() != os.geteuid()
        ):
            raise SigningError("Signing requires a normal macOS user")
        import Security as native

        tag = (
            f"dev.lennolium.swiftguard.helper-signing.v1.{os.geteuid()}"
        ).encode("ascii")
        reference = cls._load_reference(tag)
        cls._validate_reference(reference, tag)
        public = native.SecKeyCopyPublicKey(reference)
        if public is None:
            raise SigningError("Cannot obtain helper signing public key")
        exported, error = native.SecKeyCopyExternalRepresentation(public, None)
        if exported is None or error is not None:
            raise SigningError("Cannot export helper signing public key")
        return cls(reference, bytes(exported))

    @staticmethod
    def _load_reference(tag: bytes) -> object:
        """
        Create a private key only when the tagged item is absent.

        :param tag: Dedicated user-specific application tag.
        :type tag: bytes
        :return: Existing or newly created native private-key reference.
        :rtype: object
        """

        import Security as native

        query = {
            native.kSecClass: native.kSecClassKey,
            native.kSecAttrApplicationTag: tag,
            native.kSecAttrKeyType: native.kSecAttrKeyTypeECSECPrimeRandom,
            native.kSecAttrKeyClass: native.kSecAttrKeyClassPrivate,
            native.kSecReturnRef: True,
            native.kSecMatchLimit: native.kSecMatchLimitOne,
            native.kSecUseAuthenticationUI: native.kSecUseAuthenticationUIFail,
        }
        status, reference = native.SecItemCopyMatching(query, None)
        if status == native.errSecItemNotFound:
            reference, error = native.SecKeyCreateRandomKey(
                {
                    native.kSecAttrKeyType: (
                        native.kSecAttrKeyTypeECSECPrimeRandom
                    ),
                    native.kSecAttrKeySizeInBits: 256,
                    native.kSecAttrIsExtractable: False,
                    native.kSecAttrIsSensitive: True,
                    native.kSecPrivateKeyAttrs: {
                        native.kSecAttrIsPermanent: True,
                        native.kSecAttrLabel: KEY_LABEL,
                        native.kSecAttrApplicationTag: tag,
                        native.kSecAttrIsExtractable: False,
                    },
                },
                None,
            )
            if reference is None or error is not None:
                raise SigningError("Cannot create helper signing key")
        elif status != native.errSecSuccess or reference is None:
            raise SigningError("Cannot access helper signing key")
        return reference

    @staticmethod
    def _validate_reference(
        reference: object,
        tag: bytes,
    ) -> None:
        """
        Verify private-key properties before updating its display label.

        :param reference: Native private key returned by the Keychain.
        :type reference: object
        :param tag: Dedicated user-specific application tag.
        :type tag: bytes
        :return: None.
        :rtype: None
        """

        import Security as native

        attributes = native.SecKeyCopyAttributes(reference)
        # Native false may be bridged as numeric zero, not Python False.
        if (
            attributes is None
            or attributes.get(native.kSecAttrKeyType)
            != native.kSecAttrKeyTypeECSECPrimeRandom
            or attributes.get(native.kSecAttrKeySizeInBits) != 256
            or attributes.get(native.kSecAttrKeyClass)
            != native.kSecAttrKeyClassPrivate
            or attributes.get(native.kSecAttrIsExtractable) != 0
        ):
            raise SigningError("Unexpected helper signing key attributes")
        if attributes.get(native.kSecAttrLabel) != KEY_LABEL:
            status = native.SecItemUpdate(
                {
                    native.kSecClass: native.kSecClassKey,
                    native.kSecAttrApplicationTag: tag,
                    native.kSecAttrKeyClass: native.kSecAttrKeyClassPrivate,
                    native.kSecUseAuthenticationUI: (
                        native.kSecUseAuthenticationUIFail
                    ),
                },
                {native.kSecAttrLabel: KEY_LABEL},
            )
            if status != native.errSecSuccess:
                LOGGER.warning(
                    "Cannot update helper signing key display label: "
                    f"status={status}"
                )

    def sign(
        self,
        message: bytes,
    ) -> bytes:
        """
        Sign exact session-bound bytes without exporting private data.

        :param message: Domain-separated protocol transcript.
        :type message: bytes
        :return: DER-encoded ECDSA/SHA-256 signature.
        :rtype: bytes
        :raises SigningError: If signing is denied or unavailable.
        """

        import Security as native

        signature, error = native.SecKeyCreateSignature(
            self._reference,
            native.kSecKeyAlgorithmECDSASignatureMessageX962SHA256,
            message,
            None,
        )
        if signature is None or error is not None:
            raise SigningError("Cannot sign helper request")
        result = bytes(signature)
        if not 8 <= len(result) <= 72:
            raise SigningError("Invalid helper request signature")
        return result


class SignedSession:
    """
    Bind every request to the authenticated helper's fresh challenge.
    """

    def __init__(
        self,
        challenge: bytes,
        key: NativeSigningKey,
    ) -> None:
        """
        Start a connection-local signing sequence at zero.

        :param challenge: Exactly 32 fresh helper-generated bytes.
        :type challenge: bytes
        :param key: Dedicated user signing identity.
        :type key: NativeSigningKey
        :return: None.
        :rtype: None
        """

        if len(challenge) != 32:
            raise SigningError("Invalid helper signing challenge")
        self._challenge = challenge
        self._key = key
        self._sequence = 0

    @classmethod
    async def open(
        cls,
        challenge: bytes,
    ) -> SignedSession:
        """
        Access the Keychain only after native helper authentication.

        :param challenge: Fresh challenge from the verified helper.
        :type challenge: bytes
        :return: Ready session with a persistent signing identity.
        :rtype: SignedSession
        """

        key = await _off_loop(NativeSigningKey.load)
        return cls(challenge, key)

    async def encode(
        self,
        payload: bytes,
    ) -> bytes:
        """
        Sign a bounded request and advance the connection counter.

        Caller serialization prevents concurrent use. A failed or
        cancelled exchange must retire the entire connection.

        :param payload: Exact existing protocol-v2 request JSON bytes.
        :type payload: bytes
        :return: Strict signed-envelope JSON.
        :rtype: bytes
        """

        if not 0 < len(payload) <= MAX_PAYLOAD:
            raise SigningError("Signed helper request exceeds payload limit")
        if self._sequence >= 1 << 64:
            raise SigningError("Helper signing sequence exhausted")
        sequence = self._sequence
        transcript = (
            DOMAIN + self._challenge + sequence.to_bytes(8, "big") + payload
        )
        signature = await _off_loop(lambda: self._key.sign(transcript))
        envelope = json.dumps(
            {
                "signing": 1,
                "sequence": sequence,
                "public_key": self._key.public_key.hex(),
                "payload": payload.hex(),
                "signature": signature.hex(),
            },
            separators=(",", ":"),
        ).encode("ascii")
        self._sequence += 1
        return envelope
