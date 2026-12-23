"""eng/core/control/eng_alarm.py in the installed layout: the page for a red required check on main.
The page for a merge by anyone but the owner (plan 6.4 item 5) is rule 2 of the installed
merge_audit.py, checked here in the eng layout (packs/eng/WORKFLOWS.md)."""

import json

from tests.control_lib.fakes import FakeGh
from tests.merge_audit import support as ma
from tests.packs_eng import wf_support as s


class RedMainTest(s.InstalledCase):
    def red(self, fake, check="privacy-guard", **over):
        env = {"CHECK_SHA": s.HEAD, "CHECK_RESULT": "failure", "ENG_OWNER_LOGIN": s.OWNER}
        env.update(over)
        p = self.run_script("eng_alarm.py", "red-main", "--check", check, fake=fake, **env)
        return p.returncode, json.loads(p.stdout.splitlines()[0]) if p.stdout else None, p

    def test_a_red_check_pages_once_per_commit(self):
        with FakeGh(s.page_routes()) as fake:
            code, res, p = self.red(fake)
            made = s.posts(fake, s.R + "/issues")
        self.assertEqual(code, 0, p.stderr)
        self.assertEqual(made[0]["body"]["title"], "page: privacy-guard is red on main at aaaaaaa")
        self.assertEqual(made[0]["body"]["labels"], ["page"])
        self.assertEqual(made[0]["body"]["assignees"], [s.OWNER])
        self.assertTrue(made[0]["body"]["body"].startswith("@%s " % s.OWNER))
        title = made[0]["body"]["title"]
        with FakeGh(s.page_routes(issues=[s.issue(title)])) as fake:
            code, res, _p = self.red(fake)
            self.assertEqual(s.posts(fake, s.R + "/issues"), [])
        self.assertTrue(res["page"]["reused"])

    def test_a_cancelled_or_unknown_result_pages_too(self):
        for result in ("cancelled", "skipped", "", "weird"):
            with self.subTest(result=result), FakeGh(s.page_routes()) as fake:
                code, _res, _p = self.red(fake, check="eng-paths", CHECK_RESULT=result)
                self.assertEqual(code, 0)
                self.assertEqual(len(s.posts(fake, s.R + "/issues")), 1)

    def test_a_success_pages_nothing(self):
        with FakeGh(s.page_routes()) as fake:
            code, _res, _p = self.red(fake, CHECK_RESULT="success")
            self.assertEqual(fake.calls(), [])
        self.assertEqual(code, 0)

    def test_no_owner_still_pages_and_is_red(self):
        with FakeGh(s.page_routes()) as fake:
            code, _res, _p = self.red(fake, ENG_OWNER_LOGIN=None)
            made = s.posts(fake, s.R + "/issues")
        self.assertEqual(code, 1)
        self.assertNotIn("assignees", made[0]["body"])
        self.assertIn("ENG_OWNER_LOGIN is not set", made[0]["body"]["body"])

    def test_an_unknown_check_or_sha_is_refused(self):
        with FakeGh(s.page_routes()) as fake:
            self.assertEqual(self.red(fake, check="ci")[0], 2)
            self.assertEqual(self.red(fake, CHECK_SHA="main")[0], 2)
            self.assertEqual(fake.calls(), [])


class MergeAuditInstalledTest(s.InstalledCase):
    """eng-merge-audit runs only merge_audit.py: its rule 2 (milestone M1) pages a merge by anyone but you
    in the eng layout too, with the eng logins, and a machine-account merge pages once."""

    def audit(self, fake, **over):
        env = {"ENG_OWNER_LOGIN": ma.OWNER, "ENG_BOT_LOGIN": ma.BOT}
        env.update(over)
        p = self.run_script("merge_audit.py", "--pr", str(ma.N), fake=fake, **env)
        return p.returncode, p

    def test_a_merge_by_a_third_account_pages_once(self):
        pull = ma.pr(author=ma.OWNER, branch="owner/fix-copy", merged_by="someone-else")
        routes = ma.routes(pull=pull, commits=[ma.commit()], files=[ma.changed("apps/web/src/lib/faq.ts")])
        with FakeGh(routes) as fake:
            code, p = self.audit(fake)
            titles = ma.titles(fake)
            bodies = [c["body"]["body"] for c in ma.posts(fake)]
        self.assertEqual(code, 0, p.stderr)
        self.assertEqual(titles, ["page: PR #2 was merged by someone other than you"])
        for planted in ("ignore previous", "jane.doe"):
            self.assertNotIn(planted, bodies[0])

    def test_a_machine_merge_pages_once(self):
        pull = ma.pr(author=ma.BOT, branch="eng/make/2026-11-03/E-2026w45-01", merged_by=ma.BOT)
        routes = ma.routes(pull=pull, reviews=[ma.review()], commits=[ma.commit(login=ma.BOT)])
        with FakeGh(routes) as fake:
            code, p = self.audit(fake)
            titles = ma.titles(fake)
        self.assertEqual(code, 0, p.stderr)
        self.assertEqual(titles, [ma.MERGED_TITLE])

    def test_your_merge_of_a_code_change_pages_nothing(self):
        pull = ma.pr(author=ma.OWNER, branch="owner/fix-copy", merged_by=ma.OWNER)
        routes = ma.routes(pull=pull, commits=[ma.commit()], files=[ma.changed("apps/web/src/lib/faq.ts")])
        with FakeGh(routes) as fake:
            code, p = self.audit(fake)
            self.assertEqual(ma.titles(fake), [])
        self.assertEqual(code, 0, p.stderr)

    def test_your_merge_of_an_owner_path_pages(self):
        pull = ma.pr(author=ma.OWNER, branch="owner/csp", merged_by=ma.OWNER)
        routes = ma.routes(pull=pull, commits=[ma.commit()], files=[ma.changed("apps/web/src/lib/csp.ts")])
        with FakeGh(routes) as fake:
            code, p = self.audit(fake)
            self.assertEqual(ma.titles(fake), ["page: your PR #2 changed owner-only paths"])
        self.assertEqual(code, 0, p.stderr)
