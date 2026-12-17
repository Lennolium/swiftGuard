#!/usr/bin/env python3

"""
storage/settings.py: Authenticated encrypted configuration
persistence.

Verify the configuration anchor before decrypting and preserve unknown
document fields when updating current preferences.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import copy
import fcntl
import hashlib
import hmac
import json
import logging
import os
import stat
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Protocol

from cryptography.fernet import Fernet, InvalidToken

from core.exceptions import (
    ConfigurationIntegrityError,
    ConfigurationMissingError,
    SettingsTransferError,
    configuration_emergency_reason,
    configuration_failure_reason,
)
from core.protection.model import Device, DeviceIdentity, Rule
from core.storage.keys import configuration_fernet_key, derive_storage_key
from core.storage.preferences import (
    Preferences,
    approval_record,
    approved_device,
    decode_preferences,
    encode_preferences,
    object_map,
)
from core.storage.preferences import (
    same_approval as same_approval,  # noqa: PLC0414 -- Public compatibility.
)

LOGGER = logging.getLogger(__name__)
CONFIGURATION_ACCOUNT = "swiftguard@lennolium.dev"
MAX_CONFIG_BYTES = 8 * 1024 * 1024
MAX_CACHED_APPROVALS = 2048
# Not hexadecimal, so it can never equal a BLAKE2b configuration anchor.
PENDING_ANCHOR_PREFIX = "pending:"


class PasswordStore(Protocol):
    """
    Limit the key-store boundary to password reads and explicit writes.
    """

    def get_password(
        self,
        service: str,
        username: str,
    ) -> str | None:
        """
        Retrieve a key or anchor without creating an entry.

        :param service: Keychain service name.
        :type service: str
        :param username: Account within the service.
        :type username: str
        :return: Existing value, or None when absent.
        :rtype: str or None
        """

        ...

    def set_password(
        self,
        service: str,
        username: str,
        password: str,
    ) -> None:
        """
        Store a value in the explicitly selected namespace.

        :param service: Keychain service name.
        :type service: str
        :param username: Account within the service.
        :type username: str
        :param password: Secret value to store.
        :type password: str
        :return: None.
        :rtype: None
        """

        ...


class MacPasswords:
    """
    Use only macOS Keychain and expose failures without secret details.
    """

    def __init__(self) -> None:
        """
        Select macOS Keychain explicitly, never a plaintext plugin.

        :return: None.
        :rtype: None
        """

        from keyring.backends.macOS import Keyring

        self.backend = Keyring()

    def get_password(
        self,
        service: str,
        username: str,
    ) -> str | None:
        """
        Read an existing Keychain value without automatic creation.

        :param service: Keychain service.
        :type service: str
        :param username: Keychain account.
        :type username: str
        :return: Secret value or None.
        :rtype: str or None
        :raises SettingsTransferError: If Keychain access fails.
        """

        from keyring.errors import KeyringError

        try:
            return self.backend.get_password(service, username)
        except KeyringError:
            raise SettingsTransferError("Keychain read failed") from None

    def set_password(
        self,
        service: str,
        username: str,
        password: str,
    ) -> None:
        """
        Write only the explicitly requested Keychain entry.

        :param service: Keychain service.
        :type service: str
        :param username: Keychain account.
        :type username: str
        :param password: Secret to store.
        :type password: str
        :return: None.
        :rtype: None
        :raises SettingsTransferError: If Keychain access fails.
        """

        from keyring.errors import KeyringError

        try:
            self.backend.set_password(service, username, password)
        except KeyringError:
            raise SettingsTransferError("Keychain write failed") from None


class ConfigurationStore:
    """
    Commit encrypted settings before publishing new preferences.

    File and Keychain writes cannot form one atomic transaction. A
    root-bound pending anchor lets an interrupted first publication
    resume. Other mismatches fail closed and block later writes. New
    app writers share an exclusive file lock.
    """

    def __init__(
        self,
        path: Path,
        passwords: PasswordStore,
    ) -> None:
        """
        Verify existing settings or prepare defaults without writes.

        :param path: Application's encrypted configuration file.
        :type path: pathlib.Path
        :param passwords: OS Keychain or isolated test backend.
        :type passwords: PasswordStore
        :return: None.
        :rtype: None
        :raises SettingsTransferError: If settings cannot be verified.
        :raises OSError: If an existing file cannot be read.
        """

        self.path = path
        self.passwords = passwords
        self.failed = False
        self.failure_reason = "unknown"
        self.emergency_reason: str | None = None
        self.approval_cache: dict[DeviceIdentity, bool] = {}
        self.key = passwords.get_password(
            "swiftGuard-key", CONFIGURATION_ACCOUNT
        )
        self.anchor = passwords.get_password(
            "swiftGuard-hash", CONFIGURATION_ACCOUNT
        )
        self.pending = is_pending_anchor(self.anchor, self.key)
        self.created = False
        self.source: Path | None = None
        try:
            path.lstat()
        except FileNotFoundError:
            pass
        else:
            self.source = path
        if (
            self.source is None
            and not self.pending
            and (self.key is not None or self.anchor is not None)
        ):
            raise ConfigurationMissingError(
                "Configuration is missing but Keychain entries exist"
            )
        self.document: dict[str, object] = {}
        if self.source is not None:
            try:
                plaintext = (
                    read_pending_settings(self.source, self.key)
                    if self.pending
                    else read_settings(self.source, passwords)
                )
            except FileNotFoundError as error:
                if not self.pending and (
                    self.key is not None or self.anchor is not None
                ):
                    raise ConfigurationMissingError(
                        "Expected configuration is missing"
                    ) from error
                raise
            self.document = object_map(json.loads(plaintext))
            if not self.document:
                raise SettingsTransferError("Existing configuration is empty")
        try:
            self.preferences = decode_preferences(self.document)
            new = object_map(self.document.get("Redesign", {}))
            revoked = new.get("revoked", [])
            if not isinstance(revoked, list):
                raise TypeError("Invalid revoked approvals")
            self.revoked = tuple(approved_device(value) for value in revoked)
        except (ValueError, KeyError, TypeError) as error:
            raise SettingsTransferError(
                "Unsupported or malformed configuration fields"
            ) from error
        if self.pending:
            LOGGER.warning("Interrupted first configuration will resume")
        elif self.source is not None:
            LOGGER.info("Encrypted configuration authenticated")

    def is_approved(
        self,
        device: Device,
    ) -> bool:
        """
        Resolve identities while honoring explicit revocations.

        :param device: Observed real device.
        :type device: Device
        :return: Verified authorization state.
        :rtype: bool
        """

        if device.identity is None:
            return False
        if device.identity not in self.approval_cache:
            if len(self.approval_cache) >= MAX_CACHED_APPROVALS:
                self.approval_cache.clear()
            self.approval_cache[device.identity] = self.resolve_approval(
                device
            )
        return self.approval_cache[device.identity]

    @property
    def history_key(self) -> bytes:
        """
        Return the domain-separated history key.

        :return: Derived history encryption key.
        :rtype: bytes
        :raises SettingsTransferError: If the root key is unavailable.
        """

        if self.key is None:
            raise SettingsTransferError("Storage root key is missing")
        return derive_storage_key(self.key, b"history")

    def initialize(self) -> None:
        """
        Publish first-start defaults before history uses the root key.

        Resume an interrupted first publication; leave anchored
        configurations unchanged.

        :return: None.
        :rtype: None
        :raises SettingsTransferError: If publication is rejected.
        :raises OSError: If the configuration cannot be written.
        """

        if self.anchor is not None and not self.pending:
            return
        document = copy.deepcopy(self.document)
        if not document:
            new = encode_preferences(self.preferences)
            new["revoked"] = []
            document["Redesign"] = new
        self.write(document)
        self.document = document
        self.created = True

    def resolve_approval(
        self,
        device: Device,
    ) -> bool:
        """
        Resolve one uncached identity using current approvals.

        :param device: Observed real device with an identity.
        :type device: Device
        :return: Verified authorization state.
        :rtype: bool
        """

        if device.identity is None:
            raise ValueError("Device identity is required for approval")
        if any(
            same_approval(item.identity, device.identity)
            for item in self.preferences.dead_man_switches
        ):
            return False
        if any(
            same_approval(item.identity, device.identity)
            for item in self.revoked
        ):
            return False
        return any(
            same_approval(item.identity, device.identity)
            for item in self.preferences.approvals
        )

    def update(
        self,
        *,
        sensors: dict[str, bool] | None = None,
        rule: Rule | None = None,
        approval: tuple[Device, bool] | None = None,
        dead_man_switch: tuple[Device, bool] | None = None,
        preferences: Preferences | None = None,
        armed: bool | None = None,
        setup_completed: bool | None = None,
    ) -> None:
        """
        Save preferences while preserving unknown document fields.

        :param sensors: Optional monitoring selection.
        :type sensors: dict[str, bool] or None
        :param rule: Optional response rule.
        :type rule: Rule or None
        :param approval: Real device and requested approval.
        :type approval: tuple[Device, bool] or None
        :param dead_man_switch: Device and disconnect-alarm selection.
        :type dead_man_switch: tuple[Device, bool] or None
        :param preferences: Optional complete UI preference update.
        :type preferences: Preferences or None
        :param armed: Optional persistent protection state.
        :type armed: bool or None
        :param setup_completed: Explicit initial review consent.
        :type setup_completed: bool or None
        :return: None.
        :rtype: None
        :raises SettingsTransferError: If verification or saving fails.
        :raises OSError: If filesystem operations fail.
        """

        if self.failed:
            raise SettingsTransferError("Configuration writer is blocked")
        updated = preferences or self.preferences
        if setup_completed is not None:
            if type(setup_completed) is not bool:
                raise ValueError("Invalid setup state")
            updated = replace(updated, setup_completed=setup_completed)
        if armed is not None:
            if type(armed) is not bool:
                raise ValueError("Invalid protection state")
            updated = replace(updated, armed=armed)
        if sensors is not None:
            updated = replace(updated, sensors=dict(sensors))
        if rule is not None:
            updated = replace(updated, rule=rule)
        revoked = self.revoked
        if approval is not None:
            device, allowed = approval
            approval_record(device)
            approvals = tuple(
                item
                for item in updated.approvals
                if not same_approval(item.identity, device.identity)
            )
            revoked = tuple(
                item
                for item in revoked
                if not same_approval(item.identity, device.identity)
            )
            remembered = replace(device, connected=False)
            if allowed:
                approvals += (remembered,)
                updated = replace(
                    updated,
                    dead_man_switches=tuple(
                        item
                        for item in updated.dead_man_switches
                        if not same_approval(item.identity, device.identity)
                    ),
                )
            else:
                revoked += (remembered,)
            updated = replace(updated, approvals=approvals)
        if dead_man_switch is not None:
            device, enabled = dead_man_switch
            approval_record(device)
            switches = tuple(
                item
                for item in updated.dead_man_switches
                if not same_approval(item.identity, device.identity)
            )
            if enabled:
                switches += (replace(device, connected=False),)
                updated = replace(
                    updated,
                    approvals=tuple(
                        item
                        for item in updated.approvals
                        if not same_approval(item.identity, device.identity)
                    ),
                )
                revoked = tuple(
                    item
                    for item in revoked
                    if not same_approval(item.identity, device.identity)
                )
            updated = replace(updated, dead_man_switches=switches)
        if updated == self.preferences and revoked == self.revoked:
            return
        document = copy.deepcopy(self.document)
        new = encode_preferences(updated)
        new["revoked"] = [approval_record(device) for device in revoked]
        document["Redesign"] = new
        try:
            decode_preferences(document)
            self.write(document)
        except (ValueError, TypeError, KeyError, OSError) as error:
            self.failed = True
            self.failure_reason = configuration_failure_reason(error)
            self.emergency_reason = configuration_emergency_reason(error)
            LOGGER.error(
                f"Configuration commit failed: reason={self.failure_reason}"
            )
            raise SettingsTransferError(
                "Configuration commit failed"
            ) from None
        self.document = document
        self.preferences = updated
        self.revoked = revoked
        self.approval_cache.clear()
        self.created = False

    def write(
        self,
        document: dict[str, object],
    ) -> None:
        """
        Publish flushed ciphertext and update the shared hash anchor.

        Verify expected file and key state again under the writer lock.
        Never recreate missing keys for an existing configuration. A
        first publication commits to its new root in the anchor slot
        before storing the root.

        :param document: Validated complete settings document.
        :type document: dict[str, object]
        :return: None.
        :rtype: None
        :raises SettingsTransferError: If existing state differs.
        :raises OSError: If publication fails.
        """

        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if (
            self.path.parent.is_symlink()
            or self.path.parent.stat().st_mode & 0o077
        ):
            raise SettingsTransferError(
                "Configuration directory must be private"
            )
        lock = os.open(
            self.path.with_suffix(".lock"),
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK,
            0o600,
        )
        try:
            if not stat.S_ISREG(os.fstat(lock).st_mode):
                raise SettingsTransferError(
                    "Configuration lock is not regular"
                )
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            current_key = self.passwords.get_password(
                "swiftGuard-key", CONFIGURATION_ACCOUNT
            )
            current_anchor = self.passwords.get_password(
                "swiftGuard-hash", CONFIGURATION_ACCOUNT
            )
            if current_key != self.key or current_anchor != self.anchor:
                raise ConfigurationIntegrityError(
                    "Configuration Keychain state changed"
                )
            if self.source is not None and not self.pending:
                try:
                    contents = read_regular_file(self.source)
                except FileNotFoundError as error:
                    raise ConfigurationMissingError(
                        "Expected configuration is missing"
                    ) from error
                actual = hashlib.blake2b(
                    contents, person=b"swiftGuard-2024"
                ).hexdigest()
                if actual != self.anchor:
                    raise ConfigurationIntegrityError(
                        "Configuration changed externally"
                    )
            elif self.source is None and (
                self.path.exists() or self.path.is_symlink()
            ):
                raise ConfigurationIntegrityError(
                    "Configuration appeared externally"
                )
            root_key = self.key
            if root_key is None:
                root_key = Fernet.generate_key().decode("ascii")
                commitment = pending_anchor(root_key)
                self.passwords.set_password(
                    "swiftGuard-hash", CONFIGURATION_ACCOUNT, commitment
                )
                self.anchor = commitment
                self.pending = True
                self.passwords.set_password(
                    "swiftGuard-key", CONFIGURATION_ACCOUNT, root_key
                )
                self.key = root_key
            ciphertext = Fernet(configuration_fernet_key(root_key)).encrypt(
                json.dumps(
                    document, ensure_ascii=True, sort_keys=True
                ).encode()
            )
            if len(ciphertext) > MAX_CONFIG_BYTES:
                raise SettingsTransferError("Configuration is too large")
            descriptor, temporary = tempfile.mkstemp(
                prefix=".configuration-", dir=self.path.parent
            )
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(ciphertext)
                    stream.flush()
                    os.fsync(stream.fileno())
                if self.source == self.path:
                    os.replace(temporary, self.path)
                else:
                    os.link(temporary, self.path, follow_symlinks=False)
                directory = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
                anchor = hashlib.blake2b(
                    ciphertext, person=b"swiftGuard-2024"
                ).hexdigest()
                self.passwords.set_password(
                    "swiftGuard-hash", CONFIGURATION_ACCOUNT, anchor
                )
            finally:
                if Path(temporary).exists():
                    Path(temporary).unlink()
            self.anchor = anchor
            self.pending = False
            self.source = self.path
            LOGGER.info("Encrypted configuration committed")
        finally:
            os.close(lock)


def read_regular_file(path: Path) -> bytes:
    """
    Read a bounded regular file without following its final symlink.

    :param path: Input file to read.
    :type path: pathlib.Path
    :return: File contents.
    :rtype: bytes
    :raises OSError: If the file cannot be opened or read.
    :raises SettingsTransferError: If it is not regular or is too large.
    """

    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise SettingsTransferError("Settings must be a regular file")
        contents = stream.read(MAX_CONFIG_BYTES + 1)
    if len(contents) > MAX_CONFIG_BYTES:
        raise SettingsTransferError("Settings exceed the size limit")
    return contents


def read_settings(
    path: Path,
    passwords: PasswordStore,
) -> bytes:
    """
    Verify and decrypt the current encrypted configuration.

    :param path: Encrypted configuration file.
    :type path: pathlib.Path
    :param passwords: Keychain-compatible backend.
    :type passwords: PasswordStore
    :return: Authenticated JSON bytes.
    :rtype: bytes
    :raises SettingsTransferError: If integrity or decoding fails.
    :raises OSError: If the input file cannot be read.
    """

    ciphertext = read_regular_file(path)
    anchor = passwords.get_password("swiftGuard-hash", CONFIGURATION_ACCOUNT)
    key = passwords.get_password("swiftGuard-key", CONFIGURATION_ACCOUNT)
    if anchor is None or key is None:
        raise SettingsTransferError("Configuration key or anchor is missing")
    actual = hashlib.blake2b(ciphertext, person=b"swiftGuard-2024").hexdigest()
    if not hmac.compare_digest(actual.encode(), anchor.encode()):
        raise ConfigurationIntegrityError(
            "Configuration integrity check failed"
        )
    return decrypt_settings(ciphertext, key)


def read_pending_settings(
    path: Path,
    key: str | None,
) -> bytes:
    """
    Authenticate an unanchored first publication with its root key.

    :param path: Encrypted configuration file.
    :type path: pathlib.Path
    :param key: Root committed by the pending anchor.
    :type key: str or None
    :return: Authenticated JSON bytes.
    :rtype: bytes
    :raises SettingsTransferError: If the key is missing or invalid.
    :raises OSError: If the input file cannot be read.
    """

    ciphertext = read_regular_file(path)
    if key is None:
        raise SettingsTransferError("Configuration key is missing")
    return decrypt_settings(ciphertext, key)


def decrypt_settings(
    ciphertext: bytes,
    key: str,
) -> bytes:
    """
    Decrypt one configuration token and require a JSON object.

    :param ciphertext: Fernet configuration token.
    :type ciphertext: bytes
    :param key: Keychain storage root.
    :type key: str
    :return: Authenticated JSON bytes.
    :rtype: bytes
    :raises SettingsTransferError: If decryption or decoding fails.
    """

    try:
        plaintext = Fernet(configuration_fernet_key(key)).decrypt(ciphertext)
        document = json.loads(plaintext)
    except (InvalidToken, ValueError, UnicodeError, RecursionError) as error:
        raise SettingsTransferError(
            "Configuration cannot be decrypted or decoded"
        ) from error
    if not isinstance(document, dict):
        raise SettingsTransferError("Configuration must be a JSON object")
    return plaintext


def pending_anchor(key: str) -> str:
    """
    Bind an unfinished first publication to its storage root.

    :param key: New Keychain storage root.
    :type key: str
    :return: Anchor value that no configuration digest can match.
    :rtype: str
    :raises ValueError: If the root key is malformed.
    """

    return (
        PENDING_ANCHOR_PREFIX
        + derive_storage_key(key, b"configuration-pending").hex()
    )


def is_pending_anchor(
    anchor: str | None,
    key: str | None,
) -> bool:
    """
    Accept only a pending anchor that matches the stored root.

    Without the root, the pending state matches a full Keychain reset.

    :param anchor: Current anchor slot value.
    :type anchor: str or None
    :param key: Current storage root.
    :type key: str or None
    :return: Whether a first publication may resume.
    :rtype: bool
    :raises SettingsTransferError: If a pending root is malformed.
    """

    if anchor is None or not anchor.startswith(PENDING_ANCHOR_PREFIX):
        return False
    if key is None:
        return True
    try:
        expected = pending_anchor(key)
    except ValueError:
        raise SettingsTransferError("Storage root key is malformed") from None
    return hmac.compare_digest(anchor.encode(), expected.encode())
