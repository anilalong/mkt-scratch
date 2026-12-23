import re
import os
import unittest

from tests.checks import gitrepo
from tests.checks.gitrepo import DATE, GOOD_INTAKE, TempRepo, day0_changes, intake_text
from tests.repo_state import IN_PRODUCT, seed_intake  # noqa: E402

CHECK = "intake-check"
INTAKE_BRANCH = "claude/intake/" + DATE


def tearDownModule():
    TempRepo.cleanup_template()


class IntakeCheckTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.repo.branch(INTAKE_BRANCH)

    def tearDown(self):
        self.repo.close()

    def run_check(self, ref=INTAKE_BRANCH):
        return self.repo.run_check(CHECK, ref, now=DATE)

    def commit_intake(self, values=None, **kw):
        v = dict(GOOD_INTAKE)
        v.update(values or {})
        self.repo.write("memory/00-intake.md", intake_text(v, **kw))
        self.repo.commit("intake")

    def test_not_applicable_when_intake_unchanged(self):
        self.repo.write("drafts/a.md", "draft\n")
        self.repo.commit()
        code, out, summary = self.run_check()
        self.assertEqual(code, 0, out)
        self.assertIn("not applicable", out)
        self.assertIn("Not applicable", summary)

    def test_complete_intake_passes(self):
        self.commit_intake()
        code, out, summary = self.run_check()
        self.assertEqual(code, 0, out)
        self.assertIn("pass", out)
        self.assertIn("Pass", summary)

    def test_runs_on_owner_branch_too(self):
        self.repo.checkout("main")
        self.repo.branch("owner-fix")
        self.commit_intake({"monthly_agent_budget_cap": ""})
        code, out, _ = self.run_check(ref="owner-fix")
        self.assertEqual(code, 1, out)

    def test_empty_field_fails_and_never_prints_values(self):
        self.commit_intake({"launch_status": "", "platforms": "SecretPlatformValue42"})
        code, out, summary = self.run_check()
        self.assertEqual(code, 1, out)
        self.assertIn("launch_status", out)
        self.assertNotIn("SecretPlatformValue42", out + summary)
        self.assertNotIn("User exports a finished file", out + summary)

    def test_template_intake_fails_on_all_fields(self):
        self.repo.write("memory/00-intake.md",
                        intake_text(dict((k, "") for k in gitrepo.INTAKE_FIELDS)) + "More notes.\n")
        self.repo.commit()
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        for k in gitrepo.INTAKE_FIELDS:
            self.assertIn(k, out)

    def test_personal_data_in_a_value_fails(self):
        self.commit_intake({"existing_accounts_and_tools": "PostHog (owner jane.doe@acme-corp.io)"})
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("FAIL pii existing_accounts_and_tools", out)
        self.assertNotIn("jane.doe", out)

    def test_missing_and_unknown_fields_fail(self):
        self.commit_intake(drop=("target_markets",), extra={"favourite_colour": "blue"})
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("missing target_markets", out)
        self.assertIn("unknown-field favourite_colour", out)
        self.assertNotIn("blue", out)

    def test_product_type_must_be_exact(self):
        for bad in ("mobile app", "Mobile App", "SaaS", "Mobile app, B2B SaaS"):
            self.commit_intake({"product_type": bad})
            code, out, _ = self.run_check()
            self.assertEqual(code, 1, bad)
            self.assertIn("invalid product_type", out)

    def test_every_product_type_passes(self):
        for pt in ("Free online tool", "Mobile app", "Prosumer SaaS", "B2B SaaS"):
            self.commit_intake({"product_type": pt})
            code, out, _ = self.run_check()
            self.assertEqual(code, 0, pt + out)

    def test_caps(self):
        cases = [
            ({"monthly_paid_budget_cap": "-1"}, "monthly_paid_budget_cap"),
            ({"monthly_paid_budget_cap": "1,500"}, "monthly_paid_budget_cap"),
            ({"monthly_paid_budget_cap": "1500 dollars"}, "monthly_paid_budget_cap"),
            ({"monthly_paid_budget_cap": "12.5"}, "monthly_paid_budget_cap"),
            ({"monthly_agent_budget_cap": "0"}, "monthly_agent_budget_cap"),
            ({"monthly_agent_budget_cap": "abc"}, "monthly_agent_budget_cap"),
            ({"founder_hours_per_week": "0"}, "founder_hours_per_week"),
            ({"founder_hours_per_week": "many"}, "founder_hours_per_week"),
            ({"founder_hours_per_week": "-3"}, "founder_hours_per_week"),
        ]
        for values, field in cases:
            self.commit_intake(values)
            code, out, _ = self.run_check()
            self.assertEqual(code, 1, values)
            self.assertIn("invalid " + field, out)

    def test_the_payments_fields(self):
        # CONTRACTS.md section 14: payments_tool is none or a slug, payments_pull yes or no, and yes needs a tool.
        bad = [
            ({"payments_tool": "Stripe"}, "payments_tool"),
            ({"payments_tool": "stripe.com"}, "payments_tool"),
            ({"payments_tool": "app store"}, "payments_tool"),
            ({"payments_tool": "x" * 40}, "payments_tool"),
            ({"payments_pull": "maybe"}, "payments_pull"),
            ({"payments_pull": "true"}, "payments_pull"),
            ({"payments_tool": "none", "payments_pull": "yes"}, "payments_pull"),
        ]
        for values, field in bad:
            self.commit_intake(values)
            code, out, _ = self.run_check()
            self.assertEqual(code, 1, values)
            self.assertIn("invalid " + field, out)
        self.commit_intake({"payments_tool": "", "payments_pull": ""})
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("empty payments_tool", out)
        self.assertIn("empty payments_pull", out)
        for values in ({"payments_tool": "none", "payments_pull": "no"}, {"payments_tool": "stripe", "payments_pull": "yes"},
                       {"payments_tool": "app_store", "payments_pull": "no"},
                       {"payments_tool": "revenuecat", "payments_pull": "yes"}):
            self.commit_intake(values)
            code, out, _ = self.run_check()
            self.assertEqual(code, 0, "%s %s" % (values, out))

    def test_an_intake_written_before_the_payments_fields_stays_valid(self):
        # A product that ran its Day 0 before release R2 holds 12 fields. A missing optional field is no
        # failure; a missing field of the first twelve still is.
        self.commit_intake(drop=gitrepo.OPTIONAL_INTAKE_FIELDS)
        code, out, _ = self.run_check()
        self.assertEqual(code, 0, out)
        self.commit_intake(drop=("payments_pull",))
        self.assertEqual(self.run_check()[0], 0)
        self.commit_intake({"payments_pull": "yes"}, drop=("payments_tool",))
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("invalid payments_pull", out)
        self.commit_intake(drop=("legal_constraints",) + gitrepo.OPTIONAL_INTAKE_FIELDS)
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("missing legal_constraints", out)

    def test_payments_reads_the_two_fields(self):
        from lib import intake
        self.assertEqual(intake.OPTIONAL_FIELDS, gitrepo.OPTIONAL_INTAKE_FIELDS)
        self.assertEqual(intake.payments({"payments_tool": "stripe", "payments_pull": "yes"}), ("stripe", True))
        self.assertEqual(intake.payments({"payments_tool": "stripe", "payments_pull": "no"}), ("stripe", False))
        self.assertEqual(intake.payments({"payments_tool": "stripe"}), ("stripe", False))
        self.assertEqual(intake.payments({"payments_tool": "none", "payments_pull": "no"}), (None, False))
        self.assertEqual(intake.payments({}), (None, False))
        self.assertEqual(intake.payments(None), (None, False))

    def test_valid_number_forms(self):
        for values in ({"monthly_paid_budget_cap": "0"}, {"monthly_agent_budget_cap": "1"},
                       {"founder_hours_per_week": "4.5"},
                       {"founder_hours_per_week": "5 approval hours; 6 build hours"},
                       {"legal_constraints": "none"}):
            self.commit_intake(values)
            code, out, _ = self.run_check()
            self.assertEqual(code, 0, "%s %s" % (values, out))

    def test_no_front_matter_fails(self):
        self.repo.write("memory/00-intake.md", "product_type: Mobile app\n")
        self.repo.commit()
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("frontmatter", out)

    def test_unparseable_front_matter_fails_without_values(self):
        self.repo.write("memory/00-intake.md", "---\nproduct_type: [SecretList, x]\n---\n")
        self.repo.commit()
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("frontmatter", out)
        self.assertNotIn("SecretList", out)

    def test_deleted_intake_fails(self):
        self.repo.rm("memory/00-intake.md")
        self.repo.commit()
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("missing-file", out)

    def test_day0_pr_with_foundation_agents_passes(self):
        day0_changes(self.repo, product_type="B2B SaaS")
        self.repo.commit("day 0")
        code, out, _ = self.run_check()
        self.assertEqual(code, 0, out)

    def test_day0_pr_with_missing_agent_fails(self):
        agents = gitrepo.spec.foundation_agents("Free online tool", gitrepo.ROOT)[:-1]
        day0_changes(self.repo, agents=agents)
        self.repo.commit("day 0")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("agents", out)
        self.assertIn("agent_evaluator", out)

    def test_day0_pr_with_extra_agent_fails(self):
        agents = gitrepo.spec.foundation_agents("Free online tool", gitrepo.ROOT) + ["head_organic"]
        day0_changes(self.repo, agents=agents)
        self.repo.commit("day 0")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("head_organic", out)

    def test_day0_pr_with_invalid_product_type_cannot_check_agents(self):
        day0_changes(self.repo)
        self.commit_intake({"product_type": "Game"})
        code, out, _ = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("invalid product_type", out)
        self.assertIn("agents", out)

    def test_missing_env_is_an_error(self):
        self.commit_intake()
        env = {"BASE_SHA": "0" * 40}
        code, out, _ = self.repo.run_check(CHECK, INTAKE_BRANCH, extra_env=env)
        self.assertEqual(code, 2, out)
        self.assertIn("error", out)


class RealTemplateIntakeTest(unittest.TestCase):
    """The shipped memory/00-intake.md parses: every field is present and empty (in a product past
    Day 0: its blank seed fails every field as empty, and the filled file passes)."""

    def test_shipped_template_parses(self):
        path = os.path.join(gitrepo.ROOT, "memory", "00-intake.md")
        if not os.path.isfile(path):
            self.skipTest("memory/00-intake.md is not in the template yet")
        import importlib.util
        spec_ = importlib.util.spec_from_file_location(
            "intake_check", os.path.join(gitrepo.CHECKS, "intake-check.py"))
        mod = importlib.util.module_from_spec(spec_)
        spec_.loader.exec_module(mod)
        from checks import common
        report = common.Report("intake-check")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        mod.check_fields(seed_intake(text), report)
        rules = set(r for r, _s, _d in report.failures)
        self.assertEqual(rules, {"empty"})
        # The template's form holds the 12 required fields: the skill adds the two optional lines on
        # Day 0, so a product's file may hold them too.
        required = [k for k in gitrepo.INTAKE_FIELDS if k not in gitrepo.OPTIONAL_INTAKE_FIELDS]
        present = [k for k in gitrepo.INTAKE_FIELDS if re.search(r"(?m)^%s: " % re.escape(k), text)]
        self.assertLessEqual(set(required), set(present))
        if not IN_PRODUCT:
            self.assertEqual(present, required)
        self.assertEqual(sorted(s for _r, s, _d in report.failures), sorted(present))
        if IN_PRODUCT:   # the product's own intake, as its intake PR merged it
            filled = common.Report("intake-check")
            mod.check_fields(text, filled)
            self.assertEqual(filled.failures, [])


if __name__ == "__main__":
    unittest.main()
