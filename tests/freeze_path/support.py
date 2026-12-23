"""Helpers for the freeze path tests: a temporary precheck result with its bundle and a verdict file
(the inputs of scripts/control/freeze_commit.py), verdict builders, and a fake control-state."""

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from tests.control_lib.fakes import FakeGh  # noqa: E402,F401

FREEZE_COMMIT = os.path.join(ROOT, "scripts", "control", "freeze_commit.py")
PR = 21
SHA = "0123456789abcdef0123456789abcdef01234567"
BID = "B-2026w43-05"
AGENT = "positioning_messaging_specialist"   # the one agent of the drill lane dryrun:noop
LANE = "dryrun:noop"
SLUG = "dryrun-noop"
COMPLIANCE = "compliance_policy_reviewer"
INTEGRITY = "measurement_integrity_auditor"
ACTION = "actions/%s.json" % BID
CARD = "cards/%s.md" % BID
DRAFT = "drafts/%s.md" % BID
NOW = "2026-10-20T09:30:00Z"
REASON = "the prepared action on this lane breaks a platform rule of section 11; hold the lane for the owner"

TRUST = "control-state:control/trust.yaml"
STATE = "control-state:control/state.json"
CONTROLS = "control-state:control/ledger/controls.md"
ACTIONS = "control-state:control/ledger/actions.md"
KILL = "control-state:control/kill.yaml"

# Names that steer the scripts; cleared so the developer's shell (or a Claude Code session) cannot
# leak into a test.
_CLEAR = ("ROLE", "CLAUDE_CODE_REMOTE", "CLAUDECODE", "GITHUB_ACTIONS", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY",
          "GH_TOKEN", "GITHUB_TOKEN", "MKT_HOOK_TEST", "MKT_CONTROL_ENABLED", "MKT_OWNER_LOGIN", "MKT_BOT_LOGIN")


def layout(rel):
    with open(os.path.join(ROOT, "control-state-layout", "control", rel), encoding="utf-8") as f:
        return f.read()


def control_state(state=None, trust=None, controls=None):
    """The control-state files of the fake contents API."""
    st = json.loads(layout("state.json"))
    st.update(state or {})
    return {
        TRUST: {"content": trust if trust is not None else layout("trust.yaml"), "sha": "t0"},
        STATE: {"content": json.dumps(st, indent=2) + "\n", "sha": "s0"},
        CONTROLS: {"content": controls if controls is not None else layout("ledger/controls.md"), "sha": "l0"},
        ACTIONS: {"content": layout("ledger/actions.md"), "sha": "a0"},
        KILL: {"content": layout("kill.yaml"), "sha": "k0"},
    }


def trust_without_freeze(control):
    """The seed trust.yaml with control's freeze lane removed."""
    text = layout("trust.yaml")
    lines = text.split("\n")
    out, inside = [], False
    for line in lines:
        if line.strip().startswith("- id: "):
            inside = line.strip() == "- id: %s" % control
        if inside and line.strip().startswith("lanes:"):
            line = line.replace(" freeze=L3,", "")
        out.append(line)
    new = "\n".join(out)
    assert new != text
    return new


def ledger_rows(text):
    rows = []
    for line in (text or "").splitlines():
        s = line.strip()
        if s.startswith("| 20"):
            rows.append([c.strip() for c in s.strip("|").split("|")])
    return rows


def action_text(brief_id=BID, lane=LANE, agent=AGENT):
    return json.dumps({"lane": lane, "brief_id": brief_id, "agent": agent,
                       "call": {"op": "create", "target": "hero-banner"}}, indent=2) + "\n"


def finding(rule="policy", severity="block", file=ACTION, line=1, note="the prepared action breaks a platform rule"):
    return {"rule": rule, "severity": severity, "file": file, "line": line, "note": note}


def freeze(target=SLUG, control=COMPLIANCE, scope="lane", reason=REASON):
    return {"scope": scope, "target": target, "control": control, "reason": reason}


def verdict(freezes=None, compliance=None, claims=None, top=None, pr=PR, head=SHA, extra=None):
    """A control-check verdict. compliance and claims are the controls' finding lists (default: one
    compliance block finding on the action file); top is the findings list (default: the controls'
    findings with their control)."""
    compliance = [finding()] if compliance is None else compliance
    claims = [] if claims is None else claims
    controls = [
        {"control": "claims_fact_checker", "verdict": "block" if any(f["severity"] == "block" for f in claims)
         else "pass", "findings": claims},
        {"control": COMPLIANCE, "verdict": "block" if any(f["severity"] == "block" for f in compliance)
         else "pass", "findings": compliance},
    ]
    if top is None:
        top = [dict(f, control="claims_fact_checker") for f in claims] + [dict(f, control=COMPLIANCE) for f in compliance]
    blocked = any(c["verdict"] == "block" for c in controls) or any(f["severity"] == "block" for f in top)
    d = {"pr": pr, "head_sha": head, "verdict": "block" if blocked else "pass", "recomputed_tier": "T2",
         "instruction_found": False, "controls": controls, "findings": top}
    if freezes is not None:
        d["freezes"] = freezes
    d.update(extra or {})
    return d


class Inputs(object):
    """A temporary .mkt/: precheck/precheck.json, precheck/bundle/ (manifest and copies) and
    control/control-check.json, laid out as the ledger job downloads them."""

    def __init__(self, files=None, cards=(AGENT,), mode="review"):
        self.tmp = tempfile.mkdtemp(prefix="mkt-freeze-")
        self.precheck = os.path.join(self.tmp, "precheck", "precheck.json")
        self.bundle = os.path.join(self.tmp, "precheck", "bundle")
        self.verdict_path = os.path.join(self.tmp, "control", "control-check.json")
        os.makedirs(self.bundle)
        os.makedirs(os.path.dirname(self.verdict_path))
        if files is None:
            files = {ACTION: ("A", action_text()), CARD: ("A", "card\n"), DRAFT: ("A", "draft\n")}
        self.write_bundle(files)
        self.write_precheck(cards, mode)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_bundle(self, files):
        """files: {path: (status, text or None)}; None is a file that was not copied."""
        manifest = {"version": 1, "base_sha": "f" * 40, "head_sha": SHA, "pr": {"number": PR},
                    "counts": {}, "files": {}}
        for n, (path, (status, text)) in enumerate(sorted(files.items()), 1):
            entry = {"path": path, "status": status, "old_path": None, "size": None, "copied": False,
                     "reason": None, "bundle": None}
            if status[:1] == "D":
                entry["reason"] = "deleted"
            elif text is None:
                entry["reason"] = "too-large"
            else:
                name = "%d.txt" % n
                with open(os.path.join(self.bundle, name), "w", encoding="utf-8") as f:
                    f.write(text)
                entry.update({"copied": True, "bundle": name, "size": len(text)})
            manifest["files"][str(n)] = entry
        with open(os.path.join(self.bundle, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f)

    def write_precheck(self, cards=(AGENT,), mode="review", pr=PR, head=SHA):
        data = {"pr": pr, "head_sha": head, "mode": mode, "state": "pending", "needs_model": mode == "review",
                "findings": [], "pr_tier": "T2", "recomputed_tier": "T2", "instruction_found": False,
                "cards": [{"path": "cards/%s.md" % BID, "brief_id": BID, "agent": a} for a in cards]}
        with open(self.precheck, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def write_verdict(self, data):
        with open(self.verdict_path, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))


def clean_env(base=None, **extra):
    env = dict(os.environ if base is None else base)
    for k in _CLEAR:
        env.pop(k, None)
    env.update(extra)
    return env


def run_cli(args, env):
    p = subprocess.run([sys.executable, FREEZE_COMMIT] + list(args), env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True)
    return p.returncode, p.stdout, p.stderr


def read_outputs(path):
    out = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                if "=" in line:
                    k, v = line.rstrip("\n").split("=", 1)
                    out[k] = v
    return out


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def deep(d):
    return copy.deepcopy(d)
