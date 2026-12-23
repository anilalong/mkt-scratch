"""runbooks/day0.md is the roadmap's Phase 0 table as an executable checklist.

The expectations are read from docs/roadmap.md and docs/CONTRACTS.md where
possible, so the runbook cannot drift from them silently.
"""

import os
import re
import unittest

from tests.docs import docs_util as du
from lib import spec  # noqa: E402  (docs_util puts scripts/ on sys.path)

RUNBOOK = "runbooks/day0.md"


def roadmap_phase0_steps():
    """[(step, minutes)] from the Phase 0 table of docs/roadmap.md."""
    text = du.read("docs/roadmap.md")
    start = text.index("### Phase 0.")
    end = text.index("**Exit criteria, G0.**", start)
    steps = []
    for row in du.table_rows(text[start:end]):
        if len(row) >= 2 and row[0].isdigit() and row[1].isdigit():
            steps.append((int(row[0]), int(row[1])))
    return steps


def roadmap_g0_bullets():
    text = du.read("docs/roadmap.md")
    start = text.index("**Exit criteria, G0.**")
    end = text.index("**If the spike fails.**", start)
    return [l[2:].strip() for l in text[start:end].split("\n") if l.startswith("- ")]


class Day0StepsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = du.read(RUNBOOK)
        cls.secs, cls.order = du.sections(cls.text)

    def step_heading(self, n):
        for h in self.order:
            if re.match(r"^Step %d\. " % n, h):
                return h
        return None

    def step_body(self, n):
        return self.secs[self.step_heading(n)]

    def test_roadmap_has_six_steps(self):
        self.assertEqual([s for s, _ in roadmap_phase0_steps()], [1, 2, 3, 4, 5, 6])

    def test_every_phase0_step_appears_with_its_minutes(self):
        for step, minutes in roadmap_phase0_steps():
            with self.subTest(step=step):
                h = self.step_heading(step)
                self.assertIsNotNone(h, "no '## Step %d.' heading" % step)
                self.assertTrue(h.endswith("(%d minutes)" % minutes), "%r should end with (%d minutes)" % (h, minutes))

    def test_steps_in_order(self):
        positions = [self.order.index(self.step_heading(n)) for n in range(1, 7)]
        self.assertEqual(positions, sorted(positions))

    def test_each_step_has_actions_pass_and_record(self):
        for n in range(1, 7):
            body = self.step_body(n)
            with self.subTest(step=n):
                self.assertIn("**Actions.**", body)
                self.assertIn("**Pass.**", body)
                self.assertIn("**Record in COMPAT.md.**", body)
                record = body.split("**Record in COMPAT.md.**", 1)[1]
                self.assertRegex(record, r"\bD\d+\b", "the record line names COMPAT.md rows")

    def test_overview_table_minutes_match(self):
        overview = {}
        for row in du.table_rows(self.text):
            if len(row) == 4 and row[0].isdigit() and row[1].isdigit():
                overview[int(row[0])] = int(row[1])
        self.assertEqual(sorted(overview.items()), roadmap_phase0_steps())

    def test_step1_links_the_spike_kit(self):
        body = self.step_body(1)
        self.assertIn("/Users/anil/Dev/Marketing/hook-spike/README.md", body)
        self.assertIn("hook-ran.txt", body)
        self.assertIn("WebFetch", body)
        self.assertIn("#if-the-spike-fails", body)

    def test_control_state_before_rulesets_and_smoke(self):
        step2 = self.step_body(2)
        self.assertIn("scripts/init_control_state.sh", step2)
        self.assertIn("control/kill.yaml", step2)
        init = self.text.index("scripts/init_control_state.sh")
        step3 = self.text.index("## " + self.step_heading(3))
        smoke = self.text.index("Run /make smoke")
        intake = self.text.index("Type `/intake`")
        self.assertLess(init, step3)
        self.assertLess(init, smoke)
        self.assertLess(init, intake)

    def test_step2_identities(self):
        body = self.step_body(2)
        for needle in ("mkt-bot", "mkt-control", "Collaborators", "https://github.com/apps/claude",
                       "Only select repositories", "Include all branches off"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_step3_rulesets(self):
        body = self.step_body(3)
        for needle in ("Require a pull request before merging", "Required approvals | 1",
                       "Require review from Code Owners", "`intake-check`", "For pull requests only",
                       "Include default branch", "Restrict updates", "Restrict deletions",
                       "Include by pattern > `control-state`", "`mkt-control` (the App)",
                       "Test A", "Test B", "Test C"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_step3_agent_branches_ruleset(self):
        # Review 2, R2-M1: the machine account may push only to claude/ (build plan 6.6); test C checks it on GitHub.
        body = self.step_body(3)
        for needle in ("Ruleset `agent-branches`", "Include all branches", "Exclude by pattern",
                       "`main`, `control-state` and `claude/**/*`", "Restrict creations | on", "Restrict updates | on",
                       "Restrict deletions | on", "`notes/ruleset-test`", "`claude/day0/ruleset-test-d`", "Row D73"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)
        table = body.split("Ruleset `agent-branches`", 1)[1].split("4. Test A", 1)[0]
        bypass = [r for r in du.table_rows(table) if r and r[0] == "Bypass list"]
        self.assertEqual(len(bypass), 1)
        self.assertIn("Repository admin, mode Always", bypass[0][1])
        self.assertIn("`mkt-control`", bypass[0][1])
        self.assertIn("`mkt-bot` is not in the list", bypass[0][1])
        # The ruleset comes before the tests, so test C runs against it.
        self.assertLess(body.index("Ruleset `agent-branches`"), body.index("Test A"))
        contracts = du.read("docs/CONTRACTS.md")
        self.assertIn("**The ruleset `agent-branches`**", contracts)
        self.assertIn("`claude/**/*`", contracts)

    def test_required_check_name_matches_workflow_job(self):
        wf = du.path(".github/workflows/intake-check.yml")
        if not os.path.isfile(wf):
            self.skipTest(".github/workflows/intake-check.yml is another builder's file, not there yet")
        with open(wf, encoding="utf-8") as f:
            self.assertRegex(f.read(), r"(?m)^\s+name:\s*intake-check\s*$")

    def test_step4_environment_values_match_contracts(self):
        contracts = du.read("docs/CONTRACTS.md")
        body = self.step_body(4)
        for var, value in (("ROLE", "doer"), ("CLAUDE_CODE_DISABLE_AUTO_MEMORY", "1"),
                           ("CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH", "1")):
            with self.subTest(var=var):
                self.assertIn("`%s`" % var, contracts)
                self.assertIn("`%s=%s`" % (var, value), body)
        for needle in ("Custom", "api.github.com", "ANALYTICS_HOST=", "ANALYTICS_PROJECT_ID=",
                       "Network secrets", "Do not include the default allowlist"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_step4_console_and_secrets(self):
        body = self.step_body(4)
        for needle in ("platform.claude.com", "Create workspace `mkt-<product>`", "spend limit",
                       "`ANTHROPIC_API_KEY`", "`MKT_CONTROL_APP_CLIENT_ID`", "`MKT_CONTROL_APP_PRIVATE_KEY`",
                       "Settings > Environments > New environment, name `control`", "name pattern `main`",
                       "Repository secrets stays empty",
                       "403", "200", "scripts/analytics.sh", "head_analytics", "tracking_ops_specialist"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_step4_app_secrets_wait_for_week_2_and_the_registry_merges_by_owner_merge(self):
        # The control App's key is generated only in week 2 (docs/owner-next-steps.md item 3), and
        # an owner PR merges through scripts/owner_merge.sh, never the bypass box (row D69).
        body = self.step_body(4)
        rows = {r[0]: r for r in du.table_rows(body) if len(r) == 3}
        self.assertEqual(rows["`ANTHROPIC_API_KEY`"][2], "Day 0")
        for name in ("`MKT_CONTROL_APP_CLIENT_ID`", "`MKT_CONTROL_APP_PRIVATE_KEY`"):
            with self.subTest(secret=name):
                self.assertEqual(rows[name][2], "Week 2, not today")
        self.assertNotIn("merge with the bypass box", body)
        self.assertIn("then merge it with `scripts/owner_merge.sh <number>`", body)

    def test_step5_routines(self):
        body = self.step_body(5)
        rows = {r[0]: r for r in du.table_rows(body) if len(r) == 4}
        expected = {
            "`mkt-<product> Sense`": ("`Run /make sense`", "Monday 06:17", "`17 6 * * 1`"),
            # Decision Y24 (milestone M1): the Make prompt names the owner app's fire payload.
            "`mkt-<product> Make`": ("`Run /make. If the routine-fire-payload block holds brief_id=<id>, work only "
                                     "that brief.`", "06:17", "`17 6 * * 1-5`"),
            "`mkt-<product> Retro`": ("`Run /make retro`", "Friday 06:17", "`17 6 * * 5`"),
        }
        for name, (prompt, when, cron) in expected.items():
            with self.subTest(routine=name):
                self.assertIn(name, rows)
                self.assertEqual(rows[name][1], prompt)
                self.assertIn(when, rows[name][2])
                self.assertEqual(rows[name][3], cron)
        for needle in ("`sonnet`", "remove each one until the list is empty", "set the switch to off",
                       "`Run /make smoke`", "Run now", "claude/smoke", ".user.login"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_step5_cron_fields_are_valid(self):
        for cron in re.findall(r"`(\d+ \d+ \* \* [0-9-]+)`", self.step_body(5)):
            minute, hour, dom, month, dow = cron.split()
            self.assertEqual((minute, hour), ("17", "6"), cron)
            for part in dow.split("-"):
                self.assertTrue(0 <= int(part) <= 6, cron)

    def test_step6_intake(self):
        body = self.step_body(6)
        for needle in ("`/intake`", "memory/00-intake.md", "plan/foundation.md", ".claude/agents/",
                       "intake-check", "scripts/set_first_wake.sh", "git push origin control-state",
                       "first_wake"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)
        line = body.split("Answer the 14 questions", 1)[1].split("\n")[0]
        fields = re.findall(r"`([a-z_]+)`", re.sub(r"\([^)]*\)", "", line))
        intake = [f["field"] for f in spec.load_spec(du.ROOT)["orchestration"]["intake"]]
        self.assertEqual(fields, intake, "the 14 intake fields, in the design's order")
        self.assertEqual(len(intake), 14)

    def test_g0_exit_criteria_copied_from_roadmap(self):
        secs = self.secs
        self.assertIn("G0 exit criteria", secs)
        checklist = secs["G0 exit criteria"]
        bullets = roadmap_g0_bullets()
        self.assertEqual(len(bullets), 5)
        for b in bullets:
            with self.subTest(criterion=b[:40]):
                self.assertIn("- [ ] " + b, checklist)

    def test_gate_pr_template(self):
        self.assertIn("Gate PR", self.secs)
        body = self.secs["Gate PR"]
        self.assertIn("Label `gate`", body)
        blocks = du.fenced_blocks(body)
        self.assertEqual(len(blocks), 1, "one PR body template")
        template = blocks[0]
        rows = [r for r in du.table_rows(template) if r and r[0].isdigit()]
        self.assertGreaterEqual(len(rows), 5)
        for r in rows:
            with self.subTest(row=r[0]):
                self.assertEqual(len(r), 4, "columns: #, criterion, result, evidence")
                self.assertTrue("<link>" in r[3] or "COMPAT.md" in r[3], "evidence names a link or a COMPAT.md row")
        self.assertIn("gate", du.read("docs/CONTRACTS.md").split("## 11.", 1)[1].split("## ", 1)[0])

    def test_if_the_spike_fails(self):
        self.assertIn("If the spike fails", self.secs)
        body = self.secs["If the spike fails"]
        for needle in ("Skip step 5", "Environment secrets", "New environment `doer`",
                       "claude-code-action@v1", "--max-turns", "--max-budget-usd", "`sense`", "`make`",
                       "`retro`", "workspace spend", "the secret is not in the repository"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)


class CloudflareAnalyticsDocsTest(unittest.TestCase):
    """The Cloudflare analytics steps say what the API and the script really do (review of
    2026-10-20, COMPAT.md item 196)."""

    @classmethod
    def setUpClass(cls):
        cls.day0 = du.read(RUNBOOK)
        cls.compat = du.read("COMPAT.md")
        cls.contracts = du.read("docs/CONTRACTS.md")
        cls.phase5 = du.read("runbooks/phase5.md")

    def test_an_auth_failure_is_http_400_with_code_9106(self):
        """Regression: the runbook said a 401 or 403 meant a wrong secret; Cloudflare answers 400
        with error code 9106, and the script now prints that code."""
        self.assertNotIn("A 401 or 403 from Cloudflare means", self.day0)
        self.assertIn("Cloudflare answers a missing or invalid token with HTTP 400, not 401 or 403", self.day0)
        self.assertIn("`Cloudflare error 9106 (authentication: ...)`", self.day0)
        self.assertIn("HTTP 400 and code 9106", self.contracts)

    def test_an_empty_funnel_fails_day_0(self):
        """Regression: "No rows." passed every query, so a wrong dataset or event layout passed D72."""
        self.assertNotIn("A table with no rows (`No rows.`) passes: the query ran.", self.day0)
        self.assertIn("an empty or all-zero `funnel` fails D72", self.day0)
        sentence = self.day0.split("(`No rows.`) passes", 1)[0].rsplit(". ", 1)[1]
        self.assertIn("`limits`, `installs` and `upsell`", sentence)
        for name in ("`funnel`", "`by-tool`", "`by-language`"):
            self.assertNotIn(name, sentence)
        step4 = self.day0.split("## Step 4.", 1)[1].split("## Step 5.", 1)[0]
        passed = step4.split("**Pass.**", 1)[1].split("\n", 1)[0]
        self.assertIn("at least one row with `tool_view` above 0", passed)
        d72 = [l for l in self.compat.splitlines() if l.startswith("| D72 |")][0]
        self.assertIn("an empty or all-zero funnel fails", d72)

    def test_one_cloudflare_account_per_product(self):
        """Regression: phase5.md said to pass ANALYTICS_ACCOUNT_ID to the isolation drill, which
        stops when two products share an account, and no page said a token reads every dataset of
        its account."""
        self.assertNotIn("pass its `ANALYTICS_ACCOUNT_ID` and its `ANALYTICS_DATASET`", self.phase5)
        self.assertIn("for a product on Cloudflare (`ANALYTICS_VENDOR=cloudflare`) it is its `ANALYTICS_DATASET`",
                      self.phase5)
        self.assertIn("Never pass an `ANALYTICS_ACCOUNT_ID` the two products share", self.phase5)
        for name, text in (("day0", self.day0), ("phase5", self.phase5), ("CONTRACTS", self.contracts),
                           ("COMPAT", self.compat)):
            with self.subTest(doc=name):
                self.assertRegex(text, r"(never|No token is) narrower than an account")
                self.assertIn("isolation exception", text)

    def test_the_analytics_script_is_the_only_path_to_the_token(self):
        self.assertNotIn("The token's read-only permission is the boundary; the check is the second layer.",
                         self.contracts)
        sec10 = self.contracts.split("**Analytics reads (`scripts/analytics.sh`).**", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`scripts/analytics.sh` is the only session path to the host that carries the analytics key",
                      sec10)
        for host in ("`api.cloudflare.com`", "`api.github.com`", "`ANALYTICS_HOST`"):
            self.assertIn(host, sec10.split("- One path to the vendor.", 1)[1].split("\n", 1)[0])


if __name__ == "__main__":
    unittest.main()
