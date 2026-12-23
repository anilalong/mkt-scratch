"""docs/before-day0.md and docs/build-status.md: structure, coverage and style.

Style checks also cover runbooks/day0.md and COMPAT.md: no emoji, and the
shared PII scanner finds nothing (example.com addresses are allowed).
"""

import os
import re
import unittest

from tests.docs import docs_util as du
from lib import pii  # noqa: E402  (docs_util puts scripts/ on sys.path)

BEFORE = "docs/before-day0.md"
STATUS = "docs/build-status.md"

_EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F02F\U0001F0A0-\U0001F0FF"
    "\U0001F100-\U0001F1FF\U0001F200-\U0001F2FF\U0000FE0F\U0000200D\U00002B50\U00002B06\U00002934\U00002935]"
)


class BeforeDay0Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = du.read(BEFORE)
        cls.secs, cls.order = du.sections(cls.text)
        cls.items = [h for h in cls.order if re.match(r"^\d+\. ", h)]

    def test_items_numbered_and_listed_in_summary(self):
        numbers = [int(h.split(".", 1)[0]) for h in self.items]
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        summary = [r for r in du.table_rows(self.secs["Summary"]) if r and r[0].isdigit()]
        self.assertEqual([int(r[0]) for r in summary], numbers)
        for r in summary:
            with self.subTest(item=r[0]):
                self.assertTrue(r[2].isdigit(), "minutes column is a number")

    def test_every_item_has_what_where_done_when(self):
        for h in self.items:
            body = self.secs[h]
            with self.subTest(item=h):
                self.assertIn("**What.**", body)
                self.assertIn("**Where.**", body)
                self.assertIn("**Done when.**", body)
                self.assertLess(body.index("**What.**"), body.index("**Where.**"))
                self.assertLess(body.index("**Where.**"), body.index("**Done when.**"))

    def item(self, word):
        matches = [h for h in self.items if word in h]
        self.assertEqual(len(matches), 1, "one item about %s" % word)
        return self.secs[matches[0]]

    def test_machine_account_rule(self):
        body = self.item("machine accounts")
        self.assertIn("Account Requirements", body)
        self.assertIn("docs.github.com/en/site-policy/github-terms/github-terms-of-service", body)
        self.assertIn("unverified", body)

    def test_mkt_bot(self):
        body = self.item("`mkt-bot`")
        for needle in ("its own email address", "Two-factor authentication", "Do not join any organization"):
            with self.subTest(needle=needle):
                self.assertIn(needle.lower(), body.lower())

    def test_github_plan(self):
        body = self.item("GitHub plan")
        for needle in ("GitHub Pro", "organization", "Rulesets", "unverified"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_mkt_control_app(self):
        body = self.item("`mkt-control`")
        rows = {r[0]: r[1] for r in du.table_rows(body) if len(r) == 2}
        for perm in ("Contents", "Pull requests", "Commit statuses", "Issues"):
            with self.subTest(permission=perm):
                self.assertEqual(rows.get("Repository permissions > %s" % perm), "Read and write")
        self.assertTrue(rows.get("Webhook > Active", "").startswith("off"))
        self.assertIn("Only on this account", rows.values())
        # The private key waits for week 2 (runbooks/phase1.md): nothing to store before then.
        self.assertIn("Do not generate a private key now", body)
        self.assertIn("no entry under Private keys", body)
        self.assertIn("MKT_CONTROL_APP_CLIENT_ID", body)
        self.assertIn("Client ID", body)
        self.assertNotIn("MKT_CONTROL_APP_ID", body)

    def test_template_repository(self):
        body = self.item("Push the template")
        for needle in ("Private", "Template repository", "git push -u origin main"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_control_state_branch(self):
        body = self.item("`control-state`")
        self.assertIn("scripts/init_control_state.sh", body)
        self.assertIn("git push origin control-state", body)

    def test_max_plan_and_console(self):
        self.assertIn("Max", self.item("Max plan"))
        self.assertIn("platform.claude.com", self.item("Console"))

    def test_template_does_not_require_intake_check(self):
        body = self.item("Push the template")
        self.assertIn("Do not add `intake-check` to this repository's required checks", body)

    def test_headless_check_runs_the_script(self):
        """Regression (review F9 roadmap, F7 claude_code): item 11 never ran the planted-email rule live."""
        body = self.item("Headless hook check")
        self.assertIn("tests/integration/claude_p_hooks.sh", body)
        done = body.split("**Done when.**", 1)[1]
        for line in ("PASS  1 kill row denies a Read", "PASS  2 Bash outside the allowlist is denied",
                     "PASS  3 planted email fails the card", "PASS  4 audit lines hold no content"):
            self.assertIn(line, done)
        self.assertIn("SKIP (auth)", done)
        self.assertNotIn("covered by `tests/hooks/test_hooks_done_when.py`", body)

    def test_test_command_matches_build_status(self):
        cmd = "python3 -m unittest discover -s tests -p 'test_*.py' -t ."
        self.assertIn(cmd, self.text)
        self.assertIn(cmd, du.read(STATUS))


class BuildStatusTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = du.read(STATUS)
        cls.secs, cls.order = du.sections(cls.text)

    def test_every_phase_has_a_section_and_a_row(self):
        rows = [r[0] for r in du.table_rows(self.text.split("## ", 1)[0]) if r]
        for phase in ("Before Day 0", "P0", "P1", "P2", "P3", "P4", "P5"):
            with self.subTest(phase=phase):
                self.assertTrue(any(h.startswith(phase) for h in self.order), "section for %s" % phase)
                self.assertTrue(any(r.startswith(phase) for r in rows), "summary row for %s" % phase)

    def test_later_phases_not_started_with_a_first_step(self):
        for h in self.order:
            if re.match(r"^P[0-5],", h):
                with self.subTest(phase=h):
                    self.assertIn("Not started", self.secs[h])
                    self.assertIn("You do", self.secs[h])

    def test_listed_paths_exist(self):
        body = self.secs["Before Day 0: the template"]
        rows = [r for r in du.table_rows(body) if len(r) == 3 and r[0] != "Roadmap item"]
        self.assertGreaterEqual(len(rows), 10)
        missing, deferred = [], []
        expected = set(du.EXPECTED_FROM_OTHER_BUILDERS)
        for r in rows:
            for p in re.findall(r"`([^`]+)`", r[1] + " " + r[2]):
                if "/" not in p and "." not in p:
                    continue
                if " " in p or p.startswith("*"):
                    continue
                rel = p.rstrip("/")
                if os.path.exists(du.path(rel)):
                    continue
                if p in expected or p.startswith("tests/") or p.startswith(".claude/"):
                    deferred.append(p)
                else:
                    missing.append(p)
        self.assertEqual(missing, [], "build-status names paths that do not exist")
        if deferred:
            self.skipTest("written by other builders, not there yet: " + ", ".join(sorted(set(deferred))))


class StyleTest(unittest.TestCase):
    def test_no_emoji(self):
        for doc in du.OWNED_DOCS:
            with self.subTest(doc=doc):
                m = _EMOJI.search(du.read(doc))
                self.assertIsNone(m, "emoji in %s" % doc)

    def test_pii_clean(self):
        for doc in du.OWNED_DOCS:
            with self.subTest(doc=doc):
                self.assertEqual(pii.scan(du.read(doc)), [], "PII pattern in %s" % doc)

    def test_no_secret_like_values(self):
        pattern = re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}")
        for doc in du.OWNED_DOCS:
            with self.subTest(doc=doc):
                self.assertIsNone(pattern.search(du.read(doc)))


if __name__ == "__main__":
    unittest.main()
