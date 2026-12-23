"""docs/CONTRACTS.md section 27.4 says what the code does (build package 2.6, COMPAT.md item 247): the
talk routines, the mode, the form of a directive, the rules of `protected-paths`, the plan's answers.
"""

import importlib.util
import os
import re
import unittest

from tests.docs import docs_util as du

from lib import directive, ghapi_policy, pack, paths  # noqa: E402  (docs_util puts scripts/ on sys.path)
import template_sync  # noqa: E402

CONTRACTS = "docs/CONTRACTS.md"
SECTION = "27. Office, reports and directives"


def flat(text):
    return re.sub(r"\s+", " ", text)


def load_check():
    spec = importlib.util.spec_from_file_location("protected_paths_for_docs",
                                                  du.path("scripts/checks/protected-paths.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TalkContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = du.read(CONTRACTS)
        cls.secs, _ = du.sections(cls.text)
        m = re.search(r"^### 27\.4 The talk routines and directives\n(.*)\Z", cls.secs[SECTION], re.M | re.S)
        cls.part = m.group(1)
        cls.flat = flat(cls.part)
        cls.rows = du.table_rows(cls.part)
        cls.pack = pack.active()

    def test_the_routines(self):
        rows = [r for r in self.rows if r and r[0].startswith("`talk-")]
        self.assertEqual([r[0].strip("`") for r in rows], ["talk-office", "talk-marketing"])
        for name, prompt, role, _what in rows:
            routine = self.pack.routine(name.strip("`"))
            self.assertEqual(prompt, "`%s`" % routine["prompt"])
            self.assertEqual(role, "`%s`" % routine["main_role"])
            self.assertEqual((routine["schedule"], routine["lock"], routine["environment"]),
                             ("", False, pack.TALK_ENVIRONMENT))
        self.assertEqual(self.pack.talk_routines, {"talk-office": "chief_of_staff", "talk-marketing": "cmo"})
        self.assertIn("A talk routine is a routine named `talk` or `talk-<name>`.", self.flat)
        self.assertIn("it runs in the cloud environment `talk`", self.flat)
        self.assertIn("nothing in the template starts one", self.flat)
        self.assertNotIn("talk-office", self.pack.lock_routines)

    def test_the_loader_holds_a_talk_routine_to_its_shape(self):
        data = dict(self.pack.to_json())
        for change, needle in (({"schedule": "17 9 * * 1"}, "no schedule, no lock and the environment talk"),
                               ({"lock": True}, "no schedule, no lock and the environment talk"),
                               ({"environment": "doer"}, "no schedule, no lock and the environment talk")):
            with self.subTest(change=change):
                routines = [dict(r, **change) if r["name"] == "talk-office" else dict(r) for r in data["routines"]]
                with self.assertRaises(pack.PackError) as ctx:
                    pack.parse(dict(data, routines=routines))
                self.assertIn(needle, str(ctx.exception))
        routines = [dict(r, environment="talk") if r["name"] == "make" else dict(r) for r in data["routines"]]
        with self.assertRaises(pack.PackError) as ctx:
            pack.parse(dict(data, routines=routines))
        self.assertIn("only a talk routine", str(ctx.exception))

    def test_the_mode(self):
        self.assertEqual(self.pack.mode_variable, "MKT_MODE")
        self.assertEqual(paths.TALK_MODE, "talk")
        self.assertIn("The environment `talk` sets `ROLE=doer` and `MKT_MODE=talk`.", self.flat)
        self.assertIn("`MKT_MODE` is the pack's `mode_variable` (section 26.2)", self.flat)
        rows = dict((r[0], r[1:]) for r in self.rows if len(r) == 3)
        write = rows["`PreToolUse` Write, Edit, MultiEdit (rule `write-path`)"]
        self.assertEqual(write, ["Only `directives/<YYYY-MM-DD>-<n>.md`", "Never a directive"])
        self.assertIn("`git add`, `git commit` (rule `git-stage-path`) and `git push` (rule `git-push-path`)", rows)
        self.assertIn("`scripts/open_pr.sh`", rows)
        self.assertIn("`paths.is_doer_writable(path, mode=...)` and `paths.mode_denies` hold the rule.", self.flat)
        d, draft = "directives/2026-12-28-1.md", "drafts/a.md"
        self.assertEqual([paths.is_doer_writable(d, mode="talk"), paths.is_doer_writable(d),
                          paths.is_doer_writable(draft, mode="talk"), paths.is_doer_writable(draft)],
                         [True, False, False, True])
        self.assertEqual([paths.mode_denies(d, "talk"), paths.mode_denies(d, ""), paths.mode_denies(draft, "talk"),
                          paths.mode_denies(draft, "")], [False, True, True, False])
        self.assertIn("the session budget of 400 tool calls or 45 minutes", self.flat)
        self.assertEqual((self.pack.budget_calls, self.pack.budget_seconds), (400, 45 * 60))
        sec1 = flat(self.secs["1. Roles and environment"])
        self.assertIn("| `MKT_MODE` | `talk` in the cloud environment `talk` of the talk routines; unset everywhere "
                      "else.", sec1)

    def test_the_form(self):
        block = re.search(r"```markdown\n(.*?)```", self.part, re.S).group(1)
        self.assertEqual(directive.validate_text(block, "2026-12-28-1", self.pack.talk_routines), [])
        rows = dict((r[0], r[1]) for r in self.rows if len(r) == 2)
        for key in directive.KEYS:
            self.assertIn("`%s`" % key, rows)
        self.assertIn("at most %d lines" % directive.MAX_WISH_LINES, rows["`## wish`"])
        self.assertIn("at most 6,000 characters", rows["The file"])
        self.assertEqual(directive.MAX_CHARS, 6000)
        self.assertIn("a number from 1 to %d" % directive.MAX_PER_DAY, self.flat)
        self.assertIn("It cannot find a name", self.flat)
        self.assertEqual(directive.FOLDER, "directives")
        self.assertTrue(paths.DIRECTIVE_FILE_RE.match(directive.directive_path("2026-12-28-99")))

    def test_the_rules_of_the_check(self):
        check = load_check()
        rules = [r[0].strip("`") for r in self.rows if len(r) == 2 and r[0].startswith("`directive-")]
        self.assertEqual(rules, ["directive-branch", "directive-label", "directive-rewrite", "directive-invalid",
                                 "directive-scope"])
        self.assertEqual(sorted(r for r in check.RULES if r.startswith("directive-")), sorted(rules))
        self.assertEqual(check.DIRECTIVE_LABEL, "directive")
        self.assertIn("`protected-paths` has five rules for the class `directive`; every other path under "
                      "`directives/` is owner-only", self.flat)
        self.assertEqual(paths.classify("directives/README.md"), "owner")
        self.assertIn("branch=claude/<routine>/<date>/<n>", self.flat)
        self.assertEqual(paths.talk_branch("claude/talk-office/2026-12-28/3"), ("talk-office", "2026-12-28", 3))

    def test_the_label(self):
        sec11 = flat(self.secs["11. Status checks and labels"])
        self.assertIn("`duplicate`, `report`, `directive`.", sec11)
        self.assertIn("which sets `directive` in a talk session alone (section 27.4)", sec11)
        self.assertIn("directive", ghapi_policy.DOER_LABELS)
        self.assertEqual(tuple(self.pack.doer_labels), tuple(ghapi_policy.DOER_LABELS))
        script = du.read("scripts/open_pr.sh")
        for needle in ("the label 'directive' is set only in a talk session",
                       "only a talk session opens a pull request from a talk branch",
                       "a talk session opens a pull request with the label 'directive' and no other"):
            self.assertIn(needle, script)

    def test_the_answers(self):
        block = re.search(r"```text\n(- .*?)```", self.part, re.S).group(1)
        got = directive.answers("## Directives\n\n" + block)
        self.assertEqual([got[k][0] for k in sorted(got)], ["planned", "declined", "queued"])
        self.assertEqual(directive.answer_errors("## Directives\n\n" + block), [])
        for needle in ("A directive on `main` is open until a weekly plan on `main` answers it.",
                       "A section with nothing to answer holds `None.`.",
                       "`scripts/card.sh directives` prints one line `directive <id> to=<agent> path=<path>`",
                       "`scripts/card.sh brief-check` fails a plan that does not",
                       "The plan on `main` is not checked again"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.flat)
        card = du.read("scripts/card.py")
        for cmd in ("directive-next", "directive-check", "directives"):
            self.assertIn('"%s": cmd_' % cmd, card)

    def test_the_paths_table_the_branches_and_the_sync(self):
        sec3 = self.secs["3. Paths"]
        self.assertIn("| `directives/<YYYY-MM-DD>-<n>.md` (section 27.4) | the head of a department in a talk "
                      "session, in your words |", sec3)
        self.assertIn("and the class `directive` in a talk session alone, section 27.4", flat(sec3))
        self.assertIn("| `claude/<talk routine>/<YYYY-MM-DD>/<n>` | One directive from a talk",
                      self.secs["4. Branches, idempotency and locks"])
        self.assertIn("directives/", template_sync.EXCLUDED_DIRS)
        self.assertEqual(template_sync.classify("directives/2026-12-28-1.md"), "excluded")
        self.assertIn("treats `directives/` as the product's", self.flat)
        self.assertIn("`asks/`, `directives/`, `design/agent-models.json`", du.read("runbooks/template-sync.md"))


class TalkOwnerDocsTest(unittest.TestCase):
    def test_the_compat_item_names_tests_that_exist(self):
        secs, _ = du.sections(du.read("COMPAT.md"))
        items = [l for l in secs["3. Interpretations and deviations"].split("\n") if l.startswith("247. ")]
        self.assertEqual(len(items), 1)
        item = items[0]
        for needle in ("owner branch `owner/aw-2-6-talk`", "build package 2.6", "rows D88 to D90",
                       "`runbooks/talk.md`", "Sixteen readings.", "built before spike 0.4",
                       "**The engineering pack has no talk yet.**"):
            with self.subTest(needle=needle):
                self.assertIn(needle, item)
        self.assertEqual(re.findall(r" \(([a-p])\) \*\*", item), list("abcdefghijklmnop"))
        tests = sorted(set(re.findall(r"`(tests/[a-z0-9_/]+\.py)`", item)))
        self.assertGreaterEqual(len(tests), 9)
        for rel in tests:
            with self.subTest(test=rel):
                self.assertTrue(os.path.isfile(du.path(rel)), rel)

    def test_the_runbook(self):
        text = du.read("runbooks/talk.md")
        for needle in ("Row D88", "Row D89", "Row D90", "`ROLE=doer`, `MKT_MODE=talk`", "`Run /talk office`",
                       "`Run /talk marketing`", "a talk session changes only directives/<date>-<n>.md",
                       "only a talk session writes a directive", "`scripts/card.sh directives`",
                       "owner/aw-0-4-talk-spike", "ledger/drills.md"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        check = load_check()
        for rule in (r for r in check.RULES if r.startswith("directive-")):
            self.assertIn("`%s`" % rule, text)
        self.assertIn("| [talk.md](talk.md) | R2 |", du.read("runbooks/README.md"))

    def test_claude_md_and_the_readme(self):
        claude = du.read("CLAUDE.md")
        self.assertIn("| `doer`, mode `talk` | Talk cloud environment (`MKT_MODE=talk`): the routines `talk-office` "
                      "and `talk-marketing`", claude)
        self.assertIn("| `directives/` | The owner's wishes from a talk", claude)
        self.assertIn("| `directives/` | Your wishes from a talk with the head of a department", du.read("README.md"))

    def test_the_skill_is_the_one_the_prompts_name(self):
        text = du.read(".claude/skills/talk/SKILL.md")
        self.assertTrue(text.startswith("---\nname: talk\n"))
        self.assertNotIn("disable-model-invocation", text, "a routine prompt must be able to start the skill")


if __name__ == "__main__":
    unittest.main()
