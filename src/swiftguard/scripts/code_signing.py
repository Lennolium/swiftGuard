#!/usr/bin/env python3

"""
scripts/code_signing.py: Select the dedicated local signing identity.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import re
import subprocess  # nosec B404 - No user input.

SIGNING_NAME = "Lennart Haack (swiftGuard Code Signing)"
SIGNING_SHA1 = "C41DC4BFFC8BBF82286BAD901F5692E654623660"
APP_PROFILE = "certificate_pinned_v1"


def signing_identity() -> str:
    """
    Resolve one valid dedicated identity without an ad-hoc fallback.

    :return: Exact certificate fingerprint accepted by codesign.
    :rtype: str
    :raises RuntimeError: If the identity is missing or ambiguous.
    """

    result = subprocess.run(  # nosec B603  # noqa: S603
            ["/usr/bin/security", "find-identity", "-v", "-p", "codesigning"],
            capture_output=True,
            text=True,
            check=True,
            )
    matches = re.findall(
            r'^\s*\d+\)\s+([A-Fa-f0-9]{40})\s+"'
            + re.escape(SIGNING_NAME)
            + r'"\s*$',
            result.stdout,
            re.MULTILINE,
            )
    if matches != [SIGNING_SHA1]:
        raise RuntimeError(
                "One valid signing identity named "
                f"{SIGNING_NAME!r} ({SIGNING_SHA1}) is required "
                "in the build user's keychain"
                )
    return matches[0]
