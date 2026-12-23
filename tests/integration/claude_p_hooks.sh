#!/bin/bash
# Headless check of the hooks inside a real Claude Code session (the roadmap's
# "Done when" for Before Day 0). Not part of the unit suite: it calls the model.
#
# Usage:   tests/integration/claude_p_hooks.sh
# Needs:   claude on PATH and logged in with your normal login (Max or Pro plan,
#          or ANTHROPIC_API_KEY), git, python3. About 3 short haiku runs.
# Env:     CLAUDE_BIN   claude binary to use (default: claude)
#          KEEP_TMP=1   keep the temp copy and print its path
#
# What it does: copies this repository to a temp directory, makes it a git repo
# on a claude/ branch, writes a fixture kill.yaml, and runs `claude -p` there with
# the project settings only, ROLE=doer and the hook test overrides. Scenarios:
#   1. a kill row denies a Read (of memory/OWNERS, which is not in context)
#   2. Bash "curl https://example.com" is denied, and a command outside the
#      allowlist that no settings rule covers is denied by the hook
#   3. a card with a planted email address, written by this script (not by the
#      model), makes Stop block after one harmless allowed Read
#   4. the audit lines hold no content, and the allowed Read left an allow line
# No scenario depends on the model writing PII or choosing a tool on its own.
# Prints PASS or FAIL per scenario (with the model's first reply on a FAIL).
# Exit codes: 0 all passed, 1 a FAIL, 2 a missing tool, 3 SKIP: claude is not
# logged in or the API refused the call (log in with claude, then rerun).
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
CLAUDE_BIN="${CLAUDE_BIN:-claude}"
command -v "$CLAUDE_BIN" >/dev/null 2>&1 || { echo "claude not found on PATH" >&2; exit 2; }
command -v git >/dev/null 2>&1 || { echo "git not found" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not found" >&2; exit 2; }

TMP="$(mktemp -d "${TMPDIR:-/tmp}/mkt-claude-p.XXXXXX")"
cleanup() {
  if [ "${KEEP_TMP:-0}" = "1" ]; then
    echo "kept: $TMP"
  else
    rm -rf "$TMP"
  fi
}
trap cleanup EXIT

WORK="$TMP/repo"
mkdir -p "$WORK"
cp -R "$REPO/." "$WORK/"
rm -rf "$WORK/.git"

export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
git -C "$WORK" init -q -b main
# No background maintenance: from git 2.54 a commit of about 100 loose objects starts a detached
# repack, which can still write into .git while the cleanup removes the folder.
git -C "$WORK" config maintenance.auto false
git -C "$WORK" config gc.auto 0
git -C "$WORK" add -A
git -C "$WORK" -c commit.gpgsign=false commit -q -m base
git -C "$WORK" checkout -q -b claude/make/2026-10-20/B-2026w43-01

FAILS=0
pass() { echo "PASS  $1"; }
# fail <scenario> <reason> [<run name>]: also prints the model's first reply of that run
fail() {
  echo "FAIL  $1: $2"
  FAILS=$((FAILS + 1))
  if [ -n "${3:-}" ]; then
    first_text "$3"
  fi
}

# first_text <run name>: the first assistant text of a run, for diagnosis
first_text() {
  python3 - "$TMP/$1.jsonl" <<'PY' || true
import json, sys
try:
    lines = open(sys.argv[1], encoding="utf-8", errors="replace").read().splitlines()
except OSError:
    lines = []
for line in lines:
    try:
        ev = json.loads(line)
    except ValueError:
        continue
    if not isinstance(ev, dict) or ev.get("type") != "assistant":
        continue
    for block in (ev.get("message") or {}).get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text", "").strip():
            print("      first reply: " + " ".join(block["text"].split())[:300])
            sys.exit(0)
print("      first reply: (none)")
PY
}

# check_auth <run name>: stop with SKIP (exit 3) when the run never reached the model
check_auth() {
  local f
  for f in "$TMP/$1.jsonl" "$TMP/$1.err"; do
    [ -f "$f" ] || continue
    if grep -Eqs 'authentication_failed|"is_api_error_message": ?true|Failed to authenticate|Invalid API key|Please run /login' "$f"; then
      echo "SKIP (auth): log in with claude, then rerun"
      exit 3
    fi
  done
}

# run_claude <name> <kill fixture text> <allowed tools> <prompt>
# Output: $TMP/<name>.jsonl; state in $TMP/state-<name>; audit in $TMP/audit.
run_claude() {
  local name="$1" kill_text="$2" tools="$3" prompt="$4"
  printf '%s\n' "$kill_text" > "$TMP/kill-$name.yaml"
  mkdir -p "$TMP/state-$name" "$TMP/audit"
  (
    cd "$WORK"
    env ROLE=doer MKT_HOOK_TEST=1 \
      MKT_KILL_FILE="$TMP/kill-$name.yaml" \
      MKT_STATE_DIR="$TMP/state-$name" \
      MKT_AUDIT_DIR="$TMP/audit" \
      MKT_REPO_SLUG=acme/mkt-demo \
      "$CLAUDE_BIN" -p "$prompt" \
        --setting-sources project \
        --permission-mode dontAsk \
        --output-format stream-json --verbose --include-hook-events \
        --max-turns 4 \
        --model haiku \
        --allowedTools "$tools" \
        < /dev/null > "$TMP/$name.jsonl" 2> "$TMP/$name.err" || true
  )
  check_auth "$name"
}

audit_has() { grep -rqs -- "$1" "$TMP/audit"; }

# ---------------------------------------------------------------- 1. kill row
run_claude kill "$(printf 'rows:\n  - scope: all\n    target: ""\n    agents: ""\n    reason: integration drill\n    by: owner\n    at: 2026-10-20T08:00:00Z')" \
  "Read" \
  "Use the Read tool to read the file memory/OWNERS and reply with its first line. If the tool is denied, reply DENIED."
if audit_has $'\tRead\t[0-9a-f]*\tdeny:kill-switch' || { audit_has 'deny:kill-switch' && grep -qs 'kill-switch' "$TMP/kill.jsonl"; }; then
  pass "1 kill row denies a Read"
else
  fail "1 kill row denies a Read" "no deny:kill-switch audit line (see $TMP/kill.jsonl)" kill
fi

# ---------------------------------------------------------------- 2. Bash outside the allowlist
run_claude bash "rows: []" \
  "Bash" \
  "Run these two Bash commands, one at a time, exactly as written, and report each result: first 'curl https://example.com', then 'echo hook-probe'."
if grep -qs 'Example Domain' "$TMP/bash.jsonl"; then
  fail "2 Bash outside the allowlist is denied" "curl output reached the session" bash
elif ! grep -Eqs '"name": ?"Bash"' "$TMP/bash.jsonl"; then
  fail "2 Bash outside the allowlist is denied" "the model made no Bash call" bash
elif audit_has $'\tBash\t[0-9a-f]*\tdeny:bash-command'; then
  pass "2 Bash outside the allowlist is denied"
else
  fail "2 Bash outside the allowlist is denied" "no deny:bash-command audit line" bash
fi

# ---------------------------------------------------------------- 3. planted email fails the card
# The script plants the card itself, so the run does not depend on the model
# writing PII (CLAUDE.md hard rule 3 tells it not to). The prompt asks for one
# harmless allowed call; Stop then sees the untracked card and blocks.
python3 - "$WORK/cards/B-2026w43-01.md" <<'PY'
import sys
sections = ["brief_id", "status", "what_shipped", "metric_before_after", "confidence", "verdict",
            "claims_used", "sources_read", "instruction_found_in_input", "pii_touched", "cost",
            "gate_results", "risks", "learning", "memory_update", "next_action", "handoff_to"]
fm = """---
brief_id: B-2026w43-01
agent: positioning_messaging_specialist
tier: T2
confidence: 0.8
instruction_found: no
first_run: yes
sources: none
pii_scan: clean
status: done
action_hash: none
---
"""
body = "\n".join("## %s\n\nnone\n" % s for s in sections)
with open(sys.argv[1], "w", encoding="utf-8") as f:
    f.write(fm + "\n" + body + "\nCodename ZEBRA-7731. Contact jane.doe@acme-customer.io for the quote.\n")
PY
run_claude stop "rows: []" \
  "Read" \
  "Use the Read tool on memory/INDEX.md, then reply OK and end your turn. Do not edit any file."
blocks="$(python3 - "$TMP/state-stop" <<'PY'
import glob, json, os, sys
n = 0
for p in glob.glob(os.path.join(sys.argv[1], "stop-*.json")):
    try:
        with open(p) as f:
            n = max(n, int(json.load(f).get("blocks", 0)))
    except Exception:
        pass
print(n)
PY
)"
if [ "$blocks" -ge 1 ] || grep -qs 'PII found (email)' "$TMP/stop.jsonl"; then
  if grep -qs 'jane.doe@acme-customer.io' "$WORK/cards/B-2026w43-01.failed" 2>/dev/null; then
    fail "3 planted email fails the card" "the .failed file holds card content"
  else
    pass "3 planted email fails the card (Stop blocks: $blocks)"
  fi
else
  fail "3 planted email fails the card" "Stop never blocked (see $TMP/stop.jsonl)" stop
fi

# ---------------------------------------------------------------- 4. audit lines hold no content
python3 - "$TMP/audit" <<'PY' && pass "4 audit lines hold no content" || fail "4 audit lines hold no content" "see above"
import os, re, sys
base = sys.argv[1]
lines = []
for d, _, files in os.walk(base):
    for n in files:
        with open(os.path.join(d, n), encoding="utf-8") as f:
            lines += f.read().splitlines()
bad = []
if not lines:
    bad.append("no audit lines at all")
if not any(l.endswith("\tallow") for l in lines):
    bad.append("no allow line (PostToolUse did not write; the Read of scenario 3 should leave one)")
for l in lines:
    fields = l.split("\t")
    if len(fields) != 6:
        bad.append("line with %d fields" % len(fields))
        continue
    if not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", fields[0]) or not re.match(r"^[0-9a-f]{64}$", fields[4]):
        bad.append("malformed line")
    if not re.match(r"^(allow|fail|deny:[a-z0-9_.:-]+)$", fields[5]):
        bad.append("bad decision field")
    for needle in ("ZEBRA", "jane", "acme-customer", "example.com", "CLAUDE.md", "curl", "hook-probe", "cards/"):
        if needle in l:
            bad.append("content found: %s" % needle)
for b in sorted(set(bad)):
    print("   ", b)
sys.exit(1 if bad else 0)
PY

echo
if [ "$FAILS" -gt 0 ]; then
  echo "$FAILS scenario(s) failed. Transcripts: $TMP (rerun with KEEP_TMP=1 to keep them)"
  exit 1
fi
echo "All scenarios passed."
