"""The scope audit inside control-sweep, with the fake gh: what the scan writes (scan.json,
scope-audit.json and .md, the step summary, vars.json for the prompt, needs_model), what the
apply job writes (one scope-audit ledger line per finding, a clean line, one page per month for
a block, the page before the lines), the workflow and prompt wiring, and the real workflow file
end to end on the local Actions stand-in."""

import datetime
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

from tests.checks.test_checks_workflows import load
from tests.control_lib.fakes import FakeGh
from tests.control_sweep.support import (R, GitRepos, closed_prs_path, open_prs_path, read_json, state_files,
                                         write_json)
from tests.integration import test_integration_control_flow as flow
from tests.integration.actions_runner import APP_TOKEN, Runner
from tests.repo_state import agent_rel
from tests.scope_audit.support import FOUNDATION, NO_FETCH_ROWS, ROOT, enable_list, read, registry, tree_files, trust

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import ladder, render_prompt, scope_audit as sa, sweep_apply, sweep_scan  # noqa: E402

DAY0 = "2026-09-07"
NOW = "2026-11-02T07:17:00Z"           # a Monday in week 8
OWNER = "owner-login"
LEDGER_KEY = "control-state:control/ledger/controls.md"
STATE_KEY = "control-state:control/state.json"
PAGE = "page: scope audit 2026-11"
REGISTRY_ROW = "| head_analytics | `scripts/analytics.sh` | R | network secret | #3 | 2026-09-07 |\n"


def iso(dt):
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ScanTest(unittest.TestCase):
    """sweep_scan.scan with the audit due: a registry without the fetch_untrusted.sh row gives 1 block
    and 2 warn."""

    @classmethod
    def setUpClass(cls):
        cls.g = GitRepos()
        cls.g.commit(tree_files(day0=DAY0, rows=NO_FETCH_ROWS), "2026-10-01T09:00:00+00:00")
        cls.g.push("main")
        cls.shas = {}
        cls.g.branch("claude/make/2026-11-01/B-2026w44-01-memory")
        registry = tree_files()["memory/17-tracking-plan-registry.md"] + REGISTRY_ROW
        cls.shas[12] = cls.g.commit({"memory/17-tracking-plan-registry.md": registry}, "2026-11-01T09:00:00+00:00")
        cls.g.push_ref("refs/pull/12/head")
        cls.g.checkout("main")
        cls.g.branch("claude/make/2026-11-01/B-2026w44-02")
        cls.shas[13] = cls.g.commit({"drafts/a.md": "draft\n"}, "2026-11-01T09:00:00+00:00")
        cls.g.push_ref("refs/pull/13/head")
        cls.g.checkout("main")

    @classmethod
    def tearDownClass(cls):
        cls.g.cleanup()

    def pr(self, n, ref):
        return {"number": n, "head": {"ref": ref, "sha": self.shas[n]}, "base": {"ref": "main"},
                "created_at": "2026-11-01T09:00:00Z", "labels": [{"name": "T2"}], "state": "open"}

    def scan(self, prs=(), files=None, analytics_vendor=""):
        repo = self.g.clone("scan-%d" % len(os.listdir(self.g.tmp)))
        out = tempfile.mkdtemp(dir=self.g.tmp)
        summary = os.path.join(out, "step-summary.md")
        routes = [{"method": "GET", "path": open_prs_path(), "pages": [list(prs)]},
                  {"method": "GET", "path": closed_prs_path(1), "body": []}]
        with FakeGh(routes, files if files is not None else state_files(trust=trust())) as fake, \
                fake.patched(MKT_TZ="UTC", GITHUB_OUTPUT=os.path.join(out, "gh-output"), GITHUB_STEP_SUMMARY=summary,
                             ANALYTICS_VENDOR=analytics_vendor):
            # MKT_BOT_LOGIN has no default (CONTRACTS.md 16.2).
            data = sweep_scan.scan(repo, out, now=ladder.parse_time(NOW), t0="no", bot_login="anilalong-mkt-bot",
                                   slug="acme/mkt")
        return data, out

    def test_scan_outputs(self):
        data, out = self.scan([self.pr(12, "claude/make/2026-11-01/B-2026w44-01-memory"),
                               self.pr(13, "claude/make/2026-11-01/B-2026w44-02")])
        s = data["scope_audit"]
        self.assertEqual((s["ran"], s["complete"], s["month"], s["week"]), (True, True, "2026-11", 8))
        self.assertEqual(s["counts"]["block"], 1)
        self.assertEqual([f["type"] for f in s["findings"]], ["unregistered", "no-pr", "no-pr"])
        self.assertEqual(s["scope_prs"], [12], "only the pull request that changes the registry")
        self.assertTrue(data["needs_model"])
        self.assertEqual(data["injection"], [])
        self.assertEqual(data["errors"], [])
        result = read_json(os.path.join(out, "scope-audit.json"))
        self.assertEqual(result["findings"], s["findings"])
        with open(os.path.join(out, "scope-audit.md")) as f:
            md = f.read()
        with open(os.path.join(out, "step-summary.md")) as f:
            self.assertEqual(f.read(), md)
        with open(os.path.join(out, "gh-output")) as f:
            self.assertIn("needs_model=true", f.read())
        # The reviewer sees the findings inside the run block; vars.json still fills exactly the
        # prompt's placeholders.
        vars_ = read_json(os.path.join(out, "vars.json"))
        self.assertEqual(vars_["run"]["scope_audit"]["scope_prs"], [12])
        self.assertEqual(vars_["run"]["scope_audit"]["result_file"], ".mkt/sweep/scope-audit.json")
        # Regression (review F11): the reviewer must say whether each scope_prs change fixes a
        # finding, so the scan bundles each one; before, the model job never saw those diffs.
        self.assertEqual([(b["pr"], b["bundle"]) for b in vars_["run"]["scope_audit"]["scope_bundles"]],
                         [(12, "scope/12")])
        manifest = read_json(os.path.join(out, "scope", "12", "manifest.json"))
        paths = sorted(e["path"] for e in manifest["files"].values())
        self.assertIn("memory/17-tracking-plan-registry.md", paths)
        self.assertFalse(os.path.exists(os.path.join(out, "scope", "13")))
        unused = render_prompt.render_file("sweep", os.path.join(out, "vars.json"), os.path.join(out, "prompt.md"))
        self.assertEqual(unused, [])
        with open(os.path.join(out, "prompt.md")) as f:
            prompt = f.read()
        self.assertIn('"id": "SA-01"', prompt)
        self.assertIn("4. Scope audit", prompt)

    def test_the_analytics_vendor_comes_from_the_environment(self):
        """The scan step passes the repository variable ANALYTICS_VENDOR; the audit names that host."""
        for vendor, host in (("cloudflare", "api.cloudflare.com"), ("posthog", "ANALYTICS_HOST"), ("", "ANALYTICS_HOST")):
            with self.subTest(vendor=vendor):
                _data, out = self.scan(analytics_vendor=vendor)
                result = read_json(os.path.join(out, "scope-audit.json"))
                self.assertEqual(result["analytics_vendor"], vendor)
                cap = [c for c in result["capabilities"] if c["tool"] == "scripts/analytics.sh"][0]
                self.assertIn(host, cap["reaches"])
                self.assertEqual("cloudflare" in cap["reaches"], vendor != "posthog")

    def test_findings_without_a_pull_request_to_comment_need_no_model(self):
        data, out = self.scan([self.pr(13, "claude/make/2026-11-01/B-2026w44-02")])
        self.assertTrue(data["scope_audit"]["ran"])
        self.assertEqual(data["scope_audit"]["scope_prs"], [])
        self.assertEqual(data["scope_audit"]["scope_bundles"], [])
        self.assertFalse(data["needs_model"])
        with open(os.path.join(out, "gh-output")) as f:
            self.assertIn("needs_model=false", f.read())

    def test_an_unreadable_trust_file_is_incomplete(self):
        files = state_files(trust=trust())
        del files["control-state:control/trust.yaml"]
        data, out = self.scan([self.pr(12, "claude/make/2026-11-01/B-2026w44-01-memory")], files=files)
        s = data["scope_audit"]
        self.assertEqual((s["ran"], s["complete"]), (True, False))
        self.assertFalse(data["needs_model"])
        self.assertIn("scope audit: control/trust.yaml could not be read", data["errors"][0])
        self.assertEqual(read_json(os.path.join(out, "vars.json"))["run"]["scope_audit"]["ran"], False)

    def test_prompt_vars_without_an_audit(self):
        scan = {"date": "d", "now": "n", "since": "s", "friday": False, "main_sha": "m", "injection": [],
                "t0": {"population": 0, "drawn": False, "sample": []}, "integrity_prs": [], "open_prs": []}
        self.assertEqual(sweep_scan.prompt_vars(scan)["run"]["scope_audit"], {"ran": False, "reason": "not run"})


def audit_summary(findings=None, **over):
    if findings is None:
        findings = [
            {"id": "SA-01", "type": "unregistered", "severity": "block", "agent": "main-session",
             "tool": "scripts/fetch_untrusted.sh", "scope": "R", "rule": "", "line": None,
             "detail": "the main session (chief_of_staff, head_analytics, cmo) reaches third-party hosts through "
                       "scripts/fetch_untrusted.sh; no registry row names it for any of them"},
            {"id": "SA-02", "type": "no-pr", "severity": "warn", "agent": "head_analytics",
             "tool": "scripts/analytics.sh", "scope": "R", "rule": "", "line": 43,
             "detail": "registry line 43 names no pull request number under granted by PR"},
        ]
    s = {"due": True, "ran": True, "forced": False, "reason": "first sweep of 2026-11 from week 7", "month": "2026-11",
         "week": 8, "complete": True, "counts": {"block": sum(1 for f in findings if f["severity"] == "block"),
                                                  "warn": sum(1 for f in findings if f["severity"] == "warn"),
                                                  "rows": 2, "capabilities": 2},
         "findings": findings, "scope_prs": [], "file": "scope-audit.json", "summary": "scope-audit.md"}
    s.update(over)
    return s


def scan_data(audit=None, **over):
    data = {"version": 1, "now": NOW, "since": "2026-11-01T07:17:00Z", "date": "2026-11-02", "friday": False,
            "main_sha": "a" * 40, "open_prs": [], "stale": [], "sla_miss": [{"pr": 44}], "injection": [],
            "t0": {"drawn": False, "population": 0, "sample": []}, "integrity_prs": [], "errors": [],
            "needs_model": False, "next_watermark": {"main_sha": "b" * 40, "scanned_at": NOW}}
    if audit is not None:
        data["scope_audit"] = audit
    data.update(over)
    return data


EMPTY = {"freezes": [], "demotions": [], "comments": [], "no_verdict": False}


class ApplyTest(unittest.TestCase):
    def routes(self, issues=None, post=None):
        return [{"method": "GET", "path": R + "/issues", "responses": issues or [{"body": []}]},
                {"method": "POST", "path": R + "/issues",
                 "responses": post or [{"status": 201, "body": {"number": 77}}]}]

    def apply(self, fake, scan, owner=OWNER):
        extra = {"MKT_OWNER_LOGIN": owner} if owner else {}
        with fake.patched(**extra):
            if not owner:
                os.environ.pop("MKT_OWNER_LOGIN", None)
            return sweep_apply.apply_state(scan, EMPTY, False, slug="acme/mkt")

    def lines(self, fake):
        return [r for r in ladder.parse_ledger(fake.file(LEDGER_KEY)) if r["event"] == "scope-audit"]

    def test_page_then_one_line_per_finding(self):
        with FakeGh(self.routes(), state_files(trust=trust())) as fake:
            out = self.apply(fake, scan_data(audit_summary()))
            lines = self.lines(fake)
            calls = fake.calls()
            state = json.loads(fake.file(STATE_KEY))
            events = [r["event"] for r in ladder.parse_ledger(fake.file(LEDGER_KEY))]
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["scope_audit"], {"month": "2026-11", "lines": 2,
                                              "page": {"title": PAGE, "action": "created", "number": 77}})
        self.assertEqual([(r["control"], r["pr"], r["reason"]) for r in lines], [
            ("compliance_policy_reviewer", None, "2026-11 unregistered block: main-session scripts/fetch_untrusted.sh"),
            ("compliance_policy_reviewer", None, "2026-11 no-pr warn: head_analytics scripts/analytics.sh (line 43)")])
        self.assertTrue(all(r["time"] == NOW for r in lines))
        posts = [c for c in calls if c["method"] == "POST" and c["path"].startswith(R + "/issues")]
        self.assertEqual(len(posts), 1)
        body = posts[0]["body"]
        self.assertEqual((body["title"], body["labels"], body["assignees"]), (PAGE, ["page"], [OWNER]))
        self.assertTrue(body["body"].startswith("@%s scope audit page." % OWNER))
        self.assertIn("SA-01 `unregistered`", body["body"])
        self.assertNotIn("SA-02 `no-pr`", body["body"], "the page lists the blocks; warnings are counted")
        # The page is opened before the ledger is written.
        order = [i for i, c in enumerate(calls) if c["method"] in ("POST", "PUT")]
        self.assertEqual(calls[order[0]]["path"], R + "/issues")
        self.assertIn("contents/control/ledger/controls.md", calls[order[1]]["path"])
        # The other sweep writes are unchanged: the SLA line and the watermark.
        self.assertEqual(state["sweep"]["scanned_at"], NOW)
        self.assertEqual(events, ["sla-miss", "scope-audit", "scope-audit"])

    def test_a_rerun_in_the_month_adds_nothing(self):
        issues = [{"body": []}, {"body": [{"title": PAGE, "number": 77}]}]
        with FakeGh(self.routes(issues=issues), state_files(trust=trust())) as fake:
            self.apply(fake, scan_data(audit_summary()))
            first = fake.file(LEDGER_KEY)
            out = self.apply(fake, scan_data(audit_summary(), now="2026-11-02T09:00:00Z"))
            self.assertEqual(fake.file(LEDGER_KEY), first)
            posts = fake.calls_to("POST", R + "/issues")
        self.assertEqual(len(posts), 1)
        self.assertEqual(out["scope_audit"]["page"], {"title": PAGE, "action": "exists", "number": 77})
        self.assertEqual(out["errors"], [])

    def test_a_failed_page_writes_no_scope_audit_line(self):
        post = [{"status": 500, "body": {"message": "Server Error"}}]
        with FakeGh(self.routes(post=post), state_files(trust=trust())) as fake:
            out = self.apply(fake, scan_data(audit_summary()))
            lines = self.lines(fake)
            events = [r["event"] for r in ladder.parse_ledger(fake.file(LEDGER_KEY))]
            state = json.loads(fake.file(STATE_KEY))
        self.assertEqual(lines, [])
        self.assertEqual(events, ["sla-miss"], "the rest of the sweep is still written")
        self.assertIn("scope audit page", out["errors"][0])
        self.assertEqual(out["scope_audit"]["lines"], 0)
        self.assertNotIn("sweep", state, "an error keeps the watermark, so the next sweep covers it again")

    def test_an_owner_that_cannot_be_assigned(self):
        post = [{"status": 422, "body": {"message": "Validation Failed"}}, {"status": 201, "body": {"number": 78}}]
        with FakeGh(self.routes(post=post), state_files(trust=trust())) as fake:
            out = self.apply(fake, scan_data(audit_summary()))
            posts = fake.calls_to("POST", R + "/issues")
        self.assertEqual([("assignees" in p["body"]) for p in posts], [True, False])
        self.assertEqual(out["scope_audit"]["page"]["number"], 78)
        self.assertEqual(out["scope_audit"]["lines"], 2)

    def test_no_owner_login_still_pages_without_a_mention(self):
        with FakeGh(self.routes(), state_files(trust=trust())) as fake:
            self.apply(fake, scan_data(audit_summary()), owner=None)
            body = fake.calls_to("POST", R + "/issues")[0]["body"]
        self.assertNotIn("assignees", body)
        self.assertTrue(body["body"].startswith("Scope audit page. MKT_OWNER_LOGIN is not set"))

    def test_warnings_only_and_clean_audits_write_lines_and_no_page(self):
        warn = [f for f in audit_summary()["findings"] if f["severity"] == "warn"]
        for findings, want in ((warn, ["2026-11 no-pr warn: head_analytics scripts/analytics.sh (line 43)"]),
                               ([], ["2026-11 clean: 0 findings in 2 registry rows and 2 capabilities"])):
            with self.subTest(findings=len(findings)), FakeGh(self.routes(), state_files(trust=trust())) as fake:
                out = self.apply(fake, scan_data(audit_summary(findings)))
                self.assertEqual([r["reason"] for r in self.lines(fake)], want)
                self.assertEqual(fake.calls_to("GET", R + "/issues") + fake.calls_to("POST", R + "/issues"), [])
                self.assertIsNone(out["scope_audit"]["page"])

    def test_an_audit_that_did_not_run_in_full_writes_nothing(self):
        for audit in (None, {"due": False, "ran": False, "reason": "week 3", "month": "2026-11"},
                      audit_summary(complete=False)):
            with self.subTest(audit=audit and audit.get("ran")), \
                    FakeGh(self.routes(), state_files(trust=trust())) as fake:
                out = self.apply(fake, scan_data(audit))
                self.assertEqual(self.lines(fake), [])
                self.assertEqual(fake.calls_to("POST", R + "/issues"), [])
                self.assertIsNone(out["scope_audit"])

    def test_cli_exit_code_and_step_summary(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        write_json(os.path.join(tmp, "sweep", "scan.json"), scan_data(audit_summary()))
        summary = os.path.join(tmp, "summary.md")
        import subprocess
        script = os.path.join(ROOT, "scripts", "control", "sweep_apply.py")
        with FakeGh(self.routes(), state_files(trust=trust())) as fake:
            p = subprocess.run([sys.executable, script, "state", "--scan", os.path.join(tmp, "sweep", "scan.json"),
                                "--verdict", os.path.join(tmp, "control", "sweep.json")],
                               env=fake.env(MKT_OWNER_LOGIN=OWNER, GITHUB_STEP_SUMMARY=summary),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["scope_audit"]["lines"], 2)
        with open(summary) as f:
            self.assertIn("- scope_audit:", f.read())


class WiringTest(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, ".github", "workflows", "control-sweep.yml"), encoding="utf-8") as f:
            self.wf = load(f.read())

    def step(self, job, text):
        return [s for s in self.wf["jobs"][job]["steps"] if text in (s.get("run") or "")][0]

    def test_dispatch_input_and_env(self):
        inp = self.wf["on"]["workflow_dispatch"]["inputs"]["scope_audit"]
        self.assertEqual((inp["type"], inp["default"]), ("boolean", "false"))
        scan = self.step("scan", "sweep_scan.py")
        self.assertEqual(scan["env"]["FORCE_SCOPE_AUDIT"], "${{ inputs.scope_audit }}")
        # The audit names the host of the configured analytics vendor (CONTRACTS.md 16.9).
        self.assertEqual(scan["env"]["ANALYTICS_VENDOR"], "${{ vars.ANALYTICS_VENDOR }}")
        self.assertEqual(scan["run"], "python3 scripts/control/sweep_scan.py --out .mkt/sweep")
        state = self.step("apply", "sweep_apply.py state")
        self.assertEqual(state["env"], {"GH_TOKEN": "${{ steps.app-token.outputs.token }}",
                                        "MKT_OWNER_LOGIN": "${{ vars.MKT_OWNER_LOGIN }}"})
        self.assertEqual(self.wf["jobs"]["apply"]["permissions"]["issues"], "write")
        # The audit files ride in the scan's own artifact; no new artifact.
        uploads = [s["with"]["name"] for j in self.wf["jobs"].values() for s in j["steps"]
                   if s.get("uses") == "actions/upload-artifact@v4"]
        self.assertEqual(uploads, ["sweep-scan"])

    def test_prompt_step(self):
        with open(os.path.join(ROOT, ".github", "control", "prompts", "sweep.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("`scope_audit`", text)
        step = [l for l in text.split("\n") if l.startswith("4. Scope audit")][0]
        for needle in ("`compliance_policy_reviewer`", "`scope_prs`", "Propose no freeze and no demotion",
                       "owner action", '`{"comments": [...]}`', "`scope_bundles`", "change in the bundle"):
            self.assertIn(needle, step)
        self.assertIn("`.mkt/sweep/scope/<pr>/manifest.json`", text)
        self.assertIn("6. Write `.mkt/control/sweep.json`", text)

    def test_ledger_event_and_control_are_the_contract_names(self):
        self.assertEqual((sa.EVENT, sa.CONTROL), ("scope-audit", "compliance_policy_reviewer"))
        import control
        from control import state_commit
        self.assertIn("control-sweep", control.WORKFLOWS)
        self.assertEqual(state_commit.LEDGERS["controls"], "control/ledger/controls.md")


class EndToEndTest(flow.FlowCase):
    """The real control-sweep.yml on the local Actions stand-in: a product in week 8 with the
    Foundation 12 awake and a registry without the fetch_untrusted.sh row. No pull request
    touches the registry, so the review is skipped; the apply job pages the owner with the App
    token and writes the three scope-audit lines. The next scheduled sweep that month does
    nothing more; a forced dispatch finds the page and the lines."""

    def setUp(self):
        left = 86400 - (time.time() % 86400)
        if left < 180:
            time.sleep(left + 1)   # keep the runs inside one UTC date and month
        self.tmp = tempfile.mkdtemp(prefix="mkt-flow-scope-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.now = flow.utc_now()
        day0 = (self.now - datetime.timedelta(days=60)).date().isoformat()
        # A registry without the fetch_untrusted.sh row: one unregistered block, two no-pr warnings.
        extra = {"memory/enable-list.yaml": enable_list(day0),
                 "memory/17-tracking-plan-registry.md": registry(NO_FETCH_ROWS)}
        for a in FOUNDATION:   # a wake moves the dormant file unchanged
            extra[".claude/agents/%s.md" % a] = read(agent_rel(a))
        self.origin = flow.Origin(self.tmp, iso(self.now - datetime.timedelta(days=10)), extra=extra)
        self.month = "%04d-%02d" % (self.now.year, self.now.month)

    def routes(self):
        page = "page: scope audit %s" % self.month
        return [{"method": "GET", "path": open_prs_path(), "pages": [[]]},
                {"method": "GET", "path": closed_prs_path(1), "body": []},
                {"method": "GET", "path": R + "/issues", "responses": [{"body": []},
                                                                      {"body": [{"title": page, "number": 77}]}]},
                {"method": "POST", "path": R + "/issues", "status": 201, "body": {"number": 77}}]

    def test_monthly_audit_pages_once_and_writes_the_ledger(self):
        variables = dict(flow.ON, MKT_OWNER_LOGIN=OWNER, MKT_TZ="UTC")
        with FakeGh(self.routes(), flow.control_state()) as fake:
            runner = Runner(self.tmp, self.origin.bare, fake, variables)
            run = runner.run("control-sweep.yml", "schedule")
            self.assertRun(run, {"scan": "success", "review": "skipped", "apply": "success"})
            self.assertIn("scope audit %s: 1 block, 2 warn" % self.month, run.text())
            artifact = run.artifacts["sweep-scan"]
            self.assertTrue(os.path.isfile(os.path.join(artifact, "scope-audit.json")))
            self.assertTrue(os.path.isfile(os.path.join(artifact, "scope-audit.md")))
            posts = fake.calls_to("POST", R + "/issues")
            self.assertEqual(len(posts), 1)
            self.assertEqual(posts[0]["token"], APP_TOKEN)
            self.assertEqual(posts[0]["body"]["assignees"], [OWNER])
            rows = flow.ledger_rows(fake.file(flow.LEDGER))
            audit_rows = [r for r in rows if r[3] == "scope-audit"]
            self.assertEqual(len(audit_rows), 3)
            self.assertTrue(all(r[2] == "compliance_policy_reviewer" for r in audit_rows))
            self.assertTrue(audit_rows[0][5].startswith("%s unregistered block: main-session" % self.month))
            self.assertEqual(runner.claude_runs(), [])

            # The next scheduled sweep this month: the audit is done.
            run = runner.run("control-sweep.yml", "schedule")
            self.assertRun(run, {"scan": "success", "review": "skipped", "apply": "success"})
            self.assertIn("scope audit: not run (the scope audit for %s is already in" % self.month, run.text())
            self.assertEqual(flow.ledger_rows(fake.file(flow.LEDGER)), rows)

            # A forced dispatch runs it again: the page exists and every line is already there.
            run = runner.run("control-sweep.yml", "workflow_dispatch", inputs={"scope_audit": "true"})
            self.assertRun(run, {"scan": "success", "review": "skipped", "apply": "success"})
            self.assertIn("scope audit %s: 1 block, 2 warn" % self.month, run.text())
            self.assertEqual(flow.ledger_rows(fake.file(flow.LEDGER)), rows)
            self.assertEqual(len(fake.calls_to("POST", R + "/issues")), 1)

    def test_before_week_seven_the_sweep_is_unchanged(self):
        extra = {"memory/enable-list.yaml": enable_list((self.now - datetime.timedelta(days=20)).date().isoformat())}
        early = os.path.join(self.tmp, "early")
        os.makedirs(early)
        origin = flow.Origin(early, iso(self.now - datetime.timedelta(days=10)), extra=extra)
        with FakeGh(self.routes(), flow.control_state()) as fake:
            run = Runner(self.tmp, origin.bare, fake, dict(flow.ON, MKT_OWNER_LOGIN=OWNER, MKT_TZ="UTC")).run(
                "control-sweep.yml", "schedule")
            self.assertRun(run, {"scan": "success", "review": "skipped", "apply": "success"})
            self.assertIn("scope audit: not run (week 2 after day0", run.text())
            self.assertEqual(fake.calls_to("GET", R + "/issues") + fake.calls_to("POST", R + "/issues"), [])
            reads = [c for c in fake.calls() if "contents/control/trust.yaml" in c["path"]]
            self.assertEqual(len(reads), 1, "only the apply job's own trust read")
            self.assertEqual([r for r in flow.ledger_rows(fake.file(flow.LEDGER)) if r[3] == "scope-audit"], [])


if __name__ == "__main__":
    unittest.main()
