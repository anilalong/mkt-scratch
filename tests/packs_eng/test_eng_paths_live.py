"""eng-paths --live and owner_ok.py (build plan 6.6, step C4) with a fake gh: who wrote the pull request, and whether
the eng/owner-ok status covers the head commit."""

import os
import subprocess
import sys
import unittest

from tests.control_lib.fakes import FakeGh
from tests.packs_eng import fixture as fx

R = "repos/" + FakeGh.SLUG
N = 7


def pull(author=fx.OWNER, ref="owner/fix"):
    return {"number": N, "user": {"login": author}, "head": {"ref": ref}, "base": {"ref": "main"}}


def commit(author=fx.OWNER, committer=fx.OWNER):
    return {"sha": "a" * 40, "author": {"login": author} if author else None,
            "committer": {"login": committer} if committer else None}


def status(state="success", creator="github-actions[bot]", context="eng/owner-ok"):
    return {"state": state, "context": context, "creator": {"login": creator}, "description": "owner-ok"}


class LiveCase(fx.RepoCase):
    def routes(self, head, pr=None, commits=(), statuses=(), statuses_status=200, labels=("owner-ok",)):
        return [
            {"method": "GET", "path": "%s/issues/%d/labels" % (R, N), "body": [{"name": n} for n in labels]},
            {"method": "GET", "path": "%s/pulls/%d" % (R, N), "body": pr or pull()},
            {"method": "GET", "path": "%s/pulls/%d/commits" % (R, N), "pages": [list(commits)]},
            {"method": "GET", "path": "%s/commits/%s/statuses" % (R, head), "pages": [list(statuses)]}
            if statuses_status == 200 else
            {"method": "GET", "path": "%s/commits/%s/statuses" % (R, head), "status": statuses_status,
             "body": {"message": "Server Error"}},
        ]

    def live(self, fake, head, ref, labels=(), **extra):
        env = self.repo.pr_env(head, ref=ref, labels=labels, PR_NUMBER=str(N), **extra)
        env.update(fake.vars())
        return self.repo.paths("--live", **env)


class OwnerPrTest(LiveCase):
    def test_your_own_pull_request_is_not_applicable(self):
        head = self.change({"apps/web/api/index.ts": "export default {};\n"}, branch="owner/fix")
        with FakeGh(self.routes(head, commits=[commit(), commit(committer="web-flow")])) as fake:
            code, out = self.live(fake, head, "owner/fix")
        self.assertEqual(code, 0, out)
        self.assertIn("eng-paths: not applicable (owner PR)", out)

    def test_a_commit_by_the_machine_account_makes_it_an_agent_pull_request(self):
        head = self.change({"apps/web/api/index.ts": "export default {};\n"}, branch="owner/fix")
        with FakeGh(self.routes(head, commits=[commit(), commit(author=fx.BOT, committer=fx.BOT)])) as fake:
            code, out = self.live(fake, head, "owner/fix")
        self.assertEqual(code, 1, out)
        self.assertRule(out, "owner-path", "apps/web/api/index.ts")

    def test_a_pull_request_that_another_login_opened_is_checked(self):
        head = self.change({"apps/web/api/index.ts": "export default {};\n"}, branch="owner/fix")
        with FakeGh(self.routes(head, pr=pull(author="someone"), commits=[commit()])) as fake:
            code, out = self.live(fake, head, "owner/fix")
        self.assertEqual(code, 1, out)
        self.assertRule(out, "owner-path")

    def test_a_commit_without_a_known_author_is_not_yours(self):
        head = self.change({"apps/web/api/index.ts": "export default {};\n"}, branch="owner/fix")
        with FakeGh(self.routes(head, commits=[commit(author=None)])) as fake:
            code, out = self.live(fake, head, "owner/fix")
        self.assertEqual(code, 1, out)

    def test_an_eng_branch_is_always_checked(self):
        head = self.change({"apps/web/api/index.ts": "export default {};\n"})
        with FakeGh(self.routes(head, commits=[commit()])) as fake:
            code, out = self.live(fake, head, fx.AGENT_BRANCH)
        self.assertEqual(code, 1, out)
        self.assertRule(out, "owner-path")

    def test_unreadable_commits_stop_the_check(self):
        head = self.change({"apps/web/api/index.ts": "export default {};\n"}, branch="owner/fix")
        routes = [{"method": "GET", "path": "%s/pulls/%d" % (R, N), "status": 502, "body": {"message": "Bad Gateway"}}]
        with FakeGh(routes) as fake:
            code, out = self.live(fake, head, "owner/fix")
        self.assertEqual(code, 2, out)


class StatusTest(LiveCase):
    def gated(self):
        return self.change({"apps/web/src/sw/sw.js": "self.addEventListener('install', () => {});\n"})

    def test_the_status_on_this_head_covers_a_gated_path(self):
        head = self.gated()
        with FakeGh(self.routes(head, statuses=[status()])) as fake:
            code, out = self.live(fake, head, fx.AGENT_BRANCH, labels=["owner-ok"], EVENT_ACTION="synchronize")
        self.assertEqual(code, 0, out)

    def test_probe_a_stale_owner_ok_fails(self):
        # The status is on the earlier head only: the fake answers no status for this head.
        head = self.gated()
        routes = self.routes(head)
        routes.append({"method": "GET", "path": "%s/commits/%s/statuses" % (R, self.repo.base), "pages": [[status()]]})
        with FakeGh(routes) as fake:
            code, out = self.live(fake, head, fx.AGENT_BRANCH, labels=["owner-ok"], EVENT_ACTION="synchronize")
        self.assertEqual(code, 1, out)
        self.assertRule(out, "gated-path", "apps/web/src/sw/sw.js")

    def test_a_status_from_another_creator_does_not_count(self):
        head = self.gated()
        with FakeGh(self.routes(head, statuses=[status(creator=fx.BOT)])) as fake:
            code, out = self.live(fake, head, fx.AGENT_BRANCH, labels=["owner-ok"], EVENT_ACTION="synchronize")
        self.assertEqual(code, 1, out)

    def test_only_the_newest_status_counts(self):
        head = self.gated()
        with FakeGh(self.routes(head, statuses=[status("failure"), status()])) as fake:
            code, out = self.live(fake, head, fx.AGENT_BRANCH, labels=["owner-ok"], EVENT_ACTION="labeled",
                                  EVENT_LABEL="owner-ok", EVENT_SENDER=fx.BOT)
        self.assertEqual(code, 1, out)

    def test_unreadable_statuses_do_not_count(self):
        head = self.gated()
        with FakeGh(self.routes(head, statuses_status=500)) as fake:
            code, out = self.live(fake, head, fx.AGENT_BRANCH, labels=["owner-ok"], EVENT_ACTION="synchronize")
        self.assertEqual(code, 1, out)
        self.assertRule(out, "gated-path")


class OwnerOkCliTest(LiveCase):
    def cli(self, *args, **env):
        env.setdefault("GITHUB_RUN_ATTEMPT", "1")
        env.setdefault("GITHUB_TRIGGERING_ACTOR", fx.OWNER)
        e = fx.clean_env(**env)
        for k in ("EVENT_ACTION", "EVENT_LABEL", "EVENT_SENDER", "GITHUB_OUTPUT"):
            if k not in env:
                e.pop(k, None)
        p = subprocess.run([sys.executable, os.path.join("eng", "core", "checks", "owner_ok.py")] + list(args),
                           cwd=self.repo.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                           env=e, timeout=60)
        return p.returncode, p.stdout + p.stderr

    def test_your_label_event_gives_the_head(self):
        head = self.repo.base
        out_file = os.path.join(self.tmp, "out.txt")
        code, out = self.cli(HEAD_SHA=head, PR_LABELS='["owner-ok"]', EVENT_ACTION="labeled", EVENT_LABEL="owner-ok",
                             EVENT_SENDER=fx.OWNER, ENG_OWNER_LOGIN=fx.OWNER, GITHUB_OUTPUT=out_file)
        self.assertEqual((code, out.strip()), (0, "OWNER_OK_SHA=" + head))
        with open(out_file) as f:
            self.assertEqual(f.read(), "OWNER_OK_SHA=%s\n" % head)

    def test_without_the_label_it_is_empty(self):
        code, out = self.cli(HEAD_SHA=self.repo.base, PR_LABELS="[]", EVENT_ACTION="labeled", EVENT_LABEL="owner-ok",
                             EVENT_SENDER=fx.OWNER, ENG_OWNER_LOGIN=fx.OWNER)
        self.assertEqual((code, out.strip()), (0, "OWNER_OK_SHA="))

    def test_live_reads_the_status(self):
        head = self.repo.base
        with FakeGh(self.routes(head, statuses=[status()])) as fake:
            env = dict(fake.vars(), HEAD_SHA=head, PR_LABELS='["owner-ok"]', ENG_OWNER_LOGIN=fx.OWNER, PR_NUMBER=str(N))
            code, out = self.cli("--live", **env)
        self.assertEqual((code, out.strip()), (0, "OWNER_OK_SHA=" + head))

    def test_probe_a_rerun_by_the_machine_account_does_not_replay_your_label(self):
        """Review finding: a re-run of your old labeled event kept EVENT_SENDER and PR_LABELS, so owner-ok counted
        again after you took it back (the newest eng/owner-ok status is a failure)."""
        head = self.repo.base
        newest_failure = [status("failure"), status()]
        event = dict(PR_LABELS='["T2", "owner-ok"]', EVENT_ACTION="labeled", EVENT_LABEL="owner-ok",
                     EVENT_SENDER=fx.OWNER, ENG_OWNER_LOGIN=fx.OWNER, PR_NUMBER=str(N), HEAD_SHA=head)
        with FakeGh(self.routes(head, statuses=newest_failure)) as fake:
            code, out = self.cli("--live", **dict(fake.vars(), GITHUB_RUN_ATTEMPT="2",
                                                  GITHUB_TRIGGERING_ACTOR="machine-bot", **event))
        self.assertEqual((code, out.strip()), (0, "OWNER_OK_SHA="))
        # The same re-run, started by you: your event counts again.
        with FakeGh(self.routes(head, statuses=newest_failure)) as fake:
            code, out = self.cli("--live", **dict(fake.vars(), GITHUB_RUN_ATTEMPT="2",
                                                  GITHUB_TRIGGERING_ACTOR=fx.OWNER, **event))
        self.assertEqual((code, out.strip()), (0, "OWNER_OK_SHA=" + head))

    def test_live_reads_the_labels_now_not_the_event_labels(self):
        head = self.repo.base
        event = dict(PR_LABELS='["owner-ok"]', ENG_OWNER_LOGIN=fx.OWNER, PR_NUMBER=str(N), HEAD_SHA=head)
        with FakeGh(self.routes(head, statuses=[status()], labels=("T2",))) as fake:
            code, out = self.cli("--live", **dict(fake.vars(), **event))
        self.assertEqual((code, out.strip()), (0, "OWNER_OK_SHA="))
        routes = self.routes(head, statuses=[status()])
        routes[0] = {"method": "GET", "path": "%s/issues/%d/labels" % (R, N), "status": 502, "body": {"message": "x"}}
        with FakeGh(routes) as fake:
            code, out = self.cli("--live", **dict(fake.vars(), **event))
        self.assertEqual(code, 0, out)
        self.assertIn("OWNER_OK_SHA=\n", out + "\n")
        self.assertIn("could not read the labels", out)

    def test_a_short_head_is_refused(self):
        code, out = self.cli(HEAD_SHA="abc", PR_LABELS="[]")
        self.assertEqual(code, 2, out)


if __name__ == "__main__":
    unittest.main()
