"""Support for the lock.sh tests: a real local bare repository as origin, a fake gh for the pull
request list only (docs/CONTRACTS.md section 4, COMPAT.md item 232).

lock.sh writes the lock with git only (fetch, commit-tree, push with a lease, ls-remote), so the tests
need no REST route for git data. Every helper here is plain git and the standard library.
"""

import hashlib
import os
import shutil
import stat
import subprocess
import time

from .fake_gh import FakeGh
from .helpers import GIT_ENV, clean_env

REAL_GIT = shutil.which("git")
SLUG = "acme/mkt"   # FakeGh sets GITHUB_REPOSITORY to this
R = "repos/" + SLUG
NO_PRS = [{"method": "GET", "path": R + "/pulls", "body": []}]


def run_git(*args, cwd=None, env=None, check=True):
    e = clean_env()
    e.update(env or {})
    p = subprocess.run([REAL_GIT] + list(args), capture_output=True, text=True, cwd=cwd, env=e, timeout=60)
    if check and p.returncode != 0:
        raise AssertionError("git %s: %s" % (" ".join(args), p.stderr))
    return p


def add_origin(root, tmp, name="origin.git"):
    """A bare repository at tmp/<name>, the remote origin of root, with root's main pushed. Returns its path."""
    bare = os.path.join(tmp, name)
    run_git("init", "-q", "--bare", "-b", "main", bare)
    run_git("-C", root, "remote", "add", "origin", bare)
    run_git("-C", root, "push", "-q", "origin", "main")
    return bare


def clone(bare, dest):
    """A second session's clone of origin (its own working tree, index and refs)."""
    run_git("clone", "-q", bare, dest)
    return dest


def remote_ref(bare, ref):
    """The sha of refs/heads/<ref> in the bare repository, or "" when it does not exist."""
    p = run_git("--git-dir", bare, "rev-parse", "--verify", "-q", "refs/heads/" + ref, check=False)
    return p.stdout.strip() if p.returncode == 0 else ""


def commit(bare, sha):
    """The facts of one commit: message, committer and author time and offset, parents, tree."""
    fmt = "%cd%n%ad%n%P%n%T%n%cn%n%ce%n%B"
    out = run_git("--git-dir", bare, "log", "-1", "--date=raw", "--format=" + fmt, sha).stdout
    cd, ad, parents, tree, cn, ce, message = out.split("\n", 6)
    ct, cz = cd.split()
    at, az = ad.split()
    return {"ct": int(ct), "cz": cz, "at": int(at), "az": az, "parents": parents.split(), "tree": tree,
            "committer": cn, "email": ce, "message": message}


def plant_lock(bare, ref, minutes_ago, message=None, parent="refs/heads/main"):
    """Write a lock commit straight into origin, dated minutes_ago in UTC, and point refs/heads/<ref> at
    it. message None: the lock message "lock <ref>". Returns its sha."""
    when = "%d +0000" % (int(time.time()) - int(minutes_ago * 60))
    env = dict(GIT_ENV, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    tree = run_git("--git-dir", bare, "rev-parse", parent + "^{tree}").stdout.strip()
    sha = run_git("--git-dir", bare, "commit-tree", tree, "-p", parent, "-m",
                  message if message is not None else "lock " + ref, env=env).stdout.strip()
    run_git("--git-dir", bare, "update-ref", "refs/heads/" + ref, sha)
    return sha


def point(bare, ref, sha):
    run_git("--git-dir", bare, "update-ref", "refs/heads/" + ref, sha)


def write_exec(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def git_wrapper(directory, fail_on, message="fatal: injected failure", code=128):
    """A git on PATH (in directory) that fails for the subcommand fail_on and runs the real git
    otherwise. Returns directory, to put first on PATH."""
    os.makedirs(directory, exist_ok=True)
    write_exec(os.path.join(directory, "git"), "#!/bin/bash\n"
               "for a in \"$@\"; do\n"
               "  if [ \"$a\" = %s ]; then echo %s >&2; exit %d; fi\n"
               "done\n"
               "exec %s \"$@\"\n" % (fail_on, shell_quote(message), code, REAL_GIT))
    return directory


def git_script(directory, body):
    """A git on PATH (in directory) that runs the bash text body first, then the real git. In body,
    $REAL is the real git, $MARK a folder for marker files and "$@" the arguments; body may exit to
    fake a failure. Returns directory, to put first on PATH."""
    os.makedirs(os.path.join(directory, "marks"), exist_ok=True)
    write_exec(os.path.join(directory, "git"), "#!/bin/bash\nREAL=%s\nMARK=%s\n%s\nexec \"$REAL\" \"$@\"\n"
               % (shell_quote(REAL_GIT), shell_quote(os.path.join(directory, "marks")), body))
    return directory


def tracking_git(directory):
    """A git on PATH that acts like git 2.56 on GitHub's runner (2026-11): after a push that worked, it
    writes refs/remotes/origin/<branch> in the clone (a delete removes it), and after a fetch of
    refs/heads/<branch> it writes that ref from FETCH_HEAD, whatever --refmap= says. Returns directory,
    to put first on PATH."""
    os.makedirs(directory, exist_ok=True)
    write_exec(os.path.join(directory, "git"), """#!/bin/bash
REAL=%s
"$REAL" "$@"
rc=$?
[ "$rc" -eq 0 ] || exit "$rc"
root=""; cmd=""; prev=""
for a in "$@"; do
  if [ "$prev" = "-C" ]; then root="$a"
  elif [ -z "$cmd" ] && [ "${a#-}" = "$a" ]; then cmd="$a"; fi
  prev="$a"
done
last="${!#}"
[ -n "$root" ] || exit 0
case "$cmd" in
  push)
    src="${last%%%%:*}"; dst="${last#*:}"; branch="${dst#refs/heads/}"
    [ "$branch" != "$dst" ] || exit 0
    if [ -n "$src" ]; then "$REAL" -C "$root" update-ref "refs/remotes/origin/$branch" "$src"
    else "$REAL" -C "$root" update-ref -d "refs/remotes/origin/$branch" 2>/dev/null; fi ;;
  fetch)
    branch="${last#refs/heads/}"
    [ "$branch" = "$last" ] || "$REAL" -C "$root" update-ref "refs/remotes/origin/$branch" FETCH_HEAD ;;
esac
exit 0
""" % shell_quote(REAL_GIT))
    return directory


def late_winner_wrapper(directory, bare, ref, sha, lease):
    """A git on PATH whose first push with the lease argument `lease` (a shell case pattern) fails, as a
    push that lost a race can on the server, while another run's ref (refs/heads/<ref> at sha) becomes
    visible in origin only 0.4 seconds later. Every other call runs the real git."""
    os.makedirs(directory, exist_ok=True)
    mark = os.path.join(directory, "failed-once")
    write_exec(os.path.join(directory, "git"), """#!/bin/bash
for a in "$@"; do
  case "$a" in
    %s)
      if [ ! -e %s ]; then
        : > %s
        ( sleep 0.4; %s --git-dir %s update-ref refs/heads/%s %s ) </dev/null >/dev/null 2>&1 &
        echo "error: failed to push some refs (injected: lost the race)" >&2
        exit 1
      fi ;;
  esac
done
exec %s "$@"
""" % (lease, shell_quote(mark), shell_quote(mark), REAL_GIT, shell_quote(bare), ref, sha, REAL_GIT))
    return directory


def shell_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def barrier_hook(bare, parties, base, timeout=8.0):
    """A pre-receive hook in origin that holds every push of one ref until `parties` pushes of that
    ref have arrived (or timeout). The pushes then reach the server's ref update together, after all
    of them read the old value: the server's own check decides (a forced race)."""
    steps = int(timeout / 0.02)
    write_exec(os.path.join(bare, "hooks", "pre-receive"), """#!/bin/bash
read -r old new ref
cat >/dev/null
d=%s/"$(printf '%%s' "$ref" | tr '/' '_')"
mkdir -p "$d"
: > "$d/$$"
for i in $(seq 1 %d); do
  n=$(ls "$d" | wc -l)
  [ "$n" -ge %d ] && exit 0
  sleep 0.02
done
exit 0
""" % (shell_quote(base), steps, parties))


def decline_hook(bare, text="push declined by the test"):
    write_exec(os.path.join(bare, "hooks", "pre-receive"),
               "#!/bin/bash\ncat >/dev/null\necho %s >&2\nexit 1\n" % shell_quote(text))


def local_state(root):
    """What lock.sh must never change in the session's clone: HEAD, the index, every local ref
    (branches, remote-tracking refs, tags), the status and the files of the working tree."""
    files = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__")]
        for name in filenames:
            p = os.path.join(dirpath, name)
            with open(p, "rb") as f:
                files[os.path.relpath(p, root)] = hashlib.sha256(f.read()).hexdigest()
    index = os.path.join(root, ".git", "index")
    with open(index, "rb") as f:
        index_hash = hashlib.sha256(f.read()).hexdigest()
    return {
        "head": run_git("-C", root, "symbolic-ref", "-q", "HEAD", check=False).stdout,
        "head_sha": run_git("-C", root, "rev-parse", "HEAD").stdout,
        "index": index_hash,
        "refs": run_git("-C", root, "for-each-ref", "--format=%(refname) %(objectname)").stdout,
        "status": run_git("-C", root, "status", "--porcelain=v1", "--untracked-files=all").stdout,
        "config": read(os.path.join(root, ".git", "config")),
        "files": files,
    }


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def lock_env(gh, now=None, path_first=None, **extra):
    """The environment of a lock.sh run: the fake gh, a git identity, and MKT_NOW (epoch seconds) when
    now is given (test mode only)."""
    env = gh.env(**GIT_ENV)
    if now is not None:
        env.update(MKT_HOOK_TEST="1", MKT_NOW=str(int(now)))
    if path_first:
        env["PATH"] = path_first + os.pathsep + env["PATH"]
    env.update(extra)
    return env


def run_lock(root, args, env, core="scripts"):
    return subprocess.run([os.path.join(root, core, "lock.sh")] + list(args), capture_output=True, text=True,
                          env=env, cwd=root, timeout=120)


def run_parallel(roots, args, env, core="scripts"):
    """Start lock.sh in every clone at once, then wait for all. Returns [(stdout word, stderr, rc)]."""
    procs = [subprocess.Popen([os.path.join(r, core, "lock.sh")] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, env=env, cwd=r) for r in roots]
    out = []
    for p in procs:
        o, e = p.communicate(timeout=180)
        out.append((o.strip(), e, p.returncode))
    return out


__all__ = ["FakeGh", "NO_PRS", "R", "SLUG", "add_origin", "barrier_hook", "clone", "commit", "decline_hook",
           "git_script", "git_wrapper", "late_winner_wrapper", "local_state", "lock_env", "plant_lock", "point", "read", "remote_ref", "run_git", "run_lock",
           "run_parallel", "shell_quote"]
