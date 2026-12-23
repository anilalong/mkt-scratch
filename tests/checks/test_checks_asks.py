"""The ask rules of the required check `protected-paths` (docs/CONTRACTS.md sections 3 and 29.3, build
package 3.3, COMPAT.md item 245).

- any agent branch but a rerun branch may add asks/<ask_id>.md, and the ask validates at the head;
- an agent pull request never changes, renames or deletes an ask;
- every other path under asks/ is the owner's;
- an ask approves nothing: a pull request that carries the change itself fails as owner-only.
"""

import os
import sys
import unittest

from tests.checks.gitrepo import DATE, ROOT, TempRepo, card_text

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import mandate  # noqa: E402
from tests.libs import test_libs_ask as fixtures  # noqa: E402
from tests.repo_state import seed_read  # noqa: E402

CHECK = "protected-paths"
MAKE = "claude/make/%s/B-2026w43-01" % DATE
PLAN = "claude/plan/" + DATE
AID = "A-2026w43-01"
ASK = "asks/%s.md" % AID
EXPIRES = "2026-11-03"         # two weeks after DATE, the day the check runs on


def tearDownModule():
    TempRepo.cleanup_template()


def ask_text(ask_id=AID, **over):
    over.setdefault("expires", EXPIRES)
    return fixtures.text(ask_id=ask_id, **over)


class AskPathsTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.addCleanup(self.repo.close)
        self.repo.write("policy/mandate.yaml", seed_read("policy/mandate.yaml"))    # the template's: mode A
        self.repo.commit("the mandate is on main")

    def pr(self, branch, files=None):
        self.repo.git("checkout", "-q", "-B", branch, "main")
        for rel, text in (files or {}).items():
            self.repo.write(rel, text)
        if files:
            self.repo.commit()
        return branch

    def run_check(self, ref, labels=None):
        return self.repo.run_check(CHECK, ref, labels=labels, now=DATE)

    def assertFails(self, ref, rule, path=None, needle=None):
        code, out, summary = self.run_check(ref)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL %s" % rule + ((" " + path) if path else ""), out)
        if needle:
            self.assertIn(needle, out)
        return out

    def assertPasses(self, ref):
        code, out, summary = self.run_check(ref)
        self.assertEqual(code, 0, out)
        self.assertIn("pass", out)
        return out

    def test_an_agent_branch_adds_an_ask(self):
        for branch in (MAKE, PLAN, "claude/sense/%s/signals" % DATE):
            with self.subTest(branch=branch):
                self.assertPasses(self.pr(branch, {ASK: ask_text()}))
        ref = self.pr(MAKE, {ASK: ask_text(), "asks/A-2026w43-02.md": ask_text(
            "A-2026w43-02", kind="human-only", target="none", s_change="Sign the processor's contract."),
            "cards/B-2026w43-01.md": card_text()})
        self.assertPasses(ref)

    def test_a_rerun_branch_adds_none(self):
        ref = self.pr("claude/rerun/%s/B-2026w43-01" % DATE, {ASK: ask_text()})
        self.assertFails(ref, "rerun-scope", ASK)

    def test_an_ask_that_does_not_validate_fails(self):
        for n, (over, needle) in enumerate((
                (dict(s_change="departments.marketing.mode = C"), "the mandate would break rule mode"),
                (dict(s_change="departments.marketing.mode = A"), "the settings change nothing"),
                (dict(from_agent="head_pmm"), "from_agent must be the head of the department"),
                (dict(kind="human-only"), "an ask of this kind has the target none"),
                (dict(expires="2026-10-19"), "expires lies in the past"),
                (dict(expires="2027-06-01"), "expires lies more than 90 days ahead"),
                (dict(drop=("undo",)), "missing section '## undo'"),
                (dict(extra_fm="approved: yes"), "unknown front matter keys"),
                (dict(ask_id="A-2026w43-09"), "ask_id must be the id of the file name"),
                (dict(prepared="drafts/contract.md"), "prepared names a file that does not exist"),
                (dict(s_risk="Call +1 415 555 0134 if it fails."), "the ask fails the PII scan"))):
            with self.subTest(needle=needle):
                fields = dict(over)
                ask_id = fields.pop("ask_id", AID)
                ref = self.pr("claude/make/%s/B-2026w43-%02d" % (DATE, n + 10), {ASK: ask_text(ask_id, **fields)})
                self.assertFails(ref, "ask-invalid", ASK, needle)

    def test_the_prepared_file_may_ride_in_the_same_pull_request(self):
        ref = self.pr(MAKE, {ASK: ask_text(kind="human-only", target="none", prepared="drafts/contract.md",
                                           s_change="Sign the contract in prepared."),
                             "drafts/contract.md": "The contract.\n"})
        self.assertPasses(ref)

    def test_messages_never_repeat_the_ask(self):
        ref = self.pr(MAKE, {ASK: ask_text(s_change="departments.SecretDept3.mode = SecretMode12",
                                           s_risk="SecretRisk13")})
        code, out, summary = self.run_check(ref)
        self.assertEqual(code, 1, out)
        self.assertNotIn("SecretMode12", out + summary)
        self.assertNotIn("SecretRisk13", out + summary)

    def test_an_agent_pull_request_never_changes_renames_or_deletes_an_ask(self):
        self.repo.checkout("main")
        self.repo.write(ASK, ask_text())
        self.repo.commit("an ask is in the queue")
        cases = {
            "changed": lambda: self.repo.write(ASK, ask_text(cost_usd="0")),
            "deleted": lambda: self.repo.rm(ASK),
            "renamed": lambda: self.repo.mv(ASK, "asks/A-2026w43-05.md"),
            "moved out": lambda: self.repo.mv(ASK, "drafts/old-ask.md"),
        }
        for n, (name, change) in enumerate(cases.items()):
            with self.subTest(case=name):
                ref = self.pr("claude/make/%s/B-2026w43-%02d" % (DATE, n + 30))
                change()
                self.repo.commit(name)
                self.assertFails(ref, "ask-rewrite")
        ref = self.pr("claude/make/%s/B-2026w43-40" % DATE, {"drafts/later.md": ask_text("A-2026w43-06")})
        self.repo.git("checkout", "-q", "-B", "claude/make/%s/B-2026w43-41" % DATE, ref)
        self.repo.mv("drafts/later.md", "asks/A-2026w43-06.md")
        self.repo.commit("a draft becomes an ask")
        code, out, _ = self.repo.run_check(CHECK, "claude/make/%s/B-2026w43-41" % DATE, base=ref, now=DATE)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL ask-rewrite asks/A-2026w43-06.md", out)

    def test_the_owner_clears_the_queue(self):
        self.repo.checkout("main")
        self.repo.write(ASK, ask_text())
        self.repo.commit("an ask is in the queue")
        ref = self.pr("owner/clear-asks")
        self.repo.rm(ASK)
        self.repo.commit("answered")
        code, out, _ = self.run_check(ref)
        self.assertEqual(code, 0, out)
        self.assertIn("not applicable (owner PR)", out)

    def test_other_paths_under_asks_are_the_owner_s(self):
        for n, rel in enumerate(("asks/README.md", "asks/%s.txt" % AID, "asks/2026/%s.md" % AID,
                                 "asks/A-2026w43-1.md", "asks/CLAUDE.md", "asks/answered/%s.md" % AID)):
            with self.subTest(rel=rel):
                ref = self.pr("claude/make/%s/B-2026w43-%02d" % (DATE, n + 50), {rel: ask_text()})
                self.assertFails(ref, "owner-only", rel)

    def test_an_ask_approves_nothing(self):
        """The change an ask states is the owner's to make: the same pull request cannot carry it."""
        after = mandate.render(mandate.apply_settings(
            mandate.default_data(["office", "marketing", "finance"]),
            [mandate.parse_setting("departments.marketing.agent_usd = 40")]))
        ref = self.pr(MAKE, {ASK: ask_text(), "policy/mandate.yaml": after})
        out = self.assertFails(ref, "owner-only", "policy/mandate.yaml")
        self.assertIn("FAIL ask-invalid %s" % ASK, out, "against the head's mandate the ask now changes nothing")
        ref = self.pr(PLAN, {ASK: ask_text()})
        self.assertPasses(ref)
        self.assertEqual(self.repo.git("show", "%s:policy/mandate.yaml" % ref),
                         self.repo.git("show", "main:policy/mandate.yaml"))


if __name__ == "__main__":
    unittest.main()
