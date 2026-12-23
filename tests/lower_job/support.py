"""Helpers for the lower job tests: a simulated vendor behind a spend lane's lower adapter, the
control-state files with every row that stops a ship, a clean environment, and LaneRunner, the
local Actions runner of tests/integration/actions_runner.py extended with what the lower job uses
(a matrix from a job output, lane environments with their own secrets, `secrets[...]`)."""

import datetime
import decimal
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from tests.integration import actions_runner as ar  # noqa: E402

from lanes import base  # noqa: E402

LAYOUT = os.path.join(ROOT, "control-state-layout", "control")
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "heartbeat.yml")
LOWER = os.path.join(ROOT, "scripts", "control", "lower.py")
DRYRUN = "dryrun:noop"
SPEND = "meta-ads-api:spend"     # a lower-only spend lane of policy/scopes.yaml (no adapter ships)
KEY = "spend-scope-key-not-real-0123"
UTC = datetime.timezone.utc
ACTIONS = "control-state:control/ledger/actions.md"
# Names that would steer or stop the scripts under test; cleared from the developer's shell.
_CLEAR = ("ROLE", "CLAUDE_CODE_REMOTE", "CLAUDECODE", "GITHUB_ACTIONS", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY",
          "GITHUB_REPOSITORY", "GH_TOKEN", "GITHUB_TOKEN", "GH_BIN", "MKT_REPO_SLUG", "MKT_CONTROL_ENABLED",
          "MKT_OWNER_LOGIN", "MKT_BOT_LOGIN", "MKT_TZ", "MKT_GUARDRAILS_MODE", "HEARTBEAT_SCHEDULE", "MKT_HOOK_TEST",
          "MKT_GUARDRAILS_LOWER", "LANE_VARS", "LOWER_LANE", "LOWER_LANE_KEY", "LOWER_PAUSES")


def clean_env(**extra):
    env = dict(os.environ)
    for k in _CLEAR:
        env.pop(k, None)
    env.update(extra)
    return env


def layout(rel):
    with open(os.path.join(LAYOUT, rel), encoding="utf-8") as f:
        return f.read()


def lane_vars(**switches):
    """LANE_VARS JSON: lane_vars(dryrun_noop="true") -> {"MKT_LANE_DRYRUN_NOOP_ENABLED": "true"}."""
    return json.dumps(dict(("MKT_LANE_%s_ENABLED" % k.upper(), v) for k, v in switches.items()))


def control_state(blocking=True):
    """The control-state files of the fake gh. blocking: every row that stops a ship or a T1 merge
    (CONTRACTS.md 22.4): kill rows of every scope, freezes of the lanes and of budget_controller,
    takedown rows and pause_72h. None of them may stop a lower."""
    files = {
        "control-state:control/trust.yaml": {"content": layout("trust.yaml"), "sha": "t0"},
        "control-state:control/kill.yaml": {"content": layout("kill.yaml"), "sha": "k0"},
        "control-state:control/state.json": {"content": layout("state.json"), "sha": "s0"},
        ACTIONS: {"content": layout("ledger/actions.md"), "sha": "a0"},
    }
    if blocking:
        rows = []
        for scope, target in (("all", ""), ("agent", "budget_controller"), ("pod", "control"),
                              ("lane", "dryrun-noop"), ("lane", "meta-ads-api-spend"), ("channel", "")):
            rows.append("  - scope: %s\n    target: \"%s\"\n    agents: \"\"\n    reason: drill\n    by: owner\n"
                        "    at: 2026-10-19T08:00:00Z\n" % (scope, target))
        files["control-state:control/kill.yaml"]["content"] = "rows:\n" + "".join(rows)
        state = json.loads(layout("state.json"))
        state["pause_72h"] = True
        state["freezes"] = [
            {"scope": "lane", "target": "", "control": "budget_controller", "reason": "drill", "by": "owner",
             "at": "2026-10-19T08:00:00Z"},
            {"scope": "agent", "target": "budget_controller", "control": "agent_evaluator", "reason": "drill",
             "by": "owner", "at": "2026-10-19T08:00:00Z"}]
        state["takedowns"] = [{"action_id": "B-2026w43-01", "lane": DRYRUN, "reason": "drill",
                               "at": "2026-10-19T08:00:00Z", "by": "owner"}]
        files["control-state:control/state.json"]["content"] = json.dumps(state)
    return files


def pause_entry(lane=DRYRUN, target="camp-1", mode="dry-run", fired_at="2026-10-19T10:15:00Z", age=600.0,
                sla=900, rows=("g03",)):
    return {"lane": lane, "target": target, "reason": "guardrail %s: %s" % (rows[0] if rows else "g03", lane),
            "rows": list(rows), "mode": mode, "fired_at": fired_at, "crossing_age_seconds": age, "sla_seconds": sla}


def pages_and_ledger(fake):
    posts = [c for c in fake.calls() if c["method"] == "POST" and c["path"].endswith("/issues")]
    text = fake.file(ACTIONS) or ""
    lines = [ln for ln in text.splitlines() if ln.startswith("| 20")]
    return posts, lines


# ---------------------------------------------------------------- a simulated vendor

class Vendor(object):
    """A vendor account: caps and paused targets, and an optional racer that changes a cap between
    the adapter's read and its write (someone else lowering or raising it)."""

    def __init__(self, caps=None):
        self.caps = dict((k, decimal.Decimal(str(v))) for k, v in (caps or {}).items())
        self.paused = set()
        self.racer = None
        self.log = []


class SpendAdapter(base.Adapter):
    """A spend lane's lower adapter over Vendor: an honest conditional write (the cap changes only
    while it still equals `expected`). Subclasses break one rule each for the property tests."""

    LANE = SPEND
    CONDITIONAL_LOWER = True
    vendor = None   # set per test

    def __init__(self, key=None):
        base.Adapter.__init__(self, key)
        self.keys_seen = [key]

    def read_cap(self, target):
        self.vendor.log.append(("read_cap", target))
        cap = self.vendor.caps.get(target)
        return None if cap is None else str(cap)

    def _race(self, target):
        if self.vendor.racer is not None:
            self.vendor.racer(self.vendor, target)

    def pause(self, target):
        self.vendor.log.append(("pause", target))
        self.vendor.paused.add(target)
        return {"performed": True, "would": "pause %s" % target}

    def lower(self, target, value, expected):
        self._race(target)
        self.vendor.log.append(("lower", target, str(value), str(expected)))
        if self.vendor.caps.get(target) != decimal.Decimal(str(expected)):
            return {"performed": False, "conflict": True}
        self.vendor.caps[target] = decimal.Decimal(str(value))
        return {"performed": True, "would": "lower %s from %s to %s" % (target, expected, value)}

    def do(self, call):
        raise AssertionError("lower.py called do() on a lower adapter")

    def undo(self, result):
        raise AssertionError("lower.py called undo() on a lower adapter")


def adapter_class(vendor, cls=SpendAdapter):
    """A fresh subclass bound to one vendor (class attributes stay per test)."""
    return type("Bound" + cls.__name__, (cls,), {"vendor": vendor})


# ---------------------------------------------------------------- the runner, with lane environments

_FROM_JSON = re.compile(r"^\$\{\{\s*fromJSON\(\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*\)\s*\}\}$")


def _substitute(node, name, entry):
    """The job with `${{ matrix.<name>.<field> }}` and `secrets[matrix.<name>.<field>]` made concrete."""
    if isinstance(node, dict):
        return dict((k, _substitute(v, name, entry)) for k, v in node.items())
    if isinstance(node, list):
        return [_substitute(v, name, entry) for v in node]
    if not isinstance(node, str):
        return node
    node = re.sub(r"secrets\[\s*matrix\.%s\.([A-Za-z_][A-Za-z0-9_]*)\s*\]" % re.escape(name),
                  lambda m: "secrets.%s" % entry[m.group(1)], node)
    whole = re.match(r"^\$\{\{\s*matrix\.%s\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}$" % re.escape(name), node)
    if whole:
        return str(entry[whole.group(1)])
    return re.sub(r"\$\{\{\s*matrix\.%s\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}" % re.escape(name),
                  lambda m: str(entry[m.group(1)]), node)


class LaneRunner(ar.Runner):
    """ar.Runner plus: Actions environments other than `control`, each with its own secrets and the
    deployment branch main; and a matrix of one variable read with fromJSON from a job output, each
    entry run as its own job "<job> (<entry id>)". An empty matrix fails the job, as on GitHub."""

    def __init__(self, tmp, origin, fake, variables=None, environments=None, **kw):
        ar.Runner.__init__(self, tmp, origin, fake, variables, **kw)
        self.environments = {ar.ENVIRONMENT: dict(ar.SECRETS)}
        self.environments.update(environments or {})

    def _job(self, run, wf, job_id, base_dir, ctx_base):
        job = wf["jobs"][job_id]
        needs = job.get("needs") or []
        needs = [needs] if isinstance(needs, str) else list(needs)
        needs_ctx = {n: {"result": run.jobs[n]["result"], "outputs": run.jobs[n]["outputs"]} for n in needs}

        def job_status(kind):
            results = [needs_ctx[n]["result"] for n in needs]
            if kind == "success":
                return all(r == "success" for r in results)
            return any(r == "failure" for r in results)

        ctx = dict(ctx_base, needs=needs_ctx, steps={})
        cond = job.get("if")
        go = job_status("success") if cond is None else ar.condition(cond, ctx, job_status)
        if not go:
            run.jobs[job_id] = {"result": "skipped", "outputs": {}, "steps": {}}
            run.log.append("job %s: skipped" % job_id)
            return
        matrix = (job.get("strategy") or {}).get("matrix")
        if matrix is None:
            self._one(run, job_id, job, base_dir, ctx)
            return
        (name, expr), = matrix.items()
        m = _FROM_JSON.match(str(expr))
        entries = None
        if m:
            raw = ar._walk(ctx, m.group(1).split("."))
            try:
                entries = json.loads(raw or "")
            except ValueError:
                entries = None
        if not isinstance(entries, list) or not entries:
            run.jobs[job_id] = {"result": "failure", "outputs": {}, "steps": {}, "matrix": []}
            run.log.append("job %s: failure (the matrix vector %s does not contain any values)" % (job_id, name))
            return
        labels = []
        for entry in entries:
            label = "%s (%s)" % (job_id, entry.get("id", len(labels)))
            concrete = _substitute(dict((k, v) for k, v in job.items() if k not in ("strategy", "if")), name, entry)
            self._one(run, label, concrete, base_dir, dict(ctx, matrix={name: entry}, steps={}))
            labels.append(label)
        results = [run.jobs[label]["result"] for label in labels]
        run.jobs[job_id] = {"result": "failure" if "failure" in results else "success", "outputs": {}, "steps": {},
                            "matrix": labels}

    def _one(self, run, label, job, base_dir, ctx):
        environment = job.get("environment")
        if isinstance(environment, dict):
            environment = environment.get("name")
        if environment:
            ref = ctx["github"].get("ref")
            if environment not in self.environments or ref != ar.ENVIRONMENT_BRANCH:
                run.jobs[label] = {"result": "failure", "outputs": {}, "steps": {}, "environment": environment}
                run.log.append("job %s: failure (environment %s does not allow %s)" % (label, environment, ref))
                return
            ctx["secrets"] = ar._Defaulting(self.environments[environment])
        ws = os.path.join(base_dir, re.sub(r"[^A-Za-z0-9_.-]+", "_", label))
        os.makedirs(ws)
        state = {"failed": False}

        def step_status(kind):
            return (not state["failed"]) if kind == "success" else state["failed"]

        job_env = {k: ar.to_text(ar.interpolate(v, ctx, step_status)) for k, v in (job.get("env") or {}).items()}
        timeout = min(int(job.get("timeout-minutes") or 10) * 60, 600)
        run.log.append("job %s: start" % label)
        self._steps(run, job.get("steps") or [], ws, ctx, job_env, state, step_status, timeout, base_dir)
        outputs = {k: ar.to_text(ar.interpolate(v, ctx, step_status)) for k, v in (job.get("outputs") or {}).items()}
        result = "failure" if state["failed"] else "success"
        run.jobs[label] = {"result": result, "outputs": outputs, "steps": ctx["steps"], "workspace": ws,
                           "environment": environment}
        run.log.append("job %s: %s %s" % (label, result, json.dumps(outputs, sort_keys=True)))


def lane_secrets(key=None):
    """The secrets of a lane environment lane-<slug>: copies of the App secrets, and the lane key."""
    out = {"MKT_CONTROL_APP_CLIENT_ID": ar.SECRETS["MKT_CONTROL_APP_CLIENT_ID"],
           "MKT_CONTROL_APP_PRIVATE_KEY": ar.SECRETS["MKT_CONTROL_APP_PRIVATE_KEY"]}
    if key:
        out["MKT_LANE_DRYRUN_NOOP_KEY"] = key
    return out
