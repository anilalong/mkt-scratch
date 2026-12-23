"""merge_audit.py in the eng layout (eng/core/control/): it reads ENG_BOT_LOGIN and ENG_OWNER_LOGIN
and audits eng/ head branches (docs/CONTRACTS.md sections 16.1 and 26)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.control_lib.fakes import FakeGh
from tests.merge_audit import support as s
from tests.packs import support


class EngMergeAuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-packs-audit-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        support.install_pack(self.tmp, "eng")
        self.script = os.path.join(self.tmp, "eng", "core", "control", "merge_audit.py")

    def audit(self, fake, **env):
        base = {"ENG_BOT_LOGIN": s.BOT, "ENG_OWNER_LOGIN": s.OWNER, "GITHUB_RUN_ID": "4242",
                "GITHUB_SERVER_URL": "https://github.com", "MKT_BOT_LOGIN": "", "MKT_OWNER_LOGIN": ""}
        base.update(env)
        e = fake.env(**dict((k, v) for k, v in base.items() if v is not None))
        for k, v in base.items():
            if v is None:
                e.pop(k, None)
        p = subprocess.run([sys.executable, self.script, "--pr", str(s.N)], env=e, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        return p.returncode, json.loads(p.stdout.splitlines()[0]), p.stderr

    def test_an_eng_branch_merged_without_approval_pages(self):
        pull = s.pr(author="someone-else", branch="eng/make/2026-11-03/E-2026w45-01")
        with FakeGh(s.routes(pull=pull, reviews=[]), {}) as fake:
            code, res, err = self.audit(fake)
            made = s.posts(fake)
        self.assertEqual((code, res["result"]), (0, "paged"), err)
        self.assertEqual(made[0]["body"]["title"], "page: machine-account PR #2 merged without your approval")
        self.assertIn("from a `eng/` branch", made[0]["body"]["body"])

    def test_a_claude_branch_is_not_an_eng_agent_branch(self):
        pull = s.pr(author="someone-else", branch="claude/business-plan")
        with FakeGh(s.routes(pull=pull, reviews=[]), {}) as fake:
            code, res, err = self.audit(fake)
            self.assertEqual(s.posts(fake), [])
        self.assertEqual((code, res["result"]), (0, "not-machine"), err)

    def test_rule_4_leaves_out_nothing_in_the_eng_pack(self):
        """The marketing pack leaves out a wake rename and the weekly scorecard (review of template PR #1, M1). The
        eng classes allow no agent rename on any branch, and the eng pack has no scorecard: both still page, the
        rename even when it is exact (the same blob id at the merge base)."""
        repo = {"full_name": s.SLUG}
        old = "eng/agents-dormant/frontend_engineer.md"
        blob, merge_base = "3" * 40, "2" * 40
        wake = s.changed(".claude/agents/frontend_engineer.md", "renamed", previous=old)
        wake.update(additions=0, deletions=0, changes=0, sha=blob)
        compare = {"method": "GET", "path": s.R + "/compare/%s...%s" % ("1" * 40, s.HEAD),
                   "body": {"merge_base_commit": {"sha": merge_base}}}
        store = {"%s:%s" % (merge_base, old): {"content": "agent text", "sha": blob}}
        cases = (("eng/plan/2026-11-02/week", s.BOT, [wake]),
                 ("control/scorecard/2026-10-30", "mkt-control-acme[bot]",
                  [s.changed("eng/ledger/scorecards/2026-10-30.md", "added")]))
        for branch, author, files in cases:
            pull = s.pr(author=author, branch=branch, changed_files=1)
            pull["head"]["repo"] = dict(repo)
            pull["base"]["repo"] = dict(pull["base"]["repo"], **repo)
            pull["base"]["sha"] = "1" * 40
            routes = [compare] + s.routes(pull=pull, reviews=[s.review()], files=files)
            with self.subTest(branch=branch), FakeGh(routes, store) as fake:
                code, res, err = self.audit(fake, MKT_CONTROL_BOT_LOGIN="mkt-control-acme[bot]")
                titles = s.titles(fake)
            self.assertEqual((code, res["result"]), (0, "paged"), err)
            self.assertIn("page: PR #2 merged owner-only paths that only you change", titles)

    def test_the_bot_login_variable_is_the_packs(self):
        with FakeGh(s.routes(reviews=[]), {}) as fake:
            code, res, err = self.audit(fake, ENG_BOT_LOGIN=None, MKT_BOT_LOGIN=s.BOT)
            titles = s.titles(fake)
            body = s.posts(fake)[0]["body"]["body"]
        self.assertEqual((code, res["result"]), (1, "cannot-run"), err)
        self.assertEqual(titles, ["page: merge audit cannot run: ENG_BOT_LOGIN is not set"])
        self.assertIn(".github/workflows/eng-merge-audit.yml", body)


if __name__ == "__main__":
    unittest.main()
