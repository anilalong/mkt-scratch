#!/usr/bin/env python3
"""Build preflight: what a build session checks before its first edit (docs/CONTRACTS.md section 1,
"Build sessions"; COMPAT.md item 238).

    scripts/build_preflight.sh <package>          for example: scripts/build_preflight.sh 2.1

A build session develops the template or Owner Desk on the owner's machine: one package, in one
repository, on one branch. This tool checks the three rules that a script can check. For each rule
that fails it prints one line:

    BUILD ALERT <rule>: <what is wrong>. Fix: <one step>.

E3  The session is on the owner's machine: ROLE, CLAUDE_CODE_REMOTE and GITHUB_ACTIONS are not set.
E4  The session folder is the root of one repository, and its origin is the repository of the
    package.
E5  The branch is owner/aw-<number>-<topic> for this package and holds the newest main of origin.

Exit 0: the three rules hold. Exit 2: an alert, or a call this tool cannot read. After an alert the
session changes nothing. The tool itself writes nothing: it reads the environment and asks git.

Not checked here, because no code on the owner's machine can check them: the model and the effort
(E6), which the session states in its first message with the package number; no parallel
multi-agent run for step zero, R2 and R3 (E7); no new repository and no rename (E1, E2).

Owner tool: it is not on the session script list (scripts/lib/bash_policy.py DOER_SCRIPTS). Python
3.9, standard library only.
"""

import os
import re
import subprocess
import sys

# The two build repositories. The template keeps its name until gate R2 has passed (rule E2).
TEMPLATE = "mkt-template"
BASE = "owner-desk"

# 0 is step zero; 2 to 9 are the releases R2 to R9. Release 1 was built before these rules.
RELEASES = (0, 2, 3, 4, 5, 6, 7, 8, 9)

# Where a package is built, when it is not the template (the design's table "Repository and
# environment for each kind of work" and its package tables).
BASE_PACKAGES = ("2.7", "2.8", "2.9", "3.10", "4.8", "5.6", "7.2", "8.7", "9.7")
PRODUCT_PACKAGES = ("2.10", "2.11", "3.11", "3.12", "5.1", "6.4", "7.3")   # sync, switch on, gates
SCRATCH_PACKAGES = ("0.4", "3.1")                                           # spikes
BOTH_PACKAGES = ("0.6",)                                                    # this tool, in both

ENV_NAMES = ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS")
AGENT_PREFIX = "claude/"
NESTED_DEPTH = 3
SKIP_DIRS = (".git", "node_modules", "__pycache__")
GIT_TIMEOUT = 20

USAGE = "usage: scripts/build_preflight.sh <package>   (a package number such as 0.6 or 2.1)"


def git(cwd, *args):
    """(exit code, stdout) of one git call in cwd. It never prompts and never writes."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        p = subprocess.run(("git", "-C", cwd) + args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           universal_newlines=True, env=env, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return p.returncode, p.stdout.strip()


def parse_package(text):
    """(release, number) of a package number such as '2.10', or None."""
    m = re.match(r"^(\d)\.([1-9]\d?)$", text or "")
    if not m or int(m.group(1)) not in RELEASES:
        return None
    return int(m.group(1)), int(m.group(2))


def package_home(package):
    """template, base, both, product or scratch: where the package is built."""
    if package in BOTH_PACKAGES:
        return "both"
    if package in BASE_PACKAGES:
        return "base"
    if package in PRODUCT_PACKAGES:
        return "product"
    if package in SCRATCH_PACKAGES:
        return "scratch"
    return "template"


def repo_name(url):
    """The repository name of a remote URL: https, ssh or a local path, with or without .git."""
    last = url.strip().rstrip("/").replace(":", "/").split("/")[-1]
    return re.sub(r"\.git$", "", last)


def nested_repository(root):
    """The first folder under root, at most NESTED_DEPTH levels down, that is a repository of its
    own (it holds a .git folder), or None. A worktree or a submodule holds a .git file, not a
    folder, and belongs to this repository."""
    base = root.rstrip(os.sep).count(os.sep)
    for folder, dirs, _files in os.walk(root):
        depth = folder.rstrip(os.sep).count(os.sep) - base
        if folder != root and os.path.isdir(os.path.join(folder, ".git")):
            return os.path.relpath(folder, root)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS) if depth < NESTED_DEPTH else []
    return None


def check_e3(env):
    names = [n for n in ENV_NAMES if n in env]
    if not names:
        return None
    return ("this session is not on the owner's machine: %s %s set" % (" and ".join(names),
                                                                       "is" if len(names) == 1 else "are"),
            "start the build session on your own machine, with ROLE, CLAUDE_CODE_REMOTE and GITHUB_ACTIONS "
            "not set")


def check_e4(cwd, package):
    """(problem, fix) or None, and the repository name when origin could be read."""
    home = package_home(package)
    rc, top = git(cwd, "rev-parse", "--show-toplevel")
    if rc != 0 or not top:
        return ("the session folder %s is not a git repository" % cwd,
                "start the session in the folder of one repository"), None
    if os.path.realpath(top) != os.path.realpath(cwd):
        return ("the session folder %s is not the root of the repository %s" % (cwd, top),
                "start the session in %s" % top), None
    nested = nested_repository(top)
    if nested:
        return ("the session folder holds more than one repository: %s is a repository of its own" % nested,
                "start the session in a folder that holds one repository"), None
    rc, url = git(cwd, "remote", "get-url", "origin")
    if rc != 0 or not url:
        return ("this repository has no origin remote, so it cannot be compared with the repository of "
                "package %s" % package, "add the origin remote, or start the session in the right clone"), None
    name = repo_name(url)
    if home == "template" and name != TEMPLATE:
        return ("package %s is built in %s, and this repository is %s" % (package, TEMPLATE, name),
                "start the session in the %s folder" % TEMPLATE), name
    if home == "base" and name != BASE:
        return ("package %s is built in %s, and this repository is %s" % (package, BASE, name),
                "start the session in the %s folder" % BASE), name
    if home == "both" and name not in (TEMPLATE, BASE):
        return ("package %s is built in %s and in %s, and this repository is %s" % (package, TEMPLATE, BASE, name),
                "start the session in the %s folder or in the %s folder" % (TEMPLATE, BASE)), name
    if home == "product" and name in (TEMPLATE, BASE):
        return ("package %s is a pull request in the product repository, and this repository is %s"
                % (package, name), "start the session in the folder of the product repository"), name
    if home == "scratch" and name in (TEMPLATE, BASE):
        return ("package %s is a spike in a scratch repository, and this repository is %s" % (package, name),
                "run the spike in the scratch repository"), name
    return None, name


def newest_main(cwd):
    """(commit id, source) of main on origin: asked from the remote, else the local origin/main."""
    rc, out = git(cwd, "ls-remote", "origin", "refs/heads/main")
    if rc == 0 and out:
        return out.split()[0], "origin"
    rc, out = git(cwd, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main^{commit}")
    if rc == 0 and out:
        return out, "local"
    return None, None


def check_e5(cwd, package):
    """(problem, fix) or None, the branch, and a note or None."""
    release, number = parse_package(package)
    prefix = "owner/aw-%d-%d-" % (release, number)
    start = "git fetch origin, then git switch -c %s<topic> origin/main" % prefix
    rc, branch = git(cwd, "branch", "--show-current")
    if rc != 0:
        return ("the branch cannot be read", "start the session in the folder of one repository"), "", None
    if not branch:
        return ("no branch is checked out", start), branch, None
    if branch == "main":
        return ("the branch is main, and a package is never built on main", start), branch, None
    if branch.startswith(AGENT_PREFIX):
        return ("the branch %s is an agent branch, and an owner path changes only by an owner pull request"
                % branch, start), branch, None
    if not re.match(r"^%s[a-z0-9][a-z0-9-]*$" % re.escape(prefix), branch):
        return ("the branch %s does not name package %s" % (branch, package), start), branch, None
    main, source = newest_main(cwd)
    if not main:
        return ("main of origin cannot be read, so the branch cannot be compared with it",
                "run git fetch origin, then run this check again"), branch, None
    note = None
    if source == "local":
        note = "note: origin did not answer, so the branch was compared with the local origin/main."
    rc, _ = git(cwd, "merge-base", "--is-ancestor", main, "HEAD")
    if rc != 0:
        return ("the branch %s does not hold the newest main (%s)" % (branch, main[:7]),
                "run git fetch origin, then start the branch again from origin/main"), branch, note
    return None, branch, note


def main(argv=None, env=None, cwd=None):
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env
    cwd = os.getcwd() if cwd is None else cwd
    if len(argv) == 1 and argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    if len(argv) != 1 or parse_package(argv[0]) is None:
        sys.stderr.write("build_preflight: %s\n" % USAGE)
        return 2
    package = argv[0]
    alerts = []
    problem = check_e3(env)
    if problem:
        alerts.append(("E3", problem))
    problem, name = check_e4(cwd, package)
    if problem:
        alerts.append(("E4", problem))
    problem, branch, note = check_e5(cwd, package)
    if problem:
        alerts.append(("E5", problem))
    if note:
        print(note)
    if alerts:
        for rule, (wrong, fix) in alerts:
            print("BUILD ALERT %s: %s. Fix: %s." % (rule, wrong, fix))
        return 2
    print("build preflight: package %s in %s on %s. E3, E4 and E5 hold." % (package, name, branch))
    print("Yours to state in the first message: the model, the effort and the package number (E6). "
          "No parallel multi-agent run for step zero, R2 and R3 (E7).")
    print("If an edit to docs/, scripts/ or tests/ is denied, the session loaded this repository's "
          ".claude/settings.json: start it with claude --setting-sources user,local.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
