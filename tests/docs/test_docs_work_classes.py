"""docs/CONTRACTS.md section 29.4 says what scripts/control/classify.py does (build package 3.4,
COMPAT.md item 246): the table of classes, the refusals in their order, and the `work_class` object
that the precheck writes.
"""

import os
import re
import unittest

from tests.docs import docs_util as du

from control import classify  # noqa: E402  (docs_util puts scripts/ on sys.path)
from lib import mandate, paths  # noqa: E402

CONTRACTS = "docs/CONTRACTS.md"
SECTION = "29. Mandate and delegated approval"


def flat(text):
    return re.sub(r"\s+", " ", text)


class WorkClassContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.secs, _ = du.sections(du.read(CONTRACTS))
        body = cls.secs[SECTION]
        m = re.search(r"^### 29\.4 Work classes\n(.*?)(?=^### |\Z)", body, re.M | re.S)
        cls.part = m.group(1)
        cls.flat = flat(cls.part)
        cls.rows = [r for r in du.table_rows(cls.part) if r and re.match(r"^`[a-z0-9-]+`\Z", r[0])]

    def test_the_class_table_is_the_delegation_table_of_the_mandate(self):
        rows = [r for r in self.rows if len(r) == 4]
        self.assertEqual([r[0].strip("`") for r in rows], list(mandate.CLASSES))
        self.assertEqual(classify.CLASSES, mandate.CLASSES + ("owner",))
        for name, branch, label, paths in rows:
            cls = name.strip("`")
            with self.subTest(cls=cls):
                want = classify.CLASS_LABELS.get(cls)
                self.assertEqual(label, "`%s`" % want if want else "none")
                self.assertTrue(branch.startswith("`claude/"), branch)
                self.assertTrue(paths)
        self.assertIn("\"None\" means none of the four class labels; `T2` and `friday-batch` say nothing about the "
                      "class.", self.flat)
        self.assertEqual(classify.NEUTRAL_LABELS, ("T2", "friday-batch"))
        self.assertEqual(sorted(classify.CLASS_LABELS.values()), ["directive", "memory", "plan", "report"])
        self.assertIn("Result cards (`cards/<card_id>.md`) and audit lines (`ledger/audit/`) ride in every class "
                      "but `directive`, which has no card.", self.flat)

    def test_the_branches_of_the_table_are_the_branches_of_the_code(self):
        rows = dict((r[0].strip("`"), r[1]) for r in self.rows if len(r) == 4)
        date = "2026-12-28"
        examples = {
            "plan": ["claude/plan/%s/plan" % date, "claude/plan/%s/owner" % date, "claude/plan/%s" % date],
            "brief": ["claude/make/%s/foundation-briefs" % date],
            "memory": ["claude/%s/%s/x-memory" % (r, date) for r in ("make", "sense", "retro")],
            "draft": ["claude/%s/%s/x" % (r, date) for r in ("make", "sense", "retro", "smoke")],
            "report": ["claude/review/%s/report" % date],
            "directive": ["claude/talk-office/%s/1" % date, "claude/talk-marketing/%s/2" % date],
            "claim-fact": ["claude/make/%s/x" % date],
        }
        kinds = {"plan": "plan", "brief": "item", "memory": "memory", "draft": "item", "report": "review",
                 "directive": "talk", "claim-fact": "item"}
        for cls, branches in examples.items():
            for word in re.findall(r"(make|sense|retro|smoke|review|talk|plan)", rows[cls]):
                self.assertTrue(any(b.startswith("claude/%s" % word) for b in branches), (cls, word))
            for branch in branches:
                with self.subTest(cls=cls, branch=branch):
                    self.assertEqual(classify.branch_kind(branch)[0], kinds[cls])

    def test_the_refusals_in_the_order_of_the_code(self):
        rows = [r for r in self.rows if len(r) == 2]
        rules = [r for r in classify.RULES if r != "not-evaluated"]
        self.assertEqual([r[0].strip("`") for r in rows], rules)
        self.assertEqual(len(rules), 20)
        self.assertIn("All that apply are listed, in this order:", self.flat)
        by_rule = dict((r[0].strip("`"), r[1]) for r in rows)
        for label in classify.OWNER_LABELS:
            self.assertIn("`%s`" % label, by_rule["label"])
        sec11 = flat(self.secs["11. Status checks and labels"])
        listed = re.search(r"Labels: ((?:`[A-Za-z0-9-]+`(?:, )?)+)\.", sec11).group(1)
        known = set(re.findall(r"`([^`]+)`", listed))
        ours = set(classify.OWNER_LABELS) | set(classify.NEUTRAL_LABELS) | {"T3"} | set(classify.CLASS_LABELS.values())
        self.assertEqual(known, ours, "every label of section 11 is one the classifier knows")
        self.assertIn("`route.REASON_ALWAYS_T3`", by_rule["human-only"])
        self.assertIn("`route.REASON_NAMED_PERSON`", by_rule["human-only"])
        self.assertIn("on the base or the head", by_rule["human-only"])
        self.assertIn("`cards.untrusted_sources`", by_rule["untrusted"])
        self.assertIn("`instruction_found: yes`", by_rule["untrusted"])
        self.assertIn("release R4 adds the class `action`", by_rule["action"])
        self.assertIn("the one refusal `not-evaluated`", self.flat)

    def test_the_object_in_precheck_json(self):
        keys = sorted(classify.owner())
        self.assertEqual(keys, ["agent", "class", "department", "refusals", "shape"])
        self.assertIn("**`work_class` in `precheck.json`:** `{\"class\", \"shape\", \"refusals\", \"agent\", "
                      "\"department\"}`", self.flat)
        self.assertIn("`Mandate.delegation_level(<department>, <class>)`", self.flat)
        for needle in ("**Anything the function does not know is `owner`.**",
                       "Nothing acts on the class yet: the `delegate` job (package 3.5) reads it with the mandate.",
                       "The class changes no mode, no status and no finding of `control/check`, and the model is not "
                       "told it.",
                       "no delegation row can name it",
                       "**A directive has no card** (section 27.4)."):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.flat)
        sec16 = flat(self.secs["16. Control plane (Phase 1, week 2)"])
        self.assertIn("The same run writes the pull request's work class into `precheck.json` as `work_class` "
                      "(section 29.4); the class changes no mode, status or finding.", sec16)

    def test_the_paths_of_the_table(self):
        self.assertTrue(classify.CLAIM_PROPOSAL_RE.match("memory/proposals/05-B-2026w53-01.md"))
        self.assertTrue(classify.DIRECTIVE_RE.match("directives/2026-12-28-1.md"))
        self.assertIs(classify.DIRECTIVE_RE, paths.DIRECTIVE_FILE_RE)
        self.assertEqual(classify.FACTS_SECTION, "memory/01-product-facts.md")
        self.assertTrue(os.path.isfile(du.path(classify.FACTS_SECTION)))
        for needle in ("`memory/proposals/05-<brief_id>.md`", "`directives/<YYYY-MM-DD>-<n>.md`",
                       "`memory/01-product-facts.md`"):
            self.assertIn(needle, self.flat)
        proposals = du.read("memory/proposals/README.md")
        self.assertIn("`memory/proposals/<NN>-<brief_id>.md`", proposals)


class WorkClassOwnerDocsTest(unittest.TestCase):
    def item(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("246. ")]
        self.assertEqual(len(items), 1)
        return items[0]

    def test_the_compat_item_names_tests_that_exist(self):
        item = self.item()
        for needle in ("owner branch `owner/aw-3-4-work-classes`", "build package 3.4", "Fifteen readings.",
                       "**A gap:**", "`draft_outreach`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, item)
        self.assertEqual(re.findall(r" \(([a-o])\) \*\*", item), list("abcdefghijklmno"))
        tests = sorted(set(re.findall(r"`(tests/[a-z0-9_/]+\.py)`", item)))
        self.assertEqual(len(tests), 4)
        for rel in tests:
            with self.subTest(test=rel):
                self.assertTrue(os.path.isfile(du.path(rel)), rel)

    def test_the_fixture_counts_of_the_compat_item(self):
        from tests.delegate import fixtures as fx
        n = sum(len(v) for v in fx.REFUSALS.values()) + sum(len(v) for v in fx.REFUSALS_WITH_DIRECTIVES.values())
        self.assertIn("%d for the %d refusals" % (n, len(fx.REFUSALS)), self.item())
        self.assertEqual(sorted(fx.CLASS), sorted(mandate.CLASSES))

    def test_the_gap_is_real(self):
        """COMPAT.md item 246 (e): the router writes the named-person reason only when that signal raises the
        tier, so the action draft_outreach, which starts at T2, never carries it. When this test fails, the
        router closed the gap: take the paragraph out of the item and out of section 29.4."""
        import route
        from lib import spec
        tiers = spec.load_spec(du.ROOT)["hitl"]["tiers"]
        res = route.route(route.normalize({"action": "draft_outreach"}), dict(route.DEFAULTS), tiers)
        self.assertEqual(res["tier"], "T2")
        self.assertEqual(classify.human_only_signals("; ".join(res["reasons"])), [])
        res = route.route(route.normalize({"action": "draft_outreach", "contact_named_person": True}),
                          dict(route.DEFAULTS), tiers)
        self.assertEqual(classify.human_only_signals("; ".join(res["reasons"])), [])
        res = route.route(route.normalize({"action": "research_draft", "contact_named_person": True}),
                          dict(route.DEFAULTS), tiers)
        self.assertEqual(classify.human_only_signals("; ".join(res["reasons"])), ["named-person"])
        contracts = flat(du.read(CONTRACTS))
        self.assertIn("so a brief whose action starts at T2 (`draft_outreach`) carries none and is classed by its "
                      "paths (COMPAT.md item 246 (e))", contracts)

    def test_the_readme_of_the_control_scripts(self):
        text = du.read("scripts/control/README.md")
        self.assertIn("### classify.py: the work class of a pull request", text)
        self.assertIn("as `work_class` (`classify.py`, CONTRACTS.md 29.4)", text)


if __name__ == "__main__":
    unittest.main()
