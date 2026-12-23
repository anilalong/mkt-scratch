#!/bin/bash
# scripts/owner_merge.sh <pr-number> [--method merge|squash|rebase] [--repo owner/name] [--dry-run]
#     [--agent-prefix PREFIX]
#
# Merge a pull request you authored into the default branch, through the REST API, only when
# every required status check of the active rulesets is green on its head commit and no check
# run or commit status there is failing or pending. It replaces the merge box's bypass checkbox,
# which GitHub may not offer on a personal repository (COMPAT.md row D69). It refuses any pull
# request you did not author: a machine-account pull request is approved and merged normally.
# Flow C (milestone M1): it also refuses a head branch under the repository's agent prefix
# (claude/ on marketing, eng/ once the eng pack is installed), a fork, and any commit whose author
# or committer is not you (GitHub's web-flow committer passes).
# Rules, output and exit codes: scripts/owner_merge.py.
#
# Owner tool: run it on your own machine, with ROLE unset. It calls gh api only.
# Exit codes: 0 merged, or a dry run whose rules all hold; 1 refused (nothing merged); 2 usage
# error, refused environment, or a gh or GitHub error.
set -euo pipefail

if [ -n "${ROLE:-}" ] || [ -n "${CLAUDE_CODE_REMOTE:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then
  echo "owner_merge.sh: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set" >&2
  exit 2
fi
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/owner_merge.py" "$@"
