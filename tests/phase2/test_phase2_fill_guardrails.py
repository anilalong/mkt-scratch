"""scripts/fill_guardrails.sh and .py: guardrail thresholds from the two intake caps."""

import os
import re
import shutil
import sys
import tempfile
import unittest

from tests.phase2 import support

import fill_guardrails as fg  # noqa: E402  (scripts/ is on sys.path through support)
import route  # noqa: E402
from lib import miniyaml  # noqa: E402
from tests.repo_state import seed_intake, seed_read  # noqa: E402

SH = os.path.join(support.ROOT, "scripts", "fill_guardrails.sh")
PY = os.path.join(support.ROOT, "scripts", "fill_guardrails.py")
GUARDRAILS = os.path.join(support.ROOT, "guardrails.yaml")


def template():
    """The template's guardrails.yaml (the seed): a product's own file has its thresholds filled."""
    return seed_read("guardrails.yaml")


def live():
    with open(GUARDRAILS, encoding="utf-8") as f:
        return f.read()


class Formulas(unittest.TestCase):
    def test_the_design_example_caps(self):
        plan = fg.plan_rows(1500, 400)
        self.assertEqual(sorted(plan), sorted(fg.CAP_ROWS))
        self.assertEqual(plan["g03"][0], "59.21")       # 1.2 x 1500 / 30.4 = 59.2105
        self.assertEqual(plan["g04"][0], "1350.00")     # 0.9 x 1500
        self.assertEqual(plan["g22"][0], "138.57")      # 1.5 x 400 / 4.33 = 138.568
        for rid in ("g01", "g02", "g27"):
            self.assertEqual(plan[rid][0], "needs: memory/07 payback-proxy cap")
        self.assertIn("1500 / 30.4 = 49.34 USD per day", plan["g03"][1][0])
        self.assertIn("400 / 4.33 = 92.38 USD per week", plan["g22"][1][0])
        self.assertEqual(len(plan["g04"][1]), 2)
        self.assertIn("learning budget ceiling = one month of the paid cap = 1500 USD", plan["g04"][1][1])

    def test_a_zero_paid_cap(self):
        plan = fg.plan_rows(0, 50)
        self.assertEqual((plan["g03"][0], plan["g04"][0]), ("0.00", "0.00"))
        self.assertIn("any paid spend trips it", plan["g03"][1][0])
        self.assertEqual(plan["g22"][0], "17.32")       # 1.5 x 50 / 4.33 = 17.321

    def test_rounding_is_half_up(self):
        # 1.2 x 38 / 30.4 = 1.5 exactly; 0.9 x 5 = 4.5; 1.5 x 4.33 / 4.33 = 1.5
        plan = fg.plan_rows(38, 4)
        self.assertEqual(plan["g03"][0], "1.50")
        self.assertEqual(fg._usd("0.005"), "0.01")
        self.assertEqual(fg._usd("2.675"), "2.68")

    def test_every_row_whose_trigger_names_a_cap_or_budget_is_decided(self):
        rows = miniyaml.loads(template())["rows"]
        named = [r["id"] for r in rows if re.search(r"\bcap\b|budget", r["trigger"])]
        self.assertEqual(named, list(fg.CAP_ROWS))
        numeric = [r["id"] for r in rows if r["kind"] == "numeric"]
        self.assertEqual(len(numeric), 25)
        self.assertEqual([r["id"] for r in rows if r["kind"] == "text"], list(fg.TEXT_ROWS))


class Apply(unittest.TestCase):
    def setUp(self):
        self.old = template()
        self.plan = fg.plan_rows(1500, 400)
        self.new, self.changes = fg.apply(self.old, self.plan)

    def test_only_the_planned_thresholds_change(self):
        old = miniyaml.loads(self.old)
        new = miniyaml.loads(self.new)
        self.assertEqual(new["router"], old["router"])
        self.assertEqual(new["expected"], old["expected"])
        for o, n in zip(old["rows"], new["rows"]):
            with self.subTest(row=o["id"]):
                if o["id"] in self.plan:
                    self.assertEqual(n["threshold"], self.plan[o["id"]][0])
                    self.assertEqual(dict(n, threshold=""), o)
                else:
                    self.assertEqual(n, o)
        self.assertEqual(sorted(c[0] for c in self.changes), sorted(fg.CAP_ROWS))

    def test_numeric_rows_stay_inactive_and_text_rows_untouched(self):
        rows = miniyaml.loads(self.new)["rows"]
        for r in rows:
            if r["id"] in fg.TEXT_ROWS:
                self.assertEqual((r["kind"], r["active"], r["threshold"]), ("text", "yes", ""))
            else:
                self.assertEqual(r["active"], "no")

    def test_the_line_diff_is_thresholds_and_marker_comments(self):
        old_lines = self.old.split("\n")
        new_lines = self.new.split("\n")
        markers = [l for l in new_lines if l.lstrip().startswith(fg.MARKER)]
        self.assertEqual(len(markers), 7)
        rest = [l for l in new_lines if not l.lstrip().startswith(fg.MARKER)]
        self.assertEqual(len(rest), len(old_lines))
        diff = [(a, b) for a, b in zip(old_lines, rest) if a != b]
        self.assertEqual(len(diff), 6)
        for a, b in diff:
            self.assertEqual(a, '    threshold: ""')
            self.assertTrue(b.startswith('    threshold: "'))

    def test_each_comment_sits_right_above_its_row(self):
        lines = self.new.split("\n")
        for rid in fg.CAP_ROWS:
            i = lines.index("  - id: %s" % rid)
            with self.subTest(row=rid):
                self.assertTrue(lines[i - 1].startswith("  %s %s: " % (fg.MARKER, rid)))
        i = lines.index("  - id: g04")
        self.assertTrue(lines[i - 2].startswith("  %s g04: 90%% of the monthly paid cap" % fg.MARKER))

    def test_idempotent(self):
        again, changes = fg.apply(self.new, self.plan)
        self.assertEqual(again, self.new)
        self.assertEqual(changes, [])

    def test_a_new_cap_replaces_values_and_comments(self):
        newer, changes = fg.apply(self.new, fg.plan_rows(3000, 400))
        self.assertEqual(sorted(c[0] for c in changes), ["g03", "g04"])
        self.assertEqual(len([l for l in newer.split("\n") if fg.MARKER in l]), 7)
        self.assertIn('    threshold: "118.42"', newer)     # 1.2 x 3000 / 30.4
        self.assertNotIn("1500 / 30.4", newer)

    def test_the_router_and_the_control_check_read_it(self):
        d = tempfile.mkdtemp(prefix="mkt-guard-")
        try:
            p = os.path.join(d, "guardrails.yaml")
            with open(p, "w", encoding="utf-8") as f:
                f.write(self.new)
            th, notes = route.load_thresholds(p)
            self.assertEqual((th, notes), (route.DEFAULTS, []))
            self.assertIsInstance(miniyaml.load(p), dict)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_refuses_a_file_that_is_not_the_29_rows(self):
        broken = self.old.replace("  - id: g29", "  - id: g30")
        with self.assertRaises(fg.FillError):
            fg.apply(broken, self.plan)
        with self.assertRaises(fg.FillError):
            fg.apply("rows: [\n", self.plan)
        kind = self.old.replace("    kind: text\n    active: yes\n    threshold: \"\"\n    sla: \"2 hours\"",
                                "    kind: numeric\n    active: yes\n    threshold: \"\"\n    sla: \"2 hours\"")
        self.assertNotEqual(kind, self.old)
        with self.assertRaises(fg.FillError):
            fg.apply(kind, self.plan)


class Cli(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="mkt-fill-")
        self.guard = os.path.join(self.dir, "guardrails.yaml")
        with open(self.guard, "w", encoding="utf-8") as f:
            f.write(template())
        self.intake = os.path.join(self.dir, "00-intake.md")
        self.write_intake(support.intake())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write_intake(self, text):
        with open(self.intake, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self):
        with open(self.guard, encoding="utf-8") as f:
            return f.read()

    def run_cli(self, *args, **env):
        return support.run(["bash", SH, "--guardrails", self.guard, "--intake", self.intake] + list(args),
                           env=support.clean_env(**env))

    def test_dry_run_writes_nothing(self):
        code, out, err = self.run_cli("--dry-run")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(), template())
        self.assertIn('g03 threshold: "" -> "59.21"', out)
        self.assertIn("dry run", out)
        self.assertIn("nothing written", out)

    def test_writes_then_changes_nothing(self):
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assertIn("wrote", out)
        first = self.read()
        self.assertEqual(first, fg.apply(template(), fg.plan_rows(1500, 400))[0])
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assertIn("no change", out)
        self.assertEqual(self.read(), first)

    def test_the_summary_names_every_row_decision(self):
        code, out, _ = self.run_cli("--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("intake caps: paid 1500 USD a month, agent 400 USD a month.", out)
        self.assertIn('g22 threshold: "" -> "138.57"', out)
        self.assertIn('g27 threshold: "" -> "needs: memory/07 payback-proxy cap"', out)
        self.assertIn("learning budget ceiling: 1500 USD", out)
        self.assertIn("(19 numeric rows)", out)
        self.assertIn("text rows g17, g23, g25, g26: untouched", out)

    def test_refuses_the_blank_template_intake(self):
        with open(os.path.join(support.ROOT, "memory", "00-intake.md"), encoding="utf-8") as f:
            self.write_intake(seed_intake(f.read()))   # the blank seed, also in a product past Day 0
        code, out, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("not complete", err)
        self.assertIn("monthly_paid_budget_cap (empty)", err)
        self.assertEqual(self.read(), template())

    def test_refuses_an_invalid_cap_without_printing_values(self):
        self.write_intake(support.intake(paid="1,500"))
        code, _out, err = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("monthly_paid_budget_cap (invalid)", err)
        self.assertNotIn("1,500", err)
        self.assertEqual(self.read(), template())

    def test_a_broken_guardrails_file_is_exit_2_and_unchanged(self):
        with open(self.guard, "w", encoding="utf-8") as f:
            f.write(template().replace("  - id: g29", "  - id: g30"))
        before = self.read()
        code, _out, err = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("29 rows", err)
        self.assertEqual(self.read(), before)

    def test_keeps_the_file_mode(self):
        os.chmod(self.guard, 0o640)
        code, _out, _err = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(os.stat(self.guard).st_mode & 0o777, 0o640)
        self.assertFalse(os.path.exists(self.guard + ".tmp"))

    def test_owner_tool_refuses_under_a_role(self):
        for env in ({"ROLE": "doer"}, {"ROLE": "control"}, {"CLAUDE_CODE_REMOTE": "true"}, {"GITHUB_ACTIONS": "true"}):
            for argv in (["bash", SH], [sys.executable, PY]):
                with self.subTest(env=env, script=argv[-1]):
                    code, out, err = support.run(argv + ["--guardrails", self.guard, "--intake", self.intake],
                                                 env=support.clean_env(**env))
                    self.assertEqual(code, 2)
                    self.assertEqual(out, "")
                    self.assertIn("owner tool", err)
                    self.assertEqual(self.read(), template())

    def test_the_repository_files_by_default_and_the_template_is_refused(self):
        # The template's own intake is blank, so the default run refuses and writes nothing.
        before = live()
        code, _out, err = support.run(["bash", SH, "--dry-run"], env=support.clean_env())
        with open(os.path.join(support.ROOT, "memory", "00-intake.md"), encoding="utf-8") as f:
            blank = 'monthly_paid_budget_cap: ""' in f.read()
        if blank:
            self.assertEqual(code, 1)
            self.assertIn("not complete", err)
        self.assertEqual(live(), before)

    def test_executable_with_a_shebang(self):
        for p in (SH, PY):
            self.assertTrue(os.access(p, os.X_OK), p)
            with open(p, encoding="utf-8") as f:
                self.assertTrue(f.readline().startswith("#!"))


if __name__ == "__main__":
    unittest.main()
