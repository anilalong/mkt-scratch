#!/usr/bin/env python3
"""Claude Code hooks for the marketing department.

Run by .claude/hooks/hooks.sh <Event> with the hook input JSON on stdin. Events:
PreToolUse, PostToolUse, PostToolUseFailure, Stop, ConfigChange. See
docs/CONTRACTS.md sections 1, 7, 9 and 10, and docs/claude-code-facts.md for the
input and output formats.

Roles (section 1): doer and control get the policy. owner-local (your own machine)
gets nothing: every call is allowed and nothing is written.

PreToolUse checks, in order; the first deny wins:
  (a) kill switch, every tool       control/kill.yaml on control-state, 60-second cache
  (b) session budget, doer only     401st call, or 45 minutes after the first call
  (c) tool allowlist                ALLOWED_TOOLS only; every other tool (Monitor,
                                    RemoteTrigger, any mcp__ tool, ...) is denied
  (d) Agent and Task                no nesting; control agents only for ROLE=control;
                                    doer: only agents with a file in .claude/agents/;
                                    control: only control agents with such a file
  (e) Bash                          scripts/lib/bash_policy.py, then the worktree guard (for a
                                    checkout, a switch and git branch NAME START: the target's
                                    changes since main, and its hook paths equal to main's); for
                                    git add and git commit the paths they stage or commit, and
                                    for git push the paths its commits change, its hook paths
                                    and the result cards they carry
  (f) Write, Edit, MultiEdit        doer: the doer-writable paths of section 3, after
                                    resolving symlinks (a pack's path classes as main holds
                                    them, trusted_pack). The session's mode narrows them: a talk
                                    session (the pack's mode_variable is `talk`, set by the talk
                                    cloud environment) writes directives/<date>-<n>.md and nothing
                                    else, and no other session writes a directive (section 27.4).
                                    git add, git commit and git push follow the same rule.
  (g) control paths                 control only: Write, Edit and MultiEdit only on the
                                    verdict file .mkt/control/<kind>.json; Read, Glob and
                                    Grep only inside the repository, never in .git/ (and Read
                                    of Claude Code's own saved tool results)
A deny exits 0 with the deny JSON and appends a deny:<rule> audit line.
PostToolUse appends an allow line, PostToolUseFailure a fail line. Stop neither blocks nor counts a
block while a subagent of the session runs in the background, so the session can end its turn to wait
for the hand-back. The Stop input's background_tasks list decides when Claude Code sends it and every
entry has a known type. Otherwise PostToolUse tracks launches: an Agent result in the main session with status async_launched adds
one pending launch to the Stop state, and a SubagentHandback inside a subagent removes one (at most
STOP_WAIT_SECONDS after the newest launch).

Fail closed: for doer and control, any unexpected error in PreToolUse denies the
call (rule hook-error), and in ConfigChange blocks the change.

Packs (docs/CONTRACTS.md section 26): the hooks find the core folder (scripts/, or eng/core/ in a
pack installed by scripts/template_sync.sh --pack) through the pack file at a place PACK_FILES
names, and read the pack's values from lib/pack.py: the session budget, the branch prefix, the
script list, the pnpm commands, the kill roles, the card folder and ids, the path classes and the
control verdict files. No pack file: the marketing layout and values. Two pack files, or one that
names no valid core folder: every call is denied (hook-error).
"""

import errno
import json
import math
import os
import re
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_ROOT = os.path.dirname(os.path.dirname(HERE))

# The marketing pack's session budget; budget_rule reads the active pack's (eng: 600 calls, 120 minutes).
BUDGET_MAX_CALLS = 400
BUDGET_MAX_SECONDS = 45 * 60
STOP_MAX_BLOCKS = 2
# How long Stop waits for a background subagent after the newest launch. After this, pending
# launches are ignored, so a lost hand-back never turns the card check off for good.
STOP_WAIT_SECONDS = 30 * 60
HOOK_DEADLINE = 25.0  # seconds; the settings give each hook 30
LOCK_TIMEOUT = 5.0
GIT_TIMEOUT = 10.0

WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
AGENT_TOOLS = ("Agent", "Task")
OTHER_SHELL_TOOLS = ("PowerShell",)
CONFIG_ALLOW_SOURCES = ("policy_settings",)

# The tools the flows use (docs/CONTRACTS.md section 9). Any other tool is denied for
# doer and control, so a new or unnamed tool that can run commands, open sockets or
# message out (Monitor, RemoteTrigger, SendMessage, CronCreate, ...) never runs.
ALLOWED_TOOLS = (
    "Read", "Glob", "Grep", "Write", "Edit", "MultiEdit", "Bash", "Agent", "Task", "Skill",
    # bookkeeping: no side effect outside the session
    "TodoWrite", "ToolSearch", "TaskCreate", "TaskGet", "TaskList", "TaskUpdate", "AskUserQuestion",
    # A cloud subagent returns its answer to the parent session through this tool; denying it
    # leaves every /make subagent call without a result. Seen in the Day 0 hook spike
    # (2026-10-19, routine on claude.ai, Claude Code in the cloud image); local runs do not use it.
    "SubagentHandback",
)
# MCP tools (mcp__<server>__<tool>) a session may call. Empty in release 1.
MCP_ALLOWED = ()

# The verdict files a control model job writes (scripts/control/verdict.py FILE_NAMES); a
# control session may write nothing else (docs/CONTRACTS.md section 16.3). This is the marketing
# pack's control_files; control_path_rule reads the active pack's.
CONTROL_VERDICT_FILES = (".mkt/control/control-check.json", ".mkt/control/premortem.json",
                         ".mkt/control/sweep.json", ".mkt/control/scorecard.json", ".mkt/control/report.json")

# Where a pack file may sit, relative to the repository root (lib/pack.py PACK_FILES; tests/packs
# keeps the two equal). The pack file names its core folder, which holds lib/.
PACK_FILES = ("pack.json", "eng/pack.json")
_CORE_NAME = re.compile(r"^(?:[a-z][a-z0-9-]{0,19}/)?[a-z][a-z0-9_-]{0,19}\Z")
READ_TOOLS = ("Read", "Glob", "Grep")

_AGENT_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}\Z")
_SAFE_CARD_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}\Z")


class HookTimeout(Exception):
    pass


# ---------------------------------------------------------------- role

def remote_env(env):
    return "CLAUDE_CODE_REMOTE" in env or "GITHUB_ACTIONS" in env


def effective_role(env):
    """doer, control or owner-local (docs/CONTRACTS.md section 1)."""
    role = env.get("ROLE", "")
    if role in ("doer", "control"):
        return role
    if remote_env(env):
        return "doer"
    return "owner-local"


def test_mode(env):
    """Test overrides count only with MKT_HOOK_TEST=1 and outside cloud and Actions runs."""
    return env.get("MKT_HOOK_TEST") == "1" and not remote_env(env)


# ---------------------------------------------------------------- context

def core_dir(root):
    """The core folder (it holds lib/) of the pack installed in root: scripts/ when no pack file
    exists, else the core the pack file names. Raises RuntimeError for two pack files or a pack
    file that names no core folder under its own folder (the caller denies)."""
    found = [f for f in PACK_FILES if os.path.isfile(os.path.join(root, *f.split("/")))]
    if not found:
        return os.path.join(root, "scripts")
    if len(found) > 1:
        raise RuntimeError("more than one pack file (%s)" % ", ".join(found))
    with open(os.path.join(root, *found[0].split("/")), encoding="utf-8") as f:
        data = json.load(f)
    core = data.get("core") if isinstance(data, dict) else None
    if not isinstance(core, str) or not _CORE_NAME.match(core) or os.path.dirname(core) != os.path.dirname(found[0]):
        raise RuntimeError("%s names no core folder under its own folder" % found[0])
    return os.path.join(root, *core.split("/"))


class Libs(object):
    def __init__(self):
        scripts = core_dir(TEMPLATE_ROOT)
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        from lib import audit, bash_policy, cards, killswitch, pack, paths, pii, repo, spec
        self.pack = pack.active()
        self.pack_lib = pack
        self.audit = audit
        self.bash_policy = bash_policy
        self.cards = cards
        self.killswitch = killswitch
        self.paths = paths
        self.pii = pii
        self.repo = repo
        self.spec = spec


class Context(object):
    def __init__(self, event, env, libs):
        self.event = event
        self.env = env
        self.L = libs
        self.started = time.monotonic()
        self.role = effective_role(env)
        self.test = test_mode(env)
        self.pack = libs.pack
        self.root = self._root()
        self.now = self._now()
        self._slug = None
        self._slug_done = False
        self._state_dir = None

    def _root(self):
        d = self.env.get("CLAUDE_PROJECT_DIR", "")
        if d and os.path.isdir(d):
            return os.path.realpath(d)
        return os.path.realpath(TEMPLATE_ROOT)

    def _now(self):
        if self.test and self.env.get("MKT_NOW"):
            return float(self.env["MKT_NOW"])
        return time.time()

    def override(self, name):
        if self.test and self.env.get(name):
            return self.env[name]
        return None

    def remaining(self, cap):
        left = HOOK_DEADLINE - (time.monotonic() - self.started)
        if left <= 0.5:
            raise HookTimeout("the hook ran out of time")
        return min(cap, left)

    def state_dir(self):
        """The hook state (the kill cache, the session budget, the Stop counts): mkt-hooks in the repository's git
        common dir, or $TMPDIR/mkt-hooks when the root is not in a git repository (MKT_STATE_DIR in tests).

        Review of template PR #1, finding M3: in an engineering session, pnpm runs code that the session wrote, inside
        the Bash sandbox. Whether that sandbox may write $TMPDIR is not documented here (not verified). A process that
        could write there could keep the kill cache at "no rows" (it is trusted for 60 seconds) or reset the budget.
        The eng pack's sandbox settings deny writes to .git (that the sandbox enforces it is not verified:
        packs/eng/COMPAT.md row EF7, drill I step 4), the Write tool never writes git metadata, and no allowed git
        command writes a file of this name, so the state lives there."""
        if self._state_dir:
            return self._state_dir
        d = self.override("MKT_STATE_DIR") or self._default_state_dir()
        os.makedirs(d, mode=0o700, exist_ok=True)
        st = os.lstat(d)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise RuntimeError("the hook state directory is not a plain directory")
        if hasattr(os, "getuid") and st.st_uid != os.getuid():
            raise RuntimeError("the hook state directory belongs to another user")
        self._state_dir = d
        return d

    def _default_state_dir(self):
        try:
            rc, out = git(self, ["rev-parse", "--git-common-dir"])
        except FileNotFoundError:
            rc, out = 1, b""    # no git at all: no repository to keep it in
        common = out.decode("utf-8", "surrogateescape").strip() if rc == 0 else ""
        if common:
            return os.path.join(os.path.realpath(os.path.join(self.root, common)), "mkt-hooks")
        return os.path.join(self.env.get("TMPDIR") or "/tmp", "mkt-hooks")

    def audit_dir(self):
        return self.override("MKT_AUDIT_DIR")

    def mode(self):
        """The session's mode: the value of the pack's mode_variable, set by the cloud environment
        (eng: ENG_MODE=verify in the verify environment); "" when the pack names none."""
        name = self.pack.mode_variable
        return self.env.get(name, "") if name else ""

    def kill_file(self):
        return self.override("MKT_KILL_FILE")

    def slug(self):
        if not self._slug_done:
            self._slug = self.L.repo.repo_slug(self.root, allow_test_override=self.test)
            self._slug_done = True
        return self._slug


def _short(text, n=80):
    text = str(text)
    return text if len(text) <= n else text[: n - 3] + "..."


def _names(ctx, items, n=3, width=160):
    """The first n file names for a deny message, each written with escapes for a line break, a control or invisible
    character or a byte that is not UTF-8 (lib/pack.py safe_text), so a name cannot bend the message."""
    return _short(ctx.L.pack_lib.safe_text(", ".join(list(items)[:n])), width)


# ---------------------------------------------------------------- state files

class Locked(object):
    """An exclusive flock on <path>, with a timeout."""

    def __init__(self, path, ctx):
        self.path = path
        self.ctx = ctx
        self.fd = None

    def __enter__(self):
        import fcntl
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        deadline = time.monotonic() + self.ctx.remaining(LOCK_TIMEOUT)
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError as e:
                if e.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                    os.close(self.fd)
                    raise
                if time.monotonic() >= deadline:
                    os.close(self.fd)
                    raise HookTimeout("a hook state lock stayed busy")
                time.sleep(0.01)

    def __exit__(self, *exc):
        import fcntl
        try:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        finally:
            os.close(self.fd)
        return False


def read_state(path):
    """('missing', None), ('ok', dict) or ('bad', None)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        if isinstance(e, OSError) and e.errno == errno.ENOENT:
            return "missing", None
        return "bad", None
    return ("ok", data) if isinstance(data, dict) else ("bad", None)


def write_state(path, data):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


# ---------------------------------------------------------------- git

def git(ctx, args):
    env = dict(os.environ)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_TERMINAL_PROMPT"] = "0"
    p = subprocess.run(["git", "-C", ctx.root] + list(args), stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=ctx.remaining(GIT_TIMEOUT), env=env)
    return p.returncode, p.stdout


def rev(ctx, expr):
    rc, out = git(ctx, ["rev-parse", "--verify", "--quiet", expr + "^{commit}"])
    sha = out.decode("ascii", "replace").strip()
    return sha if rc == 0 and sha else None


def trusted_main(ctx):
    for ref in ("refs/remotes/origin/main", "refs/heads/main"):
        sha = rev(ctx, ref)
        if sha:
            return sha
    return None


def trusted_pack(ctx):
    """The pack with the path classes of trusted main, for the git rules (stage, push, checkout).

    The working tree's path classes file can change on disk without the Write tool (code that a
    pnpm command runs), so the git rules read the classes as main holds them. Marketing's classes
    are coded in lib/paths.py: the pack as it is. A pack whose main has no path classes file yet
    (before the install merges) uses the file on disk. Raises an error (the hook denies) when main's
    file cannot be read or parsed."""
    if getattr(ctx, "_trusted_pack", None) is not None:
        return ctx._trusted_pack
    pk = ctx.pack
    if pk.paths_source == "builtin":
        ctx._trusted_pack = pk
        return pk
    base = trusted_main(ctx)
    rel = pk.path(pk.paths_source)
    rc, out = git(ctx, ["cat-file", "-e", "%s:%s" % (base, rel)]) if base else (1, b"")
    if rc != 0:
        ctx._trusted_pack = pk
        return pk
    rc, out = git(ctx, ["cat-file", "blob", "%s:%s" % (base, rel)])
    if rc != 0:
        raise RuntimeError("the path classes file of main cannot be read")
    import copy
    tp = copy.copy(pk)
    tp._policy = ctx.L.pack_lib.PathPolicy(json.loads(out.decode("utf-8")), where=rel + " on main")
    ctx._trusted_pack = tp
    return tp


# ---------------------------------------------------------------- PreToolUse rules

def kill_rule(ctx, agent_type):
    ks = ctx.L.killswitch
    try:
        rows = ks.load_rows(
            ctx.slug(), ctx.state_dir(), ctx.now, kill_file=ctx.kill_file(),
            fetch=lambda slug: ks.fetch_gh(slug, timeout=ctx.remaining(ks.FETCH_TIMEOUT)))
    except ks.KillUnreadable as e:
        return ("kill-unreadable",
                "control/kill.yaml could not be read (%s); every call is denied until it can be" % _short(e, 120))
    row = ks.first_match(rows, agent_type, lambda a: ctx.L.spec.pod_of(a, ctx.root), roles=ctx.pack.kill_roles)
    if row is None:
        return None
    target = (", target " + row["target"]) if row.get("target") else ""
    return ("kill-switch", "a kill row (scope %s%s) covers this call: %s"
            % (row["scope"], target, _short(row.get("reason") or "no reason given", 120)))


def budget_rule(ctx, session_id):
    if not isinstance(session_id, str) or not session_id:
        return ("hook-input", "the hook input has no session_id, so the session budget cannot be kept")
    path = os.path.join(ctx.state_dir(), "budget-%s.json" % ctx.L.audit.sanitize_session(session_id))
    with Locked(path + ".lock", ctx):
        status, state = read_state(path)
        if status == "missing":
            state = {"first": ctx.now, "count": 0}
        elif status == "bad":
            return ("budget", "the session budget state is unreadable; the session is stopped")
        try:
            first = float(state["first"])
            count = int(state["count"]) + 1
        except (KeyError, TypeError, ValueError):
            return ("budget", "the session budget state is unreadable; the session is stopped")
        write_state(path, {"first": first, "count": count})
    max_calls, max_seconds = ctx.pack.budget_calls, ctx.pack.budget_seconds
    if count > max_calls:
        return ("budget", "this session has made %d tool calls; the limit is %d" % (count, max_calls))
    if ctx.now - first >= max_seconds:
        return ("budget", "this session started %d minutes ago; the limit is %d minutes"
                % (int((ctx.now - first) // 60), max_seconds // 60))
    return None


def tool_rule(tool):
    """Deny every tool outside ALLOWED_TOOLS, and every MCP tool outside MCP_ALLOWED."""
    if tool.startswith("mcp__"):
        if tool in MCP_ALLOWED:
            return None
        return ("tool-not-allowed", "MCP tools are not allowed in this session (none is on the allowlist)")
    if tool in ALLOWED_TOOLS:
        return None
    return ("tool-not-allowed", "%s is not on the session tool allowlist (docs/CONTRACTS.md section 9)"
            % _short(tool, 60))


def agent_rule(ctx, tool_input, agent_type):
    if agent_type:
        return ("agent-depth", "a subagent may not start another subagent")
    background = tool_input.get("run_in_background")
    if background is not None and background is not False:
        # No flow starts a subagent in the background on purpose (COMPAT.md item 233). This blocks only an
        # explicit request: a subagent that Claude Code starts in the background by default is handled by
        # the Stop logic (background_tasks, else the tracked launches).
        return ("agent-background",
                "call the Agent tool without run_in_background; the skills wait for each subagent")
    st = tool_input.get("subagent_type")
    controls = set(ctx.L.spec.control_ids(ctx.root))
    if isinstance(st, str) and st.strip().lower() in controls and ctx.role != "control":
        return ("agent-control", "control agents run only in the control workflows (ROLE=control)")
    if ctx.role == "control":
        # docs/CONTRACTS.md section 16.3: a control model job may start only the control
        # agents, by their exact id, and only those with a file in .claude/agents/.
        if not isinstance(st, str) or st not in controls:
            return ("agent-type", "under ROLE=control only a control agent (%s) may run as a subagent"
                    % ", ".join(sorted(controls)))
    elif ctx.role != "doer":
        return None
    if not isinstance(st, str) or not st:
        return ("agent-type", "name a subagent_type that has a file in .claude/agents/")
    if not _AGENT_NAME.match(st):
        return ("agent-type", "the subagent_type is not a plain agent id")
    agents_dir = os.path.join(ctx.root, ".claude", "agents")
    try:
        names = os.listdir(agents_dir)
    except OSError:
        names = []
    fname = st + ".md"
    path = os.path.join(agents_dir, fname)
    if (fname not in names or not os.path.isfile(path)
            or os.path.dirname(os.path.realpath(path)) != os.path.realpath(agents_dir)):
        return ("agent-type", "%s is not an awake agent (no .claude/agents/%s); built-in agents are not allowed"
                % (_short(st, 64), fname))
    return agent_on_main(ctx, st, path)


AGENT_MAIN_RULE = "agent-not-main"


def agent_on_main(ctx, agent_id, path):
    """Deny (rule agent-not-main) unless trusted main holds .claude/agents/<id>.md byte for byte as the working tree.

    Review of template PR #1 (verifier of finding M2). The Agent rule read only the working tree. .claude/agents/ is
    not a hook path (a plan branch's wake renames agents), so a branch cut before main paused an agent passes
    git-behind-main and still holds the agent's file: after a switch to it, a session could start the paused agent,
    or, when main changed the file since, the older text (its tools, model and instructions). A wake on an unmerged
    plan or intake branch counts only once the owner merges it. With no main to read (no origin/main and no main),
    the working tree decides, as before."""
    base = trusted_main(ctx)
    if not base:
        return None
    rel = ".claude/agents/%s.md" % agent_id
    rc, out = git(ctx, ["cat-file", "blob", "%s:%s" % (base, rel)])
    if rc != 0:
        return (AGENT_MAIN_RULE, "%s is not awake on origin/main (no %s there): main paused it after this branch was "
                "cut, or the plan that wakes it has not merged. A session starts only the agents main has awake. "
                "Skip this item, and ask the owner to press Update branch on its pull request" % (
                    _short(agent_id, 64), rel))
    with open(path, "rb") as f:
        here = f.read()
    if here != out:
        return (AGENT_MAIN_RULE, "%s differs from the copy on origin/main: main changed it after this branch was cut. "
                "A session starts an agent only with main's text. Skip this item, and ask the owner to press Update "
                "branch on its pull request" % rel)
    return None


def tree_violations(ctx, raw):
    """Paths that a doer may not bring into the working tree, from diff-tree -r -z output. The
    path classes are main's (trusted_pack)."""
    paths = ctx.L.paths
    pk = trusted_pack(ctx)
    rename_re = paths.agent_rename_re(pk)
    fields = raw.decode("utf-8", "surrogateescape").split("\0")
    records = []
    i = 0
    while i < len(fields):
        meta = fields[i]
        if not meta:
            i += 1
            continue
        parts = meta[1:].split()
        if not meta.startswith(":") or len(parts) < 5 or i + 1 >= len(fields):
            raise ValueError("unexpected git diff-tree output")
        records.append((parts[0], parts[1], parts[2], parts[3], fields[i + 1]))
        i += 2
    bad = []
    added, deleted = {}, {}
    for srcmode, dstmode, srcsha, dstsha, path in records:
        comps = path.split("/")
        if dstmode in ("120000", "160000"):
            bad.append(path + " (symlink or submodule)")
            continue
        if any(c.lower() == ".git" for c in comps) or comps[-1].lower() in (".gitmodules", ".gitattributes"):
            bad.append(path)
            continue
        if paths.classify(path, pk) != "owner":
            continue
        if rename_re.match(path):
            if dstmode == "000000":
                deleted[path] = srcsha
                continue
            if srcmode == "000000":
                added[path] = dstsha
                continue
        bad.append(path)

    def counterpart(p):
        m = rename_re.match(p)
        other = pk.dormant_dir if m.group(1) == ".claude/agents" else ".claude/agents"
        return "%s/%s.md" % (other, m.group(2))

    for p, sha in sorted(added.items()):
        if deleted.get(counterpart(p)) != sha:
            bad.append(p)
    for p, sha in sorted(deleted.items()):
        if added.get(counterpart(p)) != sha:
            bad.append(p)
    return bad


BEHIND_RULE = "git-behind-main"


def behind_main(ctx, value, commit):
    """Deny (rule git-behind-main) when commit's copy of the hook paths (lib.paths.hook_paths: the settings, the
    hooks, the pack files, the core library, the path classes and the spec) is not byte for byte trusted main's.

    Review of template PR #1, finding M2. The merge-base rule of tree_guard and push_path_rule passes a branch that
    changes nothing since it left main, however old that main is: a commit from before the engineering pack was
    installed has no hooks and no settings at all, and a branch cut from an older main carries that main's hooks.
    After a switch to it, the session would run those hooks, or none. So the target must hold main's copy."""
    base = trusted_main(ctx)
    if not base:
        return (BEHIND_RULE, "main does not resolve, so %s cannot be compared with it" % _short(value, 60))
    specs = [":(literal)" + p.rstrip("/") for p in ctx.L.paths.hook_paths(trusted_pack(ctx))]
    rc, out = git(ctx, ["diff-tree", "-r", "-z", "--no-renames", "--name-only", base, commit, "--"] + specs)
    if rc != 0:
        return (BEHIND_RULE, "%s could not be compared with main" % _short(value, 60))
    names = sorted(set(p for p in out.decode("utf-8", "surrogateescape").split("\0") if p))
    if not names:
        return None
    return (BEHIND_RULE, "%s holds hook files that differ from origin/main (%s): it was cut from an older main, or "
            "main changed them since. A session runs only main's hooks. Skip this branch, and ask the owner to press "
            "Update branch on its pull request (or to delete a branch that has none)" % (
                _short(value, 60), _names(ctx, names)))


def tree_guard(ctx, sources):
    """Deny a checkout or switch that would write protected paths into the working tree.

    A claude/ branch can hold any tree (another session, or anyone with push access,
    can push one), so switching to one could replace the hooks, the settings or
    scripts/*.sh in this session. The guard
    compares the target with its merge base on main and denies owner-only paths
    (except pure agent renames), symlinks, submodules and git metadata. Then the
    target's hook paths must be main's (behind_main). Every ref git could pick for
    the name is checked: the local branch, origin/<name>, and git's own resolution
    (a tag or other ref of the same name). A new branch's start point (git branch
    NAME START) gets the same checks: a later switch to it would write it.
    """
    commits = []
    for kind, value in sources:
        if kind == "branch":
            candidates = ["refs/heads/" + value, "refs/remotes/origin/" + value, value]
        else:
            candidates = [value]
        for c in candidates:
            sha = rev(ctx, c)
            if sha and (value, sha) not in commits:
                commits.append((value, sha))
    # No candidate resolves: git will refuse, or only restore paths from the index.
    for value, commit in commits:
        base = trusted_main(ctx)
        if base:
            rc, out = git(ctx, ["merge-base", base, commit])
            frm = out.decode("ascii", "replace").strip()
            if rc != 0 or not frm:
                return ("git-tree-guard", "%s shares no history with main; it cannot be checked out" % _short(value, 60))
        else:
            frm = rev(ctx, "HEAD")
            if not frm:
                return ("git-tree-guard", "HEAD does not resolve, so the checkout cannot be inspected")
        rc, out = git(ctx, ["diff-tree", "-r", "-z", "--no-renames", frm, commit])
        if rc != 0:
            return ("git-tree-guard", "the checkout could not be inspected")
        bad = tree_violations(ctx, out)
        if bad:
            return ("git-tree-guard", "%s changes protected paths (%s); only the owner may bring them into a working tree"
                    % (_short(value, 60), _names(ctx, bad)))
        r = behind_main(ctx, value, commit)
        if r:
            return r
    return None


def _card_errors_at(ctx, commit, rel, tmp):
    """Validation errors of cards/<id>.md as committed in commit (with its actions file)."""
    pk = ctx.pack
    rc, out = git(ctx, ["cat-file", "blob", "%s:%s" % (commit, rel)])
    if rc != 0:
        return ["the card cannot be read from the commit"]
    try:
        text = out.decode("utf-8")
    except UnicodeDecodeError:
        return ["the card cannot be read as UTF-8 text"]
    card_id = rel[len(pk.path("cards/")):-len(".md")]
    root = os.path.join(tmp, card_id)
    os.makedirs(os.path.dirname(pk.local(root, "design/spec.json")))
    os.makedirs(pk.local(root, "actions"))
    with open(pk.local(ctx.root, "design/spec.json"), "rb") as f:
        spec_bytes = f.read()
    with open(pk.local(root, "design/spec.json"), "wb") as f:
        f.write(spec_bytes)
    m = re.search(r"(?m)^brief_id:\s*(%s)\s*$" % pk.brief_id_body, text)
    if m:
        rc, action = git(ctx, ["cat-file", "blob", "%s:%s" % (commit, pk.path("actions/%s.json" % m.group(1)))])
        if rc == 0:
            with open(pk.local(root, "actions/%s.json" % m.group(1)), "wb") as f:
                f.write(action)
    # A cited third-party file whose .flag is in the commit: the card must say instruction_found
    # yes (CONTRACTS.md section 6 item 7). Only the flag's presence matters, not its content.
    for src in ctx.L.cards.untrusted_sources(text, pk):
        rc, _out = git(ctx, ["cat-file", "-e", "%s:%s.flag" % (commit, src)])
        if rc == 0:
            flag = os.path.join(root, *(src + ".flag").split("/"))
            os.makedirs(os.path.dirname(flag), exist_ok=True)
            with open(flag, "wb") as f:
                f.write(b"")
    return ctx.L.cards.validate_card_text(text, card_id=card_id, root=root, pack=pk)


def push_card_rule(ctx, cmd):
    """Deny a git push whose commits carry a result card that fails validation.

    T0 branches get no pull request, so no protected-paths check ever validates their
    cards; this rule is the check for every push. Cards are read from the pushed
    commits, not the working tree.
    """
    import shutil
    import tempfile
    sources = ctx.L.bash_policy.push_sources(cmd, ctx.pack)
    if not sources:
        return None
    cards_dir = ctx.pack.path("cards")
    base = trusted_main(ctx)
    bad = []
    tmp = tempfile.mkdtemp(prefix="mkt-push-cards-")
    try:
        for src in sources:
            commit = rev(ctx, src)
            if not commit:
                continue  # git will refuse the push itself
            if base:
                rc, out = git(ctx, ["diff", "--name-only", "-z", "--no-renames", "--diff-filter=AMT",
                                    "%s...%s" % (base, commit), "--", cards_dir])
            else:
                rc, out = git(ctx, ["ls-tree", "-r", "-z", "--name-only", commit, "--", cards_dir + "/"])
            if rc != 0:
                return ("git-push-card", "the result cards of %s could not be listed" % _short(src, 60))
            for rel in sorted(p for p in out.decode("utf-8", "surrogateescape").split("\0") if p):
                if not ctx.pack.card_path_re.match(rel):
                    continue
                card_id = rel[len(cards_dir) + 1:-len(".md")]
                if card_id in [c for c, _ in bad]:
                    continue
                errors = _card_errors_at(ctx, commit, rel, tmp) if _SAFE_CARD_ID.match(card_id) else \
                    ["the card file name is not a card id"]
                if errors:
                    bad.append((card_id, errors))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not bad:
        return None
    names = ", ".join("%s/%s.md (%d error%s)" % (cards_dir, safe_card_id(ctx, c), len(e), "" if len(e) == 1 else "s")
                      for c, e in bad[:3])
    return ("git-push-card", "the push carries a result card that fails validation: %s. Run %s/card.sh "
            "validate on it, fix it (status failed is a valid card), commit, then push"
            % (_short(names, 200), ctx.pack.core))


def _raw_records(raw):
    """[(dstmode, path)] from git diff --raw -z or diff-tree -r -z output (no renames)."""
    fields = raw.decode("utf-8", "surrogateescape").split("\0")
    out = []
    i = 0
    while i < len(fields):
        meta = fields[i]
        if not meta:
            i += 1
            continue
        parts = meta[1:].split()
        if not meta.startswith(":") or len(parts) < 5 or i + 1 >= len(fields):
            raise ValueError("unexpected git diff output")
        out.append((parts[1], fields[i + 1]))
        i += 2
    return out


def branch_violations(ctx, paths, branch):
    """Department paths that a branch_only row of main's path classes keeps off this branch."""
    policy = trusted_pack(ctx).path_policy()
    if policy is None:
        return []
    return [p for p in paths if policy.classify(p) == "dept" and not policy.branch_ok(p, branch)]


def mode_violations(ctx, paths):
    """Paths the session's mode keeps it from changing (lib.paths.mode_denies, with main's path
    classes): in a talk session every path but a directive, in any other session a directive. The mode
    is a doer session's; a control session has none."""
    if ctx.role != "doer":
        return []
    pk = trusted_pack(ctx)
    mode = ctx.mode()
    return [p for p in paths if ctx.L.paths.mode_denies(p, mode, pk)]


def mode_reason(ctx):
    """What the session's mode allows, for a deny message."""
    if ctx.mode() == ctx.L.paths.TALK_MODE:
        return "a talk session changes only directives/<date>-<n>.md"
    return "only a talk session writes a directive"


def push_path_rule(ctx, cmd):
    """Deny a git push whose commits change a path that a doer may not change.

    A session can change a file on disk without the Write tool: a test, a build step or a config
    that a pnpm command runs is code the session wrote. So the rule reads what the pushed commits
    change, from git, whatever wrote it: the same paths as the tree guard (owner paths except pure
    agent renames, symbolic links, submodules and git metadata), and a department path that its
    branch_only row keeps off the destination branch. Each source is compared with its merge base
    on main. Then its hook paths must be main's (behind_main, rule git-behind-main), so a session
    cannot push a branch that a later session's switch would run older hooks from."""
    pairs = ctx.L.bash_policy.push_refspecs(cmd, ctx.pack)
    if not pairs:
        return None
    base = trusted_main(ctx)
    if not base:
        return ("git-push-path", "main does not resolve, so the pushed commits cannot be inspected")
    for src, dst in pairs:
        commit = rev(ctx, src)
        if not commit:
            continue  # git will refuse the push itself
        rc, out = git(ctx, ["merge-base", base, commit])
        frm = out.decode("ascii", "replace").strip()
        if rc != 0 or not frm:
            return ("git-push-path", "%s shares no history with main; it cannot be pushed" % _short(src, 60))
        rc, out = git(ctx, ["diff-tree", "-r", "-z", "--no-renames", frm, commit])
        if rc != 0:
            return ("git-push-path", "the commits of %s could not be inspected" % _short(src, 60))
        bad = tree_violations(ctx, out)
        bad += branch_violations(ctx, [p for _mode, p in _raw_records(out)], dst)
        if bad:
            return ("git-push-path", "%s changes paths a session may not change (%s); restore them from origin/main, "
                    "commit, then push" % (_short(src, 60), _names(ctx, bad)))
        bad = mode_violations(ctx, [p for _mode, p in _raw_records(out)])
        if bad:
            return ("git-push-path", "%s changes paths this session may not change (%s): %s"
                    % (_short(src, 60), _names(ctx, bad), mode_reason(ctx)))
        r = behind_main(ctx, src, commit)
        if r:
            return r
    return None


def _stage_bad(ctx, records, branch):
    """The paths of [(dstmode, path)] that a doer may not stage or commit (main's path classes)."""
    pk = trusted_pack(ctx)
    rename_re = ctx.L.paths.agent_rename_re(pk)
    bad = []
    for mode, path in records:
        comps = path.split("/")
        if mode in ("120000", "160000"):
            bad.append(path + " (symlink or submodule)")
        elif any(c.lower() == ".git" for c in comps) or comps[-1].lower() in (".gitmodules", ".gitattributes"):
            bad.append(path)
        elif ctx.L.paths.classify(path, pk) == "owner" and not rename_re.match(path):
            # A wake or pause renames an agent file; push_path_rule checks that the content is unchanged.
            bad.append(path)
    bad += branch_violations(ctx, [p for _mode, p in records], branch)
    bad += [p for p in mode_violations(ctx, [p for _mode, p in records]) if p not in bad]
    return bad


def stage_rule(ctx, cmd, cwd):
    """Deny a git add or git commit that would stage or commit a path a doer may not change.

    git add: the changed tracked files and (without -u) the untracked files, not ignored, under its
    pathspecs (the whole tree with -A and no pathspec). git commit: the index, and with -a, -i, -o,
    -p or a path argument also the tracked changes in the working tree. push_path_rule is the last
    check; this one stops the change before it reaches a commit."""
    scope = ctx.L.bash_policy.stage_scope(cmd, ctx.pack)
    if scope is None:
        return None
    sub, specs = scope["sub"], scope["pathspecs"]
    where = []
    if cwd and os.path.isabs(cwd):
        real = os.path.realpath(cwd)
        if real != ctx.root and _inside(real, ctx.root):
            where = ["-C", os.path.relpath(real, ctx.root)]
    tail = (["--"] + specs) if specs else []
    records = []
    if sub == "add":
        if not specs and not scope["all"] and not scope["update"]:
            return None  # git add stages nothing
        rc, out = git(ctx, where + ["diff", "--raw", "-z", "--no-renames", "--no-ext-diff"] + tail)
        if rc != 0:
            return ("git-stage-path", "the changes git add would stage could not be listed")
        records += _raw_records(out)
        if not scope["update"]:
            rc, out = git(ctx, where + ["ls-files", "-z", "--others", "--exclude-standard", "--full-name"] + tail)
            if rc != 0:
                return ("git-stage-path", "the files git add would stage could not be listed")
            for p in out.decode("utf-8", "surrogateescape").split("\0"):
                if not p:
                    continue
                try:
                    link = os.path.islink(os.path.join(ctx.root, *p.split("/")))
                except OSError:
                    link = True
                records.append(("120000" if link else "100644", p))
    else:
        rc, out = git(ctx, ["diff", "--cached", "--raw", "-z", "--no-renames", "--no-ext-diff"])
        if rc != 0:
            return ("git-stage-path", "the index could not be listed")
        records += _raw_records(out)
        if scope["wide"]:
            rc, out = git(ctx, where + ["diff", "--raw", "-z", "--no-renames", "--no-ext-diff"] + tail)
            if rc != 0:
                return ("git-stage-path", "the changes git commit would take could not be listed")
            records += _raw_records(out)
    rc, out = git(ctx, ["symbolic-ref", "--quiet", "--short", "HEAD"])
    branch = out.decode("utf-8", "replace").strip() if rc == 0 else ""
    bad = _stage_bad(ctx, records, branch)
    if bad:
        return ("git-stage-path", "git %s would %s paths a session may not change (%s); restore them with git restore "
                "-- PATH (git restore --staged -- PATH for a staged one)"
                % (sub, "stage" if sub == "add" else "commit", _names(ctx, sorted(set(bad)))))
    return None


def bash_rule(ctx, tool_input, cwd):
    cmd = tool_input.get("command")
    if not isinstance(cmd, str):
        return ("bash-input", "the Bash tool input has no command")
    ok, rule, reason = ctx.L.bash_policy.check(cmd, ctx.slug(), ctx.root, cwd=cwd, pack=ctx.pack, mode=ctx.mode())
    if not ok:
        return (rule, reason)
    sources = ctx.L.bash_policy.worktree_sources(cmd, ctx.pack) + ctx.L.bash_policy.branch_sources(cmd, ctx.pack)
    if sources:
        return tree_guard(ctx, sources)
    r = stage_rule(ctx, cmd, cwd)
    if r is None:
        r = push_path_rule(ctx, cmd)
    if r is None:
        r = push_card_rule(ctx, cmd)
    return r


def write_rule(ctx, tool, tool_input, cwd):
    p = tool_input.get("notebook_path") if tool == "NotebookEdit" else None
    if not p:
        p = tool_input.get("file_path")
    if not isinstance(p, str) or not p or "\0" in p:
        return ("write-path", "%s needs a file path" % tool)
    base = cwd if (cwd and os.path.isabs(cwd)) else ctx.root
    full = p if os.path.isabs(p) else os.path.join(base, p)
    real = os.path.realpath(full)
    root = ctx.root
    if real != root and not real.startswith(root.rstrip(os.sep) + os.sep):
        return ("write-path", "%s resolves outside the repository" % _names(ctx, [p], 1, 80))
    rel = os.path.relpath(real, root).replace(os.sep, "/")
    if any(c.lower() == ".git" for c in rel.split("/")):
        return ("write-path", "git metadata cannot be written")
    pk = trusted_pack(ctx)
    if ctx.L.paths.is_doer_writable(rel, pack=pk, mode=ctx.mode()):
        return None
    if ctx.L.paths.classify(rel, pk) == ctx.L.paths.TALK_CLASS or ctx.L.paths.is_doer_writable(rel, pack=pk):
        # A path some session writes, and this one's mode does not.
        return ("write-path", "%s is not writable in this session: %s (docs/CONTRACTS.md section 27.4)"
                % (_names(ctx, [rel], 1, 80), mode_reason(ctx)))
    return ("write-path", "%s is not a doer-writable path (docs/CONTRACTS.md section 3)" % _names(ctx, [rel], 1, 80))


def _inside(path, root):
    root = root.rstrip(os.sep)
    return path == root or path.startswith(root + os.sep)


def _real(ctx, p, cwd):
    base = cwd if (cwd and os.path.isabs(cwd)) else ctx.root
    return os.path.realpath(p if os.path.isabs(p) else os.path.join(base, p))


def _tool_results_dir(ctx):
    """Claude Code's saved tool results (a large output is written there and read back)."""
    home = ctx.env.get("HOME") or ""
    if not home or not os.path.isabs(home):
        return None
    return os.path.realpath(os.path.join(home, ".claude", "projects"))


def control_path_rule(ctx, tool, tool_input, cwd):
    """ROLE=control (docs/CONTRACTS.md sections 9 and 16.3): a control session writes only its
    verdict file and reads only inside the repository, never .git/. Paths are resolved first,
    so a symlink cannot lead out."""
    if tool in WRITE_TOOLS:
        p = tool_input.get("notebook_path") if tool == "NotebookEdit" else tool_input.get("file_path")
        if not isinstance(p, str) or not p or "\0" in p:
            return ("control-write", "%s needs a file path" % tool)
        real = _real(ctx, p, cwd)
        rel = os.path.relpath(real, ctx.root).replace(os.sep, "/") if _inside(real, ctx.root) else None
        allowed = ctx.pack.control_files
        if rel not in allowed:
            return ("control-write", "a control session writes only its verdict file (%s)"
                    % (", ".join(allowed) or "none in this pack"))
        return None
    if tool not in READ_TOOLS:
        return None
    key = "file_path" if tool == "Read" else "path"
    p = tool_input.get(key)
    if p is None and tool != "Read":
        p = cwd or ctx.root
    if not isinstance(p, str) or not p or "\0" in p:
        return ("control-read", "%s needs a path inside the repository" % tool)
    real = _real(ctx, p, cwd)
    saved = _tool_results_dir(ctx)
    if tool == "Read" and saved and _inside(real, saved) and "/tool-results/" in real.replace(os.sep, "/"):
        return None
    if not _inside(real, ctx.root):
        return ("control-read", "a control session reads only inside the repository")
    rel = os.path.relpath(real, ctx.root).replace(os.sep, "/")
    if any(c.lower() == ".git" for c in rel.split("/")):
        return ("control-read", "git metadata cannot be read")
    for k in ("pattern", "glob") if tool in ("Glob", "Grep") else ():
        v = tool_input.get(k)
        if tool == "Grep" and k == "pattern":
            continue  # a regular expression, not a path
        if isinstance(v, str) and (v.startswith(("/", "~")) or ".." in v.replace("\\", "/").split("/")
                                   or any(c.lower() == ".git" for c in v.split("/"))):
            return ("control-read", "%s %s must stay inside the repository and out of .git/" % (tool, k))
    return None


def pre_tool_use(ctx, data):
    """None to allow, or (rule, reason) to deny."""
    tool = data.get("tool_name")
    if not isinstance(tool, str) or not tool:
        return ("hook-input", "the hook input names no tool")
    tool_input = data.get("tool_input")
    if tool_input is None:
        tool_input = {}
    if not isinstance(tool_input, dict):
        return ("hook-input", "the tool input is not an object")
    agent_type = data.get("agent_type")
    agent_type = agent_type if isinstance(agent_type, str) and agent_type else None
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) and data.get("cwd") else None

    r = kill_rule(ctx, agent_type)                                   # (a)
    if r is None and ctx.role == "doer":
        r = budget_rule(ctx, data.get("session_id"))                 # (b)
    if r is None and tool in OTHER_SHELL_TOOLS:
        r = ("shell-tool", "%s is not allowed; use Bash within its allowlist" % tool)
    if r is None:
        r = tool_rule(tool)                                          # (c)
    if r is None and tool in AGENT_TOOLS:
        r = agent_rule(ctx, tool_input, agent_type)                  # (d)
    if r is None and tool == "Bash":
        r = bash_rule(ctx, tool_input, cwd)                          # (e)
    if r is None and ctx.role == "doer" and tool in WRITE_TOOLS:
        r = write_rule(ctx, tool, tool_input, cwd)                   # (f)
    if r is None and ctx.role == "control":
        r = control_path_rule(ctx, tool, tool_input, cwd)            # (g)
    return r


# ---------------------------------------------------------------- Stop

def changed_cards(ctx, skip=()):
    """Changed cards/<id>.md on this branch: git status plus <main>...HEAD.

    skip: card ids this hook recorded as failed in this session. A cards/<id>.failed
    file alone never exempts a card: any session can write one.
    """
    found = set()
    cards_dir = ctx.pack.path("cards")
    rc, out = git(ctx, ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--", cards_dir])
    if rc == 0:
        fields = out.decode("utf-8", "surrogateescape").split("\0")
        i = 0
        while i < len(fields):
            f = fields[i]
            i += 1
            if len(f) < 4:
                continue
            xy, path = f[:2], f[3:]
            found.add(path)
            if "R" in xy or "C" in xy:
                i += 1  # the original path of a rename or copy follows
    else:
        # Not a readable git work tree: check every card instead of none.
        try:
            names = os.listdir(ctx.pack.local(ctx.root, "cards"))
        except OSError:
            names = []
        found.update(cards_dir + "/" + n for n in names)
    for ref in ("refs/remotes/origin/main", "refs/heads/main"):
        if rev(ctx, ref):
            rc, out = git(ctx, ["diff", "--name-only", "-z", "--no-renames", ref + "...HEAD", "--", cards_dir])
            if rc == 0:
                found.update(p for p in out.decode("utf-8", "surrogateescape").split("\0") if p)
            break
    result = []
    for rel in sorted(found):
        if not ctx.pack.card_path_re.match(rel):
            continue
        full = os.path.join(ctx.root, *rel.split("/"))
        if not os.path.isfile(full):
            continue  # deleted
        card_id = rel[len(cards_dir) + 1:-len(".md")]
        if card_id in skip:
            continue
        result.append((card_id, full))
    return result


# lib.cards passes some miniyaml messages through, and those can quote a front
# matter value or key from the card. Strip those parts before any error leaves
# the hook; withhold any line that still matches the PII scan.
_SCRUB = (
    (re.compile(r"unsupported value .*$"), "unsupported value (value withheld)"),
    (re.compile(r"duplicate key .*$"), "duplicate key (name withheld)"),
    (re.compile(r"^unknown front matter keys: .*$"),
     "unknown front matter keys (names withheld; only the ten contract keys are allowed)"),
)


def scrub_errors(ctx, errors):
    out = []
    for err in errors:
        text = str(err)
        for rx, repl in _SCRUB:
            text = rx.sub(repl, text)
        if ctx.L.pii.scan(text):
            text = "an error message was withheld because it would repeat PII"
        out.append(_short(text, 300))
    return out


def safe_card_id(ctx, card_id):
    """The card id for a message, or a placeholder when the file name itself is unsafe."""
    if _SAFE_CARD_ID.match(card_id) and ctx.L.pii.is_clean(card_id):
        return card_id
    return "(a card with an invalid file name)"


def write_failed(ctx, card_id, errors):
    path = ctx.pack.local(ctx.root, "cards/%s.failed" % card_id)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o644)
    try:
        os.write(fd, ("\n".join(errors) + "\n").encode("utf-8"))
    finally:
        os.close(fd)


def _stop_path(ctx, session_id):
    return os.path.join(ctx.state_dir(), "stop-%s.json" % ctx.L.audit.sanitize_session(session_id))


def _stop_state(status, state):
    """(blocks, failed ids, pending launch times) from a read_state result. Unreadable state counts as
    used up and has no pending launch, so a corrupt file behaves as it did before pending launches."""
    if status == "missing":
        return 0, [], []
    if status != "ok":
        return STOP_MAX_BLOCKS, [], []
    try:
        blocks = int(state["blocks"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return STOP_MAX_BLOCKS, _failed_ids(state), []
    pending = state.get("pending", [])
    if not isinstance(pending, list) or not all(_is_time(t) for t in pending):
        pending = []
    return blocks, _failed_ids(state), [float(t) for t in pending]


def _failed_ids(state):
    failed = state.get("failed", [])
    if not isinstance(failed, list):
        return []
    return [f for f in failed if isinstance(f, str)]


def _is_time(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an integer too large for a float is not a time
        return False


def _sound(status, state):
    """True when the Stop state may take a pending launch: no file yet, or a file with a whole count."""
    if status == "missing":
        return True
    if status != "ok":
        return False
    try:
        int(state["blocks"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return True


def _write_stop_state(path, blocks, failed, pending):
    data = {"blocks": blocks, "failed": failed}
    if pending:
        data["pending"] = pending
    write_state(path, data)


def _waiting(pending, now):
    """The pending launches that still count: all of them while the newest is younger than
    STOP_WAIT_SECONDS, else none."""
    if pending and 0 <= now - max(pending) < STOP_WAIT_SECONDS:
        return sorted(pending)
    return []


def stop_counter(ctx, session_id):
    """Count one Stop block. True when this stop may block (fewer than 2 so far)."""
    path = _stop_path(ctx, session_id)
    with Locked(path + ".lock", ctx):
        blocks, failed, pending = _stop_state(*read_state(path))
        if blocks >= STOP_MAX_BLOCKS:
            return False, blocks
        _write_stop_state(path, blocks + 1, failed, pending)
        return True, blocks + 1


def recorded_failed(ctx, session_id):
    """Card ids this hook wrote cards/<id>.failed for in this session."""
    path = _stop_path(ctx, session_id)
    with Locked(path + ".lock", ctx):
        return set(_stop_state(*read_state(path))[1])


def record_failed(ctx, session_id, card_ids):
    path = _stop_path(ctx, session_id)
    with Locked(path + ".lock", ctx):
        blocks, failed, pending = _stop_state(*read_state(path))
        for cid in card_ids:
            if cid not in failed:
                failed.append(cid)
        _write_stop_state(path, blocks, failed, pending)


def waiting_for_subagent(ctx, session_id):
    """True while a subagent that this session launched in the background has not handed back."""
    path = _stop_path(ctx, session_id)
    with Locked(path + ".lock", ctx):
        return bool(_waiting(_stop_state(*read_state(path))[2], ctx.now))


# An Agent result that says the subagent runs in the background. The hooks page documents the
# PostToolUse tool_response of Agent: status "completed" for a foreground subagent, "async_launched"
# (with agentId, description, prompt, outputFile) for a background one. Only the structured result
# decides, so words that a subagent or a third-party text writes into a result never count (COMPAT.md
# item 233). A dict without status counts only with the launch key outputFile and none of the keys of a
# finished run. Text never counts: a missed launch fails safe (Stop blocks as before).
_DONE_KEYS = ("totalDurationMs", "totalTokens", "totalToolUseCount", "usage", "content")


def background_launch(tool_response):
    """True when the Agent tool result says the agent was launched in the background."""
    if not isinstance(tool_response, dict):
        return False
    if "status" in tool_response or "isAsync" in tool_response:
        return tool_response.get("status") == "async_launched" or tool_response.get("isAsync") is True
    return isinstance(tool_response.get("outputFile"), str) and not any(k in tool_response for k in _DONE_KEYS)


# The Stop input's background_tasks entry labels. type is a friendly label that falls back to the raw
# discriminant for an unknown task type; agent_type is present only for subagent tasks (hooks page).
_NOT_SUBAGENT_TYPES = ("shell",)


def running_subagents(data):
    """The Stop input's background_tasks list says whether a subagent of the session is in flight: True or
    False. None when the input has no such list (an older Claude Code, or the task registry was not
    reachable), or when the list holds an entry it cannot classify; the tracked launches decide then."""
    tasks = data.get("background_tasks")
    if not isinstance(tasks, list):
        return None
    unknown = False
    for t in tasks:
        if not isinstance(t, dict):
            unknown = True
            continue
        kind = t.get("type").strip().lower() if isinstance(t.get("type"), str) else None
        if kind == "subagent" or (isinstance(t.get("agent_type"), str) and t.get("agent_type")):
            return True
        if kind not in _NOT_SUBAGENT_TYPES:
            unknown = True
    return None if unknown else False


def note_launch(ctx, session_id):
    """Add one pending launch. A corrupt state file stays as it is (Stop behaves as before)."""
    path = _stop_path(ctx, session_id)
    with Locked(path + ".lock", ctx):
        status, state = read_state(path)
        if not _sound(status, state):
            return
        blocks, failed, pending = _stop_state(status, state)
        _write_stop_state(path, blocks, failed, _waiting(pending, ctx.now) + [ctx.now])


def note_handback(ctx, session_id):
    """Remove the oldest pending launch, if any."""
    path = _stop_path(ctx, session_id)
    with Locked(path + ".lock", ctx):
        status, state = read_state(path)
        if status != "ok" or not _sound(status, state):
            return
        blocks, failed, pending = _stop_state(status, state)
        if not pending:
            return
        _write_stop_state(path, blocks, failed, _waiting(pending, ctx.now)[1:])


def track_subagents(ctx, data):
    """PostToolUse: count background launches of the main session and the hand-backs of subagents."""
    tool = data.get("tool_name")
    agent_type = data.get("agent_type")
    agent_type = agent_type if isinstance(agent_type, str) and agent_type else None
    if tool in AGENT_TOOLS and agent_type is None:
        if background_launch(data.get("tool_response")):
            note_launch(ctx, data.get("session_id"))
    elif tool == "SubagentHandback" and agent_type is not None:
        note_handback(ctx, data.get("session_id"))


def stop(ctx, data):
    """Return the JSON to print (a block), or None."""
    running = running_subagents(data)
    if running is None:
        running = waiting_for_subagent(ctx, data.get("session_id"))
    if running:
        # The session ends its turn to wait for a background subagent's hand-back: no block, no count.
        return None
    invalid = []
    skip = recorded_failed(ctx, data.get("session_id"))
    for card_id, full in changed_cards(ctx, skip):
        try:
            errors = ctx.L.cards.validate_card(full, ctx.root, pack=ctx.pack)
        except (OSError, UnicodeDecodeError, ValueError):
            errors = ["the card cannot be read as UTF-8 text"]
        if errors:
            invalid.append((card_id, scrub_errors(ctx, errors)))
    if not invalid:
        return None
    may_block, n = stop_counter(ctx, data.get("session_id"))
    if may_block:
        lines = ["%s: %s" % (safe_card_id(ctx, cid), "; ".join(errs)) for cid, errs in invalid]
        reason = ("Result card check failed (block %d of %d). Fix each card, commit it and push the branch, "
                  "then stop again; after %d blocks the hook writes cards/<card_id>.failed and the turn ends. "
                  "If a subagent you started has not handed back yet, change nothing and end your turn again.\n%s"
                  % (n, STOP_MAX_BLOCKS, STOP_MAX_BLOCKS, "\n".join(lines)))
        return {"decision": "block", "reason": reason}
    for card_id, errors in invalid:
        write_failed(ctx, card_id, errors)
    record_failed(ctx, data.get("session_id"), [cid for cid, _ in invalid])
    return None


# ---------------------------------------------------------------- other events

def write_audit(ctx, data, tool_name, tool_input, decision):
    ctx.L.audit.append(ctx.root, data.get("session_id"), data.get("agent_type"), tool_name,
                       tool_input, decision, now=ctx.now, audit_dir=ctx.audit_dir(), pack=ctx.pack)


def config_change(ctx, data):
    source = data.get("source")
    if source in CONFIG_ALLOW_SOURCES:
        return 0
    src = source if isinstance(source, str) and re.match(r"^[a-z_]{1,40}$", source) else "unknown"
    write_audit(ctx, data, "ConfigChange", {"source": src, "file_path": data.get("file_path")},
                "deny:config-change")
    sys.stderr.write("config-change: settings, hooks and skills cannot change inside a %s session "
                     "(source %s). The owner changes them by pull request.\n" % (ctx.role, src))
    return 2


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def deny_json(rule, reason):
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": "%s: %s" % (rule, reason),
    }}


def dispatch(ctx, event, data):
    if event == "PreToolUse":
        r = pre_tool_use(ctx, data)
        if r is not None:
            rule, reason = r
            write_audit(ctx, data, data.get("tool_name"), data.get("tool_input"), "deny:" + rule)
            emit(deny_json(rule, reason))
        return 0
    if event == "PostToolUse":
        write_audit(ctx, data, data.get("tool_name"), data.get("tool_input"), "allow")
        track_subagents(ctx, data)
        return 0
    if event == "PostToolUseFailure":
        write_audit(ctx, data, data.get("tool_name"), data.get("tool_input"), "fail")
        return 0
    if event == "Stop":
        out = stop(ctx, data)
        if out is not None:
            emit(out)
        return 0
    if event == "ConfigChange":
        return config_change(ctx, data)
    return 0


def bad_input(event):
    if event == "PreToolUse":
        emit(deny_json("hook-input", "the hook input is not a JSON object"))
        return 0
    if event == "ConfigChange":
        sys.stderr.write("hook-input: the hook input is not a JSON object; the change is blocked\n")
        return 2
    return 0


def failure(event, ctx, data, exc):
    kind = exc.__class__.__name__
    sys.stderr.write("hook-error in %s: %s: %s\n" % (event or "?", kind, _short(exc, 200)))
    data = data if isinstance(data, dict) else {}
    if event == "PreToolUse":
        if ctx is not None:
            try:
                write_audit(ctx, data, data.get("tool_name"), data.get("tool_input"), "deny:hook-error")
            except Exception:  # noqa: BLE001
                pass
        emit(deny_json("hook-error", "the hook failed (%s); the call is denied" % kind))
        return 0
    if event == "ConfigChange":
        sys.stderr.write("hook-error: the hook failed; the change is blocked\n")
        return 2
    if event == "Stop" and ctx is not None:
        try:
            may_block, n = stop_counter(ctx, data.get("session_id"))
        except Exception:  # noqa: BLE001
            return 0
        if may_block:
            emit({"decision": "block",
                  "reason": "hook-error: the result card check failed to run (%s); stop again (block %d of %d)"
                            % (kind, n, STOP_MAX_BLOCKS)})
    return 0


def main(argv):
    event = argv[1] if len(argv) > 1 else ""
    env = os.environ
    if effective_role(env) == "owner-local":
        return 0  # your own machine: allow everything, write nothing
    ctx = None
    data = None
    try:
        libs = Libs()
        ctx = Context(event, env, libs)
        raw = sys.stdin.buffer.read()
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return bad_input(event)
        return dispatch(ctx, event, data)
    except Exception as exc:  # noqa: BLE001 - fail closed, never a traceback-allow
        return failure(event, ctx, data, exc)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
