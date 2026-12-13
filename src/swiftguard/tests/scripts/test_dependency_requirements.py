#!/usr/bin/env python3

"""
scripts/test_dependency_requirements.py: Verify dependency markers.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.41"
__date__ = "2026-12-13"
__status__ = "Development"

import ast
import unittest

from pip._vendor.packaging.requirements import Requirement

from tests import PROJECT_ROOT


class DependencyRequirementsTests(unittest.TestCase):
    """
    Verify the architecture-specific cryptography constraints.
    """

    def test_explicit_cryptography_imports_remain_narrow(self) -> None:
        """
        Require CVE reassessment before adding another cryptography API.

        This checks explicit imports, not dynamic or transitive usage.

        :return: None.
        :rtype: None
        """

        sources = [PROJECT_ROOT / name for name in ("main.py", "ui.py")]
        for directory in ("core", "presentation", "development", "scripts"):
            sources.extend((PROJECT_ROOT / directory).rglob("*.py"))
        allowed = {
            "cryptography.fernet",
            "cryptography.hazmat.primitives.hashes",
            "cryptography.hazmat.primitives.kdf.hkdf",
        }
        imported: set[str] = set()
        for source in sources:
            tree = ast.parse(source.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    modules = (
                        [f"{module}.{alias.name}" for alias in node.names]
                        if module == "cryptography.hazmat.primitives"
                        else [module]
                    )
                else:
                    continue
                for module in modules:
                    if module.split(".")[0] == "cryptography":
                        with self.subTest(source=source, line=node.lineno):
                            self.assertIn(
                                module,
                                allowed,
                                "Reassess Intel dependency CVEs before "
                                "introducing another cryptography API",
                            )
                        imported.add(module)
        self.assertEqual(imported, allowed)

    def test_cryptography_markers_and_versions(self) -> None:
        """
        Select exactly one appropriate requirement per target platform.

        :return: None.
        :rtype: None
        """

        lines = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")
        requirements = [
            Requirement(line)
            for line in lines.splitlines()
            if line.startswith("cryptography")
        ]
        for system, machine, valid, invalid in (
            ("darwin", "arm64", "50.0.2", "48.0.1"),
            ("darwin", "x86_64", "48.0.1", "50.0.2"),
            ("linux", "x86_64", "50.0.2", "48.0.1"),
        ):
            with self.subTest(system=system, machine=machine):
                environment = {
                    "sys_platform": system,
                    "platform_machine": machine,
                }
                selected = [
                    requirement
                    for requirement in requirements
                    if requirement.marker
                    and requirement.marker.evaluate(environment)
                ]
                self.assertEqual(len(selected), 1)
                self.assertIn(valid, selected[0].specifier)
                self.assertNotIn(invalid, selected[0].specifier)

    def test_shared_test_requirements_and_coverage_bounds(self) -> None:
        """
        Share test tooling while retaining the stricter build coverage.

        :return: None.
        :rtype: None
        """

        def requirements(filename: str) -> list[str]:
            """
            Read one requirement file.

            :param filename: File relative to the application root.
            :type filename: str
            :return: Requirement lines.
            :rtype: list[str]
            """

            return (PROJECT_ROOT / filename).read_text().splitlines()

        common = requirements("requirements-test.txt")
        dev = requirements("requirements-dev.txt")
        build = requirements("requirements-build.txt")
        for lines in (dev, build):
            self.assertIn("-r requirements.txt", lines)
            self.assertIn("-r requirements-test.txt", lines)
        common_specs = {r.name: r for r in map(Requirement, common)}
        self.assertEqual(
            set(common_specs),
            {"ruff", "coverage", "hypothesis", "pathspec", "packaging"},
        )
        build_coverage = Requirement(
            next(line for line in build if line.startswith("coverage"))
        )
        self.assertIn("7.13", common_specs["coverage"].specifier)
        self.assertNotIn("7.13", build_coverage.specifier)
        self.assertIn("7.17", common_specs["coverage"].specifier)
        self.assertIn("7.17", build_coverage.specifier)
        self.assertNotIn("8.0", build_coverage.specifier)
        self.assertTrue(any(line.startswith("mypy") for line in dev))
        self.assertFalse(any(line.startswith("mypy") for line in build))

    def test_release_runtime_versions_match_source_inventory(self) -> None:
        """
        Pin native packages to the versions covered by source archives.

        :return: None.
        :rtype: None
        """

        lines = (
            (PROJECT_ROOT / "requirements-build.txt").read_text().splitlines()
        )
        self.assertIn("PySide6==6.12.1", lines)
        self.assertIn("apsw-sqlite3mc==3.54.1.0", lines)
