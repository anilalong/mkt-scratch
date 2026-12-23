"""The Phase 1 owner documents: runbooks/phase1.md, runbooks/kill.md, runbooks/no-pr-today.md,
ledger/drills.md and the control-plane parts of COMPAT.md. Links resolve, the drills and the
kill dispatch are described the way the workflows behave, and nothing holds PII or emoji."""

import os
import re
import unittest

from tests.docs import docs_util as du

from lib import pii  # noqa: E402  (docs_util puts scripts/ on sys.path)

DOCS = ("runbooks/phase1.md", "runbooks/kill.md", "runbooks/no-pr-today.md", "ledger/drills.md")
SIX = ("Kill row", "Protected push", "Settings edit", "Planted PII", "Green merge", "Missing run")
_EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0000FE0F\U0000200D]")


class LinksTest(unittest.TestCase):
    def test_relative_links_and_anchors_resolve(self):
        problems = []
        for doc in DOCS:
            text = du.read(doc)
            base = os.path.dirname(du.path(doc))
            for lineno, target in du.links(text):
                if re.match(r"^(https?|mailto):", target):
                    continue
                file_part, _, anchor = target.partition("#")
                full = os.path.normpath(os.path.join(base, file_part)) if file_part else du.path(doc)
                if not os.path.exists(full):
                    problems.append("%s:%d %s: no such file" % (doc, lineno, target))
                    continue
                if anchor and full.endswith(".md"):
                    with open(full, encoding="utf-8") as f:
                        if anchor not in du.anchors(f.read()):
                            problems.append("%s:%d %s: no such heading" % (doc, lineno, target))
        self.assertEqual(problems, [])

    def test_named_scripts_exist(self):
        for doc in DOCS:
            for rel in set(re.findall(r"scripts/[A-Za-z0-9_/]+\.(?:sh|py)", du.read(doc))):
                with self.subTest(doc=doc, script=rel):
                    self.assertTrue(os.path.isfile(du.path(rel)), rel)


class StyleTest(unittest.TestCase):
    def test_no_pii_no_emoji(self):
        for doc in DOCS:
            text = du.read(doc)
            with self.subTest(doc=doc):
                self.assertEqual(pii.scan(text), [])
                self.assertIsNone(_EMOJI.search(text))


class Phase1Test(unittest.TestCase):
    def setUp(self):
        self.text = du.read("runbooks/phase1.md")
        self.secs, self.order = du.sections(self.text)

    def test_weeks_drills_and_gate(self):
        for h in ("Week 1 (3 to 4 build hours)", "Week 2 (2 to 3 build hours)", "Week 3 (1 to 3 build hours)",
                  "The drills", "G1 exit criteria", "Gate PR"):
            self.assertIn(h, self.order)
        drills = self.secs["The drills"]
        for name in SIX:
            with self.subTest(drill=name):
                self.assertRegex(drills, r"\*\*\d\. %s \(week" % re.escape(name))
        self.assertIn("Duplicate run", drills)
        self.assertEqual(len(re.findall(r"^- \[ \] ", self.secs["G1 exit criteria"], re.M)), 7)

    def test_week2_names_every_secret_and_variable(self):
        week2 = self.secs["Week 2 (2 to 3 build hours)"]
        for name in ("ANTHROPIC_API_KEY", "MKT_CONTROL_APP_CLIENT_ID", "MKT_CONTROL_APP_PRIVATE_KEY", "MKT_OWNER_LOGIN",
                     "MKT_BOT_LOGIN", "MKT_TZ", "MKT_DAILY_RUN_CEILING", "MKT_CEILING_ENFORCE",
                     "MKT_CLAUDE_VERSION", "MKT_CONTROL_MODEL", "expected_by_local", "control/check", "D26", "D28",
                     "D36", "overturned: <one-line reason>", "MKT_CONTROL_ENABLED", "MKT_CHECK_MAX_TURNS",
                     "MKT_SCORECARD_TIMEOUT_MINUTES", "scripts/control/limits.py"):
            with self.subTest(name=name):
                self.assertIn(name, week2)

    def test_week2_environment_and_switch_steps(self):
        week2 = self.secs["Week 2 (2 to 3 build hours)"]
        steps = {n: title + body for n, title, body in re.findall(r"^(\d+)\. \*\*([^*]+)\*\*(.*)$", week2, re.M)}
        # 1: create the environment, add the branch rule, the secrets there, delete repository copies.
        for needle in ("environment `control`", "Selected branches and tags", "name pattern `main`",
                       "Environment secrets", "delete every repository-level copy", "MKT_CONTROL_APP_ID"):
            with self.subTest(step=1, needle=needle):
                self.assertIn(needle, steps["1"])
        # 2: the switch stays unset; 5: set to true after the secrets exist.
        self.assertIn("Leave `MKT_CONTROL_ENABLED` unset until step 5", steps["2"])
        for needle in ("`MKT_CONTROL_ENABLED` with the value `true`", "with the three secrets in the environment",
                       "control plane not enabled yet", "kill.md"):
            with self.subTest(step=5, needle=needle):
                self.assertIn(needle, steps["5"])
        # 3: the week-2 cost step names every limit variable with its default.
        from control import limits  # docs_util puts scripts/ on sys.path
        for job in limits.JOBS:
            for key, name in limits.variable_names(job).items():
                with self.subTest(step=3, name=name):
                    self.assertIn("`%s` (%s)" % (name, limits.DEFAULTS[job][key]), steps["3"])

    def test_week1_items(self):
        week1 = self.secs["Week 1 (3 to 4 build hours)"]
        for needle in ("export_agents.sh --check", "CLAUDE.md", "CODEOWNERS", "memory/OWNERS", "control-state",
                       "protected-paths", "enable-list", "tests A, B and C", "Wednesday", "ledger/usage.md"):
            with self.subTest(needle=needle):
                self.assertIn(needle, week1)


class KillRunbookTest(unittest.TestCase):
    def test_dispatch_is_step_3_and_the_fallback_stays(self):
        text = du.read("runbooks/kill.md")
        steps = text.split("## The four steps", 1)[1].split("## Pass", 1)[0]
        step3 = re.search(r"^3\. \*\*Kill dispatch\.\*\*(.*?)^4\. ", steps, re.M | re.S).group(1)
        for needle in ("Run workflow", "scope `all`", "action `add`", "Job `commit`", "Job `stop`", "STOP ALL"):
            with self.subTest(needle=needle):
                self.assertIn(needle, step3)
        self.assertIn("### Manual fallback for step 3", steps)
        # The dispatch needs the App secrets of the environment: from week 2; the switch never stops it.
        self.assertIn("Works from Phase 1 week 2", step3)
        self.assertIn("`MKT_CONTROL_ENABLED` never switches it off", step3)
        self.assertIn("before Phase 1 week 2", steps.split("### Manual fallback for step 3", 1)[1])
        self.assertIn("control-state", steps.split("### Manual fallback for step 3", 1)[1])
        undo = text.split("## Undo", 1)[1]
        self.assertIn("action `clear`", undo)
        self.assertIn("target `*` removes every row", undo)
        for needle in ("60 seconds", "5 minutes"):
            self.assertIn(needle, text.split("## The four steps", 1)[0])

    def test_inputs_match_the_workflow(self):
        from tests.checks.test_checks_workflows import load
        with open(du.path(".github/workflows/kill.yml"), encoding="utf-8") as f:
            inputs = load(f.read())["on"]["workflow_dispatch"]["inputs"]
        text = du.read("runbooks/kill.md")
        for name in inputs:
            self.assertIn(name, text)


class CompatTest(unittest.TestCase):
    def test_control_plane_rows_and_items(self):
        text = du.read("COMPAT.md")
        secs, _ = du.sections(text)
        rows = {r[0]: r for r in du.table_rows(secs["2. Day 0 results"]) if r and re.match(r"^D\d+$", r[0])}
        for d in ("D28", "D29", "D30", "D31", "D32", "D33", "D34", "D35", "D36"):
            with self.subTest(row=d):
                self.assertIn(d, rows)
                self.assertIn("Week 2", rows[d][2])
        items = secs["3. Interpretations and deviations"]
        for needle in ("claude-code-action", "pull_request_target", "Source pinning", "App token",
                       "`edited` is authorship", "Heartbeat readings", "daily run ceiling", "kill dispatch",
                       "Actions environment `control`", "`actions/create-github-app-token@v3` with `client-id`",
                       "https://github.com/actions/create-github-app-token", "The switch `MKT_CONTROL_ENABLED`",
                       "Model limits are variables"):
            with self.subTest(needle=needle):
                self.assertIn(needle, items)


if __name__ == "__main__":
    unittest.main()
