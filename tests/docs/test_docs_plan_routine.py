"""docs/CONTRACTS.md section 29.5 says what the code does (build package 3.2, COMPAT.md item 248): the
routine `plan`, the two forms of the plan skill, the branch names, the heartbeat row."""

import os
import re
import unittest

from tests.docs import docs_util as du

from control import classify, heartbeat  # noqa: E402  (docs_util puts scripts/ on sys.path)
from lib import miniyaml, pack, paths  # noqa: E402

SECTION = "29. Mandate and delegated approval"


def flat(text):
    return re.sub(r"\s+", " ", text)


class PlanRoutineContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = du.read("docs/CONTRACTS.md")
        cls.secs, _ = du.sections(cls.text)
        m = re.search(r"^### 29\.5 The plan routine\n(.*)\Z", cls.secs[SECTION], re.M | re.S)
        cls.part = m.group(1)
        cls.flat = flat(cls.part)
        cls.pack = pack.active()
        cls.skill = du.read(".claude/skills/plan/SKILL.md")

    def test_the_routine(self):
        r = self.pack.routine("plan")
        self.assertIn("`pack.json` has the routine `plan`: prompt `%s`, schedule `%s` (Monday 07:17 local, one hour "
                      "after Sense and one hour before the review), main role `%s`, with a lock, in the doer "
                      "environment." % (r["prompt"], r["schedule"], r["main_role"]), self.flat)
        self.assertEqual((r["lock"], r["environment"]), (True, "doer"))
        by_name = dict((x["name"], x["schedule"]) for x in self.pack.routines)
        self.assertEqual((by_name["sense"], by_name["plan"], by_name["review"]),
                         ("17 6 * * 1", "17 7 * * 1", "17 8 * * 1"))
        self.assertIn("Its card id is `plan-<YYYY-MM-DD>`.", self.flat)
        self.assertTrue(self.pack.card_id_re.match("plan-2026-12-28"))
        self.assertIn("plan", self.pack.lock_routines)
        self.assertIn("nothing in the template starts it", self.flat)
        self.assertIn("you still approve it: the plan pull request waits for your merge", self.flat)
        sec26 = flat(self.secs["26. Packs"])
        self.assertIn("| sense, make, plan, review, retro, talk-office, talk-marketing, smoke (`main_role` "
                      "head_analytics, chief_of_staff, cmo, chief_of_staff, cmo, chief_of_staff, cmo, chief_of_staff;",
                      sec26)
        self.assertEqual([x["main_role"] for x in self.pack.routines],
                         ["head_analytics", "chief_of_staff", "cmo", "chief_of_staff", "cmo", "chief_of_staff", "cmo",
                          "chief_of_staff"])

    def test_the_two_forms(self):
        rows = dict((r[0], r[1:]) for r in du.table_rows(self.part) if len(r) == 3 and r[0])   # not the header
        self.assertEqual(rows["Branch"], ["`claude/plan/<date>/plan`", "`claude/plan/<date>/owner`"])
        self.assertEqual(rows["Started by"][0], "the Plan routine, `%s`" % self.pack.routine("plan")["prompt"])
        self.assertIn("`scripts/lock.sh plan <date>`", rows["Lock"][0])
        self.assertEqual(rows["Lock"][1], "none")
        self.assertEqual(rows["Questions"][0], "None. It waits for no answer")
        self.assertEqual(sorted(rows), sorted([
            "Started by", "Branch", "Lock", "A week that has its plan", "Questions",
            "A held brief (`close-briefs`)", "`scripts/wake.sh` refuses", "A denied or failed command"]))
        self.assertIn("The word `routine` is the routine form; anything else is the owner form", self.flat)
        self.assertIn("The skill is no longer closed to the model (`disable-model-invocation`)", self.flat)
        self.assertNotIn("disable-model-invocation", self.skill)
        for needle in ("claude/plan/DATE/plan", "claude/plan/DATE/owner", "scripts/lock.sh plan DATE",
                       "cards/plan-DATE.md", "--label plan"):
            self.assertIn(needle, self.skill)
        self.assertIn("the result card `cards/plan-<date>.md` (agent `cmo`, tier T2 or higher, never lower)", self.flat)

    def test_the_branch_names(self):
        self.assertIn("`plan` for the routine, `owner` for your session (`lib.paths.PLAN_BRANCH_LEAVES`)", self.flat)
        self.assertEqual(paths.PLAN_BRANCH_LEAVES, ("plan", "owner"))
        for leaf in paths.PLAN_BRANCH_LEAVES:
            self.assertEqual(classify.branch_kind("claude/plan/2026-12-28/" + leaf), ("plan", "plan"))
        self.assertEqual(classify.branch_kind("claude/plan/2026-12-28"), ("plan", "plan"))
        self.assertEqual(classify.branch_kind("claude/plan/2026-12-28/lock"), (None, None))
        self.assertIn("The work class `plan` (29.4) takes the two new names and the old one.", self.flat)
        sec4 = self.secs["4. Branches, idempotency and locks"]
        self.assertIn("| `claude/plan/<YYYY-MM-DD>/plan` | The plan PR of the Plan routine (section 29.5). |", sec4)
        self.assertIn("| `claude/plan/<YYYY-MM-DD>/owner` | The plan PR of your own `/plan` session.", sec4)
        self.assertNotIn("| `claude/plan/<YYYY-MM-DD>` |", sec4)
        self.assertIn("`<routine>` is one of `sense`, `make`, `plan`, `review`, `retro`, `smoke`, `rerun`", sec4)
        self.assertIn("accepts the six routines of the pack that take a lock only", sec4)
        self.assertEqual(len(self.pack.lock_routines), 6)
        # Every rule that names a plan branch reads the prefix.
        self.assertEqual(paths.AGENT_RENAME_BRANCHES, ("plan/", "intake/"))

    def test_a_week_has_one_plan(self):
        for needle in ("the routine form runs `scripts/card.sh prs --since <Monday> --label plan`",
                       "a card `plan-<date>` with the status `duplicate` on `claude/plan/<date>/duplicate-<time>`, "
                       "and no pull request",
                       "A plan pull request you closed does not count.",
                       "A second run on the same date is a duplicate by the lock rule"):
            with self.subTest(needle=needle[:50]):
                self.assertIn(needle, self.flat)

    def test_the_heartbeat_row(self):
        rows = miniyaml.loads(du.read("guardrails.yaml"))["expected"]
        row = [r for r in rows if r["name"] == "plan"]
        self.assertEqual(row, [{"name": "plan", "branch_prefix": "claude/plan/", "days": "mon",
                                "expected_by_local": "09:00", "switch": "MKT_PLAN_ENABLED"}])
        self.assertIn("`guardrails.yaml` has an `expected:` row `plan` (branch prefix `claude/plan/`, `days: mon`, "
                      "`expected_by_local: \"09:00\"`) with the key `switch: MKT_PLAN_ENABLED`", self.flat)
        self.assertIn("| `MKT_PLAN_ENABLED` | variable, no default; exactly `true` makes the heartbeat count the "
                      "`plan` row of `expected:` |", self.text)
        self.assertIn("      MKT_PLAN_ENABLED: ${{ vars.MKT_PLAN_ENABLED }}\n",
                      du.read(".github/workflows/heartbeat.yml"))
        self.assertIn("plan", heartbeat.ROUTINES)
        self.assertEqual(sorted(heartbeat.ROUTINES), sorted(self.pack.lock_routines))
        self.assertIn("The heartbeat counts the runs of `plan` toward the daily run ceiling.", self.flat)
        self.assertIn("one from your own session counts", self.flat)

    def test_what_is_not_changed(self):
        self.assertIn("while the plan pull request is open, the review says `Not planned yet.` under Next week",
                      self.flat)
        self.assertIn("`Not planned yet.` when the plan is not on main", du.read(".claude/skills/make/SKILL.md"))
        self.assertIn("The agent file of `cmo` still names `/plan` and a `claude/plan/<YYYY-MM-DD>` branch", self.flat)
        self.assertIn("only in /plan, on a claude/plan/<YYYY-MM-DD> branch", du.read("scripts/export_agents.py"))


class PlanRoutineOwnerDocsTest(unittest.TestCase):
    def test_the_compat_item_names_tests_that_exist(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("248. ")]
        self.assertEqual(len(items), 1)
        item = items[0]
        for needle in ("owner branch `owner/aw-3-2-plan-routine`", "build package 3.2", "row D91",
                       "`runbooks/plan-routine.md`", "Fifteen readings."):
            self.assertIn(needle, item)
        self.assertEqual(re.findall(r" \(([a-o])\) \*\*", item), list("abcdefghijklmno"))
        tests = sorted(set(re.findall(r"`(tests/[a-z0-9_/]+\.py)`", item)))
        self.assertGreaterEqual(len(tests), 7)
        for rel in tests:
            with self.subTest(test=rel):
                self.assertTrue(os.path.isfile(du.path(rel)), rel)

    def test_the_runbook(self):
        text = du.read("runbooks/plan-routine.md")
        r = pack.active().routine("plan")
        self.assertIn("| `mkt-<product> Plan` | `%s` | Monday 07:17 | `%s` |" % (r["prompt"], r["schedule"]), text)
        for needle in ("`MKT_PLAN_ENABLED` to `true`", "row D91", "`claude/plan/<date>/plan`",
                       "`claude/plan/<date>/owner`", "page: missing run plan <date>", "`cards/plan-<date>.md`",
                       "`scripts/card.sh directives` must print `count=0`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        self.assertIn("| [plan-routine.md](plan-routine.md) | R3 |", du.read("runbooks/README.md"))

    def test_claude_md(self):
        claude = du.read("CLAUDE.md")
        self.assertIn("| 2 | Diagnose | cmo | Plan routine, Monday 07:17 local, `Run /plan routine`; or the owner's "
                      "own cloud session, `/plan` |", claude)
        self.assertIn("the Sense, Make, Plan, Review and Retro routines and the owner's own `/plan` session", claude)


if __name__ == "__main__":
    unittest.main()
