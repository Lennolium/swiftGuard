#!/usr/bin/env python3

"""
scripts/test_code_signing.py: Isolate signing identity selection.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.34"
__date__ = "2026-11-29"
__status__ = "Development"

import subprocess
import unittest
from unittest.mock import Mock, patch

from scripts import code_signing


class CodeSigningTests(unittest.TestCase):
    """
    Reject missing, expired, ambiguous or differently keyed identities.
    """

    def test_only_exact_valid_certificate_is_selected(self) -> None:
        """
        Never select by display name alone or fall back to ad hoc.

        :return: None.
        :rtype: None
        """

        approved = (
            f'  1) {code_signing.SIGNING_SHA1} "{code_signing.SIGNING_NAME}"\n'
        )
        for output, allowed in (
            (approved, True),
            ("  0 valid identities found\n", False),
            (approved * 2, False),
            (approved.replace(code_signing.SIGNING_SHA1, "A" * 40), False),
            (approved.replace(code_signing.SIGNING_NAME, "Unrelated"), False),
            (approved.rstrip() + " (CSSMERR_TP_CERT_EXPIRED)\n", False),
        ):
            with (
                self.subTest(output=output),
                patch.object(
                    code_signing.subprocess,
                    "run",
                    return_value=Mock(stdout=output),
                ) as run,
            ):
                if allowed:
                    self.assertEqual(
                        code_signing.signing_identity(),
                        code_signing.SIGNING_SHA1,
                    )
                else:
                    with self.assertRaises(RuntimeError):
                        code_signing.signing_identity()
                run.assert_called_once_with(
                    [
                        "/usr/bin/security",
                        "find-identity",
                        "-v",
                        "-p",
                        "codesigning",
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )

    def test_keychain_query_failure_aborts(self) -> None:
        """
        Propagate tool failure rather than signing with a different key.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(
                code_signing.subprocess,
                "run",
                side_effect=subprocess.CalledProcessError(1, ["security"]),
            ),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            code_signing.signing_identity()
