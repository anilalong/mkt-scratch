"""The required check `mandate-check` (docs/CONTRACTS.md section 29.2, build package 3.3, COMPAT.md
item 245): the mandate holds its form and its limits, and only the owner changes it.

Done when (the build plan): a mandate over an intake cap fails the check.

- the check applies to a change of the mandate and of each file its limits are read from;
- every rule of the loader is a rule of the check, and no message holds a value of the file;
- the owner rules: an owner branch of this repository, the owner's pull request, the owner's commits,
  read through the API; whatever cannot be read fails;
- the files are read at the head, the spec too.
"""

import json
import os
import sys
import unittest

from tests.checks import gitrepo
from tests.checks.gitrepo import GOOD_INTAKE, ROOT, TempRepo, intake_text
from tests.control_lib.fakes import FakeGh
from tests.repo_state import seed_read

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import mandate  # noqa: E402

CHECK = "mandate-check"
SLUG = FakeGh.SLUG              # acme/mkt: the repository owner is `acme`
OWNER = "acme"
NUMBER = "7"
OWNER_BRANCH = "owner/mandate"
DEPARTMENTS = ["office", "marketing", "finance"]


def tearDownModule():
    TempRepo.cleanup_template()


def root_text(rel):
    with open(os.path.join(ROOT, *rel.split("/")), encoding="utf-8") as f:
        return f.read()


def mandate_text(*settings):
    data = mandate.apply_settings(mandate.default_data(DEPARTMENTS), [mandate.parse_setting(s) for s in settings])
    return mandate.render(data)


def commit_row(sha, author=OWNER, committer=OWNER):
    def person(login):
        return None if login is None else {"login": login}
    return {"sha": sha, "author": person(author), "committer": person(committer), "commit": {"message": "x"}}


class MandateCheckCase(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.addCleanup(self.repo.close)
        self.repo.write("design/spec.json", root_text("design/spec.json"))
        # The template's mandate and lane registry: a product owns its copies (tests/repo_state.py).
        self.repo.write("policy/mandate.yaml", seed_read("policy/mandate.yaml"))
        self.repo.write("policy/lanes.yaml", seed_read("policy/lanes.yaml"))
        gitrepo.merged_state(self.repo)         # a complete intake: paid cap 0, agent cap 400
        self.fake = FakeGh()
        self.fake.__enter__()
        self.addCleanup(self.fake.__exit__, None, None, None)

    def branch(self, name, files=None, delete=()):
        self.repo.git("checkout", "-q", "-B", name, "main")     # a second pull request may reuse the name
        for rel, text in (files or {}).items():
            self.repo.write(rel, text)
        for rel in delete:
            self.repo.rm(rel)
        return self.repo.commit("change")

    def routes(self, shas=None, user=OWNER, head=None, full_name=SLUG, count=None, rows=None):
        shas = shas if shas is not None else [self.repo.sha()]
        rows = rows if rows is not None else [commit_row(s) for s in shas]
        pr = {"number": int(NUMBER), "user": {"login": user}, "commits": len(rows) if count is None else count,
              "head": {"sha": head or self.repo.sha(), "repo": {"full_name": full_name}}}
        return [{"method": "GET", "path": "repos/%s/pulls/%s" % (SLUG, NUMBER), "body": pr},
                {"method": "GET", "path": "repos/%s/pulls/%s/commits" % (SLUG, NUMBER), "pages": [rows]}]

    def run_check(self, ref, routes=None, **env):
        self.fake.set(routes if routes is not None else [])
        extra = {"GITHUB_REPOSITORY": SLUG, "PR_NUMBER": NUMBER, "MKT_OWNER_LOGIN": "", "MKT_REPO_SLUG": ""}
        extra.update(self.fake.vars())
        extra.update(env)
        return self.repo.run_check(CHECK, ref, extra_env=extra)

    def owner_pr(self, *settings, **kw):
        self.branch(OWNER_BRANCH, {"policy/mandate.yaml": mandate_text(*settings)})
        return self.run_check(OWNER_BRANCH, self.routes(), **kw)

    def assertFails(self, result, *rules):
        code, out, summary = result
        self.assertEqual(code, 1, out)
        for rule in rules:
            self.assertIn("FAIL %s " % rule, out)
        return out


class AppliesTest(MandateCheckCase):
    def test_not_applicable_to_other_pull_requests(self):
        self.branch("claude/make/2026-10-20/B-2026w43-01", {"drafts/a.md": "draft\n"})
        code, out, summary = self.run_check("claude/make/2026-10-20/B-2026w43-01")
        self.assertEqual(code, 0, out)
        self.assertIn("not applicable", out)
        self.assertEqual(self.fake.calls(), [])

    def test_the_template_mandate_passes_with_a_blank_intake(self):
        """The template itself: no cap, no product type, and a mandate that sets no number."""
        blank = intake_text(dict((k, "") for k in gitrepo.INTAKE_FIELDS))
        self.branch("owner/blank", {"memory/00-intake.md": blank, "policy/lanes.yaml": "schema: 1\nlanes: []\n"})
        code, out, summary = self.run_check("owner/blank")
        self.assertEqual(code, 0, out)
        self.assertIn("the mandate holds its form and its limits", out)

    def test_an_intake_change_is_checked_against_the_mandate_without_the_owner_rules(self):
        values = dict(GOOD_INTAKE, monthly_agent_budget_cap="500")
        self.branch("claude/intake/2026-10-20", {"memory/00-intake.md": intake_text(values)})
        code, out, summary = self.run_check("claude/intake/2026-10-20")
        self.assertEqual(code, 0, out)
        self.assertIn("the owner rules do not apply", out)
        self.assertIn("3 department(s), mode A", out)
        self.assertEqual(self.fake.calls(), [], "no API call when the mandate itself is not changed")

    def test_lowering_an_intake_cap_under_an_envelope_fails(self):
        self.repo.checkout("main")
        self.repo.write("policy/mandate.yaml", mandate_text("departments.marketing.agent_usd = 300"))
        self.repo.commit("owner merged an envelope")
        values = dict(GOOD_INTAKE, monthly_agent_budget_cap="299")
        self.branch("claude/intake/2026-10-21", {"memory/00-intake.md": intake_text(values)})
        self.assertFails(self.run_check("claude/intake/2026-10-21"), "envelope-cap")

    def test_a_lane_that_leaves_the_registry_fails(self):
        self.repo.checkout("main")
        self.repo.write("policy/mandate.yaml", mandate_text("lanes.dryrun:noop.ceiling = L1"))
        self.repo.commit("owner merged a lane row")
        self.branch("owner/lanes", {"policy/lanes.yaml": "schema: 1\nlanes: []\n"})
        out = self.assertFails(self.run_check("owner/lanes"), "lane")
        self.assertIn("lanes.dryrun:noop", out)

    def test_the_spec_is_read_at_the_head(self):
        spec = json.loads(root_text("design/spec.json"))
        spec["departments"].append({"id": "support", "name": "Support", "head": "chief_of_staff", "pods": []})
        text = json.dumps(spec, indent=2) + "\n"
        self.branch("owner/spec-only", {"design/spec.json": text})
        out = self.assertFails(self.run_check("owner/spec-only"), "department")
        self.assertIn("departments.support", out)
        data = mandate.default_data(DEPARTMENTS + ["support"])
        self.branch("owner/spec-and-row", {"design/spec.json": text, "policy/mandate.yaml": mandate.render(data)})
        code, out, summary = self.run_check("owner/spec-and-row", self.routes())
        self.assertEqual(code, 0, out)
        self.assertIn("4 department(s)", out)
        self.branch("owner/spec-broken", {"design/spec.json": "{not json"})
        self.assertFails(self.run_check("owner/spec-broken"), "input")


class RulesTest(MandateCheckCase):
    def test_a_valid_owner_change_passes(self):
        code, out, summary = self.owner_pr("departments.marketing.mode = B", "delegation.plan = L1",
                                           "delegation.brief = L0", "ceiling = L1",
                                           "departments.marketing.agent_usd = 400", "departments.office.headcount = 1")
        self.assertEqual(code, 0, out)
        self.assertIn("the mandate holds its form and its limits", out)
        self.assertIn("modes A, B; 2 delegated class(es); ceiling L1", out)
        self.assertIn("1 commit(s) read through the API for the owner rule", out)
        self.assertIn("Pass", summary)

    def test_done_when_a_mandate_over_an_intake_cap_fails(self):
        # The intake's paid cap is 0 and its agent cap 400.
        out = self.assertFails(self.owner_pr("departments.marketing.paid_usd = 1"), "envelope-cap")
        self.assertIn("monthly_paid_budget_cap", out)
        out = self.assertFails(self.owner_pr("departments.marketing.agent_usd = 300",
                                             "departments.office.agent_usd = 101"), "envelope-cap")
        self.assertIn("monthly_agent_budget_cap", out)
        code, out, _ = self.owner_pr("departments.marketing.agent_usd = 300", "departments.office.agent_usd = 100",
                                     "departments.marketing.paid_usd = 0")
        self.assertEqual(code, 0, out)

    def test_each_rule(self):
        for settings, rule in (
                (["departments.marketing.mode = C"], "mode"),
                (["departments.finance.mode = D"], "mode"),
                (["departments.marketing.mode = X"], "mode"),
                (["ceiling = L2"], "ceiling"),
                (["lanes.dryrun:noop.ceiling = L2"], "ceiling"),
                (["delegation.action = L1"], "delegation"),
                (["delegation.plan = L3"], "delegation"),
                (["departments.office.headcount = 2"], "headcount-cap"),
                (["departments.marketing.headcount = 31"], "headcount-cap"),
                (["lanes.ghost:wl.ceiling = L1"], "lane"),
                (["lanes.dryrun:noop.paid_usd = 1"], "envelope-cap"),
                (["limits.check_in_days = 90"], "schema"),
                (["objective.net_revenue_target_usd = 500"], "schema")):
            with self.subTest(settings=settings):
                self.assertFails(self.owner_pr(*settings), rule)

    def test_the_rows_are_the_departments_of_the_spec(self):
        data = mandate.default_data(["office", "marketing"])
        self.branch(OWNER_BRANCH, {"policy/mandate.yaml": mandate.render(data)})
        out = self.assertFails(self.run_check(OWNER_BRANCH, self.routes()), "department")
        self.assertIn("departments.finance", out)
        data = mandate.default_data(DEPARTMENTS + ["sales"])
        self.branch("owner/extra", {"policy/mandate.yaml": mandate.render(data)})
        out = self.assertFails(self.run_check("owner/extra", self.routes()), "department")
        self.assertIn("departments.sales", out)

    def test_a_file_that_does_not_parse_or_is_gone(self):
        self.branch(OWNER_BRANCH, {"policy/mandate.yaml": "schema: 1\n\tobjective: [\n"})
        self.assertFails(self.run_check(OWNER_BRANCH, self.routes()), "parse")
        self.branch("owner/empty", {"policy/mandate.yaml": ""})
        self.assertFails(self.run_check("owner/empty", self.routes()), "schema")
        self.branch("owner/gone", delete=("policy/mandate.yaml",))
        self.assertFails(self.run_check("owner/gone", self.routes()), "missing-file")
        self.repo.checkout("main")
        self.repo.branch("owner/moved")
        self.repo.mv("policy/mandate.yaml", "policy/mandate-old.yaml")
        self.repo.commit("moved")
        self.assertFails(self.run_check("owner/moved", self.routes()), "missing-file")

    def test_a_form_from_the_future_fails(self):
        """A change to the form takes two pull requests: the code first, the file after its merge."""
        text = seed_read("policy/mandate.yaml").replace("schema: 1\n", "schema: 2\n")
        self.assertIn("schema: 2\n", text)
        self.branch(OWNER_BRANCH, {"policy/mandate.yaml": text})
        self.assertFails(self.run_check(OWNER_BRANCH, self.routes()), "schema")

    def test_output_never_holds_a_value_of_the_files(self):
        text = (mandate_text("departments.marketing.agent_usd = 399")
                .replace("mode: A", "mode: SecretMode77", 1).replace("ceiling: L0", "ceiling: SecretCeiling66")
                .replace("agent_usd: 399", "agent_usd: SecretSpend88"))
        self.branch(OWNER_BRANCH, {"policy/mandate.yaml": text})
        code, out, summary = self.run_check(OWNER_BRANCH, self.routes())
        self.assertEqual(code, 1, out)
        self.assertNotIn("Secret", out + summary)
        self.branch("owner/values", {"policy/mandate.yaml": mandate_text("departments.marketing.agent_usd = 399")})
        code, out, summary = self.run_check("owner/values", self.routes())
        self.assertEqual(code, 0, out)
        self.assertNotIn("399", out + summary)
        self.assertNotIn("Free online tool", out + summary)


class OwnerRuleTest(MandateCheckCase):
    def change(self, branch=OWNER_BRANCH):
        return self.branch(branch, {"policy/mandate.yaml": mandate_text("departments.marketing.mode = B")})

    def test_an_agent_branch_never_changes_the_mandate(self):
        for ref in ("claude/make/2026-10-20/B-2026w43-01", "claude/plan/2026-w43", "claude/intake/2026-10-20",
                    "claude/anything"):
            with self.subTest(ref=ref):
                self.change(ref)
                out = self.assertFails(self.run_check(ref, self.routes()), "owner-branch")
                self.assertNotIn("FAIL owner-commits", out, "the commits in this fixture are the owner's")

    def test_an_agent_pull_request_from_an_owner_named_branch_fails_on_its_commits(self):
        """The branch name is not the rule: the machine account can push any branch name."""
        self.change()
        sha = self.repo.sha()
        for kw, needle in (
                (dict(user="mkt-bot"), "the pull request is not the owner's"),
                (dict(rows=[commit_row(sha, author="mkt-bot")]), "is not authored by the owner"),
                (dict(rows=[commit_row(sha, committer="mkt-bot")]), "is not committed by the owner"),
                (dict(rows=[commit_row(sha, author=None)]), "GitHub matched its author to no login"),
                (dict(rows=[commit_row(sha, committer=None)]), "GitHub matched its committer to no login"),
                (dict(rows=[commit_row(sha), commit_row("b" * 40, author="claude")]), "commit bbbbbbb"),
                (dict(rows=[commit_row(sha)], count=2), "not the pull request's count"),
                (dict(rows=[]), "holds no commit that GitHub listed"),
                (dict(head="c" * 40), "the pull request's head is no longer HEAD_SHA")):
            with self.subTest(needle=needle):
                out = self.assertFails(self.run_check(OWNER_BRANCH, self.routes(**kw)), "owner-commits")
                self.assertIn(needle, out)

    def test_the_committer_web_flow_passes_and_logins_compare_without_case(self):
        self.change()
        sha = self.repo.sha()
        rows = [commit_row(sha, author="ACME", committer="web-flow")]
        code, out, _ = self.run_check(OWNER_BRANCH, self.routes(rows=rows, user="Acme"))
        self.assertEqual(code, 0, out)
        rows = [commit_row(sha, author="web-flow", committer="web-flow")]
        self.assertFails(self.run_check(OWNER_BRANCH, self.routes(rows=rows)), "owner-commits")

    def test_every_commit_is_read(self):
        self.change()
        self.repo.write("policy/README.md", "# Policy\n")
        self.repo.commit("second commit")
        shas = self.repo.git("rev-list", "--reverse", "main..HEAD").split()
        self.assertEqual(len(shas), 2)
        code, out, _ = self.run_check(OWNER_BRANCH, self.routes(shas=shas))
        self.assertEqual(code, 0, out)
        self.assertIn("2 commit(s) read through the API", out)
        calls = self.fake.calls_to("GET", "repos/%s/pulls/%s/commits" % (SLUG, NUMBER))
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0]["paginate"])
        self.assertTrue(calls[0]["has_token"])
        self.assertEqual([c["method"] for c in self.fake.calls()], ["GET", "GET"], "the check only reads")

    def test_a_fork_fails(self):
        self.change()
        out = self.assertFails(self.run_check(OWNER_BRANCH, self.routes(full_name="mallory/mkt")), "owner-branch")
        self.assertIn("the head is in another repository", out)

    def test_what_cannot_be_read_fails(self):
        self.change()
        out = self.assertFails(self.run_check(OWNER_BRANCH, []), "owner-commits")      # every call answers 404
        self.assertIn("cannot read the pull request through the API", out)
        out = self.assertFails(self.run_check(OWNER_BRANCH, self.routes(), PR_NUMBER=""), "owner-commits")
        self.assertIn("PR_NUMBER is not set", out)
        self.assertEqual(self.fake.calls(), [])
        out = self.assertFails(self.run_check(OWNER_BRANCH, self.routes(), PR_NUMBER="7; echo x"), "owner-commits")
        self.assertEqual(self.fake.calls(), [])
        out = self.assertFails(self.run_check("", self.routes()), "owner-branch")
        self.assertIn("HEAD_REF is not set", out)
        routes = self.routes()
        routes[0]["body"] = ["not", "a", "pull request"]
        self.assertFails(self.run_check(OWNER_BRANCH, routes), "owner-commits")
        routes = self.routes()
        routes[1] = {"method": "GET", "path": routes[1]["path"], "status": 403, "body": {"message": "Forbidden"}}
        self.assertFails(self.run_check(OWNER_BRANCH, routes), "owner-commits")

    def test_the_owner_variable_names_the_owner(self):
        """An organisation owns the repository: MKT_OWNER_LOGIN names the person."""
        self.change()
        sha = self.repo.sha()
        rows = [commit_row(sha, author="anil-owner", committer="anil-owner")]
        code, out, _ = self.run_check(OWNER_BRANCH, self.routes(rows=rows, user="anil-owner"),
                                      MKT_OWNER_LOGIN="anil-owner")
        self.assertEqual(code, 0, out)
        # The repository owner is not the owner once the variable names someone else.
        self.assertFails(self.run_check(OWNER_BRANCH, self.routes(), MKT_OWNER_LOGIN="anil-owner"), "owner-commits")
        out = self.assertFails(self.run_check(OWNER_BRANCH, self.routes(), MKT_OWNER_LOGIN="not a login!"),
                               "owner-commits")
        self.assertIn("MKT_OWNER_LOGIN is set but is not a GitHub login", out)
        self.assertNotIn("not a login!", out)

    def test_a_mandate_that_breaks_a_rule_still_gets_the_owner_rules(self):
        self.branch("claude/x", {"policy/mandate.yaml": mandate_text("departments.marketing.mode = C")})
        self.assertFails(self.run_check("claude/x", self.routes(user="mkt-bot")), "mode", "owner-branch",
                         "owner-commits")


if __name__ == "__main__":
    unittest.main()
