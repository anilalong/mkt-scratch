"""scripts/day0.sh on a temp copy of the template with a filled intake."""

import os
import re
import sys
import tempfile
import unittest

from tests import repo_state

from . import helpers
from .helpers import make_repo, run_script, snapshot, intake_text, INTAKE_VALUES, SPEC

sys.path.insert(0, os.path.join(helpers.ROOT, "scripts"))
from lib import miniyaml  # noqa: E402

FOUNDATION = SPEC["rollout"][1]["phases"][0]  # Mobile app
assert SPEC["rollout"][1]["productType"] == "Mobile app"


class Day0Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name)
        helpers.write(self.root, "memory/00-intake.md", intake_text())

    def tearDown(self):
        self.tmp.cleanup()

    def day0(self, *args):
        return run_script(self.root, "day0.sh", *args)

    def read(self, rel):
        with open(os.path.join(self.root, rel), encoding="utf-8") as f:
            return f.read()

    def test_dry_run_writes_nothing(self):
        before = snapshot(self.root)
        status_before = helpers.git(self.root, "status", "--porcelain").stdout
        p = self.day0("--dry-run", "--date", "2026-10-20")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("would write plan/foundation.md", p.stdout)
        self.assertEqual(p.stdout.count("would move agents-dormant/"), 12)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(helpers.git(self.root, "status", "--porcelain").stdout, status_before)

    def test_full_run(self):
        p = self.day0("--date", "2026-10-20")
        self.assertEqual(p.returncode, 0, p.stderr)
        plan = self.read("plan/foundation.md")
        self.assertIn("Foundation: " + "; ".join(FOUNDATION["exitCriteria"]), plan)
        self.assertEqual(len(re.findall(r"^### Bet \d\. ", plan, re.M)), 3)
        self.assertIn("Kill date: 2026-11-03", plan)  # day0 + 2 weeks
        for section in ("## Bottleneck", "## Bets", "## Budget split", "## Wake list", "## Pause list",
                        "## Exit criteria", "## Kill dates", "## Agent actions", "## Owner actions"):
            self.assertIn(section, plan)
        self.assertIn("Review tagging digest", plan)  # mobile-only row
        self.assertNotIn("ICP draft and PQL definition", plan)  # B2B-only row
        # the 12 moves are staged renames
        status = helpers.git(self.root, "status", "--porcelain").stdout
        renames = re.findall(r"^R  agents-dormant/(\w+)\.md -> \.claude/agents/\1\.md$", status, re.M)
        self.assertEqual(sorted(renames), sorted(FOUNDATION["agents"]))
        for a in FOUNDATION["agents"]:
            self.assertTrue(os.path.isfile(os.path.join(self.root, ".claude/agents", a + ".md")))
            self.assertFalse(os.path.exists(os.path.join(self.root, "agents-dormant", a + ".md")))
        self.assertEqual(len(os.listdir(os.path.join(self.root, "agents-dormant"))),
                         len(SPEC["agents"]) - len(FOUNDATION["agents"]) + 1)  # + .gitkeep
        # enable list
        text = self.read("memory/enable-list.yaml")
        el = miniyaml.loads(text)
        self.assertEqual(el["product_type"], "Mobile app")
        self.assertEqual(el["day0"], "2026-10-20")
        self.assertEqual(el["phase"], FOUNDATION["name"])
        self.assertEqual(el["canvas_gate"], "no")
        self.assertEqual(el["awake"], sorted(FOUNDATION["agents"]))
        self.assertEqual(el["paused"], [])
        self.assertIn("# Owner: cmo.", text)
        self.assertIn("# one of: Free online tool", text)  # trailing comments kept
        # first-wake file: ids readable by scripts/set_first_wake.sh (it drops everything after #)
        fw = self.read(".mkt/first-wake.txt")
        ids = re.sub(r"#.*", "", fw).split()
        self.assertEqual(ids, FOUNDATION["agents"])
        for a in FOUNDATION["agents"]:
            self.assertIn("%s  # 2026-10-20" % a, fw)
        body = self.read(".mkt/intake-pr.md")
        self.assertIn("scripts/set_first_wake.sh 2026-10-20", body)
        # intake untouched
        self.assertEqual(self.read("memory/00-intake.md"), intake_text())

    def test_product_facts_come_first(self):
        """Regression (COMPAT.md item 233): memory/01-product-facts.md promised a Foundation PR that no
        plan step scheduled, so the canvas brief ran with an empty section 1."""
        self.assertEqual(self.day0("--date", "2026-10-20").returncode, 0)
        plan = self.read("plan/foundation.md")
        actions = plan.split("## Agent actions", 1)[1].split("## Owner actions", 1)[0]
        rows = [l for l in actions.splitlines() if l.startswith("| ") and not l.startswith("| Deliverable")
                and not l.startswith("| ---")]
        first = [c.strip() for c in rows[0].strip("|").split("|")]
        self.assertEqual(first[:2], ["Product facts v1: memory update of section 1 from the Day 0 intake",
                                     "head_pmm"])
        self.assertIn("memory PR", first[2])
        canvas = [r for r in rows if r.startswith("| Canvas v1 and 10 sourced claims")]
        self.assertEqual(len(canvas), 1)
        self.assertIn("(depends on Product facts v1)", canvas[0])
        # The stub names the step that fills it. Read the template's seed copy: a product keeps its own
        # memory/01-product-facts.md, which never syncs.
        self.assertIn("Product facts v1", repo_state.seed_read("memory/01-product-facts.md"))
        self.assertIn("Product facts v1 comes from the intake alone", plan)
        self.assertIn("Product facts v2 for head_pmm", plan)
        self.assertIn("The canvas brief waits until it merges.", first[2])

    def test_idempotent(self):
        self.assertEqual(self.day0("--date", "2026-10-20").returncode, 0)
        first = snapshot(self.root)
        status = helpers.git(self.root, "status", "--porcelain").stdout
        p = self.day0()  # no --date: day0 comes from the enable list
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("write ", p.stdout.replace("unchanged", ""))
        self.assertNotIn("move ", p.stdout)
        self.assertEqual(p.stdout.count("skip "), 12)
        self.assertEqual(snapshot(self.root), first)
        self.assertEqual(helpers.git(self.root, "status", "--porcelain").stdout, status)

    def test_partly_moved_agents_are_skipped(self):
        helpers.git(self.root, "mv", "agents-dormant/cmo.md", ".claude/agents/cmo.md")
        p = self.day0("--date", "2026-10-20")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("skip cmo: already in .claude/agents/", p.stdout)
        self.assertEqual(p.stdout.count("move agents-dormant/"), 11)

    def test_invalid_intake_writes_nothing(self):
        cases = [
            dict(INTAKE_VALUES, launch_status=""),
            dict(INTAKE_VALUES, product_type="mobile app"),
            dict(INTAKE_VALUES, monthly_paid_budget_cap="1,500 dollars"),
            dict(INTAKE_VALUES, monthly_agent_budget_cap="0"),
            dict(INTAKE_VALUES, founder_hours_per_week="some"),
            dict(INTAKE_VALUES, existing_accounts_and_tools="ask founder@acme-mail.com"),
        ]
        for values in cases:
            helpers.write(self.root, "memory/00-intake.md", intake_text(values))
            before = snapshot(self.root)
            p = self.day0("--date", "2026-10-20")
            self.assertEqual(p.returncode, 1, values)
            self.assertIn("the intake is not complete", p.stderr)
            self.assertNotIn("acme-mail", p.stderr)
            self.assertEqual(snapshot(self.root), before)

    def test_zero_paid_cap_and_none_legal_are_valid(self):
        helpers.write(self.root, "memory/00-intake.md",
                      intake_text(dict(INTAKE_VALUES, monthly_paid_budget_cap="0", legal_constraints="none")))
        self.assertEqual(self.day0("--date", "2026-10-20", "--dry-run").returncode, 0)

    def test_blank_template_intake_fails(self):
        helpers.write(self.root, "memory/00-intake.md", intake_text(blank=True))
        p = self.day0("--dry-run")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stderr.count(" is empty"), 14)

    def test_every_product_type(self):
        for r in SPEC["rollout"]:
            pt = r["productType"]
            phase = r["phases"][0]
            with tempfile.TemporaryDirectory() as d:
                root = make_repo(d)
                helpers.write(root, "memory/00-intake.md", intake_text(dict(INTAKE_VALUES, product_type=pt)))
                p = run_script(root, "day0.sh", "--date", "2026-10-19")
                self.assertEqual(p.returncode, 0, p.stderr)
                with open(os.path.join(root, "plan/foundation.md")) as f:
                    plan = f.read()
                works = re.findall(r"^- Work: (.+)$", plan, re.M)
                self.assertEqual(len(works), 3, pt)
                self.assertTrue(all(w and w != "See the agent deliverables below." for w in works), pt)
                weeks = int(phase["weeks"].split("-")[1])
                kill = {2: "2026-11-02", 3: "2026-11-09"}[weeks]
                self.assertIn("Kill date: %s" % kill, plan, pt)
                self.assertIn("Phase: %s" % phase["name"], plan)
                n = 8 if pt == "B2B SaaS" else 4
                self.assertIn("Run the %d interviews" % n, plan, pt)
                with open(os.path.join(root, "memory/enable-list.yaml")) as f:
                    self.assertEqual(miniyaml.loads(f.read())["phase"], phase["name"])

    def test_missing_agent_file_fails_before_writing(self):
        os.remove(os.path.join(self.root, "agents-dormant", "head_pmm.md"))
        before = snapshot(self.root)
        p = self.day0("--date", "2026-10-20")
        self.assertEqual(p.returncode, 1)
        self.assertIn("head_pmm", p.stderr)
        self.assertEqual(snapshot(self.root), before)

    def test_default_day0_uses_the_run_zone(self):
        """D4: with no --date and no day0 yet, Day 0 is today in MKT_TZ (else UTC)."""
        from lib import runclock
        zone = "Pacific/Kiritimati"
        p = run_script(self.root, "day0.sh", "--dry-run", env=helpers.clean_env(MKT_TZ=zone))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("day0=%s " % runclock.today({"MKT_TZ": zone}).isoformat(), p.stdout)
        p = run_script(self.root, "day0.sh", "--dry-run", env=helpers.clean_env(MKT_TZ="Nowhere/Land"))
        self.assertEqual(p.returncode, 1)
        self.assertIn("MKT_TZ", p.stderr)

    def test_bad_date(self):
        p = self.day0("--date", "2026-13-40")
        self.assertEqual(p.returncode, 1)


if __name__ == "__main__":
    unittest.main()
