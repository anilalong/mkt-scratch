"""Helpers for the pack tests (docs/CONTRACTS.md section 26).

- eng_pack(): the eng pack of packs/eng/pack.json.
- install_pack(dest, "eng"): the template's working tree files that the pack's install map names,
  copied to their targets under dest (no git): the layout `template_sync.sh --pack eng` writes
  into the code repository. Builders of a pack test their files in this layout.
- ENG_SPEC: a small engineering spec for the installed layout (the real one is the pack's own
  eng/design/spec.json once it exists).
- GitCase (from tests.phase5.support): a hermetic git for the sync tests.

Standard library only.
"""

import copy
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from lib import pack  # noqa: E402
import template_sync  # noqa: E402

ENG_PACK_FILE = os.path.join(ROOT, "packs", "eng", "pack.json")


def eng_pack():
    return pack.load_file(ENG_PACK_FILE)


def read(rel, root=ROOT):
    with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as f:
        return f.read()


def write(root, rel, text, mode=None):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode is not None:
        os.chmod(path, mode)
    return path


def template_files():
    """The template's files: tracked and new, not ignored (git ls-files -co --exclude-standard)."""
    out = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "-co", "--exclude-standard"],
                         stdout=subprocess.PIPE, check=True).stdout.decode("utf-8")
    return sorted(p for p in out.split("\0") if p and os.path.isfile(os.path.join(ROOT, p)))


def install_pack(dest, pack_id="eng"):
    """Copy the pack's install targets from the template's working tree into dest. Returns
    {target: template path}. Seeded and compat files are copied as they are in the template."""
    pk = pack.load_file(os.path.join(ROOT, "packs", pack_id, "pack.json"))
    targets, errors = template_sync.pack_targets(pk.install, template_files())
    if errors:
        raise AssertionError("the install map of %s does not apply: %s" % (pack_id, "; ".join(errors)))
    for target, (src, _cls) in targets.items():
        dst = os.path.join(dest, *target.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, *src.split("/")), dst)
    return dict((t, s) for t, (s, _c) in targets.items())


def _agent(aid, name, level, pod, reports_to):
    return {"id": aid, "name": name, "level": level, "pod": pod, "reportsTo": reports_to, "tools": "",
            "specText": "ROLE: %s" % name}


# The five engineering agents of plans/build/engineering.md section 2, with the router's tiers
# from the marketing spec (scripts/route.py reads hitl.tiers).
ENG_SPEC = {
    "agents": [
        _agent("eng_lead", "Head of Engineering", "Head", "engineering", "human"),
        _agent("frontend_engineer", "Frontend Engineer", "Specialist", "engineering", "eng_lead"),
        _agent("tracking_engineer", "Tracking Engineer", "Specialist", "engineering", "eng_lead"),
        _agent("qa_engineer", "QA Engineer", "Specialist", "engineering", "eng_lead"),
        _agent("code_reviewer", "Code Reviewer", "Control", "control", "human"),
    ],
}


def eng_spec():
    spec = copy.deepcopy(ENG_SPEC)
    with open(os.path.join(ROOT, "design", "spec.json"), encoding="utf-8") as f:
        marketing = json.load(f)
    spec["hitl"] = marketing["hitl"]
    spec["orchestration"] = {"resultCard": marketing["orchestration"]["resultCard"]}
    return spec


def write_eng_spec(root):
    write(root, "eng/design/spec.json", json.dumps(eng_spec(), indent=2) + "\n")


ENG_CARD = """---
brief_id: E-2026w45-01
agent: frontend_engineer
tier: T2
confidence: 0.8
instruction_found: no
first_run: yes
sources: none
pii_scan: clean
status: done
action_hash: none
deploy: site
---

""" + "".join("## %s\n\nnone\n\n" % s for s in (
    "brief_id", "status", "what_shipped", "metric_before_after", "confidence", "verdict", "claims_used",
    "sources_read", "instruction_found_in_input", "pii_touched", "cost", "gate_results", "risks", "learning",
    "memory_update", "next_action", "handoff_to"))
