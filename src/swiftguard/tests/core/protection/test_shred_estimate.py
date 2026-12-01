#!/usr/bin/env python3

"""
protection/test_shred_estimate.py: Verify bounded metadata estimates.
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
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.protection.shred_estimate import MAX_ENTRIES, scan


class ShredEstimateTests(unittest.TestCase):
    """
    Scan private fixtures without reading file contents.
    """

    def test_sizes_and_overwrite_readback_work(self) -> None:
        """
        Include all passes and one final readback.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            file = root / "small"
            file.write_bytes(b"fixture")
            large = root / "large"
            with large.open("wb") as stream:
                stream.truncate(100 * 1024 * 1024)
            estimate = scan((str(root),))[str(root)]
            self.assertIsNotNone(estimate)
            assert estimate is not None
            self.assertEqual(estimate.size, 7 + 100 * 1024 * 1024)
            self.assertEqual(estimate.work, 7 * 4 + 100 * 1024 * 1024 * 2)
            self.assertEqual(estimate.files, 2)

    def test_incomplete_unsafe_and_overlapping_targets_are_unknown(
        self,
    ) -> None:
        """
        Reject unsupported targets.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            child = root / "file"
            child.write_bytes(b"safe")
            link = root / "link"
            link.symlink_to(child)
            for selection in (
                (str(link),),
                (str(root / "missing"),),
                (str(root), str(child)),
                (str(root),),
            ):
                with self.subTest(selection=selection):
                    self.assertTrue(
                        all(
                            value is None for value in scan(selection).values()
                        )
                    )

    def test_entry_budget_is_bounded(self) -> None:
        """
        Mark selections exceeding the node limit incomplete.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for index in range(MAX_ENTRIES):
                (root / str(index)).touch()
            self.assertIsNone(scan((str(root),))[str(root)])

    def test_scan_time_limit_is_not_a_zero_size_result(self) -> None:
        """
        Report an expired scan as unavailable.

        :return: None.
        :rtype: None
        """

        with (
            tempfile.TemporaryDirectory() as directory,
            patch(
                "core.protection.shred_estimate.monotonic",
                side_effect=[0, 4],
            ),
        ):
            self.assertIsNone(scan((directory,))[directory])

    def test_original_path_is_preserved_and_duplicate_roots_rejected(
        self,
    ) -> None:
        """
        Preserve keys and reject normalized duplicates.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            path = directory + "/"
            self.assertIsNotNone(scan((path,))[path])
            self.assertEqual(
                scan((directory, path)), {directory: None, path: None}
            )

    def test_too_many_roots_are_unavailable(self) -> None:
        """
        Reject a request exceeding the helper's path limit.

        :return: None.
        :rtype: None
        """

        paths = tuple(f"/fixture/{index}" for index in range(33))
        self.assertEqual(scan(paths), dict.fromkeys(paths))
