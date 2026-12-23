#!/bin/bash
# scripts/fill_mandate.sh [--dry-run] [--envelopes] [--set PATH=VALUE ...] [--ask asks/<ask_id>.md] [--root DIR]
#
# Writes policy/mandate.yaml (docs/CONTRACTS.md section 29) in its one form:
#   --envelopes         each department's envelope of paid spend and agent cost, from the two caps of
#                       memory/00-intake.md and the agents awake in memory/enable-list.yaml
#   --set PATH=VALUE    one value, such as departments.marketing.mode=B or delegation.plan=L1
#   --ask FILE          the change an ask states, after you read it: your run is the approval
#   (none of the three) the file as it is, in the form the tools write
# It refuses a result that mandate-check would fail: the form, the intake caps, the caps of the spec,
# the lane registry. Prints each value that changes; --dry-run writes nothing; a second run changes
# nothing. Rules and formulas: scripts/fill_mandate.py.
#
# Owner tool: run it on your own machine, with ROLE unset, then open an owner PR. The mandate
# changes only by your own pull request.
# Exit codes: 0 written, unchanged or dry run; 1 refused; 2 error or refused environment.
set -euo pipefail

if [ -n "${ROLE:-}" ] || [ -n "${CLAUDE_CODE_REMOTE:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then
  echo "fill_mandate.sh: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set" >&2
  exit 2
fi
here="$(cd "$(dirname "$0")" && pwd)"
exec python3 "$here/fill_mandate.py" "$@"
