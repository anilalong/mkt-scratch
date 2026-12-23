"""scripts/lib/mandate.py and scripts/fill_mandate.sh: the mandate file, its loader and the owner tool
that writes it (docs/CONTRACTS.md section 29.1, build package 3.3, COMPAT.md item 245).

- the template's file is the loader's own form of the default: mode A everywhere, nothing delegated;
- the loader fails closed: a missing file, a file that does not parse and every broken rule give
  mode A for every department, no delegated class and ceiling L0;
- a mode or a ceiling above what this release builds is invalid;
- the limits that need another file: the intake caps, the caps of the spec, the lane registry;
- settings: the lines an ask and the owner tool use;
- the owner tool writes only what the check would pass, and refuses sessions.

A product owns its mandate and its lane registry, so every test reads the template's copies from
tests/seed/ (tests/repo_state.py); tests/config/test_repo_state.py keeps them equal to the template's
files.
"""

import datetime
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import mandate, miniyaml, spec  # noqa: E402
from tests.repo_state import seed_path, seed_read, template_seed_only  # noqa: E402

DEPARTMENTS = ["office", "marketing", "finance"]
FILL_SH = os.path.join(ROOT, "scripts", "fill_mandate.sh")
FILL_PY = os.path.join(ROOT, "scripts", "fill_mandate.py")


def data(**over):
    d = mandate.default_data(DEPARTMENTS)
    d.update(over)
    return d


def with_rows(mode="B", delegation=(("plan", "L1"),), ceiling="L1", **departments):
    d = mandate.default_data(DEPARTMENTS)
    for row in d["departments"]:
        row["mode"] = mode
        row.update(departments.get(row["id"], {}))
    d["delegation"] = [{"class": c, "level": l} for c, l in delegation]
    d["ceiling"] = ceiling
    return d


def rules(errors):
    return sorted(set(e[0] for e in errors))


class TemplateFileTest(unittest.TestCase):
    def test_the_template_ships_the_default_in_the_one_form(self):
        text = seed_read("policy/mandate.yaml")
        self.assertEqual(mandate.department_ids(ROOT), DEPARTMENTS)
        self.assertEqual(text, mandate.render(mandate.default_data(DEPARTMENTS)))
        parsed = mandate.parse(text)
        self.assertEqual(parsed, mandate.default_data(DEPARTMENTS))
        self.assertEqual(mandate.validate(parsed, DEPARTMENTS), [])

    @template_seed_only("the template's mandate, mode A everywhere")
    def test_the_checkout_of_the_template_loads_as_mode_a(self):
        m = mandate.load(ROOT)
        self.assertFalse(m.closed)
        self.assertEqual([m.mode(d) for d in DEPARTMENTS], ["A", "A", "A"])
        self.assertEqual(m.data, mandate.default_data(DEPARTMENTS))

    def test_the_template_is_mode_a_with_nothing_delegated(self):
        m = mandate.load_text(seed_read("policy/mandate.yaml"), DEPARTMENTS)
        self.assertFalse(m.closed)
        self.assertEqual(m.errors, [])
        for d in DEPARTMENTS:
            self.assertEqual(m.mode(d), "A")
            self.assertIsNone(m.headcount(d))
            self.assertEqual(m.envelope(d), (None, None))
            for c in mandate.CLASSES:
                self.assertIsNone(m.delegation_level(d, c))
        self.assertEqual(m.ceiling(), "L0")
        self.assertEqual(m.limit("overturn_rate_max_pct"), "5")
        self.assertEqual(m.limit("check_in_days"), "10")
        self.assertIsNone(m.limit("refund_rate_max_pct"))
        self.assertIsNone(m.limit("no_such_limit"))

    def test_it_holds_no_value_of_a_product(self):
        text = seed_read("policy/mandate.yaml")
        low = text.lower()
        for word in ("unplugpdf", "stripe", "paddle"):
            self.assertNotIn(word, low)
        for line in text.splitlines():
            self.assertLessEqual(len(line), 110, line)

    def test_render_round_trips_a_filled_mandate(self):
        d = with_rows(marketing={"headcount": "12", "paid_usd": "100", "agent_usd": "250"})
        d["objective"].update(period="2027-01", net_revenue_target_usd="500", refund_rate_max_pct="4.5",
                              store_rating_min="4.2")
        d["lanes"] = [{"id": "dryrun:noop", "ceiling": "L1", "paid_usd": ""}]
        text = mandate.render(d)
        self.assertEqual(mandate.parse(text), d)
        self.assertEqual(mandate.render(mandate.parse(text)), text)
        self.assertEqual(mandate.validate(mandate.parse(text), DEPARTMENTS), [])

    def test_the_form_names_what_the_release_builds(self):
        self.assertEqual(mandate.MODES, ("A", "B", "C", "D"))
        self.assertEqual(mandate.MODE_MAX, "B")
        self.assertEqual(mandate.LEVELS, ("L0", "L1", "L2"))
        self.assertEqual(mandate.CEILING_MAX, "L1")
        self.assertEqual(mandate.CLASSES, ("plan", "brief", "memory", "draft", "report", "directive", "claim-fact"))
        self.assertNotIn("owner", mandate.CLASSES)
        self.assertEqual(mandate.SCHEMAS, (1,))
        self.assertEqual(mandate.TOP_KEYS, ("schema", "objective", "limits", "ceiling", "departments",
                                            "delegation", "lanes"))


class FailClosedTest(unittest.TestCase):
    def assertClosed(self, m, rule=None):
        self.assertTrue(m.closed)
        self.assertTrue(m.errors)
        if rule:
            self.assertIn(rule, [e[0] for e in m.errors])
        for d in DEPARTMENTS + ["no_such_department"]:
            self.assertEqual(m.mode(d), "A")
            self.assertIsNone(m.headcount(d))
            self.assertEqual(m.envelope(d), (None, None))
            for c in mandate.CLASSES + ("owner", "action"):
                self.assertIsNone(m.delegation_level(d, c))
        self.assertEqual(m.ceiling(), "L0")
        self.assertEqual(m.ceiling("dryrun:noop"), "L0")
        self.assertIsNone(m.lane_envelope("dryrun:noop"))
        for name in mandate.LIMIT_KEYS + mandate.OBJECTIVE_KEYS:
            self.assertIsNone(m.limit(name))

    def test_a_missing_file(self):
        self.assertClosed(mandate.load_text(None, DEPARTMENTS), "missing")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "design"))
            shutil.copyfile(os.path.join(ROOT, "design", "spec.json"), os.path.join(d, "design", "spec.json"))
            self.assertClosed(mandate.load(d), "missing")

    def test_a_checkout_with_no_spec(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "policy"))
            with open(os.path.join(d, "policy", "mandate.yaml"), "w") as f:
                f.write(mandate.render(with_rows()))
            m = mandate.load(d)
            self.assertTrue(m.closed)
            self.assertEqual(m.mode("marketing"), "A")
            self.assertIsNone(m.delegation_level("marketing", "plan"))

    def test_text_that_does_not_parse(self):
        for text in ("schema: 1\n\tobjective: x\n", "- a\n- b\n", "schema: 1\nschema: 1\n", "{", 7, b"schema: 1\n"):
            with self.subTest(text=text):
                self.assertClosed(mandate.load_text(text, DEPARTMENTS))

    def test_an_open_mandate_answers_what_it_says(self):
        d = with_rows(marketing={"headcount": "12", "paid_usd": "0", "agent_usd": "250"})
        d["departments"][2]["mode"] = "A"
        d["lanes"] = [{"id": "dryrun:noop", "ceiling": "L0", "paid_usd": "40"}]
        m = mandate.load_text(mandate.render(d), DEPARTMENTS)
        self.assertFalse(m.closed)
        self.assertEqual(m.mode("marketing"), "B")
        self.assertEqual(m.delegation_level("marketing", "plan"), "L1")
        self.assertIsNone(m.delegation_level("marketing", "draft"), "a class with no row is not delegated")
        self.assertIsNone(m.delegation_level("marketing", "owner"))
        self.assertIsNone(m.delegation_level("finance", "plan"), "mode A delegates nothing, whatever the table says")
        self.assertIsNone(m.delegation_level("no_such_department", "plan"))
        self.assertEqual(m.headcount("marketing"), 12)
        self.assertEqual(m.envelope("marketing"), (0, 250))
        self.assertEqual(m.ceiling(), "L1")
        self.assertEqual(m.ceiling("dryrun:noop"), "L0")
        self.assertEqual(m.ceiling("ghost:wl"), "L1")
        self.assertEqual(m.lane_envelope("dryrun:noop"), 40)

    def test_every_broken_rule_closes_the_whole_mandate(self):
        """One bad value does not leave the other values in force: the reader gets mode A everywhere."""
        cases = {
            "a mode off the list": lambda d: d["departments"][1].update(mode="E"),
            "a mode above the release": lambda d: d["departments"][1].update(mode="C"),
            "mode D": lambda d: d["departments"][0].update(mode="D"),
            "a lower-case mode": lambda d: d["departments"][1].update(mode="b"),
            "a ceiling above the release": lambda d: d.update(ceiling="L2"),
            "L3": lambda d: d.update(ceiling="L3"),
            "an unknown class": lambda d: d["delegation"].append({"class": "action", "level": "L1"}),
            "the class owner": lambda d: d["delegation"].append({"class": "owner", "level": "L0"}),
            "a level off the ladder": lambda d: d["delegation"].append({"class": "draft", "level": "L3"}),
            "a class twice": lambda d: d["delegation"].append({"class": "plan", "level": "L0"}),
            "a department twice": lambda d: d["departments"].append(dict(d["departments"][0])),
            "a department missing": lambda d: d["departments"].pop(),
            "a department the spec does not have": lambda d: d["departments"].append(
                {"id": "sales", "mode": "A", "headcount": "", "paid_usd": "", "agent_usd": ""}),
            "a schema from the future": lambda d: d.update(schema="2"),
            "schema zero": lambda d: d.update(schema="0"),
            "an unknown top-level key": lambda d: d.update(auto_merge="yes"),
            "a missing top-level key": lambda d: d.pop("lanes"),
            "an unknown department key": lambda d: d["departments"][0].update(owner="yes"),
            "a missing department key": lambda d: d["departments"][0].pop("agent_usd"),
            "a negative envelope": lambda d: d["departments"][1].update(paid_usd="-5"),
            "an envelope with cents": lambda d: d["departments"][1].update(agent_usd="10.50"),
            "a headcount in words": lambda d: d["departments"][1].update(headcount="twelve"),
            "a percent over 100": lambda d: d["limits"].update(overturn_rate_max_pct="101"),
            "no check-in window": lambda d: d["limits"].update(check_in_days="0"),
            "a check-in window of a year": lambda d: d["limits"].update(check_in_days="365"),
            "a target with no month": lambda d: d["objective"].update(net_revenue_target_usd="500"),
            "a month that is not one": lambda d: d["objective"].update(period="2027-13"),
            "a rating above 5": lambda d: d["objective"].update(store_rating_min="6"),
            "a lane id that is not one": lambda d: d["lanes"].append({"id": "ghost", "ceiling": "L0", "paid_usd": ""}),
            "a lane ceiling above the release": lambda d: d["lanes"].append(
                {"id": "ghost:wl", "ceiling": "L2", "paid_usd": ""}),
            "delegation as text": lambda d: d.update(delegation=""),
            "departments as a map": lambda d: d.update(departments={"marketing": "B"}),
            "objective as a list": lambda d: d.update(objective=[]),
        }
        for name, change in cases.items():
            with self.subTest(case=name):
                d = with_rows()
                change(d)
                self.assertTrue(mandate.validate(d, DEPARTMENTS), "the case must break a rule")
                # miniyaml.dumps writes the data as it is; render() would write only the keys of the form.
                text = miniyaml.dumps(d)
                self.assertEqual(miniyaml.loads(text), d)
                self.assertClosed(mandate.load_text(text, DEPARTMENTS))

    def test_the_rule_ids(self):
        d = with_rows()
        d["departments"][1]["mode"] = "C"
        self.assertEqual(rules(mandate.validate(d, DEPARTMENTS)), ["mode"])
        d = with_rows(ceiling="L2")
        self.assertEqual(rules(mandate.validate(d, DEPARTMENTS)), ["ceiling"])
        d = with_rows(delegation=(("action", "L1"),))
        self.assertEqual(rules(mandate.validate(d, DEPARTMENTS)), ["delegation"])
        d = with_rows()
        d["departments"].pop()
        self.assertEqual(rules(mandate.validate(d, DEPARTMENTS)), ["department"])
        self.assertEqual(mandate.validate(d), [], "without the spec's ids the department rule does not apply")
        self.assertEqual(rules(mandate.validate([], DEPARTMENTS)), ["schema"])

    def test_messages_never_hold_a_value(self):
        d = with_rows()
        d["departments"][1].update(mode="SecretMode77", paid_usd="SecretSpend88", headcount="SecretHeads99")
        d["ceiling"] = "SecretCeiling66"
        d["delegation"] = [{"class": "SecretClass55", "level": "L1"}, {"class": "plan", "level": "SecretLevel44"}]
        d["lanes"] = [{"id": "SecretLane33", "ceiling": "L0", "paid_usd": ""}]
        d["objective"]["period"] = "SecretMonth22"
        errors = mandate.validate(d, DEPARTMENTS)
        self.assertGreaterEqual(len(errors), 7)
        text = " ".join(" ".join(e) for e in errors) + str(mandate.MandateError(errors))
        self.assertNotIn("Secret", text)
        m = mandate.load_text("schema: 1\nSecretKey11: [oops\n", DEPARTMENTS)
        self.assertNotIn("Secret", " ".join(" ".join(e) for e in m.errors))

    def test_mode_allows(self):
        for c in mandate.CLASSES:
            self.assertFalse(mandate.mode_allows("A", c))
            self.assertTrue(mandate.mode_allows("B", c))
        for mode in mandate.MODES + ("", "E", None):
            self.assertFalse(mandate.mode_allows(mode, "owner"))
            self.assertFalse(mandate.mode_allows(mode, "action"))
        self.assertFalse(mandate.mode_allows("E", "plan"))


class CrossFileTest(unittest.TestCase):
    def cross(self, d, paid=100, agent=300, product_type="Free online tool", registry=("dryrun:noop",)):
        return mandate.cross_errors(d, paid, agent, product_type, None if registry is None else list(registry), ROOT)

    def test_the_default_needs_no_other_file(self):
        self.assertEqual(self.cross(data(), None, None, None, None), [])

    def test_envelopes_at_the_caps_pass_and_one_dollar_more_fails(self):
        d = with_rows(marketing={"paid_usd": "100", "agent_usd": "250"}, office={"paid_usd": "0", "agent_usd": "50"})
        self.assertEqual(self.cross(d), [])
        d["departments"][1]["paid_usd"] = "101"
        errors = self.cross(d)
        self.assertEqual([e[:2] for e in errors], [("envelope-cap", "departments.*.paid_usd")])
        self.assertIn("monthly_paid_budget_cap", errors[0][2])
        d["departments"][1]["paid_usd"] = "100"
        d["departments"][2]["agent_usd"] = "1"
        errors = self.cross(d)
        self.assertEqual([e[:2] for e in errors], [("envelope-cap", "departments.*.agent_usd")])
        self.assertIn("monthly_agent_budget_cap", errors[0][2])

    def test_the_envelopes_add_up(self):
        d = with_rows(marketing={"paid_usd": "60"}, office={"paid_usd": "30"}, finance={"paid_usd": "11"})
        self.assertEqual(rules(self.cross(d)), ["envelope-cap"])
        d["departments"][2]["paid_usd"] = "10"
        self.assertEqual(self.cross(d), [])

    def test_an_envelope_with_no_intake_cap_fails(self):
        d = with_rows(marketing={"paid_usd": "0", "agent_usd": "0"})
        errors = self.cross(d, None, None)
        self.assertEqual(sorted(e[1] for e in errors),
                         ["departments.marketing.agent_usd", "departments.marketing.paid_usd"])
        self.assertEqual(rules(errors), ["envelope-cap"])

    def test_caps_of_the_intake(self):
        self.assertEqual(mandate.caps_of({"monthly_paid_budget_cap": "0", "monthly_agent_budget_cap": "400"}),
                         (0, 400))
        self.assertEqual(mandate.caps_of({"monthly_paid_budget_cap": "", "monthly_agent_budget_cap": " 250 "}),
                         (None, 250))
        self.assertEqual(mandate.caps_of({"monthly_paid_budget_cap": "about 100", "monthly_agent_budget_cap": "-1"}),
                         (None, None))
        self.assertEqual(mandate.caps_of(None), (None, None))
        self.assertEqual(mandate.caps_of({}), (None, None))

    def test_a_headcount_never_raises_a_cap_of_the_spec(self):
        caps = dict((r["department"], r["cap"]) for r in spec.department_rollout("Free online tool", ROOT))
        self.assertEqual(caps, {"office": 1, "finance": 2})
        d = with_rows(office={"headcount": "1"}, finance={"headcount": "2"},
                      marketing={"headcount": str(mandate.PHASE_CAP_MAX)})
        self.assertEqual(self.cross(d), [])
        for dep, over in (("office", "2"), ("finance", "3"), ("marketing", str(mandate.PHASE_CAP_MAX + 1))):
            with self.subTest(department=dep):
                d = with_rows(**{dep: {"headcount": over}})
                errors = self.cross(d)
                self.assertEqual([e[:2] for e in errors], [("headcount-cap", "departments.%s.headcount" % dep)])
        d = with_rows(office={"headcount": "0"})
        self.assertEqual(self.cross(d), [], "a headcount of 0 keeps a department asleep")
        d = with_rows(office={"headcount": "1"})
        self.assertEqual(rules(self.cross(d, product_type=None)), ["headcount-cap"])

    def test_the_phase_cap_is_the_last_cap_of_the_enable_list_check(self):
        import importlib.util
        path = os.path.join(ROOT, "scripts", "checks", "enable-list.py")
        loader_spec = importlib.util.spec_from_file_location("enable_list_check_for_mandate", path)
        mod = importlib.util.module_from_spec(loader_spec)
        loader_spec.loader.exec_module(mod)
        self.assertEqual(mandate.PHASE_CAP_MAX, mod.CAP_AFTER)

    def test_a_lane_row_names_a_lane_of_the_registry(self):
        d = with_rows()
        d["lanes"] = [{"id": "dryrun:noop", "ceiling": "L1", "paid_usd": "100"}]
        self.assertEqual(self.cross(d), [])
        self.assertEqual([e[:2] for e in self.cross(d, registry=())], [("lane", "lanes.dryrun:noop")])
        self.assertEqual([e[:2] for e in self.cross(d, registry=None)], [("lane", "lanes.dryrun:noop")])
        d["lanes"][0]["paid_usd"] = "101"
        self.assertEqual([e[:2] for e in self.cross(d)], [("envelope-cap", "lanes.dryrun:noop.paid_usd")])
        self.assertEqual(rules(self.cross(d, paid=None)), ["envelope-cap"])

    def test_lane_ids_of_the_registry(self):
        self.assertIn("dryrun:noop", mandate.lane_ids(seed_read("policy/lanes.yaml")))
        self.assertIsNone(mandate.lane_ids(None))
        self.assertIsNone(mandate.lane_ids("lanes: [oops\n\tx"))
        self.assertIsNone(mandate.lane_ids("lanes: text\n"))
        self.assertEqual(mandate.lane_ids("schema: 1\nlanes: []\n"), [])
        self.assertEqual(mandate.lane_ids("schema: 1\n"), [])


class SettingsTest(unittest.TestCase):
    def apply(self, d, *lines):
        return mandate.apply_settings(d, [mandate.parse_setting(ln) for ln in lines])

    def test_parse_setting(self):
        self.assertEqual(mandate.parse_setting("departments.marketing.mode = B"),
                         (("departments", "marketing", "mode"), "B"))
        self.assertEqual(mandate.parse_setting("  lanes.dryrun:noop.ceiling=L1 "),
                         (("lanes", "dryrun:noop", "ceiling"), "L1"))
        self.assertEqual(mandate.parse_setting("objective.period ="), (("objective", "period"), ""))
        for bad in ("", "mode B", "departments.marketing.mode = B # now", "ceiling = L1; rm", "= B",
                    "ceiling = $(x)", "Ceiling = L1", "a = b = c", None, 7, "ceiling = L1\nceiling = L2"):
            with self.subTest(line=bad):
                with self.assertRaises(mandate.MandateError) as cm:
                    mandate.parse_setting(bad)
                self.assertEqual(cm.exception.errors[0][0], "setting")

    def test_each_path(self):
        d = data()
        out = self.apply(d, "ceiling = L1", "departments.marketing.mode = B", "departments.marketing.paid_usd = 0",
                         "departments.office.headcount = 1", "delegation.plan = L1", "delegation.brief = L0",
                         "limits.check_in_days = 7", "objective.period = 2027-01",
                         "objective.net_revenue_target_usd = 500", "lanes.dryrun:noop.ceiling = L1")
        self.assertEqual(d, mandate.default_data(DEPARTMENTS), "the input is not changed")
        self.assertEqual(mandate.validate(out, DEPARTMENTS), [])
        m = mandate.Mandate(out, DEPARTMENTS)
        self.assertEqual(m.mode("marketing"), "B")
        self.assertEqual(m.mode("office"), "A")
        self.assertEqual(m.delegation_level("marketing", "plan"), "L1")
        self.assertEqual(m.delegation_level("marketing", "brief"), "L0")
        self.assertEqual(m.headcount("office"), 1)
        self.assertEqual(m.ceiling("dryrun:noop"), "L1")
        self.assertEqual(out["lanes"], [{"id": "dryrun:noop", "ceiling": "L1", "paid_usd": ""}])
        back = self.apply(out, "delegation.plan = none", "delegation.brief = L1", "lanes.dryrun:noop = none",
                          "departments.marketing.paid_usd =")
        self.assertEqual(back["delegation"], [{"class": "brief", "level": "L1"}])
        self.assertEqual(back["lanes"], [])
        self.assertEqual(back["departments"][1]["paid_usd"], "")

    def test_a_path_that_does_not_exist(self):
        for line in ("schema = 2", "departments.sales.mode = B", "departments.marketing.id = office",
                     "departments.marketing = B", "limits.no_such = 1", "objective.no_such = 1",
                     "lanes.dryrun:noop.id = x:y", "lanes.dryrun:noop = L1", "delegation = L1",
                     "delegation.plan.level = L1", "auto_merge = yes"):
            with self.subTest(line=line):
                with self.assertRaises(mandate.MandateError) as cm:
                    self.apply(data(), line)
                self.assertEqual(cm.exception.errors[0][0], "setting")

    def test_a_setting_can_give_an_invalid_mandate_and_the_caller_validates(self):
        out = self.apply(data(), "departments.marketing.mode = D", "delegation.action = L1", "ceiling = L2")
        self.assertEqual(rules(mandate.validate(out, DEPARTMENTS)), ["ceiling", "delegation", "mode"])


# --------------------------------------------------------------------------- scripts/fill_mandate.sh

INTAKE = """---
product_type: Free online tool
platforms: Web
core_value_event: User exports a finished file
alternative_today: A spreadsheet and screenshots
price_and_trial: Free tier; Pro 8 USD per month
target_markets: US, UK, DE
monthly_paid_budget_cap: "%s"
monthly_agent_budget_cap: "%s"
founder_hours_per_week: "11"
existing_accounts_and_tools: PostHog, Search Console
launch_status: Launched 3 weeks ago, 400 users
legal_constraints: none
---

Free notes.
"""

ASK = """---
ask_id: %(ask_id)s
kind: budget
from_agent: cmo
department: marketing
target: mandate
expected_net_revenue_usd: unknown
cost_usd: 0
expires: %(expires)s
prepared: none
---

## ask

Let the controls approve plans in marketing.

## change

departments.marketing.mode = B
delegation.plan = L1
ceiling = L1

## expected_net_revenue

Unknown: the change saves owner time and adds no revenue by itself.

## cost

Nothing a month.

## risk

A wrong plan merges without you. The weekly audit sample reads a tenth of them again.

## undo

departments.marketing.mode = A

## no_answer

Nothing changes: you keep approving every plan.
"""


class FillMandateTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="mkt-fill-mandate-")
        self.addCleanup(shutil.rmtree, self.root, True)
        for rel in ("design/spec.json", "policy/mandate.yaml", "policy/lanes.yaml"):
            dst = os.path.join(self.root, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            # The spec is the template's in every repository; the other two are a product's own.
            src = os.path.join(ROOT, *rel.split("/")) if rel.startswith("design/") else seed_path(rel)
            shutil.copyfile(src, dst)
        self.put("memory/00-intake.md", INTAKE % ("100", "300"))
        awake = spec.foundation_agents("Free online tool", ROOT)
        self.put("memory/enable-list.yaml", miniyaml.dumps({
            "product_type": "Free online tool", "day0": "2026-10-20", "phase": "Foundation", "canvas_gate": "no",
            "awake": list(awake), "paused": []}))

    def put(self, rel, text):
        p = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def get(self, rel="policy/mandate.yaml"):
        with open(os.path.join(self.root, *rel.split("/")), encoding="utf-8") as f:
            return f.read()

    def run_tool(self, *args, **env_extra):
        env = dict(os.environ)
        for k in ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS", "MKT_TZ", "MKT_NOW"):
            env.pop(k, None)
        env.update(env_extra)
        p = subprocess.run(["bash", FILL_SH, "--root", self.root] + list(args), env=env, cwd=self.root,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    def loaded(self):
        return mandate.load(self.root)

    def test_no_flag_changes_nothing_in_the_template(self):
        before = self.get()
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertIn("no change", out)
        self.assertEqual(self.get(), before)

    def test_a_hand_edit_is_written_back_in_the_one_form(self):
        self.put("policy/mandate.yaml", miniyaml.dumps(mandate.default_data(DEPARTMENTS)))
        code, out, err = self.run_tool()
        self.assertEqual(code, 0, err)
        self.assertIn("(only the form)", out)
        self.assertEqual(self.get(), mandate.render(mandate.default_data(DEPARTMENTS)))

    def test_envelopes_follow_the_intake_and_the_awake_agents(self):
        code, out, err = self.run_tool("--envelopes")
        self.assertEqual(code, 0, err)
        m = self.loaded()
        self.assertFalse(m.closed)
        # 12 awake in Foundation: 6 of marketing, 1 of the office, 5 controls of no department.
        self.assertEqual(m.envelope("marketing"), (100, 150))
        self.assertEqual(m.envelope("office"), (0, 25))
        self.assertEqual(m.envelope("finance"), (0, 0))
        paid = sum(m.envelope(d)[0] for d in DEPARTMENTS)
        agent = sum(m.envelope(d)[1] for d in DEPARTMENTS)
        self.assertEqual(paid, 100)
        self.assertLessEqual(agent, 300)
        self.assertEqual(m.mode("marketing"), "A", "the envelopes change no mode")
        again = self.get()
        code, out, err = self.run_tool("--envelopes")
        self.assertEqual(code, 0, err)
        self.assertIn("no change", out)
        self.assertEqual(self.get(), again)

    def test_envelopes_need_a_complete_intake_and_an_awake_agent(self):
        before = self.get()
        self.put("memory/00-intake.md", INTAKE % ("", "300"))
        code, out, err = self.run_tool("--envelopes")
        self.assertEqual(code, 1, out + err)
        self.assertIn("monthly_paid_budget_cap", err)
        self.assertIn("Nothing written", err)
        self.put("memory/00-intake.md", INTAKE % ("100", "300"))
        self.put("memory/enable-list.yaml", miniyaml.dumps({
            "product_type": "", "day0": "", "phase": "", "canvas_gate": "no", "awake": [], "paused": []}))
        code, out, err = self.run_tool("--envelopes")
        self.assertEqual(code, 1, out + err)
        self.assertIn("no agent is awake", err)
        self.assertEqual(self.get(), before)

    def test_set_writes_a_valid_change(self):
        code, out, err = self.run_tool("--set", "departments.marketing.mode=B", "--set", "delegation.plan=L1",
                                       "--set", "ceiling=L1", "--set", "limits.check_in_days=7")
        self.assertEqual(code, 0, err)
        self.assertIn("departments.marketing.mode: A -> B", out)
        self.assertIn("delegation.plan: (no row) -> L1", out)
        m = self.loaded()
        self.assertFalse(m.closed)
        self.assertEqual(m.delegation_level("marketing", "plan"), "L1")
        self.assertIsNone(m.delegation_level("office", "plan"))
        self.assertEqual(m.limit("check_in_days"), "7")
        self.assertEqual(self.get(), mandate.render(m.data))

    def test_a_dry_run_writes_nothing(self):
        before = self.get()
        code, out, err = self.run_tool("--dry-run", "--set", "departments.marketing.mode=B")
        self.assertEqual(code, 0, err)
        self.assertIn("dry run: 1 value(s) would change", out)
        self.assertEqual(self.get(), before)

    def test_what_the_check_would_fail_is_never_written(self):
        before = self.get()
        for args, needle in (
                (["--set", "departments.marketing.mode=C"], "mode"),
                (["--set", "ceiling=L2"], "ceiling"),
                (["--set", "delegation.action=L1"], "delegation"),
                (["--set", "departments.marketing.paid_usd=101"], "envelope-cap"),
                (["--set", "departments.marketing.agent_usd=200", "--set", "departments.office.agent_usd=101"],
                 "envelope-cap"),
                (["--set", "departments.office.headcount=2"], "headcount-cap"),
                (["--set", "lanes.ghost:wl.ceiling=L1"], "lane"),
                (["--set", "departments.sales.mode=B"], "setting"),
                (["--envelopes", "--set", "departments.finance.paid_usd=1"], "envelope-cap")):
            with self.subTest(args=args):
                code, out, err = self.run_tool(*args)
                self.assertEqual(code, 1, out + err)
                self.assertIn(needle, err)
                self.assertIn("Nothing written", err)
                self.assertEqual(self.get(), before)
        code, out, err = self.run_tool("--set", "not a setting")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.get(), before)

    def test_a_mandate_that_does_not_hold_is_not_rewritten(self):
        broken = self.get().replace("ceiling: L0", "ceiling: L9")
        self.put("policy/mandate.yaml", broken)
        code, out, err = self.run_tool("--set", "ceiling=L1")
        self.assertEqual(code, 2, out + err)
        self.assertIn("Fix it by hand first", err)
        self.assertEqual(self.get(), broken)

    def test_an_ask_is_applied_by_the_owner_only(self):
        today = datetime.datetime.now(tz=datetime.timezone.utc).date()
        self.put("asks/A-2026w52-01.md", ASK % {"ask_id": "A-2026w52-01",
                                                "expires": (today + datetime.timedelta(days=14)).isoformat()})
        code, out, err = self.run_tool("--dry-run", "--ask", "asks/A-2026w52-01.md")
        self.assertEqual(code, 0, err)
        self.assertIn("ask A-2026w52-01: 3 setting(s), kind budget, from cmo", out)
        self.assertEqual(self.loaded().mode("marketing"), "A", "a dry run approves nothing")
        code, out, err = self.run_tool("--ask", "asks/A-2026w52-01.md")
        self.assertEqual(code, 0, err)
        m = self.loaded()
        self.assertEqual((m.mode("marketing"), m.delegation_level("marketing", "plan"), m.ceiling()),
                         ("B", "L1", "L1"))

    def test_an_expired_or_invalid_ask_is_refused(self):
        before = self.get()
        today = datetime.datetime.now(tz=datetime.timezone.utc).date()
        self.put("asks/A-2026w52-02.md", ASK % {"ask_id": "A-2026w52-02",
                                                "expires": (today - datetime.timedelta(days=3)).isoformat()})
        code, out, err = self.run_tool("--ask", "asks/A-2026w52-02.md")
        self.assertEqual(code, 1, out + err)
        self.assertIn("expires lies in the past", err)
        good = ASK % {"ask_id": "A-2026w52-03", "expires": (today + datetime.timedelta(days=14)).isoformat()}
        self.put("asks/A-2026w52-03.md", good.replace("departments.marketing.mode = B",
                                                      "departments.marketing.mode = D"))
        code, out, err = self.run_tool("--ask", "asks/A-2026w52-03.md")
        self.assertEqual(code, 1, out + err)
        self.put("asks/A-2026w52-04.md", good.replace("A-2026w52-03", "A-2026w52-04")
                 .replace("target: mandate", "target: none").replace("kind: budget", "kind: human-only"))
        code, out, err = self.run_tool("--ask", "asks/A-2026w52-04.md")
        self.assertEqual(code, 1, out + err)
        self.assertIn("target is not the mandate", err)
        code, out, err = self.run_tool("--ask", "asks/A-2026w52-99.md")
        self.assertEqual(code, 1, out + err)
        self.assertEqual(self.get(), before)

    def test_it_refuses_a_session(self):
        before = self.get()
        for env in ({"ROLE": "doer"}, {"ROLE": "control"}, {"CLAUDE_CODE_REMOTE": "true"},
                    {"GITHUB_ACTIONS": "true"}):
            with self.subTest(env=env):
                code, out, err = self.run_tool("--set", "departments.marketing.mode=B", **env)
                self.assertEqual(code, 2, out + err)
                self.assertRegex(err, r"owner|role")
                self.assertEqual(self.get(), before)
        p = subprocess.run([sys.executable, FILL_PY, "--root", self.root, "--set", "departments.marketing.mode=B"],
                           env=dict(os.environ, ROLE="doer"), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(self.get(), before)

    def test_the_session_script_list_does_not_hold_it(self):
        from lib import bash_policy
        for cmd in ("scripts/fill_mandate.sh --dry-run", "bash scripts/fill_mandate.sh --envelopes",
                    "scripts/fill_mandate.sh --set departments.marketing.mode=B"):
            with self.subTest(cmd=cmd):
                ok, rule, _ = bash_policy.check(cmd, "acme/mkt-demo", ROOT, cwd=ROOT)
                self.assertEqual((ok, rule), (False, "bash-script"))


if __name__ == "__main__":
    unittest.main()
