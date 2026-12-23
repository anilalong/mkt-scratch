#!/bin/bash
# Entry point for every Claude Code hook in this repository.
#
#   bash "${CLAUDE_PROJECT_DIR}/.claude/hooks/hooks.sh" <PreToolUse|PostToolUse|PostToolUseFailure|Stop|ConfigChange>
#
# Runs hooks.py with python3 (see docs/CONTRACTS.md section 9). Rules here:
# - python3 missing: PreToolUse denies with rule no-python; other events exit 0.
# - owner-local role (your own machine): exit 0, nothing runs, nothing is written.
# - doer and control: hooks.py decides. If it crashes or exits with anything but
#   0 or 2, PreToolUse and ConfigChange block with exit 2, so a failure is never
#   an allow. Stop, PostToolUse and PostToolUseFailure then exit 0, so a broken
#   hook cannot loop.
#
# No "set -e" on purpose: this script must choose its own exit code.
set -uo pipefail

event="${1:-}"
case "${BASH_SOURCE[0]}" in
  */*) here="${BASH_SOURCE[0]%/*}" ;;
  *) here="." ;;
esac

# Effective role, docs/CONTRACTS.md section 1 (hooks.py computes the same).
role="owner-local"
case "${ROLE:-}" in
  doer|control) role="$ROLE" ;;
  *)
    if [ -n "${CLAUDE_CODE_REMOTE+set}" ] || [ -n "${GITHUB_ACTIONS+set}" ]; then
      role="doer"
    fi
    ;;
esac

py="$(command -v python3 2>/dev/null || true)"
if [ -z "$py" ]; then
  if [ "$event" = "PreToolUse" ]; then
    printf '%s\n' '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"no-python: python3 is missing, so the hooks cannot check this call"}}'
  fi
  exit 0
fi

if [ "$role" = "owner-local" ]; then
  exit 0
fi

# -B: write no __pycache__ into the repository. The code repository does not ignore __pycache__/, so
# the hooks' own bytecode under eng/core/ would show as untracked owner paths that git add -A then stages.
"$py" -I -B "$here/hooks.py" "$event"
rc=$?

case "$event" in
  PreToolUse|ConfigChange)
    if [ "$rc" -eq 0 ] || [ "$rc" -eq 2 ]; then
      exit "$rc"
    fi
    echo "hook-error: hooks.py exited with status $rc; blocked" >&2
    exit 2
    ;;
  *)
    exit 0
    ;;
esac
