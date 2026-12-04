#!/usr/bin/env python3

"""
scripts/test_readme_badges.py: Verify release badge updates.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.readme_badges import update_readme
from scripts.release_metadata import ReleaseMetadata


class ReadmeBadgeTests(unittest.TestCase):
    """
    Verify only marked fields change and invalid input fails safely.
    """

    def test_failed_publication_preserves_readme_and_cleans_temporary(
        self,
    ) -> None:
        """
        Retain original bytes and mode if atomic replacement fails.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            readme = root / "README.md"
            original = (
                "<!-- build:version -->old<!-- /build:version -->\n"
                "<!-- build:app-size -->old<!-- /build:app-size -->\n"
            )
            readme.write_text(original)
            readme.chmod(0o640)
            bundle = root / "swiftGuard.app"
            bundle.mkdir()
            (bundle / "file").write_bytes(b"fixture")
            before = set(root.iterdir())
            metadata = ReleaseMetadata("1.2.3", "2026.1", "2026-01-01")
            with (
                patch.object(Path, "replace", side_effect=OSError("fixture")),
                self.assertRaisesRegex(OSError, "fixture"),
            ):
                update_readme(readme, bundle, metadata, "arm64")
            self.assertEqual(readme.read_text(), original)
            self.assertEqual(readme.stat().st_mode & 0o777, 0o640)
            self.assertEqual(set(root.iterdir()), before)
            update_readme(readme, bundle, metadata, "arm64")
            self.assertEqual(readme.stat().st_mode & 0o777, 0o640)

    def test_build_metadata_and_size_replace_only_marked_badges(self) -> None:
        """
        Record ARM size and preserve it during Intel builds.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            readme = root / "README.md"
            readme.write_text(
                "before\n<!-- build:version -->old<!-- /build:version -->\n"
                "<!-- build:app-size -->old<!-- /build:app-size -->\nafter\n"
            )
            bundle = root / "swiftGuard.app"
            bundle.mkdir()
            (bundle / "file").write_bytes(b"x" * (2 * 1024 * 1024))
            metadata = ReleaseMetadata("1.2.3", "2026.1", "2026-01-01")
            update_readme(readme, bundle, metadata, "arm64")
            result = readme.read_text()
            self.assertIn("Version-1.2.3-brightgreen", result)
            self.assertIn("2%20MiB-yellow", result)
            self.assertIn('href="#installation"', result)
            self.assertTrue(result.startswith("before\n"))
            self.assertTrue(result.endswith("\nafter\n"))
            update_readme(readme, bundle, metadata, "arm64")
            self.assertEqual(readme.read_text(), result)
            (bundle / "file").write_bytes(b"x" * (3 * 1024 * 1024))
            newer = ReleaseMetadata("1.2.4", "2026.1", "2026-01-01")
            update_readme(readme, bundle, newer, "x86_64")
            self.assertIn("Version-1.2.4-brightgreen", readme.read_text())
            self.assertIn("2%20MiB-yellow", readme.read_text())
            update_readme(readme, bundle, newer, "arm64")
            self.assertIn("3%20MiB-yellow", readme.read_text())

    def test_missing_markers_or_invalid_bundle_leave_readme_unchanged(
        self,
    ) -> None:
        """
        Reject incomplete templates before modifying the original.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            readme = root / "README.md"
            readme.write_text(
                "<!-- build:version -->old<!-- /build:version -->"
            )
            bundle = root / "swiftGuard.app"
            bundle.mkdir()
            (bundle / "file").write_text("data")
            metadata = ReleaseMetadata("1.0.0", "2026.1", "2026-01-01")
            original = readme.read_text()
            for path, architecture in (
                (bundle, "arm64"),
                (bundle, "unknown"),
                (root / "missing.app", "arm64"),
            ):
                with self.assertRaises(ValueError):
                    update_readme(readme, path, metadata, architecture)
                self.assertEqual(readme.read_text(), original)
