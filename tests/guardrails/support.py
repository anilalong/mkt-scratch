"""Helpers for the guardrail tests: small replayed ledgers built in a temporary folder, a
guardrails.yaml with the template's rows, a stub lower.py and a clean environment.

A replayed ledger here has the layout of tests/fixtures/guardrails/replayed-ledger: replay.yaml,
readings.md (tables Readings and Forced readings), memory/08-channel-ledger.md (Ledger,
Reconciliation to payments) and control/ledger/actions.md.
"""

import datetime
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from lib import miniyaml  # noqa: E402
from tests.repo_state import seed_read  # noqa: E402

UTC = datetime.timezone.utc
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "guardrails", "replayed-ledger")
GUARDRAILS = os.path.join(ROOT, "guardrails.yaml")
LAYOUT = os.path.join(ROOT, "control-state-layout", "control")
READING_HEAD = ("| time (UTC) | lane | channel | campaign | spend USD | activations | conversions | events | clicks |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n")
WEEK_HEAD = ("| week | channel | spend USD | learning yes/no | users | activated | paid | reported cost per activation "
             "| incremental cost per activation | payback months | source |\n"
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n")
RECON_HEAD = ("| week | platform-reported conversions | payments | variance percent |\n"
              "| --- | --- | --- | --- |\n")
ACTION_HEAD = ("| time (UTC) | action id | lane | agent | PR | merge commit | action_hash | outcome | undo |\n"
               "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n")
LANE = "dryrun:noop"
# Names the scripts under test read, or that stop them; cleared so the developer's shell (a
# Claude Code session sets CLAUDECODE; the tests workflow sets GITHUB_ACTIONS) cannot leak in.
_CLEAR = ("ROLE", "CLAUDE_CODE_REMOTE", "CLAUDECODE", "GITHUB_ACTIONS", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY",
          "GITHUB_REPOSITORY", "GH_TOKEN", "GITHUB_TOKEN", "GH_BIN", "MKT_REPO_SLUG", "MKT_CONTROL_ENABLED",
          "MKT_OWNER_LOGIN", "MKT_BOT_LOGIN", "MKT_TZ", "MKT_GUARDRAILS_MODE", "HEARTBEAT_SCHEDULE", "MKT_HOOK_TEST")


def t(text):
    """'2026-10-12T10:00:00Z' -> aware UTC datetime."""
    return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def clean_env(**extra):
    env = dict(os.environ)
    for k in _CLEAR:
        env.pop(k, None)
    env.update(extra)
    return env


def reading(when, spend=0.0, activations=0, conversions=0, events=0, clicks=0, lane=LANE, channel="test",
            campaign="camp-1"):
    when = when if isinstance(when, str) else iso(when)
    return "| %s | %s | %s | %s | %.2f | %d | %d | %d | %d |" % (when, lane, channel, campaign, spend, activations,
                                                                conversions, events, clicks)


def hourly(start, hours, **kw):
    """One reading per hour, the first one hour after start."""
    s = t(start) if isinstance(start, str) else start
    return [reading(s + datetime.timedelta(hours=i + 1), **kw) for i in range(hours)]


def week_row(week, channel="test", spend=0.0, users=0, activated=0, paid=0, icpa="-"):
    return "| %s | %s | %.2f | no | %d | %d | %d | - | %s | - | test |" % (week, channel, spend, users, activated, paid,
                                                                         icpa)


def recon_row(week, reported, payments, variance=""):
    return "| %s | %s | %s | %s |" % (week, reported, payments, variance)


def action_row(when, outcome="noop", lane=LANE, aid="B-2026w41-01"):
    when = when if isinstance(when, str) else iso(when)
    return "| %s | %s | %s | test_channels_paid_specialist | #1 | %s | %s | %s | - |" % (
        when, aid, lane, "a" * 40, "b" * 64, outcome)


def write(path, text):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def replay_dir(base, readings=(), forced=(), weeks=None, recon=None, actions=None, thresholds=None,
               start="2026-10-05T00:00:00Z", span_days=14):
    """A replayed ledger under base/replay. weeks, recon or actions None leaves that table empty;
    thresholds maps a row id to its threshold text."""
    path = os.path.join(base, "replay")
    if os.path.isdir(path):
        shutil.rmtree(path)
    th = thresholds if thresholds is not None else {"g01": "30.00", "g02": "60.00", "g03": "3.95", "g04": "90.00"}
    manifest = {"start": start, "span_days": str(span_days),
                "thresholds": [{"id": k, "threshold": v} for k, v in sorted(th.items())]}
    if not th:
        manifest["thresholds"] = []
    write(os.path.join(path, "replay.yaml"), miniyaml.dumps(manifest))
    write(os.path.join(path, "readings.md"), "# Readings\n\n## Readings\n\n" + READING_HEAD + "\n".join(readings)
          + "\n\n## Forced readings\n\n" + READING_HEAD + "\n".join(forced) + "\n")
    write(os.path.join(path, "memory", "08-channel-ledger.md"),
          "# 08 Channel ledger\n\n## Ledger\n\n" + WEEK_HEAD + "\n".join(weeks or []) + "\n\n## Holdouts\n\nNone.\n\n"
          "## Reconciliation to payments\n\n" + RECON_HEAD + "\n".join(recon or []) + "\n")
    write(os.path.join(path, "control", "ledger", "actions.md"),
          "# Actions ledger\n\n" + ACTION_HEAD + "\n".join(actions or []) + "\n")
    return path


# The dry run of the shipped replayed ledger evaluates 11 rows with the template's guardrails.yaml.
# replay.yaml sets the thresholds of g01 to g04; the one other cap row with an input in the replay,
# g27, runs on guardrails.yaml's own threshold, empty in the template and a number in a product
# once fill_guardrails has the payback-proxy cap of memory/07.
REPLAY_EVALUATED = 11
REPLAY_OWN_THRESHOLD = ("g27",)


def replay_evaluated(guardrails=GUARDRAILS):
    """The rows the dry run of the shipped replayed ledger evaluates with this guardrails.yaml:
    REPLAY_EVALUATED, plus each REPLAY_OWN_THRESHOLD row whose threshold is a number."""
    rows = dict((r["id"], r) for r in miniyaml.load(guardrails)["rows"])
    n = REPLAY_EVALUATED
    for rid in REPLAY_OWN_THRESHOLD:
        try:
            float((rows[rid].get("threshold") or "").strip())
        except ValueError:
            continue
        n += 1
    return n


def guardrails_file(base, changes=None, drop=(), name="guardrails.yaml"):
    """The template's guardrails.yaml rows (and nothing else), with per-row changes {id: {key: value}}.
    Read from the seed: a product's own file has thresholds and active rows."""
    data = miniyaml.loads(seed_read("guardrails.yaml"))
    rows = []
    for row in data["rows"]:
        if row["id"] in drop:
            continue
        row = dict(row)
        row.update((changes or {}).get(row["id"], {}))
        rows.append(row)
    path = os.path.join(base, name)
    write(path, miniyaml.dumps({"rows": rows}))
    return path


STUB_LOWER = r'''#!PYTHON
"""Stub of scripts/control/lower.py for the guardrail tests: records argv, prints one record."""
import json, os, sys
argv = sys.argv[1:]
with open(os.environ.get("STUB_LOWER_LOG", os.devnull), "a") as f:
    f.write(json.dumps(argv) + "\n")
code = int(os.environ.get("STUB_LOWER_EXIT", "0"))
if code == 1:
    print(json.dumps({"refused": "lane is not a lower-only spend lane"}))
    sys.exit(1)
if code:
    sys.stderr.write("lower.py: error: stub failure\n")
    sys.exit(code)
lane = argv[argv.index("--lane") + 1]
target = argv[argv.index("--target") + 1]
print(json.dumps({"lane": lane, "target": target, "op": "pause", "would": "pause %s" % target,
                  "performed": False, "dry_run": "--dry-run" in argv}))
'''


def stub_lower(base):
    path = os.path.join(base, "lower.py")
    write(path, STUB_LOWER.replace("PYTHON", sys.executable, 1))
    os.chmod(path, 0o755)
    return path


def lower_calls(log):
    if not os.path.exists(log):
        return []
    with open(log) as f:
        return [json.loads(line) for line in f if line.strip()]


def layout(rel):
    with open(os.path.join(LAYOUT, rel), encoding="utf-8") as f:
        return f.read()
