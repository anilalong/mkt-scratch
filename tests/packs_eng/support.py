"""Helpers for the eng pack content tests (packs/eng/, docs/CONTRACTS.md section 26).

- installed(): a temporary folder with the pack's install targets (the layout that
  scripts/template_sync.sh --pack eng writes into airalong/unplugpdf), with git initialised.
- generate_agents(root): run the installed generator (eng/core/gen_agents.py) as the owner.
- skill_commands(text): the shell commands of a skill or runbook, with sample placeholder values.
- REAL_TREE: the files of airalong/unplugpdf at origin/main bc1c94f (fixtures/unplugpdf-tree.txt).

Standard library only.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

from tests.packs import support as packs_support

ROOT = packs_support.ROOT
PACK_DIR = os.path.join(ROOT, "packs", "eng")
PREVIEW_DIR = os.path.join(PACK_DIR, "tests", "agents")
HERE = os.path.dirname(os.path.abspath(__file__))
REAL_TREE_FILE = os.path.join(HERE, "fixtures", "unplugpdf-tree.txt")
AGENT_IDS = ("eng_lead", "frontend_engineer", "tracking_engineer", "qa_engineer", "code_reviewer")
SLUG = "airalong/unplugpdf"

# Variables that make a script or the hooks act as a session, or point them at the wrong place.
DROP_VARS = ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS", "CLAUDE_PROJECT_DIR", "CLAUDECODE", "MKT_HOOK_TEST",
             "ENG_MODE", "GH_TOKEN", "GITHUB_TOKEN", "GITHUB_REPOSITORY", "CLOUDFLARE_API_TOKEN",
             "CLAUDE_CODE_ENTRYPOINT")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_NOSYSTEM": "1"}


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def pack_file(rel):
    return os.path.join(PACK_DIR, *rel.split("/"))


def clean_env(**extra):
    env = dict((k, v) for k, v in os.environ.items() if k not in DROP_VARS)
    env.update(GIT_ENV)
    env.update(extra)
    return env


def real_tree():
    with open(REAL_TREE_FILE, encoding="utf-8") as f:
        return [line.rstrip("\n") for line in f if line.strip()]


def installed(tmp=None):
    """(root, targets): the pack installed into a new folder (or tmp), git initialised there."""
    root = tmp or tempfile.mkdtemp(prefix="eng-pack-")
    targets = packs_support.install_pack(root, "eng")
    subprocess.run(["git", "init", "-q", root], check=True, env=clean_env())
    return root, targets


def generate_agents(root, *args):
    """Run the installed generator as the owner. Returns the CompletedProcess."""
    return subprocess.run([sys.executable, os.path.join(root, "eng", "core", "gen_agents.py")] + list(args),
                          cwd=root, env=clean_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True, timeout=120)


def generated_agents():
    """{agent id: bytes} that the installed generator writes from the pack's spec."""
    root, _ = installed()
    try:
        p = generate_agents(root)
        if p.returncode != 0:
            raise AssertionError("gen_agents failed: %s %s" % (p.stdout, p.stderr))
        out = {}
        for aid in AGENT_IDS:
            with open(os.path.join(root, ".claude", "agents", aid + ".md"), "rb") as f:
                out[aid] = f.read()
        return out
    finally:
        shutil.rmtree(root, ignore_errors=True)


# --------------------------------------------------------------------------- commands in Markdown

# Placeholder -> sample value. Longer names first.
PLACEHOLDERS = [
    ("LAST_MONDAY", "2026-10-26"), ("MONDAY", "2026-11-02"), ("BRIEF_ID", "E-2026w45-01"),
    ("PR_NUMBER", "41"), ("HEAD_SHA", "0123456789abcdef0123456789abcdef01234567"), ("CHECK_ID", "987654"),
    ("BRANCH", "eng/make/2026-11-03/E-2026w45-01"), ("OWNER", "frontend_engineer"), ("ISSUE", "12"),
    ("LOGIN", "anilalong"), ("SLUG", SLUG), ("WEEK", "2026-w45"), ("TITLE", "Merge page FAQ"),
    ("DATE", "2026-11-03"), ("TIME", "101700"), ("MODE", "make"), ("TIER", "T2"), ("SPEC", "e2e/tools/merge.spec.ts"),
    ("PR", "41"), ("AGENT", "frontend_engineer"), ("STATUS", "done"), ("CARD_ID", "E-2026w45-01"),
    ("PATH", "apps/web/src/lib/faq.ts"), ("RUN_ID", "123456"), ("GOOD_RUN_ID", "123400"), ("GOOD_COMMIT", "0123456789abcdef0123456789abcdef01234567"),
]

SESSION_WORDS = ("git", "gh", "pnpm", "bash", "eng/core/", "./eng/core/")


def strip_front_matter(text):
    return re.sub(r"\A---\n.*?\n---\n", "", text, count=1, flags=re.S)


def code_spans(text):
    """Lines of fenced code blocks, then inline code spans, outside the front matter."""
    body = strip_front_matter(text)
    spans = []
    for block in re.findall(r"^\s*```[^\n]*\n(.*?)^\s*```", body, re.S | re.M):
        spans.extend(line.strip() for line in block.splitlines() if line.strip())
    body = re.sub(r"^\s*```[^\n]*\n.*?^\s*```", "", body, flags=re.S | re.M)
    spans.extend(s.strip() for s in re.findall(r"`([^`\n]+)`", body))
    return spans


def is_session_command(span):
    words = span.split()
    if not words:
        return False
    first = words[0]
    if first == "gh":
        return len(words) > 2  # "gh api" alone is prose, a command names an endpoint
    if first in ("git", "pnpm"):
        return len(words) > 1
    return first.startswith("eng/core/") or first.startswith("./eng/core/") or \
        (first == "bash" and len(words) > 1 and words[1].startswith("eng/core/"))


def substitute(cmd):
    for word, value in PLACEHOLDERS:
        cmd = re.sub(r"(?<![A-Za-z0-9_<])%s(?![A-Za-z0-9_>])" % re.escape(word), value, cmd)
    return cmd


def skill_commands(text):
    """[(span, command)] for every session command in the text, placeholders replaced."""
    return [(s, substitute(s)) for s in code_spans(text) if is_session_command(s)]
