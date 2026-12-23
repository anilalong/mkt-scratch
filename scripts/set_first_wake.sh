#!/bin/bash
# scripts/set_first_wake.sh <YYYY-MM-DD> [agent ids...]
#
# Write first_wake for the given agents into control/trust.yaml on the control-state branch.
# Owner tool: run it on your own machine, with ROLE unset, after the Day 0 intake PR merges
# (and after any plan PR that wakes an agent for the first time).
#
# Without ids it reads them from .mkt/first-wake.txt (ids separated by spaces, commas or new
# lines; "#" starts a comment). An agent whose first_wake is already set keeps its date: the
# 8-week L0 clock starts once. To correct a date, edit control/trust.yaml on control-state by hand.
#
# It commits with git plumbing on top of control-state (or origin/control-state when that is
# ahead), never touches the working tree or the index, never pushes, and prints the push command.
set -euo pipefail

die() { echo "set_first_wake.sh: $*" >&2; exit 1; }

if [ -n "${ROLE:-}" ] || [ -n "${CLAUDE_CODE_REMOTE:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then
  die "owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set"
fi
[ $# -ge 1 ] || die "usage: scripts/set_first_wake.sh <YYYY-MM-DD> [agent ids...]"
day="$1"
shift

root="$(git rev-parse --show-toplevel 2>/dev/null)" || die "not inside a git repository"
cd "$root"

if [ $# -eq 0 ]; then
  idfile="$root/.mkt/first-wake.txt"
  [ -f "$idfile" ] || die "no agent ids given and .mkt/first-wake.txt does not exist"
  set -f
  # shellcheck disable=SC2046
  set -- $(sed -e 's/#.*$//' -e 's/,/ /g' "$idfile")
  set +f
  [ $# -gt 0 ] || die ".mkt/first-wake.txt lists no agent ids"
fi

local_ref="refs/heads/control-state"
remote_ref="refs/remotes/origin/control-state"
if git worktree list --porcelain | grep -x "branch $local_ref" >/dev/null; then
  die "control-state is checked out in a worktree; switch that worktree to another branch first"
fi
local_sha="$(git rev-parse --verify --quiet "$local_ref^{commit}" || true)"
remote_sha="$(git rev-parse --verify --quiet "$remote_ref^{commit}" || true)"
if [ -z "$local_sha" ] && [ -z "$remote_sha" ]; then
  die "no control-state branch; run scripts/init_control_state.sh first"
fi
base="$local_sha"
if [ -n "$remote_sha" ]; then
  if [ -z "$local_sha" ]; then
    base="$remote_sha"
  elif git merge-base --is-ancestor "$local_sha" "$remote_sha"; then
    base="$remote_sha"
  elif git merge-base --is-ancestor "$remote_sha" "$local_sha"; then
    base="$local_sha"
  else
    die "control-state and origin/control-state have diverged; reconcile them first"
  fi
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
git show "$base:control/trust.yaml" > "$tmp/trust.yaml" 2>/dev/null || die "control-state has no control/trust.yaml"

python3 -I - "$root" "$day" "$tmp/trust.yaml" "$tmp/new.yaml" "$tmp/changed.txt" "$@" <<'PY'
import datetime
import re
import sys

root, day, src, dst, changed_path = sys.argv[1:6]
ids = sys.argv[6:]
sys.path.insert(0, root + "/scripts")
from lib import miniyaml, spec  # noqa: E402


def fail(msg):
    print("set_first_wake.sh: " + msg, file=sys.stderr)
    sys.exit(1)


if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
    fail("the date must be YYYY-MM-DD")
try:
    datetime.date(*[int(x) for x in day.split("-")])
except ValueError:
    fail("not a calendar date: " + day)
bad = [i for i in ids if not re.match(r"^[a-z0-9_]+$", i)]
if bad:
    fail("not an agent id: " + ", ".join(bad))
known = set(spec.agent_ids(root))
unknown = [i for i in ids if i not in known]
if unknown:
    fail("not in design/spec.json: " + ", ".join(unknown))

with open(src, encoding="utf-8") as f:
    text = f.read()
try:
    before = miniyaml.loads(text)
except miniyaml.MiniYamlError as e:
    fail("control/trust.yaml does not parse: %s" % e)
rows = {a.get("id"): a for a in before.get("agents", []) if isinstance(a, dict)}
missing = [i for i in ids if i not in rows]
if missing:
    fail("control/trust.yaml has no row for: " + ", ".join(missing))

wanted = []
for i in ids:
    if i not in wanted:
        wanted.append(i)
to_set = [i for i in wanted if rows[i].get("first_wake", "") == ""]
kept = [i for i in wanted if rows[i].get("first_wake", "") != ""]

lines = text.split("\n")
current = None
for n, line in enumerate(lines):
    m = re.match(r"^(\s*)- id:\s*(.*)$", line)
    if m:
        current = miniyaml.loads("id: " + m.group(2))["id"]
        continue
    m = re.match(r"^(\s+)first_wake:", line)
    if m and current in to_set:
        lines[n] = m.group(1) + "first_wake: " + day
new_text = "\n".join(lines)

after = miniyaml.loads(new_text)
expect = dict(before)
expect["agents"] = [dict(a, first_wake=day) if a.get("id") in to_set else a for a in before["agents"]]
if after != expect:
    fail("internal check failed: the edit changed more than first_wake; nothing written")

with open(dst, "w", encoding="utf-8") as f:
    f.write(new_text)
with open(changed_path, "w", encoding="utf-8") as f:
    f.write(" ".join(to_set))
for i in kept:
    print("set_first_wake.sh: %s keeps first_wake %s" % (i, rows[i]["first_wake"]))
PY

changed="$(cat "$tmp/changed.txt")"
if [ -z "$changed" ]; then
  echo "No change: every agent given already has a first_wake date. Nothing committed."
  exit 0
fi

blob="$(git hash-object -w "$tmp/new.yaml")"
tree="$(GIT_INDEX_FILE="$tmp/index" sh -c 'git read-tree "$1" && git update-index --cacheinfo "100644,$2,control/trust.yaml" && git write-tree' sh "$base" "$blob")"
count="$(echo "$changed" | wc -w | tr -d ' ')"
commit="$(git commit-tree "$tree" -p "$base" -m "control-state: first_wake $day for $count agents" -m "$changed")"
git update-ref -m "set_first_wake" "$local_ref" "$commit" "$local_sha"

echo "Set first_wake $day for $count agents: $changed"
echo "Committed $commit on control-state (parent $base). Your working tree and index are unchanged."
echo "Next, push it:"
echo "  git push origin control-state"
echo "If you have not fetched since the last workflow write, run git fetch origin first and rerun."
