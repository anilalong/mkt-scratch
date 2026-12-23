#!/bin/bash
# scripts/open_pr.sh --branch <claude/...> --title <title> --body-file <path> [--label <label>]... [--draft]
#
# Opens a pull request from a claude/ branch into main through the REST API (cloud sessions
# block gh pr), then adds the labels. Prints the PR URL on stdout.
# Idempotent: when a PR for that head already exists (open or closed), it prints that PR's URL,
# re-adds the labels to an open one, and exits 0. One PR per idempotency key.
# A body file that starts with front matter (a result card) gets the front matter shown as a
# yaml code block, so GitHub does not render it as a heading.
# Labels: only the ones a doer may set (docs/CONTRACTS.md section 11, the same list as
# DOER_LABELS in scripts/lib/ghapi_policy.py): T2, T3, friday-batch, memory, plan,
# duplicate, report, directive. promotion, gate, overturned, page, stale and integrity are the owner's and
# the control workflows'. The base is always main. Exit non-zero on an API error.
#
# gh api calls: GET pulls?head=..., POST pulls, POST issues/<n>/labels.
#
# Packs (docs/CONTRACTS.md section 26): the branch prefix and the labels a session may set come from
# the pack (lib/pack.py: branch_prefix, labels.doer); the values above are the marketing pack's.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

die() { echo "open_pr.sh: $*" >&2; exit 1; }
pack_get() { python3 -I "$here/lib/pack.py" get "$1"; }

root="$(pack_get repo_root)" || die "cannot read the pack settings"
core="$(pack_get core)" || die "cannot read the pack settings"
prefix="$(pack_get branch_prefix)" || die "cannot read the pack settings"
# The labels a session may set: the pack's labels.doer. The line below is the marketing pack's list
# (tests keep it equal to DOER_LABELS in lib/ghapi_policy.py); the pack's own list replaces it.
allowed_labels=" T2 T3 friday-batch memory plan duplicate report directive "
pack_labels="$(pack_get doer_labels)" || die "cannot read the pack settings"
allowed_labels=" $pack_labels "
# The session's mode: the value of the pack's mode variable (MKT_MODE), set by the cloud environment.
# A talk session opens one kind of pull request, a directive's, and no other session opens that kind
# (docs/CONTRACTS.md section 27.4).
mode_variable="$(pack_get mode_variable)" || die "cannot read the pack settings"
mode=""
if [ -n "$mode_variable" ]; then mode="${!mode_variable:-}"; fi

usage() {
  echo "usage: $core/open_pr.sh --branch <$prefix...> --title <title> --body-file <path> [--label <label>]... [--draft]" >&2
  exit 2
}

branch=""
title=""
body_file=""
draft="no"
labels=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --branch) [ "$#" -ge 2 ] || usage; branch="$2"; shift 2 ;;
    --title) [ "$#" -ge 2 ] || usage; title="$2"; shift 2 ;;
    --body-file) [ "$#" -ge 2 ] || usage; body_file="$2"; shift 2 ;;
    --label) [ "$#" -ge 2 ] || usage; labels+=("$2"); shift 2 ;;
    --draft) draft="yes"; shift ;;
    -h|--help) usage ;;
    *) echo "open_pr.sh: unknown argument: $1" >&2; usage ;;
  esac
done
[ -n "$branch" ] && [ -n "$title" ] && [ -n "$body_file" ] || usage
case "$branch" in
  "$prefix"*) ;;
  *) die "the branch must start with $prefix" ;;
esac
branch_re="^${prefix}[A-Za-z0-9._/-]+\$"
[[ "$branch" =~ $branch_re ]] || die "the branch name has characters outside A-Z a-z 0-9 . _ / -"
for l in ${labels[@]+"${labels[@]}"}; do
  case "$l" in *" "*|"") die "label '$l' is not one a session may set (docs/CONTRACTS.md section 11)" ;; esac
  case "$allowed_labels" in
    *" $l "*) ;;
    *) die "label '$l' is not one a session may set (docs/CONTRACTS.md section 11)" ;;
  esac
done
talk_re="^${prefix}talk(-[a-z0-9]+)*/[0-9]{4}-[0-9]{2}-[0-9]{2}/[1-9][0-9]?\$"
has_directive="no"
for l in ${labels[@]+"${labels[@]}"}; do
  if [ "$l" = "directive" ]; then has_directive="yes"; fi
done
if [ "$mode" = "talk" ]; then
  [[ "$branch" =~ $talk_re ]] || die "a talk session opens a pull request only from ${prefix}<talk routine>/<date>/<n>"
  [ "$has_directive" = "yes" ] && [ "${#labels[@]}" -eq 1 ] \
    || die "a talk session opens a pull request with the label 'directive' and no other"
elif [ "$has_directive" = "yes" ]; then
  die "the label 'directive' is set only in a talk session"
elif [[ "$branch" =~ ^${prefix}talk(-[a-z0-9]+)*/ ]]; then
  die "only a talk session opens a pull request from a talk branch"
fi
if [ ! -f "$body_file" ] && [ -f "$root/$body_file" ]; then
  body_file="$root/$body_file"
fi
[ -f "$body_file" ] || die "body file not found: $body_file"

slug="$(python3 - "$here" "$root" <<'PY'
import os
import sys
sys.path.insert(0, sys.argv[1])
from lib.repo import repo_slug
test = (os.environ.get("MKT_HOOK_TEST") == "1" and not os.environ.get("CLAUDE_CODE_REMOTE")
        and not os.environ.get("GITHUB_ACTIONS"))
print(repo_slug(sys.argv[2], allow_test_override=test) or "")
PY
)"
[ -n "$slug" ] || die "cannot tell owner/repo: set GITHUB_REPOSITORY or an origin remote"
owner="${slug%%/*}"

tmpd="$(mktemp -d "${TMPDIR:-/tmp}/open_pr.XXXXXX")"
trap 'rm -rf "$tmpd"' EXIT
errf="$tmpd/err"

GH_OUT=""
GH_ERR=""
GH_RC=0
gh_call() {
  set +e
  GH_OUT="$(gh api "$@" 2>"$errf")"
  GH_RC=$?
  set -e
  GH_ERR="$(head -c 400 "$errf" | tr '\n' ' ')"
}

# find_pr: prints "<number> <state> <html_url>" of the newest PR whose head is this branch
find_pr() {
  gh_call "repos/$slug/pulls?state=all&head=$owner:$branch&per_page=10"
  [ "$GH_RC" -eq 0 ] || die "cannot list pull requests: $GH_ERR"
  printf '%s' "$GH_OUT" | python3 -c '
import json, sys
branch = sys.argv[1]
data = json.load(sys.stdin)
for pr in data:
    if isinstance(pr, dict) and str((pr.get("head") or {}).get("ref") or "") == branch:
        print("%s %s %s" % (pr.get("number"), pr.get("state"), pr.get("html_url")))
        break
' "$branch" || die "cannot read the pull request list"
}

add_labels() {
  local number="$1" args l
  [ "${#labels[@]}" -gt 0 ] || return 0
  args=()
  for l in "${labels[@]}"; do
    args+=(-f "labels[]=$l")
  done
  gh_call -X POST "repos/$slug/issues/$number/labels" "${args[@]}"
  [ "$GH_RC" -eq 0 ] || return 1
  return 0
}

existing="$(find_pr)"
if [ -n "$existing" ]; then
  set -- $existing
  number="$1"; state="$2"; url="$3"
  echo "open_pr.sh: PR #$number already exists for $branch ($state)" >&2
  echo "$url"
  if [ "$state" = "open" ]; then
    add_labels "$number" || die "PR #$number exists but the labels could not be added: $GH_ERR"
  fi
  exit 0
fi

# Body: show a leading front matter block as a yaml code block.
python3 - "$body_file" "$tmpd/body.md" <<'PY'
import sys
src, dst = sys.argv[1], sys.argv[2]
with open(src, encoding="utf-8") as f:
    text = f.read()
lines = text.split("\n")
if lines and lines[0].strip() == "---":
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            text = "```yaml\n" + "\n".join(lines[1:i]) + "\n```\n" + "\n".join(lines[i + 1:])
            break
with open(dst, "w", encoding="utf-8") as f:
    f.write(text)
PY

create=(-X POST "repos/$slug/pulls" -f "title=$title" -f "head=$branch" -f "base=main" -F "body=@$tmpd/body.md")
if [ "$draft" = "yes" ]; then
  create+=(-F "draft=true")
fi
gh_call "${create[@]}"
if [ "$GH_RC" -ne 0 ]; then
  case "$GH_OUT $GH_ERR" in
    *"already exists"*)
      existing="$(find_pr)"
      [ -n "$existing" ] || die "GitHub says a PR exists for $branch but none was found"
      set -- $existing
      echo "$3"
      add_labels "$1" || die "PR #$1 exists but the labels could not be added: $GH_ERR"
      exit 0 ;;
  esac
  die "cannot open the PR: $GH_ERR"
fi
read -r number url <<EOF
$(printf '%s' "$GH_OUT" | python3 -c '
import json, sys
d = json.load(sys.stdin)
print("%s %s" % (d.get("number"), d.get("html_url")))
')
EOF
[ -n "$number" ] && [ "$number" != "None" ] || die "the PR response has no number"
echo "$url"
add_labels "$number" || die "PR #$number opened but the labels could not be added: $GH_ERR"
exit 0
