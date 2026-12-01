#!/usr/bin/env python3

"""
core/exceptions.py: Define actionable application failure categories.
"""

from __future__ import annotations

import errno

# Header.
__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"


class SwiftGuardError(Exception):
    """
    Identify application-specific failures, not ordinary sensor events.
    """


class SettingsTransferError(SwiftGuardError, ValueError):
    """
    Reject missing, altered, unsupported, or conflicting settings.
    """


class ConfigurationIntegrityError(SettingsTransferError):
    """
    Reject configuration state changed outside an authorized commit.
    """


class ConfigurationMissingError(ConfigurationIntegrityError):
    """
    Identify an absent configuration with independent prior-state proof.
    """


def configuration_emergency_reason(error: Exception) -> str | None:
    """
    Allow fixed sleep only for proven file loss or checksum mismatch.

    :param error: Failure from a configuration verification boundary.
    :type error: Exception
    :return: Proven eligible category, otherwise no emergency reaction.
    :rtype: str or None
    """

    if isinstance(error, ConfigurationMissingError):
        return "missing"
    if isinstance(error, ConfigurationIntegrityError) and str(error) in (
        "Configuration changed externally",
        "Configuration integrity check failed",
    ):
        return "hash"
    return None


def configuration_failure_reason(error: Exception) -> str:
    """
    Classify known failures without exposing arbitrary exception text.

    :param error: Configuration verification or persistence failure.
    :type error: Exception
    :return: Safe diagnostic identifier, never file contents or secrets.
    :rtype: str
    """

    if isinstance(error, (FileNotFoundError, ConfigurationMissingError)):
        return "missing"
    if isinstance(error, PermissionError):
        return "permission"
    if isinstance(error, OSError):
        return "unsafe_file" if error.errno == errno.ELOOP else "io"
    if not isinstance(error, SettingsTransferError):
        return "unknown"
    return {
        "Configuration changed externally": "hash",
        "Configuration integrity check failed": "hash",
        "Configuration appeared externally": "unexpected",
        "Configuration is missing but Keychain entries exist": "missing",
        "Configuration Keychain state changed": "keychain_changed",
        "Configuration key or anchor is missing": "keychain_missing",
        "Keychain read failed": "keychain_access",
        "Keychain write failed": "keychain_access",
        "Settings must be a regular file": "unsafe_file",
        "Settings exceed the size limit": "size",
        "Configuration is too large": "size",
        "Configuration cannot be decrypted or decoded": "decode",
        "Configuration must be a JSON object": "format",
        "Unsupported or malformed configuration fields": "format",
        "Unsupported configured appearance": "format",
        "Unsupported configured language": "format",
        "Configuration directory must be private": "permissions",
        "Configuration lock is not regular": "unsafe_file",
    }.get(str(error), "unknown")
