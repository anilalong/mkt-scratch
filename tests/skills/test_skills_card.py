"""scripts/card.sh: scaffold, validate, hash, brief-check, today, due, prs and show."""

import datetime
import hashlib
import os
import re
import sys
import tempfile
import unittest

from . import helpers
from .fake_gh import FakeGh
from .helpers import make_repo, run_script, brief_text

sys.path.insert(0, os.path.join(helpers.ROOT, "scripts"))
from lib import cards, runclock  # noqa: E402

R = "repos/acme/mkt"


def fill(path, **fm):
    """Fill every empty section with 'none' and override front matter values."""
    with open(path) as f:
        text = f.read()
    for k, v in fm.items():
        text = re.sub(r"(?m)^%s: .*$" % k, "%s: %s" % (k, v), text, count=1)
    text = re.sub(r"(?m)^(## [a-z_]+)\n(?=\n## |\n?$)", r"\1\n\nnone\n", text)
    text = re.sub(r"(?m)^(## [a-z_]+)\n$", r"\1\n\nnone\n", text)
    with open(path, "w") as f:
        f.write(text)


class CardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name, git_init=False)

    def tearDown(self):
        self.tmp.cleanup()

    def card(self, *args, env=None):
        return run_script(self.root, "card.sh", *args, env=env)

    def path(self, rel):
        return os.path.join(self.root, rel)

    def test_new_scaffold_fails_until_filled(self):
        p = self.card("new", "B-2026w43-01", "--agent", "head_pmm", "--tier", "T2")
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(self.path("cards/B-2026w43-01.md")) as f:
            text = f.read()
        fm_text, body = cards.split_front_matter(text)
        self.assertEqual([line.split(":")[0] for line in fm_text.strip().splitlines()], cards.CARD_KEYS)
        self.assertIn("confidence: 0\n", fm_text)
        self.assertIn("first_run: yes\n", fm_text)
        self.assertIn("action_hash: none\n", fm_text)
        found = cards.sections(body)
        self.assertEqual(list(found), cards.CARD_SECTIONS)
        self.assertTrue(all(v == "" for v in found.values()))
        p = self.card("validate", "cards/B-2026w43-01.md")
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stdout.count("empty section"), 17)
        fill(self.path("cards/B-2026w43-01.md"), confidence="0.8")
        p = self.card("validate", "cards/B-2026w43-01.md")
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertEqual(p.stdout.strip(), "ok cards/B-2026w43-01.md")

    def test_new_routine_card_and_statuses(self):
        p = self.card("new", "make-2026-10-20", "--agent", "chief_of_staff", "--tier", "T0", "--status", "no-brief")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.card("validate", "cards/make-2026-10-20.md").returncode, 0)
        with open(self.path("cards/make-2026-10-20.md")) as f:
            self.assertIn("brief_id: none", f.read())

    def test_new_refusals(self):
        for args in (["new", "B-2026w43-01", "--agent", "head_pmm", "--brief", "B-2026w43-02"],
                     ["new", "make-2026-10-20", "--agent", "cmo", "--brief", "B-2026w43-02"],
                     ["new", "B-2026w43-01", "--agent", "nobody"],
                     ["new", "B-2026w43-01", "--agent", "cmo", "--tier", "T9"],
                     ["new", "B-2026w43-01", "--agent", "cmo", "--status", "shipped"],
                     ["new", "notes", "--agent", "cmo"]):
            self.assertEqual(self.card(*args).returncode, 2, args)
        self.assertEqual(os.listdir(self.path("cards")), [".gitkeep"])

    def test_new_keeps_existing_card(self):
        self.card("new", "B-2026w43-01", "--agent", "head_pmm")
        fill(self.path("cards/B-2026w43-01.md"))
        with open(self.path("cards/B-2026w43-01.md")) as f:
            filled = f.read()
        p = self.card("new", "B-2026w43-01", "--agent", "head_pmm")
        self.assertIn("exists", p.stdout)
        with open(self.path("cards/B-2026w43-01.md")) as f:
            self.assertEqual(f.read(), filled)
        self.card("new", "B-2026w43-01", "--agent", "head_pmm", "--force")
        with open(self.path("cards/B-2026w43-01.md")) as f:
            self.assertNotEqual(f.read(), filled)

    def test_hash_and_action_card(self):
        self.assertEqual(self.card("hash", "B-2026w43-03").stdout.strip(), "none")
        data = b'{"action": "store listing", "fields": {"subtitle": "x"}}\n'
        helpers.write(self.root, "actions/B-2026w43-03.json", data.decode())
        digest = hashlib.sha256(data).hexdigest()
        self.assertEqual(self.card("hash", "B-2026w43-03").stdout.strip(), digest)
        self.card("new", "B-2026w43-03", "--agent", "head_pmm", "--tier", "T3")
        fill(self.path("cards/B-2026w43-03.md"))
        with open(self.path("cards/B-2026w43-03.md")) as f:
            self.assertIn("action_hash: " + digest, f.read())
        self.assertEqual(self.card("validate", "cards/B-2026w43-03.md").returncode, 0)
        helpers.write(self.root, "actions/B-2026w43-03.json", "{}\n")
        p = self.card("validate", "cards/B-2026w43-03.md")
        self.assertEqual(p.returncode, 1)
        self.assertIn("action_hash does not match", p.stdout)
        self.assertEqual(self.card("hash", "../etc").returncode, 2)

    def test_validate_pii_and_missing(self):
        self.card("new", "B-2026w43-01", "--agent", "head_pmm")
        fill(self.path("cards/B-2026w43-01.md"))
        with open(self.path("cards/B-2026w43-01.md"), "a") as f:
            f.write("\nreach out to jane.doe@acme-mail.com\n")
        p = self.card("validate", "cards/B-2026w43-01.md", "cards/B-2026w43-09.md")
        self.assertEqual(p.returncode, 1)
        self.assertIn("PII found (email)", p.stdout)
        self.assertNotIn("jane", p.stdout)
        self.assertIn("cards/B-2026w43-09.md: file not found", p.stdout)

    def test_brief_check(self):
        helpers.write(self.root, "briefs/B-2026w43-01.md", brief_text("B-2026w43-01"))
        p = self.card("brief-check", "briefs/B-2026w43-01.md")
        self.assertEqual(p.returncode, 0, p.stdout)
        helpers.write(self.root, "briefs/B-2026w43-02.md", brief_text("B-2026w43-01"))
        p = self.card("brief-check", "briefs/B-2026w43-02.md")
        self.assertEqual(p.returncode, 1)
        self.assertIn("file name", p.stdout)
        bad = brief_text("B-2026w43-03").replace("## kill_rule\n\nnone\n", "## kill_rule\n\n")
        helpers.write(self.root, "briefs/B-2026w43-03.md", bad)
        p = self.card("brief-check", "briefs")
        self.assertEqual(p.returncode, 1)
        self.assertIn("ok briefs/B-2026w43-01.md", p.stdout)
        self.assertIn("empty section '## kill_rule'", p.stdout)

    def test_today(self):
        p = self.card("today", "2026-10-22")
        self.assertEqual(p.returncode, 0)
        line = p.stdout.strip()
        for part in ("date=2026-10-22", "weekday=Thursday", "iso_week=2026-w43", "monday=2026-10-19",
                     "plan=plan/2026-w43.md", "next_brief=B-2026w43-01", "role=owner-local"):
            self.assertIn(part, line)
        self.assertRegex(line, r"time=\d{6}$")
        helpers.write(self.root, "briefs/B-2026w43-01.md", "x")
        helpers.write(self.root, "briefs/B-2026w43-07.md", "x")
        self.assertIn("next_brief=B-2026w43-08", self.card("today", "2026-10-22").stdout)
        env = helpers.clean_env(CLAUDE_CODE_REMOTE="true")
        self.assertIn("role=doer", self.card("today", "2026-10-22", env=env).stdout)
        self.assertIn("iso_week=2026-w53", self.card("today", "2027-01-01").stdout)
        self.assertEqual(self.card("today", "22-10-2026").returncode, 2)

    def test_today_uses_the_run_zone(self):
        """D4: run dates follow MKT_TZ (an IANA zone), else UTC."""
        line = self.card("today").stdout.strip()
        self.assertIn("tz=UTC", line)
        for zone in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):
            expected = runclock.today({"MKT_TZ": zone})
            p = self.card("today", env=helpers.clean_env(MKT_TZ=zone))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("date=%s " % expected.isoformat(), p.stdout)
            self.assertIn("tz=%s " % zone, p.stdout)
        # UTC+14 and UTC-11 are 25 hours apart: their dates always differ, by one day for
        # 23 hours of each UTC day and by two days from 10:00 to 11:00 UTC.
        a = runclock.today({"MKT_TZ": "Pacific/Kiritimati"})
        b = runclock.today({"MKT_TZ": "Pacific/Pago_Pago"})
        self.assertIn(a - b, (datetime.timedelta(days=1), datetime.timedelta(days=2)))
        p = self.card("today", env=helpers.clean_env(MKT_TZ="Mars/Olympus_Mons"))
        self.assertEqual(p.returncode, 2)
        self.assertIn("MKT_TZ", p.stderr)

    def test_new_sets_first_run_from_card_history(self):
        """Regression (review F4, roadmap): card.py new wrote first_run: yes for every card."""
        self.card("new", "B-2026w43-01", "--agent", "head_pmm")
        with open(self.path("cards/B-2026w43-01.md")) as f:
            self.assertIn("first_run: yes\n", f.read())
        self.card("new", "B-2026w43-02", "--agent", "head_pmm")
        with open(self.path("cards/B-2026w43-02.md")) as f:
            self.assertIn("first_run: no\n", f.read())
        self.card("new", "B-2026w43-03", "--agent", "content_writer")
        with open(self.path("cards/B-2026w43-03.md")) as f:
            self.assertIn("first_run: yes\n", f.read())

    def test_new_finds_earlier_cards_on_other_branches(self):
        helpers.git(self.root, "init", "-q", "-b", "main")
        helpers.git(self.root, "add", "-A")
        helpers.git(self.root, "commit", "-q", "-m", "base")
        helpers.git(self.root, "switch", "-q", "-c", "claude/make/2026-10-20/B-2026w43-01")
        self.card("new", "B-2026w43-01", "--agent", "head_pmm")
        helpers.git(self.root, "add", "-A")
        helpers.git(self.root, "commit", "-q", "-m", "card")
        helpers.git(self.root, "switch", "-q", "main")
        self.assertFalse(os.path.exists(self.path("cards/B-2026w43-01.md")))
        self.card("new", "B-2026w43-05", "--agent", "head_pmm")
        with open(self.path("cards/B-2026w43-05.md")) as f:
            self.assertIn("first_run: no\n", f.read())

    def test_validate_needs_paths_or_changed(self):
        self.assertEqual(self.card("validate").returncode, 2)
        self.assertEqual(self.card("validate", "--changed", "cards/x.md").returncode, 2)


class DueTest(unittest.TestCase):
    """card.sh due on a git repo with a local bare origin and a fake gh."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(self.tmp.name, origin=True)
        for a in ("head_pmm", "positioning_messaging_specialist", "chief_of_staff"):
            helpers.git(self.root, "mv", "agents-dormant/%s.md" % a, ".claude/agents/%s.md" % a)
        helpers.write(self.root, "memory/enable-list.yaml",
                      'product_type: "Mobile app"\nday0: 2026-10-19\nphase: Foundation\ncanvas_gate: no\n'
                      "awake: []\npaused: []\n")

    def tearDown(self):
        self.tmp.cleanup()

    def commit_push(self, msg="briefs"):
        helpers.git(self.root, "add", "-A")
        helpers.git(self.root, "commit", "-q", "-m", msg)
        helpers.git(self.root, "push", "-q", "origin", "main")

    def push_branch(self, branch, files):
        helpers.git(self.root, "switch", "-q", "-c", branch, "main")
        for rel, text in files.items():
            helpers.write(self.root, rel, text)
        helpers.git(self.root, "add", "-A")
        helpers.git(self.root, "commit", "-q", "-m", branch)
        helpers.git(self.root, "push", "-q", "origin", branch)
        helpers.git(self.root, "switch", "-q", "main")
        helpers.git(self.root, "branch", "-q", "-D", branch)

    def due(self, gh, *args):
        return run_script(self.root, "card.sh", "due", *args, env=gh.env(**helpers.GIT_ENV))

    def test_selection(self):
        b = {
            "B-2026w43-01": brief_text("B-2026w43-01", deadline="2026-10-20"),                      # due
            "B-2026w43-02": brief_text("B-2026w43-02", deadline="2026-10-23"),                      # later
            "B-2026w43-03": brief_text("B-2026w43-03", owner="seo_strategist"),                     # asleep
            "B-2026w43-04": brief_text("B-2026w43-04", status="done"),                              # done
            "B-2026w43-05": brief_text("B-2026w43-05", friday_batch="yes", deadline="2026-10-20"),  # not Thursday
            "B-2026w43-06": brief_text("B-2026w43-06", deadline="2026-10-19"),                      # PR exists
            "B-2026w43-07": brief_text("B-2026w43-07", deadline="2026-10-19",
                                       owner="positioning_messaging_specialist"),                   # pushed today
            "B-2026w43-08": brief_text("B-2026w43-08", deadline="2026-10-18"),                      # card on main
            "B-2026w43-09": brief_text("B-2026w43-09", deadline="2026-10-20"),                      # over cap
        }
        for bid, text in b.items():
            helpers.write(self.root, "briefs/%s.md" % bid, text)
        helpers.write(self.root, "cards/B-2026w43-08.md", "---\n---\n")
        self.commit_push()
        self.push_branch("claude/make/2026-10-20/B-2026w43-07", {"cards/B-2026w43-07.md": "x\n"})
        routes = [{"method": "GET", "path": R + "/pulls", "body": [
            {"number": 12, "head": {"ref": "claude/make/2026-10-19/B-2026w43-06"}},
            {"number": 13, "head": {"ref": "feature/other"}}]}]
        with FakeGh(routes) as gh:
            p = self.due(gh, "2026-10-20")
        self.assertEqual(p.returncode, 0, p.stderr)
        out = p.stdout
        self.assertIn("date=2026-10-20 weekday=Tuesday thursday=no max=2 source=origin/main", out)
        self.assertIn("foundation_briefs=no", out)
        lines = [l for l in out.splitlines() if l.startswith("brief ")]
        self.assertEqual(len(lines), 2, out)
        self.assertTrue(lines[0].startswith("brief B-2026w43-07 owner=positioning_messaging_specialist tier=T2 "
                                            "deadline=2026-10-19"))
        self.assertIn("state=pushed", lines[0])
        self.assertIn("brief B-2026w43-01 owner=head_pmm", lines[1])
        self.assertIn("branch=claude/make/2026-10-20/B-2026w43-01 state=new base=main", lines[1])
        # Open briefs go earliest deadline first up to the cap; a later deadline only waits for room.
        self.assertIn("skip B-2026w43-02: over today's cap of 2", out)
        self.assertIn("skip B-2026w43-03: owner seo_strategist is not awake", out)
        self.assertIn("skip B-2026w43-04: status done", out)
        self.assertIn("skip B-2026w43-05: friday_batch", out)
        self.assertIn("skip B-2026w43-06: PR #12 exists", out)
        self.assertIn("skip B-2026w43-08: cards/B-2026w43-08.md exists", out)
        self.assertIn("skip B-2026w43-09: over today's cap of 2", out)
        self.assertIn("count=2", out)

    def test_thursday_takes_friday_batch_and_cap_override(self):
        helpers.write(self.root, "briefs/B-2026w43-05.md",
                      brief_text("B-2026w43-05", friday_batch="yes", deadline="2026-10-23"))
        helpers.write(self.root, "briefs/B-2026w43-06.md",
                      brief_text("B-2026w43-06", friday_batch="yes", deadline="2026-10-24"))
        self.commit_push()
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            out = self.due(gh, "2026-10-22", "--max", "5").stdout
        self.assertIn("thursday=yes max=5", out)
        self.assertIn("brief B-2026w43-05", out)
        self.assertIn("brief B-2026w43-06", out)
        self.assertLess(out.index("brief B-2026w43-05"), out.index("brief B-2026w43-06"))

    def test_brief_due_later_is_drafted_early(self):
        """Regression (review F3, roadmap): due skipped every brief whose deadline was after today,
        so a brief dated at the plan's kill date waited until that day."""
        helpers.write(self.root, "briefs/B-2026w43-01.md", brief_text("B-2026w43-01", deadline="2026-11-16"))
        self.commit_push()
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            out = self.due(gh, "2026-10-20").stdout
        self.assertIn("brief B-2026w43-01 owner=head_pmm tier=T2 deadline=2026-11-16", out)
        self.assertIn("count=1", out)

    def test_pending_foundation_briefs_are_worked_from_their_branch(self):
        """Regression (review F3, roadmap): with the foundation-briefs PR open, due printed
        foundation_briefs=pending and count=0 every day, so nothing was drafted in week 1."""
        helpers.write(self.root, "plan/foundation.md", "# Standing Foundation plan\n")
        self.commit_push()
        fb = "claude/make/2026-10-21/foundation-briefs"
        self.push_branch(fb, {
            "briefs/B-2026w43-01.md": brief_text("B-2026w43-01", deadline="2026-10-21"),
            "briefs/B-2026w43-02.md": brief_text("B-2026w43-02", deadline="2026-10-28",
                                                 owner="positioning_messaging_specialist"),
            "briefs/B-2026w43-03.md": brief_text("B-2026w43-03", deadline="2026-10-23", owner="seo_strategist"),
            "cards/make-2026-10-21.md": "x\n"})
        pulls = [{"number": 5, "state": "open", "merged_at": None, "head": {"ref": fb}}]
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": pulls}]) as gh:
            p = self.due(gh, "2026-10-22")
        out = p.stdout
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("foundation_briefs=pending " + fb, out)
        self.assertIn("brief B-2026w43-01 owner=head_pmm tier=T2 deadline=2026-10-21 friday_batch=no "
                      "branch=claude/make/2026-10-22/B-2026w43-01 state=new base=" + fb, out)
        self.assertIn("brief B-2026w43-02 owner=positioning_messaging_specialist", out)
        self.assertIn("skip B-2026w43-03: owner seo_strategist is not awake", out)
        self.assertIn("count=2", out)

    def _dep_brief(self, bid, dep, deadline="2026-10-21"):
        text = brief_text(bid, deadline=deadline, owner="positioning_messaging_specialist")
        return text.replace("## dependencies\n\nnone\n",
                            "## dependencies\n\n%s (Product facts v1), memory/01-product-facts.md\n" % dep)

    def test_dependency_waits_for_its_brief(self):
        """COMPAT.md item 233: the canvas brief ran in the same run as the product facts brief it
        depends on, so it read an empty section 1. due now holds a brief until its dependency merged."""
        helpers.write(self.root, "briefs/B-2026w43-01.md", brief_text("B-2026w43-01", deadline="2026-10-20"))
        helpers.write(self.root, "briefs/B-2026w43-02.md", self._dep_brief("B-2026w43-02", "B-2026w43-01"))
        self.commit_push()
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            out = self.due(gh, "2026-10-20").stdout
        self.assertIn("brief B-2026w43-01", out)
        self.assertIn("skip B-2026w43-02: waits for B-2026w43-01 (no PR of it yet)", out)
        self.assertIn("count=1", out)
        open_prs = [{"number": 7, "state": "closed", "merged_at": "2026-10-20T09:00:00Z",
                     "head": {"ref": "claude/make/2026-10-20/B-2026w43-01"}},
                    {"number": 8, "state": "open", "merged_at": None,
                     "head": {"ref": "claude/make/2026-10-20/B-2026w43-01-memory"}}]
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": open_prs}]) as gh:
            out = self.due(gh, "2026-10-21").stdout
        self.assertIn("skip B-2026w43-02: waits for B-2026w43-01 (PR #8 is open)", out)
        closed = [{"number": 7, "state": "closed", "merged_at": None,
                   "head": {"ref": "claude/make/2026-10-20/B-2026w43-01"}}]
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": closed}]) as gh:
            out = self.due(gh, "2026-10-21").stdout
        self.assertIn("skip B-2026w43-02: dependency B-2026w43-01 was returned (PR #7 closed unmerged); re-plan or "
                      "cancel this brief", out)
        merged = [dict(open_prs[0]), dict(open_prs[1], state="closed", merged_at="2026-10-21T08:00:00Z")]
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": merged}]) as gh:
            out = self.due(gh, "2026-10-21").stdout
        self.assertIn("brief B-2026w43-02 owner=positioning_messaging_specialist", out)
        self.assertIn("base=main", out)
        self.assertNotIn("waits for", out)

    def test_dependency_returned_cancelled_rerun_and_memory_twin(self):
        """Review findings: a returned dependency says so instead of waiting forever; a blind rerun's PR is
        not the deliverable; a -memory twin closed unmerged returns the dependency too."""
        helpers.write(self.root, "briefs/B-2026w43-01.md", brief_text("B-2026w43-01", status="cancelled"))
        helpers.write(self.root, "briefs/B-2026w43-02.md", self._dep_brief("B-2026w43-02", "B-2026w43-01"))
        helpers.write(self.root, "briefs/B-2026w43-03.md", brief_text("B-2026w43-03", status="done"))
        helpers.write(self.root, "briefs/B-2026w43-04.md", self._dep_brief("B-2026w43-04", "B-2026w43-03"))
        self.commit_push()
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            out = self.due(gh, "2026-10-21").stdout
        self.assertIn("skip B-2026w43-02: dependency B-2026w43-01 was returned (its brief is cancelled); re-plan or "
                      "cancel this brief", out)
        self.assertIn("brief B-2026w43-04", out)
        rerun = [{"number": 40, "state": "open", "merged_at": None, "head": {"ref": "claude/rerun/2026-10-21/B-2026w43-03"}}]
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": rerun}]) as gh:
            out = self.due(gh, "2026-10-21").stdout
        self.assertIn("brief B-2026w43-04", out)
        twin = [{"number": 9, "state": "closed", "merged_at": "2026-10-20T09:00:00Z",
                 "head": {"ref": "claude/make/2026-10-20/B-2026w43-03"}},
                {"number": 10, "state": "closed", "merged_at": None,
                 "head": {"ref": "claude/make/2026-10-20/B-2026w43-03-memory"}}]
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": twin}]) as gh:
            out = self.due(gh, "2026-10-21").stdout
        self.assertIn("skip B-2026w43-04: dependency B-2026w43-03 was returned (PR #10 closed unmerged)", out)

    def test_dependency_on_a_t0_item(self):
        """Review finding: a T0 item has no PR; its done card on a claude/t0 branch meets the dependency."""
        helpers.write(self.root, "briefs/B-2026w43-01.md", brief_text("B-2026w43-01", tier="T0"))
        helpers.write(self.root, "briefs/B-2026w43-02.md", self._dep_brief("B-2026w43-02", "B-2026w43-01"))
        self.commit_push()
        card = ("---\nbrief_id: B-2026w43-01\nagent: head_pmm\ntier: T0\nconfidence: 0.8\ninstruction_found: no\n"
                "first_run: yes\nsources: none\npii_scan: clean\nstatus: %s\naction_hash: none\n---\n")
        self.push_branch("claude/t0/2026-10-20", {"cards/B-2026w43-01.md": card % "failed"})
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            out = self.due(gh, "2026-10-21").stdout
        self.assertIn("skip B-2026w43-02: waits for B-2026w43-01 (no PR of it yet)", out)
        self.push_branch("claude/t0/2026-10-21", {"cards/B-2026w43-01.md": card % "done"})
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            out = self.due(gh, "2026-10-22").stdout
        self.assertIn("brief B-2026w43-02", out)
        self.assertNotIn("waits for", out)

    def test_dependency_done_or_unknown_is_met(self):
        helpers.write(self.root, "briefs/B-2026w43-01.md", brief_text("B-2026w43-01", status="done"))
        helpers.write(self.root, "briefs/B-2026w43-02.md", self._dep_brief("B-2026w43-02", "B-2026w43-01"))
        helpers.write(self.root, "briefs/B-2026w43-03.md", self._dep_brief("B-2026w43-03", "B-2026w40-09"))
        self.commit_push()
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            p = self.due(gh, "2026-10-20")
        out = p.stdout
        self.assertIn("brief B-2026w43-02", out)
        self.assertIn("brief B-2026w43-03", out)
        self.assertNotIn("waits for", out)
        self.assertIn("warning: B-2026w43-03 names B-2026w40-09 under ## dependencies", p.stderr)

    def test_dependency_waits_while_briefs_are_on_the_pending_branch(self):
        """A merge on main is not on the pending Foundation briefs branch that the item branch starts from."""
        helpers.write(self.root, "plan/foundation.md", "# Standing Foundation plan\n")
        self.commit_push()
        fb = "claude/make/2026-10-21/foundation-briefs"
        self.push_branch(fb, {
            "briefs/B-2026w43-01.md": brief_text("B-2026w43-01", deadline="2026-10-21"),
            "briefs/B-2026w43-02.md": self._dep_brief("B-2026w43-02", "B-2026w43-01", deadline="2026-10-23")})
        pulls = [{"number": 5, "state": "open", "merged_at": None, "head": {"ref": fb}},
                 {"number": 6, "state": "closed", "merged_at": "2026-10-22T08:00:00Z",
                  "head": {"ref": "claude/make/2026-10-21/B-2026w43-01-memory"}}]
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": pulls}]) as gh:
            out = self.due(gh, "2026-10-22").stdout
        self.assertIn("skip B-2026w43-02: waits for B-2026w43-01 (merged on main; the briefs are still on the "
                      "pending Foundation briefs branch)", out)

    def test_one_brief_mode_waits_for_a_dependency(self):
        helpers.write(self.root, "briefs/B-2026w43-01.md", brief_text("B-2026w43-01"))
        helpers.write(self.root, "briefs/B-2026w43-02.md", self._dep_brief("B-2026w43-02", "B-2026w43-01"))
        self.commit_push()
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            out = self.due(gh, "2026-10-20", "--brief", "B-2026w43-02").stdout
        self.assertIn("skip B-2026w43-02: waits for B-2026w43-01", out)
        self.assertIn("count=0", out)

    def test_foundation_briefs_needed_then_pending(self):
        helpers.write(self.root, "plan/foundation.md", "# Standing Foundation plan\n")
        self.commit_push()
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            out = self.due(gh, "2026-10-20").stdout
            self.assertIn("foundation_briefs=needed", out)
            self.assertIn("count=0", out)
        self.push_branch("claude/make/2026-10-20/foundation-briefs", {"briefs/B-2026w43-01.md": "x\n"})
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            out = self.due(gh, "2026-10-21").stdout
        self.assertIn("foundation_briefs=pending claude/make/2026-10-20/foundation-briefs", out)

    def test_reads_briefs_from_origin_main_not_the_checkout(self):
        helpers.write(self.root, "briefs/B-2026w43-01.md", brief_text("B-2026w43-01"))
        self.commit_push()
        helpers.write(self.root, "briefs/B-2026w43-02.md", brief_text("B-2026w43-02"))  # not on origin/main
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            out = self.due(gh, "2026-10-20").stdout
        self.assertIn("brief B-2026w43-01", out)
        self.assertNotIn("B-2026w43-02", out)

    def test_gh_failure_is_a_warning(self):
        helpers.write(self.root, "briefs/B-2026w43-01.md", brief_text("B-2026w43-01"))
        self.commit_push()
        with FakeGh([{"method": "GET", "path": R + "/pulls", "status": 500, "body": {"message": "x"}}]) as gh:
            p = self.due(gh, "2026-10-20")
        self.assertEqual(p.returncode, 0)
        self.assertIn("PR check skipped", p.stderr)
        self.assertIn("brief B-2026w43-01", p.stdout)

    def test_outside_foundation_cap_is_five(self):
        helpers.write(self.root, "memory/enable-list.yaml",
                      'product_type: "Mobile app"\nday0: 2026-10-19\nphase: "Measurement and store"\n'
                      "canvas_gate: yes\nawake: []\npaused: []\n")
        self.commit_push()
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": []}]) as gh:
            self.assertIn("max=5", self.due(gh, "2026-10-20").stdout)

    def test_validate_changed_checks_the_branch_cards(self):
        self.commit_push()
        helpers.git(self.root, "fetch", "-q", "origin")
        helpers.git(self.root, "switch", "-q", "-c", "claude/t0/2026-10-20")
        env = helpers.clean_env()
        p = run_script(self.root, "card.sh", "validate", "--changed", env=env)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "ok (no card changed on this branch)"))
        run_script(self.root, "card.sh", "new", "make-2026-10-20", "--agent", "chief_of_staff", env=env)
        p = run_script(self.root, "card.sh", "validate", "--changed", env=env)
        self.assertEqual(p.returncode, 1)
        self.assertIn("cards/make-2026-10-20.md: empty section", p.stdout)
        fill(os.path.join(self.root, "cards", "make-2026-10-20.md"))
        helpers.git(self.root, "add", "-A")
        helpers.git(self.root, "commit", "-q", "-m", "card")
        p = run_script(self.root, "card.sh", "validate", "--changed", env=env)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "ok cards/make-2026-10-20.md"))

    def test_show_write_copies_a_card_from_a_branch(self):
        branch = "claude/make/2026-10-20/B-2026w43-01"
        card = "---\nbrief_id: B-2026w43-01\n---\nbody\n"
        self.push_branch(branch, {"cards/B-2026w43-01.md": card})
        with FakeGh([]) as gh:
            env = gh.env(**helpers.GIT_ENV)
            p = run_script(self.root, "card.sh", "show", branch, "cards/B-2026w43-01.md", "--write", env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            with open(os.path.join(self.root, "cards", "B-2026w43-01.md")) as f:
                self.assertEqual(f.read(), card)
            p = run_script(self.root, "card.sh", "show", branch, "drafts/a.md", "--write", env=env)
            self.assertNotEqual(p.returncode, 0)

    def test_brief_check_dependencies(self):
        """Review finding: card.sh due holds a brief on each brief id under ## dependencies, so brief-check
        refuses a near miss, an id with no brief file and a cycle."""
        def dep(bid, text):
            return brief_text(bid).replace("## dependencies\n\nnone\n", "## dependencies\n\n%s\n" % text)
        helpers.write(self.root, "briefs/B-2026w43-01.md", brief_text("B-2026w43-01"))
        helpers.write(self.root, "briefs/B-2026w43-02.md", dep("B-2026w43-02", "Product facts v1 (B-2026w43-01)."))
        p = run_script(self.root, "card.sh", "brief-check", "briefs/B-2026w43-02.md")
        self.assertEqual(p.returncode, 0, p.stdout)
        for text, error in (("B-2026w43-1", "'B-2026w43-1' is not a brief id"),
                            ("B-2026w43-001", "'B-2026w43-001' is not a brief id"),
                            ("b-2026w43-01", "'b-2026w43-01' is not a brief id"),
                            ("B-2026w43-09", "B-2026w43-09 names no brief in briefs/")):
            with self.subTest(text=text):
                helpers.write(self.root, "briefs/B-2026w43-03.md", dep("B-2026w43-03", text))
                p = run_script(self.root, "card.sh", "brief-check", "briefs/B-2026w43-03.md")
                self.assertEqual(p.returncode, 1, p.stdout)
                self.assertIn("briefs/B-2026w43-03.md: ## dependencies: " + error, p.stdout)
        helpers.write(self.root, "briefs/B-2026w43-01.md", dep("B-2026w43-01", "B-2026w43-03"))
        helpers.write(self.root, "briefs/B-2026w43-03.md", dep("B-2026w43-03", "B-2026w43-02"))
        p = run_script(self.root, "card.sh", "brief-check", "briefs/B-2026w43-02.md")
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn("## dependencies: cycle B-2026w43-02 -> B-2026w43-01 -> B-2026w43-03 -> B-2026w43-02", p.stdout)

    def test_close_briefs(self):
        """D6: briefs are closed from their PRs at the start of /plan."""
        briefs = {
            "B-2026w43-01": brief_text("B-2026w43-01"),                  # PR merged -> done
            "B-2026w43-02": brief_text("B-2026w43-02"),                  # PR closed unmerged -> cancelled
            "B-2026w43-03": brief_text("B-2026w43-03"),                  # PR open -> open
            "B-2026w43-04": brief_text("B-2026w43-04"),                  # no PR -> open
            "B-2026w43-05": brief_text("B-2026w43-05"),                  # memory PR only -> open
            "B-2026w43-06": brief_text("B-2026w43-06", status="done"),   # already closed
            "B-2026w43-07": brief_text("B-2026w43-07"),                  # returned, then merged -> done
            "B-2026w43-08": brief_text("B-2026w43-08").replace(          # depends on 02 -> held
                "## dependencies\n\nnone\n", "## dependencies\n\nB-2026w43-02\n"),
        }
        for bid, text in briefs.items():
            helpers.write(self.root, "briefs/%s.md" % bid, text)
        pulls = [
            {"number": 1, "state": "closed", "merged_at": "2026-10-21T09:00:00Z",
             "head": {"ref": "claude/make/2026-10-20/B-2026w43-01"}},
            {"number": 2, "state": "closed", "merged_at": None, "head": {"ref": "claude/make/2026-10-20/B-2026w43-02"}},
            {"number": 3, "state": "open", "merged_at": None, "head": {"ref": "claude/make/2026-10-21/B-2026w43-03"}},
            {"number": 4, "state": "closed", "merged_at": "2026-10-21T09:00:00Z",
             "head": {"ref": "claude/make/2026-10-20/B-2026w43-05-memory"}},
            {"number": 5, "state": "closed", "merged_at": None, "head": {"ref": "claude/make/2026-10-20/B-2026w43-07"}},
            {"number": 6, "state": "closed", "merged_at": "2026-10-22T09:00:00Z",
             "head": {"ref": "claude/make/2026-10-21/B-2026w43-07"}},
            {"number": 7, "state": "closed", "merged_at": "2026-10-22T09:00:00Z", "head": {"ref": "owner/B-2026w43-04"}},
        ]
        before = {}
        for bid in briefs:
            with open(os.path.join(self.root, "briefs", bid + ".md")) as f:
                before[bid] = f.read()
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": pulls}]) as gh:
            env = gh.env(**helpers.GIT_ENV)
            p = run_script(self.root, "card.sh", "close-briefs", "--dry-run", env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("would mark done B-2026w43-01: PR #1 merged", p.stdout)
            for bid in briefs:
                with open(os.path.join(self.root, "briefs", bid + ".md")) as f:
                    self.assertEqual(f.read(), before[bid], "dry run wrote " + bid)
            p = run_script(self.root, "card.sh", "close-briefs", env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("done B-2026w43-01: PR #1 merged", p.stdout)
        self.assertIn("cancelled B-2026w43-02: PR #2 closed unmerged", p.stdout)
        self.assertIn("done B-2026w43-07: PR #6 merged", p.stdout)
        self.assertIn("count=3", p.stdout)
        self.assertIn("held B-2026w43-08: dependency B-2026w43-02 is cancelled; re-brief or cancel B-2026w43-08 in "
                      "this plan", p.stdout)
        self.assertEqual(p.stdout.count("held "), 1)

        def status(bid):
            with open(os.path.join(self.root, "briefs", bid + ".md")) as f:
                return re.search(r"(?m)^status: (\S+)$", f.read()).group(1)
        self.assertEqual([status("B-2026w43-0%d" % i) for i in range(1, 9)],
                         ["done", "cancelled", "open", "open", "open", "done", "done", "open"])
        with open(os.path.join(self.root, "briefs", "B-2026w43-01.md")) as f:
            self.assertEqual(f.read(), before["B-2026w43-01"].replace("status: open", "status: done"))
        self.assertEqual(run_script(self.root, "card.sh", "brief-check", "briefs", env=env).returncode, 0)
        with FakeGh([{"method": "GET", "path": R + "/pulls", "status": 500, "body": {"message": "x"}}]) as gh:
            p = run_script(self.root, "card.sh", "close-briefs", env=gh.env(**helpers.GIT_ENV))
        self.assertEqual(p.returncode, 1)

    def test_prs_and_show(self):
        card = ("---\nbrief_id: B-2026w43-01\nagent: head_pmm\ntier: T2\nconfidence: 0.8\ninstruction_found: no\n"
                "first_run: yes\nsources: none\npii_scan: clean\nstatus: done\naction_hash: none\n---\n")
        self.push_branch("claude/make/2026-10-20/B-2026w43-01", {"cards/B-2026w43-01.md": card})
        self.push_branch("claude/sense/2026-10-19/report", {"drafts/sense/2026-10-19.md": "Bottleneck: x 3%\n"})
        pulls = [
            {"number": 21, "state": "open", "merged_at": None, "created_at": "2026-10-20T06:30:00Z",
             "title": "B-2026w43-01 Canvas v1", "labels": [{"name": "T2"}, {"name": "friday-batch"}],
             "head": {"ref": "claude/make/2026-10-20/B-2026w43-01"}},
            {"number": 20, "state": "closed", "merged_at": "2026-10-19T09:00:00Z", "created_at": "2026-10-19T06:20:00Z",
             "title": "Sense 2026-10-19", "labels": [], "head": {"ref": "claude/sense/2026-10-19/report"}},
            {"number": 2, "state": "closed", "merged_at": None, "created_at": "2026-10-01T06:20:00Z",
             "title": "old", "labels": [], "head": {"ref": "claude/make/2026-10-01/B-2026w40-01"}},
            {"number": 19, "state": "open", "merged_at": None, "created_at": "2026-10-19T10:00:00Z",
             "title": "owner change", "labels": [], "head": {"ref": "owner/fix"}},
            {"number": 22, "state": "open", "merged_at": None, "created_at": "2026-10-20T11:00:00Z",
             "title": "Directive 2026-10-20-1", "labels": [{"name": "directive"}],
             "head": {"ref": "claude/talk-office/2026-10-20/1"}},
        ]
        with FakeGh([{"method": "GET", "path": R + "/pulls", "body": pulls}]) as gh:
            env = gh.env(**helpers.GIT_ENV)
            p = run_script(self.root, "card.sh", "prs", "--since", "2026-10-19", env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            out = p.stdout
            self.assertIn("#21 state=open merged=no branch=claude/make/2026-10-20/B-2026w43-01 "
                          "labels=T2,friday-batch created=2026-10-20 card=cards/B-2026w43-01.md agent=head_pmm "
                          "tier=T2 status=done confidence=0.8 title=B-2026w43-01 Canvas v1", out)
            self.assertIn("#20 state=closed merged=yes branch=claude/sense/2026-10-19/report", out)
            self.assertIn("card=cards/sense-2026-10-19.md card_missing=yes", out)
            self.assertNotIn("#2 ", out)
            self.assertNotIn("owner/fix", out)
            # A directive's pull request has no card, and the listing does not call one missing.
            self.assertIn("#22 state=open merged=no branch=claude/talk-office/2026-10-20/1 labels=directive "
                          "created=2026-10-20 card=none title=Directive 2026-10-20-1", out)
            self.assertIn("count=3", out)
            p = run_script(self.root, "card.sh", "prs", "--state", "open", "--label", "friday-batch", env=env)
            self.assertIn("count=1", p.stdout)
            self.assertIn("state=open", gh.calls()[-1]["path"])
            p = run_script(self.root, "card.sh", "show", "claude/sense/2026-10-19/report",
                           "drafts/sense/2026-10-19.md", env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout, "Bottleneck: x 3%\n")
            for bad in (("feature/x", "drafts/a.md"), ("main", "../etc/passwd"), ("main", ".claude/settings.json")):
                self.assertEqual(run_script(self.root, "card.sh", "show", *bad, env=env).returncode, 2, bad)
            p = run_script(self.root, "card.sh", "show", "main", "drafts/none.md", env=env)
            self.assertEqual(p.returncode, 1)


if __name__ == "__main__":
    unittest.main()
