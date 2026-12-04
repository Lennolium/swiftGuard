#!/usr/bin/env python3

"""
scripts/test_release_metadata.py: Isolate shared release numbering.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.40"
__date__ = "2026-12-04"
__status__ = "Development"

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from scripts.release_metadata import (
    prepare_metadata,
    read_metadata,
    verify_metadata_headers,
)


class ReleaseMetadataTests(unittest.TestCase):
    """
    Keep ARM and Intel releases on one persisted build identity.
    """

    def test_repository_headers_match_existing_release_metadata(self) -> None:
        """
        Keep new modules compatible with existing-metadata builds.

        :return: None.
        :rtype: None
        """

        root = Path(__file__).resolve().parents[2]
        verify_metadata_headers(root, read_metadata(root))

    def setUp(self) -> None:
        """
        Create first-party headers and excluded dependency fixtures.

        :return: None.
        :rtype: None
        """

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "src/swiftguard"
        self.root.mkdir(parents=True)
        (self.root / "release-metadata.json").write_text(
            json.dumps(
                {"version": "1.0.0", "build": "2026.9", "date": "2026-01-01"}
            )
        )
        self.source = self.root / "core/config.py"
        self.source.parent.mkdir()
        self.header = (
            '__version__ = "1.0.0"\n'
            '__build__ = "2026.9"\n'
            '__date__ = "2026-01-01"\n'
        )
        self.source.write_text(self.header)
        for name in (
            "build/source/main.py",
            "release/main.py",
            "dist/main.py",
            ".venv/example.py",
            "resources/resources_rc.py",
        ):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.header)

    def test_arm_then_intel_increments_exactly_once(self) -> None:
        """
        Propagate explicit versions and reuse ARM metadata for Intel.

        :return: None.
        :rtype: None
        """

        arm = prepare_metadata(self.root, "1.2.3", "arm64", date(2026, 11, 17))
        self.assertEqual(arm.build, "2026.10")
        self.assertEqual(arm.version, "1.2.3")
        self.assertEqual(arm.date, "2026-11-17")
        intel = prepare_metadata(self.root, None, "x86_64", date(2026, 11, 18))
        self.assertEqual(arm, intel)
        self.assertEqual(read_metadata(self.root), arm)
        self.assertEqual(
            self.source.read_text(),
            '__version__ = "1.2.3"\n'
            '__build__ = "2026.10"\n'
            '__date__ = "2026-11-17"\n',
        )
        next_arm = prepare_metadata(
            self.root, None, "arm64", date(2026, 11, 18)
        )
        self.assertEqual(next_arm.build, "2026.11")
        self.assertEqual(next_arm.version, "1.2.3")

    def test_helper_headers_share_the_release_identity(self) -> None:
        """
        Synchronize helper scripts and tests, excluding Cargo outputs.

        :return: None.
        :rtype: None
        """

        helper = self.root.parent / "swiftguardhelper"
        sources = [
            helper / "client.py",
            helper / "scripts/install_production.py",
            helper / "tests/client_test.py",
        ]
        excluded = helper / "target/generated.py"
        for path in [*sources, excluded]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.header)
        metadata = prepare_metadata(
            self.root, None, "arm64", date(2026, 12, 4)
        )
        for path in sources:
            self.assertEqual(path.read_text(), self.source.read_text())
        self.assertEqual(excluded.read_text(), self.header)
        verify_metadata_headers(self.root, metadata)
        sources[0].write_text(self.header)
        with self.assertRaisesRegex(
            ValueError, "Inconsistent release metadata"
        ):
            verify_metadata_headers(self.root, metadata)

    def test_invalid_helper_headers_prevent_app_updates(self) -> None:
        """
        Validate helper sources before writing any app metadata.

        :return: None.
        :rtype: None
        """

        helper = self.root.parent / "swiftguardhelper"
        helper.mkdir()
        source = helper / "client.py"
        source.write_text("def incomplete(\n")
        previous = read_metadata(self.root)
        with self.assertRaises(SyntaxError):
            prepare_metadata(self.root, None, "arm64", date(2026, 12, 4))
        self.assertEqual(read_metadata(self.root), previous)
        self.assertEqual(self.source.read_text(), self.header)
        source.unlink()
        source.symlink_to(self.source)
        with self.assertRaisesRegex(ValueError, "Symlink"):
            prepare_metadata(self.root, None, "arm64", date(2026, 12, 4))
        self.assertEqual(read_metadata(self.root), previous)
        self.assertEqual(self.source.read_text(), self.header)

    def test_year_rollover_and_intel_do_not_allocate_twice(self) -> None:
        """
        Reset annual numbering on ARM only, including Intel-only runs.

        :return: None.
        :rtype: None
        """

        intel = prepare_metadata(self.root, None, "x86_64", date(2027, 1, 1))
        self.assertEqual(intel.build, "2026.9")
        arm = prepare_metadata(self.root, None, "arm64", date(2027, 1, 1))
        self.assertEqual(arm.build, "2027.1")
        self.assertEqual(
            prepare_metadata(self.root, None, "x86_64", date(2027, 1, 2)),
            arm,
        )

    def test_only_first_party_metadata_assignments_change(self) -> None:
        """
        Preserve generated code, dependencies and embedded examples.

        :return: None.
        :rtype: None
        """

        example = self.root / "main.py"
        example.write_text("EXAMPLE = '''\n" + self.header + "'''\n")
        before = example.read_text()
        prepare_metadata(self.root, None, "arm64", date(2026, 11, 17))
        self.assertEqual(example.read_text(), before)
        for name in (
            "build/source/main.py",
            "release/main.py",
            "dist/main.py",
            ".venv/example.py",
            "resources/resources_rc.py",
        ):
            self.assertEqual((self.root / name).read_text(), self.header)

    def test_invalid_inputs_leave_metadata_and_headers_unchanged(self) -> None:
        """
        Reject malformed versions, Intel version changes and rollback.

        :return: None.
        :rtype: None
        """

        before = read_metadata(self.root)
        for version, architecture, today in (
            ("1.2", "arm64", date(2026, 1, 1)),
            ("01.2.3", "arm64", date(2026, 1, 1)),
            ("1.2.3-beta", "arm64", date(2026, 1, 1)),
            ("1.2.3", "x86_64", date(2026, 1, 1)),
            (None, "arm64", date(2025, 1, 1)),
            (None, "unknown", date(2026, 1, 1)),
        ):
            with self.subTest(version=version, architecture=architecture):
                with self.assertRaises(ValueError):
                    prepare_metadata(self.root, version, architecture, today)
                self.assertEqual(read_metadata(self.root), before)
                self.assertEqual(self.source.read_text(), self.header)

    def test_explicit_build_synchronizes_both_architectures(self) -> None:
        """
        Preserve explicit build identities across both architectures.

        :return: None.
        :rtype: None
        """

        for architecture in ("arm64", "x86_64"):
            with self.subTest(architecture=architecture):
                metadata = prepare_metadata(
                    self.root,
                    None,
                    architecture,
                    date(2026, 12, 1),
                    build="2026.39",
                )
                self.assertEqual(metadata.build, "2026.39")
                self.assertEqual(metadata.date, "2026-12-01")
                verify_metadata_headers(self.root, metadata)
                self.assertEqual(
                    prepare_metadata(
                        self.root,
                        None,
                        architecture,
                        date(2026, 12, 2),
                        build="2026.39",
                    ),
                    metadata,
                )

    def test_invalid_explicit_build_leaves_sources_unchanged(self) -> None:
        """
        Reject malformed build identities and numeric rollback.

        :return: None.
        :rtype: None
        """

        before = read_metadata(self.root)
        for build in ("39", "2026.0", "2026.039", "2026.8", "2025.99"):
            with self.subTest(build=build), self.assertRaises(ValueError):
                prepare_metadata(
                    self.root, None, "arm64", date(2026, 12, 1), build=build
                )
            self.assertEqual(read_metadata(self.root), before)
            self.assertEqual(self.source.read_text(), self.header)

    def test_committed_headers_must_match_metadata(self) -> None:
        """
        Reject mismatched source identities without modifying the tree.

        :return: None.
        :rtype: None
        """

        metadata = read_metadata(self.root)
        verify_metadata_headers(self.root, metadata)
        self.source.write_text(self.header.replace("2026.9", "2026.8"))
        with self.assertRaisesRegex(
            ValueError, "Inconsistent release metadata"
        ):
            verify_metadata_headers(self.root, metadata)
        self.assertIn("2026.8", self.source.read_text())
        self.source.write_text(self.header.replace('"2026.9"', "None"))
        with self.assertRaisesRegex(
            ValueError, "Inconsistent release metadata"
        ):
            verify_metadata_headers(self.root, metadata)

    def test_header_validation_precedes_all_writes(self) -> None:
        """
        Leave earlier headers intact when a later source cannot parse.

        :return: None.
        :rtype: None
        """

        broken = self.root / "tests/invalid.py"
        broken.parent.mkdir()
        broken.write_text("def incomplete(\n")
        previous = (self.root / "release-metadata.json").read_bytes()
        with self.assertRaises(SyntaxError):
            prepare_metadata(self.root, None, "arm64", date(2026, 12, 1))
        self.assertEqual(self.source.read_text(), self.header)
        self.assertEqual(
            (self.root / "release-metadata.json").read_bytes(), previous
        )

    def test_symlink_header_rejection_preserves_all_sources(self) -> None:
        """
        Reject source links before changing headers or central metadata.

        :return: None.
        :rtype: None
        """

        linked = self.root / "core/linked.py"
        linked.symlink_to(self.source)
        previous = (self.root / "release-metadata.json").read_bytes()
        with self.assertRaisesRegex(ValueError, "Symlink"):
            prepare_metadata(self.root, None, "arm64", date(2026, 12, 1))
        self.assertEqual(self.source.read_text(), self.header)
        self.assertEqual(
            (self.root / "release-metadata.json").read_bytes(), previous
        )
