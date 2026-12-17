#!/usr/bin/env python3

"""
scripts/release_tests.py: Run isolated release tests and coverage.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

SOAK_ROUNDS = 200


class Runner(Protocol):
    """
    Checked build command runner.
    """

    def __call__(
        self,
        command: list[str],
        cwd: Path,
        *,
        overrides: dict[str, str] | None = None,
        stream: bool = False,
    ) -> str:
        """
        Execute a checked release command.

        :return: Captured output.
        :rtype: str
        """

        ...


class Progress(Protocol):
    """
    Build milestone reporter.
    """

    def __call__(
        self,
        architecture: str,
        message: str,
        *,
        complete: bool = False,
    ) -> None:
        """
        Report a release milestone.

        :return: None.
        :rtype: None
        """

        ...


def run_release_tests(
    machine: str,
    helper_root: Path,
    target: str | None,
    *,
    root: Path,
    run: Runner,
    progress: Progress,
    intel_rust_environment: Callable[[], dict[str, str]],
) -> None:
    """
    Run isolated test suites, coverage reports and a helper soak.

    :param machine: Build host architecture.
    :type machine: str
    :param helper_root: Sibling helper project root.
    :type helper_root: Path
    :param target: Optional Cargo target.
    :type target: str or None
    :param root: Application source root.
    :type root: Path
    :param run: Checked command runner.
    :type run: Runner
    :param progress: Build milestone reporter.
    :type progress: Progress
    :param intel_rust_environment: Local Intel toolchain environment.
    :type intel_rust_environment: Callable[[], dict[str, str]]
    :return: None.
    :rtype: None
    """

    progress(machine, "Running Rust helper tests and collecting coverage")
    rust_environment: dict[str, str] = {}
    rust_bin = root.parent.parent / "build/intel-rust/cargo/bin"
    if machine == "x86_64" and (rust_bin / "rustup").is_file():
        rust_environment = intel_rust_environment()
        rust_environment["PATH"] = (
            str(rust_bin) + os.pathsep + os.environ.get("PATH", "")
        )
    run(
        [
            "/bin/sh",
            "scripts/coverage.sh",
            "--release",
            *(["--target", target] if target else []),
        ],
        helper_root,
        overrides=rust_environment,
        stream=True,
    )
    progress(
        machine,
        "PASS: Rust helper tests and coverage completed",
        complete=True,
    )
    python_coverage = root.parent.parent / "build/coverage/python"
    coverage_env = {"COVERAGE_FILE": str(python_coverage / ".coverage")}
    progress(machine, "Running Python tests with branch coverage (offscreen)")
    run(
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
        root,
        overrides={
            **coverage_env,
            "QT_QPA_PLATFORM": "offscreen",
            "SWIFTGUARD_LIVE_HELPER": "0",
        },
        stream=True,
    )
    progress(machine, "PASS: Python test suite completed", complete=True)
    progress(machine, "Python coverage summary (lines and branches)")
    run(
        [sys.executable, "-B", "-m", "coverage", "report"],
        root,
        overrides=coverage_env,
        stream=True,
    )
    run(
        [
            sys.executable,
            "-B",
            "-m",
            "coverage",
            "json",
            "-o",
            str(python_coverage / "coverage.json"),
        ],
        root,
        overrides=coverage_env,
    )
    run(
        [
            sys.executable,
            "-B",
            "-m",
            "coverage",
            "html",
            "-d",
            str(python_coverage / "html"),
        ],
        root,
        overrides=coverage_env,
    )
    progress(machine, "Running helper soak against the test server")
    run_helper_soak(machine, helper_root, target, root=root, run=run)
    progress(
        machine, "PASS: Helper soak against the test server", complete=True
    )


def run_helper_soak(
    machine: str,
    helper_root: Path,
    target: str | None,
    *,
    root: Path,
    run: Runner,
) -> None:
    """
    Soak the release-configured helper in its unprivileged test mode.

    The helper is built with the release flags, so the later signed
    build reuses it. Its test server fills all sockets, requires the
    extra client to be refused and shreds private canaries only.

    :param machine: Build host architecture.
    :type machine: str
    :param helper_root: Sibling helper project root.
    :type helper_root: Path
    :param target: Optional Cargo target.
    :type target: str or None
    :param root: Application source root.
    :type root: Path
    :param run: Checked command runner.
    :type run: Runner
    :return: None.
    :rtype: None
    """

    run(
        [
            "cargo",
            "build",
            "--locked",
            "--release",
            "--no-default-features",
            *(["--target", target] if target else []),
        ],
        helper_root,
    )
    helper = helper_root / "target"
    if target:
        helper /= target
    run(
        [
            sys.executable,
            "-B",
            "-m",
            "scripts.helper_soak",
            "--rounds",
            str(SOAK_ROUNDS),
            "--min-interval",
            "0",
            "--max-interval",
            "0",
            "--helper",
            str(helper / "release/swiftguardhelper"),
        ],
        root,
        stream=True,
    )
