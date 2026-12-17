#!/usr/bin/env python3

"""
scripts/test_ci_workflow.py: Verify CI event and artifact boundaries.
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
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
CI = ROOT / ".github/workflows/ci.yml"


def _evaluate(
    node: ast.AST,
    context: dict[str, bool | str],
) -> bool | str:
    """
    Evaluate the supported boolean subset of a CI condition.

    :param node: Parsed expression or subexpression.
    :type node: ast.AST
    :param context: Values for the workflow context references.
    :type context: dict[str, bool | str]
    :return: Evaluated value.
    :rtype: bool or str
    """

    match node:
        case ast.Expression(body=body):
            return _evaluate(body, context)
        case ast.Name(id=name):
            return context[name]
        case ast.Constant(value=value) if isinstance(value, (bool, str)):
            return value
        case ast.UnaryOp(op=ast.Not(), operand=operand):
            return not _evaluate(operand, context)
        case ast.BoolOp(op=ast.And(), values=values):
            return all(_evaluate(value, context) for value in values)
        case ast.BoolOp(op=ast.Or(), values=values):
            return any(_evaluate(value, context) for value in values)
        case ast.Compare(left=left, ops=[ast.Eq()], comparators=[right]):
            return _evaluate(left, context) == _evaluate(right, context)
        case ast.Compare(left=left, ops=[ast.NotEq()], comparators=[right]):
            return _evaluate(left, context) != _evaluate(right, context)
        case _:
            raise ValueError(f"Unsupported CI condition: {ast.dump(node)}")


def _condition(
    expression: str,
    context: dict[str, bool | str],
) -> bool:
    """
    Evaluate an extracted GitHub Actions boolean condition.

    :param expression: Condition from the workflow.
    :type expression: str
    :param context: Event, architecture, scope and cancellation values.
    :type context: dict[str, bool | str]
    :return: Whether the condition is satisfied.
    :rtype: bool
    """

    expression = (
        expression.strip().removeprefix("${{").removesuffix("}}").strip()
    )
    for original, replacement in (
        ("needs.scope.outputs.code_changed", "code_changed"),
        ("github.event_name", "event_name"),
        ("matrix.arch", "arch"),
        ("!cancelled()", "not cancelled"),
        ("&&", "and"),
        ("||", "or"),
    ):
        expression = expression.replace(original, replacement)
    return bool(_evaluate(ast.parse(expression, mode="eval"), context))


class CIWorkflowTests(unittest.TestCase):
    """
    Keep event selection, matrix checks and badge artifacts aligned.
    """

    def test_community_update_requires_review_before_release(self) -> None:
        """
        Keep community updates manual, isolated and reviewable.

        :return: None.
        :rtype: None
        """

        workflow = (
            ROOT / ".github/workflows/community-acknowledgements.yml"
        ).read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        self.assertIn("scripts/community_acknowledgements.py", workflow)
        self.assertIn("python -m scripts.build_resources", workflow)
        self.assertIn("gh pr create --base main", workflow)
        self.assertNotIn("gh pr merge", workflow)
        self.assertNotIn("gh release", workflow)
        self.assertIn("git diff --cached --check", workflow)

    def test_release_and_badge_writes_are_serialized(self) -> None:
        """
        Keep badge merges inside the shared release workflow boundary.

        :return: None.
        :rtype: None
        """

        badges = (ROOT / ".github/workflows/badges.yml").read_text()
        release = (ROOT / ".github/workflows/release.yml").read_text()
        for workflow in (badges, release):
            concurrency = workflow.split("\nconcurrency:\n", 1)[1].split(
                "\njobs:\n", 1
            )[0]
            self.assertIn("group: swiftguard-main-writes", concurrency)
            self.assertIn("queue: max", concurrency)
            self.assertIn("cancel-in-progress: false", concurrency)
        self.assertNotIn("--auto", badges)
        self.assertLess(
            badges.index('gh pr checks "$pr_url" --watch'),
            badges.index('gh pr merge "$pr_url"'),
        )
        self.assertIn(
            'test "$(gh pr view "$pr_url" --json state --jq .state)" = MERGED',
            badges,
        )

    def test_release_pins_source_after_entering_shared_queue(self) -> None:
        """
        Build, assemble and tag the same selected main revision.

        :return: None.
        :rtype: None
        """

        release = (ROOT / ".github/workflows/release.yml").read_text()
        source, rest = release.split("\n  build:\n", 1)
        build, draft = rest.split("\n  draft:\n", 1)
        self.assertIn("ref: main", source)
        self.assertIn('echo "sha=$(git rev-parse HEAD)"', source)
        self.assertIn("needs: source", build)
        self.assertIn("needs: [source, build]", draft)
        for job in (build, draft):
            self.assertIn("ref: ${{ needs.source.outputs.sha }}", job)
            self.assertIn("RELEASE_SHA: ${{ needs.source.outputs.sha }}", job)
        self.assertIn('test "$(git rev-parse HEAD)" = "$RELEASE_SHA"', build)
        self.assertNotIn("$GITHUB_SHA", release)
        self.assertEqual(
            draft.count(
                'test "$(gh api "repos/$GITHUB_REPOSITORY/git/ref/heads/main" '
                '--jq .object.sha)" = "$RELEASE_SHA"'
            ),
            2,
        )
        self.assertIn('-f object="$RELEASE_SHA" -f type=commit', draft)

    def test_release_checksums_and_upload_match_source_asset(self) -> None:
        """
        Include the assembled source asset in checksums and the draft.

        :return: None.
        :rtype: None
        """

        from scripts.build_third_party import SOURCE_ASSET

        release = (ROOT / ".github/workflows/release.yml").read_text()
        self.assertEqual(SOURCE_ASSET, "third-party-sources.tar.gz")
        self.assertIn(
            "shasum -a 256 swiftGuard-arm64.pkg swiftGuard-x86_64.pkg "
            f"{SOURCE_ASSET} > SHA256SUMS",
            release,
        )
        self.assertIn(f'"$RUNNER_TEMP/release/{SOURCE_ASSET}"', release)

    def test_event_selection(self) -> None:
        """
        Exercise actual job conditions for every supported trigger.

        :return: None.
        :rtype: None
        """

        source = CI.read_text()
        tests = source.split("\n  tests:\n", 1)[1].split("\n  fuzz:\n", 1)[0]
        fuzz = source.split("\n  fuzz:\n", 1)[1].split("\n  analysis:\n", 1)[0]
        analysis = source.split("\n  analysis:\n", 1)[1]
        expressions = [
            re.search(r"^    if: (.+)$", job, re.MULTILINE)
            for job in (tests, fuzz, analysis)
        ]
        run_checks = re.search(
            r"^      RUN_CHECKS: (.+)$", tests, re.MULTILINE
        )
        self.assertTrue(all(expressions))
        self.assertIsNotNone(run_checks)
        assert run_checks is not None
        job_conditions = [match.group(1) for match in expressions if match]
        cases = (
            ("pull_request", "true", True, True, True, True),
            ("pull_request", "false", False, False, False, False),
            ("pull_request", "", True, True, True, True),
            ("push", "true", True, False, False, True),
            ("push", "false", False, False, False, False),
            ("push", "", True, False, False, True),
            ("workflow_dispatch", "true", True, True, True, True),
            ("schedule", "true", False, False, True, False),
        )
        for event, changed, arm, intel, fuzzing, analyzing in cases:
            context: dict[str, bool | str] = {
                "event_name": event,
                "code_changed": changed,
                "cancelled": False,
                "arch": "arm64",
            }
            with self.subTest(event=event, changed=changed):
                jobs = [_condition(value, context) for value in job_conditions]
                for arch, expected in (("arm64", arm), ("x86_64", intel)):
                    context["arch"] = arch
                    self.assertEqual(
                        jobs[0] and _condition(run_checks.group(1), context),
                        expected,
                    )
                self.assertEqual(jobs[1:], [fuzzing, analyzing])
                context["cancelled"] = True
                self.assertFalse(
                    any(_condition(c, context) for c in job_conditions)
                )

    def test_matrix_steps_and_badge_artifacts(self) -> None:
        """
        Guard every expensive step and preserve main badge inputs.

        :return: None.
        :rtype: None
        """

        source = CI.read_text()
        tests = source.split("\n  tests:\n", 1)[1].split("\n  fuzz:\n", 1)[0]
        analysis = source.split("\n  analysis:\n", 1)[1]
        self.assertIn("name: Tests and checks (${{ matrix.arch }})", tests)
        self.assertIn("arch: arm64", tests)
        self.assertIn("arch: x86_64", tests)
        self.assertIn(
            "runs-on: ${{ (needs.scope.outputs.code_changed == 'false' || "
            "(github.event_name == 'push' && matrix.arch == 'x86_64')) "
            "&& 'ubuntu-latest' || matrix.runner }}",
            tests,
        )
        self.assertIn('cron: "17 4 * * 2"', source)
        self.assertIn("${{ github.event_name }}-${{ github.ref }}", source)
        steps = re.findall(
            r"^      - name: (.+)\n        if: (.+)$", tests, re.MULTILINE
        )
        self.assertEqual(len(steps), tests.count("      - name: "))
        self.assertEqual(
            steps[0][1], "needs.scope.outputs.code_changed == 'false'"
        )
        self.assertEqual(
            steps[1][1],
            "needs.scope.outputs.code_changed != 'false' && "
            "github.event_name == 'push' && matrix.arch == 'x86_64'",
        )
        for name, condition in steps[2:-1]:
            with self.subTest(step=name):
                self.assertEqual(condition, "env.RUN_CHECKS == 'true'")
        self.assertEqual(steps[-1][1], "always() && env.RUN_CHECKS == 'true'")
        self.assertIn("name: coverage-${{ matrix.arch }}", tests)
        self.assertIn("name: analysis-counts", analysis)
        badges = (ROOT / ".github/workflows/badges.yml").read_text()
        self.assertIn("github.event.workflow_run.event == 'push'", badges)
        self.assertIn("name: coverage-arm64", badges)
        self.assertIn("name: analysis-counts", badges)
