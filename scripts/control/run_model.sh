#!/bin/bash
# scripts/control/run_model.sh: the model step of a control job (docs/CONTRACTS.md section 16.3, step 4).
#
# Usage:
#   scripts/control/run_model.sh --name <name> --max-turns <n> --max-budget-usd <usd> [--timeout-seconds <s>]
#
# Reads the rendered prompt .mkt/control/prompt.md and runs, from the repository root:
#
#   claude -p --setting-sources project --permission-mode dontAsk
#          --allowedTools "Read,Grep,Glob,Agent,Write" --model "$MKT_CONTROL_MODEL"
#          --max-turns <n> --max-budget-usd <usd> --output-format json   < .mkt/control/prompt.md
#
# with ROLE=control, CLAUDE_CODE_DISABLE_AUTO_MEMORY=1, CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1 and
# CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1 (the control prompts wait for each subagent; COMPAT.md item 233).
# Every other inherited CLAUDE_CODE_* variable (CLAUDE_CODE_SIMPLE and the like can switch off
# hooks), CLAUDECODE, CLAUDE_PROJECT_DIR and the hook test overrides (MKT_HOOK_TEST, MKT_KILL_FILE,
# MKT_STATE_DIR, MKT_AUDIT_DIR, MKT_NOW, MKT_REPO_SLUG) are removed. ANTHROPIC_API_KEY and the
# read-only GH_TOKEN come from the caller's environment and pass through.
#
# The claude binary: $CLAUDE_BIN when set (tests; under GITHUB_ACTIONS it must still report the
# pinned version), else `claude` on PATH when it reports $MKT_CLAUDE_VERSION (default 2.1.296),
# else `npm install --global @anthropic-ai/claude-code@VERSION`.
# $MKT_CONTROL_MODEL defaults to sonnet. $MKT_CONTROL_TIMEOUT_SECONDS (or --timeout-seconds,
# default 900) stops the run with TERM, then KILL 10 seconds later; keep it under the job's
# timeout-minutes so the artifact still uploads.
#
# Hard ceilings (docs/CONTRACTS.md 16.2; scripts/control/limits.py clamps the repository
# variables to the same values): at most 60 turns, 5.00 USD and 2700 seconds (45 minutes).
# A value above a ceiling is a setup error, never clamped here.
#
# Before the run it deletes any old .mkt/control/<name>.json and run.json. After the run it
# removes symlinks under .mkt/control/ and writes .mkt/control/run.json: exit code, timeout,
# whether the verdict file exists, and the result metadata (subtype, is_error, num_turns,
# total_cost_usd, duration_ms, session_id). The model's final text is never stored or printed.
#
# Exit status: 0 whenever the model ran, even when it failed, timed out or wrote no verdict (the
# verdict validator fails closed later). 2 only on a setup error: bad arguments, no prompt, no
# ANTHROPIC_API_KEY, no claude at the pinned version.
#
# Packs (docs/CONTRACTS.md section 26): the repository root comes from lib/pack.py next to this
# core (scripts/control gives the repository, eng/core/control the folder above eng/). A copy of
# this file without lib/pack.py beside its folder uses the folder two levels up.
#
# All logic sits in functions and the last line calls main and exits, so an edit to this file
# while it runs cannot change what runs. After the model starts, only inline code runs.
set -u

DEFAULT_VERSION="2.1.296"
DEFAULT_MODEL="sonnet"
DEFAULT_TIMEOUT=900
ALLOWED_TOOLS="Read,Grep,Glob,Agent,Write"
MAX_TURNS_CEILING=60
MAX_BUDGET_CEILING=5
MAX_TIMEOUT_CEILING=2700

setup_error() {
  echo "run_model.sh: setup error: $*" >&2
  exit 2
}

valid_name() {
  case "$1" in
    "" | [!a-z]* | *[!a-z0-9-]*) return 1 ;;
  esac
  [ "${#1}" -le 41 ]
}

valid_int() {
  case "$1" in
    "" | *[!0-9]*) return 1 ;;
  esac
  [ "${#1}" -le 6 ] && [ "$1" -ge "$2" ] && [ "$1" -le "$3" ]
}

valid_usd() {
  case "$1" in
    "" | .* | *. | *.*.* | *[!0-9.]*) return 1 ;;
  esac
  case "$1" in
    *[1-9]*) ;;
    *) return 1 ;;
  esac
  [ "${#1}" -le 8 ]
}

# A valid amount (valid_usd) at or below MAX_BUDGET_CEILING whole dollars.
usd_within_ceiling() {
  local whole="${1%%.*}" frac=""
  case "$1" in
    *.*) frac="${1#*.}" ;;
  esac
  [ "$whole" -lt "$MAX_BUDGET_CEILING" ] && return 0
  [ "$whole" -gt "$MAX_BUDGET_CEILING" ] && return 1
  case "$frac" in
    *[!0]*) return 1 ;;
  esac
  return 0
}

valid_version() {
  local dots
  case "$1" in
    "" | .* | *. | *..* | *[!0-9.]*) return 1 ;;
  esac
  dots="${1//[!.]/}"
  [ "${#dots}" -eq 2 ]
}

valid_model() {
  case "$1" in
    "" | -* | *[!A-Za-z0-9._:-]*) return 1 ;;
  esac
  [ "${#1}" -le 80 ]
}

# The repository root of this core: the pack's answer when lib/pack.py is there, else two up.
repo_root() {
  local here="$1" r
  if [ -f "$here/../lib/pack.py" ]; then
    r="$(python3 -I "$here/../lib/pack.py" get repo_root)" || return 1
    [ -n "$r" ] && [ -d "$r" ] || return 1
    (cd "$r" && pwd)
    return
  fi
  (cd "$here/../.." && pwd)
}

claude_version() {
  DISABLE_AUTOUPDATER=1 "$1" --version 2>/dev/null </dev/null | head -n 1 | awk '{print $1}'
}

# Run in the subshell that execs claude: drop inherited host variables, then set the contract ones.
scrub_env() {
  local v
  for v in $(env | sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p'); do
    case "$v" in
      CLAUDE_CODE_* | CLAUDECODE | CLAUDE_PROJECT_DIR | MKT_HOOK_TEST | MKT_KILL_FILE | MKT_STATE_DIR \
        | MKT_AUDIT_DIR | MKT_NOW | MKT_REPO_SLUG)
        unset "$v" ;;
    esac
  done
  export ROLE=control
  export CLAUDE_CODE_DISABLE_AUTO_MEMORY=1
  export CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1
  export CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1
  export DISABLE_AUTOUPDATER=1
}

find_claude() {
  local version="$1" found have
  if [ -n "${CLAUDE_BIN:-}" ]; then
    if [ ! -f "$CLAUDE_BIN" ] || [ ! -x "$CLAUDE_BIN" ]; then
      setup_error "CLAUDE_BIN is not an executable file"
    fi
    CLAUDE="$CLAUDE_BIN"
    CLAUDE_REPORTED="$(claude_version "$CLAUDE")"
    # In Actions the pin holds even for an explicit binary.
    if [ -n "${GITHUB_ACTIONS:-}" ] && [ "$CLAUDE_REPORTED" != "$version" ]; then
      setup_error "CLAUDE_BIN reports version ${CLAUDE_REPORTED:-unknown}, expected $version"
    fi
    return 0
  fi
  found="$(command -v claude 2>/dev/null || true)"
  have=""
  if [ -n "$found" ]; then
    have="$(claude_version "$found")"
  fi
  if [ "$have" != "$version" ]; then
    command -v npm >/dev/null 2>&1 || setup_error "npm is not installed and no claude $version is on PATH"
    echo "run_model.sh: installing @anthropic-ai/claude-code@$version"
    npm install --global --no-audit --no-fund --loglevel=error "@anthropic-ai/claude-code@$version" >&2 \
      || setup_error "npm could not install @anthropic-ai/claude-code@$version"
    hash -r 2>/dev/null || true
    found="$(command -v claude 2>/dev/null || true)"
    [ -n "$found" ] || setup_error "claude is not on PATH after the install"
    have="$(claude_version "$found")"
    [ "$have" = "$version" ] || setup_error "claude reports version ${have:-unknown}, expected $version"
  fi
  CLAUDE="$found"
  CLAUDE_REPORTED="$have"
}

main() {
  local name="" turns="" budget="" timeout="${MKT_CONTROL_TIMEOUT_SECONDS:-$DEFAULT_TIMEOUT}"
  while [ $# -gt 0 ]; do
    case "$1" in
      --name | --max-turns | --max-budget-usd | --timeout-seconds)
        [ $# -ge 2 ] || setup_error "$1 needs a value"
        case "$1" in
          --name) name="$2" ;;
          --max-turns) turns="$2" ;;
          --max-budget-usd) budget="$2" ;;
          --timeout-seconds) timeout="$2" ;;
        esac
        shift 2
        ;;
      *) setup_error "unknown argument (usage: --name N --max-turns N --max-budget-usd X [--timeout-seconds S])" ;;
    esac
  done
  valid_name "$name" || setup_error "--name must be lowercase letters, digits and dashes"
  valid_int "$turns" 1 "$MAX_TURNS_CEILING" || setup_error "--max-turns must be a whole number from 1 to $MAX_TURNS_CEILING"
  valid_usd "$budget" || setup_error "--max-budget-usd must be a positive amount such as 1.50"
  usd_within_ceiling "$budget" || setup_error "--max-budget-usd must be at most $MAX_BUDGET_CEILING.00"
  valid_int "$timeout" 1 "$MAX_TIMEOUT_CEILING" || setup_error "the timeout must be 1 to $MAX_TIMEOUT_CEILING seconds"
  local version="${MKT_CLAUDE_VERSION:-$DEFAULT_VERSION}"
  local model="${MKT_CONTROL_MODEL:-$DEFAULT_MODEL}"
  valid_version "$version" || setup_error "MKT_CLAUDE_VERSION must look like 2.1.296"
  valid_model "$model" || setup_error "MKT_CONTROL_MODEL is not a model name"
  [ -n "${ANTHROPIC_API_KEY:-}" ] || setup_error "ANTHROPIC_API_KEY is not set"
  if [ -z "${GH_TOKEN:-}" ]; then
    echo "run_model.sh: warning: GH_TOKEN is not set; the kill-switch hook cannot read control/kill.yaml and will deny every tool call" >&2
  fi
  command -v python3 >/dev/null 2>&1 || setup_error "python3 is not installed"

  local here root out_dir prompt verdict run_json
  here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || setup_error "cannot find the script directory"
  root="$(repo_root "$here")" || setup_error "cannot find the repository root"
  out_dir="$root/.mkt/control"
  prompt="$out_dir/prompt.md"
  verdict="$out_dir/$name.json"
  run_json="$out_dir/run.json"
  [ -f "$prompt" ] && [ ! -L "$prompt" ] && [ -s "$prompt" ] || setup_error ".mkt/control/prompt.md is missing or empty"
  [ ! -d "$verdict" ] || setup_error ".mkt/control/$name.json is a directory"
  rm -f "$verdict" "$run_json" || setup_error "cannot remove an old verdict or run file"

  CLAUDE=""
  CLAUDE_REPORTED=""
  find_claude "$version"

  local tmp
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/mkt-control.XXXXXX")" || setup_error "mktemp failed"
  # shellcheck disable=SC2064
  trap "rm -rf '$tmp'" EXIT
  git -C "$root" status --porcelain --untracked-files=all >"$tmp/before.txt" 2>/dev/null || : >"$tmp/before.txt"

  local started start_s
  started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  start_s="$(date +%s)"
  echo "run_model.sh: running $name with claude ${CLAUDE_REPORTED:-unknown}, model $model, max $turns turns, max $budget USD, timeout ${timeout}s"

  (
    scrub_env
    cd "$root" || exit 97
    exec "$CLAUDE" -p --setting-sources project --permission-mode dontAsk \
      --allowedTools "$ALLOWED_TOOLS" --model "$model" --max-turns "$turns" \
      --max-budget-usd "$budget" --output-format json
  ) <"$prompt" >"$tmp/out.json" 2>"$tmp/err.txt" &
  local pid=$!

  (
    sp=""
    trap 'if [ -n "$sp" ]; then kill "$sp" 2>/dev/null; fi; exit 0' TERM
    sleep "$timeout" &
    sp=$!
    wait "$sp" || exit 0
    : >"$tmp/timed_out"
    kill -TERM "$pid" 2>/dev/null
    sleep 10 &
    sp=$!
    wait "$sp"
    kill -KILL "$pid" 2>/dev/null
  ) >/dev/null 2>&1 &
  local wd=$!

  local rc=0
  wait "$pid" || rc=$?
  kill -TERM "$wd" 2>/dev/null
  wait "$wd" 2>/dev/null

  local timed_out="no"
  [ -f "$tmp/timed_out" ] && timed_out="yes"
  local duration=$(( $(date +%s) - start_s ))
  find "$out_dir" -type l -exec rm -f {} + 2>/dev/null
  git -C "$root" status --porcelain --untracked-files=all >"$tmp/after.txt" 2>/dev/null || : >"$tmp/after.txt"

  if ! python3 -I - "$tmp/out.json" "$run_json" "$verdict" "$name" "${CLAUDE_REPORTED:-}" "$model" "$turns" \
    "$budget" "$timeout" "$rc" "$timed_out" "$started" "$duration" "$tmp/before.txt" "$tmp/after.txt" <<'PY'
import json
import os
import sys

(out_path, run_path, verdict_path, name, version, model, turns, budget, timeout, rc, timed_out,
 started, duration, before_path, after_path) = sys.argv[1:16]


def values(text):
    dec = json.JSONDecoder()
    out, i, n = [], 0, len(text)
    while i < n:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        try:
            v, i = dec.raw_decode(text, i)
        except ValueError:
            nl = text.find("\n", i)
            if nl < 0:
                break
            i = nl + 1
            continue
        out.append(v)
    return out


result = None
try:
    with open(out_path, encoding="utf-8", errors="replace") as f:
        objs = [v for v in values(f.read()) if isinstance(v, dict)]
    pick = [v for v in objs if v.get("type") == "result"] or objs
    if pick:
        r = pick[-1]
        result = {}
        for key, kinds in (("subtype", str), ("is_error", bool), ("num_turns", int),
                           ("total_cost_usd", (int, float)), ("duration_ms", int), ("session_id", str)):
            v = r.get(key)
            if isinstance(v, kinds) and not (kinds is int and isinstance(v, bool)):
                result[key] = v if not isinstance(v, str) else v[:120]
except OSError:
    result = None


def lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return set(l.rstrip("\n") for l in f if l.strip())
    except OSError:
        return set()


changes = sorted(lines(after_path) - lines(before_path))[:50]
present = os.path.isfile(verdict_path) and not os.path.islink(verdict_path)
run = {
    "name": name,
    "started_at": started,
    "duration_seconds": int(duration),
    "claude_version": version,
    "model": model,
    "max_turns": int(turns),
    "max_budget_usd": budget,
    "timeout_seconds": int(timeout),
    "exit_code": int(rc),
    "timed_out": timed_out == "yes",
    "verdict_file": ".mkt/control/%s.json" % name,
    "verdict_present": present,
    "result": result,
    "worktree_changes": changes,
}
tmp = run_path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(run, f, indent=2)
    f.write("\n")
os.replace(tmp, run_path)
r = result or {}
print("run_model.sh: exit=%s timed_out=%s verdict=%s subtype=%s turns=%s cost_usd=%s worktree_changes=%d" % (
    rc, timed_out, "present" if present else "MISSING", r.get("subtype", "?"), r.get("num_turns", "?"),
    r.get("total_cost_usd", "?"), len(changes)))
PY
  then
    echo "run_model.sh: warning: could not write .mkt/control/run.json" >&2
  fi

  if [ -s "$tmp/err.txt" ]; then
    echo "run_model.sh: last lines of claude's stderr:"
    tail -n 40 "$tmp/err.txt" | cut -c 1-300 | sed 's/^/  claude: /'
  fi
  return 0
}

main "$@"; exit $?
