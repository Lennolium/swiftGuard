#!/usr/bin/env python3

"""
scripts/test_community_acknowledgements.py: Test community collection.
"""

from __future__ import annotations

__author__ = "Lennart Haack"
__email__ = "swiftguard@lennolium.dev"
__license__ = "GNU GPLv3"
__version__ = "1.0.2"
__build__ = "2026.43"
__date__ = "2026-12-17"
__status__ = "Development"

import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from scripts import community_acknowledgements as community

DOCUMENT = (
    "# Acknowledgements\n\n## Community\n\n"
    "Thank you to everyone who has contributed to swiftGuard, gave feedback,\n"
    "opened an issue or discussion, or taken part in one:\n\n"
    "Johannes G.,\n[@Existing](https://github.com/Existing), and\n"
    "[@another](https://github.com/another).\n\n"
    "## License notice\n\nKeep this unchanged.\n"
)


class CommunityAcknowledgementsTests(unittest.TestCase):
    """
    Verify additive updates and complete paginated API collection.
    """

    def test_cli_is_resolved_and_missing_tool_is_reported(self) -> None:
        """
        Invoke the resolved CLI and report when it is unavailable.

        :return: None.
        :rtype: None
        """

        with (
            patch.object(
                community.shutil, "which", return_value="/usr/bin/gh"
            ),
            patch.object(
                community.subprocess,
                "run",
                return_value=CompletedProcess([], 0, stdout='{"ok": true}'),
            ) as run,
        ):
            self.assertEqual(community._gh(["test"]), {"ok": True})
            self.assertEqual(
                run.call_args.args[0], ["/usr/bin/gh", "api", "test"]
            )
        with (
            patch.object(community.shutil, "which", return_value=None),
            self.assertRaises(FileNotFoundError),
        ):
            community._gh(["test"])

    def test_preserves_manual_content_and_is_idempotent(self) -> None:
        """
        Add only new human logins without rewriting existing entries.

        :return: None.
        :rtype: None
        """

        updated = community.update(
            DOCUMENT,
            {
                "existing": "existing",
                "new-user": "New-User",
                "lennolium": "Lennolium",
            },
        )
        self.assertIn("[@New-User](https://github.com/New-User),\n", updated)
        self.assertIn("Johannes G.,", updated)
        self.assertNotIn("@Lennolium", updated)
        self.assertEqual(
            updated.replace("[@New-User](https://github.com/New-User),\n", ""),
            DOCUMENT,
        )
        self.assertEqual(
            community.update(updated, {"new-user": "New-User"}), updated
        )

    def test_rejects_invalid_document_and_logins(self) -> None:
        """
        Refuse ambiguous sections or invalid links instead of rewriting.

        :return: None.
        :rtype: None
        """

        with self.assertRaises(ValueError):
            community.update(DOCUMENT.replace("## Community", "## People"), {})
        with self.assertRaises(ValueError):
            community.update(DOCUMENT, {"bad": "bad/login"})

    def test_existing_plain_and_mentioned_names_are_not_duplicated(
        self,
    ) -> None:
        """
        Recognize manually written logins as well as profile links.

        :return: None.
        :rtype: None
        """

        document = DOCUMENT.replace(
            "Johannes G.,", "Johannes G.,\nManual,\n@Mentioned,"
        )
        self.assertEqual(
            community.update(
                document, {"manual": "Manual", "mentioned": "Mentioned"}
            ),
            document,
        )

    def test_paginates_rest_and_graphql(self) -> None:
        """
        Read multiple pages and reject a repeated GraphQL cursor.

        :return: None.
        :rtype: None
        """

        pages = [
            {
                "data": {
                    "node": {
                        "replies": {
                            "nodes": [{"id": "first"}],
                            "pageInfo": {
                                "hasNextPage": True,
                                "endCursor": "next",
                            },
                        }
                    }
                }
            },
            {
                "data": {
                    "node": {
                        "replies": {
                            "nodes": [{"id": "second"}],
                            "pageInfo": {
                                "hasNextPage": False,
                                "endCursor": None,
                            },
                        }
                    }
                }
            },
        ]
        with patch.object(community, "_gh", side_effect=pages):
            self.assertEqual(
                list(
                    community._graphql(
                        "query", {"id": "id"}, ("node", "replies")
                    )
                ),
                [{"id": "first"}, {"id": "second"}],
            )
        with patch.object(
            community, "_gh", return_value=[[{"id": 1}], [{"id": 2}]]
        ):
            self.assertEqual(
                list(community._rest("endpoint")), [{"id": 1}, {"id": 2}]
            )
        with (
            patch.object(community, "_gh", return_value=pages[0]),
            self.assertRaises(ValueError),
        ):
            list(community._graphql("query", {}, ("node", "replies")))

    def test_collects_every_source_and_filters_bots(self) -> None:
        """
        Include issue, review and nested discussion participants.

        :return: None.
        :rtype: None
        """

        def actor(name: str) -> dict[str, str]:
            """
            Create a REST user.

            :return: Synthetic account.
            :rtype: dict[str, str]
            """

            return {"type": "User", "login": name}

        def rest(endpoint: str) -> list[dict[str, object]]:
            """
            Supply fixture pages for each REST collection.

            :return: Synthetic API records.
            :rtype: list[dict[str, object]]
            """

            if "/contributors?" in endpoint:
                return [
                    actor("Contributor"),
                    actor("Lennolium"),
                    {"type": "Bot", "login": "bot"},
                ]
            if "/issues?" in endpoint:
                return [{"user": actor("Issue")}]
            if "/issues/comments?" in endpoint:
                return [{"user": actor("IssueComment")}]
            if "/pulls/comments?" in endpoint:
                return [{"user": actor("ReviewComment")}]
            if "/pulls?" in endpoint:
                return [{"user": actor("PullAuthor"), "number": 7}]
            if "/pulls/7/reviews?" in endpoint:
                return [{"user": actor("Reviewer")}]
            raise AssertionError(endpoint)

        def graphql(
            query: str,
            variables: dict[str, str],
            path: tuple[str, ...],
        ) -> list[dict[str, object]]:
            """
            Supply discussions, comments and nested replies.

            :return: Synthetic GraphQL nodes.
            :rtype: list[dict[str, object]]
            """

            if query == community.DISCUSSIONS:
                return [
                    {
                        "id": "d",
                        "author": {
                            "__typename": "User",
                            "login": "Discussion",
                        },
                    }
                ]
            if query == community.COMMENTS:
                return [
                    {
                        "id": "c",
                        "author": {"__typename": "User", "login": "Comment"},
                    }
                ]
            if query == community.REPLIES:
                return [{"author": {"__typename": "User", "login": "Reply"}}]
            raise AssertionError(query)

        with (
            patch.object(community, "_rest", side_effect=rest),
            patch.object(community, "_graphql", side_effect=graphql),
        ):
            names = community.collect("Lennolium", "swiftGuard")
        self.assertEqual(
            set(names),
            {
                "contributor",
                "issue",
                "issuecomment",
                "reviewcomment",
                "pullauthor",
                "reviewer",
                "discussion",
                "comment",
                "reply",
            },
        )

    def test_failed_collection_does_not_modify_document(self) -> None:
        """
        Preserve the document if any API request fails.

        :return: None.
        :rtype: None
        """

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ACKNOWLEDGEMENTS.md"
            path.write_text(DOCUMENT, encoding="utf-8")
            with (
                patch(
                    "sys.argv",
                    [
                        "script",
                        "--repository",
                        "owner/repo",
                        "--file",
                        str(path),
                    ],
                ),
                patch.object(
                    community, "collect", side_effect=ValueError("API error")
                ),
                self.assertRaises(ValueError),
            ):
                community.main()
            self.assertEqual(path.read_text(encoding="utf-8"), DOCUMENT)
