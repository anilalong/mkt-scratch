"""Static checks of the configuration files: CLAUDE.md, memory/, guardrails.yaml,
control-state-layout/, ledgers, policy and runbooks."""

import glob
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import heartbeat as hb  # noqa: E402
from lib import cards, miniyaml, pii, spec  # noqa: E402
from tests.repo_state import IN_PRODUCT, seed_read  # noqa: E402

LAYOUT = os.path.join(ROOT, "control-state-layout")
INTAKE_KEYS = [
    "product_type", "platforms", "core_value_event", "alternative_today", "price_and_trial",
    "target_markets", "monthly_paid_budget_cap", "monthly_agent_budget_cap",
    "founder_hours_per_week", "existing_accounts_and_tools", "launch_status", "legal_constraints",
    "payments_tool", "payments_pull",
]
OPTIONAL_INTAKE_KEYS = ("payments_tool", "payments_pull")
TEXT_SIGNALS = [
    "Unapproved claim live", "Fabricated claim or source",
    "Instruction found in third-party input", "PII in shared memory or a third-party prompt",
]
CONTROL_LANES = "block=L3, pause=L3, freeze=L3, lower=L3, demote=L3"
SEED_STATUS = r"(?m)^Status: (?:empty until|the tracking plan is empty until) "
DRILLS = ["Kill row", "Protected push", "Settings edit", "Planted PII", "Green merge", "Missing run"]
# A product's threshold, from scripts/fill_guardrails.sh (CONTRACTS section 12).
THRESHOLD = r"^(?:|\d+(?:\.\d+)?|needs: .+)$"
EXPECTED_KEYS = ("name", "branch_prefix", "days", "expected_by_local", "expected_by_utc")


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def section_path(row):
    """Local path of a memory section: main ones under memory/, control ones in the layout."""
    _, _, _, path, branch = row
    if branch == "main":
        return os.path.join(ROOT, path)
    return os.path.join(LAYOUT, path)


class ClaudeMdTest(unittest.TestCase):
    def setUp(self):
        self.text = read("CLAUDE.md")

    def test_under_200_lines(self):
        self.assertLess(len(self.text.splitlines()), 200)

    def test_only_import_is_memory_index(self):
        imports = re.findall(r"(?<![\w`])@[A-Za-z0-9_./~-]+", self.text)
        self.assertEqual(imports, ["@memory/INDEX.md"])
        self.assertIn("\n@memory/INDEX.md\n", self.text)

    def test_index_has_no_imports(self):
        # CLAUDE.md imports INDEX.md, so an @path there would pull in more context.
        self.assertEqual(re.findall(r"(?<![\w`])@[A-Za-z0-9_./~-]+", read("memory/INDEX.md")), [])

    def test_names_every_department_rule(self):
        for p in spec.load_spec(ROOT)["principles"]:
            with self.subTest(rule=p["name"]):
                self.assertIn(p["name"].lower() + ":", self.text.lower())
        rules = re.findall(r"^\d+\. [^\n]+: ", self.text.split("## Department rules")[1].split("##")[0], re.M)
        self.assertEqual(len(rules), 19)

    def test_loop_table_has_13_steps(self):
        loop = spec.load_spec(ROOT)["orchestration"]["loop"]
        self.assertEqual(len(loop), 13)
        table = self.text.split("## The weekly loop")[1].split("\n## ")[0]
        for step in loop:
            with self.subTest(step=step["name"]):
                self.assertRegex(table, r"\| %d \| %s \|" % (step["n"], re.escape(step["name"])))

    def test_hard_rules_and_links(self):
        for needle in ("scripts/open_pr.sh", "gh pr", "scripts/fetch_untrusted.sh", "Approved Claims Sheet",
                       "Pseudonymized ids only", "docs/CONTRACTS.md", "docs/roadmap.md", "ROLE",
                       "scripts/card.sh validate", "No write-live tools"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.text)


class MemoryTest(unittest.TestCase):
    def test_every_section_file_exists(self):
        self.assertEqual([row[0] for row in spec.MEMORY_SECTIONS], list(range(20)))
        for row in spec.MEMORY_SECTIONS:
            with self.subTest(path=row[3]):
                self.assertTrue(os.path.isfile(section_path(row)), section_path(row))

    def test_control_sections_not_on_main(self):
        for row in spec.MEMORY_SECTIONS:
            if row[4] == "control-state":
                self.assertFalse(os.path.exists(os.path.join(ROOT, row[3])), row[3])

    def test_owners_matches_sections(self):
        pairs = []
        for line in read("memory/OWNERS").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            self.assertEqual(len(parts), 2, line)
            pairs.append(tuple(parts))
        self.assertEqual(pairs, [(row[3], row[2]) for row in spec.MEMORY_SECTIONS])

    def test_owners_are_agents(self):
        ids = set(spec.agent_ids(ROOT))
        for row in spec.MEMORY_SECTIONS:
            if row[0] != 0:
                self.assertIn(row[2], ids)

    def test_index_lists_all_sections(self):
        text = read("memory/INDEX.md")
        for num, name, owner, path, branch in spec.MEMORY_SECTIONS:
            with self.subTest(path=path):
                self.assertRegex(text, r"\| %d \| %s \| %s \| `%s` \| %s \|" % (
                    num, re.escape(name), owner, re.escape(path), branch))
        for needle in ("200", "provenance", "memory/proposals/", ".mkt/control-memory/", "`memory`"):
            self.assertIn(needle, text)

    def test_section_files_have_owner_and_status(self):
        for row in spec.MEMORY_SECTIONS:
            if row[0] == 0:
                continue
            with self.subTest(path=row[3]):
                with open(section_path(row), encoding="utf-8") as f:
                    text = f.read()
                self.assertTrue(text.startswith("# %02d " % row[0]), "title")
                self.assertIn("Owner: %s." % row[2], text)
                # The template ships every section empty; the owner's memory PRs rewrite the status.
                self.assertRegex(seed_read(row[3]) if row[4] == "main" else text, SEED_STATUS)
                self.assertRegex(text, r"(?m)^Status: \S" if IN_PRODUCT else SEED_STATUS)
                self.assertGreaterEqual(len(re.findall(r"(?m)^## ", text)), 1)

    def test_section_17_registry(self):
        text = read("memory/17-tracking-plan-registry.md")
        self.assertIn("| agent | tool | scope | secret store | granted by PR | date |", text)
        # The template ships the grants pending; a product's Day 0 registry PR (runbooks/day0.md
        # step 4 action 7) writes its PR number and the date into the same rows.
        row = r"\| %s \| [^|]+ \| R \| [^|]+ \| %s \|"
        pending = r"pending Day 0 \| pending Day 0"
        granted = r"(?:%s|#\d+ \| \d{4}-\d{2}-\d{2})" % pending if IN_PRODUCT else pending
        for agent in ("head_analytics", "tracking_ops_specialist"):
            self.assertRegex(seed_read("memory/17-tracking-plan-registry.md"), row % (agent, pending))
            self.assertRegex(text, row % (agent, granted))

    def test_section_07_north_stars(self):
        # The template ships the design-default north star of every product type; head_analytics's
        # memory PRs may keep only the product's own, so a product's file keeps the headings.
        seed = seed_read("memory/07-metrics-dictionary.md")
        text = read("memory/07-metrics-dictionary.md")
        for m in spec.load_spec(ROOT)["performance"]["businessMetrics"]:
            row = "| %s | %s |" % (m["productType"], m["northStar"])
            self.assertIn(row, seed)
            if not IN_PRODUCT:
                self.assertIn(row, text)
        for heading in ("North star", "Activation event", "Retention windows", "CAC", "Payback proxy"):
            self.assertIn("## " + heading, seed)
            self.assertIn("## " + heading, text)

    def test_no_pii_in_memory_and_control_memory(self):
        files = [section_path(r) for r in spec.MEMORY_SECTIONS]
        files += [os.path.join(ROOT, "memory", n) for n in ("INDEX.md", "OWNERS", "proposals/README.md")]
        for path in files:
            with open(path, encoding="utf-8") as f:
                self.assertEqual(pii.scan(f.read()), [], path)


class IntakeTest(unittest.TestCase):
    def test_parses_with_12_empty_keys(self):
        text = read("memory/00-intake.md")
        fm_text, body = cards.split_front_matter(text)
        fm = miniyaml.loads(fm_text)
        # The form holds the 12 required keys. The two optional ones (CONTRACTS.md section 14) are lines
        # the intake skill adds on Day 0, so only a product's file may hold them.
        self.assertEqual([k for k in fm if k not in OPTIONAL_INTAKE_KEYS],
                         [k for k in INTAKE_KEYS if k not in OPTIONAL_INTAKE_KEYS])
        self.assertEqual(list(fm.keys()), [k for k in INTAKE_KEYS if k in fm])
        if not IN_PRODUCT:
            self.assertEqual(len(fm), 12)
        if not IN_PRODUCT:   # a product's intake PR fills the values; the keys stay
            self.assertEqual(set(fm.values()), {""})
        self.assertTrue(body.strip())

    def test_comment_with_question_and_example_above_each_key(self):
        fm_text, _ = cards.split_front_matter(read("memory/00-intake.md"))
        lines = fm_text.splitlines()
        examples = {f["field"]: f["example"] for f in spec.load_spec(ROOT)["orchestration"]["intake"]}
        for key in INTAKE_KEYS:
            if key in OPTIONAL_INTAKE_KEYS:
                continue    # no line in the form: the skill's table holds the question and the example
            with self.subTest(key=key):
                i = [n for n, line in enumerate(lines) if line.startswith(key + ": ")][0]
                above = lines[i - 1]
                self.assertTrue(above.startswith("# "), above)
                self.assertIn("?", above)
                self.assertIn("Example: ", above)
                self.assertIn(examples[key], above)

    def test_product_types_named(self):
        fm_text, _ = cards.split_front_matter(read("memory/00-intake.md"))
        for pt in spec.product_types(ROOT):
            self.assertIn(pt, fm_text.splitlines()[0])


class EnableListTest(unittest.TestCase):
    def test_parses_with_required_keys(self):
        d = miniyaml.load(os.path.join(ROOT, "memory", "enable-list.yaml"))
        if IN_PRODUCT:   # scripts/day0.sh filled it, plan PRs change it: check the values it holds
            self.assertEqual(list(d), ["product_type", "day0", "phase", "canvas_gate", "awake", "paused"])
            fm, _ = cards.split_front_matter(read("memory/00-intake.md"))
            self.assertEqual(d["product_type"], miniyaml.loads(fm)["product_type"])
            rollout = spec.rollout(d["product_type"], ROOT)
            self.assertIsNotNone(rollout, d["product_type"])
            self.assertIn(d["phase"], [ph["name"] for ph in rollout["phases"]])
            self.assertRegex(str(d["day0"]), r"^\d{4}-\d{2}-\d{2}$")
            self.assertIn(d["canvas_gate"], ("yes", "no"))
            self.assertIsInstance(d["paused"], list)
            awake_files = sorted(n[:-3] for n in os.listdir(os.path.join(ROOT, ".claude", "agents"))
                                 if n.endswith(".md"))
            self.assertTrue(d["awake"])
            self.assertEqual(sorted(d["awake"]), awake_files)
            self.assertLessEqual(set(d["awake"]) | set(d["paused"]), set(spec.agent_ids(ROOT)))
        else:
            self.assertEqual(d, {"product_type": "", "day0": "", "phase": "", "canvas_gate": "no",
                                 "awake": [], "paused": []})
        self.assertIn("#", read("memory/enable-list.yaml"))


class GuardrailsTest(unittest.TestCase):
    def setUp(self):
        self.d = miniyaml.load(os.path.join(ROOT, "guardrails.yaml"))
        # The template's blank copy; a product's owner fills thresholds, times and active rows by PR.
        self.seed = miniyaml.loads(seed_read("guardrails.yaml"))
        self.design = spec.load_spec(ROOT)["performance"]["guardrails"]

    def test_router_keys_empty(self):
        empty = {"t2_spend_per_day": "", "t3_spend_per_day": "", "t2_reach": ""}
        self.assertEqual(self.seed["router"], empty)
        if IN_PRODUCT:   # empty or a whole number, set by owner PR
            self.assertEqual(sorted(self.d["router"]), sorted(empty))
            for key, value in self.d["router"].items():
                self.assertRegex(value, r"^\d*$", key)
        else:
            self.assertEqual(self.d["router"], empty)

    def test_29_rows_in_design_order(self):
        rows = self.d["rows"]
        self.assertEqual(len(rows), 29)
        self.assertEqual([r["id"] for r in rows], ["g%02d" % i for i in range(1, 30)])
        keys = ["id", "signal", "trigger", "action", "owner", "executor", "kind", "active", "threshold", "sla"]
        for r, g in zip(rows, self.design):
            with self.subTest(id=r["id"]):
                self.assertEqual(list(r.keys()), keys)
                for k in ("signal", "trigger", "action", "owner", "executor"):
                    self.assertEqual(r[k], g[k])
                if IN_PRODUCT:
                    self.assertRegex(r["threshold"], THRESHOLD)
                else:
                    self.assertEqual(r["threshold"], "")
                self.assertIn(r["kind"], ("text", "numeric"))
        self.assertEqual([r["threshold"] for r in self.seed["rows"]], [""] * 29)

    def test_four_active_text_rows(self):
        # A product sets active: yes on numeric rows before the first paid dollar (runbooks/phase4.md).
        for d in (self.seed,) if IN_PRODUCT else (self.seed, self.d):
            active = [r for r in d["rows"] if r["active"] == "yes"]
            self.assertEqual([r["signal"] for r in active], TEXT_SIGNALS)
            self.assertEqual([r["id"] for r in active], ["g17", "g23", "g25", "g26"])
        for r in self.d["rows"]:
            if r["signal"] in TEXT_SIGNALS:
                self.assertEqual((r["kind"], r["active"]), ("text", "yes"))
            else:
                self.assertEqual(r["kind"], "numeric")
                self.assertIn(r["active"], ("no", "yes") if IN_PRODUCT else ("no",))

    def test_sla_values(self):
        sla = {r["id"]: r["sla"] for r in self.d["rows"]}
        self.assertEqual(sla["g03"], "15 minutes")
        self.assertEqual(sla["g17"], "2 hours")
        self.assertEqual(sla["g29"], "5 minutes")
        for v in sla.values():
            self.assertRegex(v, r"^(|\d+ (minutes|hour|hours))$")

    def test_expected_heartbeat(self):
        seed = [
            {"name": "sense", "branch_prefix": "claude/sense/", "days": "mon", "expected_by_local": ""},
            {"name": "make", "branch_prefix": "claude/make/", "days": "mon-fri", "expected_by_local": ""},
            {"name": "retro", "branch_prefix": "claude/retro/", "days": "fri", "expected_by_local": ""},
            # The weekly business review: filled, and off until its variable is true (CONTRACTS section 27.2).
            {"name": "review", "branch_prefix": "claude/review/", "days": "mon", "expected_by_local": "10:00",
             "switch": "MKT_REVIEW_ENABLED"},
            # The weekly plan as a routine: filled, and off until its variable is true (CONTRACTS section 29.5).
            {"name": "plan", "branch_prefix": "claude/plan/", "days": "mon", "expected_by_local": "09:00",
             "switch": "MKT_PLAN_ENABLED"},
        ]
        self.assertEqual(self.seed["expected"], seed)
        if not IN_PRODUCT:
            self.assertEqual(self.d["expected"], seed)
            return
        # The owner fills the times (runbooks/phase1.md) and may change the days (runbooks/phase2.md);
        # entries only the product has stay after the template's (CONTRACTS section 25). Each row must
        # load in the heartbeat, or be reported only for an empty time.
        live = self.d["expected"]
        names = [r.get("name") for r in live]
        self.assertEqual(len(names), len(set(names)), "expected names must be unique: template_sync keys rows by name")
        self.assertEqual([(r["name"], r["branch_prefix"]) for r in live[:len(seed)]],
                         [(r["name"], r["branch_prefix"]) for r in seed])
        for n, r in enumerate(live, 1):
            with self.subTest(expected=r.get("name") or n):
                self.assertLessEqual(set(r), set(EXPECTED_KEYS))
                try:
                    hb.parse_days(r.get("days"))
                    times = [k for k in EXPECTED_KEYS[3:] if (r.get(k) or "").strip()]
                    self.assertLessEqual(len(times), 1, "give expected_by_local or expected_by_utc, not both")
                    for k in times:
                        hb.parse_hhmm(r[k], k)
                except hb.ConfigError as e:
                    self.fail(str(e))
        out, errors = hb.load_expected(root=ROOT)
        self.assertEqual(len(out) + len(errors), len(live))
        self.assertTrue(all(e.endswith(": expected_by_local is empty; fill it in guardrails.yaml")
                            for e in errors), errors)


class ControlStateLayoutTest(unittest.TestCase):
    def test_tree(self):
        found = []
        for dirpath, dirnames, filenames in os.walk(LAYOUT):
            for n in filenames:
                if n == ".DS_Store":
                    continue
                found.append(os.path.relpath(os.path.join(dirpath, n), LAYOUT).replace(os.sep, "/"))
        self.assertEqual(sorted(found), sorted([
            "README.md", "control/kill.yaml", "control/trust.yaml", "control/state.json",
            "control/memory/05-approved-claims.md", "control/memory/11-compliance-rules.md",
            "control/memory/12-budget-guardrail-state.md", "control/memory/13-integrity-status.md",
            "control/memory/14-scorecards-trust-golden.md",
            "control/ledger/actions.md", "control/ledger/controls.md",
            # The folder of the control notes of the business reviews (CONTRACTS.md section 27.3).
            "control/reports/README.md",
        ]))

    def test_kill_empty(self):
        d = miniyaml.load(os.path.join(LAYOUT, "control", "kill.yaml"))
        self.assertEqual(d, {"rows": []})

    def test_trust_levels(self):
        d = miniyaml.load(os.path.join(LAYOUT, "control", "trust.yaml"))
        agents = d["agents"]
        self.assertEqual([a["id"] for a in agents], spec.agent_ids(ROOT))
        controls = set(spec.control_ids(ROOT))
        for a in agents:
            with self.subTest(agent=a["id"]):
                self.assertEqual(list(a.keys()), ["id", "level", "first_wake", "lanes", "paused"])
                self.assertEqual(a["first_wake"], "")
                self.assertEqual(a["paused"], "no")
                if a["id"] in controls:
                    self.assertEqual((a["level"], a["lanes"]), ("L3", CONTROL_LANES))
                elif a["id"] == "chief_of_staff":
                    self.assertEqual((a["level"], a["lanes"]), ("L0", "stop_all=L3"))
                else:
                    self.assertEqual((a["level"], a["lanes"]), ("L0", ""))

    def test_state_json(self):
        with open(os.path.join(LAYOUT, "control", "state.json"), encoding="utf-8") as f:
            d = json.load(f)
        self.assertEqual(d, {"freezes": [], "takedowns": [], "pause_72h": False,
                             "last_owner_action": "", "runs": {}})

    def test_ledgers_are_table_headers_only(self):
        for name in ("actions.md", "controls.md"):
            with open(os.path.join(LAYOUT, "control", "ledger", name), encoding="utf-8") as f:
                rows = [ln for ln in f.read().splitlines() if ln.startswith("|")]
            self.assertEqual(len(rows), 2, name)
            self.assertTrue(rows[1].startswith("| ---"))


class OwnerFilesTest(unittest.TestCase):
    def test_codeowners_and_gitignore(self):
        self.assertEqual(read("CODEOWNERS").strip(), "* @anilalong")
        lines = read(".gitignore").split()
        for entry in (".mkt/", "__pycache__/", "*.pyc", ".DS_Store"):
            self.assertIn(entry, lines)

    def test_usage_ledger_tables(self):
        text = read("ledger/usage.md")
        self.assertIn("| date | routine | model | meter before | meter after | notes |", text)
        self.assertIn("## Friday workspace spend", text)

    def test_drills_ledger_lists_six(self):
        text = read("ledger/drills.md")
        self.assertIn("| date | drill | pass/fail | evidence link |", text)
        not_run = r"^\| \| ([^|]+?) \| not run \|"
        self.assertEqual(re.findall(not_run, seed_read("ledger/drills.md").split("## Runs")[1], re.M), DRILLS)
        runs = text.split("## Runs")[1]
        if not IN_PRODUCT:
            self.assertEqual(re.findall(not_run, runs, re.M), DRILLS)
            return
        # The owner replaces a drill's "not run" row with its first run and adds a row per later run.
        rows = re.findall(r"^\| *([^|]*?) *\| *([^|]*?) *\| *([^|]*?) *\|", runs, re.M)
        for date, drill, result in rows:
            if drill in DRILLS:
                with self.subTest(drill=drill, date=date):
                    if result == "not run":
                        self.assertEqual(date, "")
                    else:
                        self.assertRegex(date, r"^\d{4}-\d{2}-\d{2}$")
                        self.assertIn(result, ("pass", "fail"))
        self.assertEqual(sorted(set(r[1] for r in rows) & set(DRILLS)), sorted(DRILLS))

    def test_always_human_has_15_items(self):
        text = read("policy/always-human.md")
        items = spec.load_spec(ROOT)["hitl"]["alwaysHuman"]
        self.assertEqual(len(items), 15)
        rows = re.findall(r"^\| (\d+) \| ", text, re.M)
        self.assertEqual(rows, [str(i) for i in range(1, 16)])
        self.assertIn("scopes.yaml", read("policy/README.md"))

    def test_runbooks_exist_and_are_indexed(self):
        index = read("runbooks/README.md")
        names = ["day0", "phase1", "kill", "no-pr-today", "routine-outage", "secret-rotation", "memory-revert",
                 "promotion-demotion-retirement", "takedown-undo", "template-sync", "new-product"]
        for n in names:
            with self.subTest(runbook=n):
                self.assertIn("](%s.md)" % n, index)
                if n != "day0":  # day0.md belongs to another area
                    text = read("runbooks/%s.md" % n)
                    self.assertTrue(text.startswith("# "))
                    self.assertIn("Pass", text)
                    self.assertLessEqual(len(text.splitlines()), 80)

    def test_every_runbook_file_is_indexed(self):
        index = read("runbooks/README.md")
        for path in sorted(glob.glob(os.path.join(ROOT, "runbooks", "*.md"))):
            name = os.path.basename(path)
            if name == "README.md":
                continue
            with self.subTest(runbook=name):
                self.assertIn("](%s)" % name, index)
                self.assertTrue(read("runbooks/" + name).startswith("# "))

    def test_kill_runbook_targets(self):
        text = read("runbooks/kill.md")
        for needle in ("60 seconds", "5 minutes", "control/kill.yaml", "control-state", "kill", "Run workflow"):
            self.assertIn(needle, text)

    def test_kill_evidence_comes_from_the_transcript(self):
        """Regression (review F10): under an `all` row the audit lines cannot be pushed."""
        text = read("runbooks/kill.md")
        passing = text.split("## Pass", 1)[1].split("## Undo", 1)[0]
        self.assertIn("transcript", passing)
        self.assertIn("kill-switch", passing)
        self.assertNotIn("records it when the branch is pushed", passing)
        self.assertIn("chief_of_staff", text.split("## The four steps", 1)[0])
        self.assertIn("transcript", read("ledger/drills.md").split("| Kill row |", 1)[1].split("\n", 1)[0])

    def test_readme_links_day0(self):
        text = read("README.md")
        self.assertIn("(runbooks/day0.md)", text)
        self.assertIn("Left out on purpose", text)


if __name__ == "__main__":
    unittest.main()
