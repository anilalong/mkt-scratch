"""Helpers for the owner-document tests: reading docs, sections, links and anchors.

Standard library only, Python 3.9 compatible.
"""

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

# The documents this area owns. Every one must exist.
OWNED_DOCS = (
    "runbooks/day0.md",
    "docs/before-day0.md",
    "COMPAT.md",
    "docs/build-status.md",
)

# Files that existed before the builders started. A link to one must resolve.
BASE_FILES = (
    "docs/CONTRACTS.md",
    "docs/roadmap.md",
    "docs/claude-code-facts.md",
    "docs/department-outline.md",
    "design/spec.json",
)

# Files other builders write. A link to one of them that does not exist yet is
# skipped with a message instead of failing; any other missing target fails.
EXPECTED_FROM_OTHER_BUILDERS = (
    "CLAUDE.md",
    "CODEOWNERS",
    "guardrails.yaml",
    "memory/INDEX.md",
    "memory/OWNERS",
    "memory/00-intake.md",
    "memory/enable-list.yaml",
    "memory/17-tracking-plan-registry.md",
    "control-state-layout/control/kill.yaml",
    "control-state-layout/control/trust.yaml",
    "control-state-layout/control/state.json",
    ".claude/settings.json",
    ".claude/hooks/hooks.sh",
    ".claude/hooks/hooks.py",
    ".claude/skills/intake/SKILL.md",
    ".claude/skills/make/SKILL.md",
    ".claude/skills/plan/SKILL.md",
    ".claude/skills/route/SKILL.md",
    ".claude/skills/card/SKILL.md",
    ".github/workflows/intake-check.yml",
    ".github/workflows/protected-paths.yml",
    ".github/workflows/enable-list.yml",
    ".github/workflows/tests.yml",
    "scripts/init_control_state.sh",
    "scripts/set_first_wake.sh",
    "scripts/day0.sh",
    "scripts/wake.sh",
    "scripts/analytics.sh",
    "scripts/fetch_untrusted.sh",
    "scripts/card.sh",
    "scripts/route.sh",
    "scripts/route.py",
    "scripts/open_pr.sh",
    "runbooks/kill.md",
    "runbooks/no-pr-today.md",
    "runbooks/routine-outage.md",
    "runbooks/secret-rotation.md",
    "ledger/usage.md",
    "ledger/drills.md",
)

_FENCE = re.compile(r"^(```|~~~)")
_LINK = re.compile(r"(?<!\!)\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_AUTOLINK = re.compile(r"<(https?://[^>\s]+)>")
_CODE_SPAN = re.compile(r"`[^`]*`")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def path(rel):
    return os.path.join(ROOT, rel)


def read(rel):
    with open(path(rel), encoding="utf-8") as f:
        return f.read()


def strip_fences(text):
    """Return the text with fenced code blocks blanked out (line count kept)."""
    out = []
    in_fence = False
    for line in text.split("\n"):
        if _FENCE.match(line.strip()):
            in_fence = not in_fence
            out.append("")
            continue
        out.append("" if in_fence else line)
    return "\n".join(out)


def fenced_blocks(text):
    """Return the contents of every fenced code block."""
    blocks = []
    cur = None
    for line in text.split("\n"):
        if _FENCE.match(line.strip()):
            if cur is None:
                cur = []
            else:
                blocks.append("\n".join(cur))
                cur = None
            continue
        if cur is not None:
            cur.append(line)
    return blocks


def slug(heading):
    """GitHub's heading anchor: lowercase, drop punctuation, spaces to hyphens."""
    h = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return h.replace(" ", "-")


def anchors(text):
    """All heading anchors of a markdown text, with GitHub's -1, -2 suffixes for repeats."""
    seen = {}
    result = set()
    for line in strip_fences(text).split("\n"):
        m = _HEADING.match(line)
        if not m:
            continue
        s = slug(m.group(2))
        n = seen.get(s, 0)
        result.add(s if n == 0 else "%s-%d" % (s, n))
        seen[s] = n + 1
    return result


def links(text):
    """(line number, target) for every inline link and autolink outside code."""
    found = []
    for i, line in enumerate(strip_fences(text).split("\n"), 1):
        bare = _CODE_SPAN.sub(lambda m: " " * len(m.group(0)), line)
        for m in _LINK.finditer(bare):
            found.append((i, m.group(2)))
        for m in _AUTOLINK.finditer(bare):
            found.append((i, m.group(1)))
    return found


def sections(text, level=2):
    """Map heading text -> body for headings of exactly `level` hashes."""
    result = {}
    order = []
    cur = None
    buf = []
    prefix = "#" * level + " "
    in_fence = False
    for line in text.split("\n"):
        if _FENCE.match(line.strip()):
            in_fence = not in_fence
        if not in_fence and line.startswith(prefix) and not line.startswith(prefix + "#"):
            if cur is not None:
                result[cur] = "\n".join(buf)
            cur = line[len(prefix):].strip()
            order.append(cur)
            buf = []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        result[cur] = "\n".join(buf)
    return result, order


def table_rows(text):
    """Rows of every markdown table in the text, as lists of stripped cells (no header rule)."""
    rows = []
    for line in text.split("\n"):
        s = line.strip()
        if not (s.startswith("|") and s.endswith("|")):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(re.match(r"^:?-{3,}:?$", c) for c in cells if c):
            continue
        rows.append(cells)
    return rows
