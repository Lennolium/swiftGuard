#!/usr/bin/env python3

"""
storage/keys.py: Purpose-separated application storage keys.

Derive independent encryption keys from the Keychain root. Do not create
additional Keychain entries.
"""

from __future__ import annotations

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

# Imports.
import base64

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

APPLICATION_KEY_SALT = b"dev.lennolium.swiftguard.storage.v1"


def derive_storage_key(root_key: str, purpose: bytes) -> bytes:
    """
    Derive a 256-bit key for one storage purpose.

    :param root_key: Existing URL-safe base64 Keychain root.
    :type root_key: str
    :param purpose: Domain-separation label for the derived key.
    :type purpose: bytes
    :return: Derived 256-bit key.
    :rtype: bytes
    :raises ValueError: If the root key is malformed.
    """

    try:
        encoded_key = root_key.encode("ascii")
        raw_key = base64.b64decode(encoded_key, altchars=b"-_", validate=True)
    except (ValueError, UnicodeError) as error:
        raise ValueError("Invalid storage root key") from error
    if len(raw_key) != 32 or base64.urlsafe_b64encode(raw_key) != encoded_key:
        raise ValueError("Invalid storage root key length")
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=APPLICATION_KEY_SALT,
        info=b"swiftGuard/" + purpose,
    ).derive(raw_key)


def configuration_fernet_key(root_key: str) -> bytes:
    """
    Return a Fernet-compatible configuration key.

    :param root_key: Existing URL-safe base64 Keychain root.
    :type root_key: str
    :return: Domain-separated Fernet key.
    :rtype: bytes
    :raises ValueError: If the root key is malformed.
    """

    return base64.urlsafe_b64encode(
        derive_storage_key(root_key, b"configuration")
    )
