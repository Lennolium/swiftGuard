#!/usr/bin/env python3

"""
scripts/community_acknowledgements.py: Add GitHub community members.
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
import json
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?\Z")
LINK = re.compile(r"\[@([A-Za-z0-9-]+)\]\(https://github\.com/[A-Za-z0-9-]+\)")
INTRO = "opened an issue or discussion, or taken part in one:\n\n"
DISCUSSIONS = """
query($owner:String!, $repo:String!, $cursor:String) {
  repository(owner:$owner, name:$repo) {
    discussions(first:100, after:$cursor) {
      nodes { id author { __typename login } }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""
COMMENTS = """
query($id:ID!, $cursor:String) {
  node(id:$id) {
    ... on Discussion {
      comments(first:100, after:$cursor) {
        nodes { id author { __typename login } }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}
"""
REPLIES = """
query($id:ID!, $cursor:String) {
  node(id:$id) {
    ... on DiscussionComment {
      replies(first:100, after:$cursor) {
        nodes { author { __typename login } }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}
"""


def _object(value: object) -> dict[str, object]:
    """
    Require a JSON object at an expected API location.

    :return: Validated object.
    :rtype: dict[str, object]
    """

    if not isinstance(value, dict) or not all(
        isinstance(key, str) for key in value
    ):
        raise ValueError("Unexpected GitHub API object")
    return value


def _array(value: object) -> list[object]:
    """
    Require an array at an expected API location.

    :return: Validated array.
    :rtype: list[object]
    """

    if not isinstance(value, list):
        raise TypeError("Unexpected GitHub API array")
    return value


def _gh(arguments: list[str]) -> object:
    """
    Invoke the authenticated GitHub CLI and decode its JSON response.

    :return: Decoded response.
    :rtype: object
    """

    executable = shutil.which("gh")
    if executable is None:
        raise FileNotFoundError("GitHub CLI (gh) is required")
    result = subprocess.run(  # noqa: S603
        [str(Path(executable).resolve()), "api", *arguments],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    return json.loads(result.stdout)


def _rest(endpoint: str) -> Iterator[dict[str, object]]:
    """
    Read all REST pages, rejecting malformed responses.

    :return: Objects from every page.
    :rtype: Iterator[dict[str, object]]
    """

    pages = _array(_gh(["--paginate", "--slurp", endpoint]))
    if not pages:
        raise ValueError("GitHub API returned no pages")
    for page in pages:
        for item in _array(page):
            yield _object(item)


def _graphql(
    query: str,
    variables: dict[str, str],
    path: tuple[str, ...],
) -> Iterator[dict[str, object]]:
    """
    Read every page of one GraphQL connection.

    :return: Connection nodes.
    :rtype: Iterator[dict[str, object]]
    """

    cursor: str | None = None
    seen: set[str] = set()
    while True:
        arguments = ["graphql", "-f", f"query={query}"]
        for key, value in variables.items():
            arguments.extend(["-f", f"{key}={value}"])
        if cursor is not None:
            arguments.extend(["-f", f"cursor={cursor}"])
        response = _object(_gh(arguments))
        if response.get("errors"):
            raise ValueError("GitHub GraphQL returned errors")
        connection: object = response["data"]
        for key in path:
            connection = _object(connection)[key]
        data = _object(connection)
        for node in _array(data["nodes"]):
            yield _object(node)
        page = _object(data["pageInfo"])
        more = page["hasNextPage"]
        if not isinstance(more, bool):
            raise TypeError("Invalid GitHub pagination state")
        if not more:
            return
        next_cursor = page["endCursor"]
        if (
            not isinstance(next_cursor, str)
            or not next_cursor
            or next_cursor in seen
        ):
            raise ValueError("Invalid GitHub pagination cursor")
        seen.add(next_cursor)
        cursor = next_cursor


def _add_actor(
    names: dict[str, str],
    actor: object,
    *,
    graphql: bool = False,
) -> None:
    """
    Retain human account logins and exclude the repository owner.

    :return: None.
    :rtype: None
    """

    if actor is None:
        return
    actor = _object(actor)
    actor_type = actor["__typename" if graphql else "type"]
    if actor_type not in ("User", "Bot", "Organization", "Mannequin"):
        raise ValueError("Invalid GitHub actor type")
    if actor_type != "User":
        return
    login = actor.get("login")
    if not isinstance(login, str) or LOGIN.fullmatch(login) is None:
        raise ValueError("Invalid GitHub user login")
    if login.casefold() != "lennolium":
        names.setdefault(login.casefold(), login)


def _node_id(node: dict[str, object]) -> str:
    """
    Obtain an opaque GraphQL node ID.

    :return: Nonempty ID.
    :rtype: str
    """

    identifier = node.get("id")
    if not isinstance(identifier, str) or not identifier:
        raise ValueError("Missing discussion node ID")
    return identifier


def collect(
    owner: str,
    repository: str,
) -> dict[str, str]:
    """
    Collect contributors, issues, reviews and discussion participants.

    :return: Case-folded logins mapped to their original spelling.
    :rtype: dict[str, str]
    """

    if LOGIN.fullmatch(owner) is None or not re.fullmatch(
        r"[A-Za-z0-9_.-]+", repository
    ):
        raise ValueError("Invalid repository name")
    base = f"repos/{owner}/{repository}"
    names: dict[str, str] = {}
    for actor in _rest(f"{base}/contributors?per_page=100&anon=false"):
        _add_actor(names, actor)
    for endpoint in (
        "issues?state=all&per_page=100",
        "issues/comments?per_page=100",
        "pulls/comments?per_page=100",
    ):
        for item in _rest(f"{base}/{endpoint}"):
            _add_actor(names, item["user"])
    for pull in _rest(f"{base}/pulls?state=all&per_page=100"):
        _add_actor(names, pull["user"])
        number = pull.get("number")
        if type(number) is not int or number < 1:
            raise ValueError("Invalid pull request number")
        for review in _rest(f"{base}/pulls/{number}/reviews?per_page=100"):
            _add_actor(names, review["user"])
    variables = {"owner": owner, "repo": repository}
    for discussion in _graphql(
        DISCUSSIONS, variables, ("repository", "discussions")
    ):
        _add_actor(names, discussion["author"], graphql=True)
        for comment in _graphql(
            COMMENTS, {"id": _node_id(discussion)}, ("node", "comments")
        ):
            _add_actor(names, comment["author"], graphql=True)
            for reply in _graphql(
                REPLIES, {"id": _node_id(comment)}, ("node", "replies")
            ):
                _add_actor(names, reply["author"], graphql=True)
    return names


def update(
    document: str,
    names: dict[str, str],
) -> str:
    """
    Insert new links without modifying any existing community content.

    :return: Updated document.
    :rtype: str
    """

    if document.count("## Community\n") != 1 or document.count(INTRO) != 1:
        raise ValueError("Invalid community section")
    before, remainder = document.split("## Community\n", 1)
    community, separator, after = remainder.partition("\n## ")
    if not separator or INTRO not in community:
        raise ValueError("Invalid community section boundaries")
    existing = {
        match.group(1).casefold() for match in LINK.finditer(community)
    }
    existing.update(
        match.group(1).casefold()
        for match in re.finditer(
            r"(?<![A-Za-z0-9-])@([A-Za-z0-9-]+)", community
        )
    )
    existing.update(
        match.group(1).casefold()
        for line in community.split(INTRO, 1)[1].splitlines()
        if (match := re.fullmatch(r"\s*([A-Za-z0-9-]+)[,.]?\s*", line))
    )
    additions = [
        login
        for key, login in sorted(names.items())
        if key not in existing and key != "lennolium"
    ]
    for login in additions:
        if LOGIN.fullmatch(login) is None:
            raise ValueError("Invalid GitHub user login")
    links = "".join(
        f"[@{login}](https://github.com/{login}),\n" for login in additions
    )
    community = community.replace(INTRO, INTRO + links, 1)
    return before + "## Community\n" + community + separator + after


def main() -> None:
    """
    Update the acknowledgements only after all API requests succeed.

    :return: None.
    :rtype: None
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repository", required=True, help="GitHub owner/repository"
    )
    parser.add_argument("--file", type=Path, required=True)
    arguments = parser.parse_args()
    owner, repository = arguments.repository.split("/", 1)
    original = arguments.file.read_text(encoding="utf-8")
    updated = update(original, collect(owner, repository))
    if updated != original:
        arguments.file.write_text(updated, encoding="utf-8")


if __name__ == "__main__":
    main()
