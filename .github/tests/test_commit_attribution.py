import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_commit_attribution.py"


class CommitAttributionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.cwd = self.directory.name
        self.env = {
            **os.environ,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "Contributor",
            "GIT_AUTHOR_EMAIL": "contributor@example.org",
            "GIT_COMMITTER_NAME": "Contributor",
            "GIT_COMMITTER_EMAIL": "contributor@example.org",
        }
        self.git("init", "-q")
        self.tree = self.git("mktree", input=b"")
        self.base = self.commit("Base")

    def git(self, *args, input=None):
        return (
            subprocess.check_output(
                ["git", *args], cwd=self.cwd, env=self.env, input=input
            )
            .decode()
            .strip()
        )

    def commit(self, message, *parents):
        args = ["commit-tree", self.tree]
        for parent in parents:
            args.extend(["-p", parent])
        return self.git(*args, input=message.encode())

    def check_range(self, base, head):
        return subprocess.run(
            [sys.executable, str(SCRIPT), base, head],
            cwd=self.cwd,
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_known_attributions_are_rejected(self):
        messages = [
            "Change\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n",
            "Change\n\nco-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>\n",
            "Change\n\nReviewed-by: Someone <someone@sub.openai.com>\n",
            "Change\n\nGenerated using GitHub Copilot\n",
        ]
        for message in messages:
            with self.subTest(message=message):
                commit = self.commit(message, self.base)
                result = self.check_range(self.base, commit)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(commit, result.stderr)
                self.assertIn("Preserve human authors", result.stderr)

    def test_human_attribution_and_unrelated_mentions_are_allowed(self):
        commit = self.commit(
            "Update Claude documentation\n\n"
            "Co-authored-by: Jane Example <jane@example.org>\n",
            self.base,
        )
        self.assertEqual(self.check_range(self.base, commit).returncode, 0)

    def test_all_merge_parents_are_checked_and_base_is_excluded(self):
        bad = self.commit("Change\n\nAssisted-by: Claude\n", self.base)
        clean = self.commit("Clean", self.base)
        merge = self.commit("Merge", clean, bad)
        result = self.check_range(self.base, merge)
        self.assertEqual(result.returncode, 1)
        self.assertIn(bad, result.stderr)
        clean_after_bad = self.commit("Clean", bad)
        self.assertEqual(self.check_range(bad, clean_after_bad).returncode, 0)

    def test_invalid_or_missing_commits_fail_closed(self):
        for base in ("--all", "0" * 40):
            with self.subTest(base=base):
                self.assertEqual(self.check_range(base, self.base).returncode, 2)


if __name__ == "__main__":
    unittest.main()
