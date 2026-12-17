#!/usr/bin/env python3

"""
scripts/test_dependency_requirements.py: Verify dependency markers.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import ast
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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
        workflow = (
            PROJECT_ROOT.parents[1] / ".github/workflows/release.yml"
        ).read_text()
        self.assertIn('python-version: "3.15.2"', workflow)

    def test_release_gpg_reuse_requires_current_version(self) -> None:
        """
        Reject outdated GnuPG before reusing the runner installation.

        :return: None.
        :rtype: None
        """

        script = (
            PROJECT_ROOT.parents[1]
            / ".github/scripts/install-release-tools.sh"
        )
        for version, expected in (
            ("2.5.20", 1),
            ("2.5.21", 0),
            ("2.5.22", 1),
            ("2.5.23", 1),
            ("2.5.24", 0),
            ("2.5.25", 0),
        ):
            with self.subTest(version=version):
                result = subprocess.run(
                    [
                        "bash",
                        "-c",
                        (
                            'source "$1"; fixture_version="$2"; '
                            'gpg() { printf "gpg (GnuPG) %s\\n" '
                            '"$fixture_version"; }; '
                            "check_gpg"
                        ),
                        "test",
                        str(script),
                        version,
                    ],
                    env=os.environ
                    | {
                        "PATH": os.pathsep.join(
                            (
                                str(Path(sys.executable).parent),
                                os.environ["PATH"],
                            )
                        )
                    },
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(result.returncode, expected, result.stderr)

    def test_release_gpg_missing_bottles_never_installs(self) -> None:
        """
        Reject installation when a dependency lacks prebuilt packages.

        :return: None.
        :rtype: None
        """

        script = (
            PROJECT_ROOT.parents[1]
            / ".github/scripts/install-release-tools.sh"
        )
        result = subprocess.run(
            [
                "bash",
                "-c",
                (
                    'source "$1"; '
                    "check_gpg() { return 1; }; "
                    'sw_vers() { printf "15.8\\n"; }; '
                    "brew() { "
                    'case "$1" in '
                    'deps) printf "libgcrypt\\n";; '
                    "info) printf '%s' "
                    '\'{"formulae":[{"name":"libgcrypt","bottle":{}}]}\';; '
                    '*) echo "Unexpected Homebrew installation" >&2; '
                    "return 99;; esac; }; install_gpg x86_64"
                ),
                "test",
                str(script),
            ],
            env=os.environ
            | {"PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Refusing source compilation", result.stderr)
        self.assertNotIn("Unexpected Homebrew installation", result.stderr)

    def test_release_tools_checksum_failure_never_executes(self) -> None:
        """
        Reject modified downloads before extracting or running tools.

        :return: None.
        :rtype: None
        """

        script = (
            PROJECT_ROOT.parents[1]
            / ".github/scripts/install-release-tools.sh"
        )
        for tool in ("syft", "trivy"):
            for machine in ("arm64", "x86_64"):
                with (
                    self.subTest(tool=tool, machine=machine),
                    tempfile.TemporaryDirectory() as directory,
                ):
                    result = subprocess.run(
                        [
                            "bash",
                            "-c",
                            (
                                'source "$1"; '
                                'curl() { printf "modified archive" '
                                '> "${@: -1}"; }; '
                                'tar() { echo "Unexpected extraction" >&2; '
                                'return 99; }; "install_$2" "$3"'
                            ),
                            "test",
                            str(script),
                            tool,
                            machine,
                        ],
                        env=os.environ | {"RUNNER_TEMP": directory},
                        capture_output=True,
                        text=True,
                        timeout=10,
                        check=False,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("FAILED", result.stdout)
                    self.assertNotIn("Unexpected extraction", result.stderr)

    def test_release_trivy_is_installed_for_both_architectures(self) -> None:
        """
        Keep SBOM tooling independent of ARM-only source analysis.

        :return: None.
        :rtype: None
        """

        repository = PROJECT_ROOT.parents[1]
        workflow = (repository / ".github/workflows/release.yml").read_text()
        self.assertIn(
            'run: bash .github/scripts/install-release-tools.sh "$ARCH"',
            workflow,
        )
        self.assertNotIn("brew install trivy", workflow)
        script = (
            repository / ".github/scripts/install-release-tools.sh"
        ).read_text()
        self.assertIn('    install_trivy "$1"\nfi\n', script)

    def test_release_gpg_is_offline_and_fingerprint_pinned(self) -> None:
        """
        Constrain both signing jobs to the configured release identity.

        :return: None.
        :rtype: None
        """

        workflow = (
            PROJECT_ROOT.parents[1] / ".github/workflows/release.yml"
        ).read_text()
        for setting in (
            "disable-dirmngr",
            "no-auto-key-retrieve",
            "no-auto-key-import",
            "auto-key-locate clear",
            "disable-scdaemon",
        ):
            self.assertEqual(workflow.count(setting), 2, setting)
        self.assertEqual(
            workflow.count(
                'if ($10!="F452A2521A91043CA02D4C065BE3C31EF9DFCEA7")'
            ),
            2,
        )
