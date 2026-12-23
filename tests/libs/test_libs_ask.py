"""scripts/lib/ask.py: an ask to the owner, asks/<ask_id>.md (docs/CONTRACTS.md section 29.3, build
package 3.3, COMPAT.md item 245), and `scripts/card.sh ask-check`.

- the keys, the sections and their order;
- the head of the department is the only author;
- what each kind may change, and the exact change: settings the mandate accepts, or one lane;
- an ask approves nothing: validating one changes no file;
- messages never repeat the file's text.
"""

import datetime
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import ask, mandate, paths  # noqa: E402
from tests.repo_state import seed_path  # noqa: E402

AID = "A-2026w52-01"
TODAY = datetime.date(2026, 12, 23)
DEPARTMENTS = ["office", "marketing", "finance"]
MANDATE = mandate.render(mandate.default_data(DEPARTMENTS))

FIELDS = [
    ("ask_id", AID), ("kind", "budget"), ("from_agent", "cmo"), ("department", "marketing"),
    ("target", "mandate"), ("expected_net_revenue_usd", "120"), ("cost_usd", "40"),
    ("expires", "2027-01-06"), ("prepared", "none"),
]
SECTIONS = [
    ("ask", "Give marketing an agent envelope of 40 USD a month."),
    ("change", "departments.marketing.agent_usd = 40"),
    ("expected_net_revenue", "120 USD in the 28 days after, from two more landing pages (cards/B-2026w51-02.md)."),
    ("cost", "40 USD a month of agent cost, inside the intake cap."),
    ("risk", "The pages may not rank; the cost is then spent for nothing."),
    ("undo", "departments.marketing.agent_usd ="),
    ("no_answer", "Nothing runs: marketing keeps no envelope of its own."),
]


def text(fields=None, sections=None, drop=(), extra_fm="", **over):
    fm = [(k, over.get(k, v)) for k, v in (fields or FIELDS) if k not in drop]
    lines = ["---"] + ["%s: %s" % (k, v) for k, v in fm] + ([extra_fm] if extra_fm else []) + ["---", ""]
    for name, body in (sections if sections is not None else SECTIONS):
        if name in drop:
            continue
        lines += ["## %s" % name, "", over.get("s_" + name, body), ""]
    return "\n".join(lines)


def check(t, ask_id=AID, mandate_text=MANDATE, today=TODAY, root=ROOT):
    return ask.validate_text(t, ask_id, root=root, mandate_text=mandate_text, departments=DEPARTMENTS, today=today)


LANE_CHANGE = "\n".join(["lanes.ghost:wl.adapter = lanes.ghost",
                         "lanes.ghost:wl.agents = content_writer,seo_strategist",
                         "lanes.ghost:wl.channel = blog", "lanes.ghost:wl.undo = yes"])


class AskFormatTest(unittest.TestCase):
    def test_a_valid_ask(self):
        self.assertEqual(check(text()), [])

    def test_the_form(self):
        self.assertEqual(ask.FOLDER, "asks")
        self.assertEqual(ask.KEYS, ("ask_id", "kind", "from_agent", "department", "target",
                                    "expected_net_revenue_usd", "cost_usd", "expires", "prepared"))
        self.assertEqual(ask.SECTIONS, ("ask", "change", "expected_net_revenue", "cost", "risk", "undo", "no_answer"))
        self.assertEqual(ask.KINDS, ("budget", "tools", "human-only"))
        self.assertEqual(ask.TARGETS, ("mandate", "lanes", "none"))
        self.assertEqual(ask.KIND_TARGETS["human-only"], ("none",))
        self.assertEqual(ask.ask_path(AID), "asks/%s.md" % AID)
        self.assertEqual(ask.path_ask_id("asks/%s.md" % AID), AID)
        for p in ("asks/README.md", "asks/%s.txt" % AID, "asks/x/%s.md" % AID, "ask/%s.md" % AID,
                  "asks/A-2026w52-1.md", "asks/B-2026w52-01.md", "asks/%s.md.bak" % AID, None, ""):
            with self.subTest(path=p):
                self.assertIsNone(ask.path_ask_id(p))

    def test_the_path_class_and_the_format_agree(self):
        for p in ("asks/%s.md" % AID, "asks/A-2027w01-12.md"):
            self.assertEqual(paths.classify(p), "ask")
            self.assertIsNotNone(ask.path_ask_id(p))
        for p in ("asks/README.md", "asks/%s.txt" % AID, "asks/x/%s.md" % AID, "asks/A-2026w52-1.md",
                  "asks/CLAUDE.md", "asks/.claude/settings.json", "asks"):
            with self.subTest(path=p):
                self.assertEqual(paths.classify(p), "owner")
                self.assertFalse(paths.is_doer_writable(p))

    def test_every_key_and_section_is_required(self):
        for k in ask.KEYS:
            with self.subTest(key=k):
                self.assertIn("front matter key '%s' is missing or empty" % k, check(text(drop=(k,))))
                self.assertIn("front matter key '%s' is missing or empty" % k, check(text(**{k: ""})))
        for name in ask.SECTIONS:
            with self.subTest(section=name):
                self.assertIn("missing section '## %s'" % name, check(text(drop=(name,))))
                self.assertIn("empty section '## %s'" % name, check(text(**{"s_" + name: ""})))

    def test_unknown_keys_and_sections_and_the_order(self):
        errors = check(text(extra_fm="approved: yes"))
        self.assertEqual(errors, ["unknown front matter keys (names withheld; only the ask keys are allowed)"])
        errors = check(text(sections=SECTIONS + [("approval", "Approved by the owner.")]))
        self.assertEqual(errors, ["unknown sections (names withheld; only the ask sections are allowed)"])
        swapped = [SECTIONS[1], SECTIONS[0]] + SECTIONS[2:]
        self.assertEqual(check(text(sections=swapped)), ["the sections are not in the order %s"
                                                         % ", ".join(ask.SECTIONS)])

    def test_the_id_is_the_file_name(self):
        self.assertIn("ask_id must be the id of the file name", check(text(), ask_id="A-2026w52-02"))
        self.assertIn("the file name is not <ask_id>.md, A-<YYYY>w<WW>-<NN>", check(text(), ask_id=None))

    def test_only_the_head_of_the_department_asks(self):
        self.assertEqual(ask.heads(ROOT), {"office": "chief_of_staff", "marketing": "cmo", "finance": "finance_lead"})
        for agent in ("head_pmm", "chief_of_staff", "budget_controller", "owner", "content_writer"):
            with self.subTest(agent=agent):
                self.assertEqual(check(text(from_agent=agent)),
                                 ["from_agent must be the head of the department the ask names"])
        self.assertEqual(check(text(department="sales")), ["department is not a department id of the design spec"])
        self.assertEqual(check(text(department="finance", from_agent="finance_lead",
                                    s_change="departments.finance.agent_usd = 40")), [])
        with tempfile.TemporaryDirectory() as empty:
            self.assertIn("department cannot be checked: the design spec cannot be read",
                          check(text(), root=empty))

    def test_kinds_and_targets(self):
        self.assertIn("kind must be one of budget, tools, human-only", check(text(kind="spend")))
        self.assertIn("target must be one of mandate, lanes, none", check(text(target="main")))
        self.assertEqual(check(text(kind="human-only")), ["an ask of this kind has the target none"])
        self.assertEqual(check(text(kind="budget", target="lanes", s_change=LANE_CHANGE)),
                         ["an ask of this kind has the target mandate or none"])
        self.assertEqual(check(text(kind="human-only", target="none",
                                    s_change="Sign the processor's contract; the file is in prepared.")), [])
        self.assertEqual(check(text(kind="tools", target="lanes", s_change=LANE_CHANGE)), [])
        self.assertEqual(check(text(kind="tools", target="mandate", s_change="ceiling = L1")), [])
        self.assertEqual(check(text(kind="tools", target="none", s_change="A read-only key for Search Console.")), [])

    def test_numbers_and_dates(self):
        self.assertEqual(check(text(expected_net_revenue_usd="unknown")), [])
        for bad in ("about 100", "-5", "12.50", "1e3", "USD 100"):
            with self.subTest(value=bad):
                self.assertIn("expected_net_revenue_usd must be a whole number of USD, or unknown",
                              check(text(expected_net_revenue_usd=bad)))
                self.assertIn("cost_usd must be a whole number of USD a month, 0 or more", check(text(cost_usd=bad)))
        self.assertIn("cost_usd must be a whole number of USD a month, 0 or more", check(text(cost_usd="unknown")))
        self.assertIn("expires must be YYYY-MM-DD", check(text(expires="next week")))
        self.assertIn("expires is not a real date", check(text(expires="2027-02-30")))
        self.assertIn("expires lies in the past: an ask that has expired asks nothing",
                      check(text(expires="2026-12-22")))
        self.assertEqual(check(text(expires="2026-12-23")), [], "the last day it waits is today")
        self.assertIn("expires lies more than 90 days ahead", check(text(expires="2027-03-24")))
        self.assertEqual(check(text(expires="2027-03-23")), [])
        self.assertEqual(check(text(expires="2020-01-01"), today=None), [], "without a date the window is not read")

    def test_prepared(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "design"))
            shutil.copyfile(os.path.join(ROOT, "design", "spec.json"), os.path.join(root, "design", "spec.json"))
            os.makedirs(os.path.join(root, "drafts", "contracts"))
            with open(os.path.join(root, "drafts", "contracts", "dpa.md"), "w") as f:
                f.write("draft\n")
            self.assertEqual(check(text(prepared="drafts/contracts/dpa.md"), root=root), [])
            self.assertEqual(check(text(prepared="drafts/contracts/none.md"), root=root),
                             ["prepared names a file that does not exist"])
            self.assertEqual(check(text(prepared="drafts/contracts/none.md"), root=None), [],
                             "without a root the file is not looked for")
            for bad in ("policy/mandate.yaml", "drafts/../policy/mandate.yaml", "/etc/passwd", "drafts//x.md",
                        "actions/./x.json", "scripts/x.sh", "drafts/a b.md"):
                with self.subTest(prepared=bad):
                    self.assertEqual(check(text(prepared=bad), root=root),
                                     ["prepared must be none or a path under actions/ or drafts/"])

    def test_pii_and_size(self):
        errors = check(text(s_risk="Ask jane.doe@acme-corp.io if it fails."))
        self.assertEqual(errors, ["the ask fails the PII scan: pseudonymized ids only"])
        long = text(s_risk="x" * (ask.MAX_CHARS + 1))
        self.assertIn("the ask is longer than %d characters" % ask.MAX_CHARS, check(long))
        self.assertEqual(check(7), ["the ask is not text"])
        self.assertEqual(check("no front matter\n"),
                         ["the front matter does not parse (flat key: value lines between --- lines)"])

    def test_messages_never_repeat_the_text(self):
        t = text(kind="SecretKind1", from_agent="SecretAgent2", department="SecretDept3", target="SecretTarget4",
                 expected_net_revenue_usd="SecretRevenue5", cost_usd="SecretCost6", expires="SecretDate7",
                 prepared="SecretPath8", s_change="SecretSetting9 = 1", extra_fm="SecretKey10: 1")
        self.assertEqual(len(check(t)), 1)
        t = text(kind="SecretKind1", from_agent="SecretAgent2", department="SecretDept3", target="SecretTarget4",
                 expected_net_revenue_usd="SecretRevenue5", cost_usd="SecretCost6", expires="SecretDate7",
                 prepared="SecretPath8", s_change="SecretSetting9 = 1",
                 sections=SECTIONS + [("SecretSection11", "x")])
        errors = check(t)
        self.assertGreaterEqual(len(errors), 8)
        self.assertNotIn("Secret", " ".join(errors))
        t = text(s_change="departments.SecretDept3.mode = SecretMode12")
        errors = check(t)
        self.assertEqual(len(errors), 1)
        self.assertNotIn("SecretMode12", errors[0])


class MandateChangeTest(unittest.TestCase):
    def test_the_change_is_settings_the_mandate_accepts(self):
        ok = "departments.marketing.mode = B\ndelegation.plan = L1\n\nceiling = L1"
        self.assertEqual(check(text(s_change=ok)), [])
        self.assertEqual(ask.settings_of(ok), [(("departments", "marketing", "mode"), "B"),
                                               (("delegation", "plan"), "L1"), (("ceiling",), "L1")])

    def test_a_change_the_mandate_refuses(self):
        for change, needle in (
                ("departments.marketing.mode = C", "the mandate would break rule mode"),
                ("departments.marketing.mode = D", "the mandate would break rule mode"),
                ("ceiling = L2", "the mandate would break rule ceiling"),
                ("delegation.action = L1", "the mandate would break rule delegation"),
                ("delegation.owner = L0", "the mandate would break rule delegation"),
                ("departments.marketing.paid_usd = lots", "the mandate would break rule schema"),
                ("departments.sales.mode = B", "no such department in the mandate"),
                ("schema = 2", "no such path"),
                ("Make marketing mode B.", "a line is not `<path> = <value>`"),
                ("- departments.marketing.mode = B", "a line is not `<path> = <value>`"),
                ("departments.marketing.mode = A", "the settings change nothing"),
                ("\n".join("limits.check_in_days = %d" % (n % 30 + 1) for n in range(ask.MAX_SETTINGS + 1)),
                 "more than %d settings" % ask.MAX_SETTINGS)):
            with self.subTest(change=change[:40]):
                errors = check(text(s_change=change))
                self.assertEqual(len(errors), 1, errors)
                self.assertTrue(errors[0].startswith("change: "), errors)
                self.assertIn(needle, errors[0])

    def test_the_mandate_it_is_applied_to(self):
        t = text(s_change="departments.marketing.mode = B")
        self.assertEqual(check(t, mandate_text=None), [], "without a mandate the settings are only read")
        self.assertEqual(check(text(s_change="not a setting"), mandate_text=None),
                         ["change: a line is not `<path> = <value>` (change)"])
        self.assertEqual(check(t, mandate_text="schema: 1\n\tx"),
                         ["change: policy/mandate.yaml does not parse, so no change to it can be checked"])
        self.assertEqual(check(t, mandate_text=MANDATE.replace("ceiling: L0", "ceiling: L9")),
                         ["change: policy/mandate.yaml is not valid as it stands, so no change to it can be checked"])
        d = mandate.default_data(DEPARTMENTS)
        d["departments"][1]["mode"] = "B"
        self.assertEqual(check(t, mandate_text=mandate.render(d)),
                         ["change: the settings change nothing in policy/mandate.yaml"])

    def test_an_ask_changes_no_file(self):
        with tempfile.TemporaryDirectory() as root:
            for rel, src in (("design/spec.json", os.path.join(ROOT, "design", "spec.json")),
                             ("policy/mandate.yaml", seed_path("policy/mandate.yaml"))):
                dst = os.path.join(root, *rel.split("/"))
                os.makedirs(os.path.dirname(dst))
                shutil.copyfile(src, dst)
            os.makedirs(os.path.join(root, "asks"))
            p = os.path.join(root, "asks", AID + ".md")
            with open(p, "w") as f:
                f.write(text(s_change="departments.marketing.mode = B\ndelegation.plan = L1"))
            self.assertEqual(ask.validate_file(p, root=root, today=TODAY), [])
            with open(os.path.join(root, "policy", "mandate.yaml")) as f:
                self.assertEqual(f.read(), MANDATE)
            self.assertEqual(mandate.load(root).mode("marketing"), "A")
            self.assertEqual(sorted(os.listdir(root)), ["asks", "design", "policy"])
            wrong = os.path.join(root, "asks", "notes.md")
            shutil.copyfile(p, wrong)
            self.assertEqual(ask.validate_file(wrong, root=root, today=TODAY),
                             ["the path must be asks/<ask_id>.md, A-<YYYY>w<WW>-<NN>"])
            self.assertEqual(ask.validate_file(os.path.join(root, "asks", "A-2026w52-09.md"), root=root),
                             ["the file cannot be read as UTF-8 text"])


class LaneChangeTest(unittest.TestCase):
    def check_lane(self, change):
        return check(text(kind="tools", target="lanes", s_change=change))

    def test_one_lane_four_values(self):
        self.assertEqual(self.check_lane(LANE_CHANGE), [])
        lane, values = ask.lane_change(LANE_CHANGE)
        self.assertEqual(lane, "ghost:wl")
        self.assertEqual(values, {"adapter": "lanes.ghost", "agents": "content_writer,seo_strategist",
                                  "channel": "blog", "undo": "yes"})

    def test_refusals(self):
        lines = LANE_CHANGE.split("\n")
        for change, needle in (
                ("\n".join(lines[:3]), "the change must set adapter, agents, channel, undo of one lane"),
                ("\n".join(lines + [lines[0]]), "a key is set twice"),
                ("\n".join(lines[:3] + ["lanes.other:wl.undo = yes"]), "an ask opens one lane"),
                ("\n".join(lines[:3] + ["lanes.ghost:wl.undo = maybe"]), "undo must be yes or no"),
                ("\n".join(lines[:3] + ["lanes.ghost:wl.undo ="]), "a value is empty"),
                ("\n".join(lines + ["lanes.ghost:wl.key_variable = MY_KEY"]), "a key is not one of"),
                (LANE_CHANGE.replace("ghost:wl", "ghost"), "the lane id is not <tool slug>:<scope slug>"),
                ("Open a lane for the blog.", "a line is not `lanes.<lane id>.<key> = <value>`")):
            with self.subTest(needle=needle):
                errors = self.check_lane(change)
                self.assertEqual(len(errors), 1, errors)
                self.assertIn(needle, errors[0])


class CardShAskCheckTest(unittest.TestCase):
    def test_card_sh_ask_check(self):
        from tests.skills import helpers
        today = datetime.datetime.now(tz=datetime.timezone.utc).date()
        soon = (today + datetime.timedelta(days=14)).isoformat()
        with tempfile.TemporaryDirectory() as tmp:
            root = helpers.make_repo(tmp)
            os.makedirs(os.path.join(root, "policy"))
            shutil.copyfile(seed_path("policy/mandate.yaml"), os.path.join(root, "policy", "mandate.yaml"))
            os.makedirs(os.path.join(root, "asks"))
            good, bad = "asks/%s.md" % AID, "asks/A-2026w52-02.md"
            with open(os.path.join(root, good), "w") as f:
                f.write(text(expires=soon))
            with open(os.path.join(root, bad), "w") as f:
                f.write(text(ask_id="A-2026w52-02", expires=soon, s_change="departments.marketing.mode = D"))
            p = helpers.run_script(root, "card.sh", "ask-check", good)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("ok %s" % good, p.stdout)
            p = helpers.run_script(root, "card.sh", "ask-check", good, bad)
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            self.assertIn("ok %s" % good, p.stdout)
            self.assertIn("invalid %s" % bad, p.stdout)
            self.assertIn("the mandate would break rule mode", p.stdout)
            with open(os.path.join(root, "policy", "mandate.yaml")) as f:
                self.assertEqual(f.read(), MANDATE)

    def test_a_session_may_run_it(self):
        from lib import bash_policy
        ok, rule, _ = bash_policy.check("scripts/card.sh ask-check asks/%s.md" % AID, "acme/mkt-demo", ROOT, cwd=ROOT)
        self.assertTrue(ok, rule)


if __name__ == "__main__":
    unittest.main()
