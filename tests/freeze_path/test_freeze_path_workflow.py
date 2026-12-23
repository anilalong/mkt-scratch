"""The freeze steps of control-check's ledger job (.github/workflows/control-check.yml, CONTRACTS.md
23.9): the job's permissions, environment, needs and switch, the step conditions decided the way the
Actions runner decides them (tests/integration/actions_runner.condition), where the verdict and the
precheck's bundle come from, which step holds the App token, and the required MKT_BOT_LOGIN."""

import os
import re
import unittest

from tests.checks.test_checks_workflows import load, walk
from tests.freeze_path.support import ROOT
from tests.integration.actions_runner import condition

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "control-check.yml")
APP_TOKEN_ACTION = "actions/create-github-app-token@v3"
APP_TOKEN = "${{ steps.app.outputs.token }}"
PLAN = ("python3 scripts/control/freeze_commit.py plan --precheck .mkt/precheck/precheck.json "
        "--verdict .mkt/control/control-check.json --bundle .mkt/precheck/bundle --out .mkt/freeze/plan.json")
COMMIT = ("python3 scripts/control/freeze_commit.py commit --precheck .mkt/precheck/precheck.json "
          "--verdict .mkt/control/control-check.json --bundle .mkt/precheck/bundle --out .mkt/freeze/commit.json")


def flat(run):
    return " ".join(re.sub(r"\\\n\s*", " ", run or "").split())


def simulate(job, needs, failing=(), outputs=None, event_action="synchronize"):
    """The names of the steps that run, in order, deciding each `if` as the runner does. failing:
    names of steps that fail when they run; outputs: {step id: outputs} of steps that run."""
    outputs = outputs or {}
    ctx = {"github": {"event": {"action": event_action}, "event_name": "pull_request_target"},
           "vars": {}, "secrets": {}, "inputs": {}, "needs": needs, "steps": {}}
    state = {"failed": False}

    def status(kind):
        return (not state["failed"]) if kind == "success" else state["failed"]

    ran = []
    for st in job["steps"]:
        name = st.get("name") or st.get("uses")
        cond = st.get("if")
        go = (not state["failed"]) if cond is None else condition(cond, ctx, status)
        sid = st.get("id")
        if not go:
            if sid:
                ctx["steps"][sid] = {"outputs": {}, "outcome": "skipped", "conclusion": "skipped"}
            continue
        ran.append(name)
        ok = name not in failing
        if sid:
            ctx["steps"][sid] = {"outputs": dict(outputs.get(sid) or {}) if ok else {},
                                 "outcome": "success" if ok else "failure", "conclusion": "success" if ok else "failure"}
        if not ok and str(st.get("continue-on-error", "")) != "true":
            state["failed"] = True
    return ran


def needs_of(mode="review", verdict="block", enabled="true"):
    return {"precheck": {"result": "success", "outputs": {"mode": mode, "enabled": enabled, "needs_model": "true"}},
            "post": {"result": "success" if verdict else "skipped", "outputs": {"verdict": verdict} if verdict else {}}}


class LedgerJobTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(WORKFLOW, encoding="utf-8") as f:
            cls.text = f.read()
        cls.wf = load(cls.text)
        cls.job = cls.wf["jobs"]["ledger"]
        cls.steps = cls.job["steps"]

    def step(self, needle):
        hits = [st for st in self.steps if needle in (st.get("name") or "") or needle in flat(st.get("run"))]
        self.assertEqual(len(hits), 1, needle)
        return hits[0]

    def index(self, needle):
        return self.steps.index(self.step(needle))

    def test_the_job_holds_the_environment_and_reads_only(self):
        self.assertEqual(self.job["environment"], "control")
        self.assertEqual(self.job["permissions"], {"contents": "read", "pull-requests": "read"})
        self.assertEqual(self.job["needs"], ["precheck", "post"])
        self.assertLessEqual(int(self.job["timeout-minutes"]), 30)
        self.assertEqual(self.job["runs-on"], "ubuntu-latest")

    def test_the_job_runs_after_a_model_block_while_the_switch_is_on(self):
        cond = self.job["if"]
        self.assertTrue(cond.startswith("${{ !cancelled() && needs.precheck.outputs.enabled == 'true' && ("))
        self.assertIn("needs.post.outputs.verdict == 'block'", cond)
        ctx = {"github": {"event": {"action": "synchronize", "pull_request": {"merged": False}},
                          "event_name": "pull_request_target"}, "vars": {}, "secrets": {}, "inputs": {}, "steps": {}}

        def go(**kw):
            return condition(cond, dict(ctx, needs=needs_of(**kw)), lambda kind: kind == "success")

        self.assertTrue(go())
        # The switch off: precheck says enabled=false, so no ledger job, no App token, no freeze.
        for enabled in ("false", ""):
            self.assertFalse(go(enabled=enabled))
        self.assertFalse(go(verdict="pass"))

    def test_the_review_job_before_it_is_the_only_model_job(self):
        self.assertIn("review", self.wf["jobs"]["post"]["needs"])
        for job_id, job in self.wf["jobs"].items():
            text = repr(job)
            if job_id != "ledger":
                self.assertNotIn("freeze_commit.py", text, job_id)

    def test_the_verdict_and_the_precheck_bundle_are_downloaded_after_a_model_block(self):
        dls = {st["with"]["name"]: st for st in self.steps if st.get("uses") == "actions/download-artifact@v4"}
        verdict = dls["control-control-check"]
        self.assertEqual(verdict["with"]["path"], ".mkt/control")
        self.assertEqual(verdict["continue-on-error"], "true")
        self.assertEqual(verdict["if"], "needs.post.outputs.verdict == 'block'")
        pre = dls["control-check-precheck"]
        self.assertEqual(pre["with"]["path"], ".mkt/precheck")
        self.assertIn("needs.post.outputs.verdict == 'block'", pre["if"])
        self.assertIn("needs.precheck.outputs.mode == 'block'", pre["if"])
        # The plan and the commit read the precheck's own bundle, never the model artifact's copy.
        for run in (flat(self.step("freeze_commit.py plan")["run"]), flat(self.step("freeze_commit.py commit")["run"])):
            self.assertIn("--bundle .mkt/precheck/bundle", run)
            self.assertNotIn(".mkt/control/bundle", run)

    def test_the_plan_step_holds_no_token(self):
        plan = self.step("freeze_commit.py plan")
        self.assertEqual(flat(plan["run"]), PLAN)
        self.assertEqual(plan["id"], "freeze")
        self.assertEqual(plan["if"], "needs.post.outputs.verdict == 'block'")
        self.assertNotIn("env", plan)
        self.assertNotIn("GH_TOKEN", repr(self.job.get("env")))

    def test_the_commit_step_holds_the_app_token_only(self):
        commit = self.step("freeze_commit.py commit")
        self.assertEqual(flat(commit["run"]), COMMIT)
        self.assertEqual(commit["env"], {"GH_TOKEN": APP_TOKEN})
        for part in ("!cancelled()", "steps.app.outcome == 'success'", "steps.freeze.outputs.commit == 'true'"):
            self.assertIn(part, commit["if"])
        apps = [st for st in self.steps if st.get("uses") == APP_TOKEN_ACTION]
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["id"], "app")
        self.assertIn("needs.post.outputs.verdict == 'block'", apps[0]["if"])
        for job_id, job in self.wf["jobs"].items():
            # report-note writes the control note of a business review (CONTRACTS.md 27.3), not a freeze.
            if job_id not in ("ledger", "report-note", "app-copy"):
                self.assertNotIn(APP_TOKEN_ACTION, repr(job), job_id)

    def test_step_order(self):
        order = [self.index(n) for n in ("Require the machine account login", "Download the verdict",
                                         "ledger_check.py collect", "Mint the mkt-control token",
                                         "freeze_commit.py plan", "ledger_check.py write", "freeze_commit.py commit")]
        self.assertEqual(order, sorted(order))

    def test_mkt_bot_login_is_required_first(self):
        runs = [st for st in self.steps if "run" in st]
        first = runs[0]
        self.assertEqual(first["run"], "python3 scripts/control/switch.py require-var MKT_BOT_LOGIN")
        self.assertEqual(first, self.steps[1], "right after the checkout, before anything is read or minted")
        self.assertEqual(first.get("env"), {"MKT_BOT_LOGIN": "${{ vars.MKT_BOT_LOGIN }}"})
        self.assertEqual(self.job["env"]["MKT_BOT_LOGIN"], "${{ vars.MKT_BOT_LOGIN }}")
        self.assertNotIn("MKT_BOT_LOGIN || ", self.text)
        for _p, node in walk(self.wf):
            if isinstance(node, str) and "vars.MKT_BOT_LOGIN" in node:
                self.assertEqual(node, "${{ vars.MKT_BOT_LOGIN }}")

    def test_no_new_artifact_or_job(self):
        # The freeze path added none; report and report-note are the report check's (CONTRACTS.md 27.3).
        self.assertEqual(list(self.wf["jobs"]), ["precheck", "review", "post", "ledger", "report", "report-note",
                                                 "app-copy"])
        self.assertFalse([st for st in self.steps if str(st.get("uses", "")).startswith("actions/upload-artifact@")])

    def test_no_expression_in_the_new_run_blocks(self):
        for needle in ("freeze_commit.py plan", "freeze_commit.py commit", "require-var"):
            self.assertNotIn("${{", self.step(needle)["run"])


class StepConditionsTest(unittest.TestCase):
    """Which steps run, decided by the runner's own condition evaluator."""

    @classmethod
    def setUpClass(cls):
        with open(WORKFLOW, encoding="utf-8") as f:
            cls.job = load(f.read())["jobs"]["ledger"]

    MINT, PLAN_, WRITE, COMMIT_ = ("Mint the mkt-control token", "Decide the freezes",
                                   "Write the ledger lines on control-state", "Commit the freezes on control-state")

    def run_steps(self, **kw):
        outputs = kw.pop("outputs", {"collect": {"entries": "1"}, "freeze": {"freezes": "1", "commit": "true"}})
        return simulate(self.job, needs_of(**{k: kw.pop(k) for k in ("mode", "verdict") if k in kw}),
                        outputs=outputs, **kw)

    def test_a_model_block_with_a_freeze(self):
        ran = self.run_steps()
        for name in (self.MINT, self.PLAN_, self.WRITE, self.COMMIT_):
            self.assertIn(name, ran)

    def test_no_freeze_kept_commits_nothing(self):
        ran = self.run_steps(outputs={"collect": {"entries": "1"}, "freeze": {"freezes": "0", "commit": "false"}})
        self.assertIn(self.WRITE, ran)
        self.assertNotIn(self.COMMIT_, ran)

    def test_a_missing_login_stops_every_write(self):
        ran = self.run_steps(failing=("Require the machine account login",))
        for name in (self.MINT, self.PLAN_, self.WRITE, self.COMMIT_):
            self.assertNotIn(name, ran)

    def test_a_failed_collect_mints_nothing(self):
        ran = self.run_steps(failing=("Decide the ledger lines",))
        for name in (self.MINT, self.WRITE, self.COMMIT_):
            self.assertNotIn(name, ran)

    def test_a_failed_block_line_write_does_not_hold_the_freeze_back(self):
        ran = self.run_steps(failing=(self.WRITE,))
        self.assertIn(self.COMMIT_, ran)

    def test_a_failed_plan_does_not_hold_the_block_lines_back(self):
        ran = self.run_steps(failing=(self.PLAN_,))
        self.assertIn(self.WRITE, ran)
        self.assertNotIn(self.COMMIT_, ran)

    def test_a_failed_mint_commits_nothing(self):
        ran = self.run_steps(failing=(self.MINT,))
        self.assertNotIn(self.WRITE, ran)
        self.assertNotIn(self.COMMIT_, ran)

    def test_a_deterministic_block_or_a_merge_has_no_freeze_step(self):
        for mode, verdict, action in (("block", None, "synchronize"), ("overturned", None, "labeled"),
                                      ("closed", None, "closed"), ("review", "pass", "synchronize")):
            with self.subTest(mode=mode):
                ran = simulate(self.job, needs_of(mode=mode, verdict=verdict), event_action=action,
                               outputs={"collect": {"entries": "1"}})
                self.assertNotIn(self.PLAN_, ran)
                self.assertNotIn(self.COMMIT_, ran)
                self.assertNotIn("Download the verdict", ran)


if __name__ == "__main__":
    unittest.main()
