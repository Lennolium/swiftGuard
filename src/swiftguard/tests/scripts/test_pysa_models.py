#!/usr/bin/env python3

"""
scripts/test_pysa_models.py: Validate Pysa rules with synthetic input.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.0"
__build__ = "2026.39"
__date__ = "2026-12-01"
__status__ = "Development"

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(
    os.environ.get("SWIFTGUARD_TEST_PYSA") == "1",
    "Set SWIFTGUARD_TEST_PYSA=1 to run the Pysa model fixture",
)
class PysaModelTests(unittest.TestCase):
    """
    Verify modeled input reaches modeled process sinks.
    """

    def test_external_input_and_constant_commands(self) -> None:
        """
        Detect the modeled flows without flagging a constant command.

        :return: None.
        :rtype: None
        """

        pyre = ROOT / ".venv-analysis/bin/pyre"
        pyrefly = ROOT / ".venv-analysis/bin/pyrefly"
        models = ROOT / "scripts/analysis/pysa"
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            (fixture / ".pyre_configuration").write_text(
                json.dumps(
                    {
                        "source_directories": ["."],
                        "taint_models_path": [str(models)],
                    }
                ),
                encoding="utf-8",
            )
            (fixture / "pyrefly.toml").write_text(
                'project-includes = ["example.py"]\n'
                'python-version = "3.15"\n'
                f"python-interpreter = {json.dumps(sys.executable)}\n",
                encoding="utf-8",
            )
            (fixture / "example.py").write_text(
                "import os\nimport socket\nimport subprocess\n"
                "from PySide6.QtCore import QIODevice\n"
                "def environment():\n"
                '    os.system(os.getenv("FIXTURE", ""))\n'
                "def network(connection: socket.socket):\n"
                "    subprocess.run([connection.recv(1024)])\n"
                "def qt_input(device: QIODevice):\n"
                "    subprocess.run([str(device.readAll())])\n"
                "def constant():\n"
                '    subprocess.run(["echo", "constant"])\n',
                encoding="utf-8",
            )
            environment = {
                key: value
                for key, value in os.environ.items()
                if not key.startswith(("PYTHON", "DYLD_"))
            }
            result = subprocess.run(
                [
                    str(pyre),
                    "--noninteractive",
                    "--log-level",
                    "ERROR",
                    "--max-number-of-workers",
                    "2",
                    "analyze",
                    "--pyrefly-binary",
                    str(pyrefly),
                ],
                cwd=fixture,
                env=environment,
                check=True,
                capture_output=True,
                text=True,
            )
        findings = json.loads(result.stdout)
        self.assertEqual(
            {finding["define"] for finding in findings},
            {"example.environment", "example.network", "example.qt_input"},
        )
        self.assertTrue(all(finding["code"] == 5001 for finding in findings))
