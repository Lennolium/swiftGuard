#!/usr/bin/env python3

"""
protection/test_profiler_fields.py: Verify profiler identifier parsing.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import unittest

from core.protection.profiler_fields import identifier


class ProfilerFieldTests(unittest.TestCase):
    """
    Normalize profiler identifiers without inventing a shorter identity.
    """

    def test_identifier_extracts_a_standalone_four_digit_value(self) -> None:
        """
        Keep the reported vendor name suffix out of the identifier.

        :return: None.
        :rtype: None.
        """

        for value, expected in (
            ("0x05ac (Apple Inc.)", "05ac"),
            ("0x05AC", "05ac"),
            ("0X05AC", "05ac"),
            ("0x1234", "1234"),
            ("", ""),
            ("apple_vendor_id", "apple_vendor_id"),
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    identifier({"vendor_id": value}, "vendor_id"), expected
                )

    def test_identifier_does_not_truncate_a_longer_value(self) -> None:
        """
        Return longer or embedded identifiers as reported, without
        collapsing distinct values onto one four digit identity.

        :return: None.
        :rtype: None.
        """

        for value in ("0x05ac5", "0x12345", "0x12346", "10x05ac", "0x05acg"):
            with self.subTest(value=value):
                self.assertEqual(
                    identifier({"vendor_id": value}, "vendor_id"), value
                )


if __name__ == "__main__":
    unittest.main()
