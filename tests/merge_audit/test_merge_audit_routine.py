"""Rule 4 of scripts/control/merge_audit.py leaves out two routine shapes (review of template PR #1, finding M1):
a wake or pause rename on a plan or intake pull request, and the weekly scorecard by the control App. Before
the fix, every Day 0 intake, every plan that woke or paused an agent, and every weekly scorecard opened the
incident page "PR #<n> merged owner-only paths that only you change". Every near miss still pages.

A rename is left out only when it is exact: the entry's blob id equals the old file's at the merge base. GitHub
counts no lines for a file it reads as binary, so an edit can show 0 and 0 (finding R2-L7 of the second Owner Desk
review; COMPAT.md items 218 and 227)."""

import hashlib
import unittest

from tests.control_lib.fakes import FakeGh
from tests.merge_audit import support as s

from control import merge_audit  # noqa: E402
from lib import spec  # noqa: E402

AGENT_TITLE = "page: PR #2 merged owner-only paths that only you change"
APP = "mkt-control-acme[bot]"
DAY = "2026-10-30"
REPO = {"full_name": s.SLUG}
FOUNDATION = spec.foundation_agents("B2B SaaS")
WOKEN = "seo_strategist"
BASE_SHA = "1" * 40     # the pull request record's base.sha
MERGE_BASE = "2" * 40   # the merge base GET compare/<base>...<head> answers
COMPARE = s.R + "/compare/%s...%s" % (BASE_SHA, s.HEAD)


def blob(name):
    """The blob id of an agent file's text in these tests (git's blob hash of its bytes)."""
    data = ("---\nname: %s\n---\nThe agent's text.\n" % name.rsplit("/", 1)[-1][:-3]).encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def base_files():
    """The contents store of the fake gh: every agent file of the spec, in both folders, at the merge base."""
    out = {}
    for aid in spec.agent_ids():
        for path in ("agents-dormant/%s.md" % aid, ".claude/agents/%s.md" % aid):
            out["%s:%s" % (MERGE_BASE, path)] = {"content": "agent text", "sha": blob(path)}
    return out


def pr(**kw):
    """A pull request of this repository: its head and its base name the same repository."""
    head_repo = kw.pop("head_repo", REPO)
    base_sha = kw.pop("base_sha", BASE_SHA)
    p = s.pr(**kw)
    p["head"]["repo"] = dict(head_repo) if head_repo is not None else None
    p["base"]["repo"] = dict(p["base"]["repo"], **REPO)
    if base_sha is not None:
        p["base"]["sha"] = base_sha
    return p


def mv(new, old, add=0, dele=0, **extra):
    """A renamed file as GET pulls/<n>/files lists it, with GitHub's line counts and its blob id at the head. With no
    changed lines and no sha given, the head's blob is the old file's: an exact rename."""
    f = s.changed(new, "renamed", previous=old)
    f.update(additions=add, deletions=dele, changes=add + dele, sha=blob(old))
    f.update(extra)
    return f


def wake(aid=WOKEN):
    return mv(".claude/agents/%s.md" % aid, "agents-dormant/%s.md" % aid)


def pause(aid=WOKEN):
    return mv("agents-dormant/%s.md" % aid, ".claude/agents/%s.md" % aid)


def plan_pr(branch="claude/plan/2026-w45", **kw):
    return pr(author=s.BOT, branch=branch, **kw)


def scorecard_pr(author=APP, branch="control/scorecard/" + DAY, changed_files=1, **kw):
    return pr(author=author, branch=branch, changed_files=changed_files, **kw)


def scorecard_file(day=DAY, status="added"):
    return s.changed("ledger/scorecards/%s.md" % day, status)


def compare_route(merge_base=MERGE_BASE, **extra):
    route = {"method": "GET", "path": COMPARE, "body": {"merge_base_commit": {"sha": merge_base}}}
    route.update(extra)
    return route


class Case(unittest.TestCase):
    def audit(self, pull, files, reviews=None, commits=(), extra_routes=None, store=None, calls=False, **env):
        routes = s.routes(pull=pull, reviews=[s.review()] if reviews is None else reviews, files=files,
                          commits=commits)
        routes = (list(extra_routes) if extra_routes is not None else [compare_route()]) + routes
        with FakeGh(routes, base_files() if store is None else store) as fake:
            with fake.patched():
                res, code = merge_audit.run(s.N, env=s.env(**env))
            out = (res, code, s.posts(fake, pages_only=True))
            return out + (fake.calls(),) if calls else out

    def assertQuiet(self, pull, files, **env):
        res, code, pages = self.audit(pull, files, **env)
        self.assertEqual([p["body"]["title"] for p in pages], [])
        self.assertEqual(code, 0, res)
        self.assertNotIn(merge_audit.AGENT_OWNER_PATHS, res["findings"])
        return res

    def assertPages(self, pull, files, **env):
        res, code, pages = self.audit(pull, files, **env)
        titles = [p["body"]["title"] for p in pages]
        self.assertIn(AGENT_TITLE, titles, res)
        self.assertEqual(code, 0, res)
        return [p["body"]["body"] for p in pages if p["body"]["title"] == AGENT_TITLE][0]


class RoutineMergesTest(Case):
    """Cases A to D of the review's probe give no page now."""

    def test_a_plan_that_wakes_an_agent(self):
        res = self.assertQuiet(plan_pr(), [wake(), s.changed("memory/enable-list.yaml"),
                                           s.changed("plan/2026-w45.md")])
        self.assertEqual(res["result"], "approved")
        self.assertIn("pull request #2: rule 4 left out 1 wake or pause rename", res["notes"])

    def test_b_a_plan_that_pauses_an_agent(self):
        self.assertQuiet(plan_pr(branch="claude/plan/2026-w46"), [pause(), s.changed("memory/enable-list.yaml")])

    def test_c_the_day0_intake_wakes_the_foundation_twelve(self):
        self.assertEqual(len(FOUNDATION), 12)
        files = [s.changed("memory/00-intake.md"), s.changed("memory/enable-list.yaml"),
                 s.changed("plan/foundation.md", "added")] + [wake(a) for a in FOUNDATION]
        res = self.assertQuiet(plan_pr(branch="claude/intake/2026-10-31", changed_files=len(files)), files)
        self.assertIn("pull request #2: rule 4 left out 12 wake or pause renames", res["notes"])

    def test_d_the_weekly_scorecard_by_the_control_app(self):
        for login in (APP, "mkt-control-acme", "MKT-CONTROL-ACME[bot]"):
            with self.subTest(variable=login):
                res = self.assertQuiet(scorecard_pr(), [scorecard_file()], MKT_CONTROL_BOT_LOGIN=login)
                self.assertEqual(res["result"], "not-machine")
                self.assertIn("pull request #2: rule 4 left out the weekly scorecard file", res["notes"])
        self.assertQuiet(scorecard_pr(), [scorecard_file(status="modified")], MKT_CONTROL_BOT_LOGIN=APP)

    def test_e_a_plan_without_a_rename_never_paged(self):
        self.assertQuiet(plan_pr(), [s.changed("memory/enable-list.yaml"), s.changed("plan/2026-w45.md")])


class RenameNearMissTest(Case):
    """Only a pure wake or pause rename on a plan or intake branch of this repository is left out."""

    def test_a_rename_with_changed_lines_pages(self):
        for f in (wake_with(add=1), wake_with(dele=2), wake_with(add=1, dele=1)):
            with self.subTest(additions=f["additions"], deletions=f["deletions"]):
                body = self.assertPages(plan_pr(), [f])
                self.assertIn("- Owner-only path: `.claude/agents/%s.md`" % WOKEN, body)
                self.assertIn("- Owner-only path: `agents-dormant/%s.md`" % WOKEN, body)

    def test_a_rename_without_line_counts_pages(self):
        """GitHub lists additions and deletions on every file; without them the audit cannot tell (fail closed)."""
        bare = s.changed(".claude/agents/%s.md" % WOKEN, "renamed", previous="agents-dormant/%s.md" % WOKEN)
        self.assertPages(plan_pr(), [bare])
        self.assertPages(plan_pr(), [dict(wake(), additions=None)])
        self.assertPages(plan_pr(), [dict(wake(), deletions=False)])
        self.assertPages(plan_pr(), [dict(wake(), changes=3)])

    def test_a_rename_between_different_ids_or_folders_pages(self):
        for f in (mv(".claude/agents/cmo.md", "agents-dormant/%s.md" % WOKEN),
                  mv("agents-dormant/cmo.md", "agents-dormant/%s.md" % WOKEN),
                  mv(".claude/agents/cmo.md", ".claude/agents/%s.md" % WOKEN),
                  mv(".claude/agents/%s.md" % WOKEN, "drafts/%s.md" % WOKEN),
                  mv(".claude/agents/not_in_the_spec.md", "agents-dormant/not_in_the_spec.md"),
                  mv(".claude/agents/%s.txt" % WOKEN, "agents-dormant/%s.txt" % WOKEN)):
            with self.subTest(rename=f["previous_filename"] + " -> " + f["filename"]):
                self.assertPages(plan_pr(), [f])

    def test_a_wake_shaped_add_or_delete_pages(self):
        self.assertPages(plan_pr(), [s.changed(".claude/agents/%s.md" % WOKEN, "added")])
        self.assertPages(plan_pr(), [s.changed("agents-dormant/%s.md" % WOKEN, "removed")])
        self.assertPages(plan_pr(), [dict(wake(), status="copied")])

    def test_a_rename_on_another_branch_pages(self):
        for branch in ("claude/make/2026-10-20/B-2026w43-01", "claude/planx/2026-w45", "claude/plan", "plan/2026-w45",
                       "owner/plan/2026-w45", "control/scorecard/" + DAY, "eng/plan/2026-w45"):
            with self.subTest(branch=branch):
                self.assertPages(plan_pr(branch=branch), [wake()])

    def test_a_rename_from_a_fork_pages(self):
        for head_repo in ({"full_name": "someone-else/mkt-demo"}, None, {}):
            with self.subTest(head_repo=head_repo):
                self.assertPages(plan_pr(head_repo=head_repo), [wake()])

    def test_an_extra_owner_path_next_to_the_renames_still_pages(self):
        body = self.assertPages(plan_pr(), [wake(), wake("cmo"), s.changed("scripts/wake.py"),
                                            s.changed("memory/enable-list.yaml")])
        self.assertIn("changed 1 owner-only path,", body)
        self.assertIn("- Owner-only path: `scripts/wake.py`", body)
        self.assertNotIn(".claude/agents/", body, "the routine renames are left out of the page")

    def test_a_cut_file_list_still_pages(self):
        body = self.assertPages(plan_pr(changed_files=5), [wake()])
        self.assertIn("GitHub listed 1 of the 5 changed files", body)

    def test_your_own_rename_on_an_owner_branch_still_pages_as_yours(self):
        res, code, pages = self.audit(pr(author=s.OWNER, branch="owner/wake"), [wake()])
        self.assertEqual([p["body"]["title"] for p in pages], ["page: your PR #2 changed owner-only paths"])


class ExactRenameTest(Case):
    """A rename with no changed lines is left out only when its blob id at the head is the old file's at the merge
    base. A binary edit shows 0 and 0 too (finding R2-L7; protected-paths pairs only the same blob with -M100%)."""

    HINT = "could not show that the file kept every byte"

    def test_a_binary_edit_rename_pages(self):
        """GitHub lists a binary file's rename with an edit as renamed, 0 additions, 0 deletions, 0 changes."""
        for f in (wake(), pause()):
            edited = dict(f, sha="9" * 40)
            with self.subTest(rename=f["previous_filename"] + " -> " + f["filename"]):
                body = self.assertPages(plan_pr(), [edited, s.changed("memory/enable-list.yaml")])
                self.assertIn("- Owner-only path: `%s`" % f["filename"], body)
                self.assertIn("- Owner-only path: `%s`" % f["previous_filename"], body)
                self.assertIn("1 of the changes is a wake or pause rename", body)
                self.assertIn(self.HINT, body)
        res, _code, _pages = self.audit(plan_pr(), [dict(wake(), sha="9" * 40)])
        self.assertIn("pull request #2: 1 rename of an agent file with no changed lines could not be shown exact "
                      "(the blob ids differ or could not be read): rule 4 counts it", res["notes"])

    def test_one_edited_rename_among_exact_ones_pages_for_that_one_only(self):
        files = [wake(a) for a in FOUNDATION]
        files[3] = dict(files[3], sha=blob("agents-dormant/%s.md" % FOUNDATION[4]))   # another agent's text
        body = self.assertPages(plan_pr(branch="claude/intake/2026-10-31", changed_files=len(files)), files)
        self.assertIn("changed 2 owner-only paths,", body)
        self.assertIn("- Owner-only path: `.claude/agents/%s.md`" % FOUNDATION[3], body)
        self.assertNotIn(FOUNDATION[0], body)

    def test_an_exact_rename_still_does_not_page(self):
        res, _code, _pages, calls = self.audit(plan_pr(), [wake(), pause("cmo")], calls=True)
        self.assertEqual(res["findings"], [])
        self.assertIn("pull request #2: rule 4 left out 2 wake or pause renames", res["notes"])
        self.assertQuiet(plan_pr(), [dict(wake(), sha=wake()["sha"].upper())])
        reads = [c["path"].split("?") for c in calls if c["method"] == "GET"]
        self.assertEqual([p for p in reads if p[0] == COMPARE], [[COMPARE]], "the merge base is read once")
        self.assertEqual(sorted(p[0] for p in reads if "/contents/" in p[0]),
                         [s.R + "/contents/.claude/agents/cmo.md", s.R + "/contents/agents-dormant/%s.md" % WOKEN])
        self.assertTrue(all(p[1] == "ref=" + MERGE_BASE for p in reads if "/contents/" in p[0]))

    def test_the_day0_intake_reads_the_merge_base_once(self):
        files = [wake(a) for a in FOUNDATION]
        res, _code, pages, calls = self.audit(plan_pr(branch="claude/intake/2026-10-31", changed_files=12), files,
                                              calls=True)
        self.assertEqual(pages, [])
        self.assertEqual(len([c for c in calls if c["path"].split("?")[0] == COMPARE]), 1)
        self.assertEqual(len([c for c in calls if "/contents/" in c["path"]]), 12)

    def test_without_a_blob_id_it_pages(self):
        for sha in (None, "", "not-a-sha", "a" * 39, 7):
            f = wake()
            if sha is None:
                del f["sha"]
            else:
                f["sha"] = sha
            with self.subTest(sha=sha):
                self.assertIn(self.HINT, self.assertPages(plan_pr(), [f]))

    def test_without_a_readable_merge_base_it_pages(self):
        cases = {
            "no base sha in the record": dict(pull=plan_pr(base_sha=None)),
            "a base sha that is not one": dict(pull=plan_pr(base_sha="main")),
            "compare answers 404": dict(extra_routes=[compare_route(status=404, body={"message": "Not Found"})]),
            "compare answers 500": dict(extra_routes=[compare_route(status=500, body={"message": "oops"})]),
            "no merge base in the answer": dict(extra_routes=[{"method": "GET", "path": COMPARE, "body": {}}]),
            "a merge base that is not a sha": dict(extra_routes=[compare_route(merge_base="main")]),
            "no compare route": dict(extra_routes=[]),
        }
        for name, kw in cases.items():
            with self.subTest(case=name):
                pull = kw.pop("pull", plan_pr())
                res, code, pages = self.audit(pull, [wake()], **kw)
                titles = [p["body"]["title"] for p in pages]
                self.assertIn(AGENT_TITLE, titles, res)
                self.assertIn(self.HINT, [p["body"]["body"] for p in pages if p["body"]["title"] == AGENT_TITLE][0])

    def test_without_a_readable_base_blob_it_pages(self):
        old = "agents-dormant/%s.md" % WOKEN
        key = "%s:%s" % (MERGE_BASE, old)
        not_a_file = [{"method": "GET", "path": s.R + "/contents/" + old,
                       "body": {"type": kind, "sha": blob(old)}} for kind in ("symlink", "dir", "submodule")]
        cases = {
            "the old file is not at the merge base": dict(store={}),
            "a blob id that is not one": dict(store={key: {"content": "x", "sha": "zz"}}),
            "contents answers 500": dict(extra_routes=[compare_route(), {
                "method": "GET", "path": s.R + "/contents/" + old, "status": 500, "body": {"message": "oops"}}]),
        }
        for n, route in enumerate(not_a_file):
            cases["the old path is a %s" % route["body"]["type"]] = dict(extra_routes=[compare_route(), route])
        for name, kw in cases.items():
            with self.subTest(case=name):
                self.assertIn(self.HINT, self.assertPages(plan_pr(), [wake()], **kw))

    def test_the_old_file_of_another_merge_base_does_not_count(self):
        """The blob is read at the merge base GitHub's compare names, not at the base or the head."""
        moved = {"%s:%s" % (BASE_SHA, k.split(":", 1)[1]): v for k, v in base_files().items()}
        moved.update({"%s:%s" % (s.HEAD, k.split(":", 1)[1]): v for k, v in base_files().items()})
        self.assertIn(self.HINT, self.assertPages(plan_pr(), [wake()], store=moved))

    def test_a_scorecard_needs_no_blob(self):
        res, _code, pages, calls = self.audit(scorecard_pr(), [scorecard_file()], calls=True,
                                              MKT_CONTROL_BOT_LOGIN=APP)
        self.assertEqual(pages, [])
        self.assertEqual([c for c in calls if c["path"].split("?")[0] == COMPARE or "/contents/" in c["path"]], [])

    def test_a_rename_with_changed_lines_reads_no_blob(self):
        res, _code, _pages, calls = self.audit(plan_pr(), [wake_with(add=1)], calls=True)
        self.assertIn(merge_audit.AGENT_OWNER_PATHS, res["findings"])
        self.assertEqual([c for c in calls if c["path"].split("?")[0] == COMPARE or "/contents/" in c["path"]], [])
        self.assertNotIn("could not be shown exact", " ".join(res["notes"]))


class ScorecardNearMissTest(Case):
    """Only ledger/scorecards/<date>.md, alone, from control/scorecard/<the same date>, by the control App."""

    def test_an_extra_file_pages(self):
        self.assertPages(scorecard_pr(changed_files=2), [scorecard_file(), s.changed("control/trust.yaml")],
                         MKT_CONTROL_BOT_LOGIN=APP)
        self.assertPages(scorecard_pr(changed_files=2), [scorecard_file(), scorecard_file("2026-10-23")],
                         MKT_CONTROL_BOT_LOGIN=APP)
        # GitHub's count says two files although one is listed: a cut list.
        self.assertPages(scorecard_pr(changed_files=2), [scorecard_file()], MKT_CONTROL_BOT_LOGIN=APP)
        self.assertPages(scorecard_pr(changed_files=None), [scorecard_file()], MKT_CONTROL_BOT_LOGIN=APP)

    def test_a_wrong_date_pages(self):
        for branch, day in (("control/scorecard/2026-10-31", DAY), ("control/scorecard/" + DAY, "2026-10-31"),
                            ("control/scorecard/2026-02-30", "2026-02-30")):
            with self.subTest(branch=branch, file=day):
                self.assertPages(scorecard_pr(branch=branch), [scorecard_file(day)], MKT_CONTROL_BOT_LOGIN=APP)

    def test_a_wrong_author_pages(self):
        for author in ("mkt-control-other[bot]", "mkt-control-acme", s.OWNER + "x", "github-actions[bot]"):
            with self.subTest(author=author):
                self.assertPages(scorecard_pr(author=author), [scorecard_file()], MKT_CONTROL_BOT_LOGIN=APP)

    def test_a_wrong_branch_pages(self):
        for branch in ("control/scorecards/" + DAY, "claude/scorecard/" + DAY, "control/scorecard/%s/x" % DAY,
                       "scorecard/" + DAY):
            with self.subTest(branch=branch):
                self.assertPages(scorecard_pr(branch=branch), [scorecard_file()], MKT_CONTROL_BOT_LOGIN=APP)

    def test_a_removed_or_renamed_scorecard_pages(self):
        self.assertPages(scorecard_pr(), [scorecard_file(status="removed")], MKT_CONTROL_BOT_LOGIN=APP)
        moved = s.changed("ledger/scorecards/%s.md" % DAY, "renamed", previous="ledger/usage.md")
        self.assertPages(scorecard_pr(), [moved], MKT_CONTROL_BOT_LOGIN=APP)

    def test_a_fork_pages(self):
        self.assertPages(scorecard_pr(head_repo={"full_name": "someone-else/mkt-demo"}), [scorecard_file()],
                         MKT_CONTROL_BOT_LOGIN=APP)

    def test_a_machine_account_commit_pages(self):
        commit = s.commit("e" * 40, login=s.BOT)
        res, code, pages = self.audit(scorecard_pr(), [scorecard_file()], reviews=[], commits=[commit],
                                      MKT_CONTROL_BOT_LOGIN=APP)
        self.assertIn(AGENT_TITLE, [p["body"]["title"] for p in pages])

    def test_without_the_control_login_it_pages_and_says_why(self):
        for value in (None, "", "not a login"):
            with self.subTest(value=value):
                body = self.assertPages(scorecard_pr(), [scorecard_file()], MKT_CONTROL_BOT_LOGIN=value)
                self.assertIn("It has the shape of the weekly scorecard pull request, but the variable "
                              "`MKT_CONTROL_BOT_LOGIN` is not set", body)
        # A pull request of another shape gets no such line.
        body = self.assertPages(scorecard_pr(branch="control/other/" + DAY), [scorecard_file()])
        self.assertNotIn("weekly scorecard", body)


class PureHelpersTest(unittest.TestCase):
    def facts(self, **kw):
        return merge_audit.facts(pr(**kw))

    def test_facts_read_both_repositories(self):
        f = self.facts()
        self.assertEqual((f["head_repo"], f["base_repo"]), (s.SLUG.lower(), s.SLUG.lower()))
        f = merge_audit.facts(s.pr())
        self.assertEqual((f["head_repo"], f["base_repo"]), ("", ""))

    def test_facts_read_the_base_sha(self):
        self.assertEqual(self.facts()["base_sha"], BASE_SHA)
        self.assertEqual(self.facts(base_sha="ABCDEF" * 6 + "ABCD")["base_sha"], "abcdef" * 6 + "abcd")
        for bad in (None, "", "main", "1" * 39, 5):
            with self.subTest(base_sha=bad):
                self.assertEqual(self.facts(base_sha=bad)["base_sha"], "")

    def test_is_wake_rename_needs_the_base_blob(self):
        f = self.facts(author=s.BOT, branch="claude/plan/2026-w45")
        known = frozenset([WOKEN])
        e = wake()
        self.assertTrue(merge_audit.wake_rename_shape(e, f, known=known))
        self.assertFalse(merge_audit.is_wake_rename(e, f, known=known))
        self.assertFalse(merge_audit.is_wake_rename(e, f, known=known, base_blob=lambda p: ""))
        self.assertFalse(merge_audit.is_wake_rename(e, f, known=known, base_blob=lambda p: "9" * 40))
        self.assertTrue(merge_audit.is_wake_rename(e, f, known=known, base_blob=lambda p: blob(p)))
        seen = []
        merge_audit.is_wake_rename(e, f, known=known, base_blob=lambda p: seen.append(p) or "")
        self.assertEqual(seen, ["agents-dormant/%s.md" % WOKEN], "the old name's blob is read")

    def test_control_login(self):
        self.assertEqual(merge_audit.control_login({"MKT_CONTROL_BOT_LOGIN": " Mkt-Control-Acme[bot] "}),
                         "mkt-control-acme")
        self.assertEqual(merge_audit.control_login({"MKT_CONTROL_BOT_LOGIN": "mkt-control-acme"}), "mkt-control-acme")
        for bad in ("", "x y", "[bot]", "-x[bot]"):
            self.assertEqual(merge_audit.control_login({"MKT_CONTROL_BOT_LOGIN": bad}), "")
        self.assertEqual(merge_audit.control_login({}), "")


def wake_with(add=0, dele=0):
    return mv(".claude/agents/%s.md" % WOKEN, "agents-dormant/%s.md" % WOKEN, add=add, dele=dele)


if __name__ == "__main__":
    unittest.main()
