"""Check pull request commit messages against the local attribution policy."""

import os
import re
import subprocess
import sys

PATTERN = (
    r"^[[:space:]]*((co-authored-by|authored-by|generated-by|assisted-by|"
    r"created-by|written-by|attributed-to|signed-off-by|reviewed-by)"
    r"[[:space:]]*:[[:space:]]*(.*(^|[^[:alnum:]])(copilot|claude|"
    r"anthropic|codex|openai|chatgpt|gemini|cursor|windsurf|codeium|"
    r"aider|devin|cody|sourcegraph|amazon[[:space:]]+q|qwen|deepseek|"
    r"grok)([^[:alnum:]]|$)|.*<(223556219\+copilot@users[.]noreply"
    r"[.]github[.]com|[^>[:space:]]+@([[:alnum:].-]*[.])?"
    r"(anthropic[.]com|openai[.]com|cursor[.]com|codeium[.]com|"
    r"cognition[.]ai))>)|.*(generated|authored|created|written|assisted)"
    r"[[:space:]]+(with|by|using)[[:space:]]*\[?(github[[:space:]]+)?"
    r"(copilot|claude|anthropic|codex|openai|chatgpt|gemini|cursor|"
    r"windsurf|codeium|aider|devin|cody|amazon[[:space:]]+q|qwen|"
    r"deepseek|grok)([^[:alnum:]]|$))"
)


def main() -> int:
    if len(sys.argv) != 3 or any(
        not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", value)
        for value in sys.argv[1:]
    ):
        print("Expected full base and head commit IDs.", file=sys.stderr)
        return 2
    base, head = sys.argv[1:]
    try:
        commits = (
            subprocess.check_output(["git", "rev-list", f"{base}..{head}", "--"])
            .decode("ascii")
            .splitlines()
        )
        rejected = []
        for commit in commits:
            message = subprocess.check_output(
                ["git", "show", "-s", "--format=%B", commit, "--"]
            )
            result = subprocess.run(
                ["grep", "-Eiq", PATTERN],
                input=message,
                env={**os.environ, "LC_ALL": "C"},
                check=False,
            )
            if result.returncode == 0:
                rejected.append(commit)
            elif result.returncode != 1:
                raise subprocess.CalledProcessError(result.returncode, "grep")
    except (OSError, UnicodeError, subprocess.CalledProcessError) as error:
        print(f"Could not check commit messages: {error}", file=sys.stderr)
        return 2
    if rejected:
        print("Commit messages contain AI attribution:", file=sys.stderr)
        for commit in rejected:
            print(f"  {commit}", file=sys.stderr)
        print(
            "Remove the AI attribution from each listed commit and push the "
            "corrected history. Preserve human authors and co-authors. "
            "See .github/CONTRIBUTING.md.",
            file=sys.stderr,
        )
        return 1
    print(f"Checked {len(commits)} commit(s); no AI attribution found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
