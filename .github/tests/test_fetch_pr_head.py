import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/fetch_pr_head.sh"
HEAD = "a" * 40


class FetchPullRequestHeadTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.count = self.root / "count"
        git = self.root / "git"
        git.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = fetch ]; then\n"
            "  if [ \"$4\" = \"$EXPECTED_HEAD\" ]; then\n"
            "    exit \"$SHA_FETCH_FAILURE\"\n"
            "  fi\n"
            "  n=0\n"
            "  if [ -f \"$COUNT_FILE\" ]; then n=$(cat \"$COUNT_FILE\"); fi\n"
            "  n=$((n + 1))\n"
            "  echo \"$n\" > \"$COUNT_FILE\"\n"
            "  if [ \"$n\" -le \"$FAILURES\" ]; then exit 1; fi\n"
            "elif [ \"$1\" = rev-parse ]; then\n"
            "  if [ \"$2\" = FETCH_HEAD ]; then\n"
            "    echo \"$FETCHED_HEAD\"\n"
            "  else\n"
            "    echo \"$ACTUAL_HEAD\"\n"
            "  fi\n"
            "else\n"
            "  exit 2\n"
            "fi\n"
        )
        git.chmod(0o755)
        sleep = self.root / "sleep"
        sleep.write_text("#!/bin/sh\nexit 0\n")
        sleep.chmod(0o755)
        gh = self.root / "gh"
        gh.write_text(
            "#!/bin/sh\n"
            "if [ \"$API_FAILURE\" != 0 ]; then exit \"$API_FAILURE\"; fi\n"
            "if [ -f \"$API_COUNT_FILE\" ]; then\n"
            "  echo \"$API_SECOND_HEAD\"\n"
            "else\n"
            "  echo 1 > \"$API_COUNT_FILE\"\n"
            "  echo \"$API_HEAD\"\n"
            "fi\n"
        )
        gh.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
            "COUNT_FILE": str(self.count),
            "FAILURES": "0",
            "ACTUAL_HEAD": HEAD,
            "EXPECTED_HEAD": HEAD,
            "FETCHED_HEAD": HEAD,
            "SHA_FETCH_FAILURE": "0",
            "API_HEAD": HEAD,
            "API_SECOND_HEAD": HEAD,
            "API_FAILURE": "0",
            "API_COUNT_FILE": str(self.root / "api-count"),
            "GITHUB_REPOSITORY": "owner/repository",
        }

    def run_fetch(self, number="112", head=HEAD):
        return subprocess.run(
            ["bash", str(SCRIPT), number, head],
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_retries_a_missing_ref_then_verifies_head(self):
        self.env["FAILURES"] = "2"
        result = self.run_fetch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.count.read_text().strip(), "3")
        self.assertIn("retrying", result.stderr)

    def test_uses_verified_api_head_when_ref_stays_unavailable(self):
        self.env["FAILURES"] = "6"
        result = self.run_fetch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.count.read_text().strip(), "6")
        self.assertIn("checking the head through the GitHub API", result.stderr)

    def test_fallback_fails_closed_on_api_fetch_or_head_errors(self):
        for field, value in (
            ("API_FAILURE", "1"),
            ("API_HEAD", "b" * 40),
            ("API_SECOND_HEAD", "b" * 40),
            ("SHA_FETCH_FAILURE", "1"),
            ("FETCHED_HEAD", "b" * 40),
        ):
            with self.subTest(field=field):
                self.env["FAILURES"] = "6"
                self.env[field] = value
                result = self.run_fetch()
                self.assertNotEqual(result.returncode, 0)
                self.env[field] = {
                    "API_FAILURE": "0",
                    "API_HEAD": HEAD,
                    "API_SECOND_HEAD": HEAD,
                    "SHA_FETCH_FAILURE": "0",
                    "FETCHED_HEAD": HEAD,
                }[field]
                self.count.unlink()
                (self.root / "api-count").unlink(missing_ok=True)

    def test_rejects_a_changed_head(self):
        self.env["ACTUAL_HEAD"] = "b" * 40
        result = self.run_fetch()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.count.read_text().strip(), "1")
        self.assertIn("head changed", result.stderr)

    def test_rejects_invalid_arguments_before_fetch(self):
        for number, head in (("-1", HEAD), ("112", "--all")):
            with self.subTest(number=number, head=head):
                result = self.run_fetch(number, head)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(self.count.exists())


if __name__ == "__main__":
    unittest.main()
