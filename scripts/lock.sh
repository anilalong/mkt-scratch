#!/bin/bash
# scripts/lock.sh <sense|make|plan|review|retro|smoke> <YYYY-MM-DD>
# scripts/lock.sh make <YYYY-MM-DD> --brief <brief_id>
#
# The run lock (docs/CONTRACTS.md section 4). Creates the branch claude/<routine>/<date>/lock
# with git push and prints one word:
#   acquired   this run holds the lock
#   resume     the lock exists, no PR exists under claude/<routine>/<date>/, and the lock is
#              older than the stale age: the earlier run died, this run takes over
#   duplicate  another run holds the lock, or already opened a PR for this key
# Exit 0 for all three answers. Non-zero on a git or API error.
#
# --brief: the lock of a one-brief Make run (decision Y24, milestone M1), the leaf
# claude/make/<date>/<brief_id>-lock beside the item branches. The same three answers, with two
# changes: only a PR from the brief's item branch (claude/make/<date>/<brief_id>) or its -memory
# branch counts, and while the daily Make lock of that date is younger than the stale age (or has no
# usable age) the answer is duplicate, because that run may be working the same brief. The daily
# lock is read before the brief lock is taken and again after it is created: the daily run takes its
# lock first and reads the brief locks later (card.sh due skips a brief whose lock exists), so of two
# runs that start together at least one sees the other. When the second read finds a young daily
# lock, the run deletes its new brief lock (with a lease on its own commit) and answers duplicate, so
# the daily run works the brief. If the delete fails, the lock stays and the daily run skips the
# brief that day; in a cloud session the delete always fails (the GitHub proxy rejects branch
# deletes). When the second read fails, the run warns and answers acquired.
#
# The stale age is the pack's session budget plus 15 minutes (lib/pack.py budget_minutes): 60 minutes
# for marketing (45-minute sessions), 135 for eng (120-minute sessions). A run that may still be working
# is never taken over as stale.
#
# The lock points at a fresh commit (tree of main, parent main) so its commit date is the time
# the lock was taken. A resume moves the lock to a new child commit (with a lease on the old one),
# so two runs that both find a stale lock cannot both resume. If the commit cannot be created, the
# lock points at main itself; such a lock has no usable age and always answers duplicate.
#
# The lock is written with git only, against the remote origin of the repository root (COMPAT.md
# item 232: the GitHub proxy of a cloud session refuses REST writes to git data, while git push to
# claude/ branches works):
#   git fetch origin refs/heads/main (into FETCH_HEAD; no local ref changes)
#   git commit-tree <tree of main> -p <main>: message "lock <ref>" (resume: "lock <ref> resume"), a
#     blank line and "run <nonce>"; author and committer dates in UTC ("<epoch> +0000")
#   git push --force-with-lease=refs/heads/<ref>: <push URL of origin> <sha>:refs/heads/<ref>
#     (an empty lease: the ref must not exist; the server checks it atomically)
#   git push --force-with-lease=refs/heads/<ref>:<old> <push URL of origin> <new>:refs/heads/<ref>
#     (resume; and with an empty source, the delete of a new brief lock that gives way, see --brief)
#   The push goes to the push URL of origin (git remote get-url --push origin), never to the name
#   origin: a push to a named remote writes a remote-tracking ref (refs/remotes/origin/<ref>) into
#   the clone.
#   git ls-remote and git fetch of the lock refs, git log of their commits (time and message)
# A push that git reports as done decides at once: a new ref ("*") on create, or a fast-forward or a
# forced update (" " or "+") on resume, under the lease, of a commit that only this run made. Any
# other push result is decided by the ref on origin after the push (git ls-remote): on create, this
# run's commit: acquired; another commit: step 3; no ref: the push failed, tried 3 times, 1 second
# apart, then an error. On resume, this run's commit: resume; another commit or no ref: duplicate;
# still the old lock: tried 3 times, then the run resumes anyway, as when the commit cannot be made.
# The nonce makes every lock commit unique: two runs in the same second would otherwise build the
# same commit, and git push answers "up to date" for a ref that already has the pushed value without
# checking the lease. The only gh api call is GET pulls (step 3).
# The script never changes the working tree, the index, HEAD or a local ref of the clone: it writes
# FETCH_HEAD and new commit objects only.
#
# Packs (docs/CONTRACTS.md section 26): the branch prefix (claude/ or eng/) and the routines that
# take a lock come from the pack (lib/pack.py); the names above are the marketing pack's.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

die() { echo "lock.sh: $*" >&2; exit 1; }
warn() { echo "lock.sh: warning: $*" >&2; }
pack_get() { python3 -I "$here/lib/pack.py" get "$1"; }

root="$(pack_get repo_root)" || die "cannot read the pack settings"
core="$(pack_get core)" || die "cannot read the pack settings"
prefix="$(pack_get branch_prefix)" || die "cannot read the pack settings"
routines="$(pack_get lock_routines)" || die "cannot read the pack settings"
budget="$(pack_get budget_minutes)" || die "cannot read the pack settings"
[[ "$budget" =~ ^[0-9]+$ ]] || die "the pack's budget_minutes is not a whole number"
stale=$((budget + 15))
usage() {
  echo "usage: $core/lock.sh <${routines// /|}> <YYYY-MM-DD>" >&2
  echo "       $core/lock.sh make <YYYY-MM-DD> --brief <brief_id>" >&2
  exit 2
}

[ "$#" -eq 2 ] || [ "$#" -eq 4 ] || usage
routine="$1"
day="$2"
case " $routines " in *" $routine "*) ;; *) usage ;; esac
routine_re='^[a-z][a-z0-9]*$'
[[ "$routine" =~ $routine_re ]] || usage
day_re='^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
[[ "$day" =~ $day_re ]] || usage
brief=""
if [ "$#" -eq 4 ]; then
  [ "$3" = "--brief" ] || usage
  [ "$routine" = "make" ] || usage
  brief_prefix="$(pack_get brief_prefix)" || die "cannot read the pack settings"
  brief_re="^${brief_prefix}-[0-9]{4}w[0-9]{2}-[0-9]{2}\$"
  [[ "$4" =~ $brief_re ]] || usage
  brief="$4"
fi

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

errf="$(mktemp "${TMPDIR:-/tmp}/lock.XXXXXX")"

# The clone's remote-tracking refs, kept as they are. git 2.43 writes none of them here (the fetch has
# --refmap=, the push goes to a URL), but git 2.56 (GitHub's runner, 2026-11) writes
# refs/remotes/origin/<branch> after a push to the URL of origin. So the script notes every
# remote-tracking ref first, and on exit removes one that appeared and puts back one that moved or went,
# whatever the git version. Symbolic refs (origin/HEAD) follow their target and are left alone.
TRACK_OK=no
TRACK_LIST=""
if TRACK_LIST="$(git -C "$root" for-each-ref --format='%(refname) %(objectname) %(symref)' refs/remotes/ 2>/dev/null)"; then
  TRACK_OK=yes
fi
restore_tracking() {
  [ "$TRACK_OK" = yes ] || return 0
  printf '%s\n' "$TRACK_LIST" | python3 -I -c '
import subprocess, sys
root = sys.argv[1]
def refs(text):
    out = {}
    for line in text.splitlines():
        parts = line.split(" ")
        if len(parts) >= 2 and parts[0] and not (len(parts) > 2 and parts[2]):
            out[parts[0]] = parts[1]
    return out
before = refs(sys.stdin.read())
p = subprocess.run(["git", "-C", root, "for-each-ref", "--format=%(refname) %(objectname) %(symref)", "refs/remotes/"],
                   capture_output=True, text=True)
if p.returncode != 0:
    sys.exit(0)
now = refs(p.stdout)
for ref in sorted(set(before) | set(now)):
    old, cur = before.get(ref), now.get(ref)
    if old == cur:
        continue
    if old is None:
        cmd = ["update-ref", "-d", ref, cur]
    else:
        cmd = ["update-ref", "--no-deref", ref, old, cur or ""]
    if subprocess.run(["git", "-C", root] + cmd, capture_output=True).returncode != 0:
        print("lock.sh: warning: could not put back the local ref " + ref, file=sys.stderr)
' "$root" || true
  return 0
}
trap 'restore_tracking; rm -f "$errf"' EXIT

# git never waits for input (a credential prompt would hang the run).
export GIT_TERMINAL_PROMPT=0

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

# git_call <git arguments>: run git in the repository root; GIT_OUT, GIT_ERR and GIT_RC hold the result.
GIT_OUT=""
GIT_ERR=""
GIT_RC=0
git_call() {
  set +e
  GIT_OUT="$(git -C "$root" "$@" 2>"$errf")"
  GIT_RC=$?
  set -e
  GIT_ERR="$(head -c 400 "$errf" | tr '\n' ' ')"
}

run_prefix="$prefix$routine/$day/"
if [ -n "$brief" ]; then
  lock_ref="$run_prefix$brief-lock"
else
  lock_ref="${run_prefix}lock"
fi

# The clock: the time of a new lock commit and the "now" of lock_age. Tests may set MKT_NOW (epoch
# seconds) only with MKT_HOOK_TEST=1, outside a cloud session and outside Actions.
now="$(python3 -c '
import os, time
now = int(time.time())
if (os.environ.get("MKT_HOOK_TEST") == "1" and not os.environ.get("CLAUDE_CODE_REMOTE")
        and not os.environ.get("GITHUB_ACTIONS") and os.environ.get("MKT_NOW", "").isdigit()):
    now = int(os.environ["MKT_NOW"])
print(now)
')" || die "cannot read the clock"

# remote_sha <ref>: the sha of refs/heads/<ref> on origin in REMOTE_SHA ("" when the ref does not
# exist). Returns non-zero when origin cannot be read.
REMOTE_SHA=""
remote_sha() {
  local line
  REMOTE_SHA=""
  git_call ls-remote --exit-code origin "refs/heads/$1"
  if [ "$GIT_RC" -eq 2 ]; then return 0; fi
  if [ "$GIT_RC" -ne 0 ]; then return 1; fi
  while IFS= read -r line; do
    if [ "${line#*$'\t'}" = "refs/heads/$1" ]; then REMOTE_SHA="${line%%$'\t'*}"; fi
  done <<< "$GIT_OUT"
  return 0
}

# fetch_ref <ref>: fetch refs/heads/<ref> of origin into FETCH_HEAD only (no remote-tracking ref,
# no tag) and set FETCHED to its commit sha. Returns non-zero when it cannot be fetched.
FETCHED=""
fetch_ref() {
  FETCHED=""
  git_call fetch --quiet --no-tags --no-prune --no-recurse-submodules --refmap= origin "refs/heads/$1"
  [ "$GIT_RC" -eq 0 ] || return 1
  git_call rev-parse --verify --quiet "FETCH_HEAD^{commit}"
  if [ "$GIT_RC" -ne 0 ] || [ -z "$GIT_OUT" ]; then GIT_ERR="FETCH_HEAD is not a commit"; return 1; fi
  FETCHED="$GIT_OUT"
}

# lock_age <sha>: set AGE to the minutes since a lock commit, or "unknown" when the commit is not a
# lock commit (its first line does not start with "lock <prefix>") or has no usable time.
AGE=""
lock_age() {
  local ct
  AGE=""
  git_call log -1 --no-show-signature --format=%ct "$1"
  [ "$GIT_RC" -eq 0 ] || return 1
  ct="$GIT_OUT"
  git_call log -1 --no-show-signature --format=%B "$1"
  [ "$GIT_RC" -eq 0 ] || return 1
  AGE="$(printf '%s' "$GIT_OUT" | python3 -c '
import sys
msg = sys.stdin.read()
first = msg.split("\n", 1)[0]
ct, now = sys.argv[2], int(sys.argv[3])
if not first.startswith("lock " + sys.argv[1]) or not ct.isdigit():
    print("unknown")
else:
    print((now - int(ct)) // 60)
' "$prefix" "$ct" "$now")" || { GIT_ERR="cannot compute the age"; return 1; }
}

# The identity of a lock commit: the configured one. Only where none is configured (no user.name or
# user.email in the git config and no GIT_AUTHOR_* or GIT_COMMITTER_* variable), a fixed placeholder
# for the commit-tree command alone; the repository's config is never changed.
ident=()
git_call config --get user.name
if [ -z "$GIT_OUT" ] && { [ -z "${GIT_AUTHOR_NAME:-}" ] || [ -z "${GIT_COMMITTER_NAME:-}" ]; }; then
  ident+=(-c "user.name=lock.sh")
fi
git_call config --get user.email
if [ -z "$GIT_OUT" ] && [ -z "${EMAIL:-}" ] && { [ -z "${GIT_AUTHOR_EMAIL:-}" ] || [ -z "${GIT_COMMITTER_EMAIL:-}" ]; }; then
  ident+=(-c "user.email=lock.sh@localhost")
fi

# new_lock_commit <parent sha> <message>: set NEW_COMMIT to the new commit sha, or "" on failure.
NEW_COMMIT=""
new_lock_commit() {
  local parent="$1" message="$2" tree nonce
  NEW_COMMIT=""
  git_call rev-parse --verify --quiet "$parent^{tree}"
  if [ "$GIT_RC" -ne 0 ] || [ -z "$GIT_OUT" ]; then warn "commit $parent has no tree"; return 0; fi
  tree="$GIT_OUT"
  nonce="$(python3 -c 'import secrets; print(secrets.token_hex(8))')" || nonce=""
  if [ -z "$nonce" ]; then warn "cannot make a nonce"; return 0; fi
  set +e
  GIT_OUT="$(GIT_AUTHOR_DATE="$now +0000" GIT_COMMITTER_DATE="$now +0000" \
    git -C "$root" ${ident[@]+"${ident[@]}"} commit-tree "$tree" -p "$parent" -m "$message" -m "run $nonce" 2>"$errf")"
  GIT_RC=$?
  set -e
  GIT_ERR="$(head -c 400 "$errf" | tr '\n' ' ')"
  if [ "$GIT_RC" -ne 0 ] || [ -z "$GIT_OUT" ]; then warn "cannot create the lock commit: $GIT_ERR"; return 0; fi
  NEW_COMMIT="$GIT_OUT"
}

# push_lock <expected sha, or "" for none> <new sha, or "" to delete>: push the lock ref with a lease.
# PUSH_RC is git's exit code and PUSH_FLAG the porcelain flag of the ref ("*" new ref, " "
# fast-forward, "+" forced, "-" deleted, "=" up to date, "!" rejected; "" when git printed no line for
# it).
# The push goes to origin's push URL, not to the name origin: git updates a remote-tracking ref
# (refs/remotes/origin/...) after a push to a named remote, and the clone must keep its refs. The
# options turn off what a local config or hook could add (a pre-push hook, tags, signing,
# submodules, --force-if-includes).
PUSH_RC=0
PUSH_FLAG=""
PUSH_ERR=""
PUSH_URL=""
push_lock() {
  local line
  if [ -z "$PUSH_URL" ]; then
    git_call remote get-url --push origin
    if [ "$GIT_RC" -ne 0 ] || [ -z "$GIT_OUT" ]; then
      PUSH_RC=1; PUSH_FLAG=""; PUSH_ERR="cannot read the push URL of origin: $GIT_ERR"; return 0
    fi
    PUSH_URL="$GIT_OUT"
  fi
  git_call push --porcelain --no-verify --no-follow-tags --no-signed --recurse-submodules=no --no-force-if-includes \
    "--force-with-lease=refs/heads/$lock_ref:$1" "$PUSH_URL" "$2:refs/heads/$lock_ref"
  PUSH_RC=$GIT_RC
  PUSH_FLAG=""
  PUSH_ERR="$GIT_ERR"
  while IFS= read -r line; do
    case "$line" in
      ?$'\t'*":refs/heads/$lock_ref"$'\t'*)
        PUSH_FLAG="${line:0:1}"
        PUSH_ERR="${line##*$'\t'} $GIT_ERR" ;;
    esac
  done <<< "$GIT_OUT"
}

# daily_busy: with --brief, set DAILY_AGE to the age of the daily lock of the date ("" when it does
# not exist, "unknown" when it has no usable age) and DAILY_BUSY to yes while that run may still work
# (a lock younger than the stale age, or with no usable age). Returns non-zero when it cannot be read.
DAILY_AGE=""
DAILY_BUSY=no
daily_busy() {
  DAILY_AGE=""
  DAILY_BUSY=no
  remote_sha "${run_prefix}lock" || { GIT_ERR="cannot read ${run_prefix}lock: $GIT_ERR"; return 1; }
  [ -n "$REMOTE_SHA" ] || return 0
  fetch_ref "${run_prefix}lock" || { GIT_ERR="cannot read the daily lock commit: $GIT_ERR"; return 1; }
  lock_age "$FETCHED" || { GIT_ERR="cannot read the daily lock commit: $GIT_ERR"; return 1; }
  DAILY_AGE="$AGE"
  if [ "$DAILY_AGE" = "unknown" ] || [ "$DAILY_AGE" -lt "$stale" ]; then DAILY_BUSY=yes; fi
  return 0
}

# answer_acquired: this run created the lock. With --brief, the daily lock is read again (see the
# header): a young one now means duplicate, and the new brief lock is deleted with a lease on this
# run's commit, so the daily run, which reads the brief locks after it took its own, works the brief.
answer_acquired() {
  if [ -n "$brief" ]; then
    if ! daily_busy; then
      warn "$GIT_ERR; acquired all the same: the daily lock was absent or stale just before"
    elif [ "$DAILY_BUSY" = yes ]; then
      echo "lock.sh: the daily $routine run of $day took ${run_prefix}lock meanwhile (age: $DAILY_AGE minutes); run again after it ends" >&2
      push_lock "$lock_sha" ""
      if [ "$PUSH_RC" -eq 0 ] && [ "$PUSH_FLAG" = "-" ]; then
        echo "lock.sh: removed $lock_ref, so the daily run works the brief" >&2
      else
        warn "cannot remove $lock_ref: $PUSH_ERR; the daily list skips the brief today"
      fi
      echo "duplicate"
      exit 0
    fi
  fi
  echo "acquired"
  exit 0
}

# 1. main and its tree
fetch_ref main || die "cannot read main: $GIT_ERR"
main_sha="$FETCHED"

# 1b. a one-brief run waits while the daily run of that date may still work (its lock is young)
if [ -n "$brief" ]; then
  daily_busy || die "$GIT_ERR"
  if [ "$DAILY_BUSY" = yes ]; then
    echo "lock.sh: the daily $routine run of $day holds ${run_prefix}lock (age: $DAILY_AGE minutes); run again after it ends" >&2
    echo "duplicate"
    exit 0
  fi
fi

# 2. try to take the lock: create the ref only if it does not exist
new_lock_commit "$main_sha" "lock $lock_ref"
lock_sha="$NEW_COMMIT"
unique=yes
if [ -z "$lock_sha" ]; then
  warn "the lock points at main; a stale lock cannot be resumed"
  lock_sha="$main_sha"
  unique=no
fi
# A push that git reports as a new ref ("*") decides at once: the server created the ref from
# nothing under the empty lease, so this run holds the lock (no second read that could fail). Else
# the ref on origin decides, after the push: it holds this run's own commit (unique by its nonce):
# acquired. It holds another commit: another run holds the lock (the lease, or the server's check in
# a race). It does not exist: the push failed. A push that lost a race can fail before the winner's
# ref is visible, so the push is tried 3 times, 1 second apart, before the failure is an error.
attempt=0
while :; do
  attempt=$((attempt + 1))
  push_lock "" "$lock_sha"
  if [ "$PUSH_RC" -eq 0 ] && [ "$PUSH_FLAG" = "*" ]; then answer_acquired; fi
  remote_sha "$lock_ref" || die "cannot read $lock_ref after the push: $GIT_ERR (push: $PUSH_ERR)"
  if [ "$REMOTE_SHA" = "$lock_sha" ]; then
    [ "$unique" = no ] || answer_acquired
    break # the lock points at main, and this push did not create it
  fi
  [ -z "$REMOTE_SHA" ] || break
  [ "$attempt" -lt 3 ] || die "cannot create $lock_ref: $PUSH_ERR"
  sleep 1
done

# 3. the lock exists: any PR under <prefix><routine>/<date>/ means duplicate (with --brief: a PR
# from the brief's item branch or its -memory branch)
gh_call "repos/$slug/pulls?state=all&per_page=100&sort=created&direction=desc"
[ "$GH_RC" -eq 0 ] || die "cannot list pull requests: $GH_ERR"
n_prs="$(printf '%s' "$GH_OUT" | python3 -c '
import json, sys
prefix, brief = sys.argv[1], sys.argv[2]
try:
    data = json.load(sys.stdin)
except ValueError:
    sys.exit(3)
refs = [str((pr.get("head") or {}).get("ref") or "") for pr in data if isinstance(pr, dict)]
if brief:
    keys = (prefix + brief, prefix + brief + "-memory")
    print(sum(1 for r in refs if r in keys))
else:
    print(sum(1 for r in refs if r.startswith(prefix)))
' "$run_prefix" "$brief")" || die "cannot read the pull request list"
if [ "$n_prs" -gt 0 ]; then
  if [ -n "$brief" ]; then
    echo "lock.sh: $n_prs PR(s) exist for $run_prefix$brief" >&2
  else
    echo "lock.sh: $n_prs PR(s) exist under $run_prefix" >&2
  fi
  echo "duplicate"
  exit 0
fi

# 4. no PR: the lock's age decides
fetch_ref "$lock_ref" || die "cannot read $lock_ref: $GIT_ERR"
cur_sha="$FETCHED"
lock_age "$cur_sha" || die "cannot read the lock commit: $GIT_ERR"
age="$AGE"
if [ "$age" = "unknown" ]; then
  echo "lock.sh: the lock has no usable age" >&2
  echo "duplicate"
  exit 0
fi
if [ "$age" -lt "$stale" ]; then
  echo "lock.sh: the lock is $age minutes old" >&2
  echo "duplicate"
  exit 0
fi

# 5. stale lock and no PR: take it over with a child lock commit, leased on the lock read in step 4
new_lock_commit "$cur_sha" "lock $lock_ref resume"
new_sha="$NEW_COMMIT"
if [ -z "$new_sha" ]; then
  warn "could not refresh the lock; resuming anyway"
  echo "resume"
  exit 0
fi
# A push that git reports as done (" " fast-forward or "+" forced) under the lease on the old lock
# decides at once: resume. Else the ref on origin decides, as in step 2: this run's commit: resume.
# Another commit, or no ref: another run refreshed the lock first. Still the old lock, or origin
# cannot be read: the push failed; it is tried 3 times, 1 second apart (a push that lost a race can
# fail before the winner's ref is visible), then the run resumes anyway, as when the commit cannot be
# made.
attempt=0
while :; do
  attempt=$((attempt + 1))
  push_lock "$cur_sha" "$new_sha"
  if [ "$PUSH_RC" -eq 0 ] && { [ "$PUSH_FLAG" = " " ] || [ "$PUSH_FLAG" = "+" ]; }; then break; fi
  if remote_sha "$lock_ref"; then
    [ "$REMOTE_SHA" != "$new_sha" ] || break
    if [ "$REMOTE_SHA" != "$cur_sha" ]; then
      echo "lock.sh: another run refreshed the lock first" >&2
      echo "duplicate"
      exit 0
    fi
  fi
  if [ "$attempt" -ge 3 ]; then
    warn "could not refresh the lock: $PUSH_ERR; resuming anyway"
    break
  fi
  sleep 1
done
echo "lock.sh: the lock was $age minutes old and no PR exists; resuming" >&2
echo "resume"
