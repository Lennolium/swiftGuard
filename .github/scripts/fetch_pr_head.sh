#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 2 || ! $1 =~ ^[1-9][0-9]*$ || ! $2 =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]]; then
  echo "Expected a pull request number and full head commit ID." >&2
  exit 2
fi

pr_number=$1
expected_head=$2
ref="refs/remotes/pull/$pr_number/head"

for attempt in {1..6}; do
  if git fetch --no-tags origin "+refs/pull/$pr_number/head:$ref"; then
    actual_head="$(git rev-parse "$ref")"
    if [[ $actual_head != "$expected_head" ]]; then
      echo "Pull request head changed; check the latest workflow run." >&2
      exit 1
    fi
    exit 0
  fi
  if (( attempt < 6 )); then
    echo "Fetch attempt $attempt failed; retrying in 5 seconds." >&2
    sleep 5
  fi
done

echo "Pull request ref unavailable; checking the head through the GitHub API." >&2
if [[ ! ${GITHUB_REPOSITORY:-} =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
  echo "Expected a valid GitHub repository name." >&2
  exit 2
fi

check_api_head() {
  local actual_head
  actual_head="$(gh api "repos/$GITHUB_REPOSITORY/pulls/$pr_number" --jq .head.sha)"
  if [[ $actual_head != "$expected_head" ]]; then
    echo "Pull request head changed; check the latest workflow run." >&2
    return 1
  fi
}

check_api_head
git fetch --no-tags origin "$expected_head"
if [[ $(git rev-parse FETCH_HEAD) != "$expected_head" ]]; then
  echo "Fetched commit does not match the pull request head." >&2
  exit 1
fi
check_api_head
