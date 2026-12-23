"""scripts/control/classify.py: the work class of a pull request (docs/CONTRACTS.md section 29.4, build
package 3.4, COMPAT.md item 246).

Done when (the build plan): no fixture outside the delegation table gets a class other than `owner`.

- one fixture pull request for each class, and at least one for each refusal;
- a refusal makes the class `owner`, whatever the shape, and is the only rule the fixture trips;
- every refusal applied to every class fixture still gives `owner`;
- the classes are the mandate's, and `owner` is never delegated, whatever the mandate says;
- the function is pure: the same facts give the same answer, and it changes none of them.
"""

import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import classify  # noqa: E402
from lib import mandate, paths, spec  # noqa: E402
from tests.delegate import fixtures as fx  # noqa: E402

DEPARTMENTS = ["office", "marketing", "finance"]


def run(pr, **kw):
    return classify.classify(pr["changes"], pr["labels"], pr["branch"], pr["cards"], pr["briefs"],
                             pr["recomputed_tier"], **kw)


def run_fixture(name, pr):
    return run(pr)


class ClassFixturesTest(unittest.TestCase):
    def test_one_fixture_for_each_class_of_the_delegation_table(self):
        self.assertEqual(sorted(fx.CLASS), sorted(mandate.CLASSES))
        self.assertEqual(classify.CLASSES, mandate.CLASSES + ("owner",))
        self.assertEqual(classify.OWNER, "owner")

    def test_each_class(self):
        agents = {"plan": ("cmo", "marketing"), "brief": ("chief_of_staff", "office"),
                  "memory": ("head_pmm", "marketing"), "draft": ("positioning_messaging_specialist", "marketing"),
                  "report": ("chief_of_staff", "office"), "directive": ("cmo", "marketing"),
                  "claim-fact": ("positioning_messaging_specialist", "marketing")}
        for name, pr in fx.CLASS.items():
            with self.subTest(cls=name):
                got = run_fixture(name, pr)
                self.assertEqual(got, {"class": name, "shape": name, "refusals": [], "agent": agents[name][0],
                                       "department": agents[name][1]})

    def test_a_directive_has_no_card_and_its_agent_is_the_head_of_the_talk(self):
        """Build package 2.6: a talk session writes one directive and nothing else. The agent whose level
        the delegation reads is the head the owner spoke to, the main role of the branch's talk routine."""
        self.assertEqual(paths.classify(fx.DIRECTIVE), "directive")
        self.assertEqual(fx.CLASS["directive"]["cards"], [])
        self.assertEqual(run(fx.CLASS["directive"]),
                         {"class": "directive", "shape": "directive", "refusals": [], "agent": "cmo",
                          "department": "marketing"})
        office = fx.variant("directive", branch="claude/talk-office/%s/1" % fx.DATE)
        self.assertEqual((run(office)["agent"], run(office)["department"]), ("chief_of_staff", "office"))

    def test_cards_and_audit_lines_ride_in_every_class(self):
        for name, pr in fx.CLASS.items():
            with self.subTest(cls=name):
                more = copy.deepcopy(pr)
                more["changes"].append(("A", "ledger/audit/2026-12-28/s2.tsv"))
                if pr["cards"]:
                    more["changes"].append(("M", pr["cards"][0]["path"]))
                self.assertEqual(run_fixture(name, more)["class"], name)

    def test_the_branches_of_each_class(self):
        cases = {
            "draft": ["claude/make/2026-12-28/B-2026w53-01", "claude/sense/2026-12-28/report",
                      "claude/retro/2026-12-28/report", "claude/smoke/2026-12-28/run"],
            "memory": ["claude/make/2026-12-28/B-2026w53-01-memory", "claude/sense/2026-12-28/report-memory",
                       "claude/retro/2026-12-28/report-memory"],
            "brief": ["claude/make/2026-12-28/foundation-briefs"],
            "claim-fact": ["claude/make/2026-12-28/B-2026w53-01"],
            "report": ["claude/review/2026-12-28/report", "claude/review/2026-12-28/mbr"],
            # The Plan routine, the owner's own session, and a session before package 3.2 (section 29.5).
            "plan": ["claude/plan/2026-12-28/plan", "claude/plan/2026-12-28/owner", "claude/plan/2026-12-28"],
            "directive": ["claude/talk-office/2026-12-28/1", "claude/talk-marketing/2026-12-28/1"],
        }
        self.assertEqual(sorted(cases), sorted(mandate.CLASSES))
        for name, branches in cases.items():
            for branch in branches:
                with self.subTest(cls=name, branch=branch):
                    self.assertEqual(run_fixture(name, fx.variant(name, branch=branch))["class"], name)

    def test_a_plan_is_a_plan_with_any_part_of_its_paths(self):
        only_briefs = fx.variant("plan", drop=["plan/2026-w53.md", "memory/enable-list.yaml",
                                               ".claude/agents/content_writer.md"])
        self.assertEqual(run(only_briefs)["class"], "plan")
        pause = fx.variant("plan", add=[("R100", "agents-dormant/seo_strategist.md",
                                         ".claude/agents/seo_strategist.md")])
        self.assertEqual(run(pause)["class"], "plan")

    def test_a_proposal_alone_is_a_draft_but_a_claim_is_not(self):
        only = fx.variant("draft", drop=["drafts/blog/merge-guide.md", "drafts/blog/index.md"])
        self.assertEqual(run(only)["class"], "draft")
        self.assertEqual(run(fx.CLASS["claim-fact"])["shape"], "claim-fact")


class RefusalFixturesTest(unittest.TestCase):
    def test_one_fixture_at_least_for_each_refusal(self):
        rules = [r for r in classify.RULES if r != "not-evaluated"]
        self.assertEqual(sorted(fx.REFUSALS), sorted(rules))
        self.assertEqual(len(rules), 20)
        for rule in rules:
            self.assertGreaterEqual(len(fx.REFUSALS[rule]), 1)
        self.assertEqual(classify.owner(), {"class": "owner", "shape": "", "refusals": ["not-evaluated"],
                                            "agent": "", "department": ""})

    def test_each_refusal_gives_owner_and_is_the_only_rule(self):
        n = 0
        for rule, cases in fx.REFUSALS.items():
            for what, pr in cases:
                with self.subTest(rule=rule, case=what):
                    got = run(pr)
                    self.assertEqual(got["class"], "owner")
                    self.assertEqual(got["refusals"], [rule])
                    n += 1
        self.assertGreater(n, 90)

    def test_the_refusals_of_a_directive(self):
        for rule, cases in fx.REFUSALS_WITH_DIRECTIVES.items():
            for what, pr in cases:
                with self.subTest(rule=rule, case=what):
                    got = run(pr)
                    self.assertEqual((got["class"], got["refusals"]), ("owner", [rule]))

    def test_a_wake_outside_a_plan_is_not_a_class(self):
        wake = ("R100", ".claude/agents/content_writer.md", "agents-dormant/content_writer.md")
        got = run(fx.variant("draft", add=[wake]))
        self.assertEqual((got["class"], got["refusals"]), ("owner", ["owner-path", "removal"]))
        # In a plan, only the rename that is a wake or a pause: the same id, between the two folders.
        for bad in (("R100", ".claude/agents/cmo.md", "agents-dormant/content_writer.md"),
                    ("R100", "agents-dormant/b.md", "agents-dormant/a.md"),
                    ("R090", ".claude/agents/content_writer.md", "agents-dormant/content_writer.md"),
                    ("R100", ".claude/agents/content_writer.md", "drafts/content_writer.md"),
                    ("A", ".claude/agents/content_writer.md"), ("D", "agents-dormant/content_writer.md")):
            with self.subTest(change=bad):
                got = run(fx.variant("plan", drop=[".claude/agents/content_writer.md"], add=[bad]))
                self.assertEqual(got["class"], "owner")
                self.assertIn("owner-path", got["refusals"])

    def test_every_refusal_that_applies_is_listed_in_the_order_of_the_rules(self):
        pr = fx.variant("draft", branch="owner/x", labels=["T3", "promotion"],
                        add=[("A", "policy/mandate.yaml"), ("A", "actions/x.json"), ("D", "drafts/old.md"),
                             ("A", "inputs/untrusted/2026-12-28/a.txt"), ("A", "asks/A-2026w53-01.md")],
                        card={"valid": False, "status": "failed", "agent": "budget_controller"},
                        briefs=[fx.brief(human_only=["named-person"])])
        got = run(pr)
        self.assertEqual(got["class"], "owner")
        self.assertEqual(got["refusals"], ["branch", "owner-path", "action", "untrusted", "ask", "removal", "t3",
                                           "human-only", "label", "card-invalid", "card-status", "no-department"])
        self.assertEqual(got["refusals"], [r for r in classify.RULES if r in got["refusals"]])


class DelegationTableTest(unittest.TestCase):
    """Done when: no fixture outside the delegation table gets a class other than `owner`."""

    def every_fixture(self):
        for name, pr in fx.CLASS.items():
            yield "class %s" % name, pr, {}
        for table, kw in ((fx.REFUSALS, {}), (fx.REFUSALS_WITH_DIRECTIVES, {})):
            for rule, cases in table.items():
                for what, pr in cases:
                    yield "%s: %s" % (rule, what), pr, kw

    def test_a_class_is_given_only_with_no_refusal(self):
        seen = set()
        for label, pr, kw in self.every_fixture():
            with self.subTest(fixture=label):
                got = run(pr, **kw)
                self.assertIn(got["class"], classify.CLASSES)
                seen.add(got["class"])
                if got["class"] == "owner":
                    self.assertTrue(got["refusals"])
                    self.assertFalse(label.startswith("class "))
                else:
                    self.assertTrue(label.startswith("class "), "only a class fixture gets a class")
                    self.assertEqual(got["refusals"], [])
                    self.assertEqual(got["class"], got["shape"])
                    self.assertIn(got["class"], mandate.CLASSES)
                    self.assertTrue(got["agent"])
                    self.assertIn(got["department"], DEPARTMENTS)
        self.assertEqual(seen, set(classify.CLASSES))

    def test_every_refusal_on_every_class_gives_owner(self):
        """One thing wrong is enough, whatever else the pull request is."""
        mutations = {
            "owner-path": dict(add=[("M", "policy/mandate.yaml")]),
            "action": dict(add=[("A", "actions/B-2026w53-01.json")]),
            "untrusted": dict(add=[("A", "inputs/untrusted/2026-12-28/3f2a.txt")]),
            "untrusted (card)": dict(card={"untrusted": ["inputs/untrusted/2026-12-21/9c1d.txt"]}),
            "untrusted (instruction)": dict(card={"instruction_found": True}),
            "ask": dict(add=[("A", "asks/A-2026w53-01.md")]),
            "eng-request": dict(add=[("A", "drafts/eng-requests/B-2026w53-01.md")]),
            "rerun": dict(add=[("A", "drafts/rerun/B-2026w53-01/r1/x.md")]),
            "failed-run": dict(add=[("A", "cards/B-2026w53-01.failed")]),
            "removal": dict(add=[("D", "drafts/blog/old.md")]),
            "unknown-path": dict(add=[("A", "cards/notes.txt")]),
            "t3": dict(recomputed_tier="T3"),
            "t3 (card)": dict(card={"tier": "T3"}),
            "human-only": dict(briefs=[fx.brief(human_only=["named-person"])]),
            "card-invalid": dict(card={"valid": False}),
            "card-status": dict(card={"status": "failed"}),
            "card-agent": dict(card={"agent": ""}),
            "no-department": dict(card={"agent": "agent_evaluator"}),
            "no-card": dict(cards=[]),
            "branch": dict(branch="claude/rerun/2026-12-28/B-2026w53-01"),
        }
        # A directive has no card, so a rule that reads a card has nothing to read there.
        card_rules = ("untrusted (card)", "untrusted (instruction)", "t3 (card)", "card-invalid", "card-status",
                      "card-agent", "no-department", "no-card")
        for name in fx.CLASS:
            kw = {}
            base_labels = fx.CLASS[name]["labels"]
            cases = dict((k, v) for k, v in mutations.items() if fx.CLASS[name]["cards"] or k not in card_rules)
            cases["t3 (label)"] = dict(labels=base_labels + ["T3"])
            cases["label"] = dict(labels=base_labels + ["overturned"])
            cases["label (unknown)"] = dict(labels=base_labels + ["ship-it"])
            for label, change in cases.items():
                with self.subTest(cls=name, mutation=label):
                    got = run(fx.variant(name, **copy.deepcopy(change)), **kw)
                    self.assertEqual(got["class"], "owner")
                    self.assertIn(label.split(" (")[0], got["refusals"])

    def test_owner_is_never_delegated_whatever_the_mandate_says(self):
        data = mandate.default_data(DEPARTMENTS)
        for row in data["departments"]:
            row["mode"] = mandate.MODE_MAX
        data["delegation"] = [{"class": c, "level": "L0"} for c in mandate.CLASSES]
        self.assertEqual(mandate.validate(data, DEPARTMENTS), [])
        widest = mandate.Mandate(data, DEPARTMENTS)
        closed = mandate.load(ROOT)                 # the template's mandate: mode A everywhere
        for label, pr, kw in self.every_fixture():
            with self.subTest(fixture=label):
                got = run(pr, **kw)
                department = got["department"] or "marketing"
                self.assertIsNone(closed.delegation_level(department, got["class"]), "mode A delegates nothing")
                level = widest.delegation_level(department, got["class"])
                self.assertEqual(level is not None, got["class"] != "owner")
        # A delegation row cannot name `owner`: the mandate that tries is invalid, so it is closed.
        data["delegation"].append({"class": "owner", "level": "L0"})
        self.assertEqual([e[0] for e in mandate.validate(data, DEPARTMENTS)], ["delegation"])
        self.assertFalse(mandate.mode_allows(mandate.MODE_MAX, "owner"))


class PureFunctionTest(unittest.TestCase):
    def test_the_same_facts_give_the_same_answer_and_are_not_changed(self):
        for name, pr in list(fx.CLASS.items()) + [("shape", fx.REFUSALS["shape"][0][1])]:
            with self.subTest(fixture=name):
                before = copy.deepcopy(pr)
                kw = {}
                first = run(pr, **kw)
                self.assertEqual(run(pr, **kw), first)
                self.assertEqual(pr, before)
                shuffled = copy.deepcopy(pr)
                shuffled["changes"].reverse()
                shuffled["labels"].reverse()
                self.assertEqual(run(shuffled, **kw), first, "the order of the paths and labels does not matter")

    def test_it_reads_no_file_when_the_department_is_given(self):
        import builtins
        from unittest import mock
        pr = fx.CLASS["draft"]
        with mock.patch.object(builtins, "open", side_effect=AssertionError("classify opened a file")), \
                mock.patch.object(os, "listdir", side_effect=AssertionError("classify listed a folder")):
            got = classify.classify(pr["changes"], pr["labels"], pr["branch"], pr["cards"], pr["briefs"],
                                    pr["recomputed_tier"], department_of=lambda a: "marketing")
        self.assertEqual(got["class"], "draft")

    def test_changes_as_objects_or_tuples(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        from checks import common
        pr = fx.CLASS["plan"]
        objects = [common.Change(c[0], c[1], c[2] if len(c) > 2 else None) for c in pr["changes"]]
        got = classify.classify(objects, pr["labels"], pr["branch"], pr["cards"], pr["briefs"], pr["recomputed_tier"])
        self.assertEqual(got, run(pr))
        self.assertEqual(got["class"], "plan")

    def test_odd_input_is_owner(self):
        for kw in (dict(changes=None), dict(labels=None), dict(cards=None), dict(cards=["not a card"]),
                   dict(branch=None), dict(briefs=None, cards=[])):
            with self.subTest(kw=sorted(kw)):
                pr = copy.deepcopy(fx.CLASS["draft"])
                pr.update(kw)
                got = run(pr)
                if set(kw) == {"labels"}:
                    self.assertEqual(got["class"], "draft", "no label is fine for a draft")
                else:
                    self.assertEqual(got["class"], "owner")

    def test_the_department_comes_from_the_spec(self):
        for agent in spec.agent_ids(ROOT):
            pr = fx.variant("draft", card={"agent": agent})
            got = run(pr)
            want = spec.department_of(agent, ROOT)
            with self.subTest(agent=agent):
                self.assertEqual(got["department"], want or "")
                self.assertEqual(got["class"], "draft" if want else "owner")
        self.assertEqual(sorted(spec.control_ids(ROOT)),
                         sorted(a for a in spec.agent_ids(ROOT) if not spec.department_of(a, ROOT)))


class HelpersTest(unittest.TestCase):
    def test_branch_kind(self):
        for branch, want in (
                ("claude/plan/2026-12-28", ("plan", "plan")),
                ("claude/plan/2026-12-28/plan", ("plan", "plan")),
                ("claude/plan/2026-12-28/owner", ("plan", "plan")),
                ("claude/plan/2026-12-28/lock", (None, None)),
                ("claude/plan/2026-12-28/duplicate-071902", (None, None)),
                ("claude/plan/2026-12-28/B-2026w53-01", (None, None)),
                ("claude/plan/2026-12-28/plan-memory", (None, None)),
                ("claude/make/2026-12-28/B-2026w53-01", ("item", "make")),
                ("claude/make/2026-12-28/B-2026w53-01-memory", ("memory", "make")),
                ("claude/make/2026-12-28/no-brief", ("item", "make")),
                ("claude/sense/2026-12-28/report", ("item", "sense")),
                ("claude/review/2026-12-28/report", ("review", "review")),
                ("claude/talk-office/2026-12-28/1", ("talk", "talk-office")),
                ("claude/plan/2026-12-28/extra", (None, None)),
                ("claude/plan/latest", (None, None)),
                ("claude/make/2026-12-28/lock", (None, None)),
                ("claude/make/2026-12-28/B-2026w53-01-lock", (None, None)),
                ("claude/make/2026-12-28/a/b", (None, None)),
                ("claude/smoke/2026-12-28/run-memory", (None, None)),
                ("claude/talks/2026-12-28/1", (None, None)),
                ("claude/rerun/2026-12-28/B-2026w53-01", (None, None)),
                ("claude/intake/2026-12-28", (None, None)),
                ("claude/t0/2026-12-28", (None, None)),
                ("claudex/make/2026-12-28/x", (None, None)),
                ("owner/aw-3-4-work-classes", (None, None)),
                ("claude/make/2026-12-28/x\n", (None, None)),
                ("", (None, None)), (None, (None, None))):
            with self.subTest(branch=branch):
                self.assertEqual(classify.branch_kind(branch), want)

    def test_human_only_signals_are_the_routers_reasons(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import route
        self.assertEqual(classify.human_only_signals(route.REASON_ALWAYS_T3), ["always-t3"])
        self.assertEqual(classify.human_only_signals(route.REASON_NAMED_PERSON), ["named-person"])
        tiers = spec.load_spec(ROOT)["hitl"]["tiers"]
        thresholds = dict(route.DEFAULTS)
        for raw, want in (
                ({"action": "research_draft"}, []),
                ({"action": "new_organic_page", "reach": 5000, "first_run": True}, []),
                ({"action": "research_draft", "contact_named_person": True}, ["named-person"]),
                ({"action": "price_trial_paywall"}, ["always-t3"]),
                ({"action": "contract_payment_card"}, ["always-t3"]),
                ({"action": "crisis_legal_statement"}, ["always-t3"]),
                ({"action": "list_export_audience"}, ["always-t3"]),
                ({"action": "research_draft", "touches_sensitive": True}, ["always-t3"]),
                ({"action": "price_trial_paywall", "contact_named_person": True}, ["always-t3"])):
            with self.subTest(raw=raw):
                res = route.route(route.normalize(raw), thresholds, tiers)
                # The route skill writes the tier, the reasons joined with semicolons, the approver and the SLA.
                section = "%s; %s; %s; %s" % (res["tier"], "; ".join(res["reasons"]), res["approver"], res["sla"])
                self.assertEqual(classify.human_only_signals(section), want)
                if "always-t3" in want:
                    self.assertEqual(res["tier"], "T3", "an always-T3 signal is T3, so the rule t3 holds it too")
        for text, want in (("T2. CONTACT with a Named\nPerson: T2 for the draft.", ["named-person"]),
                           ("Always-T3 action", ["always-t3"]), ("always T3; named person", ["always-t3",
                                                                                             "named-person"]),
                           ("unnamed personal note; not always t30", []), ("", []), (None, [])):
            with self.subTest(text=text):
                self.assertEqual(classify.human_only_signals(text), want)

    def test_the_rules_are_documented_in_the_module(self):
        doc = classify.__doc__
        for rule in classify.RULES:
            if rule != "not-evaluated":
                with self.subTest(rule=rule):
                    self.assertRegex(doc, r"\n   %s +\S" % rule if rule != "shape" else r"refusal `shape`")
        for cls in mandate.CLASSES:
            self.assertRegex(doc, r"\n   %s +claude/" % cls)


if __name__ == "__main__":
    unittest.main()
