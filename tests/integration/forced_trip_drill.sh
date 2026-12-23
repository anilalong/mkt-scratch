#!/bin/bash
# The Phase 4 forced-trip drill, dry run (docs/roadmap.md, "Drills and runbooks": Forced trip;
# G4: "one forced trip paused the test campaign within the SLA"). Owner-run on your own machine.
# No model, no network, no real gh, no vendor, nothing written to this repository.
#
# Usage:   tests/integration/forced_trip_drill.sh [--keep] [--clock ISO] [--start-delay SECONDS]
# Needs:   bash, python3.
# --keep         keep the temporary directory and print its path.
# --clock        the time of the forced reading, inside the replay window 2026-10-05 to 2026-10-18
#                after 00:00:00 and before 23:30:00 UTC, so the next two quarter hours are the
#                same day (default 2026-10-12T10:05:00Z, a Monday).
# --start-delay  seconds a scheduled run starts late (GitHub may start one late under load);
#                default 0. The latency grows by it; above 900 s step 5 fails.
#
# It copies scripts/, design/, policy/, control-state-layout/, guardrails.yaml and the replayed
# ledger (tests/fixtures/guardrails/replayed-ledger) into a temporary folder and runs the real
# scripts there: scripts/control/guardrails_eval.py, scripts/control/heartbeat.py (check and
# apply, as the 15-minute schedule runs them, MKT_GUARDRAILS_MODE dry-run) and
# scripts/control/lower.py (run from the check step; plan and job as the lower job runs them),
# with the fake gh of tests/control_lib/fakes.py standing in for GitHub (control-state files,
# page issues).
#   1 green    guardrails_eval.py evaluate on the replayed ledger, 10 minutes before the forced
#              reading: rows evaluated, no trip, no error.
#   2 trip     a forced reading of 5.00 USD on campaign dryrun-test-1 (lane dryrun:noop) at the
#              clock pushes the day's spend over the g03 threshold (3.95 USD). The heartbeat run
#              at the first quarter hour at or after it fires g03 once, opens one page "page: guardrail g03
#              dryrun:noop (dry run) <date>", and lower.py pauses dryrun-test-1 on dryrun:noop
#              with --dry-run (exit 0, performed false); apply writes guardrail_state. Then the
#              G4b lower job's code path, as heartbeat.yml runs it with MKT_GUARDRAILS_LOWER and
#              MKT_LANE_DRYRUN_NOOP_ENABLED set to true: check's planner step (lower.py plan)
#              plans one matrix lane, dryrun:noop in the environment lane-dryrun-noop, with the
#              one pause; the lower job (lower.py job, the App token) records the pause of
#              dryrun-test-1 (performed false: the drill lane calls nothing) and writes one line
#              to control/ledger/actions.md on control-state, while control-state holds a kill
#              row of scope all, a freeze of the lane and pause_72h true: lowering spend is always
#              allowed, so none of them stops it. No page.
#   3 once     the run 15 minutes later: g03 is held, no page, no lower.py call, no lane planned
#              for the lower job.
#   4 re-arm   the first quarter hour of the next day: the day's spend is back under, g03 is
#              re-armed and guardrail_state.dry-run is empty; no page.
#   5 latency  from the crossing (the forced reading) to the end of the lower.py call, and to the
#              end of the lower job's pause, both within the 15-minute SLA of g03. The lower job
#              is taken to start when check ends; on GitHub its runner start adds to that, and
#              its run summary prints the real latency.
# Prints PASS or FAIL per step, then a line for ledger/drills.md with the measured latency.
# Exit codes: 0 every step passed, 1 a step failed, 2 a missing tool, a bad argument or a
# refused environment (ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS set: this is an owner tool;
# CLAUDECODE set: lower.py refuses inside a Claude Code session, so run it from your terminal).
set -euo pipefail

if [ -n "${ROLE:-}" ] || [ -n "${CLAUDE_CODE_REMOTE:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then
  echo "forced_trip_drill.sh: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set" >&2
  exit 2
fi
if [ -n "${CLAUDECODE:-}" ]; then
  echo "forced_trip_drill.sh: calls scripts/control/lower.py, which refuses inside a Claude Code session (CLAUDECODE is set); run the drill from your own terminal" >&2
  exit 2
fi
KEEP=0
CLOCK="2026-10-12T10:05:00Z"
DELAY=0
usage() {
  echo "usage: tests/integration/forced_trip_drill.sh [--keep] [--clock ISO] [--start-delay SECONDS]" >&2
  exit 2
}
while [ $# -gt 0 ]; do
  case "$1" in
    --keep) KEEP=1; shift ;;
    --clock) [ $# -ge 2 ] || usage; CLOCK="$2"; shift 2 ;;
    --start-delay) [ $# -ge 2 ] || usage; DELAY="$2"; shift 2 ;;
    *) usage ;;
  esac
done
case "$DELAY" in
  ''|*[!0-9]*) echo "forced_trip_drill.sh: --start-delay is a whole number of seconds" >&2; exit 2 ;;
esac
command -v python3 >/dev/null 2>&1 || { echo "forced_trip_drill.sh: python3 not found" >&2; exit 2; }

SRC="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/mkt-forced-trip.XXXXXX")"
cleanup() {
  if [ "$KEEP" = "1" ]; then
    echo "kept: $TMP"
  else
    rm -rf "$TMP"
  fi
}
trap cleanup EXIT

REPO="$TMP/repo"
OUT="$TMP/out"
mkdir -p "$REPO/tests/fixtures/guardrails" "$OUT"
export PYTHONDONTWRITEBYTECODE=1
# Nothing from your shell steers the scripts under test.
unset GH_TOKEN GITHUB_TOKEN GITHUB_REPOSITORY GITHUB_OUTPUT GITHUB_STEP_SUMMARY MKT_REPO_SLUG \
  MKT_CONTROL_ENABLED MKT_OWNER_LOGIN MKT_BOT_LOGIN MKT_TZ MKT_GUARDRAILS_MODE HEARTBEAT_SCHEDULE \
  MKT_HOOK_TEST GH_BIN 2>/dev/null || true

# ---------------------------------------------------------------- the copy
for d in scripts design policy control-state-layout; do
  cp -R "$SRC/$d" "$REPO/$d"
done
cp "$SRC/guardrails.yaml" "$REPO/guardrails.yaml"
cp -R "$SRC/tests/fixtures/guardrails/replayed-ledger" "$REPO/tests/fixtures/guardrails/replayed-ledger"
find "$REPO/scripts" -name __pycache__ -type d -prune -exec rm -rf {} +
REPLAY="$REPO/tests/fixtures/guardrails/replayed-ledger"

# ---------------------------------------------------------------- the helper
cat > "$TMP/drill.py" <<'PY'
"""Helper of tests/integration/forced_trip_drill.sh. One step per call; prints PASS or FAIL lines
and keeps what the next step needs in $DRILL_OUT/drill.json. Never prints ledger text."""
import datetime
import importlib.util
import json
import os
import subprocess
import sys
import time

repo, src, out = os.environ["DRILL_REPO"], os.environ["DRILL_SRC"], os.environ["DRILL_OUT"]
replay = os.path.join(repo, "tests", "fixtures", "guardrails", "replayed-ledger")
sys.path.insert(0, os.path.join(repo, "scripts"))
from control import guardrails_eval as ge  # noqa: E402
from control import heartbeat as hb  # noqa: E402
from control import state_commit as sc  # noqa: E402

UTC = datetime.timezone.utc
SLUG = "drill/mkt-drill"
LANE, CAMPAIGN, ROW = "dryrun:noop", "dryrun-test-1", "g03"
KEY = "%s/%s" % (ROW, LANE)
MEMO = os.path.join(out, "drill.json")


def load_fakes():
    s = importlib.util.spec_from_file_location("drill_fakes", os.path.join(src, "tests", "control_lib", "fakes.py"))
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def memo(update=None):
    data = {}
    if os.path.exists(MEMO):
        with open(MEMO) as f:
            data = json.load(f)
    if update:
        data.update(update)
        with open(MEMO, "w") as f:
            json.dump(data, f, indent=2)
    return data


def say(ok, step, text):
    print("%s  %s %s" % ("PASS" if ok else "FAIL", step, text))
    return 0 if ok else 1


def quarter_after(t):
    """The first quarter hour at or after t: the 15-minute schedule's next run."""
    q = t.replace(second=0, microsecond=0, minute=(t.minute // 15) * 15)
    return q if q == t else q + datetime.timedelta(minutes=15)


def seed_files():
    def layout(rel):
        with open(os.path.join(repo, "control-state-layout", "control", rel), encoding="utf-8") as f:
            return f.read()
    return {
        "control-state:control/state.json": {"content": layout("state.json"), "sha": "st0"},
        "control-state:control/trust.yaml": {"content": layout("trust.yaml"), "sha": "tr0"},
        "control-state:control/kill.yaml": {"content": layout("kill.yaml"), "sha": "k0"},
        "control-state:control/ledger/actions.md": {"content": layout("ledger/actions.md"), "sha": "a0"},
    }


def routes():
    r = "repos/%s" % SLUG
    return [{"method": "GET", "path": r + "/issues", "pages": [[]]},
            {"method": "POST", "path": r + "/issues", "responses": [{"status": 201, "body": {"number": 700 + i}}
                                                                   for i in range(20)]}]


def heartbeat_run(now, files):
    """One heartbeat run as the 15-minute schedule starts it: check, then apply. Returns
    (plan, apply result or error text, page posts, files after, seconds)."""
    fakes = load_fakes()
    env = {"MKT_TZ": "UTC", "MKT_OWNER_LOGIN": "owner-login", "MKT_BOT_LOGIN": "drill-bot",
           "MKT_GUARDRAILS_MODE": "dry-run", "HEARTBEAT_SCHEDULE": hb.FIFTEEN_MINUTE_CRON, "GITHUB_REPOSITORY": SLUG}
    with fakes.FakeGh(routes(), files) as fg, fg.patched(GITHUB_REPOSITORY=SLUG):
        started = time.monotonic()
        cfg = hb.Config(now=now, env=env, slug=SLUG)
        cfg.replay = replay
        plan = hb.check(cfg)
        seconds = round(time.monotonic() - started, 3)
        try:
            applied = hb.apply_plan(json.loads(json.dumps(plan)), slug=SLUG)
        except (sc.StateError, ValueError) as e:
            applied = "apply failed: %s" % e
        posts = [c for c in fg.calls() if c["method"] == "POST" and c["path"].endswith("/issues")]
        after = fg.state()["files"]
    return plan, applied, posts, after, seconds


def guardrail_state(files):
    state = json.loads(files["control-state:control/state.json"]["content"])
    return (state.get("guardrail_state") or {}).get("dry-run") or {}


LOWER_VARS = {"MKT_GUARDRAILS_LOWER": "true", "LANE_VARS": json.dumps({"MKT_LANE_DRYRUN_NOOP_ENABLED": "true"})}


def lower_plan(plan, name):
    """check's planner step (lower.py plan) on a heartbeat plan: (exit, {"lanes", "pauses"})."""
    path = os.path.join(out, "plan-%s.json" % name)
    with open(path, "w") as f:
        json.dump(plan, f)
    output = os.path.join(out, "output-%s" % name)
    open(output, "w").close()
    env = dict(os.environ, GITHUB_OUTPUT=output, **LOWER_VARS)
    p = subprocess.run([sys.executable, os.path.join(repo, "scripts", "control", "lower.py"), "plan", "--plan", path],
                       cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    got = {}
    with open(output) as f:
        for ln in f.read().splitlines():
            if "=" in ln:
                k, v = ln.split("=", 1)
                got[k] = json.loads(v)
    return p.returncode, got


def blocking(files):
    """control-state with everything that stops a ship: a kill row of scope all, a freeze of the
    lane and the 72-hour pause. None of them stops a lower."""
    files = json.loads(json.dumps(files))
    files["control-state:control/kill.yaml"]["content"] = (
        "rows:\n  - scope: all\n    target: \"\"\n    agents: \"\"\n    reason: forced trip drill\n"
        "    by: owner\n    at: 2026-10-12T08:00:00Z\n")
    state = json.loads(files["control-state:control/state.json"]["content"])
    state["pause_72h"] = True
    state["freezes"] = [{"scope": "lane", "target": "dryrun-noop", "control": "budget_controller",
                         "reason": "forced trip drill", "by": "owner", "at": "2026-10-12T08:00:00Z"}]
    files["control-state:control/state.json"]["content"] = json.dumps(state)
    return files


def lower_job(lanes, pauses, files, started):
    """The lower job, one run per matrix lane (lower.py job, the App token), against the fake
    control-state. Returns (records, exits, ledger lines added, commits, page posts, seconds)."""
    fakes = load_fakes()
    before = files["control-state:control/ledger/actions.md"]["content"]
    t0 = time.monotonic()
    records, exits = [], []
    with fakes.FakeGh(routes(), files) as fg:
        for lane in lanes:
            env = fg.env(GITHUB_REPOSITORY=SLUG, MKT_OWNER_LOGIN="owner-login", LOWER_LANE=lane["id"],
                         LOWER_PAUSES=json.dumps(pauses), **LOWER_VARS)
            env.pop("LOWER_LANE_KEY", None)   # dryrun:noop holds no key
            p = subprocess.run([sys.executable, os.path.join(repo, "scripts", "control", "lower.py"), "job",
                                "--workflow", "heartbeat", "--now", ge.iso(started)],
                               cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True)
            exits.append(p.returncode)
            try:
                records.extend(json.loads(p.stdout.strip().splitlines()[-1])["records"])
            except (ValueError, IndexError, KeyError):
                pass
        state = fg.state()
        posts = [c for c in fg.calls() if c["method"] == "POST" and c["path"].endswith("/issues")]
    after = state["files"]["control-state:control/ledger/actions.md"]["content"]
    added = [ln for ln in after.splitlines() if ln not in before.splitlines()]
    return records, exits, added, state.get("commits") or [], posts, round(time.monotonic() - t0, 3)


def step_green(clock):
    t = ge.parse_time(clock) - datetime.timedelta(minutes=10)
    p = subprocess.run([sys.executable, os.path.join(repo, "scripts", "control", "guardrails_eval.py"), "evaluate",
                        "--replay", replay, "--clock", ge.iso(t), "--no-lower", "--out", os.path.join(out, "green.json")],
                       cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    if p.returncode != 0:
        return say(False, "1 green:", "guardrails_eval.py exit %d" % p.returncode)
    with open(os.path.join(out, "green.json")) as f:
        res = json.load(f)
    n = res["counts"].get("evaluated", 0)
    ok = n >= 10 and not res["trips"] and not res["errors"]
    return say(ok, "1 green:", "guardrails_eval.py on the replayed ledger at %s: %d rows evaluated, %d trips, "
                               "%d errors" % (ge.iso(t), n, len(res["trips"]), len(res["errors"])))


def force(clock):
    with open(os.path.join(replay, "readings.md"), "a", encoding="utf-8") as f:
        f.write("| %s | %s | test | %s | 5.00 | 0 | 0 | 0 | 0 |\n" % (clock, LANE, CAMPAIGN))


def step_trip(clock, delay):
    if not os.path.isfile(os.path.join(repo, "scripts", "control", "lower.py")):
        return say(False, "2 trip:", "scripts/control/lower.py is absent: nothing can pause the campaign")
    crossing = ge.parse_time(clock)
    now = quarter_after(crossing) + datetime.timedelta(seconds=delay)
    force(clock)
    plan, applied, posts, files, seconds = heartbeat_run(now, seed_files())
    g = plan.get("guardrails") or {}
    trips = g.get("trips") or []
    title = "page: guardrail %s %s (dry run) %s" % (ROW, LANE, now.date().isoformat())
    lowers = [rec for t in trips for rec in (t.get("lower") or [])]
    rec = lowers[0] if lowers else {}
    output = rec.get("output") or {}
    checks = [
        ("one trip, g03 on dryrun:noop", [t["key"] for t in trips] == [KEY]),
        ("one page with the guardrail title", [p["body"]["title"] for p in posts] == [title]),
        ("lower.py paused dryrun-test-1 on dryrun:noop with --dry-run, exit 0",
         len(lowers) == 1 and rec.get("lane") == LANE and rec.get("target") == CAMPAIGN and rec.get("dry_run") is True
         and rec.get("exit") == 0 and output.get("op") == "pause" and output.get("performed") is False),
        ("no error in the plan", plan.get("errors") == []),
        ("apply wrote guardrail_state", isinstance(applied, dict) and KEY in guardrail_state(files)),
    ]
    # The G4b lower job, as heartbeat.yml runs it after check: the planner step, then one job per lane.
    pexit, planned = lower_plan(plan, "trip")
    lanes, pauses = planned.get("lanes") or [], planned.get("pauses") or []
    started = now + datetime.timedelta(seconds=seconds)
    jrecs, jexits, added, commits, jposts, jseconds = lower_job(lanes, pauses, blocking(files), started)
    jrec = jrecs[0] if jrecs else {}
    checks += [
        ("the planner planned one lane, dryrun:noop in lane-dryrun-noop, with the one pause",
         pexit == 0 and [(x.get("id"), x.get("environment"), x.get("key")) for x in lanes]
         == [(LANE, "lane-dryrun-noop", "MKT_LANE_DRYRUN_NOOP_KEY")]
         and [(x.get("lane"), x.get("target"), x.get("mode")) for x in pauses] == [(LANE, CAMPAIGN, "dry-run")]),
        ("the lower job recorded the pause despite a kill row, a lane freeze and pause_72h",
         jexits == [0] and len(jrecs) == 1 and jrec.get("op") == "pause" and jrec.get("target") == CAMPAIGN
         and jrec.get("performed") is False and not jposts),
        ("the lower job wrote one control/ledger/actions.md line",
         len(added) == 1 and "| %s | budget_controller | - | - |" % LANE in added[0]
         and "recorded (%s): would pause %s" % (LANE, CAMPAIGN) in added[0]
         and [c["message"] for c in commits] == ["heartbeat: ledger actions, one line"]),
    ]
    bad = [name for name, ok in checks if not ok]
    trip = trips[0] if trips else {}
    memo({"files": files, "now": ge.iso(now), "crossing": clock, "latency": trip.get("latency_seconds"),
          "within_sla": trip.get("within_sla"), "lower": rec, "seconds": seconds, "title": title,
          "page": posts[0]["body"]["title"] if posts else None, "job_latency": jrec.get("latency_seconds"),
          "job_within_sla": jrec.get("within_sla"), "job_seconds": jseconds, "job_action": jrec.get("action_id")})
    if bad:
        return say(False, "2 trip:", "at the %s run: %s; errors: %s" % (ge.iso(now), ", ".join(bad),
                                                                         "; ".join(plan.get("errors") or []) or "none"))
    return say(True, "2 trip:", "the %s run fired g03 once on dryrun:noop (%s USD against %s), opened \"%s\", "
                                "lower.py paused %s with --dry-run (exit 0, would %s); the lower job "
                                "(lane-dryrun-noop) recorded the pause as %s in control/ledger/actions.md, with a "
                                "kill row, a lane freeze and pause_72h in control-state"
               % (ge.iso(now), trip.get("value"), trip.get("threshold"), title, CAMPAIGN, output.get("would", "?"),
                  jrec.get("action_id", "?")))


def step_once():
    m = memo()
    if not m.get("files"):
        return say(False, "3 once:", "step 2 left no control-state")
    now = ge.parse_time(m["now"]) + datetime.timedelta(minutes=15)
    plan, applied, posts, files, _s = heartbeat_run(now, m["files"])
    g = plan.get("guardrails") or {}
    pexit, planned = lower_plan(plan, "once")
    lanes = planned.get("lanes")
    ok = (not g.get("trips") and not posts and isinstance(applied, dict) and KEY in guardrail_state(files)
          and plan.get("errors") == [] and pexit == 0 and lanes == [])
    memo({"files": files, "now2": ge.iso(now)})
    return say(ok, "3 once:", "the %s run: %d trips, %d pages, %d lower.py calls, %s lower-job lanes; g03 still "
                              "fired in guardrail_state"
               % (ge.iso(now), len(g.get("trips") or []), len(posts),
                  sum(len(t.get("lower") or []) for t in g.get("trips") or []),
                  "?" if lanes is None else len(lanes)))


def step_rearm():
    m = memo()
    if not m.get("files"):
        return say(False, "4 re-arm:", "step 3 left no control-state")
    day = ge.parse_time(m["now"]).date() + datetime.timedelta(days=1)
    now = datetime.datetime(day.year, day.month, day.day, 0, 15, tzinfo=UTC)
    plan, applied, posts, files, _s = heartbeat_run(now, m["files"])
    g = plan.get("guardrails") or {}
    ok = (g.get("rearmed") == [KEY] and not g.get("trips") and not posts and isinstance(applied, dict)
          and not guardrail_state(files) and plan.get("errors") == [])
    return say(ok, "4 re-arm:", "the %s run: re-armed %s, %d trips, %d pages, guardrail_state.dry-run %s"
               % (ge.iso(now), ",".join(g.get("rearmed") or []) or "nothing", len(g.get("trips") or []), len(posts),
                  "empty" if not guardrail_state(files) else "still holds a key"))


def step_latency():
    m = memo()
    lat = m.get("latency")
    if lat is None:
        return say(False, "5 latency:", "no measured latency (step 2 did not trip)")
    job = m.get("job_latency")
    ok = m.get("within_sla") is True and lat <= 900 and job is not None and m.get("job_within_sla") is True \
        and job <= 900
    return say(ok, "5 latency:", "%s s from the crossing at %s to the end of the lower.py call (SLA 900 s); "
                                 "the run started at %s, check and lower.py took %s s; %s s to the end of the "
                                 "lower job's pause (planner and job %s s, its runner start on GitHub not included)"
               % (lat, m["crossing"], m["now"], m.get("seconds"), "?" if job is None else job, m.get("job_seconds")))


def line(date):
    m = memo()
    print("| %s | Forced trip | pass | tests/integration/forced_trip_drill.sh: dry run on the replayed ledger; g03 "
          "daily spend on dryrun:noop crossed at %s, fired once at the %s run, page opened, lower.py paused "
          "dryrun-test-1 (--dry-run, exit 0), the lower job (lane-dryrun-noop) recorded the pause in "
          "control/ledger/actions.md past a kill row, a lane freeze and pause_72h (lower job %s s), re-armed the "
          "next day; latency %s s, SLA 900 s |"
          % (date, m["crossing"], m["now"], m.get("job_latency"), m["latency"]))


if __name__ == "__main__":
    what = sys.argv[1]
    if what == "green":
        sys.exit(step_green(sys.argv[2]))
    if what == "trip":
        sys.exit(step_trip(sys.argv[2], int(sys.argv[3])))
    if what == "once":
        sys.exit(step_once())
    if what == "rearm":
        sys.exit(step_rearm())
    if what == "latency":
        sys.exit(step_latency())
    if what == "line":
        line(sys.argv[2])
        sys.exit(0)
    sys.exit(2)
PY

# The clock must be a UTC time inside the replay window.
if ! python3 - "$CLOCK" <<'PY'
import datetime, sys
s = sys.argv[1]
try:
    t = datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
except ValueError:
    sys.exit(1)
# The trip run and the run after it must fall on the same UTC day: the daily spend starts again
# at midnight, which would re-arm the trigger between steps 2 and 3. A reading at 00:00:00 ends
# the day before, so it counts for that day.
inside = datetime.datetime(2026, 10, 5) <= t < datetime.datetime(2026, 10, 19)
second = t.hour * 3600 + t.minute * 60 + t.second
sys.exit(0 if inside and 0 < second < (23 * 60 + 30) * 60 else 1)
PY
then
  echo "forced_trip_drill.sh: --clock must be YYYY-MM-DDTHH:MM:SSZ inside the replay window (2026-10-05 to 2026-10-18), after 00:00:00 and before 23:30:00 UTC" >&2
  exit 2
fi

FAILED=0
STEPS=5
run_step() {
  if ! env DRILL_REPO="$REPO" DRILL_SRC="$SRC" DRILL_OUT="$OUT" python3 "$TMP/drill.py" "$@"; then
    FAILED=$((FAILED + 1))
  fi
}
run_step green "$CLOCK"
run_step trip "$CLOCK" "$DELAY"
run_step once
run_step rearm
run_step latency

TODAY="$(date -u +%Y-%m-%d)"
if [ "$FAILED" = "0" ]; then
  echo "Forced trip drill: PASS ($STEPS of $STEPS steps)."
  echo "Line for ledger/drills.md:"
  env DRILL_REPO="$REPO" DRILL_SRC="$SRC" DRILL_OUT="$OUT" python3 "$TMP/drill.py" line "$TODAY"
  exit 0
fi
echo "Forced trip drill: FAIL ($((STEPS - FAILED)) of $STEPS steps passed)."
exit 1
