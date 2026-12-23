"""The engineering department spec (packs/eng/design/spec.json): five agents, valid for the core's
readers (cards, spec, route, the generator), with the values of build plan section 6.2."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.packs import support as ps
from tests.packs_eng import support

import export_agents as ex  # noqa: E402
import gen_agents  # noqa: E402
from lib import cards, pack, spec  # noqa: E402

SPEC_FILE = support.pack_file("design/spec.json")
RULE1 = "File bytes, page images, extracted text and file names NEVER go over the network"

BRIEF = """---
brief_id: E-2026w45-01
week: 2026-w45
bet: R-B-2026w45-02
owner: frontend_engineer
reviewers: code_reviewer
hitl_tier: T2
deadline: 2026-11-14
status: open
friday_batch: no
---

""" + "".join("## %s\n\nnone\n\n" % s for s in cards.BRIEF_SECTIONS)


def load():
    return json.loads(support.read(SPEC_FILE))


class SpecShapeTest(unittest.TestCase):
    def setUp(self):
        self.sp = load()
        self.by_id = dict((a["id"], a) for a in self.sp["agents"])

    def test_the_five_agents(self):
        self.assertEqual([a["id"] for a in self.sp["agents"]], list(support.AGENT_IDS))
        levels = dict((a["id"], a["level"]) for a in self.sp["agents"])
        self.assertEqual(levels, {"eng_lead": "Head", "frontend_engineer": "Specialist",
                                  "tracking_engineer": "Specialist", "qa_engineer": "Specialist",
                                  "code_reviewer": "Control"})
        self.assertEqual(self.by_id["eng_lead"]["reportsTo"], "human")
        self.assertEqual(self.by_id["code_reviewer"]["reportsTo"], "human")
        for aid in ("frontend_engineer", "tracking_engineer", "qa_engineer"):
            self.assertEqual(self.by_id[aid]["reportsTo"], "eng_lead")
        self.assertEqual(set(a["pod"] for a in self.sp["agents"]), set(p["id"] for p in self.sp["pods"]))
        self.assertEqual(self.by_id["code_reviewer"]["pod"], "control")

    def test_autonomy_doers_l0_control_l3_block_only(self):
        for a in self.sp["agents"]:
            self.assertEqual(a["autonomy"], "L3" if a["level"] == "Control" else "L0", a["id"])
        self.assertEqual(self.sp["controlLanes"], ["block"])
        seed = gen_agents.seed_trust(self.sp)
        self.assertEqual(seed["code_reviewer"], {"level": "L3", "lanes": {"block": "L3"}})
        for aid in support.AGENT_IDS[:4]:
            self.assertEqual(seed[aid], {"level": "L0", "lanes": {}})

    def test_every_field_the_page_text_needs(self):
        keys = ("id", "name", "level", "pod", "reportsTo", "mission", "responsibilities", "objectives", "kpis",
                "tools", "autonomy", "approvalGates", "cadence", "top1Habits", "inputs", "outputs")
        for a in self.sp["agents"]:
            for k in keys:
                with self.subTest(agent=a["id"], key=k):
                    self.assertTrue(a.get(k), "%s lacks %s" % (a["id"], k))
            for kpi in a["kpis"]:
                self.assertTrue(kpi["metric"] and kpi["target"], a["id"])
            self.assertLessEqual(len(ex.description(a)), ex.DESCRIPTION_MAX, a["id"])
            self.assertTrue(ex.spec_text(a, self.sp).startswith("ROLE: " + a["name"]))

    def test_kpis_are_the_plans_outcomes(self):
        metrics = dict((a["id"], " | ".join(k["metric"] + " " + k["target"] for k in a["kpis"])) for a in self.sp["agents"])
        self.assertIn("median 5 workdays or less", metrics["eng_lead"])
        self.assertIn("under 10%", metrics["eng_lead"])
        self.assertIn("Lighthouse budget", metrics["frontend_engineer"])
        self.assertIn("within 24 hours", metrics["tracking_engineer"])
        self.assertIn("at most 1", metrics["qa_engineer"])
        self.assertIn("within 60 minutes", metrics["code_reviewer"])
        self.assertIn("under 10% of blocks", metrics["code_reviewer"])

    def test_tools_parse_and_hold_no_write_live_or_spend(self):
        grants = gen_agents.all_grants(self.sp)
        for aid, gs in grants.items():
            self.assertTrue(gs, aid)
            for g in gs:
                with self.subTest(agent=aid, lane=g["lane"]):
                    self.assertIn(g["scope"], ("R", "WD", "WL internal"))
                    self.assertNotIn(g["scope"], ("WL", "spend"))
        text = gen_agents.render_scopes(self.sp, gen_agents.seed_trust(self.sp))
        self.assertNotIn("effective: WL", text)
        self.assertNotIn("effective: spend", text)

    def test_brief_and_card_fields_are_the_contract(self):
        self.assertEqual([b["field"] for b in self.sp["orchestration"]["brief"]], cards.BRIEF_SECTIONS)
        self.assertEqual([b["field"] for b in self.sp["orchestration"]["resultCard"]], cards.CARD_SECTIONS)

    def test_tiers_for_the_router(self):
        tiers = self.sp["hitl"]["tiers"]
        self.assertEqual([t["tier"] for t in tiers], ["T0", "T1", "T2", "T3"])
        for t in tiers:
            self.assertTrue(t["approver"] and t["sla"], t["tier"])

    def test_rule_one_is_a_department_rule(self):
        rules = " ".join(p["rule"] for p in self.sp["principles"])
        self.assertIn(RULE1, rules)

    def test_the_repository_text_is_valid(self):
        r = ex._repository(self.sp)
        self.assertEqual(r["formatDoc"], "eng/RULES.md")
        self.assertEqual(sorted(r["cardKeys"]), ["deploy"])
        titles = [s["title"] for s in r["sections"]]
        for t in ("BEFORE YOU START", "WHAT YOU CAN DO", "YOUR PATHS", "THE PRIVACY RULE", "UNTRUSTED TEXT",
                  "WHERE YOU RUN", "WHAT YOU EXAMINE"):
            self.assertIn(t, titles)

    def test_a_bad_repository_object_stops_the_generator(self):
        for change in (lambda r: r.pop("formatDoc"),
                       lambda r: r["sections"][0].update({"for": "everyone"}),
                       lambda r: r["sections"][0].update({"for": ["nobody"]}),
                       lambda r: r["sections"][0].update({"title": "lower case"}),
                       lambda r: r["sections"][0].update({"lines": []}),
                       lambda r: r.update({"extra": 1})):
            sp = load()
            change(sp["repository"])
            with self.assertRaises(ex.ExportError):
                ex.render(sp["agents"][0], sp, pack=ps.eng_pack())

    def test_bad_control_lanes_stop_the_generator(self):
        for lanes in ([], ["delete"], "block"):
            sp = load()
            sp["controlLanes"] = lanes
            with self.assertRaises(gen_agents.GenError):
                gen_agents.seed_trust(sp)


class SpecInTheInstalledLayoutTest(unittest.TestCase):
    """The core reads the real spec where the install puts it (eng/design/spec.json)."""

    @classmethod
    def setUpClass(cls):
        cls.root, _ = support.installed()
        cls.pk = pack.load_file(os.path.join(cls.root, "eng", "pack.json"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_spec_readers(self):
        self.assertEqual(spec.agent_ids(self.root, self.pk), list(support.AGENT_IDS))
        self.assertEqual(spec.control_ids(self.root, self.pk), ["code_reviewer"])
        self.assertEqual(spec.pod_of("tracking_engineer", self.root, self.pk), "build")

    def test_an_eng_card_validates_against_the_real_spec(self):
        self.assertEqual(cards.validate_card_text(ps.ENG_CARD, card_id="E-2026w45-01", root=self.root, pack=self.pk), [])
        bad = ps.ENG_CARD.replace("agent: frontend_engineer", "agent: chief_of_staff")
        self.assertIn("agent is not an agent id from eng/design/spec.json",
                      cards.validate_card_text(bad, card_id="E-2026w45-01", root=self.root, pack=self.pk))

    def test_an_eng_brief_validates(self):
        self.assertEqual(cards.validate_brief_text(BRIEF, root=self.root, pack=self.pk), [])
        bad = BRIEF.replace("reviewers: code_reviewer", "reviewers: qa_engineer")
        self.assertIn("reviewer 'qa_engineer' is not a control agent", cards.validate_brief_text(bad, self.root, self.pk))

    def route(self, *args):
        p = subprocess.run([sys.executable, os.path.join(self.root, "eng", "core", "route.py")] + list(args),
                           cwd=self.root, env=support.clean_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_the_router_uses_the_eng_tiers(self):
        out = self.route("--tier-floor", "T2", "--untrusted-inputs")
        self.assertEqual(out["tier"], "T2")
        self.assertIn("Owner Desk", out["approver"])
        out = self.route("--tier-floor", "T3")
        self.assertEqual(out["tier"], "T3")
        self.assertIn("owner-ok", out["approver"])
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "E-2026w45-01.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write(ps.ENG_CARD.replace("confidence: 0.8", "confidence: 0.5"))
            self.assertEqual(self.route("--tier-floor", "T2", "--card", path)["tier"], "T3")


if __name__ == "__main__":
    unittest.main()
