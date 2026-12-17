#!/usr/bin/env python3

"""
scripts/test_build_production.py: Isolate production artifact assembly.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import argparse
import configparser
import hashlib
import io
import json
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QImage

from core.platform import production_runtime
from scripts import build_production as build
from scripts.build_branding import ICON_SIZES, SOURCE, build_icons, render_png
from scripts.release_metadata import ReleaseMetadata


class ProductionBuildTests(unittest.TestCase):
    """
    Verify immutable build pinning without compilers or services.
    """

    def setUp(self) -> None:
        """
        Keep all default build tests independent of the real Keychain.

        :return: None.
        :rtype: None
        """

        signer = patch.object(build, "signing_identity", return_value="c" * 40)
        signer.start()
        self.addCleanup(signer.stop)

    def test_build_modules_import_in_either_order(self) -> None:
        """
        Build modules load in either order in a fresh process.

        :return: None.
        :rtype: None
        """

        modules = ("scripts.build_production", "scripts.release_audit")
        for first, second in (modules, modules[::-1]):
            with self.subTest(first=first):
                subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-c",
                        f"import {first}; import {second}",
                    ],
                    cwd=build.ROOT,
                    check=True,
                    capture_output=True,
                    text=True,
                )

    def test_analysis_summaries_and_redacted_locations(self) -> None:
        """
        Show outcomes and locations without exposing matched secrets.

        :return: None.
        :rtype: None
        """

        output = io.StringIO()
        with patch.object(sys, "stdout", output):
            build.analysis_summary("arm64", "Pysa", [])
        self.assertIn("PASS: Pysa - 0 findings", output.getvalue())
        output = io.StringIO()
        with (
            patch.object(sys, "stdout", output),
            patch.object(
                build,
                "run",
                return_value=json.dumps(
                    [
                        {
                            "File": "/snapshot/src/example.py",
                            "StartLine": 7,
                            "RuleID": "fixture-secret",
                            "Secret": "never-print-this",
                            "Match": "never-print-this",
                        }
                    ]
                ),
            ),
        ):
            build.report_secrets(
                "arm64", ["gitleaks", "dir"], Path("/snapshot")
            )
        self.assertIn("WARN: Gitleaks dir - 1 findings", output.getvalue())
        self.assertIn("src/example.py:7 [fixture-secret]", output.getvalue())
        self.assertNotIn("never-print-this", output.getvalue())
        for report in ("{}", "null", '{"results": [], "errors": [{}]}'):
            with self.assertRaises((ValueError, KeyError)):
                build.json_findings(report, "results")

    def test_analysis_environment_creation_and_incomplete_state(self) -> None:
        """
        Create missing analysis tools without replacing existing files.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            environment = root / ".venv-analysis"
            analysis_bin = environment / "bin"

            def execute(
                command: list[str],
                cwd: Path,
                *,
                stream: bool = False,
            ) -> str:
                """
                Simulate environment creation and package installation.

                :param command: Requested command.
                :type command: list[str]
                :param cwd: Requested working directory.
                :type cwd: pathlib.Path
                :param stream: Whether to stream output.
                :type stream: bool
                :return: Empty output.
                :rtype: str
                """

                if command[3] == "venv":
                    analysis_bin.mkdir(parents=True)
                else:
                    for name in ("pyre", "pyrefly", "semgrep"):
                        (analysis_bin / name).touch()
                return ""

            with (
                patch.object(build, "ROOT", root),
                patch.object(build, "run", side_effect=execute) as run,
            ):
                self.assertEqual(
                    build.prepare_analysis_environment("arm64"), analysis_bin
                )
                self.assertEqual(run.call_count, 2)
                self.assertIn(
                    str(root / "requirements-analysis.txt"),
                    run.call_args.args[0],
                )
                build.prepare_analysis_environment("arm64")
                self.assertEqual(run.call_count, 2)
                (analysis_bin / "semgrep").unlink()
                with self.assertRaisesRegex(
                    RuntimeError, "Incomplete analysis"
                ):
                    build.prepare_analysis_environment("arm64")
                self.assertEqual(run.call_count, 2)

    def test_analysis_installation_failure_stops(self) -> None:
        """
        Propagate setup failures without starting the scanners.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            error = subprocess.CalledProcessError(1, "pip")
            with (
                patch.object(build, "ROOT", root),
                patch.object(build, "run", side_effect=["", error]) as run,
                self.assertRaises(subprocess.CalledProcessError),
            ):
                build.prepare_analysis_environment("arm64")
            self.assertEqual(run.call_count, 2)

    def test_release_analysis_rejects_ruff_security_findings(self) -> None:
        """
        Stop CI and release assembly on the first security finding.

        :return: None.
        :rtype: None
        """

        finding = {
            "filename": "scripts/fixture.py",
            "location": {"row": 1},
            "code": "S310",
        }
        counts: dict[str, int] = {}
        with (
            patch.object(build.shutil, "which", return_value="/tool"),
            patch.object(
                build,
                "prepare_analysis_environment",
                return_value=Path("/bin"),
            ),
            patch.object(
                build, "run", return_value=json.dumps([finding])
            ) as run,
            self.assertRaisesRegex(RuntimeError, "Ruff security found 1"),
        ):
            build.run_release_analysis("arm64", Path("/helper"), counts)
        run.assert_called_once()
        self.assertEqual(counts, {"Ruff security": 1})

    def test_release_analysis_commands_and_failures(self) -> None:
        """
        Run each analysis once and propagate operational failures.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "src/swiftguard"
            analysis_bin = root / ".venv-analysis/bin"
            analysis_bin.mkdir(parents=True)
            for name in ("pyre", "pyrefly", "semgrep"):
                (analysis_bin / name).touch()
            helper = root / "helper"
            helper.mkdir()
            calls: list[list[str]] = []
            requirements_paths: list[Path] = []

            def execute(
                command: list[str],
                cwd: Path,
                *,
                stream: bool = False,
                overrides: dict[str, str] | None = None,
                quiet: bool = False,
            ) -> str:
                """
                Record analysis commands and provide fixture packages.

                :param command: Proposed analysis command.
                :type command: list[str]
                :param cwd: Requested working directory.
                :type cwd: pathlib.Path
                :param stream: Whether to stream output.
                :type stream: bool
                :param overrides: Child-only analysis environment.
                :type overrides: dict[str, str] or None
                :param quiet: Hide successful command output.
                :type quiet: bool
                :return: Fixture package list or empty output.
                :rtype: str
                """

                calls.append(command)
                if command[0] == "trivy" and len(requirements_paths) == 0:
                    requirements = Path(command[-1]) / "requirements.txt"
                    self.assertEqual(
                        requirements.read_text(), "fixture==1.0\n"
                    )
                    requirements_paths.append(requirements)
                if "pip" in command:
                    return "fixture==1.0\n"
                if command[0] == "pmd":
                    return "lines,tokens,occurrences\n"
                if command[0] == "trivy":
                    return '{"Results": [{"Target": "fixture"}]}'
                if command[0] == str(analysis_bin / "semgrep"):
                    return '{"results": [], "errors": []}'
                return "[]"

            with (
                patch.object(build, "ROOT", root),
                patch.object(build.shutil, "which", return_value="/tool"),
                patch.object(build, "run", side_effect=execute),
            ):
                counts: dict[str, int] = {}
                build.run_release_analysis("arm64", helper, counts)
            self.assertEqual(
                counts,
                {
                    "Ruff security": 0,
                    "Semgrep": 0,
                    "Gitleaks dir": 0,
                    "Pysa (scoped models)": 0,
                    "PMD CPD python": 0,
                    "PMD CPD rust": 0,
                    "Trivy Python environment": 0,
                    "Trivy Cargo.lock": 0,
                },
            )
            self.assertEqual(len(calls), 9)
            self.assertIn("--exit-zero", calls[0])
            self.assertIn("--no-fix", calls[0])
            self.assertEqual(calls[1][0], str(analysis_bin / "semgrep"))
            self.assertEqual(
                calls[1][calls[1].index("--config") + 1],
                str(root / "scripts/analysis/semgrep.yml"),
            )
            self.assertIn("--metrics=off", calls[1])
            self.assertIn("--semgrepignore-v2", calls[1])
            self.assertEqual(
                calls[1][calls[1].index("--project-root") + 1],
                str(root.parent.parent),
            )
            self.assertIn("--strict", calls[1])
            self.assertIn("--no-error", calls[1])
            self.assertIn("--redact", calls[2])
            self.assertEqual(
                calls[2][calls[2].index("--config") + 1],
                str(root / "scripts/analysis/gitleaks.toml"),
            )
            self.assertEqual(calls[3][0], str(analysis_bin / "pyre"))
            self.assertEqual(
                calls[3][calls[3].index("--dot-pyre-directory") + 1],
                str(root.parent.parent / "build" / "analysis" / "pyre"),
            )
            self.assertTrue(
                all("--no-fail-on-violation" in c for c in calls[4:6])
            )
            self.assertEqual([c[0] for c in calls[7:]], ["trivy", "trivy"])
            self.assertTrue(all("--disable-telemetry" in c for c in calls[7:]))
            self.assertFalse(requirements_paths[0].exists())
            (root.parent.parent / ".git").mkdir()
            calls.clear()
            with (
                patch.object(build, "ROOT", root),
                patch.object(build.shutil, "which", return_value="/tool"),
                patch.object(build, "run", side_effect=execute),
            ):
                build.run_release_analysis("arm64", helper)
            history = [
                command
                for command in calls
                if command[:2] == ["gitleaks", "git"]
            ]
            self.assertEqual(len(history), 1)
            self.assertIn("--log-opts=--all", history[0])
            self.assertIn("--redact", history[0])
            with (
                patch.object(build, "ROOT", root),
                patch.object(build.shutil, "which", return_value="/tool"),
                patch.object(
                    build,
                    "run",
                    side_effect=subprocess.CalledProcessError(2, "tool"),
                ),
                self.assertRaises(subprocess.CalledProcessError),
            ):
                build.run_release_analysis("arm64", helper)
            with (
                patch.object(build.shutil, "which", return_value=None),
                self.assertRaisesRegex(RuntimeError, "Missing analysis tool"),
            ):
                build.run_release_analysis("arm64", helper)

            counts = {}
            with patch.object(
                build,
                "run",
                side_effect=[
                    "lines,tokens,occurrences\n12,100,2,a.py,b.py\n",
                    "lines,tokens,occurrences\n",
                ],
            ):
                build.run_duplication_analysis(
                    "arm64", ["core"], helper, counts
                )
            self.assertEqual(counts, {"PMD CPD python": 1, "PMD CPD rust": 0})
            with (
                patch.object(build, "run", return_value="invalid"),
                self.assertRaisesRegex(ValueError, "Invalid PMD CPD report"),
            ):
                build.run_duplication_analysis("arm64", ["core"], helper)

            vulnerability = {
                "Target": "fixture",
                "Vulnerabilities": [
                    {
                        "PkgName": "example",
                        "InstalledVersion": "1.0",
                        "VulnerabilityID": "CVE-2000-0000",
                        "Severity": "HIGH",
                    }
                ],
            }
            counts = {}
            with patch.object(
                build,
                "run",
                side_effect=[
                    "example==1.0\n",
                    json.dumps({"Results": [vulnerability]}),
                    '{"Results": []}',
                ],
            ):
                build.run_dependency_analysis("arm64", helper, counts)
            self.assertEqual(
                counts,
                {"Trivy Python environment": 1, "Trivy Cargo.lock": 0},
            )
            with (
                patch.object(build, "run", side_effect=["", "invalid"]),
                self.assertRaises(ValueError),
            ):
                build.run_dependency_analysis("arm64", helper)

    def test_incompatible_dependencies_stop_before_formatting(self) -> None:
        """
        Reject stale build dependencies before any source formatting.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "src/swiftguard"
            root.mkdir(parents=True)
            helper = root.parent / "swiftguardhelper"
            helper.mkdir()
            (helper / "Cargo.lock").touch()
            with (
                patch.object(build, "ROOT", root),
                patch.object(build.sys, "platform", "darwin"),
                patch.object(build.os, "geteuid", return_value=501),
                patch.object(build.platform, "machine", return_value="arm64"),
                patch.object(
                    build, "check_signing_prerequisites", return_value="key"
                ),
                patch.object(
                    build,
                    "check_build_requirements",
                    side_effect=subprocess.CalledProcessError(1, "pip"),
                ),
                patch.object(build, "run") as run,
                patch.object(sys, "argv", ["build", "--arm"]),
                self.assertRaisesRegex(RuntimeError, "incompatible"),
            ):
                build.main()
            run.assert_not_called()

    def test_analysis_failure_aborts_before_tests_and_build(self) -> None:
        """
        Stop before tests and release assembly on a tool failure.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "src/swiftguard"
            root.mkdir(parents=True)
            helper = root.parent / "swiftguardhelper"
            helper.mkdir()
            (helper / "Cargo.lock").touch()
            with (
                patch.object(build, "ROOT", root),
                patch.object(build.sys, "platform", "darwin"),
                patch.object(build.os, "geteuid", return_value=501),
                patch.object(build.platform, "machine", return_value="arm64"),
                patch.object(
                    build, "check_signing_prerequisites", return_value="key"
                ),
                patch.object(build, "check_build_requirements"),
                patch.object(
                    build,
                    "run_release_analysis",
                    side_effect=subprocess.CalledProcessError(2, "tool"),
                ),
                patch.object(build, "run_release_tests") as tests,
                patch.object(build, "prepare_metadata") as metadata,
                patch.object(sys, "argv", ["build", "--arm", "--no-format"]),
                self.assertRaises(subprocess.CalledProcessError),
            ):
                build.main()
            tests.assert_not_called()
            metadata.assert_not_called()

    def test_release_coverage_uses_repository_paths(self) -> None:
        """
        Share the relocated data file across every coverage command.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            root = repository / "src/swiftguard"
            root.mkdir(parents=True)
            helper = repository / "src/swiftguardhelper"
            helper.mkdir()
            with (
                patch.object(build, "ROOT", root),
                patch.object(build, "run") as run,
            ):
                build.run_release_tests("arm64", helper, None)
            calls = run.call_args_list
            self.assertEqual(len(calls), 7)
            coverage = repository / "build/coverage/python"
            for call in calls[1:5]:
                self.assertEqual(
                    call.kwargs["overrides"]["COVERAGE_FILE"],
                    str(coverage / ".coverage"),
                )
            self.assertIn(str(coverage / "coverage.json"), calls[3].args[0])
            self.assertIn(str(coverage / "html"), calls[4].args[0])
            self.assertEqual(
                calls[5].args,
                (
                    [
                        "cargo",
                        "build",
                        "--locked",
                        "--release",
                        "--no-default-features",
                    ],
                    helper,
                ),
            )
            soak = calls[6].args[0]
            self.assertEqual(soak[1:4], ["-B", "-m", "scripts.helper_soak"])
            self.assertEqual(
                soak[soak.index("--helper") + 1],
                str(helper / "target/release/swiftguardhelper"),
            )
            self.assertEqual(calls[6].args[1], root)

    def test_release_soak_targets_the_intel_helper(self) -> None:
        """
        Soak the cross-compiled helper that the signed build reuses.

        :return: None.
        :rtype: None
        """

        helper = Path("/fixture/swiftguardhelper")
        with patch.object(build, "run") as run:
            build.release_tests.run_helper_soak(
                "x86_64",
                helper,
                "x86_64-apple-darwin",
                root=Path("/fixture/swiftguard"),
                run=run,
            )

        cargo, soak = (call.args[0] for call in run.call_args_list)
        self.assertEqual(cargo[-2:], ["--target", "x86_64-apple-darwin"])
        self.assertEqual(
            soak[soak.index("--helper") + 1],
            str(
                helper / "target/x86_64-apple-darwin/release/swiftguardhelper"
            ),
        )

    def test_release_coverage_intel_target_and_failure(self) -> None:
        """
        Forward Intel settings and stop on helper test failure.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "src/swiftguard"
            root.mkdir(parents=True)
            rustup = root.parent.parent / "build/intel-rust/cargo/bin/rustup"
            rustup.parent.mkdir(parents=True)
            rustup.touch()
            helper = root.parent / "swiftguardhelper"
            with (
                patch.object(build, "ROOT", root),
                patch.object(
                    build, "intel_rust_environment", return_value={"RUST": "1"}
                ),
                patch.object(
                    build, "run", side_effect=RuntimeError("failed")
                ) as run,
                self.assertRaisesRegex(RuntimeError, "failed"),
            ):
                build.run_release_tests(
                    "x86_64", helper, "x86_64-apple-darwin"
                )
            run.assert_called_once()
            self.assertEqual(
                run.call_args.args[0][-2:], ["--target", "x86_64-apple-darwin"]
            )
            self.assertEqual(run.call_args.kwargs["overrides"]["RUST"], "1")
            self.assertTrue(
                run.call_args.kwargs["overrides"]["PATH"].startswith(
                    str(rustup.parent)
                )
            )

    def test_helper_build_signs_and_verifies_before_hashing(self) -> None:
        """
        Preserve artifact signing and strict verification order.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            helper_root = root / "helper"
            target = "x86_64-apple-darwin"
            source = helper_root / "target" / target / "release"
            source.mkdir(parents=True)
            (source / "swiftguardhelper").write_bytes(b"fixture")
            output = root / "output"
            output.mkdir()
            calls = Mock()
            with (
                patch.object(build, "run") as run,
                patch.object(build, "sign") as sign,
                patch.object(build, "code_hash", return_value="hash") as code,
            ):
                calls.attach_mock(run, "run")
                calls.attach_mock(sign, "sign")
                calls.attach_mock(code, "code")
                artifact, digest = build.build_signed_helper(
                    "x86_64", helper_root, output, target
                )
            self.assertEqual(artifact.read_bytes(), b"fixture")
            self.assertEqual(digest, "hash")
            self.assertEqual(
                calls.mock_calls,
                [
                    unittest.mock.call.run(
                        [
                            "cargo",
                            "build",
                            "--locked",
                            "--release",
                            "--no-default-features",
                            "--target",
                            target,
                        ],
                        helper_root,
                    ),
                    unittest.mock.call.sign(artifact),
                    unittest.mock.call.run(
                        [
                            "/usr/bin/codesign",
                            "--verify",
                            "--strict",
                            str(artifact),
                        ],
                        output,
                    ),
                    unittest.mock.call.code(artifact),
                ],
            )

    def test_failed_tests_abort_before_metadata_or_compilation(self) -> None:
        """
        Reject failed tests before publishing release artifacts.

        :return: None.
        :rtype: None
        """

        for failing_suite in ("cargo", "unittest", "report", "json", "html"):
            with (
                self.subTest(failing_suite=failing_suite),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory) / "src/swiftguard"
                root.mkdir(parents=True)
                helper = root.parent / "swiftguardhelper"
                helper.mkdir()
                (helper / "Cargo.lock").touch()
                self.commands: list[list[str]] = []
                self.failing_suite = failing_suite

                def execute(
                    command: list[str],
                    cwd: Path,
                    *,
                    overrides: dict[str, str] | None = None,
                    stream: bool = False,
                ) -> str:
                    """
                    Fail the selected suite without executing it.

                    :param command: Proposed child command.
                    :type command: list[str]
                    :param cwd: Proposed child working directory.
                    :type cwd: pathlib.Path
                    :param overrides: Proposed child environment.
                    :type overrides: dict[str, str] or None
                    :param stream: Display child output live.
                    :type stream: bool
                    :return: Inert output for preceding commands.
                    :rtype: str
                    """

                    self.commands.append(command)
                    if (
                        (
                            command[:2] == ["/bin/sh", "scripts/coverage.sh"]
                            and self.failing_suite == "cargo"
                        )
                        or (
                            "scripts.run_tests" in command
                            and self.failing_suite == "unittest"
                        )
                        or (
                            command[:4]
                            == [sys.executable, "-B", "-m", "coverage"]
                            and self.failing_suite
                            in ("report", "json", "html")
                            and command[4] == self.failing_suite
                        )
                    ):
                        raise subprocess.CalledProcessError(1, command)
                    return ""

                with (
                    patch.object(build, "ROOT", root),
                    patch.object(build.sys, "platform", "darwin"),
                    patch.object(build.os, "geteuid", return_value=501),
                    patch.object(
                        build.platform, "machine", return_value="arm64"
                    ),
                    patch.object(
                        build.shutil, "which", return_value="/fixture/gpg"
                    ),
                    patch.object(build, "run", side_effect=execute),
                    patch.object(build, "run_release_analysis"),
                    patch.object(build, "prepare_metadata") as metadata,
                    patch.object(build, "deployment_spec") as deploy,
                    patch.object(sys, "argv", ["build", "--arm"]),
                    self.assertRaises(subprocess.CalledProcessError),
                ):
                    build.main()
                metadata.assert_not_called()
                deploy.assert_not_called()
                self.assertFalse((root.parent.parent / "dist").exists())
                self.assertNotIn(
                    ["cargo", "build"], [c[:2] for c in self.commands]
                )

    def test_failed_formatting_aborts_before_tests_or_build(self) -> None:
        """
        Stop before tests and metadata when formatting fails.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "src/swiftguard"
            root.mkdir(parents=True)
            helper = root.parent / "swiftguardhelper"
            helper.mkdir()
            (helper / "Cargo.lock").touch()
            with (
                patch.object(build, "ROOT", root),
                patch.object(build.sys, "platform", "darwin"),
                patch.object(build.os, "geteuid", return_value=501),
                patch.object(build.platform, "machine", return_value="arm64"),
                patch.object(
                    build, "check_signing_prerequisites", return_value="key"
                ),
                patch.object(build, "check_build_requirements"),
                patch.object(
                    build,
                    "run",
                    side_effect=subprocess.CalledProcessError(1, "ruff"),
                ) as run,
                patch.object(build, "run_release_tests") as tests,
                patch.object(build, "prepare_metadata") as metadata,
                patch.object(sys, "argv", ["build", "--arm"]),
                self.assertRaises(subprocess.CalledProcessError),
            ):
                build.main()
            self.assertEqual(run.call_count, 1)
            tests.assert_not_called()
            metadata.assert_not_called()

    def test_invalid_build_flags_stop_before_build_prerequisites(self) -> None:
        """
        Reject invalid numbering flags before any build side effects.

        :return: None.
        :rtype: None
        """

        for flags in (
            ["--build", "39"],
            ["--build", "2026.0"],
            ["--build", "2026.39", "--use-existing-metadata"],
        ):
            with (
                self.subTest(flags=flags),
                patch.object(sys, "argv", ["build", *flags]),
                patch.object(build, "check_signing_prerequisites") as signing,
                patch.object(sys, "stderr", io.StringIO()),
                self.assertRaises(SystemExit) as result,
            ):
                build.main()
            self.assertEqual(result.exception.code, 2)
            signing.assert_not_called()

    def test_architecture_selection_and_shared_metadata(self) -> None:
        """
        Default to both, keep explicit builds single and increment once.

        :return: None.
        :rtype: None
        """

        for flags, expected in (
            ([], ["arm64", "x86_64"]),
            (["--arm"], ["arm64"]),
            (["--intel"], ["x86_64"]),
            (["--skip-tests"], ["arm64", "x86_64"]),
            (["--arm", "--skip-tests"], ["arm64"]),
            (["--intel", "--skip-tests"], ["x86_64"]),
            (["--no-format"], ["arm64", "x86_64"]),
            (["--intel", "--skip-tests", "--no-format"], ["x86_64"]),
            (["--skip-analysis"], ["arm64", "x86_64"]),
            (["--intel", "--skip-analysis"], ["x86_64"]),
            (
                ["--use-existing-metadata", "--verbose"],
                ["arm64", "x86_64"],
            ),
            (["--intel", "--use-existing-metadata"], ["x86_64"]),
            (["--build", "2026.39"], ["arm64", "x86_64"]),
            (["--arm", "--build", "2026.39"], ["arm64"]),
            (["--intel", "--build", "2026.39"], ["x86_64"]),
        ):
            self.expected_checks = (
                [] if "--skip-tests" in flags else [expected[0]] * 2
            )
            with (
                self.subTest(flags=flags),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory) / "src/swiftguard"
                root.mkdir(parents=True)
                (root / "release-metadata.json").write_text(
                    json.dumps(
                        {
                            "version": "1.2.3",
                            "build": "2026.1",
                            "date": "2026-01-01",
                        }
                    )
                )
                helper = root.parent / "swiftguardhelper"
                helper.mkdir()
                (helper / "Cargo.lock").touch()
                for relative in (
                    "target/release/swiftguardhelper",
                    "target/x86_64-apple-darwin/release/swiftguardhelper",
                ):
                    binary = helper / relative
                    binary.parent.mkdir(parents=True, exist_ok=True)
                    binary.write_bytes(b"inert helper")
                self.build_machine = "arm64"
                self.built_releases: list[tuple[str, ReleaseMetadata]] = []
                self.checks: list[tuple[str, list[str]]] = []
                self.formats: list[list[str]] = []
                self.fixture_root = root
                self.fixture_helper = helper
                self.use_existing = "--use-existing-metadata" in flags
                self.explicit_build = "--build" in flags
                self.verbose = "--verbose" in flags

                def execute(
                    command: list[str],
                    cwd: Path,
                    *,
                    overrides: dict[str, str] | None = None,
                    stream: bool = False,
                    passthrough: bool = False,
                ) -> str:
                    """
                    Emulate tools and Rosetta without execution.

                    :param command: Requested build command.
                    :type command: list[str]
                    :param cwd: Requested working directory.
                    :type cwd: pathlib.Path
                    :param overrides: Child-only test environment.
                    :type overrides: dict[str, str] or None
                    :param stream: Whether to display child output live.
                    :type stream: bool
                    :param passthrough: Show nested build progress.
                    :type passthrough: bool
                    :return: Inert verification payload if requested.
                    :rtype: str
                    """

                    if command[:5] == [
                        sys.executable,
                        "-B",
                        "-m",
                        "ruff",
                        "format",
                    ]:
                        self.assertEqual(cwd, self.fixture_root)
                        self.assertTrue(stream)
                        self.formats.append(command[5:])
                    elif command[:2] == ["/bin/sh", "scripts/coverage.sh"]:
                        self.assertEqual(cwd, self.fixture_helper)
                        self.assertEqual(
                            command,
                            ["/bin/sh", "scripts/coverage.sh", "--release"]
                            + (
                                ["--target", "x86_64-apple-darwin"]
                                if self.build_machine == "x86_64"
                                else []
                            ),
                        )
                        self.assertTrue(stream)
                        self.checks.append((self.build_machine, command))
                    elif "scripts.run_tests" in command:
                        self.assertEqual(cwd, self.fixture_root)
                        self.assertEqual(
                            command,
                            [
                                sys.executable,
                                "-B",
                                "-m",
                                "coverage",
                                "run",
                                "-m",
                                "scripts.run_tests",
                                "discover",
                                "-s",
                                "tests",
                                "-t",
                                ".",
                                "-v",
                                "-b",
                            ],
                        )
                        self.assertEqual(
                            overrides,
                            {
                                "COVERAGE_FILE": str(
                                    self.fixture_root.parent.parent
                                    / "build/coverage/python/.coverage"
                                ),
                                "QT_QPA_PLATFORM": "offscreen",
                                "SWIFTGUARD_LIVE_HELPER": "0",
                            },
                        )
                        self.checks.append((self.build_machine, command))
                    elif command[:2] == ["cargo", "build"]:
                        self.assertEqual(
                            [arch for arch, _ in self.checks],
                            self.expected_checks,
                        )
                    if "scripts.build_production" in command:
                        self.assertTrue(stream)
                        self.assertTrue(passthrough)
                        self.assertIn("--intel", command)
                        self.assertEqual(
                            "--use-existing-metadata" in command,
                            self.use_existing,
                        )
                        self.assertEqual("--verbose" in command, self.verbose)
                        if self.explicit_build:
                            self.assertEqual(
                                command[command.index("--build") + 1],
                                "2026.39",
                            )
                        self.assertIn(
                            "--skip-analysis"
                            if self.skip_analysis
                            else "--skip-source-analysis",
                            command,
                        )
                        index = command.index("scripts.build_production")
                        previous = self.build_machine
                        self.build_machine = "x86_64"
                        with patch.object(
                            sys, "argv", ["build", *command[index + 1 :]]
                        ):
                            build.main()
                        self.build_machine = previous
                    elif "--keep-deployment-files" in command:
                        self.assertTrue(stream)
                        self.assertIsNotNone(overrides)
                        flags = (overrides or {})["LDFLAGS"].split()
                        self.assertEqual(
                            flags[1::2],
                            ["-sectcreate", "__TEXT", "__info_plist"]
                            + flags[-1:],
                        )
                        self.embedded = plistlib.loads(
                            Path(flags[-1]).read_bytes()
                        )
                        spec = Path(command[command.index("-c") + 1])
                        config = configparser.ConfigParser(interpolation=None)
                        config.read(spec)
                        bundle = (
                            Path(config["app"]["exec_directory"])
                            / "swiftGuard.app"
                        )
                        (bundle / "Contents/MacOS").mkdir(parents=True)
                        (bundle / "Contents/MacOS/swiftGuard").touch()
                    elif command[-1] == "--verify-build":
                        return json.dumps(
                            {
                                "production": True,
                                "helper_cdhash": "a" * 40,
                            }
                        )
                    return ""

                def spec(
                    stage: Path,
                    output: Path,
                    metadata: ReleaseMetadata,
                ) -> Path:
                    """
                    Record metadata without rendering or compiling.

                    :param stage: Isolated source path.
                    :type stage: pathlib.Path
                    :param output: Release destination.
                    :type output: pathlib.Path
                    :param metadata: Allocated release identity.
                    :type metadata: ReleaseMetadata
                    :return: Minimal fake deployment specification.
                    :rtype: pathlib.Path
                    """

                    stage.mkdir()
                    path = stage / "deploy.spec"
                    path.write_text(f"[app]\nexec_directory={output}\n")
                    self.built_releases.append((self.build_machine, metadata))
                    return path

                def bundle_info(
                    bundle: Path,
                    metadata: ReleaseMetadata,
                ) -> None:
                    """
                    Supply the executable name for inert validation.

                    :param bundle: Fake compiler output.
                    :type bundle: pathlib.Path
                    :param metadata: Recorded release identity.
                    :type metadata: ReleaseMetadata
                    :return: None.
                    :rtype: None
                    """

                    checks["prepare_third_party"].assert_called_with(
                        bundle,
                        bundle.parent / "third-party-sources",
                        build.ROOT.parent / "swiftguardhelper",
                    )
                    (bundle / "Contents/Info.plist").write_bytes(
                        plistlib.dumps(
                            {
                                "CFBundleExecutable": "swiftGuard",
                                "CFBundleVersion": metadata.build,
                            }
                        )
                    )

                output = io.StringIO()
                self.skip_analysis = "--skip-analysis" in flags
                with (
                    patch.object(sys, "stdout", output),
                    patch.object(build, "ROOT", root),
                    patch.object(build.sys, "platform", "darwin"),
                    patch.object(build.os, "geteuid", return_value=501),
                    patch.object(
                        build.platform,
                        "machine",
                        side_effect=lambda: self.build_machine,
                    ),
                    patch.object(
                        build.shutil, "which", return_value="/fixture/gpg"
                    ),
                    patch.object(
                        build, "prepare_intel_environment"
                    ) as prepare,
                    patch.object(build, "run", side_effect=execute),
                    patch.multiple(
                        build,
                        run_release_analysis=unittest.mock.DEFAULT,
                        stage_sources=unittest.mock.DEFAULT,
                        prepare_third_party=unittest.mock.DEFAULT,
                        release_checksums=unittest.mock.DEFAULT,
                        trivy_scan=unittest.mock.DEFAULT,
                        embedded_info=unittest.mock.Mock(
                            side_effect=lambda _: self.embedded
                        ),
                    ) as checks,
                    patch.object(build, "deployment_spec", side_effect=spec),
                    patch.object(build, "build_maintenance"),
                    patch.object(
                        build, "prepare_bundle", side_effect=bundle_info
                    ),
                    patch.object(build, "sign"),
                    patch.object(build, "code_hash", return_value="a" * 40),
                    patch.multiple(
                        "scripts.release_audit",
                        inspect_release=unittest.mock.DEFAULT,
                        write_sboms=unittest.mock.DEFAULT,
                    ) as audits,
                    patch("scripts.readme_badges.update_readme") as badges,
                    patch(
                        "scripts.build_pkg.build_package",
                        side_effect=lambda output, _: output / "fixture.pkg",
                    ),
                    patch.object(sys, "argv", ["build", *flags]),
                ):
                    self.assertEqual(build.main(), 0)
                    self.assertEqual(
                        build.run_release_analysis.call_count,
                        int("--skip-analysis" not in flags),
                    )
                    self.assertEqual(
                        prepare.call_count, int("--arm" not in flags)
                    )
                    self.assertEqual(badges.call_count, 2 * len(expected))
                    self.assertEqual(
                        audits["inspect_release"].call_count, len(expected)
                    )
                    self.assertEqual(
                        checks["prepare_third_party"].call_count, len(expected)
                    )
                    self.assertEqual(
                        audits["write_sboms"].call_count,
                        0 if "--skip-analysis" in flags else len(expected),
                    )
                    self.assertEqual(
                        badges.call_args_list[0].args[0].name, "README.md"
                    )
                    self.assertEqual(
                        badges.call_args_list[1].args[0].name, "README.de.md"
                    )
                sbom = str(audits["write_sboms"].return_value)
                self.assertEqual(
                    checks["trivy_scan"].call_args_list,
                    [
                        unittest.mock.call(
                            machine, "Trivy app SBOM", ["sbom", sbom]
                        )
                        for machine in expected
                        if "--skip-analysis" not in flags
                    ],
                )
                milestones = output.getvalue()
                for architecture in expected:
                    self.assertTrue(
                        any(
                            path.name.endswith(f"-{architecture}")
                            for path in (root.parent.parent / "dist").iterdir()
                        )
                    )
                self.assertEqual(
                    self.formats,
                    []
                    if "--no-format" in flags
                    else [
                        [
                            "core",
                            "presentation",
                            "development",
                            "scripts",
                            "tests",
                            "main.py",
                            "ui.py",
                            "resources/__init__.py",
                        ]
                    ],
                )
                for architecture in expected:
                    self.assertIn(
                        f"[{architecture}] Compiling swiftGuard.app",
                        milestones,
                    )
                    self.assertIn(
                        f"[{architecture}] Release artifacts verified",
                        milestones,
                    )
                if self.expected_checks:
                    self.assertIn("Running Rust helper tests", milestones)
                    self.assertIn(
                        "PASS: Rust helper tests and coverage completed",
                        milestones,
                    )
                    self.assertIn(
                        "Running Python tests with branch coverage", milestones
                    )
                    self.assertIn("Python coverage summary", milestones)
                self.assertEqual(
                    [arch for arch, _ in self.built_releases], expected
                )
                self.assertEqual(
                    [arch for arch, _ in self.checks],
                    self.expected_checks,
                )
                self.assertEqual(
                    len({meta.build for _, meta in self.built_releases}), 1
                )
                year = build.datetime.now(build.UTC).year
                self.assertEqual(
                    self.built_releases[0][1].build,
                    "2026.39"
                    if "--build" in flags
                    else "2026.1"
                    if "--intel" in flags or "--use-existing-metadata" in flags
                    else "2026.2"
                    if year == 2026
                    else f"{year}.1",
                )

    def test_local_rust_uses_project_state_and_compiler(self) -> None:
        """
        Keep Cargo and its rustc subprocess on the isolated toolchain.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            root = repository / "src/swiftguard"
            root.mkdir(parents=True)
            rustup = repository / "build/intel-rust/cargo/bin/rustup"
            rustup.parent.mkdir(parents=True)
            rustup.touch()
            with (
                patch.object(build, "ROOT", root),
                patch.object(build.platform, "machine", return_value="x86_64"),
                patch.object(build.subprocess, "run") as run,
            ):
                run.return_value = Mock(stdout="")
                build.run(["cargo", "build"], root)
                self.assertEqual(
                    run.call_args.args[0],
                    [str(rustup), "run", "stable", "cargo", "build"],
                )
                environment = run.call_args.kwargs["env"]
                self.assertEqual(
                    environment["RUSTC"], str(rustup.with_name("rustc"))
                )
                self.assertEqual(
                    environment["RUSTUP_HOME"],
                    str(repository / "build/intel-rust/rustup"),
                )

    def test_local_rust_rejects_bad_bootstrap_checksum(self) -> None:
        """
        Never execute a downloaded bootstrap with mismatching bytes.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "src/swiftguard"
            root.mkdir(parents=True)

            def execute(
                command: list[str],
                cwd: Path,
            ) -> str:
                """
                Supply deliberately mismatched fixture downloads.

                :param command: Download command to emulate.
                :type command: list[str]
                :param cwd: Requested command directory.
                :type cwd: pathlib.Path
                :return: Empty download output.
                :rtype: str
                """

                del cwd
                destination = Path(command[command.index("--output") + 1])
                destination.write_bytes(
                    b"0" * 64 if destination.suffix == ".sha256" else b"bad"
                )
                return ""

            with (
                patch.object(build, "ROOT", root),
                patch.object(build, "run", side_effect=execute) as run,
                self.assertRaisesRegex(RuntimeError, "checksum mismatch"),
            ):
                build.prepare_local_intel_rust()
            self.assertEqual(run.call_count, 2)

    def test_intel_setup_creates_venv_and_installs_missing_dependencies(
        self,
    ) -> None:
        """
        Prepare isolated Intel dependencies without installing Rosetta.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            python = root / "intel/bin/python"
            libraries = root / "rust"
            libraries.mkdir()
            (libraries / "libstd-fixture.rlib").touch()
            commands: list[list[str]] = []
            checks = 0

            def execute(
                command: list[str],
                cwd: Path,
            ) -> str:
                """
                Emulate tools and venv creation without real installs.

                :param command: Requested build command.
                :type command: list[str]
                :param cwd: Requested working directory.
                :type cwd: pathlib.Path
                :return: Fixture tool output.
                :rtype: str
                """

                nonlocal checks
                del cwd
                commands.append(command)
                if "venv" in command:
                    python.parent.mkdir(parents=True)
                    python.touch()
                    (python.parent.parent / "pyvenv.cfg").touch()
                if command[-1].startswith("import json,platform"):
                    return '["x86_64", [3, 15]]'
                if command[-1] == "import platform; print(platform.machine())":
                    return "x86_64"
                if "--dry-run" in command:
                    checks += 1
                    if checks == 1:
                        raise subprocess.CalledProcessError(1, command)
                if command[0] == "rustc":
                    return str(libraries)
                return ""

            with patch("scripts.build_production.run", side_effect=execute):
                build.prepare_intel_environment(python)
            self.assertTrue(python.is_file())
            self.assertTrue(any("pip" in cmd for cmd in commands))
            self.assertEqual(checks, 2)
            self.assertTrue(any("venv" in cmd for cmd in commands))
            self.assertEqual(
                commands[0],
                ["/usr/bin/arch", "-x86_64", "/usr/bin/true"],
            )
            self.assertFalse(any("softwareupdate" in cmd for cmd in commands))

    def test_intel_subprocess_commands_preserve_option_order(self) -> None:
        """
        Keep standalone and follow-up Intel CLI vectors exact.

        :return: None.
        :rtype: None
        """

        args = argparse.Namespace(
            intel_python=Path("/fixture/intel/bin/python"),
            skip_analysis=True,
            version="1.2.3",
            build="2026.39",
            skip_tests=True,
            verbose=True,
            use_existing_metadata=False,
        )
        base = [
            "/usr/bin/arch",
            "-x86_64",
            "/fixture/intel/bin/python",
            "-B",
            "-m",
            "scripts.build_production",
            "--intel",
        ]
        self.assertEqual(
            build._intel_subprocess_command(
                args, "normalized-key", after_arm_build=False
            ),
            base
            + [
                "--no-format",
                "--skip-analysis",
                "--gpg-key",
                "normalized-key",
                "--version",
                "1.2.3",
                "--build",
                "2026.39",
                "--skip-tests",
                "--verbose",
            ],
        )
        self.assertEqual(
            build._intel_subprocess_command(
                args, "normalized-key", after_arm_build=True
            ),
            base
            + [
                "--skip-tests",
                "--no-format",
                "--skip-analysis",
                "--gpg-key",
                "normalized-key",
                "--verbose",
                "--build",
                "2026.39",
            ],
        )
        args.skip_analysis = False
        args.version = None
        args.build = None
        args.skip_tests = False
        args.verbose = False
        args.use_existing_metadata = True
        self.assertEqual(
            build._intel_subprocess_command(
                args, "normalized-key", after_arm_build=False
            ),
            base
            + [
                "--no-format",
                "--skip-source-analysis",
                "--gpg-key",
                "normalized-key",
                "--use-existing-metadata",
            ],
        )

    def test_intel_setup_does_not_install_rosetta_or_replace_partial_venv(
        self,
    ) -> None:
        """
        Reject missing Rosetta and incomplete environments explicitly.

        :return: None.
        :rtype: None
        """

        with patch("scripts.build_production.run") as run:
            run.side_effect = subprocess.CalledProcessError(1, ["arch"])
            with self.assertRaisesRegex(RuntimeError, "Rosetta"):
                build.prepare_intel_environment(Path("/fixture/bin/python"))
            self.assertEqual(run.call_count, 1)
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("scripts.build_production.run", return_value=""),
            self.assertRaisesRegex(RuntimeError, "Incomplete"),
        ):
            build.prepare_intel_environment(Path(directory) / "bin/python")

    def test_release_checksums_exclude_local_audit_reports(self) -> None:
        """
        Keep local audits out of installer checksums and signing.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifacts = [
                root / "swiftGuard-arm64.pkg",
                root / "sbom-app-arm64.cdx.json",
                root / "sbom-inputs-arm64.cdx.json",
                root / "app-inspection.json",
            ]
            for artifact in artifacts:
                artifact.write_bytes(b"fixture")
            with patch.object(build, "run") as run:
                build.release_checksums(artifacts[0], build.DEFAULT_GPG_KEY)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(
                (root / "SHA256SUMS").read_text(),
                hashlib.sha256(artifacts[0].read_bytes()).hexdigest()
                + f"  {artifacts[0].name}\n",
            )
            self.assertFalse((root / "AUDIT-SHA256SUMS").exists())

    def test_release_checksums_and_signature_are_checked(self) -> None:
        """
        Hash final bytes and require signing and verification success.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / "swiftGuard-arm64-fixture.pkg"
            package.write_bytes(b"final package bytes")
            with patch("scripts.build_production.run") as run:
                build.release_checksums(package, build.DEFAULT_GPG_KEY)
                self.assertEqual(
                    (package.parent / "SHA256SUMS").read_text(),
                    hashlib.sha256(package.read_bytes()).hexdigest()
                    + f"  {package.name}\n",
                )
                sign_args = run.call_args_list[0].args[0]
                self.assertIn("--detach-sign", sign_args)
                self.assertIn("--armor", sign_args)
                self.assertIn(build.DEFAULT_GPG_KEY, sign_args)
                self.assertEqual(
                    run.call_args_list[1].args[0],
                    [
                        "gpg",
                        "--verify",
                        str(package.parent / "SHA256SUMS.asc"),
                        str(package.parent / "SHA256SUMS"),
                    ],
                )
                run.reset_mock()
                run.side_effect = subprocess.CalledProcessError(2, ["gpg"])
                with self.assertRaisesRegex(RuntimeError, "GPG signing"):
                    build.release_checksums(package, build.DEFAULT_GPG_KEY)
                self.assertEqual(run.call_count, 1)
            with self.assertRaises(ValueError):
                build.release_checksums(package, "short-key-id")

    def test_release_checksums_include_separate_sources(self) -> None:
        """
        Authenticate source bytes alongside the installer.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "swiftGuard-arm64.pkg"
            package.write_bytes(b"installer")
            sources = root / "third-party-sources"
            sources.mkdir()
            archive = sources / "fixture.tar.gz"
            archive.write_bytes(b"original source archive")
            with patch.object(build, "run"):
                build.release_checksums(package, build.DEFAULT_GPG_KEY)
            self.assertEqual(
                (root / "SHA256SUMS").read_text().splitlines(),
                [
                    (
                        f"{hashlib.sha256(package.read_bytes()).hexdigest()}"
                        "  swiftGuard-arm64.pkg"
                    ),
                    (
                        f"{hashlib.sha256(archive.read_bytes()).hexdigest()}"
                        "  third-party-sources/fixture.tar.gz"
                    ),
                ],
            )
            archive.unlink()
            archive.symlink_to(package)
            with (
                patch.object(build, "run") as run,
                self.assertRaisesRegex(RuntimeError, "Non-regular"),
            ):
                build.release_checksums(package, build.DEFAULT_GPG_KEY)
            run.assert_not_called()

    def test_intel_python_tools_keep_the_requested_architecture(self) -> None:
        """
        Preserve x86_64 execution when spawning a universal interpreter.

        :return: None.
        :rtype: None
        """

        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(build, "ROOT", Path(directory)),
            patch(
                "scripts.build_production.platform.machine",
                return_value="x86_64",
            ),
            patch("scripts.build_production.subprocess.run") as run,
        ):
            run.return_value = Mock(stdout="")
            build.run([build.sys.executable, "-V"], Path("/tmp"))
            self.assertEqual(
                run.call_args.args[0][:2], ["/usr/bin/arch", "-x86_64"]
            )
            build.run(["/fixture/pyside6-deploy", "--help"], Path("/tmp"))
            self.assertEqual(
                run.call_args.args[0][:2], ["/usr/bin/arch", "-x86_64"]
            )
            build.run(["cargo", "build"], Path("/tmp"))
            self.assertEqual(run.call_args.args[0], ["cargo", "build"])

    def test_stage_allowlist_and_compiled_pin(self) -> None:
        """
        Exclude user files and embed the exact helper hash in code.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "src" / "project"
            for name in (
                "core/platform",
                "presentation",
                "development",
                "resources",
                "scripts",
            ):
                (root / name).mkdir(parents=True)
            for name in (
                "main.py",
                "ui.py",
                ".env",
                "settings.secret",
                "resources/resources_rc.py",
            ):
                (root / name).write_text("fixture", encoding="utf-8")
            for name in ("ACKNOWLEDGEMENTS.md", "LICENSE"):
                (root.parent.parent / name).write_text(
                    "fixture", encoding="utf-8"
                )
            stage = Path(directory) / "stage"
            build.stage_sources(root, stage, "a" * 40)
            self.assertFalse((stage / ".env").exists())
            self.assertFalse((stage / "settings.secret").exists())
            self.assertFalse((stage / "resources/resources_rc.py").exists())
            self.assertTrue((stage / "swiftGuard.py").is_file())
            generated = stage / "core/platform/_production_identity.py"
            text = generated.read_text()
            self.assertIn("PRODUCTION = True", text)
            self.assertIn(repr("a" * 40), text)
            self.assertIn(build.HELPER_PATH, text)
            with self.assertRaises(ValueError):
                build.stage_sources(root, stage, "../invalid")
            (root / "resources/escape").symlink_to(root / ".env")
            with self.assertRaises(ValueError):
                build.stage_sources(root, Path(directory) / "bad", "a" * 40)

    def test_spec_requires_standalone_isolation(self) -> None:
        """
        Prevent onefile, runtime installers and Python path injection.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            spec = build.deployment_spec(
                stage,
                stage / "output",
                ReleaseMetadata("1.2.3", "2026.42", "2026-11-17"),
            )
            config = configparser.ConfigParser(interpolation=None)
            config.read(spec)
            self.assertEqual(config["python"]["packages"], "Nuitka==4.4.2")
            self.assertIn(
                config["python"]["packages"],
                (build.ROOT / "requirements-build.txt")
                .read_text()
                .splitlines(),
            )
            icon = Path(config["app"]["icon"])
            self.assertEqual(icon.name, "swiftGuard.icns")
            self.assertTrue(icon.read_bytes().startswith(b"icns"))
            self.assertEqual(config["nuitka"]["mode"], "standalone")
            arguments = config["nuitka"]["extra_args"]
            self.assertIn("--macos-app-version=1.2.3", arguments)
            self.assertIn("--macos-app-macos-min-version=14.0", arguments)
            for flag in (
                "--python-flag=isolated",
                "--python-flag=no_site",
                "--python-flag=safe_path",
                "--noinclude-dlls=libssl.dylib",
                "--noinclude-dlls=libcrypto.dylib",
                (
                    "--noinclude-dlls=PySide6/qt-plugins/"
                    "imageformats/libqpdf.dylib"
                ),
                "--noinclude-dlls=QtPdf",
                "--include-module=core.platform._production_identity",
            ):
                self.assertIn(flag, arguments)
            self.assertNotIn("disable-library-validation", arguments)
            self.assertNotIn("onefile", arguments)

    def test_executable_info_matches_release_identity(self) -> None:
        """
        Embed version, build and license details in a linkable form.

        :return: None.
        :rtype: None
        """

        metadata = ReleaseMetadata("1.2.3", "2026.42", "2026-11-17")
        info = build.executable_info(build.IDENTIFIER, "swiftGuard", metadata)
        self.assertEqual(info["CFBundleIdentifier"], build.IDENTIFIER)
        self.assertEqual(info["CFBundleExecutable"], "swiftGuard")
        self.assertEqual(info["CFBundleShortVersionString"], "1.2.3")
        self.assertEqual(info["CFBundleVersion"], "2026.42")
        self.assertEqual(info["LSMinimumSystemVersion"], "14.0")
        self.assertEqual(info["NSHumanReadableCopyright"], build.COPYRIGHT)
        self.assertEqual(
            build.embedded_info_flags(Path("/tmp/Info.plist")).split(),
            [
                "-Xlinker",
                "-sectcreate",
                "-Xlinker",
                "__TEXT",
                "-Xlinker",
                "__info_plist",
                "-Xlinker",
                "/tmp/Info.plist",
            ],
        )
        for path in ("/tmp/with space/Info.plist", "Info.plist"):
            with self.assertRaises(ValueError):
                build.embedded_info_flags(Path(path))

    def test_cdhash_rejects_missing_or_ambiguous_signature(self) -> None:
        """
        Read an exact signature hash instead of arbitrary text.

        :return: None.
        :rtype: None
        """

        with patch("scripts.build_production.subprocess.run") as run:
            run.return_value = Mock(stderr=f"CDHash={'A' * 40}\n")
            self.assertEqual(build.code_hash(Path("/fixture")), "a" * 40)
            for output in ("", "CDHash=abc", f"CDHash={'a' * 40}\n" * 2):
                run.return_value = Mock(stderr=output)
                with self.assertRaises(RuntimeError):
                    build.code_hash(Path("/fixture"))

    def test_progress_emphasis_respects_terminal_and_environment(self) -> None:
        """
        Style terminal milestones while keeping redirected output plain.

        :return: None.
        :rtype: None
        """

        with patch.dict("os.environ", {"TERM": "xterm"}, clear=True):
            output = io.StringIO()
            with patch.object(sys, "stdout", output):
                build.progress("arm64", "Compiling")
                with patch.object(output, "isatty", return_value=True):
                    build.progress("arm64", "Compiling")
                    build.progress("arm64", "Done", complete=True)
                    with patch.dict("os.environ", {"NO_COLOR": "1"}):
                        build.progress("arm64", "Plain")
                    with patch.dict("os.environ", {"TERM": "dumb"}):
                        build.progress("arm64", "Dumb terminal")
        self.assertEqual(
            output.getvalue().splitlines()[1::2],
            [
                "==> [arm64] Compiling",
                "\x1b[1;36m==> [arm64] Compiling\x1b[0m",
                "\x1b[1;32m==> [arm64] Done\x1b[0m",
                "==> [arm64] Plain",
                "==> [arm64] Dumb terminal",
            ],
        )

    def test_command_sanitization_and_failed_exit(self) -> None:
        """
        Drop loader injection variables and propagate build failures.

        :return: None.
        :rtype: None
        """

        with (
            patch.dict(
                "os.environ",
                {"PYTHONPATH": "/evil", "DYLD_INSERT_LIBRARIES": "/evil"},
            ),
            patch("scripts.build_production.subprocess.run") as run,
        ):
            run.return_value = Mock(stdout="")
            build.run(["fixture"], Path("/tmp"))
            environment = run.call_args.kwargs["env"]
            self.assertNotIn("PYTHONPATH", environment)
            self.assertNotIn("DYLD_INSERT_LIBRARIES", environment)
            self.assertTrue(run.call_args.kwargs["check"])
            self.assertEqual(run.call_args.kwargs["stdout"], subprocess.PIPE)
            run.return_value = Mock(stdout=None)
            self.assertEqual(
                build.run(["fixture"], Path("/tmp"), stream=True), ""
            )
            self.assertIsNotNone(run.call_args.kwargs["stdout"])
            run.side_effect = subprocess.CalledProcessError(
                101, ["fixture"], output="test fixture ... FAILED\n"
            )
            diagnostics = io.StringIO()
            with (
                patch.object(sys, "stderr", diagnostics),
                self.assertRaises(subprocess.CalledProcessError),
            ):
                build.run(["fixture"], Path("/tmp"))
            self.assertIn("test fixture ... FAILED", diagnostics.getvalue())
            self.assertIn("Command failed (exit 101)", diagnostics.getvalue())

    def test_build_output_modes_and_failure_diagnostics(self) -> None:
        """
        Hide successful tool output by default, but retain failures.

        :return: None.
        :rtype: None
        """

        output = io.StringIO()
        errors = io.StringIO()
        command = ["/bin/sh", "-c", "echo tool-out; echo tool-err >&2"]
        with (
            patch.object(build.build_common, "VERBOSE", False),
            patch.object(sys, "stdout", output),
            patch.object(sys, "stderr", errors),
        ):
            result = build.run(command, Path("/tmp"))
            self.assertEqual(result, "tool-out\n")
            build.run(command, Path("/tmp"), stream=True)
            self.assertEqual(output.getvalue(), "")
            self.assertEqual(errors.getvalue(), "")
            with self.assertRaises(subprocess.CalledProcessError):
                build.run(
                    [*command[:2], command[2] + "; exit 7"],
                    Path("/tmp"),
                    stream=True,
                )
            self.assertIn("tool-out", errors.getvalue())
            self.assertIn("tool-err", errors.getvalue())
            self.assertIn("exit 7", errors.getvalue())
        output = io.StringIO()
        with (
            patch.object(build.build_common, "VERBOSE", True),
            patch.object(sys, "stdout", output),
        ):
            build.run(["/bin/echo", "visible"], Path("/tmp"))
        self.assertIn("+ /bin/echo visible", output.getvalue())
        self.assertIn("visible", output.getvalue())

    def test_gpg_uses_the_current_terminal(self) -> None:
        """
        Override stale inherited terminal state only for GPG commands.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(build.sys.stdin, "isatty", return_value=True),
            patch.object(build.sys.stdin, "fileno", return_value=7),
            patch.object(build.os, "ttyname", return_value="/dev/fixture"),
            patch.object(build.subprocess, "run") as run,
            patch.dict("os.environ", {"GPG_TTY": "/dev/stale"}),
        ):
            run.return_value = Mock(stdout="")
            build.run(["gpg", "--version"], Path("/tmp"))
            self.assertEqual(
                run.call_args.kwargs["env"]["GPG_TTY"], "/dev/fixture"
            )
            build.os.ttyname.assert_called_once_with(7)

    @unittest.skipUnless(sys.platform == "darwin", "Requires macOS codesign")
    def test_signed_app_declares_location_entitlement(self) -> None:
        """
        Inspect actual signed entitlements without launching the app.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "Inert.app"
            contents = bundle / "Contents"
            executable = contents / "MacOS/inert"
            executable.parent.mkdir(parents=True)
            shutil.copyfile("/usr/bin/true", executable)
            executable.chmod(0o700)
            (contents / "Info.plist").write_bytes(
                plistlib.dumps(
                    {
                        "CFBundleIdentifier": "dev.lennolium.swiftguard.test",
                        "CFBundleExecutable": "inert",
                        "CFBundlePackageType": "APPL",
                    }
                )
            )
            with patch.object(build, "signing_identity", return_value="-"):
                build.sign(bundle, app=True)
            result = subprocess.run(
                [
                    "/usr/bin/codesign",
                    "-d",
                    "--entitlements",
                    ":-",
                    str(bundle),
                ],
                capture_output=True,
                check=True,
            )
            entitlements = plistlib.loads(result.stdout)
            self.assertIs(
                entitlements[
                    "com.apple.security.personal-information.location"
                ],
                True,
            )

    @unittest.skipUnless(sys.platform == "darwin", "Requires macOS codesign")
    def test_signed_app_constraint_covers_bundled_code(self) -> None:
        """
        Embed the native-code allowlist and detect later bundle changes.

        :return: None.
        :rtype: None
        """

        from scripts import release_audit

        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory).resolve() / "Inert.app"
            contents = bundle / "Contents"
            executable = contents / "MacOS/inert"
            executable.parent.mkdir(parents=True)
            shutil.copyfile("/usr/bin/true", executable)
            library = contents / "Frameworks/libfixture.dylib"
            library.parent.mkdir()
            shutil.copyfile("/usr/bin/true", library)
            (contents / "Info.plist").write_bytes(
                plistlib.dumps(
                    {
                        "CFBundleIdentifier": "dev.lennolium.swiftguard.test",
                        "CFBundleExecutable": "inert",
                        "CFBundlePackageType": "APPL",
                    }
                )
            )
            allowed = release_audit.library_constraint(bundle)["cdhash"]
            self.assertEqual(
                allowed,
                {
                    "$in": [
                        bytes.fromhex(value)
                        for value in sorted(
                            release_audit.code_directory_hashes(library)
                        )
                    ]
                },
            )
            with patch.object(build, "signing_identity", return_value="-"):
                build.sign(bundle, app=True)
            release_audit._verify_library_constraint(bundle)
            shutil.copyfile("/usr/bin/false", contents / "Frameworks/extra")
            with self.assertRaisesRegex(RuntimeError, "does not match"):
                release_audit._verify_library_constraint(bundle)
            with patch.object(build, "signing_identity", return_value="-"):
                build.sign(bundle, app=True)
            release_audit._verify_library_constraint(bundle)
            subprocess.run(
                [
                    "/usr/bin/codesign",
                    "--force",
                    "--sign",
                    "-",
                    str(bundle),
                ],
                capture_output=True,
                check=True,
            )
            with self.assertRaisesRegex(RuntimeError, "Missing library"):
                release_audit._verify_library_constraint(bundle)

    def test_source_preparation_failure_prevents_app_signing(self) -> None:
        """
        Stop signing if third-party material is unavailable.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "output"
            work = root / "work"
            output.mkdir()
            work.mkdir()
            (output / "swiftGuard.app").mkdir()
            metadata = ReleaseMetadata("1.2.3", "2026.42", "2026-11-17")
            with patch.multiple(
                build,
                build_signed_helper=Mock(
                    return_value=(root / "helper", "a" * 40)
                ),
                stage_sources=Mock(),
                run=Mock(),
                deployment_spec=Mock(return_value=root / "spec"),
                embedded_info=Mock(
                    return_value=build.executable_info(
                        build.IDENTIFIER, "swiftGuard", metadata
                    )
                ),
                build_maintenance=Mock(),
                prepare_third_party=Mock(side_effect=OSError("offline")),
                prepare_bundle=unittest.mock.DEFAULT,
            ) as mocks:
                with self.assertRaisesRegex(OSError, "offline"):
                    build._compile_release_bundle(
                        "arm64", root, output, work, metadata, None
                    )
                mocks["prepare_bundle"].assert_not_called()

    def test_nested_signing_and_external_symlinks(self) -> None:
        """
        Finalize metadata, sign inside out and reject outside links.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory) / "swiftGuard.app"
            contents = bundle / "Contents"
            contents.mkdir(parents=True)
            resources = contents / "Resources"
            resources.mkdir()
            (resources / "pyside_icon.icns").write_bytes(b"old default")
            info = contents / "Info.plist"
            info.write_bytes(plistlib.dumps({"CFBundleExecutable": "fixture"}))
            executable = contents / "MacOS/fixture"
            executable.parent.mkdir()
            executable.write_bytes(b"\xcf\xfa\xed\xfe" + b"fixture")

            def sign_after_documents(
                *_args: object,
                **_kwargs: object,
            ) -> None:
                """
                Require original documents to be present before signing.

                :param _args: Signing arguments.
                :type _args: object
                :param _kwargs: Signing options.
                :type _kwargs: object
                :return: None.
                :rtype: None
                """

                for name in ("ACKNOWLEDGEMENTS.md", "LICENSE"):
                    self.assertEqual(
                        (resources / name).read_bytes(),
                        (build.ROOT.parent.parent / name).read_bytes(),
                    )

            with (
                patch(
                    "scripts.build_production.sign",
                    side_effect=sign_after_documents,
                ) as sign,
                patch("scripts.build_production.run") as run,
            ):
                build.prepare_bundle(
                    bundle, ReleaseMetadata("1.2.3", "2026.42", "2026-11-17")
                )
                self.assertEqual(sign.call_args_list[-1].args, (bundle,))
                self.assertEqual(sign.call_args_list[0].args, (executable,))
                self.assertIn("--strict", run.call_args.args[0])
            metadata = plistlib.loads(info.read_bytes())
            self.assertEqual(metadata["CFBundleIdentifier"], build.IDENTIFIER)
            self.assertEqual(
                metadata["NSHumanReadableCopyright"],
                "Copyright (c) Lennart Haack. Licensed under the "
                "GNU General Public License v3.0 (GPLv3).",
            )
            self.assertTrue(metadata["LSUIElement"])
            self.assertEqual(metadata["CFBundleVersion"], "2026.42")
            self.assertEqual(metadata["CFBundleShortVersionString"], "1.2.3")
            self.assertEqual(metadata["LSMinimumSystemVersion"], "14.0")
            self.assertIn(
                "Bluetooth", metadata["NSBluetoothAlwaysUsageDescription"]
            )
            self.assertEqual(
                metadata["NSLocationWhenInUseUsageDescription"],
                metadata["NSLocationUsageDescription"],
            )
            for language in ("de", "en"):
                localized = (
                    contents / f"Resources/{language}.lproj/InfoPlist.strings"
                ).read_text()
                self.assertIn("NSLocationWhenInUseUsageDescription", localized)
                self.assertIn("NSLocationUsageDescription", localized)
                self.assertIn("NSBluetoothAlwaysUsageDescription", localized)
                self.assertIn("Bluetooth", localized)
            self.assertEqual(metadata["CFBundleIconFile"], "swiftGuard.icns")
            self.assertTrue(
                (bundle / "Contents/Resources/swiftGuard.icns").is_file()
            )
            self.assertFalse((resources / "pyside_icon.icns").exists())
            external = Path(directory) / "outside"
            external.write_text("not part of bundle", encoding="utf-8")
            (contents / "escape").symlink_to(external)
            with self.assertRaises(RuntimeError):
                build.prepare_bundle(bundle)
            (contents / "escape").unlink()
            notice = resources / "ACKNOWLEDGEMENTS.md"
            notice.unlink()
            notice.symlink_to(external)
            with self.assertRaisesRegex(RuntimeError, "document is a symlink"):
                build.prepare_bundle(bundle)
            self.assertEqual(external.read_text(), "not part of bundle")
            notice.unlink()
            for name in ("libqpdf.dylib", "QtPdf", "QtPdf.framework"):
                unexpected = contents / name
                unexpected.touch()
                with (
                    patch("scripts.build_production.sign") as sign,
                    self.assertRaisesRegex(RuntimeError, "Qt PDF"),
                ):
                    build.prepare_bundle(bundle)
                sign.assert_not_called()
                unexpected.unlink()
            with (
                patch.object(build, "ROOT", Path(directory) / "missing/src"),
                patch("scripts.build_production.sign") as sign,
                self.assertRaises(FileNotFoundError),
            ):
                build.prepare_bundle(bundle)
            sign.assert_not_called()

    def test_branding_renders_source_and_native_icon_sizes(self) -> None:
        """
        Render the actual SVG and verify all native ICNS image records.

        :return: None.
        :rtype: None
        """

        png = render_png(SOURCE, 256)
        image = QImage.fromData(png)
        self.assertEqual((image.width(), image.height()), (256, 256))
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(image.pixelColor(128, 48).alpha(), 255)
        self.assertNotEqual(
            image.pixelColor(48, 128), image.pixelColor(208, 128)
        )
        with tempfile.TemporaryDirectory() as directory:
            path = build_icons(Path(directory))
            data = path.read_bytes()
            self.assertEqual(data[:4], b"icns")
            self.assertEqual(struct.unpack(">I", data[4:8])[0], len(data))
            offset = 8
            for kind, size in ICON_SIZES.items():
                self.assertEqual(data[offset : offset + 4], kind)
                length = struct.unpack(">I", data[offset + 4 : offset + 8])[0]
                frame = QImage.fromData(data[offset + 8 : offset + length])
                self.assertEqual((frame.width(), frame.height()), (size, size))
                if size == 256:
                    self.assertEqual(frame, image)
                    self.assertEqual(
                        (Path(directory) / "app-icon.png").read_bytes(), png
                    )
                offset += length
            self.assertEqual(offset, len(data))
            invalid = Path(directory) / "invalid.svg"
            invalid.write_text("<svg/>")
            with self.assertRaises(ValueError):
                render_png(invalid, 32)

    def test_source_verify_is_inert_and_rejected(self) -> None:
        """
        Reject source execution before importing application services.

        :return: None.
        :rtype: None
        """

        from core.platform.build_check import verify

        with (
            patch("core.platform.build_check.verify_logging") as logging_check,
            self.assertRaisesRegex(RuntimeError, "Not an isolated"),
        ):
            verify()
        logging_check.assert_not_called()

    def test_build_check_exercises_real_logging_and_permission_failures(
        self,
    ) -> None:
        """
        Test logging without changing user state or native hooks.

        :return: None.
        :rtype: None
        """

        script = """
import errno
import logging
from pathlib import Path
from unittest.mock import patch
from core import logging_config
from core.platform.build_check import verify_logging
root = logging.getLogger()
previous_handlers = tuple(root.handlers)
previous_level = root.level
configure = logging_config.configure_logging
paths = []
def configure_fixture(directory, **kwargs):
    paths.append(directory)
    return configure(directory, **kwargs)
with (
    patch("core.logging_config.configure_logging",
          side_effect=configure_fixture) as setup,
    patch("core.logging_config.faulthandler.enable") as enable,
    patch("core.logging_config.faulthandler.disable"),
):
    if FAILURE in (1, 13):
        enable.side_effect = PermissionError(FAILURE, "fixture")
    if FAILURE == 2:
        with patch("pathlib.Path.read_text", return_value=""):
            try:
                verify_logging()
            except RuntimeError as error:
                assert "startup logging unavailable" in str(error)
            else:
                raise AssertionError("Missing startup record was accepted")
    elif FAILURE == errno.EACCES:
        try:
            verify_logging()
        except PermissionError as error:
            assert error.errno == FAILURE
        else:
            raise AssertionError("Build check swallowed a fatal error")
    else:
        verify_logging()
    setup.assert_called_once_with(paths[0], native_faults=True)
    assert enable.call_args.kwargs == {
        "all_threads": True, "c_stack": False
    }
    assert enable.call_args.args[0].closed
assert logging_config._fault_stream is None
assert tuple(root.handlers) == previous_handlers
assert root.level == previous_level
assert all(not path.exists() for path in paths)
"""
        for failure in (0, 1, 2, 13):
            with self.subTest(errno=failure):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-c",
                        f"FAILURE = {failure}\n{script}",
                    ],
                    cwd=Path(__file__).resolve().parents[2],
                    capture_output=True,
                    text=True,
                    timeout=20,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_build_check_exercises_shared_smtp_worker_command(self) -> None:
        """
        Check the compiled worker using invalid, network-free input.

        :return: None.
        :rtype: None
        """

        from core.platform.build_check import verify_smtp_worker

        executable = "/fixture/swiftGuard.app/Contents/MacOS/swiftGuard"
        with (
            patch(
                "core.notifications.mail.worker_command",
                return_value=(executable, ["--smtp-worker"]),
            ),
            patch("core.platform.build_check.subprocess.run") as run,
        ):
            run.return_value = Mock(
                returncode=1, stdout="configuration\n", stderr=""
            )
            verify_smtp_worker()
            run.assert_called_once_with(
                [executable, "--smtp-worker"],
                input="{}",
                text=True,
                capture_output=True,
                timeout=10,
                cwd=Path(executable).parent,
                check=False,
            )
            for code, output, error in (
                (0, "configuration\n", ""),
                (1, "worker:RuntimeError\n", ""),
                (1, "configuration\n", "unexpected diagnostic"),
            ):
                run.return_value = Mock(
                    returncode=code, stdout=output, stderr=error
                )
                with self.assertRaisesRegex(RuntimeError, "SMTP worker"):
                    verify_smtp_worker()

    def test_only_app_gets_library_validation_exception(self) -> None:
        """
        Keep helper flags strict and apply only the approved profile.

        :return: None.
        :rtype: None
        """

        with (
            patch("scripts.build_production.run") as run,
            patch(
                "scripts.release_audit.library_constraint",
                return_value={"cdhash": {"$in": []}},
            ) as constraint,
        ):
            build.sign(Path("/fixture/helper"))
            helper_arguments = run.call_args.args[0]
            self.assertEqual(
                helper_arguments[helper_arguments.index("--sign") + 1],
                "c" * 40,
            )
            self.assertIn(
                "runtime,hard,kill,restrict,library", helper_arguments
            )
            self.assertNotIn("--entitlements", helper_arguments)
            self.assertNotIn("--library-constraint", helper_arguments)
            constraint.assert_not_called()
            build.sign(Path("/fixture/app"), app=True)
            app_arguments = run.call_args.args[0]
            self.assertIn("runtime,hard,kill", app_arguments)
            self.assertIn("--entitlements", app_arguments)
            self.assertIn("--enforce-constraint-validity", app_arguments)
            self.assertIn("--library-constraint", app_arguments)
            constraint.assert_called_once_with(Path("/fixture/app"))
            self.assertEqual(
                app_arguments[app_arguments.index("--sign") + 1], "c" * 40
            )
        entitlements = plistlib.loads(
            (build.ROOT / "deployment/app.entitlements").read_bytes()
        )
        self.assertEqual(
            entitlements,
            {
                "com.apple.security.cs.disable-library-validation": True,
                "com.apple.security.device.camera": True,
                "com.apple.security.personal-information.location": True,
            },
        )

    def test_production_loader_roots_and_environment(self) -> None:
        """
        Reject foreign imports, strip loader controls, pin find_library.

        :return: None.
        :rtype: None
        """

        from ctypes.macholib import dyld
        from ctypes.util import find_library

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            plugins = root / "PySide6/qt-plugins"
            plugins.mkdir(parents=True)
            planted = root / "lib"
            planted.mkdir()
            (planted / "libSecurity.dylib").write_bytes(b"")
            with (
                patch.object(
                    production_runtime.sys, "executable", str(root / "app")
                ),
                patch.object(production_runtime.sys, "path", [str(root)]),
                patch.dict(production_runtime.sys.modules),
                patch.dict(
                    "os.environ",
                    {
                        "QT_PLUGIN_PATH": "/foreign",
                        "QT_QPA_PLATFORM_PLUGIN_PATH": "/foreign",
                        "PYTHONPATH": "/foreign",
                        "DYLD_LIBRARY_PATH": "/foreign",
                        "OPENSSL_CONF": "/foreign",
                        "OPENSSL_MODULES": "/foreign",
                        "SSLKEYLOGFILE": "/foreign",
                        "SSL_CERT_FILE": "/foreign",
                        "SSL_CERT_DIR": "/foreign",
                        "QML2_IMPORT_PATH": "/foreign",
                        "SWIFTGUARD_FIXTURE": "preserved",
                    },
                ),
                patch.object(QCoreApplication, "setLibraryPaths") as setter,
                patch.object(production_runtime.os, "chdir") as chdir,
                patch.object(
                    dyld,
                    "DEFAULT_LIBRARY_FALLBACK",
                    [str(planted), "/usr/lib"],
                ),
                patch.object(
                    dyld,
                    "DEFAULT_FRAMEWORK_FALLBACK",
                    [str(root), "/System/Library/Frameworks"],
                ),
            ):
                production_runtime.sys.modules.pop("site", None)
                self.assertEqual(
                    find_library("Security"),
                    str(planted / "libSecurity.dylib"),
                )
                production_runtime.configure()
                setter.assert_called_once_with([str(plugins)])
                chdir.assert_called_once_with("/")
                self.assertEqual(
                    find_library("Security"),
                    "/System/Library/Frameworks/Security.framework/Security",
                )
                environment = production_runtime.os.environ
                self.assertNotIn("QT_PLUGIN_PATH", environment)
                self.assertNotIn("QT_QPA_PLATFORM_PLUGIN_PATH", environment)
                self.assertNotIn("PYTHONPATH", environment)
                self.assertNotIn("DYLD_LIBRARY_PATH", environment)
                self.assertEqual(environment["OPENSSL_CONF"], "/dev/null")
                self.assertEqual(environment["OPENSSL_MODULES"], str(root))
                self.assertEqual(environment["OPENSSL_ENGINES"], str(root))
                self.assertEqual(
                    environment["SSL_CERT_FILE"], "/etc/ssl/cert.pem"
                )
                self.assertEqual(environment["SSL_CERT_DIR"], str(root))
                self.assertNotIn("SSLKEYLOGFILE", environment)
                self.assertNotIn("QML2_IMPORT_PATH", environment)
                self.assertEqual(
                    environment["SWIFTGUARD_FIXTURE"], "preserved"
                )
                production_runtime.sys.path.append("/foreign")
                with self.assertRaisesRegex(RuntimeError, "not isolated"):
                    production_runtime.configure()
