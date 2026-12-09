#!/usr/bin/env python3

"""
scripts/test_helper_soak.py: Run the soak script against a test server.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import io
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from scripts import helper_soak

BINARY = helper_soak.HELPER / "target/debug/swiftguardhelper"


class HelperSoakTests(unittest.TestCase):
    """
    Exercise the simulation mode end to end when the helper is built.
    """

    def test_rejects_unbounded_options(self) -> None:
        """
        Refuse round counts and intervals outside the engine limits.

        :return: None.
        :rtype: None
        """

        for values in (["--rounds", "0"], ["--min-interval", "2"]):
            with self.assertRaises(SystemExit):
                helper_soak.arguments(values)

    @unittest.skipUnless(BINARY.is_file(), "Helper test server not built")
    def test_simulation_passes_and_cleans_up(self) -> None:
        """
        Pass without server denials and remove the canary directory.

        :return: None.
        :rtype: None
        """

        self.assertNotEqual(os.geteuid(), 0, "Never run helper tests as root")
        before = set(Path.home().glob(".swiftguard-soak-*"))
        output = io.StringIO()
        with redirect_stdout(output):
            status = helper_soak.main(
                [
                    "--rounds",
                    "6",
                    "--min-interval",
                    "0",
                    "--max-interval",
                    "0",
                    "--seed",
                    "3",
                ]
            )

        self.assertEqual(status, 0, output.getvalue())
        self.assertIn("PASS", output.getvalue())
        self.assertEqual(set(Path.home().glob(".swiftguard-soak-*")), before)


if __name__ == "__main__":
    unittest.main()
