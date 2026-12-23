#!/bin/bash
# scripts/fill_guardrails.sh [--dry-run] [--intake FILE] [--guardrails FILE]
#
# Writes the threshold of each numeric guardrail row that derives from the two intake caps
# (memory/00-intake.md): g03 daily ad spend, g04 monthly spend, g22 agent token and tool spend,
# and "needs: memory/07 payback-proxy cap" on g01, g02 and g27. Every numeric row stays
# active: no; the 4 text rows, router: and expected: stay as they are. Prints a summary;
# --dry-run writes nothing; running it twice changes nothing. Formulas: scripts/fill_guardrails.py.
#
# Owner tool: run it on your own machine, with ROLE unset, then open an owner PR.
# Exit codes: 0 written, unchanged or dry run; 1 the intake is not complete; 2 error or
# refused environment.
set -euo pipefail

if [ -n "${ROLE:-}" ] || [ -n "${CLAUDE_CODE_REMOTE:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then
  echo "fill_guardrails.sh: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set" >&2
  exit 2
fi
here="$(cd "$(dirname "$0")" && pwd)"
exec python3 "$here/fill_guardrails.py" "$@"
