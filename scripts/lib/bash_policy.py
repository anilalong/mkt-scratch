"""Bash allowlist for doer and control sessions. See docs/CONTRACTS.md sections 10 and 26.5.

check(command, slug, repo_root, cwd=None, pack=None, mode="") -> (allowed, rule, reason)

A pure function: it never runs anything. It reads only file metadata under
repo_root (scripts/<name>.sh, and the files named by gh api @file and --input).

A command is allowed only when:
1. It holds none of: newline, carriage return, ; & | ` $ > < \\, no control or
   invisible characters, and no unbalanced quotes. It is split with shlex, and an
   independent splitter that tracks quoting must agree with shlex.
2. No word holds an unquoted shell expansion character: * ? [ ] ( ) { } #, a
   leading = or a tilde prefix. The only unquoted braces allowed are the gh
   placeholders {owner} and {repo}.
3. The first word is git (section 10 rules below), gh api (lib.ghapi_policy), or
   scripts/<name>.sh, ./scripts/<name>.sh or bash scripts/<name>.sh for a name on
   DOER_SCRIPTS (the scripts the skills call) and a file that exists directly in
   scripts/. Owner tools (init_control_state.sh, set_first_wake.sh, export_agents.sh,
   usage_report.sh, fill_guardrails.sh, gen_agents.sh) are not on the list; they also
   refuse to run under a role.

The pack (lib.pack) gives the values: its branch prefix (claude/ for marketing, eng/ for eng)
for every git rule, its core folder for the scripts (scripts/ or eng/core/), its script list
(DOER_SCRIPTS is the marketing list), and its pnpm commands. A pack with pnpm commands also
allows pnpm with exactly one of those word lists, or the e2e form with named spec files, run
from the repository root; a command with modes runs only when the session's mode (the pack's
mode_variable, set by the cloud environment) is one of them. pnpm add, remove, update, dlx and
exec, npx, node, wrangler and every cf: script are refused in every pack (lib.pack.PNPM_DENIED).

Options that read a file outside the repository are denied: git commit -F, --file, -t and
--template, git add and git commit --pathspec-from-file, and git ls-files -X and --exclude-from.
The skills write a commit message with -m only. git add -f (--force) is denied too: it would stage
an ignored file.

worktree_sources(command) names the commits that an allowed git checkout or switch
would write into the working tree, so the hook can inspect them before they land;
branch_sources(command) names the start point of an allowed git branch NAME START.
push_sources(command) names the revisions an allowed git push sends, so the hook can
validate the result cards they carry. push_refspecs(command) gives the same pushes as
(source, destination branch) pairs, so the hook can check the paths they change.
stage_scope(command) tells what an allowed git add or git commit stages or commits, so the hook
can check those paths before they reach a commit.
"""

import os
import re
import shlex
import unicodedata

from . import ghapi_policy
from . import pack as _pack

__all__ = [
    "check", "split", "worktree_sources", "branch_sources", "push_sources", "push_refspecs", "stage_scope",
    "is_claude_branch", "is_agent_branch", "names_data_branch", "GIT_SUBCOMMANDS", "DOER_SCRIPTS", "DATA_BRANCH",
]

_FORBIDDEN = set("\n\r;&|`$><\\")
_UNQUOTED_FORBIDDEN = set("*?[](){}#")
_PLACEHOLDERS = ("{owner}", "{repo}")
_QUOTED = "\0"

GIT_SUBCOMMANDS = (
    "status", "diff", "log", "show", "add", "commit", "rev-parse", "branch",
    "checkout", "switch", "fetch", "ls-files", "ls-remote", "restore",
    "merge-base", "cat-file", "push", "remote", "grep",
)

# The scripts a doer or control session may run: exactly the ones that
# .claude/skills/*/SKILL.md call (tests/integration/test_integration_skill_commands.py
# keeps the two in step). Owner tools such as init_control_state.sh, set_first_wake.sh,
# export_agents.sh, usage_report.sh, fill_guardrails.sh and gen_agents.sh are not on it;
# they also guard themselves.
DOER_SCRIPTS = (
    "analytics.sh", "card.sh", "day0.sh", "fetch_control_memory.sh", "fetch_untrusted.sh",
    "lock.sh", "open_pr.sh", "read_snapshot.sh", "route.sh", "wake.sh",
)

# The branch `data` holds the vendor snapshots (docs/CONTRACTS.md section 21). A session reads a
# snapshot only through scripts/read_snapshot.sh, which copies it into inputs/untrusted/ with its
# .flag, so the card rules see it. git commands that name the branch are denied (rule
# bash-git-data): a fetch of it, and a log, show, diff, cat-file, grep, rev-parse, merge-base,
# ls-files, branch, checkout, switch or push with a revision on it (a push of origin/data to a
# claude/ branch would make it readable there), ':/<text>' (the youngest commit of
# any ref whose message matches), and in the commands that read revisions the options that walk
# every ref (--all, --remotes, --glob, --reflog, -g) or print every object (cat-file
# --batch-all-objects). git branch --all and --remotes still list branch names. A commit id read
# some other way still names the branch: this rule is a second layer, not the wall; the job
# filters and scans each snapshot before it commits it.
DATA_BRANCH = "data"
_DATA_REFS = ("data", "heads/data", "refs/heads/data", "origin/data", "remotes/origin/data",
              "refs/remotes/origin/data")
_DATA_SUBS = ("log", "show", "diff", "cat-file", "grep", "rev-parse", "merge-base", "ls-files", "fetch",
              "branch", "checkout", "switch", "push")
# Options that walk every ref, the data branch included, in the commands that read revisions (git
# branch --all and --remotes only list names). Long ones also with =value or abbreviated.
_WALK_SUBS = ("log", "show", "diff", "cat-file", "grep", "rev-parse", "merge-base")
_ALL_REFS_LONG = ("--all", "--remotes", "--glob", "--reflog", "--walk-reflogs", "--stdin", "--alternate-refs",
                  "--batch-all-objects")
_ALL_REFS_SHORT = ("-g",)
# Options whose next word is a value, not a revision (so a value such as "data" is not read as one).
# --pretty and --format are not here: git takes their value only after "=", so the word after a bare
# --pretty is a revision (git show --pretty origin/data:<path> prints the file).
_VALUE_NEXT = {
    "log": ("-n", "--max-count", "--author", "--committer", "--grep", "--since", "--until", "--skip", "-S", "-G"),
    "grep": ("-e", "--max-depth", "-m", "--max-count", "-A", "-B"),
    "branch": ("--contains", "--no-contains", "--merged", "--no-merged", "--points-at", "--sort", "--format"),
}
_REV_SPLIT = re.compile(r"\.{2,3}")

# Long options denied everywhere after the subcommand, including git's unique
# abbreviations of them (git accepts --outp for --output).
_GIT_DENIED_LONG = (
    "--config", "--config-env", "--exec-path", "--upload-pack", "--receive-pack",
    "--exec", "--output", "--ext-diff", "--git-dir", "--work-tree", "--no-index",
    "--textconv", "--filters", "--namespace", "--super-prefix",
)
# Exact option names that are prefixes of a denied option but are safe themselves.
_GIT_SAFE_EXACT = ("--text",)
# Options of one subcommand that read a file named on the command line (it can lie outside the
# repository), or stage ignored files. Denied with git's unique abbreviations, like _GIT_DENIED_LONG.
_GIT_SUB_DENIED_LONG = {
    "commit": ("--file", "--template", "--pathspec-from-file"),
    "add": ("--pathspec-from-file", "--force"),
    "ls-files": ("--exclude-from",),
}
# The same as short options. In a cluster such as -aF, a letter in _GIT_SHORT_VALUE ends the
# options: the rest of the word, or the next word, is its value.
_GIT_SUB_DENIED_SHORT = {"commit": "Ft", "add": "f", "ls-files": "X"}
_GIT_SHORT_VALUE = {"commit": "mFtcC", "add": "", "ls-files": "Xx"}

_PUSH_OPTS = (
    "-u", "--set-upstream", "-q", "--quiet", "-v", "--verbose", "--porcelain",
    "-n", "--dry-run", "--progress", "--no-progress", "--atomic",
)
_FETCH_OPTS = (
    "-q", "--quiet", "-v", "--verbose", "--prune", "-p", "--no-tags",
    "--unshallow", "--dry-run", "--progress", "--no-progress",
)
_LS_REMOTE_OPTS = (
    "--heads", "--branches", "--tags", "--refs", "-q", "--quiet",
    "--exit-code", "--symref", "-h", "-t", "-b",
)
_BRANCH_LIST_FLAGS = (
    "-a", "--all", "-r", "--remotes", "-l", "--list", "-v", "-vv", "--verbose",
    "--show-current", "--no-color", "--no-column", "-i", "--ignore-case", "--omit-empty",
)
_BRANCH_LIST_VALUE = (
    "--contains", "--no-contains", "--merged", "--no-merged", "--points-at",
    "--sort", "--format",
)
_BRANCH_LIST_EQ = _BRANCH_LIST_VALUE + ("--color", "--column", "--abbrev")
_BRANCH_CREATE_FLAGS = ("--no-track", "--track", "-t", "-q", "--quiet")

_SEG = r"[A-Za-z0-9_][A-Za-z0-9._-]*"
_CLAUDE_BRANCH = re.compile(r"^claude(?:/" + _SEG + r")+$")
_BRANCH_RES = {}
_REV = re.compile(r"^[A-Za-z0-9_@][A-Za-z0-9._/~^@-]*$")
_REFNAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/-]*$")
_PATTERN = re.compile(r"^[A-Za-z0-9_*][A-Za-z0-9._/*-]*$")
_SCRIPT_NAME = r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.sh"
_SCRIPT_DIRECT = re.compile(r"^(?:\./)?scripts/(" + _SCRIPT_NAME + r")$")
_SCRIPT_BASH = re.compile(r"^scripts/(" + _SCRIPT_NAME + r")$")


def _short(text, n=60):
    text = str(text)
    return text if len(text) <= n else text[: n - 3] + "..."


def _branch_re(prefix):
    if prefix not in _BRANCH_RES:
        _BRANCH_RES[prefix] = re.compile(r"^" + re.escape(prefix.rstrip("/")) + r"(?:/" + _SEG + r")+$")
    return _BRANCH_RES[prefix]


def is_agent_branch(name, prefix="claude/"):
    """True for <prefix><x>[/<y>...] with git-valid components (prefix claude/ or eng/)."""
    if not isinstance(name, str) or not _branch_re(prefix).match(name):
        return False
    if ".." in name or name.endswith(".") or "@{" in name:
        return False
    return not any(seg.endswith(".lock") for seg in name.split("/"))


def is_claude_branch(name):
    """True for claude/<x>[/<y>...] with git-valid components."""
    return is_agent_branch(name, "claude/")


def _agent_dest(dst, prefix):
    """True when a refspec destination names a branch under the agent prefix."""
    if dst.startswith("refs/heads/"):
        dst = dst[len("refs/heads/"):]
    elif dst.startswith("refs/"):
        return False
    return is_agent_branch(dst, prefix)


# ---------------------------------------------------------------- splitting

def split(command):
    """Return (words, None) or (None, (rule, reason))."""
    if not isinstance(command, str) or not command.strip():
        return None, ("bash-parse", "the command is empty")
    for ch in command:
        if ch in _FORBIDDEN:
            return None, ("bash-chars", "the character %r is not allowed in a command" % ch)
        if ch != " " and unicodedata.category(ch) in ("Cc", "Cf", "Co", "Cs", "Zl", "Zp", "Zs"):
            return None, ("bash-chars", "control, invisible or unusual space characters are not allowed")

    words, shapes = [], []
    cur, shape = [], []
    in_word = False
    quote = None
    for ch in command:
        if quote:
            if ch == quote:
                quote = None
            else:
                cur.append(ch)
                shape.append(_QUOTED)
            continue
        if ch in ("'", '"'):
            quote = ch
            in_word = True
            continue
        if ch == " ":
            if in_word:
                words.append("".join(cur))
                shapes.append("".join(shape))
                cur, shape, in_word = [], [], False
            continue
        cur.append(ch)
        shape.append(ch)
        in_word = True
    if quote:
        return None, ("bash-parse", "the command has unbalanced quotes")
    if in_word:
        words.append("".join(cur))
        shapes.append("".join(shape))

    try:
        lexed = shlex.split(command)
    except ValueError:
        return None, ("bash-parse", "the command has unbalanced quotes")
    if lexed != words:
        return None, ("bash-parse", "the command does not split cleanly")
    if not words:
        return None, ("bash-parse", "the command is empty")

    for s in shapes:
        stripped = s
        for p in _PLACEHOLDERS:
            stripped = stripped.replace(p, "")
        for ch in stripped:
            if ch in _UNQUOTED_FORBIDDEN:
                return None, ("bash-expansion",
                              "an unquoted %r would be expanded by the shell; quote the word or leave it out" % ch)
        if s.startswith("~") or "=~" in s or ":~" in s:
            return None, ("bash-expansion", "an unquoted ~ would be expanded by the shell")
        if s.startswith("="):
            return None, ("bash-expansion", "a word may not start with an unquoted =")
    return words, None


# ---------------------------------------------------------------- git

def _git_deny(reason):
    return ("bash-git", reason)


def _bad_path(w):
    return (w.startswith("/") or w.startswith("~") or w == ".." or w.startswith("../")
            or "/../" in w or w.endswith("/.."))


def _git_common(sub, rest):
    """Rules for every git subcommand: denied options anywhere, no paths outside the repo.

    Paths are checked after '--' for every subcommand, and every positional word of
    git diff is checked, because git diff with a path outside the repository
    behaves as --no-index and reads any file.
    """
    after_dd = False
    check_positional = sub == "diff"
    for w in rest:
        if after_dd:
            if _bad_path(w):
                return _git_deny("paths outside the repository are not allowed")
            continue
        if w == "--":
            after_dd = True
            continue
        if w.startswith("--"):
            name = w.split("=", 1)[0]
            if name not in _GIT_SAFE_EXACT and any(d.startswith(name) for d in _GIT_DENIED_LONG):
                return _git_deny("git option %s is not allowed" % _short(name, 30))
            continue
        if w.startswith("-") and len(w) > 1:
            if w[1] in "cC" or (re.match(r"^-[A-Za-z]+$", w) and ("c" in w or "C" in w)):
                return _git_deny("git options -c and -C are not allowed")
            continue
        if check_positional and _bad_path(w):
            return _git_deny("paths outside the repository are not allowed")
    return None


def _git_push(rest, prefix):
    pos = []
    for w in rest:
        if w.startswith("-"):
            if w not in _PUSH_OPTS:
                return ("bash-git-push", "git push option %s is not allowed" % _short(w, 30))
            continue
        pos.append(w)
    if not pos or pos[0] != "origin":
        return ("bash-git-push", "git push must name the remote origin")
    specs = pos[1:]
    if not specs:
        return ("bash-git-push", "git push needs at least one refspec, e.g. HEAD:%s<name>" % prefix)
    for spec in specs:
        if spec.startswith("+"):
            return ("bash-git-push", "forced refspecs (+) are not allowed")
        if spec.count(":") > 1:
            return ("bash-git-push", "a refspec has one colon at most")
        if ":" in spec:
            src, dst = spec.split(":", 1)
            if not src:
                return ("bash-git-push", "an empty source deletes the remote branch; not allowed")
            if not _REV.match(src):
                return ("bash-git-push", "the refspec source is not a plain revision")
        else:
            dst = spec
        if not _agent_dest(dst, prefix):
            return ("bash-git-push", "git push may only update branches under %s" % prefix)
    return None


def _git_fetch(rest, prefix):
    pos = []
    for w in rest:
        if w.startswith("-"):
            if w in _FETCH_OPTS or re.match(r"^--(depth|deepen)=[0-9]+$", w):
                continue
            return _git_deny("git fetch option %s is not allowed" % _short(w, 30))
        pos.append(w)
    if not pos:
        return None
    if pos[0] != "origin":
        return _git_deny("git fetch may only use the remote origin")
    for spec in pos[1:]:
        if spec.startswith("+"):
            return _git_deny("forced refspecs (+) are not allowed")
        if spec.count(":") > 1:
            return _git_deny("a refspec has one colon at most")
        if ":" in spec:
            src, dst = spec.split(":", 1)
            if not src or not _REV.match(src):
                return _git_deny("the refspec source is not a plain ref name")
            d = dst
            if d.startswith("refs/remotes/origin/"):
                d = d[len("refs/remotes/origin/"):]
            if not _agent_dest(d, prefix):
                return _git_deny("git fetch may only write refs under %s" % prefix)
        elif not _REFNAME.match(spec):
            return _git_deny("the fetch refspec is not a plain ref name")
    return None


def _git_ls_remote(rest, prefix):
    pos = []
    for w in rest:
        if w.startswith("-"):
            if w not in _LS_REMOTE_OPTS:
                return _git_deny("git ls-remote option %s is not allowed" % _short(w, 30))
            continue
        pos.append(w)
    if pos and pos[0] != "origin":
        return _git_deny("git ls-remote may only use the remote origin")
    for p in pos[1:]:
        if not _PATTERN.match(p):
            return _git_deny("the ls-remote pattern is not a plain ref pattern")
    return None


def _git_remote(rest, prefix):
    if rest == ["get-url", "origin"]:
        return None
    return _git_deny("only 'git remote get-url origin' is allowed")


def _parse_checkout(rest, prefix="claude/"):
    """Return (error, info). info: create, start, branch, paths."""
    info = {"create": None, "start": None, "branch": None, "paths": None}
    if "--" in rest:
        i = rest.index("--")
        before, after = rest[:i], rest[i + 1:]
        for w in before:
            if w not in ("-q", "--quiet"):
                return _git_deny("only 'git checkout -- <paths>' may restore files (from the index)"), None
        if not after:
            return _git_deny("git checkout -- needs at least one path"), None
        info["paths"] = after
        return None, info
    pos = []
    track = False
    i = 0
    while i < len(rest):
        w = rest[i]
        if w in ("-b", "-B"):
            if info["create"] is not None or i + 1 >= len(rest):
                return _git_deny("git checkout -b takes one new %s branch name" % prefix), None
            info["create"] = rest[i + 1]
            i += 2
            continue
        if w in ("-q", "--quiet"):
            i += 1
            continue
        if w in ("--track", "-t", "--no-track"):
            track = True
            i += 1
            continue
        if w.startswith("-"):
            return _git_deny("git checkout option %s is not allowed" % _short(w, 30)), None
        pos.append(w)
        i += 1
    if info["create"] is not None:
        if not is_agent_branch(info["create"], prefix):
            return _git_deny("new branches must be under %s" % prefix), None
        if len(pos) > 1:
            return _git_deny("git checkout -b takes at most one start point"), None
        if pos:
            if not _REV.match(pos[0]):
                return _git_deny("the start point is not a plain revision"), None
            info["start"] = pos[0]
        return None, info
    if track:
        return _git_deny("--track needs -b <%s branch>" % prefix), None
    if len(pos) != 1 or not is_agent_branch(pos[0], prefix):
        return _git_deny("git checkout may only switch to a %s branch (or restore paths after --)" % prefix), None
    info["branch"] = pos[0]
    return None, info


def _parse_switch(rest, prefix="claude/"):
    info = {"create": None, "start": None, "branch": None, "paths": None}
    pos = []
    track = False
    i = 0
    while i < len(rest):
        w = rest[i]
        if w in ("-c", "-C", "--create", "--force-create"):
            if info["create"] is not None or i + 1 >= len(rest):
                return _git_deny("git switch -c takes one new %s branch name" % prefix), None
            info["create"] = rest[i + 1]
            i += 2
            continue
        if w in ("-q", "--quiet"):
            i += 1
            continue
        if w in ("--track", "-t", "--no-track"):
            track = True
            i += 1
            continue
        if w.startswith("-"):
            return _git_deny("git switch option %s is not allowed" % _short(w, 30)), None
        pos.append(w)
        i += 1
    if info["create"] is not None:
        if not is_agent_branch(info["create"], prefix):
            return _git_deny("new branches must be under %s" % prefix), None
        if len(pos) > 1:
            return _git_deny("git switch -c takes at most one start point"), None
        if pos:
            if not _REV.match(pos[0]):
                return _git_deny("the start point is not a plain revision"), None
            info["start"] = pos[0]
        return None, info
    if track:
        return _git_deny("--track needs -c <%s branch>" % prefix), None
    if len(pos) != 1 or not is_agent_branch(pos[0], prefix):
        return _git_deny("git switch may only switch to a %s branch" % prefix), None
    info["branch"] = pos[0]
    return None, info


def _git_checkout(rest, prefix):
    err, _ = _parse_checkout(rest, prefix)
    return err


def _git_switch(rest, prefix):
    # -c and -C mean "create" here; _git_common has not seen them (see _check_git).
    err, _ = _parse_switch(rest, prefix)
    return err


def _git_restore(rest, prefix):
    paths = []
    after_dd = False
    for w in rest:
        if after_dd:
            paths.append(w)
            continue
        if w == "--":
            after_dd = True
            continue
        if w.startswith("-"):
            if w in ("--staged", "-S", "--worktree", "-W", "-q", "--quiet"):
                continue
            return _git_deny("git restore option %s is not allowed (no --source)" % _short(w, 30))
        paths.append(w)
    if not paths:
        return _git_deny("git restore needs at least one path")
    return None


def _git_branch(rest, prefix):
    pos = []
    listing = False
    list_flag = False
    creating_flags = False
    i = 0
    while i < len(rest):
        w = rest[i]
        name = w.split("=", 1)[0] if w.startswith("--") else w
        if w in _BRANCH_LIST_FLAGS:
            listing = True
            if w in ("-l", "--list"):
                list_flag = True
            i += 1
            continue
        if w in _BRANCH_LIST_VALUE:
            if i + 1 >= len(rest) or rest[i + 1].startswith("-"):
                return _git_deny("%s needs a value" % w)
            listing = True
            i += 2
            continue
        if "=" in w and name in _BRANCH_LIST_EQ:
            listing = True
            i += 1
            continue
        if w in ("--color", "--column"):
            listing = True
            i += 1
            continue
        if w in _BRANCH_CREATE_FLAGS:
            creating_flags = True
            i += 1
            continue
        if w.startswith("-"):
            return _git_deny("git branch option %s is not allowed (list or create %s branches only)"
                             % (_short(w, 30), prefix))
        pos.append(w)
        i += 1
    if listing:
        if creating_flags:
            return _git_deny("git branch cannot list and create at once")
        if pos and not list_flag:
            return _git_deny("git branch may list (patterns need --list) or create a %s branch" % prefix)
        for p in pos:
            if not _PATTERN.match(p):
                return _git_deny("the branch pattern is not a plain pattern")
        return None
    if not pos:
        return _git_deny("name the %s branch to create" % prefix) if creating_flags else None
    if not is_agent_branch(pos[0], prefix):
        return _git_deny("new branches must be under %s" % prefix)
    if len(pos) > 2:
        return _git_deny("git branch takes a name and at most one start point")
    if len(pos) == 2 and not _REV.match(pos[1]):
        return _git_deny("the start point is not a plain revision")
    return None


def _git_grep(rest, prefix):
    """git grep reads tracked files only; no pager and no pattern file."""
    after_dd = False
    for w in rest:
        if after_dd:
            continue
        if w == "--":
            after_dd = True
            continue
        if w.startswith("--"):
            name = w.split("=", 1)[0]
            if name != "--or" and len(name) > 2 and "--open-files-in-pager".startswith(name):
                return _git_deny("git grep may not open a pager (--open-files-in-pager)")
            if len(name) > 2 and "--file".startswith(name) and name not in ("--f",):
                return _git_deny("git grep reads no pattern file (--file); give patterns with -e")
            continue
        if re.match(r"^-[A-Za-z0-9]", w):
            for ch in w[1:]:
                if ch == "e":
                    break  # the rest of the word is the pattern
                if ch == "O":
                    return _git_deny("git grep may not open a pager (-O)")
                if ch == "f":
                    return _git_deny("git grep reads no pattern file (-f); give patterns with -e")
    return None


def _git_file_options(sub, rest):
    """Deny the options of _GIT_SUB_DENIED_LONG and _GIT_SUB_DENIED_SHORT (before --)."""
    longs = _GIT_SUB_DENIED_LONG.get(sub, ())
    shorts = _GIT_SUB_DENIED_SHORT.get(sub, "")
    values = _GIT_SHORT_VALUE.get(sub, "")
    for w in rest:
        if w == "--":
            break
        if w.startswith("--"):
            name = w.split("=", 1)[0]
            if len(name) > 2 and any(d.startswith(name) for d in longs):
                return _git_deny("git %s option %s is not allowed (it reads a file outside the repository or stages "
                                 "an ignored file)" % (sub, _short(name, 30)))
            continue
        if w.startswith("-") and len(w) > 1:
            for ch in w[1:]:
                if ch in shorts:
                    return _git_deny("git %s option -%s is not allowed (it reads a file outside the repository or "
                                     "stages an ignored file)" % (sub, ch))
                if ch in values:
                    break
    return None


_GIT_HANDLERS = {
    "push": _git_push,
    "grep": _git_grep,
    "fetch": _git_fetch,
    "ls-remote": _git_ls_remote,
    "remote": _git_remote,
    "checkout": _git_checkout,
    "switch": _git_switch,
    "restore": _git_restore,
    "branch": _git_branch,
}


def names_data_branch(word):
    """True when a revision word names the branch data: data, origin/data, refs/heads/data and the
    like (any letter case), alone, in a range a..b or a...b, after ^, or with ~n, ^n, @{...} or
    :path after it. ':/<text>' counts too: git takes the youngest commit of any ref whose message
    matches."""
    w = str(word or "")
    if w.startswith(":/") or w.startswith(":!"):
        return True
    for part in _REV_SPLIT.split(w):
        p = part.lstrip("^")
        for stop in (":", "~", "^", "@{"):
            i = p.find(stop)
            if i >= 0:
                p = p[:i]
        if p.lower() in _DATA_REFS:
            return True
    return False


def _git_data(sub, rest):
    """Deny a git command that reads or fetches the branch data (rule bash-git-data)."""
    if sub not in _DATA_SUBS:
        return None
    rule = "bash-git-data"
    why = ("the branch %s holds vendor snapshots: read one only with scripts/read_snapshot.sh <vendor> <date>, "
           "which copies it into inputs/untrusted/ (docs/CONTRACTS.md section 21)" % DATA_BRANCH)
    values = _VALUE_NEXT.get(sub, ())
    # git grep without -e takes its first plain word as the pattern, not as a revision.
    pattern_first = sub == "grep" and not any(w == "-e" or (w.startswith("-") and not w.startswith("--") and "e" in w)
                                              for w in rest if w != "--")
    skip = False
    for w in rest:
        if skip:
            skip = False
            continue
        if w == "--":
            break
        if w.startswith("--"):
            name, _, value = w.partition("=")
            if sub in _WALK_SUBS and any(name == o or (len(name) > 3 and o.startswith(name)) for o in _ALL_REFS_LONG):
                return (rule, "git %s %s walks every ref, the branch %s too; %s" % (sub, _short(name, 30),
                                                                                    DATA_BRANCH, why))
            if value and name not in values and names_data_branch(value):
                return (rule, why)
            if not value and name in values:
                skip = True
            continue
        if w.startswith("-") and len(w) > 1:
            if sub in _WALK_SUBS and w in _ALL_REFS_SHORT:
                return (rule, "git %s %s walks every reflog, the branch %s too; %s" % (sub, w, DATA_BRANCH, why))
            if w in values or (sub == "grep" and w.endswith("e") and re.match(r"^-[A-Za-z]+\Z", w)):
                skip = True   # the next word is the option's value (git grep -le PATTERN)
            continue
        if pattern_first:
            pattern_first = False
            continue
        if sub == "fetch" and ":" in w:
            if names_data_branch(w.split(":", 1)[0]):
                return (rule, why)
            continue
        if names_data_branch(w):
            return (rule, why)
    return None


def _check_git(args, prefix="claude/"):
    if not args:
        return _git_deny("git needs a subcommand")
    sub = args[0]
    if sub.startswith("-"):
        return _git_deny("git options before the subcommand are not allowed")
    if sub not in GIT_SUBCOMMANDS:
        return _git_deny("git %s is not allowed" % _short(sub, 30))
    rest = args[1:]
    common = rest
    if sub == "switch":
        # -c/-C are git switch's "create" flags; the switch parser checks them.
        common = [w for w in rest if w not in ("-c", "-C")]
    err = _git_common(sub, common)
    if err:
        if sub == "push":
            return ("bash-git-push", err[1])
        return err
    err = _git_file_options(sub, rest)
    if err:
        return err
    err = _git_data(sub, rest)
    if err:
        return err
    handler = _GIT_HANDLERS.get(sub)
    return handler(rest, prefix) if handler else None


# ---------------------------------------------------------------- scripts and gh

def _script_res(core):
    if core == "scripts":
        return _SCRIPT_DIRECT, _SCRIPT_BASH
    c = re.escape(core)
    return (re.compile(r"^(?:\./)?" + c + r"/(" + _SCRIPT_NAME + r")$"),
            re.compile(r"^" + c + r"/(" + _SCRIPT_NAME + r")$"))


def _check_script(words, repo_root, cwd, pk):
    core = pk.core
    direct, via_bash = _script_res(core)
    if words[0] == "bash":
        m = via_bash.match(words[1]) if len(words) > 1 else None
        if not m:
            return ("bash-script", "bash may only run %s/<name>.sh, with no options" % core)
    else:
        m = direct.match(words[0])
        if not m:
            return ("bash-script", "only %s/<name>.sh may run" % core)
    name = m.group(1)
    if name not in pk.scripts:
        return ("bash-script", "%s/%s is not on the session script list (docs/CONTRACTS.md section 10)"
                % (core, _short(name, 40)))
    if not repo_root:
        return ("bash-script", "the repository root is unknown")
    root = os.path.realpath(repo_root)
    if cwd and os.path.realpath(cwd) != root:
        return ("bash-script", "run scripts from the repository root")
    sdir = os.path.realpath(os.path.join(root, *core.split("/")))
    f = os.path.join(root, *(core.split("/") + [name]))
    if not os.path.isfile(f):
        return ("bash-script", "%s/%s does not exist" % (core, _short(name, 40)))
    if os.path.dirname(os.path.realpath(f)) != sdir:
        return ("bash-script", "%s/%s resolves outside %s/" % (core, _short(name, 40), core))
    return None


_PNPM_SPEC = r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)*[A-Za-z0-9_][A-Za-z0-9_.-]*"


def _check_pnpm(args, repo_root, cwd, pk, mode):
    """pnpm with exactly one of the pack's word lists, or its e2e form with named spec files."""
    rule = "bash-pnpm"
    if not args:
        return (rule, "pnpm needs one of the pack's commands")
    for w in args:
        low = w.lower()
        if low in _pack.PNPM_DENIED or low.startswith("cf:") or "deploy" in low or "wrangler" in low:
            return (rule, "pnpm %s is never allowed in a session (dependencies, outside packages and deploys "
                          "are the owner's)" % _short(w, 30))
    if not repo_root:
        return (rule, "the repository root is unknown")
    if cwd and os.path.realpath(cwd) != os.path.realpath(repo_root):
        return (rule, "run pnpm from the repository root")
    words = tuple(args)
    for c in pk.pnpm["commands"]:
        if words == c["words"]:
            if c["modes"] and mode not in c["modes"]:
                return (rule, "pnpm %s runs only in the %s environment" % (" ".join(words), ", ".join(c["modes"])))
            return None
    e2e = pk.pnpm.get("e2e")
    if e2e and words[:len(e2e["words"])] == e2e["words"]:
        specs = words[len(e2e["words"]):]
        if not specs:
            return (rule, "pnpm %s needs one or more spec files under %s; the full suite never runs in a session"
                    % (" ".join(e2e["words"]), e2e["spec_dir"]))
        if len(specs) > e2e["max_specs"]:
            return (rule, "pnpm %s takes at most %d spec files" % (" ".join(e2e["words"]), e2e["max_specs"]))
        spec_re = re.compile("^" + re.escape(e2e["spec_dir"]) + _PNPM_SPEC + re.escape(e2e["spec_suffix"]) + r"\Z")
        for sp in specs:
            if not spec_re.match(sp):
                return (rule, "%s is not a spec file %s<name>%s" % (_short(sp, 60), e2e["spec_dir"],
                                                                    e2e["spec_suffix"]))
        return None
    return (rule, "pnpm %s is not on the pack's pnpm list (docs/CONTRACTS.md section 26.5)" % _short(" ".join(words), 60))


def _check_gh(args, slug, repo_root, cwd, pk=None):
    if not args or args[0] != "api":
        return ("bash-gh", "only 'gh api' is allowed (gh pr, gh issue and the rest are not)")
    ok, rule, reason = ghapi_policy.check(args[1:], slug, repo_root, cwd=cwd, pack=pk)
    return None if ok else (rule, reason)


def check(command, slug, repo_root, cwd=None, pack=None, mode=""):
    """Return (allowed, rule, reason). rule and reason are '' when allowed.

    pack: the lib.pack.Pack (default: the active pack). mode: the session's mode, the value of the
    pack's mode_variable ("" when unset)."""
    pk = pack or _pack.active()
    words, err = split(command)
    if err:
        return (False, err[0], err[1])
    head = words[0]
    if head == "git":
        r = _check_git(words[1:], pk.branch_prefix)
    elif head == "gh":
        r = _check_gh(words[1:], slug, repo_root, cwd, pk)
    elif head == "bash" or head.startswith(pk.core + "/") or head.startswith("./" + pk.core + "/"):
        r = _check_script(words, repo_root, cwd, pk)
    elif head == "pnpm" and pk.pnpm:
        r = _check_pnpm(words[1:], repo_root, cwd, pk, mode or "")
    elif pk.pnpm:
        r = ("bash-command",
             "only git, gh api, %s/<name>.sh and the pack's pnpm commands may run in this session; %s is not "
             "allowed" % (pk.core, _short(head, 40)))
    else:
        r = ("bash-command",
             "only git, gh api and %s/<name>.sh may run in this session; %s is not allowed" % (pk.core, _short(head, 40)))
    if r is None:
        return (True, "", "")
    return (False, r[0], r[1])


def worktree_sources(command, pack=None):
    """For an allowed git checkout or switch, the revisions it would check out.

    Returns a list of (kind, value): ("branch", name) for a switch to an existing
    branch (local first, else origin/<name>), ("rev", expr) for a start point.
    An empty list means the command writes no other commit into the working tree.
    """
    words, err = split(command)
    if err or len(words) < 2 or words[0] != "git":
        return []
    prefix = (pack or _pack.active()).branch_prefix
    sub, rest = words[1], words[2:]
    if sub == "checkout":
        err, info = _parse_checkout(rest, prefix)
    elif sub == "switch":
        err, info = _parse_switch(rest, prefix)
    else:
        return []
    if err or info is None:
        return []
    if info["branch"]:
        return [("branch", info["branch"])]
    if info["start"]:
        return [("rev", info["start"])]
    return []


def branch_sources(command, pack=None):
    """For an allowed git branch NAME START, [("rev", START)]: the commit the new branch points at. It writes nothing
    into the working tree, but a later switch to it would, so the hook checks it as it checks a checkout (review of
    template PR #1, finding M2). [] for a listing, a branch from HEAD, or a command that is not an allowed git branch.
    """
    words, err = split(command)
    if err or len(words) < 2 or words[0] != "git" or words[1] != "branch":
        return []
    rest = words[2:]
    if _git_branch(rest, (pack or _pack.active()).branch_prefix) is not None:
        return []
    if any(w not in _BRANCH_CREATE_FLAGS for w in rest if w.startswith("-")):
        return []  # a listing
    pos = [w for w in rest if not w.startswith("-")]
    return [("rev", pos[1])] if len(pos) == 2 else []


def push_sources(command, pack=None):
    """For an allowed git push, the local revisions it sends (refspec sources).

    "git push origin claude/x" sends the local branch claude/x; "HEAD:claude/x" sends
    HEAD. An empty list means the command is not an allowed push.
    """
    words, err = split(command)
    if err or len(words) < 2 or words[0] != "git" or words[1] != "push":
        return []
    if _check_git(words[1:], (pack or _pack.active()).branch_prefix) is not None:
        return []
    pos = [w for w in words[2:] if not w.startswith("-")]
    out = []
    for spec in pos[1:]:
        src = spec.split(":", 1)[0] if ":" in spec else spec
        if src and src not in out:
            out.append(src)
    return out


def push_refspecs(command, pack=None):
    """For an allowed git push, [(source revision, destination branch)], once each.

    "git push origin eng/x" gives ("eng/x", "eng/x"); "HEAD:refs/heads/eng/x" gives ("HEAD", "eng/x").
    An empty list means the command is not an allowed push."""
    words, err = split(command)
    if err or len(words) < 2 or words[0] != "git" or words[1] != "push":
        return []
    if _check_git(words[1:], (pack or _pack.active()).branch_prefix) is not None:
        return []
    pos = [w for w in words[2:] if not w.startswith("-")]
    out = []
    for spec in pos[1:]:
        src, dst = spec.split(":", 1) if ":" in spec else (spec, spec)
        if dst.startswith("refs/heads/"):
            dst = dst[len("refs/heads/"):]
        if src and (src, dst) not in out:
            out.append((src, dst))
    return out


# git commit options that take the next word as their value (when not written with =), and the
# options that widen a commit to changes in the working tree. git accepts a unique abbreviation of
# a long option, so a prefix of three or more characters counts.
_COMMIT_VALUE_LONG = ("--message", "--file", "--template", "--author", "--date", "--cleanup", "--fixup",
                      "--squash", "--trailer", "--reuse-message", "--reedit-message", "--pathspec-from-file")
_COMMIT_WIDE_LONG = ("--all", "--include", "--only", "--interactive", "--patch")
_COMMIT_WIDE_SHORT = "aiop"
_ADD_ALL_LONG = ("--all", "--no-ignore-removal")
_ADD_UPDATE_LONG = ("--update",)


def _prefix_of(name, options):
    return len(name) > 2 and any(o.startswith(name) for o in options)


def stage_scope(command, pack=None):
    """What an allowed git add or git commit stages or commits, or None for any other command.

    Returns {"sub": "add" | "commit", "pathspecs": [...], "all": bool, "update": bool, "wide": bool}.
    add: all is -A (every change, untracked files included), update is -u (tracked files only).
    commit: wide is -a, -i, -o, -p or a path argument (the commit takes changes from the working tree,
    not only from the index). The pathspecs are the words git reads as paths, relative to the
    current folder."""
    words, err = split(command)
    if err or len(words) < 2 or words[0] != "git" or words[1] not in ("add", "commit"):
        return None
    if _check_git(words[1:], (pack or _pack.active()).branch_prefix) is not None:
        return None
    sub, rest = words[1], words[2:]
    out = {"sub": sub, "pathspecs": [], "all": False, "update": False, "wide": False}
    i = 0
    while i < len(rest):
        w = rest[i]
        if w == "--":
            out["pathspecs"].extend(rest[i + 1:])
            break
        if w.startswith("--"):
            name = w.split("=", 1)[0]
            if sub == "add":
                out["all"] = out["all"] or _prefix_of(name, _ADD_ALL_LONG)
                out["update"] = out["update"] or _prefix_of(name, _ADD_UPDATE_LONG)
            else:
                out["wide"] = out["wide"] or _prefix_of(name, _COMMIT_WIDE_LONG)
                if "=" not in w and _prefix_of(name, _COMMIT_VALUE_LONG):
                    i += 1  # the next word is the value
            i += 1
            continue
        if w.startswith("-") and len(w) > 1:
            for k, ch in enumerate(w[1:]):
                if sub == "add":
                    out["all"] = out["all"] or ch == "A"
                    out["update"] = out["update"] or ch == "u"
                    continue
                if ch in _COMMIT_WIDE_SHORT:
                    out["wide"] = True
                if ch in _GIT_SHORT_VALUE["commit"]:
                    if k == len(w) - 2:
                        i += 1  # the value is the next word
                    break
            i += 1
            continue
        out["pathspecs"].append(w)
        i += 1
    if sub == "commit" and out["pathspecs"]:
        out["wide"] = True
    return out
