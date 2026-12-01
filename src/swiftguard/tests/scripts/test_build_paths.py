#!/usr/bin/env python3

"""
scripts/test_build_paths.py: Check output paths with inert fixtures.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests import PROJECT_ROOT


class BuildPathTests(unittest.TestCase):
    """
    Verify reports stay outside the source projects.
    """

    def test_hypothesis_storage_default_and_override(self) -> None:
        """
        Default to build storage and preserve explicit overrides.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            override = str(Path(directory) / "custom-hypothesis")
            for value in (None, override):
                environment = os.environ.copy()
                environment.pop("HYPOTHESIS_STORAGE_DIRECTORY", None)
                if value is not None:
                    environment["HYPOTHESIS_STORAGE_DIRECTORY"] = value
                result = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-c",
                        (
                            "import tests; from hypothesis.configuration "
                            "import storage_directory; "
                            "print(storage_directory(intent_to_write=False).path)"
                        ),
                    ],
                    cwd=PROJECT_ROOT,
                    env=environment,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                expected = value or str(
                    PROJECT_ROOT.parent.parent / "build" / "hypothesis"
                )
                self.assertEqual(result.stdout.strip(), expected)

    def test_python_coverage_configuration(self) -> None:
        """
        Exercise coverage's default data, JSON and HTML destinations.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            app = repository / "src/swiftguard"
            core = app / "core"
            core.mkdir(parents=True)
            shutil.copy2(
                PROJECT_ROOT / "pyproject.toml", app / "pyproject.toml"
            )
            (core / "example.py").write_text("value = 1\n", encoding="utf-8")
            environment = {
                key: value
                for key, value in os.environ.items()
                if not key.startswith(("PYTHON", "DYLD_", "COVERAGE_"))
            }
            for arguments in (
                ["run", "core/example.py"],
                ["report"],
                ["json"],
                ["html"],
                ["xml"],
            ):
                subprocess.run(
                    [sys.executable, "-B", "-m", "coverage", *arguments],
                    cwd=app,
                    env=environment,
                    check=True,
                    capture_output=True,
                    text=True,
                )
            coverage = repository / "build/coverage/python"
            for name in (
                ".coverage",
                "coverage.json",
                "coverage.xml",
                "html/index.html",
            ):
                self.assertTrue((coverage / name).is_file(), name)
            self.assertFalse((app / ".coverage").exists())

    def test_helper_coverage_script_report_destination(self) -> None:
        """
        Run the coverage script against a fake Cargo without compiling.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory)
            helper = repository / "src/swiftguardhelper"
            scripts = helper / "scripts"
            scripts.mkdir(parents=True)
            shutil.copy2(
                PROJECT_ROOT.parent / "swiftguardhelper/scripts/coverage.sh",
                scripts / "coverage.sh",
            )
            tools = repository / "tools"
            tools.mkdir()
            cargo = tools / "cargo"
            cargo.write_text(
                '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$TEST_LOG"\n'
                'printf \'%s\\n\' "$CARGO_TARGET_DIR" >> "$TEST_TARGET"\n',
                encoding="utf-8",
            )
            cargo.chmod(0o755)
            log = repository / "cargo.log"
            environment = {
                **os.environ,
                "PATH": str(tools) + os.pathsep + os.environ.get("PATH", ""),
                "TEST_LOG": str(log),
                "TEST_TARGET": str(repository / "target.log"),
                "LLVM_COV": "/fixture/llvm-cov",
                "LLVM_PROFDATA": "/fixture/llvm-profdata",
            }
            environment.pop("CARGO_TARGET_DIR", None)
            subprocess.run(
                ["/bin/sh", "scripts/coverage.sh", "--release"],
                cwd=helper,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
            )
            report = repository.resolve() / "build/coverage/rust"
            self.assertTrue((report / "summary.txt").is_file())
            calls = log.read_text(encoding="utf-8")
            self.assertIn("llvm-cov clean --workspace --locked", calls)
            targets = (
                (repository / "target.log")
                .read_text(encoding="utf-8")
                .splitlines()
            )
            self.assertEqual(
                set(targets),
                {str(helper.resolve() / "target/coverage-isolated")},
            )
            self.assertIn(f"--output-dir {report}", calls)
            self.assertIn(f"--output-path {report}/coverage.json", calls)
            self.assertIn(f"--output-path {report}/lcov.info", calls)
            self.assertFalse((helper / "target/coverage").exists())
