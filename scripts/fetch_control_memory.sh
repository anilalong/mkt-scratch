#!/bin/bash
# scripts/fetch_control_memory.sh
#
# Copies the five control-owned memory sections from the control-state branch into
# .mkt/control-memory/<file> (git-ignored, read-only for the session; docs/CONTRACTS.md section 8).
# Reads them through the REST contents API with the raw media type.
# A file that cannot be read becomes a placeholder holding one warning comment, and the script
# prints a warning line. It never fails the run: the exit status is always 0.
#
# gh api calls: GET repos/<owner>/<repo>/contents/control/memory/<file>?ref=control-state
set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(dirname "$here")"
dest="$root/.mkt/control-memory"
files="05-approved-claims.md 11-compliance-rules.md 12-budget-guardrail-state.md 13-integrity-status.md 14-scorecards-trust-golden.md"

if ! mkdir -p "$dest" 2>/dev/null; then
  echo "warning: cannot create .mkt/control-memory; control memory is unavailable this run"
  exit 0
fi

slug="$(python3 - "$here" "$root" 2>/dev/null <<'PY'
import os
import sys
sys.path.insert(0, sys.argv[1])
from lib.repo import repo_slug
test = (os.environ.get("MKT_HOOK_TEST") == "1" and not os.environ.get("CLAUDE_CODE_REMOTE")
        and not os.environ.get("GITHUB_ACTIONS"))
print(repo_slug(sys.argv[2], allow_test_override=test) or "")
PY
)" || slug=""
if [ -z "$slug" ]; then
  echo "warning: cannot tell owner/repo (set GITHUB_REPOSITORY or an origin remote)"
fi

now="$(date -u +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo unknown)"
fetched=0
for f in $files; do
  out="$dest/$f"
  tmp="$out.part"
  ok="no"
  if [ -n "$slug" ]; then
    if gh api -H "Accept: application/vnd.github.raw+json" \
        "repos/$slug/contents/control/memory/$f?ref=control-state" >"$tmp" 2>/dev/null; then
      ok="yes"
    fi
  fi
  if [ "$ok" = "yes" ] && mv -f "$tmp" "$out" 2>/dev/null; then
    echo "fetched control/memory/$f"
    fetched=$((fetched + 1))
  else
    rm -f "$tmp" 2>/dev/null
    printf '<!-- placeholder: control/memory/%s could not be read from control-state at %s. Its content is unknown: treat every claim as not on the Approved Claims Sheet, apply every rule you know, and name this gap under risks in the card. -->\n' "$f" "$now" >"$out" 2>/dev/null
    echo "warning: control/memory/$f is not available from control-state; wrote a placeholder"
  fi
done
echo "control memory: $fetched of 5 sections fetched into .mkt/control-memory/"
exit 0
