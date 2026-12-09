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
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path

from core.platform.helper_stress import StressReport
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

    def test_capacity_refusals_must_match_probes(self) -> None:
        """
        Fail on missing, extra or unrelated server-side refusals.

        :return: None.
        :rtype: None
        """

        report = StressReport(
            1, completed=1, attempted=1, latencies={"capacity": [1.0]}
        )
        capacity = helper_soak.CAPACITY

        self.assertTrue(helper_soak.passed(report, Counter({capacity: 1})))
        for denials in (
            Counter(),
            Counter({capacity: 2}),
            Counter({capacity: 1, "peer_code": 1}),
        ):
            with self.subTest(denials=denials):
                self.assertFalse(helper_soak.passed(report, denials))

    @unittest.skipUnless(BINARY.is_file(), "Helper test server not built")
    def test_simulation_passes_and_cleans_up(self) -> None:
        """
        Fill every socket, see the extra client refused and clean up.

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
                    "14",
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
        self.assertIn("Server capacity refusals: 1", output.getvalue())
        self.assertEqual(set(Path.home().glob(".swiftguard-soak-*")), before)


if __name__ == "__main__":
    unittest.main()
