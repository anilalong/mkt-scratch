#!/bin/bash
# scripts/template_sync.sh [--template REF|DIR] [--date YYYY-MM-DD] [--dry-run]
#
# The monthly template sync, one way: from the template's main into this product repository.
# Run it in a clone of the product repository, on main, with a clean working tree. It writes the
# changes of the template-owned paths as one commit on a new branch template-sync/<date> and
# switches to it; it never pushes and never calls gh. memory/, plan/, briefs/, cards/, drafts/,
# actions/, inputs/, ledger/, design/agent-models.json and policy/lanes.yaml are never synced;
# .claude/agents/, agents-dormant/ and policy/scopes.yaml are regenerated afterwards with
# scripts/gen_agents.sh; guardrails.yaml and CLAUDE.md keep this product's values; COMPAT.md keeps
# every line of this product's and gains the template's rows and items it lacks. It prints the
# next steps. Rules and exit codes: scripts/template_sync.py; your steps: runbooks/template-sync.md.
#
# scripts/template_sync.sh --pack ID [--template REF|DIR] [--date YYYY-MM-DD] [--dry-run] syncs one
# department pack (packs/ID/ in the template, such as eng) into another repository instead: only the
# paths of the pack's install map, on a branch template-sync/ID-<date>. The first run is the install.
#
# Owner tool: run it on your own machine, with ROLE unset.
# Exit codes: 0 written, dry run or nothing to sync; 1 refused (uncommitted changes, not on main,
# main behind origin/main, the branch exists, the source is a product); 2 error or refused
# environment.
set -euo pipefail

if [ -n "${ROLE:-}" ] || [ -n "${CLAUDE_CODE_REMOTE:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then
  echo "template_sync.sh: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set" >&2
  exit 2
fi
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$here/template_sync.py" "$@"
