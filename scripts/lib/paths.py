"""Path policy shared by the PreToolUse write rule and the protected-paths check.

See docs/CONTRACTS.md section 3 (the marketing classes) and section 26.4 (a pack's classes).

The marketing pack ("paths": "builtin") uses the classes coded here: always, plan, intake, memory,
report, ask, directive and owner. A directive is the one class a session's mode decides: only a talk
session writes it, and a talk session writes nothing else (TALK_MODE, mode_denies). An agent instruction file (CLAUDE.md, CLAUDE.local.md, .mcp.json, .claude and .claude/) is owner
in every folder (AGENT_INSTRUCTION_PATTERNS). Another pack names a path classes file, and classify()
returns its classes: owner, gated, dept and code (lib.pack.PathPolicy). Every function takes an
optional pack; without one it uses the active pack (lib.pack.active()).
"""

import posixpath
import re
import unicodedata

from . import pack as _pack
from .pack import bad_path_name

__all__ = [
    "normalize", "is_doer_writable", "is_script_only", "classify", "MEMORY_SECTION_RE",
    "ALWAYS_WRITABLE_ON_CLAUDE", "SCRIPT_ONLY", "PLAN_ONLY", "PLAN_BRANCH_LEAVES", "INTAKE_ONLY", "AGENT_RENAME_RE",
    "OUTPUT_STAGE", "REPORT_STAGE", "REVIEW_STAGE", "REPORT_FILE_RE", "REVIEW_BRANCH_RE", "is_review_branch", "RERUN_BRANCH_RE", "rerun_brief", "rerun_scope_errors",
    "ASK_FILE_RE", "DIRECTIVE_FILE_RE", "TALK_BRANCH_RE", "TALK_MODE", "TALK_CLASS", "talk_branch", "mode_denies",
    "agent_rename_re", "DOER_CLASSES", "bad_path_name", "AGENT_INSTRUCTION_PATTERNS", "is_agent_instruction_file",
    "AGENT_RENAME_BRANCHES", "agent_rename_id", "agent_rename_branch", "hook_paths", "is_hook_path",
]

# The classes a doer session may Write or Edit (minus the script-only paths): the marketing
# classes and those of a path classes file.
DOER_CLASSES = ("always", "plan", "intake", "memory", "report", "ask") + _pack.WRITABLE_CLASSES
# The class only a talk session writes (CONTRACTS.md section 27.4). It is not on the list above: a
# session writes it when its mode is TALK_MODE, and in that mode it writes no other class.
TALK_CLASS = "directive"
TALK_MODE = "talk"

# Paths any claude/ branch may change.
ALWAYS_WRITABLE_ON_CLAUDE = (
    "drafts/",
    "briefs/",
    "cards/",
    "actions/",
    "inputs/untrusted/",
    "ledger/audit/",
    "memory/proposals/",
)

# Paths on the list above that only the hooks and scripts write: third-party text
# (scripts/fetch_untrusted.sh), audit lines (the hooks) and the Stop hook's
# cards/<card_id>.failed. A claude/ branch may carry them, so classify() still says
# 'always' and the protected-paths check accepts them, but a doer session may not
# Write or Edit them (is_doer_writable, and the Edit deny rules in .claude/settings.json).
SCRIPT_ONLY = ("inputs/untrusted/", "ledger/audit/")
_FAILED_SENTINEL_RE = re.compile(r"^cards/[^/]+\.failed\Z", re.I)

# Agent instruction files in any folder (review 2, finding R2-M2). Claude Code reads CLAUDE.md, CLAUDE.local.md,
# .claude/ (skills, agents, settings) and .mcp.json, and it loads the CLAUDE.md of a subfolder when it reads files
# there. So a merged drafts/CLAUDE.md gives instructions to every later session. These names are owner-only in every
# folder. classify() tests them first, before the department folders. The match ignores the letter case, and it also
# tests the compatibility form of the path (NFKC): a Mac or a Windows checkout reads drafts/claude.md as
# drafts/CLAUDE.md, and a fullwidth letter folds to a plain one. The root files were owner-only before (no list names
# them). The syntax is that of a path classes file (lib.pack.glob_match): ** is any number of folders, none included.
# **/.claude is the bare entry (review of the R2-M2 fix): a file, a symbolic link or a submodule named .claude. A link
# drafts/.claude -> ../memory/proposals/kit would make drafts/.claude/skills/... read department files. protected-paths
# also fails a link (rule file-type), but Owner Desk cannot see file modes, so the name alone is owner.
# Owner Desk has the same five patterns in its marketing owner list (src/core/paths.ts), and the engineering pack has
# them in packs/eng/policy/paths.json.
AGENT_INSTRUCTION_PATTERNS = ("**/CLAUDE.md", "**/CLAUDE.local.md", "**/.claude/**", "**/.claude", "**/.mcp.json")


def is_agent_instruction_file(path):
    """True when a path is an agent instruction file (AGENT_INSTRUCTION_PATTERNS) in any folder, in any letter case,
    as it is or in its compatibility form (NFKC)."""
    p = str(path)
    for form in (p, unicodedata.normalize("NFKC", p)):
        if any(_pack.glob_match(pat, form, ignore_case=True) for pat in AGENT_INSTRUCTION_PATTERNS):
            return True
    return False


# Paths only claude/plan/** and claude/intake/** branches may change.
PLAN_ONLY = ("plan/", "memory/enable-list.yaml")
# The last part of a plan branch, claude/plan/<date>/<leaf>: the Plan routine's and the one of the
# owner's own /plan session (docs/CONTRACTS.md sections 4 and 29.5). They sit beside the lock
# claude/plan/<date>/lock, which git could not hold next to a branch claude/plan/<date>.
PLAN_BRANCH_LEAVES = ("plan", "owner")

# Paths only claude/intake/** branches may change.
INTAKE_ONLY = ("memory/00-intake.md",)

# A wake or pause: agents-dormant/<id>.md <-> .claude/agents/<id>.md, content unchanged.
AGENT_RENAME_RE = re.compile(r"^(agents-dormant|\.claude/agents)/([a-z0-9_]+)\.md\Z")


def agent_rename_re(pack=None):
    """AGENT_RENAME_RE for a pack: its dormant folder (<root>agents-dormant) or .claude/agents.
    Group 1 is the folder, group 2 the agent id."""
    pk = pack or _pack.active()
    if pk.dormant_dir == "agents-dormant":
        return AGENT_RENAME_RE
    return re.compile(r"^(%s|\.claude/agents)/([a-z0-9_]+)\.md\Z" % re.escape(pk.dormant_dir))


# The branches a wake or pause rides on, under the pack's agent prefix: claude/plan/** and claude/intake/**.
AGENT_RENAME_BRANCHES = ("plan/", "intake/")


def agent_rename_id(old_path, new_path, pack=None):
    """The agent id when old_path -> new_path has the shape of a wake or a pause: the dormant folder to
    .claude/agents or back, the same <id>.md (agent_rename_re). None for any other pair. The callers check the rest:
    the content is unchanged, the id is in the design spec, and the branch (agent_rename_branch). protected-paths
    and merge-audit rule 4 use this one rule."""
    rx = agent_rename_re(pack)
    a = rx.match(str(old_path or ""))
    b = rx.match(str(new_path or ""))
    if a is None or b is None or a.group(2) != b.group(2) or a.group(1) == b.group(1):
        return None
    return a.group(2)


def hook_paths(pack=None):
    """The paths whose copy in the working tree enforces a session's rules (review of template PR #1, finding M2):
    the Claude Code settings that name the hooks, the hooks, the pack files, the core library the hooks import
    (<core>/lib/), the pack's path classes file and the design spec (agent ids, pods and controls for the kill switch
    and the Agent rule). A folder ends with /. The hooks refuse to check out, switch to, start a branch from or push a
    commit whose copy of these paths is not byte for byte main's, so a session never runs older hooks, or none."""
    pk = pack or _pack.active()
    out = [".claude/settings.json", ".claude/settings.local.json", ".claude/hooks/"]
    out += list(_pack.PACK_FILES)
    out.append(pk.core + "/lib/")
    if pk.paths_source != "builtin":
        out.append(pk.path(pk.paths_source))
    out.append(pk.spec_path)
    return tuple(out)


def is_hook_path(path, pack=None):
    """True when path is one of hook_paths or lies in one of its folders (any letter case)."""
    low = str(path or "").lower()
    for p in hook_paths(pack):
        p = p.lower()
        if low == p.rstrip("/") or (p.endswith("/") and low.startswith(p)):
            return True
    return False


def agent_rename_branch(ref, pack=None):
    """True for a branch a wake or pause may ride on: <prefix>plan/... or <prefix>intake/... (claude/ for marketing)."""
    prefix = (pack or _pack.active()).branch_prefix
    ref = str(ref or "")
    return any(ref.startswith(prefix + b) for b in AGENT_RENAME_BRANCHES)

# What /make stages for an item's output commit (step 3g for T2 and T3, and the T0 commit): the
# deliverable, the card, a prepared action, proposals for other owners, and the third-party text
# scripts/fetch_untrusted.sh wrote with its .flag files. Without inputs/untrusted the flag never
# reaches the pull request, so control-check could not see it and the sweep could not scan it
# (CONTRACTS.md sections 3 and 18). The Sense, Retro and smoke commits stage REPORT_STAGE.
# tests/skills keeps the git add lines of .claude/skills/make/SKILL.md equal to these, and the
# injection drill builds its pull requests from OUTPUT_STAGE.
OUTPUT_STAGE = ("drafts", "cards", "actions", "memory/proposals", "inputs/untrusted")
REPORT_STAGE = ("drafts", "cards", "inputs/untrusted")
# The Review commit: the weekly (and monthly) business review, its card and the fetched text it cites.
REVIEW_STAGE = ("reports", "cards", "inputs/untrusted")

# A business review (CONTRACTS.md section 27.2): reports/wbr-<YYYY-MM-DD>.md or reports/mbr-<YYYY-MM>.md.
# lib.report.kind_of also checks that the date is a Monday. Every other path under reports/ is the owner's.
REPORT_FILE_RE = re.compile(r"^reports/(?:wbr-\d{4}-\d{2}-\d{2}|mbr-\d{4}-\d{2})\.md\Z")
# The branch a report rides on: claude/review/<YYYY-MM-DD>/<name>.
REVIEW_BRANCH_RE = re.compile(r"^claude/review/\d{4}-\d{2}-\d{2}/[A-Za-z0-9._-]+\Z")


def is_review_branch(branch):
    """True for a branch of the Review routine: claude/review/<date>/<name>."""
    return bool(REVIEW_BRANCH_RE.match(str(branch or "")))

# An ask (CONTRACTS.md section 29, "Asks"): asks/<ask_id>.md, one item of the owner's queue, written by the head
# of a department. lib.ask holds its form. Every other path under asks/ is the owner's.
ASK_FILE_RE = re.compile(r"^asks/A-\d{4}w\d{2}-\d{2}\.md\Z")

# A directive (CONTRACTS.md section 27.4): directives/<YYYY-MM-DD>-<n>.md, the owner's wish, written in a
# talk session. lib.directive holds its form. Every other path under directives/ is the owner's.
DIRECTIVE_FILE_RE = re.compile(r"^directives/(\d{4}-\d{2}-\d{2})-([1-9]\d?)\.md\Z")
# The branch a directive rides on: claude/<talk routine>/<YYYY-MM-DD>/<n>, one branch for one directive.
TALK_BRANCH_RE = re.compile(r"^claude/(talk(?:-[a-z0-9]+)*)/(\d{4}-\d{2}-\d{2})/([1-9]\d?)\Z")


def talk_branch(branch):
    """(routine, date, n) of a branch of a talk routine, claude/<talk routine>/<date>/<n>, else None."""
    m = TALK_BRANCH_RE.match(str(branch or ""))
    return (m.group(1), m.group(2), int(m.group(3))) if m else None


# A blind rerun (CONTRACTS.md section 20): claude/rerun/<YYYY-MM-DD>/<brief_id>. Its pull request
# changes only drafts/rerun/<brief_id>/, one or more cards/<brief_id>-r<n>.md and the audit lines.
RERUN_BRANCH_RE = re.compile(r"^claude/rerun/\d{4}-\d{2}-\d{2}/(B-\d{4}w\d{2}-\d{2})\Z")
_RERUN_PREFIX = "claude/rerun/"


def rerun_brief(branch):
    """The brief id of a rerun branch, or None when the branch is not claude/rerun/<date>/<brief_id>."""
    m = RERUN_BRANCH_RE.match(str(branch or ""))
    return m.group(1) if m else None


def rerun_scope_errors(branch, changed_paths):
    """[] when a claude/rerun/ pull request stays inside a rerun's scope, else the offending
    paths (the branch itself when it is not claude/rerun/<date>/<brief_id>). A branch outside
    claude/rerun/ gives []: the rule does not apply to it."""
    branch = str(branch or "")
    if not branch.startswith(_RERUN_PREFIX):
        return []
    bid = rerun_brief(branch)
    if bid is None:
        return [branch]
    card_re = re.compile(r"^cards/%s-r[1-9][0-9]?\.md\Z" % re.escape(bid))
    own = "drafts/rerun/%s/" % bid
    bad = []
    for p in changed_paths:
        p = str(p)
        if p.startswith(own) or card_re.match(p) or p.startswith("ledger/audit/"):
            continue
        if p not in bad:
            bad.append(p)
    return bad


# A doer-owned memory section on main. 00-intake is the owner's (via /intake).
MEMORY_SECTION_RE = re.compile(r"^memory/(0[1-46-9]|1[05-9])-[a-z0-9-]+\.md\Z")


def normalize(path, root=None):
    """Return a repo-relative POSIX path, or None when the path leaves the repo."""
    if path is None:
        return None
    p = str(path).replace("\\", "/")
    if root:
        r = str(root).replace("\\", "/").rstrip("/") + "/"
        if p.startswith(r):
            p = p[len(r):]
        elif p.startswith("/"):
            return None
    elif p.startswith("/"):
        return None
    p = posixpath.normpath(p)
    if p in (".", "") or p.startswith("../") or p == "..":
        return None
    return p


def classify(path, pack=None):
    """One of: 'always', 'plan', 'intake', 'memory', 'report', 'ask', 'directive', 'owner' (the marketing classes), or for a pack
    with a path classes file one of 'owner', 'gated', 'dept', 'code'. A name that bad_path_name refuses
    (a line break, a control or invisible character, a backslash, ...) is 'owner' in every pack. In the
    marketing classes an agent instruction file in any folder (is_agent_instruction_file) is 'owner' too."""
    policy = (pack or _pack.active()).path_policy()
    if policy is not None:
        return policy.classify(path)
    if bad_path_name(path) or is_agent_instruction_file(path):
        return "owner"
    if any(path == pre.rstrip("/") or path.startswith(pre) for pre in ALWAYS_WRITABLE_ON_CLAUDE):
        return "always"
    if any(path == pre.rstrip("/") or path.startswith(pre) for pre in PLAN_ONLY):
        return "plan"
    if path in INTAKE_ONLY:
        return "intake"
    if MEMORY_SECTION_RE.match(path):
        return "memory"
    if REPORT_FILE_RE.match(path):
        return "report"
    if ASK_FILE_RE.match(path):
        return "ask"
    if DIRECTIVE_FILE_RE.match(path):
        return TALK_CLASS
    return "owner"


def mode_denies(path, mode="", pack=None):
    """True when the session's mode keeps it from changing this path, whatever the path's class allows:
    a talk session (mode TALK_MODE) changes directives only, and no other session changes a directive.
    The mode is the value of the pack's mode_variable, which the cloud environment sets. A pack with a
    path classes file has no directives: there the mode denies nothing."""
    pk = pack or _pack.active()
    if pk.path_policy() is not None:
        return False
    is_directive = classify(str(path), pk) == TALK_CLASS
    return (mode == TALK_MODE) != is_directive


def is_script_only(path, pack=None):
    """True for a path only the hooks and scripts write (inputs/untrusted/, ledger/audit/, cards/*.failed;
    for a pack with a path classes file, its script_only patterns)."""
    policy = (pack or _pack.active()).path_policy()
    if policy is not None:
        return policy.is_script_only(path)
    low = str(path).lower()
    if any(low == pre.rstrip("/") or low.startswith(pre) for pre in SCRIPT_ONLY):
        return True
    return bool(_FAILED_SENTINEL_RE.match(str(path)))


def is_doer_writable(path, root=None, pack=None, mode=""):
    """True when a doer session of this mode may Write or Edit this path (CI narrows it per branch). A
    name that bad_path_name refuses is never writable; a backslash is refused before normalize() would
    read it as /. mode: the session's mode ("" for every routine but a talk): a talk session writes a
    directive and nothing else, and no other session writes a directive (mode_denies)."""
    if "\\" in str(path):
        return False
    rel = normalize(path, root)
    if rel is None or bad_path_name(rel):
        return False
    pk = pack or _pack.active()
    if is_script_only(rel, pk):
        return False
    if mode_denies(rel, mode, pk):
        return False
    return classify(rel, pk) in DOER_CLASSES + (TALK_CLASS,)
