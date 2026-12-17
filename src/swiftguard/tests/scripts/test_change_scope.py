#!/usr/bin/env python3

"""
scripts/test_change_scope.py: Verify documentation-only CI boundaries.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import json
import runpy
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch


class ChangeScopeTests(unittest.TestCase):
    """
    Exercise the workflow script with controlled Git diff results.
    """

    def _classify(
        self,
        paths: bytes | Exception,
        event_name: str = "pull_request",
    ) -> str:
        """
        Run the scope step without network access or Git mutations.

        :param paths: NUL-delimited changed paths or a Git failure.
        :type paths: bytes or Exception
        :param event_name: Workflow trigger to classify.
        :type event_name: str
        :return: Scope output written by the workflow.
        :rtype: str
        """

        workflow = (
            Path(__file__).resolve().parents[4]
            / ".github/workflows/change-scope.yml"
        )
        _, marker, source = workflow.read_text().partition("        run: |\n")
        self.assertTrue(marker)
        event = {
            "pull_request": {"base": {"sha": "base"}, "head": {"sha": "head"}},
            "before": "0" * 40 if event_name == "new_branch" else "before",
            "after": "after",
        }
        name = "push" if event_name == "new_branch" else event_name
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script, payload, output = (
                root / "scope.py",
                root / "event.json",
                root / "output",
            )
            script.write_text(textwrap.dedent(source))
            payload.write_text(json.dumps(event))
            output.touch()
            with (
                patch.dict(
                    "os.environ",
                    {
                        "GITHUB_EVENT_NAME": name,
                        "GITHUB_EVENT_PATH": str(payload),
                        "GITHUB_OUTPUT": str(output),
                    },
                ),
                patch("subprocess.check_output") as diff,
            ):
                if isinstance(paths, Exception):
                    diff.side_effect = paths
                else:
                    diff.return_value = paths
                runpy.run_path(str(script), run_name="__main__")
                if event_name in ("pull_request", "push"):
                    revisions = (
                        ["base...head"]
                        if event_name == "pull_request"
                        else ["before", "after"]
                    )
                    diff.assert_called_once_with(
                        [
                            "git",
                            "diff",
                            "--no-renames",
                            "--name-only",
                            "-z",
                            *revisions,
                            "--",
                        ]
                    )
                else:
                    diff.assert_not_called()
            return output.read_text()

    def test_documentation_paths_skip_full_checks(self) -> None:
        """
        Allow prose in documented locations, including nested Markdown.

        :return: None.
        :rtype: None
        """

        paths = (
            b"README.md",
            b"README.de.md",
            b"CHANGELOG.md",
            b"INSTALL.md",
            b"WHITEPAPER.md",
            b"src/swiftguard/README.md",
            b"src/swiftguardhelper/README.md",
            b"docs/reference/BUILD-REFERENCE.md",
            b"docs/new guide.md",
            b"docs/nested/guide\nwith-newline.md",
            b".github/CONTRIBUTING.md",
            b".github/ISSUE_TEMPLATE/bug.md",
        )
        for path in (*paths, b"\0".join(paths)):
            with self.subTest(path=path):
                self.assertEqual(
                    self._classify(path + b"\0"), "code_changed=false\n"
                )

    def test_runtime_inputs_and_mixed_changes_require_checks(self) -> None:
        """
        Keep embedded prose, unknown source Markdown and code in scope.

        :return: None.
        :rtype: None
        """

        for path in (
            b"ACKNOWLEDGEMENTS.md",
            b"src/swiftguard/resources/help.md",
            b"src/swiftguard/core/parser-fixture.md",
            b"src/swiftguardhelper/tests/fixture.md",
            b"new-runtime-input.md",
            b"docs/example.py",
            b".github/workflows/ci.yml",
            b"src/swiftguard/core/protection/monitor.py",
            b"docs/invalid-\xff",
        ):
            for changed in (path + b"\0", b"README.md\0" + path + b"\0"):
                with self.subTest(changed=changed):
                    self.assertEqual(
                        self._classify(changed), "code_changed=true\n"
                    )

    def test_event_revision_selection_and_forced_full_runs(self) -> None:
        """
        Use push endpoints and never skip manual, scheduled or new runs.

        :return: None.
        :rtype: None
        """

        self.assertEqual(
            self._classify(b"docs/removed.md\0", "push"),
            "code_changed=false\n",
        )
        for name in ("workflow_dispatch", "schedule", "new_branch"):
            with self.subTest(event=name):
                self.assertEqual(
                    self._classify(b"README.md\0", name),
                    "code_changed=true\n",
                )

    def test_failed_diff_requires_full_checks(self) -> None:
        """
        Warn about unavailable revisions and require full checks.

        :return: None.
        :rtype: None
        """

        for event_name in ("pull_request", "push"):
            with (
                self.subTest(event_name=event_name),
                patch("builtins.print") as log,
            ):
                self.assertEqual(
                    self._classify(
                        subprocess.CalledProcessError(128, "git"), event_name
                    ),
                    "code_changed=true\n",
                )
                self.assertTrue(
                    any(
                        str(call.args[0]).startswith("::warning::")
                        for call in log.call_args_list
                    )
                )
