#!/usr/bin/env python3

"""
presentation/test_themes.py: Appearance and palette resolution.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import unittest

from presentation.styling.themes import (
    THEMES,
    normalize_appearance,
    resolve_theme,
)


class AppearanceTests(unittest.TestCase):
    """
    Keep adaptive families distinct from explicitly chosen palettes.
    """

    def test_adaptive_palettes_match_both_system_schemes(self) -> None:
        """
        Resolve all adaptive modes without querying the host.

        :return: None.
        :rtype: None
        """

        for mode, light, dark in (
            ("system", "default_light", "default_dark"),
            ("classic", "classic_light", "classic_dark"),
            ("high_contrast", "high_contrast", "high_contrast_dark"),
        ):
            with self.subTest(mode=mode):
                self.assertEqual(resolve_theme(mode, dark=False), light)
                self.assertEqual(resolve_theme(mode, dark=True), dark)

    def test_fixed_palettes_and_stored_classic_modes(self) -> None:
        """
        Preserve explicit choices and the existing Classic migration.

        :return: None.
        :rtype: None
        """

        for mode in THEMES:
            with self.subTest(mode=mode):
                if mode != "high_contrast":
                    self.assertEqual(resolve_theme(mode, dark=False), mode)
                    self.assertEqual(resolve_theme(mode, dark=True), mode)
                self.assertEqual(
                    normalize_appearance(mode),
                    "classic"
                    if mode in ("classic_light", "classic_dark")
                    else mode,
                )
