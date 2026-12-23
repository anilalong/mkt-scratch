#!/bin/bash
# scripts/usage_report.sh --plan pro|max5x|max20x [options]
#
# Week-4 decision inputs from ledger/usage.md: per routine and model, weekly totals as a share
# of the weekly window, the stop rule, the Friday workspace spend, and one recommendation line
# (Pro or Max; sonnet everywhere or the mixed model option). Prints a Markdown block for the
# body of the week-4 decision PR. Thresholds and options: scripts/usage_report.py.
#
# Owner tool: run it on your own machine, with ROLE unset. It reads and prints; it writes nothing.
# Exit codes: 0 with a recommendation, 1 without one (fewer than 10 runs or 14 days of
# readings), 2 usage error or refused environment.
set -euo pipefail

if [ -n "${ROLE:-}" ] || [ -n "${CLAUDE_CODE_REMOTE:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then
  echo "usage_report.sh: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set" >&2
  exit 2
fi
here="$(cd "$(dirname "$0")" && pwd)"
exec python3 "$here/usage_report.py" "$@"
