"""The words around the build preflight: the contract (docs/CONTRACTS.md section 1.1), the paragraph in
CLAUDE.md, the first step of the make and plan skills, and COMPAT.md item 238 (build package 0.6).
"""

import os
import re
import subprocess
import sys
import unittest

from tests.docs import docs_util as du

ROOT = du.ROOT
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import build_preflight as bp  # noqa: E402

ALERT = re.compile(r"^BUILD ALERT (E\d): (.+)\. Fix: (.+)\.$")
SKILL_ALERT = ("BUILD ALERT E3: a product routine or skill was started on the owner's machine. "
               "Fix: start it in the product's cloud environment.")
_CLEAR = ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS", "MKT_HOOK_TEST", "MKT_TZ", "NOW_DATE")


def section_1_1():
    text = du.read("docs/CONTRACTS.md")
    start = text.index("### 1.1 Build sessions and the build preflight\n")
    return text[start:text.index("\n## 2. Agents\n")]


class ContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = section_1_1()

    def test_the_eight_rules(self):
        rows = [r for r in du.table_rows(self.body) if r and re.match(r"^E\d", r[0])]
        self.assertEqual([r[0] for r in rows], ["E1, E2", "E3", "E4", "E5", "E6", "E7", "E8"])
        by_rule = dict((r[0], r) for r in rows)
        for rule in ("E3", "E4", "E5"):
            with self.subTest(rule=rule):
                self.assertIn("`scripts/build_preflight.sh`", by_rule[rule][2])
        self.assertIn("step 1 of `/make` and `/plan`", by_rule["E3"][2])
        for name in bp.ENV_NAMES:
            with self.subTest(name=name):
                self.assertIn("`%s`" % name, by_rule["E3"][1])
        self.assertIn("`owner/aw-<number>-<topic>`", by_rule["E5"][1])
        self.assertIn("No code on the owner's machine can check it", by_rule["E6"][2])

    def test_the_alert_form(self):
        blocks = du.fenced_blocks(self.body)
        self.assertEqual(blocks, ["BUILD ALERT <rule>: <what is wrong>. Fix: <one step>."])
        self.assertIsNotNone(ALERT.match("BUILD ALERT E3: x. Fix: y."))
        self.assertIn("the session changes nothing after it", self.body)

    def test_the_package_table_is_the_tool_s(self):
        rows = dict((r[0], r[1]) for r in du.table_rows(self.body) if len(r) == 2 and r[0] != "Package")
        self.assertEqual(len(rows), 5)
        by_home = {"base": bp.BASE_PACKAGES, "product": bp.PRODUCT_PACKAGES, "scratch": bp.SCRATCH_PACKAGES,
                   "both": bp.BOTH_PACKAGES}
        seen = {}
        for packages, repository in rows.items():
            numbers = tuple(re.findall(r"\d\.\d+", packages))
            for home, expected in by_home.items():
                if numbers == expected:
                    seen[home] = repository
        self.assertEqual(sorted(seen), sorted(by_home))
        self.assertEqual(seen["base"], "`%s`" % bp.BASE)
        self.assertEqual(seen["both"], "`%s` or `%s`" % (bp.TEMPLATE, bp.BASE))
        for home in ("product", "scratch"):
            self.assertIn("any repository but `%s` and `%s`" % (bp.TEMPLATE, bp.BASE), seen[home])
        self.assertEqual(rows["Every other package"], "`%s`" % bp.TEMPLATE)

    def test_what_the_tool_does(self):
        flat = re.sub(r"\s+", " ", self.body)
        for needle in ("prints one alert line for each rule that fails, E3 first, and exits 2",
                       "one line that starts with `build preflight:` and exits 0",
                       "prints its usage and exits 2 with no alert line",
                       "It writes nothing",
                       "it is not on the session script list of section 10",
                       "with any value",
                       "at most %d levels down" % bp.NESTED_DEPTH,
                       "`git ls-remote origin refs/heads/main`",
                       "a line that starts with `note:`",
                       "Step 1 of `/make` and of `/plan` stops on `role=owner-local`",
                       "`claude --setting-sources user,local`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, flat)

    def test_every_script_it_names_exists(self):
        for rel in sorted(set(re.findall(r"`(scripts/[A-Za-z0-9_]+\.(?:sh|py))", self.body))):
            with self.subTest(script=rel):
                self.assertTrue(os.path.isfile(du.path(rel)))


class ClaudeMdTest(unittest.TestCase):
    def test_the_paragraph(self):
        text = du.read("CLAUDE.md")
        roles, _ = du.sections(text)
        body = re.sub(r"\s+", " ", roles["Roles"])
        for needle in ("Build sessions.", "on the owner's machine only", "`owner/aw-<number>-<topic>`",
                       "`docs/CONTRACTS.md` section 1.1",
                       "Before its first edit it runs `scripts/build_preflight.sh <package number>`",
                       "names its model, its effort and the package number in its first message",
                       "`BUILD ALERT <rule>: ...` means stop: the session changes nothing after it",
                       "`/make` and `/plan` never run on the owner's machine"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)


class SkillsTest(unittest.TestCase):
    def step_1(self, skill):
        text = du.read(".claude/skills/%s/SKILL.md" % skill)
        lines = [l for l in text.split("\n") if l.startswith("1. Run `scripts/card.sh today`.")]
        self.assertEqual(len(lines), 1)
        return lines[0]

    def test_step_1_of_make_and_plan_stops_on_the_owner_s_machine(self):
        for skill in ("make", "plan"):
            with self.subTest(skill=skill):
                step = self.step_1(skill)
                self.assertIn("If it prints `role=owner-local`", step)
                self.assertIn("stop here. Say `%s` and do nothing else:" % SKILL_ALERT, step)
                self.assertIn("no branch, no card and no pull request.", step)
                m = ALERT.match(SKILL_ALERT)
                self.assertEqual(m.group(1), "E3")
        self.assertIn("no lock, no branch, no card and no pull request.", self.step_1("make"))
        self.assertIn("A session on the owner's machine is not a run: Start step 1 stops it before the lock.",
                      du.read(".claude/skills/make/SKILL.md"))

    def test_today_prints_the_role(self):
        def today(**extra):
            env = dict(os.environ)
            for name in _CLEAR:
                env.pop(name, None)
            env.update(extra)
            p = subprocess.run(("bash", os.path.join(SCRIPTS, "card.sh"), "today"), cwd=ROOT, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout
        self.assertIn(" role=owner-local ", today())
        self.assertIn(" role=doer ", today(ROLE="doer"))
        self.assertIn(" role=doer ", today(CLAUDE_CODE_REMOTE="true"))
        self.assertIn(" role=doer ", today(GITHUB_ACTIONS="true"))
        self.assertIn(" role=control ", today(ROLE="control"))


class CompatItemTest(unittest.TestCase):
    def test_compat_item(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("238. ")]
        self.assertEqual(len(items), 1)
        for needle in ("owner branch `owner/aw-0-6-preflight`", "build package 0.6", "CONTRACTS.md section 1.1",
                       "`scripts/build_preflight.sh <package>`", "the template half", "`role=owner-local`",
                       "skill text, not enforcement", "`--setting-sources user,local`", "`tests/build_preflight/`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, items[0])


if __name__ == "__main__":
    unittest.main()
