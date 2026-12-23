"""docs/CONTRACTS.md section 29.1 to 29.3 says what the code of build package 3.3 does (COMPAT.md
item 245): the mandate's keys, modes and limits, the rules of `mandate-check`, the form of an ask.

Each table is compared with the constant it describes, so the contract and the code cannot drift.
"""

import importlib.util
import os
import re
import unittest

from tests.docs import docs_util as du

from lib import ask, mandate, paths  # noqa: E402  (docs_util puts scripts/ on sys.path)
from tests.repo_state import seed_read  # noqa: E402

CONTRACTS = "docs/CONTRACTS.md"
SECTION = "29. Mandate and delegated approval"


def flat(text):
    return re.sub(r"\s+", " ", text)


def part(body, title):
    """The text of one `### <title>` part of a section."""
    m = re.search(r"^### %s\n(.*?)(?=^### |\Z)" % re.escape(title), body, re.M | re.S)
    if not m:
        raise AssertionError("no part '%s'" % title)
    return m.group(1)


def first_cells(text):
    return [r[0] for r in du.table_rows(text) if r and r[0].startswith("`")]


def load_check():
    path = os.path.join(du.ROOT, "scripts", "checks", "mandate-check.py")
    spec = importlib.util.spec_from_file_location("mandate_check_for_docs", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class MandateContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = du.read(CONTRACTS)
        cls.secs, _ = du.sections(cls.text)
        cls.body = cls.secs[SECTION]
        cls.p1 = part(cls.body, "29.1 The mandate, `policy/mandate.yaml`")
        cls.p2 = part(cls.body, "29.2 The required check `mandate-check`")
        cls.p3 = part(cls.body, "29.3 Asks")

    def test_the_keys_of_the_file(self):
        # The first table of 29.1; the table "Who reads it" names some keys again.
        table = self.p1.split("**The modes.**", 1)[0]
        rows = [r for r in du.table_rows(table) if r and r[0].strip("`") in mandate.TOP_KEYS]
        self.assertEqual([r[0] for r in rows], ["`%s`" % k for k in mandate.TOP_KEYS])
        self.assertIn("It has exactly these seven keys", self.p1)
        self.assertEqual(len(mandate.TOP_KEYS), 7)
        by_key = dict((r[0].strip("`"), r[2]) for r in rows)
        for key, names in (("objective", mandate.OBJECTIVE_KEYS), ("limits", mandate.LIMIT_KEYS),
                           ("departments", mandate.DEPARTMENT_KEYS), ("delegation", mandate.DELEGATION_KEYS),
                           ("lanes", mandate.LANE_KEYS)):
            for name in names:
                with self.subTest(key=key, name=name):
                    self.assertIn("`%s`" % name, by_key[key])
        for cls in mandate.CLASSES:
            self.assertIn("`%s`" % cls, by_key["delegation"])
        self.assertEqual(re.findall(r"`([a-z-]+)`", by_key["delegation"].split(" and `level`")[0])[1:],
                         list(mandate.CLASSES))
        self.assertIn("`check_in_days` (1 to %d)" % mandate.CHECK_IN_DAYS_MAX, by_key["limits"])
        self.assertIn("`%s`. A number the code does not know is an error" % mandate.SCHEMA, by_key["schema"])
        self.assertEqual(by_key["ceiling"], "`L0`, `L1` or `L2`")
        self.assertEqual(mandate.LEVELS, ("L0", "L1", "L2"))

    def test_the_modes(self):
        rows = [r for r in du.table_rows(self.p1) if r and r[0].strip("`") in mandate.MODES]
        self.assertEqual([r[0].strip("`") for r in rows], list(mandate.MODES))
        self.assertTrue(rows[0][1].startswith("You approve everything."))
        self.assertIn("`mandate.MODE_MAX` is `%s` and `mandate.CEILING_MAX` is `%s`"
                      % (mandate.MODE_MAX, mandate.CEILING_MAX), self.p1)
        self.assertIn("A mandate above either is invalid.", self.p1)

    def test_the_templates_mandate(self):
        p = flat(self.p1)
        self.assertIn("Mode `A` for every department, `delegation: []`, `ceiling: L0`, `lanes: []`, no target, no "
                      "envelope and no headcount, and the two limits `overturn_rate_max_pct: %s` and "
                      "`check_in_days: %s`" % (mandate.DEFAULT_LIMITS["overturn_rate_max_pct"],
                                               mandate.DEFAULT_LIMITS["check_in_days"]), p)
        self.assertIn("`mandate.render(mandate.default_data(<the departments of the spec>))`, byte for byte", p)
        departments = mandate.department_ids(du.ROOT)
        # The template's file, from the seed: a product's own mandate holds its values.
        self.assertEqual(seed_read(mandate.PATH), mandate.render(mandate.default_data(departments)))
        data = mandate.parse(seed_read(mandate.PATH))
        self.assertEqual(set(r["mode"] for r in data["departments"]), {"A"})
        self.assertEqual((data["delegation"], data["lanes"], data["ceiling"]), ([], [], "L0"))
        self.assertEqual(data["limits"], mandate.DEFAULT_LIMITS)

    def test_fail_closed_is_stated(self):
        p = flat(self.p1)
        for needle in ("`mandate.load()` never raises.",
                       "gives the closed mandate: mode A for every department, nothing delegated, ceiling `L0`, no "
                       "lane and no number at all",
                       "A department the mandate does not name is at mode A.",
                       "Nothing acts on a value yet",
                       "takes two owner pull requests",
                       "A pull request that holds both fails `mandate-check`."):
            with self.subTest(needle=needle):
                self.assertIn(needle, p)

    def test_the_owner_tool(self):
        p = flat(self.p1)
        self.assertIn("`scripts/fill_mandate.sh [--dry-run] [--envelopes] [--set PATH=VALUE ...] "
                      "[--ask asks/<ask_id>.md] [--root DIR]`", p)
        source = du.read("scripts/fill_mandate.py")
        for flag in ("--dry-run", "--envelopes", "--set", "--ask", "--root"):
            self.assertIn('"%s"' % flag, source)
        self.assertTrue(os.access(du.path("scripts/fill_mandate.sh"), os.X_OK))
        sec10 = flat(self.secs["10. Bash allowlist"])
        self.assertIn("`fill_mandate.sh`", sec10)
        from lib import bash_policy
        self.assertNotIn("fill_mandate.sh", bash_policy.DOER_SCRIPTS)

    def test_the_rules_of_the_check(self):
        check = load_check()
        documented = [c.strip("`") for c in first_cells(self.p2)]
        in_code = re.findall(r"^- ([a-z-]+) {2,}", check.__doc__, re.M)
        self.assertEqual(documented, in_code)
        self.assertEqual(len(documented), 13)
        source = du.read("scripts/checks/mandate-check.py") + du.read("scripts/lib/mandate.py")
        for rule in documented:
            with self.subTest(rule=rule):
                self.assertRegex(source, r'\("%s"|"%s",' % (rule, rule))
        p = flat(self.p2)
        for rel in check.INPUTS:
            self.assertIn("`%s`" % rel, p)
        self.assertEqual(check.INPUTS, ("policy/mandate.yaml", "memory/00-intake.md", "policy/lanes.yaml",
                                        "design/spec.json"))
        self.assertIn("or %d, the last phase cap" % mandate.PHASE_CAP_MAX, p)
        self.assertIn("The last two rules apply only when the pull request changes the mandate itself.", p)
        self.assertIn("GitHub's `web-flow` passes as committer", p)
        self.assertIn("The rule fails closed", p)
        self.assertIn("the base holds none of `scripts/checks/mandate-check.py`, `policy/mandate.yaml` and "
                      "`scripts/lib/mandate.py`", p)
        self.assertIn("The pull request's own copy of the check never runs.", p)

    def test_the_check_is_named_where_the_checks_are_listed(self):
        sec11 = flat(self.secs["11. Status checks and labels"])
        self.assertIn("`mandate-check`", sec11)
        sec16 = self.secs["16. Control plane (Phase 1, week 2)"]
        rows = dict((r[0], r) for r in du.table_rows(sec16) if r and r[0] in ("`GITHUB_TOKEN`", "`MKT_OWNER_LOGIN`"))
        self.assertIn("`pull-requests: read` in `mandate-check`", rows["`GITHUB_TOKEN`"][2])
        self.assertIn("`mandate-check`: whose commits may change the mandate", rows["`MKT_OWNER_LOGIN`"][2])
        workflow = du.read(".github/workflows/mandate-check.yml")
        self.assertIn("MKT_OWNER_LOGIN: ${{ vars.MKT_OWNER_LOGIN }}", workflow)
        self.assertIn("GH_TOKEN: ${{ github.token }}", workflow)
        self.assertNotIn("secrets.", workflow)

    def test_the_form_of_an_ask(self):
        rows = [r for r in du.table_rows(self.p3) if r and r[0].strip("`") in ask.KEYS]
        self.assertEqual([r[0].strip("`") for r in rows], list(ask.KEYS))
        p = flat(self.p3)
        self.assertIn("Sections, in this order, none empty and no other: %s."
                      % ", ".join("`%s`" % s for s in ask.SECTIONS), p)
        self.assertIn("at most %s characters" % "{:,}".format(ask.MAX_CHARS), p)
        self.assertIn("one setting a line, at most %d" % ask.MAX_SETTINGS, p)
        self.assertIn("to %d days after it" % ask.MAX_DAYS, p)
        by_key = dict((r[0].strip("`"), r[1]) for r in rows)
        self.assertEqual(re.findall(r"`([a-z-]+)`", by_key["kind"]), list(ask.KINDS))
        for target in ask.TARGETS:
            self.assertIn("`%s`" % target, by_key["target"])
        for key in ask.LANE_KEYS:
            self.assertIn(".%s = " % key, p.replace("`lanes.<lane id>", ""))
        self.assertIn("`asks/<ask_id>.md`", p)
        self.assertIn("`A-<YYYY>w<WW>-<NN>`, as `A-2026w52-01`", p)
        self.assertTrue(ask.ASK_ID_RE.match("A-2026w52-01"))
        self.assertIn("**An ask approves nothing.**", p)
        self.assertIn("**`scripts/card.sh ask-check <path>...`**", p)
        self.assertEqual([c.strip("`") for c in first_cells(self.p3) if c.startswith("`ask-")],
                         ["ask-rewrite", "ask-invalid"])
        check = du.read("scripts/checks/protected-paths.py")
        for rule in ("ask-rewrite", "ask-invalid"):
            self.assertIn('"%s":' % rule, check)

    def test_the_path_class(self):
        sec3 = self.secs["3. Paths"]
        rows = [r for r in du.table_rows(sec3) if r and r[0].startswith("`asks/<ask_id>.md`")]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "the head of a department")
        self.assertIn("classes `always`, `plan`, `intake`, `memory`, `report`, `ask` in `scripts/lib/paths.py`",
                      flat(sec3))
        self.assertIn("ask", paths.DOER_CLASSES)
        self.assertEqual(paths.classify("asks/A-2026w52-01.md"), "ask")
        self.assertEqual(paths.classify(mandate.PATH), "owner")
        self.assertFalse(paths.is_doer_writable(mandate.PATH))

    def test_the_sync_rows(self):
        sec25 = self.secs["25. Template sync and product isolation (Phase 5)"]
        rows = dict((r[0], r) for r in du.table_rows(sec25) if r and r[0].startswith(("`excluded`", "`merged`")))
        self.assertIn("`asks/`", rows["`excluded` (product-owned)"][1])
        self.assertIn("`policy/mandate.yaml`", rows["`merged`"][1])
        self.assertIn("`policy/mandate.yaml` (`template_sync.merge_mandate`, section 29.1): the product's mandate "
                      "with every value kept", rows["`merged`"][2])
        self.assertIn("the sync never raises a mode, delegates a class or opens a lane", rows["`merged`"][2])


class MandateOwnerDocsTest(unittest.TestCase):
    def test_the_compat_item_names_tests_that_exist(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("245. ")]
        self.assertEqual(len(items), 1)
        item = items[0]
        for needle in ("owner branch `owner/aw-3-3-mandate`", "build package 3.3", "rows D86 and D87",
                       "`runbooks/mandate.md`", "Nineteen readings."):
            with self.subTest(needle=needle):
                self.assertIn(needle, item)
        self.assertEqual(re.findall(r" \(([a-s])\) \*\*", item), list("abcdefghijklmnopqrs"))
        tests = sorted(set(re.findall(r"`(tests/[a-z0-9_/]+\.py)`", item)))
        self.assertGreaterEqual(len(tests), 8)
        for rel in tests:
            with self.subTest(test=rel):
                self.assertTrue(os.path.isfile(du.path(rel)), rel)
        self.assertIn("tests/docs/test_docs_mandate.py", tests)

    def test_the_runbook(self):
        text = du.read("runbooks/mandate.md")
        self.assertTrue(text.startswith("# The mandate"))
        for needle in ("row D86", "row D87", "scripts/fill_mandate.sh --dry-run --envelopes",
                       "scripts/fill_mandate.sh --dry-run --ask asks/<ask_id>.md", "add `mandate-check`, source "
                       "GitHub Actions", "scripts/owner_merge.sh <number>", "Only you raise a mode."):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        for line in re.findall(r"`(scripts/fill_mandate\.sh[^`]*)`", text):
            for setting in re.findall(r"--set (\S+)", line):
                with self.subTest(setting=setting):
                    if "<" not in setting:
                        mandate.parse_setting(setting)
        check = load_check()
        documented = set(re.findall(r"`([a-z]+(?:-[a-z]+)*)`", text.split("## When the check is red", 1)[1]))
        rules = set(re.findall(r"^- ([a-z-]+) {2,}", check.__doc__, re.M))
        self.assertEqual(rules - documented, {"missing-file", "input"})
        index = du.read("runbooks/README.md")
        self.assertIn("| [mandate.md](mandate.md) | R3 |", index)

    def test_the_folder_tables(self):
        readme = du.read("README.md")
        self.assertIn("| `asks/` |", readme)
        self.assertIn("`mandate.yaml`, the mandate", readme)
        self.assertIn("| `mandate.yaml` | The mandate (release R3; `docs/CONTRACTS.md` section 29)",
                      du.read("policy/README.md"))


if __name__ == "__main__":
    unittest.main()
