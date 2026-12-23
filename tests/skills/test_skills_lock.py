"""scripts/lock.sh against a real local bare repository as origin and a fake gh for the pull request list
(docs/CONTRACTS.md section 4, COMPAT.md item 232). The lock is written with git only: a cloud session's
GitHub proxy refuses REST writes to git data, so no test here has a route for git/commits or git/refs.

The concurrency tests start lock.sh in several clones at once, many times, and count the answers."""

import datetime
import os
import re
import subprocess
import tempfile
import time
import unittest

from . import helpers
from .helpers import make_repo, run_script
from .lock_support import (NO_PRS, R, FakeGh, barrier_hook, clone, commit, decline_hook, git_script, git_wrapper,
                           late_winner_wrapper, shell_quote, local_state, tracking_git, lock_env, plant_lock, read, remote_ref, run_git, run_lock,
                           run_parallel)

DAY = "2026-10-20"
LOCK = "claude/make/%s/lock" % DAY
BRIEF = "B-2026w43-02"
BRIEF_LOCK = "claude/make/%s/%s-lock" % (DAY, BRIEF)
# Bash text for git_script: an argument that is the push lease of a resume (a lease with an old sha).
RESUME_PUSH = 'resume=; for a in "$@"; do case "$a" in --force-with-lease=*:[0-9a-f]*) resume=1 ;; esac; done'
UNREACHABLE = 'echo "fatal: unable to access: Connection reset" >&2; exit 128'
NONCE = re.compile(r"^run [0-9a-f]{16}\Z")
# Owner Desk reads the lock commit through GET git/commits and takes only this committer date
# (src/worker/services/runs.ts, LOCK_TIME); GitHub writes the date of a +0000 commit this way.
DESK_TIME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z$")


def prs(*refs):
    return [{"method": "GET", "path": R + "/pulls",
             "body": [{"number": n + 3, "head": {"ref": ref}} for n, ref in enumerate(refs)]}]


class LockCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = make_repo(self.tmp.name, origin=True)
        self.bare = os.path.join(self.tmp.name, "origin.git")
        self.main = remote_ref(self.bare, "main")

    def lock(self, gh, *args, **kw):
        return run_lock(self.root, args or ("make", DAY), lock_env(gh, **kw))

    def assert_lock_commit(self, sha, ref, parent, resume=False, now=None):
        c = commit(self.bare, sha)
        self.assertEqual(c["parents"], [parent])
        self.assertEqual(c["tree"], commit(self.bare, parent)["tree"])
        lines = c["message"].rstrip("\n").split("\n")
        self.assertEqual(lines[0], "lock %s%s" % (ref, " resume" if resume else ""), "the first line exactly")
        self.assertEqual(lines[1], "")
        self.assertRegex(lines[2], NONCE)
        self.assertEqual(len(lines), 3)
        self.assertEqual((c["cz"], c["az"]), ("+0000", "+0000"), "dates in UTC")
        self.assertEqual(c["ct"], c["at"])
        if now is None:
            self.assertLess(abs(c["ct"] - time.time()), 300)
        else:
            self.assertEqual(c["ct"], now)
        desk = datetime.datetime.fromtimestamp(c["ct"], datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertRegex(desk, DESK_TIME)
        return c


class LockTest(LockCase):
    def test_acquired_on_a_fresh_day(self):
        before = local_state(self.root)
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh)
            self.assertEqual((p.returncode, p.stdout), (0, "acquired\n"), p.stderr)
            self.assertEqual(gh.calls(), [], "acquired asks GitHub nothing: git only")
        sha = remote_ref(self.bare, LOCK)
        self.assertTrue(sha)
        self.assert_lock_commit(sha, LOCK, self.main)
        self.assertEqual(local_state(self.root), before)

    def test_each_routine_takes_its_own_lock(self):
        with FakeGh(NO_PRS) as gh:
            for routine in ("sense", "make", "retro", "smoke"):
                p = self.lock(gh, routine, DAY)
                self.assertEqual(p.stdout.strip(), "acquired", p.stderr)
                self.assertTrue(remote_ref(self.bare, "claude/%s/%s/lock" % (routine, DAY)))

    def test_duplicate_when_the_lock_is_young(self):
        for minutes in (0, 5, 59):
            with self.subTest(minutes=minutes), FakeGh(NO_PRS) as gh:
                old = plant_lock(self.bare, LOCK, minutes)
                p = self.lock(gh)
                self.assertEqual((p.returncode, p.stdout.strip()), (0, "duplicate"), p.stderr)
                self.assertIn("the lock is %d minutes old" % minutes, p.stderr)
                self.assertEqual(remote_ref(self.bare, LOCK), old)
                self.assertEqual([c["method"] for c in gh.calls()], ["GET"])

    def test_duplicate_when_a_pr_exists_under_the_run_prefix(self):
        old = plant_lock(self.bare, LOCK, 120)
        with FakeGh(prs("claude/make/2026-10-19/B-2026w43-01", "claude/make/%s/B-2026w43-02" % DAY)) as gh:
            p = self.lock(gh)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "duplicate"), p.stderr)
            self.assertIn("1 PR(s) exist under claude/make/%s/" % DAY, p.stderr)
            self.assertIn("state=all", gh.calls_to("GET", R + "/pulls")[0]["path"])
        self.assertEqual(remote_ref(self.bare, LOCK), old)

    def test_resume_when_stale_and_no_pr(self):
        old = plant_lock(self.bare, LOCK, 120)
        before = local_state(self.root)
        with FakeGh(prs("claude/make/2026-10-19/B-2026w43-01", "claude/sense/%s/report" % DAY)) as gh:
            p = self.lock(gh)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "resume"), p.stderr)
            self.assertIn("the lock was 120 minutes old and no PR exists; resuming", p.stderr)
        new = remote_ref(self.bare, LOCK)
        self.assertNotEqual(new, old)
        self.assert_lock_commit(new, LOCK, old, resume=True)
        self.assertEqual(local_state(self.root), before)
        with FakeGh(NO_PRS) as gh:
            self.assertEqual(self.lock(gh).stdout.strip(), "duplicate", "the resumed lock is young again")

    def test_the_stale_age_is_60_minutes(self):
        for minutes, want in ((59, "duplicate"), (61, "resume")):
            with self.subTest(minutes=minutes), FakeGh(NO_PRS) as gh:
                plant_lock(self.bare, LOCK, minutes)
                self.assertEqual(self.lock(gh).stdout.strip(), want)

    def test_mkt_now_moves_the_clock_in_test_mode_only(self):
        with FakeGh(NO_PRS) as gh:
            self.assertEqual(self.lock(gh).stdout.strip(), "acquired")
            first = remote_ref(self.bare, LOCK)
            later = int(time.time()) + 61 * 60
            p = self.lock(gh, now=later)
            self.assertEqual(p.stdout.strip(), "resume", p.stderr)
            self.assert_lock_commit(remote_ref(self.bare, LOCK), LOCK, first, resume=True, now=later)
            for off in ({"CLAUDE_CODE_REMOTE": "true"}, {"GITHUB_ACTIONS": "true"}, {"MKT_HOOK_TEST": "0"}):
                with self.subTest(off=off):
                    plant_lock(self.bare, LOCK, 5)
                    p = run_lock(self.root, ("make", DAY), lock_env(gh, now=later, **off))
                    self.assertEqual(p.stdout.strip(), "duplicate", p.stderr)

    def test_duplicate_when_the_lock_has_no_usable_age(self):
        cases = (("a commit on main", 500), ("lock eng/make/%s/lock" % DAY, 500), ("Lock " + LOCK, 500),
                 ("x\nlock " + LOCK, 500))
        for message, minutes in cases:
            with self.subTest(message=message), FakeGh(NO_PRS) as gh:
                plant_lock(self.bare, LOCK, minutes, message=message)
                p = self.lock(gh)
                self.assertEqual((p.returncode, p.stdout.strip()), (0, "duplicate"), p.stderr)
                self.assertIn("no usable age", p.stderr)
        with FakeGh(NO_PRS) as gh:
            run_git("--git-dir", self.bare, "update-ref", "refs/heads/" + LOCK, self.main)
            self.assertEqual(self.lock(gh).stdout.strip(), "duplicate", "a lock at main has no usable age")

    def test_fallback_when_commit_tree_fails(self):
        wrap = git_wrapper(os.path.join(self.tmp.name, "wrap"), "commit-tree")
        before = local_state(self.root)
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "acquired"), p.stderr)
            self.assertIn("cannot create the lock commit: fatal: injected failure", p.stderr)
            self.assertIn("the lock points at main; a stale lock cannot be resumed", p.stderr)
            self.assertEqual(remote_ref(self.bare, LOCK), self.main)
            # A second run in the same state pushes the same commit: git answers "up to date", which
            # is not a new lock.
            p = self.lock(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "duplicate"), p.stderr)
            p = self.lock(gh, now=int(time.time()) + 600 * 60)
            self.assertEqual(p.stdout.strip(), "duplicate", "never stale: no usable age")
        self.assertEqual(remote_ref(self.bare, LOCK), self.main)
        self.assertEqual(local_state(self.root), before)

    def test_a_stale_lock_whose_refresh_cannot_be_made_resumes_anyway(self):
        old = plant_lock(self.bare, LOCK, 120)
        wrap = git_wrapper(os.path.join(self.tmp.name, "wrap"), "commit-tree")
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "resume"), p.stderr)
            self.assertIn("could not refresh the lock; resuming anyway", p.stderr)
        self.assertEqual(remote_ref(self.bare, LOCK), old)

    def test_a_refused_push_is_an_error(self):
        """The git analogue of the 403 of 2026-11-11: the push itself fails, the ref does not exist."""
        msg = "fatal: unable to access 'http://127.0.0.1/git/acme/mkt/': The requested URL returned error: 403"
        wrap = git_wrapper(os.path.join(self.tmp.name, "wrap"), "push", message=msg)
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, path_first=wrap)
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(p.stdout, "")
            self.assertIn("cannot create %s" % LOCK, p.stderr)
            self.assertIn("error: 403", p.stderr)
            self.assertEqual(gh.calls(), [])
        self.assertEqual(remote_ref(self.bare, LOCK), "")

    def test_a_push_the_server_declines_is_an_error(self):
        decline_hook(self.bare)
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh)
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(p.stdout, "")
            self.assertIn("cannot create %s" % LOCK, p.stderr)
            self.assertIn("pre-receive hook declined", p.stderr)
        self.assertEqual(remote_ref(self.bare, LOCK), "")

    def test_an_unreachable_origin_is_an_error(self):
        run_git("-C", self.root, "remote", "set-url", "origin", os.path.join(self.tmp.name, "missing.git"))
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh)
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(p.stdout, "")
            self.assertIn("cannot read main", p.stderr)

    def test_a_create_push_that_lost_the_race_is_not_an_error(self):
        """The push fails and the winner's ref is not visible yet: lock.sh pushes again a second later,
        finds the lock and answers duplicate (not an error)."""
        theirs = plant_lock(self.bare, "elsewhere", 0, message="lock " + LOCK)
        wrap = late_winner_wrapper(os.path.join(self.tmp.name, "wrap"), self.bare, LOCK, theirs,
                                   "--force-with-lease=*:")
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "duplicate"), p.stderr)
            self.assertIn("the lock is 0 minutes old", p.stderr)
        self.assertEqual(remote_ref(self.bare, LOCK), theirs)

    def test_a_resume_push_that_lost_the_race_is_a_duplicate(self):
        """The resume push fails while the lock still shows the old commit, and the winner's refresh lands
        a moment later: lock.sh pushes again, loses the lease and answers duplicate, never a second
        resume."""
        old = plant_lock(self.bare, LOCK, 120)
        theirs = plant_lock(self.bare, "elsewhere", 0, message="lock %s resume" % LOCK, parent=old)
        wrap = late_winner_wrapper(os.path.join(self.tmp.name, "wrap"), self.bare, LOCK, theirs,
                                   "--force-with-lease=*:[0-9a-f]*")
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "duplicate"), p.stderr)
            self.assertIn("another run refreshed the lock first", p.stderr)
        self.assertEqual(remote_ref(self.bare, LOCK), theirs)

    def test_a_resume_push_that_keeps_failing_resumes_anyway(self):
        """As when the refresh commit cannot be made: the lock stays at the old commit, the run resumes."""
        old = plant_lock(self.bare, LOCK, 120)
        wrap = git_wrapper(os.path.join(self.tmp.name, "wrap"), "push", message="fatal: the proxy said no")
        with FakeGh(NO_PRS) as gh:
            p = run_lock(self.root, ("make", DAY), lock_env(gh, path_first=wrap))
        # The create push fails too, but the lock exists, so the run goes on to the pull request rule.
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "resume"), p.stderr)
        self.assertIn("could not refresh the lock: fatal: the proxy said no", p.stderr)
        self.assertEqual(remote_ref(self.bare, LOCK), old)

    def test_a_pull_list_error_is_an_error(self):
        plant_lock(self.bare, LOCK, 120)
        with FakeGh([{"method": "GET", "path": R + "/pulls", "status": 500, "body": {"message": "boom"}}]) as gh:
            p = self.lock(gh)
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(p.stdout, "")
            self.assertIn("cannot list pull requests", p.stderr)

    def test_nothing_local_changes_on_a_busy_clone(self):
        """The session works in the clone: a branch checked out, a staged change, an unstaged change and
        an untracked file stay as they are through all three answers; no local ref appears."""
        run_git("-C", self.root, "switch", "-q", "-c", "claude/make/%s/B-2026w43-01" % DAY)
        helpers.write(self.root, "drafts/a.md", "staged\n")
        run_git("-C", self.root, "add", "drafts/a.md")
        helpers.write(self.root, "briefs/.gitkeep", "unstaged\n")
        helpers.write(self.root, "drafts/b.md", "untracked\n")
        before = local_state(self.root)
        with FakeGh(NO_PRS) as gh:
            self.assertEqual(self.lock(gh).stdout.strip(), "acquired")
            self.assertEqual(local_state(self.root), before)
            self.assertEqual(self.lock(gh).stdout.strip(), "duplicate")
            self.assertEqual(local_state(self.root), before)
            self.assertEqual(self.lock(gh, now=int(time.time()) + 3600 * 3).stdout.strip(), "resume")
            self.assertEqual(local_state(self.root), before)
        self.assertNotIn("lock", before["refs"])

    def test_the_lock_takes_the_newest_main_and_leaves_origin_main_alone(self):
        """main moved on origin since the clone fetched it: the lock commit's parent is the new main, and the
        clone's origin/main stays where it was (the fetch writes FETCH_HEAD only)."""
        other = clone(self.bare, os.path.join(self.tmp.name, "other"))
        helpers.write(other, "plan/new.md", "new\n")
        run_git("-C", other, "add", "-A")
        run_git("-C", other, "commit", "-q", "-m", "newer main")
        run_git("-C", other, "push", "-q", "origin", "main")
        newer = remote_ref(self.bare, "main")
        self.assertNotEqual(newer, self.main)
        before = local_state(self.root)
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh)
            self.assertEqual(p.stdout.strip(), "acquired", p.stderr)
        self.assert_lock_commit(remote_ref(self.bare, LOCK), LOCK, newer)
        self.assertEqual(local_state(self.root), before)
        self.assertIn("refs/remotes/origin/main %s" % self.main, before["refs"])

    def test_the_configured_identity_or_a_placeholder(self):
        home = os.path.join(self.tmp.name, "home")
        os.makedirs(home)
        with FakeGh(NO_PRS) as gh:
            env = gh.env(HOME=home, GIT_CONFIG_NOSYSTEM="1", XDG_CONFIG_HOME=home)
            for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL",
                      "GIT_CONFIG_GLOBAL"):
                env.pop(k, None)
            config = read(os.path.join(self.root, ".git", "config"))
            p = run_lock(self.root, ("make", DAY), env)
            self.assertEqual(p.stdout.strip(), "acquired", p.stderr)
            c = commit(self.bare, remote_ref(self.bare, LOCK))
            self.assertEqual((c["committer"], c["email"]), ("lock.sh", "lock.sh@localhost"))
            self.assertEqual(read(os.path.join(self.root, ".git", "config")), config, "config unchanged")
            with open(os.path.join(home, ".gitconfig"), "w") as f:
                f.write("[user]\n\tname = Session Bot\n\temail = bot@example.com\n")
            p = run_lock(self.root, ("sense", DAY), env)
            self.assertEqual(p.stdout.strip(), "acquired", p.stderr)
            c = commit(self.bare, remote_ref(self.bare, "claude/sense/%s/lock" % DAY))
            self.assertEqual((c["committer"], c["email"]), ("Session Bot", "bot@example.com"))

    def test_usage(self):
        with FakeGh([]) as gh:
            for args in (("deploy", DAY), ("make", "20-10-2026"), ("make",), ("rerun", DAY)):
                p = run_script(self.root, "lock.sh", *args, env=gh.env())
                self.assertEqual(p.returncode, 2, args)
            self.assertEqual(gh.calls(), [])

    def test_no_slug(self):
        with FakeGh([]) as gh:
            env = gh.env()
            env.pop("GITHUB_REPOSITORY")
            p = run_script(self.root, "lock.sh", "make", DAY, env=env)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("owner/repo", p.stderr)
        self.assertEqual(remote_ref(self.bare, LOCK), "")


class LockErrorPathTest(LockCase):
    """The answers and errors around a push whose result git reports, and reads that fail after it."""

    def wrap(self, body):
        return git_script(os.path.join(self.tmp.name, "wrap"), body)

    def test_a_create_push_git_reports_done_needs_no_second_read(self):
        """git push printed a new ref: this run holds the lock even when origin cannot be read just after.
        A second read that fails would end the run in an error; the make skill's retry would then find
        this run's own young lock and answer duplicate, and no run would work that day."""
        wrap = self.wrap('case " $* " in *" push "*) : > "$MARK/pushed" ;; *" ls-remote "*) '
                         '[ ! -e "$MARK/pushed" ] || { %s; } ;; esac' % UNREACHABLE)
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout), (0, "acquired\n"), p.stderr)
            self.assertTrue(os.path.exists(os.path.join(wrap, "marks", "pushed")))
            self.assertEqual(gh.calls(), [])
            self.assert_lock_commit(remote_ref(self.bare, LOCK), LOCK, self.main)
            p = self.lock(gh)
            self.assertEqual(p.stdout.strip(), "duplicate", p.stderr)

    def test_an_unreadable_origin_after_a_failed_push_is_an_error(self):
        wrap = self.wrap('case " $* " in *" push "*) : > "$MARK/pushed"; echo "fatal: the proxy said no" >&2; exit 128 ;; '
                         '*" ls-remote "*) [ ! -e "$MARK/pushed" ] || { %s; } ;; esac' % UNREACHABLE)
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout), (1, ""), p.stderr)
            self.assertIn("cannot read %s after the push: fatal: unable to access: Connection reset" % LOCK, p.stderr)
            self.assertIn("fatal: the proxy said no", p.stderr)
            self.assertEqual(gh.calls(), [])
        self.assertEqual(remote_ref(self.bare, LOCK), "")

    def test_no_push_url_is_an_error(self):
        wrap = self.wrap('case " $* " in *" get-url "*) echo "error: no such remote" >&2; exit 2 ;; esac')
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout), (1, ""), p.stderr)
            self.assertIn("cannot create %s: cannot read the push URL of origin: error: no such remote" % LOCK, p.stderr)
        self.assertEqual(remote_ref(self.bare, LOCK), "")

    def test_a_pull_list_that_is_not_json_is_an_error(self):
        plant_lock(self.bare, LOCK, 120)
        with FakeGh([{"method": "GET", "path": R + "/pulls", "raw": True, "body": "<html>proxy</html>"}]) as gh:
            p = self.lock(gh)
            self.assertEqual((p.returncode, p.stdout), (1, ""), p.stderr)
            self.assertIn("cannot read the pull request list", p.stderr)

    def test_a_resume_push_git_reports_done_needs_no_second_read(self):
        old = plant_lock(self.bare, LOCK, 120)
        wrap = self.wrap(RESUME_PUSH + '\n[ -z "$resume" ] || : > "$MARK/resumed"\n'
                         'case " $* " in *" ls-remote "*) [ ! -e "$MARK/resumed" ] || { %s; } ;; esac' % UNREACHABLE)
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "resume"), p.stderr)
            self.assertNotIn("warning", p.stderr)
        self.assertTrue(os.path.exists(os.path.join(wrap, "marks", "resumed")))
        self.assert_lock_commit(remote_ref(self.bare, LOCK), LOCK, old, resume=True)

    def test_a_resume_whose_lock_is_gone_after_the_push_is_a_duplicate(self):
        """The resume push fails and the lock branch is gone on origin: another run moved or removed it,
        so this run does not resume."""
        plant_lock(self.bare, LOCK, 120)
        wrap = self.wrap(RESUME_PUSH + '\nif [ -n "$resume" ]; then "$REAL" --git-dir %s update-ref -d refs/heads/%s; '
                         'echo "error: failed to push some refs" >&2; exit 1; fi' % (shell_quote(self.bare), LOCK))
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "duplicate"), p.stderr)
            self.assertIn("another run refreshed the lock first", p.stderr)
        self.assertEqual(remote_ref(self.bare, LOCK), "")

    def test_a_resume_with_origin_unreadable_after_the_push_resumes_anyway(self):
        """The resume push fails and origin cannot be read after it, 3 times: as when the refresh commit
        cannot be made, the run resumes (the lock stays at the old commit)."""
        old = plant_lock(self.bare, LOCK, 120)
        wrap = self.wrap(RESUME_PUSH + '\nif [ -n "$resume" ]; then : > "$MARK/resumed"; '
                         'echo "fatal: the proxy said no" >&2; exit 128; fi\n'
                         'case " $* " in *" ls-remote "*) [ ! -e "$MARK/resumed" ] || { %s; } ;; esac' % UNREACHABLE)
        with FakeGh(NO_PRS) as gh:
            p = self.lock(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "resume"), p.stderr)
            self.assertIn("could not refresh the lock: fatal: the proxy said no", p.stderr)
        self.assertEqual(remote_ref(self.bare, LOCK), old)



class TrackingRefTest(LockCase):
    """git 2.56 (GitHub's runner, 2026-11) writes refs/remotes/origin/<branch> after a push to the URL of
    origin; git 2.43 does not. tracking_git acts like the newer git, so these tests fail when lock.sh does
    not put the clone's remote-tracking refs back (the unit-tests failure of template PR #13)."""

    def lock_t(self, gh, *args, **kw):
        return self.lock(gh, *args, path_first=tracking_git(os.path.join(self.tmp.name, "trackgit")), **kw)

    def test_a_git_that_writes_tracking_refs_leaves_the_clone_as_it_was(self):
        """Acquired, duplicate, resume and a one-brief take: no local ref appears, none moves."""
        before = local_state(self.root)
        with FakeGh(NO_PRS) as gh:
            for kw, want in (({}, "acquired"), ({}, "duplicate"), ({"now": int(time.time()) + 3600 * 3}, "resume")):
                p = self.lock_t(gh, **kw)
                self.assertEqual((p.returncode, p.stdout.strip()), (0, want), p.stderr)
                self.assertEqual(local_state(self.root), before, want)
            p = self.lock_t(gh, "make", DAY, "--brief", BRIEF, now=int(time.time()) + 3600 * 6)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "acquired"), p.stderr)
            self.assertEqual(local_state(self.root), before, "--brief")
        self.assertNotIn("lock", before["refs"])
        self.assertNotEqual(remote_ref(self.bare, BRIEF_LOCK), "")

    def test_a_tracking_ref_that_was_there_is_put_back(self):
        """The session had fetched the lock branch before: its remote-tracking ref keeps its old value."""
        run_git("-C", self.root, "update-ref", "refs/remotes/origin/" + LOCK, self.main)
        before = local_state(self.root)
        self.assertIn(LOCK, before["refs"])
        with FakeGh(NO_PRS) as gh:
            p = self.lock_t(gh)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "acquired"), p.stderr)
        self.assertNotEqual(remote_ref(self.bare, LOCK), self.main)
        self.assertEqual(local_state(self.root), before)

    def test_origin_head_stays_a_symbolic_ref(self):
        """refs/remotes/origin/HEAD points at origin/main and is never rewritten as a plain ref."""
        run_git("-C", self.root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        before = local_state(self.root)
        with FakeGh(NO_PRS) as gh:
            p = self.lock_t(gh)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "acquired"), p.stderr)
        self.assertEqual(local_state(self.root), before)
        self.assertEqual(run_git("-C", self.root, "symbolic-ref", "refs/remotes/origin/HEAD").stdout.strip(),
                         "refs/remotes/origin/main")

class BriefLockTest(LockCase):
    """--brief: the daily lock is read before the brief lock is taken and again after it is created."""

    def brief(self, gh, **kw):
        return self.lock(gh, "make", DAY, "--brief", BRIEF, **kw)

    def daily_appears_at_push(self, minutes, extra=""):
        """A git whose first push first makes the daily lock (dated minutes ago) appear on origin, as
        when the daily run takes it between this run's first read and its push."""
        daily = plant_lock(self.bare, "spare-daily", minutes, message="lock " + LOCK)
        body = ('case " $* " in *" push "*) if [ ! -e "$MARK/daily" ]; then : > "$MARK/daily"; '
                '"$REAL" --git-dir %s update-ref refs/heads/%s %s; fi ;; esac\n%s'
                % (shell_quote(self.bare), LOCK, daily, extra))
        return git_script(os.path.join(self.tmp.name, "wrap"), body), daily

    def test_a_daily_lock_taken_meanwhile_makes_it_give_way(self):
        before = local_state(self.root)
        wrap, daily = self.daily_appears_at_push(0)
        with FakeGh(NO_PRS) as gh:
            p = self.brief(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "duplicate"), p.stderr)
            self.assertIn("the daily make run of %s took %s meanwhile (age: 0 minutes)" % (DAY, LOCK), p.stderr)
            self.assertIn("removed %s, so the daily run works the brief" % BRIEF_LOCK, p.stderr)
            self.assertEqual(gh.calls(), [])
        self.assertEqual(remote_ref(self.bare, BRIEF_LOCK), "", "the daily list does not skip the brief")
        self.assertEqual(remote_ref(self.bare, LOCK), daily)
        self.assertEqual(local_state(self.root), before)

    def test_a_stale_daily_lock_seen_after_the_push_does_not_matter(self):
        wrap, _ = self.daily_appears_at_push(120)
        with FakeGh(NO_PRS) as gh:
            p = self.brief(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "acquired"), p.stderr)
        self.assert_lock_commit(remote_ref(self.bare, BRIEF_LOCK), BRIEF_LOCK, self.main)

    def test_a_brief_lock_that_cannot_be_removed_stays_and_answers_duplicate(self):
        wrap, _ = self.daily_appears_at_push(0, 'for a in "$@"; do case "$a" in :refs/heads/*) '
                                                'echo "fatal: the proxy said no" >&2; exit 128 ;; esac; done')
        with FakeGh(NO_PRS) as gh:
            p = self.brief(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "duplicate"), p.stderr)
            self.assertIn("cannot remove %s:" % BRIEF_LOCK, p.stderr)
            self.assertIn("the daily list skips the brief today", p.stderr)
        self.assert_lock_commit(remote_ref(self.bare, BRIEF_LOCK), BRIEF_LOCK, self.main)

    def test_a_second_read_that_fails_answers_acquired(self):
        wrap = git_script(os.path.join(self.tmp.name, "wrap"),
                          'case " $* " in *" push "*) : > "$MARK/pushed" ;; *" ls-remote "*) '
                          '[ ! -e "$MARK/pushed" ] || { %s; } ;; esac' % UNREACHABLE)
        with FakeGh(NO_PRS) as gh:
            p = self.brief(gh, path_first=wrap)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "acquired"), p.stderr)
            self.assertIn("warning: cannot read %s: fatal: unable to access: Connection reset" % LOCK, p.stderr)
            self.assertIn("acquired all the same", p.stderr)
        self.assertTrue(remote_ref(self.bare, BRIEF_LOCK))

    def test_an_unreadable_daily_lock_before_the_push_is_an_error(self):
        plant_lock(self.bare, LOCK, 5)
        for body, text in (('case " $* " in *" ls-remote "*) %s ;; esac' % UNREACHABLE, "cannot read %s: fatal" % LOCK),
                           ('f=; for a in "$@"; do [ "$a" != fetch ] || f=1; done\n'
                            'for a in "$@"; do [ -z "$f" ] || [ "$a" != refs/heads/%s ] || '
                            '{ echo "fatal: the proxy said no" >&2; exit 128; }; done' % LOCK,
                            "cannot read the daily lock commit: fatal: the proxy said no")):
            with self.subTest(text=text), FakeGh(NO_PRS) as gh:
                wrap = git_script(os.path.join(self.tmp.name, "wrap-%d" % len(text)), body)
                p = self.brief(gh, path_first=wrap)
                self.assertEqual((p.returncode, p.stdout), (1, ""), p.stderr)
                self.assertIn(text, p.stderr)
                self.assertEqual(remote_ref(self.bare, BRIEF_LOCK), "")


class ConcurrencyTest(LockCase):
    """Several sessions (one clone each) take the same lock at the same time."""
    PARTIES = 6
    ROUNDS = 12

    def setUp(self):
        super().setUp()
        self.clones = [clone(self.bare, os.path.join(self.tmp.name, "c%d" % i)) for i in range(self.PARTIES)]
        self.barrier = os.path.join(self.tmp.name, "barrier")

    def day(self, n):
        return (datetime.date(2026, 10, 1) + datetime.timedelta(days=n)).isoformat()

    def take(self, gh, day, *extra, **kw):
        res = run_parallel(self.clones, ("make", day) + extra, lock_env(gh, **kw))
        for word, err, rc in res:
            self.assertEqual(rc, 0, err)
        return sorted(r[0] for r in res), res

    def test_parallel_takes_give_one_acquired(self):
        with FakeGh(NO_PRS) as gh:
            for n in range(self.ROUNDS):
                words, res = self.take(gh, self.day(n))
                self.assertEqual(words, ["acquired"] + ["duplicate"] * (self.PARTIES - 1), res)
                self.assertTrue(remote_ref(self.bare, "claude/make/%s/lock" % self.day(n)))

    def test_a_forced_race_on_create_gives_one_acquired(self):
        """Every push waits in origin's pre-receive hook until all have arrived, so every run read the
        ref as absent and the server's own check decides."""
        barrier_hook(self.bare, self.PARTIES, self.barrier)
        with FakeGh(NO_PRS) as gh:
            for n in range(6):
                words, res = self.take(gh, self.day(n))
                self.assertEqual(words, ["acquired"] + ["duplicate"] * (self.PARTIES - 1), res)

    def test_the_same_second_gives_one_acquired(self):
        """All runs build their lock commit with the same time, tree, parent and identity: only the nonce
        tells them apart. Without it git would answer "up to date" to the later pushes."""
        now = int(time.time())
        with FakeGh(NO_PRS) as gh:
            for n in range(6):
                words, res = self.take(gh, self.day(n), now=now)
                self.assertEqual(words, ["acquired"] + ["duplicate"] * (self.PARTIES - 1), res)
                self.assertEqual(commit(self.bare, remote_ref(self.bare, "claude/make/%s/lock" % self.day(n)))["ct"],
                                 now)
        barrier_hook(self.bare, self.PARTIES, self.barrier)
        with FakeGh(NO_PRS) as gh:
            for n in range(6, 10):
                words, res = self.take(gh, self.day(n), now=now)
                self.assertEqual(words, ["acquired"] + ["duplicate"] * (self.PARTIES - 1), res)

    def test_parallel_takes_with_the_main_fallback_give_one_acquired(self):
        wrap = git_wrapper(os.path.join(self.tmp.name, "wrap"), "commit-tree")
        with FakeGh(NO_PRS) as gh:
            for n in range(4):
                words, res = self.take(gh, self.day(n), path_first=wrap)
                self.assertEqual(words, ["acquired"] + ["duplicate"] * (self.PARTIES - 1), res)
        barrier_hook(self.bare, self.PARTIES, self.barrier)
        with FakeGh(NO_PRS) as gh:
            for n in range(4, 8):
                words, res = self.take(gh, self.day(n), path_first=wrap)
                self.assertEqual(words, ["acquired"] + ["duplicate"] * (self.PARTIES - 1), res)

    def test_parallel_resumes_give_one_resume(self):
        with FakeGh(NO_PRS) as gh:
            for n in range(8):
                ref = "claude/make/%s/lock" % self.day(n)
                old = plant_lock(self.bare, ref, 120)
                words, res = self.take(gh, self.day(n))
                self.assertEqual(words, ["duplicate"] * (self.PARTIES - 1) + ["resume"], res)
                self.assertEqual(commit(self.bare, remote_ref(self.bare, ref))["parents"], [old])

    def test_a_forced_race_on_resume_gives_one_resume(self):
        barrier_hook(self.bare, self.PARTIES, self.barrier)
        with FakeGh(NO_PRS) as gh:
            for n in range(5):
                ref = "claude/make/%s/lock" % self.day(n)
                old = plant_lock(self.bare, ref, 120)
                words, res = self.take(gh, self.day(n))
                self.assertEqual(words, ["duplicate"] * (self.PARTIES - 1) + ["resume"], res)
                refreshed = [e for w, e, _ in res if "another run refreshed the lock first" in e]
                self.assertEqual(len(refreshed), self.PARTIES - 1, "every loser read the old lock, then lost the lease")
                self.assertEqual(commit(self.bare, remote_ref(self.bare, ref))["parents"], [old])

    def test_a_one_brief_run_and_the_daily_run_never_both_work_the_brief(self):
        """The daily run and a one-brief run start together, many times. The daily run reads the brief
        locks after it took its own lock (card.sh due); here it reads them right after lock.sh, the
        earliest it could. Either the one-brief run gives way (and leaves no brief lock), or the daily
        run sees the brief lock and skips the brief: never both work it."""
        daily_clone, brief_clone = self.clones[0], self.clones[1]
        with FakeGh(NO_PRS) as gh:
            env = lock_env(gh)
            for n in range(16):
                day = self.day(n)
                brief_lock = "claude/make/%s/%s-lock" % (day, BRIEF)
                daily = subprocess.Popen(
                    ["bash", "-c", 'scripts/lock.sh make "$1" && git ls-remote origin "refs/heads/$2"', "_", day,
                     brief_lock], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=daily_clone)
                one = subprocess.Popen(["scripts/lock.sh", "make", day, "--brief", BRIEF], stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True, env=env, cwd=brief_clone)
                d_out, d_err = daily.communicate(timeout=120)
                b_out, b_err = one.communicate(timeout=120)
                self.assertEqual(daily.returncode, 0, d_err)
                self.assertEqual(one.returncode, 0, b_err)
                d_lines = d_out.split("\n")
                self.assertEqual(d_lines[0], "acquired", d_err)
                daily_saw_brief_lock = brief_lock in d_out
                self.assertIn(b_out.strip(), ("acquired", "duplicate"), b_err)
                if b_out.strip() == "acquired":
                    self.assertTrue(daily_saw_brief_lock, "both runs would work the brief: %s / %s" % (d_err, b_err))
                else:
                    self.assertEqual(remote_ref(self.bare, brief_lock), "", b_err)

    def test_parallel_one_brief_takes_give_one_acquired(self):
        with FakeGh(NO_PRS) as gh:
            for n in range(6):
                words, res = self.take(gh, self.day(n), "--brief", "B-2026w40-01")
                self.assertEqual(words, ["acquired"] + ["duplicate"] * (self.PARTIES - 1), res)


if __name__ == "__main__":
    unittest.main()
