"""Every workflow and the control-model composite action, checked together against
docs/CONTRACTS.md sections 11 and 16.

- the control workflow files, their job ids and model jobs are the 16.1 table;
- no run block holds a `${{ }}` expression, so no event field, input or label reaches a shell
  as code (they reach scripts through env, as data);
- every job declares permissions and timeout-minutes; model jobs hold contents and
  pull-requests read only, check out main without stored credentials, and are the only jobs
  with the API key; the App secrets appear only in create-github-app-token steps of no-model jobs;
- a secret is referenced only in a job that declares the Actions environment `control` (in a
  lane workflow, `lane-<slug>`), and every job that declares it reads a secret; the gate-t1
  review is a model job with its own runner and exactly two run steps;
- the control-plane switch MKT_CONTROL_ENABLED: while it is off every job of the scheduled
  workflows is skipped (no runner, nothing billed), the other control workflows start nothing
  that holds a secret, kill and merge-audit are never gated (merge-audit holds no secret and
  starts on every merge from Day 0); model limits come from scripts/control/limits.py through
  job outputs;
- every secret and variable a workflow reads is in the 16.2 table, with the table's default,
  and runbooks/phase1.md names each one; the MKT_ names in COMPAT.md and the runbooks are 16.2
  names or internal names a script reads;
- actions are pinned to a major version; every script a run block calls exists, and its
  subcommands and flags are in the script;
- every downloaded artifact is uploaded by a job the downloader needs, artifact names are unique
  per workflow, and each model job's verdict file is the one its no-model job validates;
- lib/injection.py is the only place the instruction patterns live.
"""

import glob
import os
import re
import shlex
import sys
import unittest

from tests.checks.test_checks_workflows import load, walk
from tests.integration.actions_runner import condition

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKFLOWS = os.path.join(ROOT, ".github", "workflows")
ACTION = os.path.join(ROOT, ".github", "actions", "control-model", "action.yml")
PROMPTS = os.path.join(ROOT, ".github", "control", "prompts")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import limits, verdict  # noqa: E402
from lib import injection  # noqa: E402

MODEL_ACTION = "./.github/actions/control-model"
APP_TOKEN_ACTION = "actions/create-github-app-token@v3"
ENVIRONMENT = "control"
# Workflows outside the control plane of 16.1: the no-model required checks (the week-1 three and
# the Phase 3 agents-drift, section 19) and the unit-test workflow.
WEEK1 = {"intake-check.yml", "protected-paths.yml", "enable-list.yml", "tests.yml", "agents-drift.yml",
         "mandate-check.yml"}
# Lane workflows (Phase 4, the lane core section of CONTRACTS.md): ship-<slug>.yml and undo-<slug>.yml,
# rendered by scripts/new_lane.sh. They are not 16.1 control workflows; tests/lanes checks them
# against the lane rules. Here they meet the general rules with their own Actions environment,
# lane-<slug>, and the lane's names MKT_LANE_<SLUG>_ENABLED, _T1 and _KEY.
LANE_WORKFLOW = re.compile(r"^(ship|undo)-([a-z0-9]+(?:-[a-z0-9]+)*)\.yml$")
# The heartbeat's lower job declares the planned lane's environment (CONTRACTS.md 24.5).
LOWER_ENVIRONMENT = "${{ matrix.lane.environment }}"
LANE_NAME = re.compile(r"^MKT_LANE_[A-Z0-9_]+_(ENABLED|T1|KEY)$")
# Data-pull workflows (CONTRACTS.md section 21): data-pull-<vendor>.yml, no model, not 16.1 control workflows.
# tests/data_pull checks them against section 21 (two jobs, the vendor's environment data-<x> with id-token: write
# and no secret in fetch, the App token only in commit, SHA pins); here they meet the general rules, read their
# names from the 21.1 table, and may use the SHA-pinned App token action.
DATA_PULL_WORKFLOW = re.compile(r"^data-pull-([a-z0-9]+)\.yml$")
APP_TOKEN_PINNED = "actions/create-github-app-token@bcd2ba49218906704ab6c1aa796996da409d3eb1"
MODEL_PERMISSIONS = {"contents": "read", "pull-requests": "read"}
# MKT_ names that are not repository variables: hook test overrides, test knobs and
# per-step settings. Each must still be read by some script (checked below).
INTERNAL_NAMES = {"MKT_HOOK_TEST", "MKT_KILL_FILE", "MKT_STATE_DIR", "MKT_AUDIT_DIR", "MKT_NOW", "MKT_REPO_SLUG",
                  "MKT_GH_BACKOFF_SECONDS", "MKT_COMMENT_AUTHOR", "MKT_CONTROL_TIMEOUT_SECONDS"}
# Retired names the docs may still mention (to delete an old copy), never a workflow or 16.2:
# create-github-app-token@v3 takes the App's Client ID instead of the App ID.
RETIRED_NAMES = {"MKT_CONTROL_APP_ID"}
# Names a cloud environment sets for a session and no workflow reads: the mode of a talk session
# (docs/CONTRACTS.md sections 1 and 27.4). Never a repository variable, so never a row of 16.2.
SESSION_NAMES = {"MKT_MODE"}
SHELL_OPERATORS = {";", "&&", "||", "|", ">", ">>", "<", "then", "else", "fi", "do", "done"}


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def contract_section(number):
    text = read(os.path.join(ROOT, "docs", "CONTRACTS.md"))
    m = re.search(r"^### %s .*?(?=^### |^## )" % re.escape(number), text, re.M | re.S)
    if not m:
        raise AssertionError("CONTRACTS.md has no section %s" % number)
    return m.group(0)


def table_rows(section):
    rows = []
    for line in section.splitlines():
        s = line.strip()
        if s.startswith("| `"):
            rows.append([c.strip() for c in s.strip("|").split("|")])
    return rows


def contract_workflows():
    """{file: {"jobs": [...], "model": [...], "trigger": text}} from the 16.1 table."""
    out = {}
    for cells in table_rows(contract_section("16.1")):
        name = cells[0].strip("`")
        # Job ids start the cell or follow an arrow or a semicolon; other code spans are labels.
        found = re.findall(r"(?:^|→|;)\s*(\*\*)?`([a-z][a-z0-9-]*)`", cells[2])
        jobs = [j for _b, j in found]
        model = [j for b, j in found if b]
        out[name] = {"jobs": jobs, "model": model, "trigger": cells[1]}
    return out


def contract_names(section="16.2"):
    """{name: (kind, default or None)} from the 16.2 table (or another names table, such as 21.1)."""
    out = {}
    for cells in table_rows(contract_section(section)):
        names = re.findall(r"`([A-Z][A-Z0-9_]*)`", cells[0])
        kind = cells[1]
        m = re.search(r"default `([^`]+)`", kind) or re.search(r"`([^`]+)` \(default\)", kind)
        for n in names:
            out[n] = ("secret" if kind.startswith("secret") else "automatic" if kind == "automatic" else "variable",
                      m.group(1) if m else None)
    return out


def workflow_files():
    return sorted(os.path.basename(p) for p in glob.glob(os.path.join(WORKFLOWS, "*.yml")))


def load_workflow(name):
    return load(read(os.path.join(WORKFLOWS, name)))


def control_workflows():
    return [n for n in workflow_files() if n not in WEEK1 and not LANE_WORKFLOW.match(n)
            and not DATA_PULL_WORKFLOW.match(n)]


def environment_of(name):
    """The Actions environment a workflow's secret jobs declare: lane-<slug> for a lane workflow."""
    m = LANE_WORKFLOW.match(name)
    return ("lane-" + m.group(2)) if m else ENVIRONMENT


def steps(job):
    return job.get("steps") or []


# The gate-t1 review (CONTRACTS.md 23.6) runs a doer agent file through its own runner under
# ROLE=doer instead of the composite action; these are its only run steps.
GATE_MODEL_RUNS = ["bash scripts/fetch_control_memory.sh",
                   "python3 scripts/control/gate_t1.py model --check-dir .mkt/gate-t1/check --out-dir .mkt/gate-t1/out"]


def is_model_job(job):
    return any(st.get("uses") == MODEL_ACTION or "scripts/control/gate_t1.py model" in str(st.get("run", ""))
               for st in steps(job))


def uses_model_action(job):
    return any(st.get("uses") == MODEL_ACTION for st in steps(job))


def trigger_events(trigger):
    """The events a 16.1 trigger cell names, in the workflow's order."""
    return [e for e in ("pull_request_target", "schedule", "workflow_run", "workflow_dispatch")
            if "`%s" % e in trigger]


def trigger_branches(trigger):
    """The pull_request_target base branches of a 16.1 trigger cell: the code spans after
    "`pull_request_target` on", or main when the cell names none."""
    m = re.search(r"`pull_request_target` on ((?:`[^`]+`(?: and |, )?)+)", trigger)
    return re.findall(r"`([^`]+)`", m.group(1)) if m else ["main"]


def run_blocks():
    """(where, run text) for every run block in every workflow and in the composite action."""
    out = []
    for name in workflow_files():
        wf = load_workflow(name)
        for job_id, job in wf["jobs"].items():
            for i, st in enumerate(steps(job)):
                if "run" in st:
                    out.append(("%s/%s/%s" % (name, job_id, st.get("name") or i), st["run"]))
    action = load(read(ACTION))
    for i, st in enumerate(action["runs"]["steps"]):
        if "run" in st:
            out.append(("action.yml/%s" % (st.get("name") or i), st["run"]))
    return out


def needs(job):
    n = job.get("needs") or []
    return [n] if isinstance(n, str) else list(n)


def ancestors(wf, job_id):
    seen = []
    todo = needs(wf["jobs"][job_id])
    while todo:
        j = todo.pop()
        if j not in seen:
            seen.append(j)
            todo += needs(wf["jobs"][j])
    return seen


def started_jobs(wf, variables, event_name="schedule", event=None):
    """The jobs GitHub would start a runner for, decided before any step runs: each job's `if`
    (GitHub's case-blind ==, success() added without a status function) against the repository
    variables and the event payload, after the jobs it needs. A started job counts as a success
    for the jobs after it."""
    ctx = {"github": {"event_name": event_name, "ref": "refs/heads/main", "event": event or {}}, "inputs": {},
           "vars": dict({"MKT_CONTROL_ENABLED": "", "MKT_OWNER_LOGIN": ""}, **variables),
           "secrets": {}, "steps": {}}
    results, pending = {}, list(wf["jobs"])
    while pending:
        job_id = [j for j in pending if all(n in results for n in needs(wf["jobs"][j]))][0]
        pending.remove(job_id)
        job = wf["jobs"][job_id]
        got = [results[n] for n in needs(job)]

        def status(kind, got=got):
            return all(r == "success" for r in got) if kind == "success" else "failure" in got

        jctx = dict(ctx, needs={n: {"result": results[n], "outputs": {}} for n in needs(job)})
        go = status("success") if job.get("if") is None else condition(job["if"], jctx, status)
        results[job_id] = "success" if go else "skipped"
    return sorted(j for j, r in results.items() if r != "skipped")


def uploads(job):
    out = []
    for st in steps(job):
        uses = st.get("uses") or ""
        if uses.startswith("actions/upload-artifact@"):
            out.append(st["with"]["name"])
        elif uses == MODEL_ACTION:
            out.append("control-" + st["with"]["name"])
    return out


def downloads(job):
    return [(st["with"]["name"], st["with"].get("path", "")) for st in steps(job)
            if (st.get("uses") or "").startswith("actions/download-artifact@")]


def script_calls(text):
    """[(script path, [arguments up to the next shell operator])] in a run block."""
    calls = []
    joined = re.sub(r"\\\n\s*", " ", text)
    for line in joined.splitlines():
        try:
            words = shlex.split(line, comments=True)
        except ValueError:
            continue
        for i, w in enumerate(words):
            if re.match(r"^(\./)?scripts/[A-Za-z0-9_/.-]+\.(py|sh)$", w):
                args = []
                for a in words[i + 1:]:
                    if a in SHELL_OPERATORS:
                        break
                    args.append(a)
                calls.append((w[2:] if w.startswith("./") else w, args))
    return calls


class ContractTableTest(unittest.TestCase):
    def test_control_workflows_are_the_16_1_table(self):
        self.assertEqual(sorted(contract_workflows()), control_workflows())

    def test_job_ids_and_model_jobs_match_the_table(self):
        for name, row in contract_workflows().items():
            with self.subTest(workflow=name):
                wf = load_workflow(name)
                self.assertEqual(sorted(wf["jobs"]), sorted(set(row["jobs"])))
                self.assertEqual(sorted(j for j, job in wf["jobs"].items() if is_model_job(job)), sorted(row["model"]))
                for job_id, job in wf["jobs"].items():
                    self.assertEqual(job.get("name", job_id), job_id, "the job name is the job id")

    def test_schedules_match_the_table(self):
        for name, row in contract_workflows().items():
            crons = re.findall(r"`schedule: ([^`]+)`", row["trigger"])
            wf = load_workflow(name)
            got = [c["cron"] for c in (wf["on"].get("schedule") or [])]
            with self.subTest(workflow=name):
                self.assertEqual(got, crons)
                if "workflow_dispatch" in row["trigger"]:
                    self.assertIn("workflow_dispatch", wf["on"])
                if "pull_request_target" in row["trigger"]:
                    # control-check: main and live/** (T1 pull requests); gate-t1: live/** with
                    # workflow_run and workflow_dispatch (CONTRACTS.md 16.1, 23.4).
                    self.assertEqual(sorted(wf["on"]), sorted(trigger_events(row["trigger"])))
                    self.assertEqual(wf["on"]["pull_request_target"]["branches"], trigger_branches(row["trigger"]))


class RunBlockTest(unittest.TestCase):
    def test_no_expression_inside_a_run_block(self):
        blocks = run_blocks()
        self.assertGreater(len(blocks), 30)
        for where, text in blocks:
            with self.subTest(step=where):
                self.assertNotIn("${{", text, "pass values through env, never inside run")
                self.assertNotRegex(text, r"github\.event\.|github\.head_ref|inputs\.")

    def test_untrusted_event_fields_reach_steps_only_through_env(self):
        untrusted = ("github.event.pull_request.title", "github.event.pull_request.body",
                     "github.event.pull_request.head.ref", "github.head_ref", "github.event.label.name",
                     "github.event.pull_request.labels", "github.event.comment.body", "github.event.review.body",
                     "github.event.pull_request.head.label", "inputs.reason", "inputs.target", "inputs.agents")
        for name in workflow_files():
            wf = load_workflow(name)
            for path, node in walk(wf):
                if not isinstance(node, str) or "${{" not in node:
                    continue
                for field in untrusted:
                    if field in node:
                        where = [str(p) for p in path]
                        # A label name compared in a concurrency group gives a fixed word, never the
                        # label text (control-premortem keys its group on the plan label).
                        compared = (field == "github.event.label.name" and where[-2:] == ["concurrency", "group"]
                                    and "github.event.label.name == 'plan' && 'plan' ||" in node)
                        with self.subTest(workflow=name, path="/".join(where)):
                            self.assertTrue("env" in where or where[-1] == "if" or compared,
                                            "%s may appear only in env or a job/step condition" % field)

    def test_every_run_block_passes_bash_n(self):
        import subprocess
        for where, text in run_blocks():
            with self.subTest(step=where):
                p = subprocess.run(["bash", "-n"], input=text, universal_newlines=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.assertEqual(p.returncode, 0, p.stderr)


class PermissionsTest(unittest.TestCase):
    def test_every_job_has_permissions_and_a_timeout(self):
        for name in workflow_files():
            wf = load_workflow(name)
            top = wf.get("permissions")
            self.assertIsInstance(top, dict, "%s: workflow permissions must be a map, never read-all/write-all" % name)
            for scope, level in top.items():
                self.assertEqual(level, "read", "%s: workflow-level %s must be read" % (name, scope))
            for job_id, job in wf["jobs"].items():
                with self.subTest(workflow=name, job=job_id):
                    self.assertTrue(str(job.get("timeout-minutes", "")).isdigit(), "timeout-minutes")
                    self.assertLessEqual(int(job["timeout-minutes"]), 60)
                    perms = job.get("permissions")
                    if name in WEEK1:
                        perms = perms if perms is not None else top
                    self.assertIsInstance(perms, dict, "the job declares its own permissions")
                    for scope, level in perms.items():
                        if scope == "id-token" and DATA_PULL_WORKFLOW.match(name) and job_id == "fetch":
                            # The Google token by OIDC (CONTRACTS.md section 21): only the fetch job, which holds
                            # no secret and no App token (tests/data_pull).
                            self.assertEqual(level, "write")
                            continue
                        self.assertIn(scope, ("contents", "pull-requests", "statuses", "issues", "checks"))
                        self.assertIn(level, ("read", "write"))
                        if level == "write":
                            self.assertNotEqual(scope, "contents", "GITHUB_TOKEN never writes contents; "
                                                                   "control-state goes through the App token")

    def test_model_jobs_are_read_only_and_hold_the_key(self):
        model_jobs = 0
        for name in control_workflows():
            wf = load_workflow(name)
            for job_id, job in wf["jobs"].items():
                text = repr(job)
                if not is_model_job(job):
                    with self.subTest(workflow=name, job=job_id):
                        self.assertNotIn("ANTHROPIC_API_KEY", text)
                    continue
                model_jobs += 1
                with self.subTest(workflow=name, job=job_id):
                    self.assertEqual(job["permissions"], MODEL_PERMISSIONS)
                    self.assertEqual(job["env"]["ANTHROPIC_API_KEY"], "${{ secrets.ANTHROPIC_API_KEY }}")
                    self.assertEqual(job["env"]["GH_TOKEN"], "${{ github.token }}")
                    self.assertNotIn("MKT_CONTROL_APP", text)
                    self.assertNotIn(APP_TOKEN_ACTION, text)
                    checkouts = [st for st in steps(job) if (st.get("uses") or "").startswith("actions/checkout@")]
                    self.assertEqual(len(checkouts), 1)
                    self.assertEqual(checkouts[0]["with"]["ref"], "main")
                    self.assertEqual(checkouts[0]["with"]["persist-credentials"], "false")
                    runs = [st["run"] for st in steps(job) if "run" in st]
                    if uses_model_action(job):
                        self.assertEqual(runs, [], "a model job runs scripts only through the composite action")
                    else:
                        self.assertEqual(runs, GATE_MODEL_RUNS, "the gate-t1 review runs its own runner only")
        self.assertEqual(model_jobs, 6)      # the sixth is control-check's report job (CONTRACTS.md 27.3)

    def test_app_secrets_only_in_app_token_steps_of_no_model_jobs(self):
        for name in workflow_files():
            wf = load_workflow(name)
            for job_id, job in wf["jobs"].items():
                token_steps = set()
                for st in steps(job):
                    if st.get("uses") in (APP_TOKEN_ACTION, APP_TOKEN_PINNED):
                        self.assertFalse(is_model_job(job))
                        # create-github-app-token@v3 deprecates app-id; client-id is the documented input. The pinned
                        # form (data-pull workflows) also narrows the token to contents: write.
                        want = {"client-id": "${{ secrets.MKT_CONTROL_APP_CLIENT_ID }}",
                                "private-key": "${{ secrets.MKT_CONTROL_APP_PRIVATE_KEY }}"}
                        if st.get("uses") == APP_TOKEN_PINNED:
                            self.assertTrue(DATA_PULL_WORKFLOW.match(name), name)
                            want["permission-contents"] = "write"
                        if (name, job_id) == ("control-check.yml", "app-copy"):
                            # The App's copy of control/check needs to post a status and nothing more.
                            want["permission-statuses"] = "write"
                        self.assertEqual(st["with"], want)
                        self.assertTrue(st.get("id"), "the token step has an id")
                        token_steps.add(st["id"])
                    else:
                        with self.subTest(workflow=name, job=job_id, step=st.get("name")):
                            self.assertNotIn("MKT_CONTROL_APP", repr(st))
                self.assertNotIn("MKT_CONTROL_APP", repr(job.get("env") or {}))
                for st in steps(job):
                    for _p, node in walk(st):
                        if isinstance(node, str):
                            for sid in re.findall(r"steps\.([A-Za-z0-9_-]+)\.outputs\.token", node):
                                self.assertIn(sid, token_steps, "%s/%s uses a token from another step" % (name, job_id))
                    env = st.get("env") or {}
                    if any("outputs.token" in str(v) for v in env.values()):
                        self.assertEqual([k for k, v in env.items() if "outputs.token" in str(v)], ["GH_TOKEN"])

    def test_secrets_only_in_jobs_of_the_control_environment(self):
        """The three secrets live in the Actions environment `control` (deployment branch main):
        a job sees them only when it declares that environment, and a job that needs no secret
        neither references one nor declares the environment."""
        envs = 0
        for name in workflow_files():
            wf = load_workflow(name)
            self.assertNotIn("environment", wf, "%s: environment is per job" % name)
            if DATA_PULL_WORKFLOW.match(name):
                # Section 21: fetch declares data-<x> and reads no secret (OIDC); commit declares control and reads
                # the App secrets. tests/data_pull/test_data_pull_workflow.py checks both exactly.
                continue
            for job_id, job in wf["jobs"].items():
                refs = re.findall(r"secrets\.([A-Za-z0-9_]+)", repr(job))
                dynamic = re.findall(r"secrets\[([^\]]*)\]", repr(job))
                env = job.get("environment")
                # The heartbeat's lower job (G4b, CONTRACTS.md 24.5): one matrix job per planned lane in
                # that lane's environment lane-<slug>, counted like a lane workflow's job (not in envs):
                # the App secrets' copies and the lane's key by the planned name.
                lower = (name, job_id) == ("heartbeat.yml", "lower")
                with self.subTest(workflow=name, job=job_id):
                    if lower:
                        self.assertEqual(env, LOWER_ENVIRONMENT)
                        self.assertEqual(sorted(set(refs)), ["MKT_CONTROL_APP_CLIENT_ID", "MKT_CONTROL_APP_PRIVATE_KEY"])
                        self.assertEqual(dynamic, ["matrix.lane.key"])
                    elif refs:
                        self.assertEqual(env, environment_of(name),
                                         "a job that reads a secret declares environment control (lane-<slug> "
                                         "in a lane workflow)")
                        envs += 0 if LANE_WORKFLOW.match(name) else 1
                    else:
                        self.assertIsNone(env, "a job without a secret does not take the environment")
                    if not lower:
                        self.assertEqual(dynamic, [], "a secret by a computed name only in the lower job")
                    for st in steps(job):
                        if st.get("uses") == APP_TOKEN_ACTION or is_model_job(job):
                            self.assertEqual(env, LOWER_ENVIRONMENT if lower else environment_of(name))
        # 11 control-plane jobs, plus gate-t1's check, review, post and merge (CONTRACTS.md 23.4: every
        # gate/t1 status is the App's) and control-check's t1-status (the App's control/check copy), plus
        # control-check's report (the API key) and report-note (the App token), CONTRACTS.md 27.3.
        self.assertEqual(envs, 18)

    def test_scheduled_workflows_skip_every_job_while_the_switch_is_off(self):
        """control-sweep, scorecard and heartbeat start no runner while MKT_CONTROL_ENABLED is not
        `true`: every root job (no needs) carries `vars.MKT_CONTROL_ENABLED == 'true'` in its
        `if`, every other job is skipped with the job it needs, and no job runs only while the
        switch is off (no notice job), so a switched-off run shows as skipped and bills nothing.
        A case variant such as `TRUE` passes GitHub's case-blind == and starts the root job,
        whose first run step decides exactly and needs MKT_OWNER_LOGIN."""
        scheduled = [n for n in control_workflows() if "schedule" in load_workflow(n)["on"]]
        self.assertEqual(scheduled, ["control-sweep.yml", "heartbeat.yml", "scorecard.yml"])
        offs = ({}, {"MKT_CONTROL_ENABLED": ""}, {"MKT_CONTROL_ENABLED": "false"}, {"MKT_CONTROL_ENABLED": "yes"},
                {"MKT_CONTROL_ENABLED": " true"}, {"MKT_CONTROL_ENABLED": "false", "MKT_OWNER_LOGIN": "owner"})
        for name in scheduled:
            wf = load_workflow(name)
            roots = [j for j, job in wf["jobs"].items() if not needs(job)]
            with self.subTest(workflow=name):
                self.assertNotIn("switch-off", wf["jobs"])
                self.assertNotIn("MKT_CONTROL_ENABLED != ", read(os.path.join(WORKFLOWS, name)))
                self.assertTrue(roots)
                for root in roots:
                    self.assertIn("vars.MKT_CONTROL_ENABLED == 'true'", wf["jobs"][root].get("if", ""), root)
                for job_id in wf["jobs"]:
                    if job_id not in roots:
                        self.assertTrue(set(roots) & set(ancestors(wf, job_id)), job_id)
                for event in ("schedule", "workflow_dispatch"):
                    for variables in offs:
                        self.assertEqual(started_jobs(wf, variables, event), [], (event, variables))
                    # On (and, as GitHub's == ignores case, TRUE): the root jobs start.
                    for value in ("true", "TRUE"):
                        started = started_jobs(wf, {"MKT_CONTROL_ENABLED": value}, event)
                        self.assertLessEqual(set(roots), set(started), (event, value))
                # TRUE is stopped by the root job's first run step, which decides exactly.
                self.assertEqual(len(roots), 1)
                job = wf["jobs"][roots[0]]
                if name == "heartbeat.yml":
                    # The 15-minute schedule is always declared; its own switch (CONTRACTS.md 24.1).
                    self.assertEqual(job["if"], "vars.MKT_CONTROL_ENABLED == 'true' && (github.event.schedule != "
                                                "'*/15 * * * *' || vars.MKT_GUARDRAILS_15MIN == 'true')")
                else:
                    self.assertEqual(job["if"], "vars.MKT_CONTROL_ENABLED == 'true'")
                first_run = [st for st in steps(job) if "run" in st][0]
                self.assertEqual(first_run, steps(job)[1])
                self.assertEqual(first_run["run"], "python3 scripts/control/switch.py require --owner")

    def test_event_workflows_hold_no_secret_while_the_switch_is_off(self):
        """control-premortem and trust do nothing while off; control-check runs only precheck
        (and post, which needs the model) and keeps review and ledger off; kill is never gated."""
        for name, first in (("control-premortem.yml", "prepare"), ("trust.yml", "apply")):
            job = load_workflow(name)["jobs"][first]
            with self.subTest(workflow=name):
                self.assertTrue(job["if"].startswith("vars.MKT_CONTROL_ENABLED == 'true' && "))
                runs = [st.get("run") for st in steps(job)]
                self.assertIn("python3 scripts/control/switch.py require", runs)
                self.assertEqual(runs.index("python3 scripts/control/switch.py require"),
                                 [i for i, st in enumerate(steps(job)) if "run" in st][0], "the first run step")
        cc = load_workflow("control-check.yml")["jobs"]
        self.assertIn("needs.precheck.outputs.enabled == 'true'", cc["review"]["if"])
        self.assertIn("needs.precheck.outputs.enabled == 'true'", cc["ledger"]["if"])
        self.assertEqual(cc["precheck"]["env"]["MKT_CONTROL_ENABLED"], "${{ vars.MKT_CONTROL_ENABLED }}")
        self.assertNotIn("MKT_CONTROL_ENABLED", read(os.path.join(WORKFLOWS, "kill.yml")).split("name: kill", 1)[1])
        # gate-t1: the check job starts only while the switch is on, its first run step decides
        # exactly, and every later job needs it.
        gate = load_workflow("gate-t1.yml")
        self.assertEqual(gate["jobs"]["check"]["if"], "vars.MKT_CONTROL_ENABLED == 'true'")
        first = [st for st in steps(gate["jobs"]["check"]) if "run" in st][0]
        self.assertEqual(first["run"], "python3 scripts/control/switch.py require")
        for job_id in ("review", "post", "merge"):
            self.assertIn("check", ancestors(gate, job_id))
        for variables in ({}, {"MKT_CONTROL_ENABLED": "false"}, {"MKT_CONTROL_ENABLED": "yes"}):
            self.assertEqual(started_jobs(gate, variables, "pull_request_target"), [], variables)

    def test_only_kill_and_merge_audit_ignore_the_switch(self):
        """Every control workflow waits for MKT_CONTROL_ENABLED except kill (the emergency path) and
        merge-audit (the tripwire for a machine-account pull request merged without your approval,
        CONTRACTS.md 16.1): it needs no secret, environment, App token or model, and starts on
        every merge into main from Day 0, whatever the switch says."""
        ungated = [n for n in control_workflows() if "MKT_CONTROL_ENABLED" not in
                   read(os.path.join(WORKFLOWS, n)).split("\nname: ", 1)[1]]
        self.assertEqual(ungated, ["kill.yml", "merge-audit.yml"])
        wf = load_workflow("merge-audit.yml")
        self.assertEqual(list(wf["jobs"]), ["audit"])
        job = wf["jobs"]["audit"]
        self.assertNotIn("environment", job)
        self.assertEqual(re.findall(r"secrets[.\[]", repr(wf)), [])
        self.assertFalse(is_model_job(job))
        self.assertNotIn(APP_TOKEN_ACTION, repr(job))
        # checks: read and statuses: read for rule 5 (the required checks of the merged head).
        self.assertEqual(job["permissions"], {"contents": "read", "pull-requests": "read", "issues": "write",
                                              "checks": "read", "statuses": "read"})
        self.assertEqual(job["timeout-minutes"], "5")
        runs = [st["run"] for st in steps(job) if "run" in st]
        self.assertEqual(runs, ['python3 scripts/control/merge_audit.py --pr "$PR_NUMBER"'])
        merged = {"action": "closed", "pull_request": {"number": 2, "merged": True}}
        closed = {"action": "closed", "pull_request": {"number": 2, "merged": False}}
        for variables in ({}, {"MKT_CONTROL_ENABLED": "true"}, {"MKT_CONTROL_ENABLED": "false"},
                          {"MKT_CONTROL_ENABLED": "yes", "MKT_OWNER_LOGIN": "owner"}):
            with self.subTest(variables=variables):
                self.assertEqual(started_jobs(wf, variables, "pull_request_target", merged), ["audit"])
                self.assertEqual(started_jobs(wf, variables, "pull_request_target", closed), [])

    def test_model_limits_come_from_the_limits_script(self):
        for name in control_workflows():
            wf = load_workflow(name)
            for job_id, job in wf["jobs"].items():
                if not uses_model_action(job):
                    continue   # the gate-t1 review's limits are constants of gate_t1.py (23.6)
                up = needs(job)[0]
                w = [st for st in steps(job) if st.get("uses") == MODEL_ACTION][0]["with"]
                with self.subTest(workflow=name, job=job_id):
                    for key, out in (("max-turns", "max_turns"), ("max-budget-usd", "max_budget_usd"),
                                     ("timeout-seconds", "timeout_seconds")):
                        self.assertEqual(w[key], "${{ needs.%s.outputs.%s }}" % (up, out))
                    lim = [st for st in steps(wf["jobs"][up]) if st.get("id") == "limits"]
                    self.assertEqual(len(lim), 1)
                    m = re.match(r"^python3 scripts/control/limits\.py ([a-z]+)$", lim[0]["run"])
                    self.assertIsNotNone(m)
                    self.assertIn(m.group(1), limits.JOBS)
                    self.assertNotIn("${{ vars.", repr(w))
        # The variables are read only by a limits step.
        for name in workflow_files():
            wf = load_workflow(name)
            for job_id, job in wf["jobs"].items():
                for st in steps(job):
                    for k, v in (st.get("env") or {}).items():
                        if re.search(r"_(MAX_TURNS|MAX_BUDGET_USD|TIMEOUT_MINUTES)\b", str(v)):
                            with self.subTest(workflow=name, job=job_id, name=k):
                                self.assertEqual(st.get("id"), "limits")

    def test_pull_request_target_jobs_check_out_main(self):
        for name in workflow_files():
            wf = load_workflow(name)
            if "pull_request_target" not in wf["on"]:
                continue
            for job_id, job in wf["jobs"].items():
                for st in steps(job):
                    if (st.get("uses") or "").startswith("actions/checkout@"):
                        with self.subTest(workflow=name, job=job_id):
                            self.assertEqual(st["with"]["ref"], "main")


class NamesTest(unittest.TestCase):
    def test_every_secret_and_variable_is_in_16_2_with_its_default(self):
        names = contract_names()
        data_names = contract_names("21.1")
        seen = set()
        for name in workflow_files():
            text = read(os.path.join(WORKFLOWS, name))
            for kind, var, rest in re.findall(r"\$\{\{\s*(secrets|vars)\.([A-Za-z0-9_]+)\s*([^}]*)\}\}", text):
                with self.subTest(workflow=name, name=var):
                    if DATA_PULL_WORKFLOW.match(name) and var in data_names and var not in names:
                        # A data-pull workflow's own names (CONTRACTS.md 21.1): no default, read through env.
                        self.assertEqual(data_names[var][0], "secret" if kind == "secrets" else "variable")
                        self.assertNotIn("||", rest)
                        continue
                    if LANE_NAME.match(var):
                        # A lane's names (the lane core section): the key is a secret, the switches
                        # are variables with no default (unset is off). tests/lanes ties them to
                        # policy/lanes.yaml.
                        self.assertEqual(kind, "secrets" if var.endswith("_KEY") else "vars")
                        self.assertNotIn("||", rest)
                        continue
                    self.assertIn(var, names, "%s.%s is not in CONTRACTS 16.2" % (kind, var))
                    self.assertEqual(names[var][0], "secret" if kind == "secrets" else "variable")
                    seen.add(var)
                    default = names[var][1]
                    m = re.search(r"\|\|\s*'([^']*)'", rest)
                    if default is not None:
                        self.assertIsNotNone(m, "%s needs its default %s" % (var, default))
                        self.assertEqual(m.group(1), default)
                    else:
                        self.assertIsNone(m, "%s has no default in 16.2" % var)
        unused = set(n for n, (k, _d) in names.items() if k != "automatic") - seen
        self.assertEqual(unused, set(), "16.2 names no workflow reads")

    def test_run_model_defaults_match_16_2(self):
        names = contract_names()
        text = read(os.path.join(ROOT, "scripts", "control", "run_model.sh"))
        self.assertIn('DEFAULT_VERSION="%s"' % names["MKT_CLAUDE_VERSION"][1], text)
        self.assertIn('DEFAULT_MODEL="%s"' % names["MKT_CONTROL_MODEL"][1], text)

    def test_phase1_runbook_names_every_secret_and_variable(self):
        text = read(os.path.join(ROOT, "runbooks", "phase1.md"))
        for n, (kind, _d) in contract_names().items():
            if kind != "automatic":
                with self.subTest(name=n):
                    self.assertIn("`%s`" % n, text)

    def test_docs_name_only_known_mkt_names(self):
        names = set(contract_names()) | set(contract_names("21.1"))
        sources = ""
        for p in glob.glob(os.path.join(ROOT, "scripts", "**", "*.*"), recursive=True):
            if p.endswith((".py", ".sh")):
                sources += read(p)
        sources += read(os.path.join(ROOT, ".claude", "hooks", "hooks.py"))
        for n in INTERNAL_NAMES:
            self.assertIn(n, sources, "%s is listed as internal but no script reads it" % n)
        docs = [os.path.join(ROOT, "COMPAT.md")] + glob.glob(os.path.join(ROOT, "runbooks", "*.md"))
        for path in docs:
            # MKT_LANE_<SLUG>_ENABLED is the lane names' pattern (section 22.8), read as one name.
            text = read(path).replace("MKT_LANE_<SLUG>_", "MKT_LANE_SLUG_")
            for n in set(re.findall(r"\bMKT_[A-Z0-9_]+\b", text)):
                with self.subTest(doc=os.path.relpath(path, ROOT), name=n):
                    if LANE_NAME.match(n):
                        continue
                    self.assertIn(n, names | INTERNAL_NAMES | RETIRED_NAMES | SESSION_NAMES)
        for n in RETIRED_NAMES:
            self.assertNotIn(n, names)
        contract = read(os.path.join(ROOT, "docs", "CONTRACTS.md"))
        section1 = contract.split("\n## 1. Roles and environment\n", 1)[1].split("\n## 2. ", 1)[0]
        workflows = "".join(read(os.path.join(WORKFLOWS, w)) for w in workflow_files())
        for n in SESSION_NAMES:
            self.assertNotIn(n, names)
            self.assertIn("| `%s` |" % n, section1)
            self.assertIn(n, sources, "%s is listed as a session name but no script reads it" % n)
            self.assertNotIn(n, workflows, "%s belongs to a cloud environment, not to a workflow" % n)
            for name in workflow_files():
                self.assertNotRegex(read(os.path.join(WORKFLOWS, name)), r"\b%s\b" % n)


class ActionsAndScriptsTest(unittest.TestCase):
    def test_actions_are_pinned_to_a_major_version(self):
        for name in workflow_files() + ["action.yml"]:
            doc = load(read(ACTION)) if name == "action.yml" else load_workflow(name)
            for _p, node in walk(doc):
                if isinstance(node, dict) and "uses" in node and isinstance(node["uses"], str):
                    uses = node["uses"]
                    with self.subTest(file=name, uses=uses):
                        if uses.startswith("./"):
                            self.assertTrue(os.path.isfile(os.path.join(ROOT, uses, "action.yml")))
                        elif DATA_PULL_WORKFLOW.match(name):
                            # Section 21: a full commit SHA, the pin of packs/eng/WORKFLOWS.md (tests/data_pull).
                            self.assertRegex(uses, r"^actions/[a-z-]+@[0-9a-f]{40}$")
                        else:
                            self.assertRegex(uses, r"^actions/[a-z-]+@v\d+$")

    def test_scripts_called_from_run_blocks_exist_with_their_flags(self):
        calls = 0
        for where, text in run_blocks():
            for script, args in script_calls(text):
                calls += 1
                path = os.path.join(ROOT, script)
                with self.subTest(step=where, script=script):
                    self.assertTrue(os.path.isfile(path), "%s does not exist" % script)
                    if script.startswith("scripts/control/"):
                        self.assertTrue(os.access(path, os.X_OK), "%s is not executable" % script)
                    source = read(path)
                    for a in args:
                        if a.startswith("--"):
                            flag = a.split("=", 1)[0]
                            pattern = '"%s"' % flag if script.endswith(".py") else "%s)" % flag
                            self.assertTrue(pattern in source, "%s has no flag %s" % (script, flag))
                    first = next((a for a in args if not a.startswith("-")), None)
                    if first and re.match(r"^[a-z][a-z-]*$", first) and script.endswith(".py"):
                        self.assertTrue('"%s"' % first in source, "%s has no subcommand %s" % (script, first))
        self.assertGreater(calls, 25)

    def test_artifacts_flow_between_jobs(self):
        for name in control_workflows():
            wf = load_workflow(name)
            made = {}
            for job_id, job in wf["jobs"].items():
                for a in uploads(job):
                    self.assertNotIn(a, made, "%s: artifact %s is uploaded twice" % (name, a))
                    made[a] = job_id
            for job_id, job in wf["jobs"].items():
                for a, path in downloads(job):
                    with self.subTest(workflow=name, job=job_id, artifact=a):
                        self.assertIn(a, made, "nothing uploads %s" % a)
                        self.assertIn(made[a], ancestors(wf, job_id), "%s does not need %s" % (job_id, made[a]))
                        self.assertTrue(path.startswith(".mkt/"))

    def test_uploads_keep_the_dot_directories(self):
        """upload-artifact@v4 skips hidden files unless told; every artifact here lives under .mkt/."""
        docs = [(n, load_workflow(n)) for n in control_workflows()] + [("action.yml", load(read(ACTION)))]
        count = 0
        for name, doc in docs:
            for _p, node in walk(doc):
                if isinstance(node, dict) and str(node.get("uses", "")).startswith("actions/upload-artifact@"):
                    count += 1
                    with self.subTest(file=name, artifact=node["with"]["name"]):
                        self.assertTrue(node["with"]["path"].startswith(".mkt/"))
                        self.assertEqual(node["with"].get("include-hidden-files"), "true")
        # scorecard uploads two: scorecard-collect for publish, scorecard-prompt (vars.json alone)
        # for the model job, which must not see the computed values. gate-t1 uploads two:
        # gate-t1-check and gate-t1-verdict.
        self.assertEqual(count, 9)

    def test_a_missing_model_artifact_fails_closed_not_crashed(self):
        """The no-model job downloads the verdict with continue-on-error, then the validator treats
        a missing file as no-verdict (block, nothing applied)."""
        for name in control_workflows():
            wf = load_workflow(name)
            for job_id, job in wf["jobs"].items():
                for st in steps(job):
                    if not (st.get("uses") or "").startswith("actions/download-artifact@"):
                        continue
                    if not st["with"]["name"].startswith("control-") or is_model_job(job):
                        continue
                    if st["with"]["name"].endswith(("-precheck", "-prepare", "-result")):
                        continue
                    with self.subTest(workflow=name, job=job_id):
                        self.assertEqual(st.get("continue-on-error"), "true")

    def test_model_verdicts_reach_their_no_model_job(self):
        pairs = 0
        for name in control_workflows():
            wf = load_workflow(name)
            for job_id, job in wf["jobs"].items():
                for st in steps(job):
                    if st.get("uses") != MODEL_ACTION:
                        continue
                    w = st["with"]
                    vname, prompt = w["name"], w["prompt"]
                    with self.subTest(workflow=name, job=job_id, verdict=vname):
                        self.assertIn(vname, verdict.KINDS)
                        self.assertTrue(os.path.isfile(os.path.join(PROMPTS, prompt + ".md")))
                        self.assertIn(".mkt/control/%s" % verdict.FILE_NAMES[vname], read(os.path.join(PROMPTS, prompt + ".md")))
                        self.assertLess(limits.CEILINGS["timeout_minutes"] * 60 + 120, int(job["timeout-minutes"]) * 60,
                                        "the model stops in time for the artifact upload, even at the ceiling")
                        vars_dir = os.path.dirname(w["vars-file"])
                        self.assertIn(vars_dir, [p for _a, p in downloads(job)],
                                      "the vars file comes from a downloaded no-model artifact")
                        consumers = [j for j, other in wf["jobs"].items() if job_id in needs(other)]
                        self.assertTrue(consumers)
                        for c in consumers:
                            cjob = wf["jobs"][c]
                            self.assertIn(("control-" + vname, ".mkt/control"), downloads(cjob))
                            runs = "\n".join(s.get("run", "") for s in steps(cjob))
                            self.assertIn(".mkt/control/%s" % verdict.FILE_NAMES[vname], runs)
                            self.assertFalse(is_model_job(cjob))
                        pairs += 1
        # control-check's review and report (the business review, CONTRACTS.md 27.3), premortem, sweep, scorecard.
        self.assertEqual(pairs, 5)


class InjectionSourceTest(unittest.TestCase):
    def test_lib_injection_is_the_only_pattern_list(self):
        import importlib.util
        s = importlib.util.spec_from_file_location("fetch_untrusted_wf", os.path.join(ROOT, "scripts", "fetch_untrusted.py"))
        fu = importlib.util.module_from_spec(s)
        s.loader.exec_module(fu)
        self.assertIs(fu.PATTERNS, injection.PATTERNS)
        self.assertIs(verdict.injection, injection)
        from control import sweep_scan
        self.assertIs(sweep_scan.injection, injection)
        # No other file carries a copy of a pattern.
        probes = [rx for _pid, rx in injection.PATTERNS if len(rx) > 20]
        for p in glob.glob(os.path.join(ROOT, "scripts", "**", "*.py"), recursive=True):
            if os.path.normpath(p) == os.path.normpath(os.path.join(ROOT, "scripts", "lib", "injection.py")):
                continue
            text = read(p)
            for rx in probes:
                with self.subTest(file=os.path.relpath(p, ROOT)):
                    self.assertNotIn(rx, text)


if __name__ == "__main__":
    unittest.main()
