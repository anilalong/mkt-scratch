#!/bin/bash
# scripts/init_control_state.sh
#
# Create the orphan branch control-state from the committed control-state-layout/ folder.
# Owner tool: run it once per product repository, on your own machine, with ROLE unset.
#
# It uses git plumbing only (commit-tree and update-ref on the tree HEAD:control-state-layout),
# so the working tree, the index and the current branch stay untouched. It never pushes; it
# prints the push command. It refuses when control-state already exists, locally or on origin.
#
# Usage: scripts/init_control_state.sh
set -euo pipefail

die() { echo "init_control_state.sh: $*" >&2; exit 1; }

if [ -n "${ROLE:-}" ] || [ -n "${CLAUDE_CODE_REMOTE:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then
  die "owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set"
fi
[ $# -eq 0 ] || die "usage: scripts/init_control_state.sh (no arguments)"

root="$(git rev-parse --show-toplevel 2>/dev/null)" || die "not inside a git repository"
cd "$root"

branch="control-state"
if git show-ref --verify --quiet "refs/heads/$branch"; then
  die "branch $branch already exists; it is created once per repository. Nothing changed."
fi
if git show-ref --verify --quiet "refs/remotes/origin/$branch"; then
  die "origin/$branch already exists; use it: git branch $branch origin/$branch. Nothing changed."
fi

head="$(git rev-parse --verify --quiet 'HEAD^{commit}')" || die "no commit yet: commit control-state-layout/ first"
tree="$(git rev-parse --verify --quiet "HEAD:control-state-layout")" || die "HEAD has no control-state-layout/ folder"
[ "$(git cat-file -t "$tree")" = "tree" ] || die "control-state-layout is not a folder at HEAD"

if [ -n "$(git status --porcelain -- control-state-layout)" ]; then
  die "control-state-layout/ has uncommitted changes; commit them first so the branch matches main"
fi

# Check the seed before it becomes the branch: kill.yaml empty, trust.yaml lists every agent of
# design/spec.json, state.json has the contract keys.
python3 -I - "$root" <<'PY'
import json
import subprocess
import sys

root = sys.argv[1]
sys.path.insert(0, root + "/scripts")
from lib import miniyaml, spec  # noqa: E402


def show(path):
    return subprocess.run(["git", "show", "HEAD:control-state-layout/" + path],
                          capture_output=True, text=True, check=True).stdout


errors = []
try:
    kill = miniyaml.loads(show("control/kill.yaml"))
    if kill.get("rows") != []:
        errors.append("control/kill.yaml must be 'rows: []' in the seed")
except (subprocess.CalledProcessError, miniyaml.MiniYamlError) as e:
    errors.append("control/kill.yaml: %s" % e)
try:
    trust = miniyaml.loads(show("control/trust.yaml"))
    ids = [a.get("id") for a in trust.get("agents", []) if isinstance(a, dict)]
    if sorted(ids) != sorted(spec.agent_ids(root)):
        errors.append("control/trust.yaml must list each agent of design/spec.json once")
except (subprocess.CalledProcessError, miniyaml.MiniYamlError) as e:
    errors.append("control/trust.yaml: %s" % e)
try:
    state = json.loads(show("control/state.json"))
    for k in ("freezes", "takedowns", "pause_72h", "last_owner_action", "runs"):
        if k not in state:
            errors.append("control/state.json lacks key %s" % k)
except (subprocess.CalledProcessError, ValueError) as e:
    errors.append("control/state.json: %s" % e)
for e in errors:
    print("init_control_state.sh: " + e, file=sys.stderr)
sys.exit(1 if errors else 0)
PY

short="$(git rev-parse --short "$head")"
commit="$(git commit-tree "$tree" -m "control-state: initial layout from control-state-layout/ at $short")"
# The empty old value makes update-ref fail if the branch appeared in the meantime.
git update-ref -m "init_control_state" "refs/heads/$branch" "$commit" ""

echo "Created branch $branch at $commit, an orphan commit holding control-state-layout/ from $short."
echo "Your working tree, index and current branch are unchanged."
echo "Next, push it once:"
echo "  git push origin $branch"
echo "Then add the control-state ruleset (runbooks/day0.md)."
