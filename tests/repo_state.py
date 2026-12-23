"""Whether these tests run in the template or in a product past Day 0.

The template ships a blank intake, all 42 agents in agents-dormant/ and the registry grants
"pending Day 0". A product's Day 0 fills the intake, moves the Foundation agents into
.claude/agents/ and grants the registry rows (runbooks/day0.md). Some tests check that blank
seed, or use this repository as the template source of a sync; in a product past Day 0 they
skip with a reason, and the template's own CI still runs them. Every other test runs in both.

Which repository this is comes from its name, never from the seed under test: the template is
the repository named mkt-template (GITHUB_REPOSITORY in Actions, else the origin remote). In
the template a filled intake is a defect, so nothing skips there and the seed tests fail.
"""

import os
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _intake_filled(root=ROOT):
    """True when any intake value in memory/00-intake.md is non-empty (a product past Day 0)."""
    path = os.path.join(root, "memory", "00-intake.md")
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return False
    if not text.startswith("---"):
        return False
    front = text.split("---", 2)[1] if text.count("---") >= 2 else ""
    for line in front.split("\n"):
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        value = line.split(":", 1)[1].strip()
        if value not in ('""', "''", ""):
            return True
    return False


TEMPLATE_NAME = "mkt-template"


def _repo_name(root=ROOT, environ=None):
    """The repository's name: GITHUB_REPOSITORY's (Actions), else the origin remote's; '' when unknown."""
    environ = os.environ if environ is None else environ
    full = environ.get("GITHUB_REPOSITORY", "").strip()
    if not full:
        try:
            p = subprocess.run(["git", "-C", root, "config", "--get", "remote.origin.url"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
            full = p.stdout.decode("utf-8", "replace").strip()
        except (OSError, subprocess.SubprocessError):
            full = ""
    name = full.rstrip("/").replace(":", "/").split("/")[-1]
    return name[:-4] if name.endswith(".git") else name


IS_TEMPLATE = _repo_name() == TEMPLATE_NAME
PAST_DAY0 = _intake_filled()
# A product past Day 0. In the template a filled intake is a defect: nothing skips, the seed tests fail.
IN_PRODUCT = PAST_DAY0 and not IS_TEMPLATE


def template_seed_only(what):
    """Skip in a product past Day 0. what: the template-only state the test needs, in a few words."""
    return unittest.skipIf(IN_PRODUCT, "product past Day 0: this test needs %s, which only the template has" % what)


def agent_path(agent, root=ROOT):
    """The agent's file: .claude/agents/<id>.md when awake, else agents-dormant/<id>.md."""
    awake = os.path.join(root, ".claude", "agents", agent + ".md")
    return awake if os.path.exists(awake) else os.path.join(root, "agents-dormant", agent + ".md")


def agent_rel(agent, root=ROOT):
    """agent_path() relative to root, with forward slashes."""
    return os.path.relpath(agent_path(agent, root), root).replace(os.sep, "/")


def seed_enable_list(text):
    """memory/enable-list.yaml as the template ships it: product_type, day0 and phase blank, nothing
    awake. Day 0 fills these in a product; a test fixture that needs the seed starts from this."""
    seed = {"product_type": 'product_type: ""          # one of: Free online tool, Mobile app, Prosumer SaaS, B2B SaaS',
            "day0": 'day0: ""                  # YYYY-MM-DD; week 0 of both clocks',
            "phase": 'phase: ""                 # the rollout phase name, from design/spec.json',
            "awake": 'awake: []                 # agent ids with a file in .claude/agents/'}
    out, skipping = [], False
    for line in text.split("\n"):
        if skipping and line.startswith("  - "):
            continue
        skipping = False
        key = line.split(":", 1)[0] if ":" in line and not line.startswith(("#", " ")) else None
        if key in seed:
            out.append(seed[key])
            skipping = key == "awake"
            continue
        out.append(line)
    return "\n".join(out)


def seed_intake(text):
    """memory/00-intake.md with every front matter value blank, as the template ships it. A sync test
    that uses this repository as the template source starts from it: template_sync refuses a source
    whose intake is filled."""
    lines = text.split("\n")
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return text
    end = lines.index("---", 1)
    for i in range(1, end):
        line = lines[i]
        if line and not line.startswith(("#", " ")) and ":" in line:
            lines[i] = line.split(":", 1)[0] + ': ""'
    return "\n".join(lines)


# The template's seed of the files a product owns. A product's own copies of these change as the
# runbooks fill them (the intake, memory sections, ledgers, guardrails thresholds, the model map,
# lanes, named queries), so a test that needs the template's blank copy reads it from tests/seed/,
# which the template ships and every sync brings. In the template the copies must equal the live
# files (tests/config/test_repo_state.py); refresh them with: python3 -m tests.repo_state --refresh-seed
SEED_DIR = os.path.join(ROOT, "tests", "seed")
SEED_CLASSES = ("excluded", "seeded", "merged")      # scripts/template_sync.py classify()
SEED_LEFT_OUT = ("COMPAT.md",)                     # merged row by row; no test reads it as the seed
# Every copy ends in .seed, so nothing reads it as the real file: Claude Code would load a nested
# CLAUDE.md, and the docs, PII and path scans glob for *.md, *.sql and *.yaml.
SEED_SUFFIX = ".seed"


def seed_path(rel):
    """tests/seed/<rel>.seed: the template's copy of a product-owned file."""
    return os.path.join(SEED_DIR, *rel.split("/")) + SEED_SUFFIX


def seed_read(rel, binary=False):
    """The template's copy of a product-owned file, in the template and in a product alike."""
    with open(seed_path(rel), "rb" if binary else "r", **({} if binary else {"encoding": "utf-8"})) as f:
        return f.read()


def seed_rels():
    """The repository-relative paths tests/seed/ holds, sorted."""
    out = []
    for dirpath, _dirs, files in os.walk(SEED_DIR):
        for name in files:
            if name == "__pycache__" or name.endswith(".pyc"):
                continue
            rel = os.path.relpath(os.path.join(dirpath, name), SEED_DIR).replace(os.sep, "/")
            out.append(rel[:-len(SEED_SUFFIX)] if rel.endswith(SEED_SUFFIX) else rel)
    return sorted(out)


def expected_seed_rels(root=ROOT):
    """The product-owned files of this repository (git ls-files) that tests/seed/ must hold: the
    sync's excluded, seeded and merged classes, without .gitkeep files and SEED_LEFT_OUT."""
    import sys
    scripts = os.path.join(root, "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import template_sync
    out = subprocess.run(["git", "-C", root, "ls-files", "-z"], stdout=subprocess.PIPE, check=True).stdout
    rels = [p for p in out.decode("utf-8").split("\0") if p]
    return sorted(p for p in rels if template_sync.classify(p) in SEED_CLASSES
                  and os.path.basename(p) != ".gitkeep" and p not in SEED_LEFT_OUT)


def refresh_seed(root=ROOT):
    """Template only: copy every expected seed file into tests/seed/ and drop stale copies."""
    if not IS_TEMPLATE or PAST_DAY0:
        raise SystemExit("refresh the seed only in mkt-template, with its intake blank")
    import shutil
    want = expected_seed_rels(root)
    for rel in seed_rels():
        if rel not in want:
            os.remove(seed_path(rel))
    for rel in want:
        os.makedirs(os.path.dirname(seed_path(rel)), exist_ok=True)
        shutil.copyfile(os.path.join(root, *rel.split("/")), seed_path(rel))
    return want


if __name__ == "__main__":
    import sys
    if sys.argv[1:] != ["--refresh-seed"]:
        raise SystemExit("usage: python3 -m tests.repo_state --refresh-seed")
    for rel in refresh_seed():
        print("seed", rel)
