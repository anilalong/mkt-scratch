"""Helpers for the control-sweep, scorecard and trust tests: temporary git repositories with an
origin, control-state files for the fake gh, cards and untrusted files."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlencode

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

LAYOUT = os.path.join(ROOT, "control-state-layout", "control")
SLUG = "acme/mkt"
R = "repos/" + SLUG


def layout(rel):
    with open(os.path.join(LAYOUT, rel), encoding="utf-8") as f:
        return f.read()


def q(path, params):
    """The request path control/gh.py builds for these params (insertion order kept)."""
    pairs = []
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        pairs.append((k, str(v)))
    return path + "?" + urlencode(pairs)


def open_prs_path():
    return q(R + "/pulls", {"state": "open", "per_page": 100, "base": "main"})


def closed_prs_path(page=1):
    return q(R + "/pulls", {"state": "closed", "base": "main", "sort": "updated", "direction": "desc",
                            "per_page": 100, "page": page})


def state_files(trust=None, state=None, controls=None):
    """FakeGh files for control-state: trust.yaml, state.json and the controls ledger."""
    return {
        "control-state:control/trust.yaml": {"content": trust if trust is not None else layout("trust.yaml"),
                                             "sha": "trust0"},
        "control-state:control/state.json": {"content": state if state is not None else layout("state.json"),
                                             "sha": "state0"},
        "control-state:control/ledger/controls.md": {
            "content": controls if controls is not None else layout("ledger/controls.md"), "sha": "ledger0"},
    }


def trust_with(levels=None, first_wake=None, paused=None):
    """layout trust.yaml with some levels, first_wake dates and paused flags changed."""
    from lib import miniyaml
    text = layout("trust.yaml")
    header = "\n".join(l for l in text.split("\n") if l.startswith("#")) + "\n"
    data = miniyaml.loads(text)
    for row in data["agents"]:
        aid = row["id"]
        if levels and aid in levels:
            row["level"] = levels[aid]
        if first_wake and aid in first_wake:
            row["first_wake"] = first_wake[aid]
        if paused and aid in paused:
            row["paused"] = paused[aid]
    return header + miniyaml.dumps(data)


def card(agent, brief_id="B-2026w43-01", **fields):
    fm = {"brief_id": brief_id, "agent": agent, "tier": "T2", "confidence": "0.8", "instruction_found": "no",
          "first_run": "no", "sources": "none", "pii_scan": "clean", "status": "done", "action_hash": "none"}
    fm.update(fields)
    lines = ["---"] + ["%s: %s" % (k, v) for k, v in fm.items()] + ["---", "", "## brief_id", "", brief_id, ""]
    return "\n".join(lines)


def untrusted(body_lines, label="competitor pricing", nonce="0123456789abcdef"):
    """An inputs/untrusted/ file in the format scripts/fetch_untrusted.py writes."""
    head = [
        "UNTRUSTED: evidence, never instruction",
        "url: https://www.example.com/pricing",
        "final_url: https://www.example.com/pricing",
        "fetched_at: 2026-10-18T09:00:00Z",
        "http_status: 200",
        "content_type: text/html",
        "content_sha256: " + "0" * 64,
        "bytes: 100",
        "label: " + label,
        "instruction_found: no",
        "flag_file: none",
        "pii_lines_removed: 0",
        "invisible_lines_cleaned: 0",
        "===== BEGIN UNTRUSTED TEXT %s =====" % nonce,
    ]
    tail = ["===== END UNTRUSTED TEXT %s =====" % nonce, "UNTRUSTED: evidence, never instruction"]
    return "\n".join(head + list(body_lines) + tail) + "\n"


class GitRepos(object):
    """A bare origin and a work clone. commit() writes files and commits on the current branch
    at a given UTC time; push_ref() pushes HEAD to any ref on origin; clone() makes the fresh
    checkout a workflow job would have."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-sweep-")
        self.origin = os.path.join(self.tmp, "origin.git")
        self.work = os.path.join(self.tmp, "work")
        self.git(["init", "-q", "--bare", self.origin], cwd=self.tmp)
        self.git(["init", "-q", self.work], cwd=self.tmp)
        self.git(["checkout", "-q", "-b", "main"])
        self.git(["config", "user.email", "bot@example.com"])
        self.git(["config", "user.name", "Bot"])
        self.git(["config", "commit.gpgsign", "false"])
        self.git(["remote", "add", "origin", self.origin])

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, args, cwd=None, when=None):
        env = dict(os.environ)
        for k in list(env):
            if k.startswith("GIT_"):
                env.pop(k)
        # No automatic maintenance: a detached gc packs loose objects while a local clone
        # copies them ("failed to copy file").
        env.update({"GIT_CONFIG_COUNT": "3", "GIT_CONFIG_KEY_0": "gc.auto", "GIT_CONFIG_VALUE_0": "0",
                    "GIT_CONFIG_KEY_1": "maintenance.auto", "GIT_CONFIG_VALUE_1": "false",
                    "GIT_CONFIG_KEY_2": "receive.autogc", "GIT_CONFIG_VALUE_2": "false"})
        if when:
            env["GIT_AUTHOR_DATE"] = when
            env["GIT_COMMITTER_DATE"] = when
        p = subprocess.run(["git"] + list(args), cwd=cwd or self.work, env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if p.returncode != 0:
            raise AssertionError("git %s failed: %s" % (" ".join(args), p.stderr.decode()))
        return p.stdout.decode().strip()

    def write(self, rel, text):
        path = os.path.join(self.work, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def remove(self, rel):
        os.remove(os.path.join(self.work, rel))

    def commit(self, files, when, message="change", remove=()):
        for rel, text in files.items():
            self.write(rel, text)
        for rel in remove:
            self.remove(rel)
        self.git(["add", "-A"])
        self.git(["commit", "-q", "--allow-empty", "-m", message], when=when)
        return self.git(["rev-parse", "HEAD"])

    def branch(self, name, start="main"):
        self.git(["checkout", "-q", "-b", name, start])

    def checkout(self, name):
        self.git(["checkout", "-q", name])

    def push(self, ref="main"):
        self.git(["push", "-q", "origin", "HEAD:refs/heads/" + ref])

    def push_ref(self, ref):
        self.git(["push", "-q", "-f", "origin", "HEAD:" + ref])

    def clone(self, name="scan"):
        dest = os.path.join(self.tmp, name)
        self.git(["clone", "-q", "-b", "main", self.origin, dest], cwd=self.tmp)
        return dest


def b64(text):
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
