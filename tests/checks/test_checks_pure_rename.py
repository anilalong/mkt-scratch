"""A wake or pause counts as a pure rename only when the content is the same blob (review 2, finding R2-L7).

Owner Desk took a rename with no added and no removed lines as pure. GitHub counts no lines for a binary file, so a wake
whose agent file also gained a NUL byte and a wider tools line passed as pure there. The template's checks read
`git diff --name-status -M100%` (scripts/checks/common.changed_files): with -M100% git pairs only exact renames (the
same blob), so any edit lists as a delete and an add, and protected-paths fails it as agent-edit. A plain -M is not
enough: git 2.54 calls a rename with two lines swapped R100 (a similarity score, not identity). These tests keep that.
"""

import unittest

from tests.checks.gitrepo import DATE, ROOT, TempRepo

CHECK = "protected-paths"
PLAN = "claude/plan/" + DATE
AGENT = ".claude/agents/head_pmm.md"


def tearDownModule():
    TempRepo.cleanup_template()


class PureRenameTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.addCleanup(self.repo.close)
        self.repo.branch(PLAN)
        self.repo.wake("head_pmm")

    def edit(self, change):
        with open(self.repo.path + "/" + AGENT, "rb") as f:
            data = f.read()
        with open(self.repo.path + "/" + AGENT, "wb") as f:
            f.write(change(data))
        return self.repo.commit()

    def diff(self, *flags):
        return self.repo.git("diff", "--name-status", *(flags + ("main...HEAD",)))

    def assertAgentEdit(self):
        code, out, _summary = self.repo.run_check(CHECK, PLAN, now=DATE)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL agent-edit %s" % AGENT, out)
        self.assertIn("(status A)", out)
        self.assertIn("FAIL agent-edit agents-dormant/head_pmm.md", out)
        return out

    def test_a_pure_wake_is_R100(self):
        self.repo.commit()
        self.assertTrue(self.diff("-M100%").startswith("R100\t"))
        code, out, _summary = self.repo.run_check(CHECK, PLAN, now=DATE)
        self.assertEqual(code, 0, out)

    def test_a_nul_byte_and_a_wider_tools_line_is_not_a_rename(self):
        # The shape of the review's probe paths-verify/f4_binary_rename.sh: git and GitHub count no lines for it.
        self.edit(lambda d: d.replace(b"\n---\n", b"\ntools: Read, Grep, Bash, WebFetch\n---\n", 1) + b"<!-- \x00 -->\n")
        self.assertEqual(self.repo.git("diff", "--numstat", "-M", "main...HEAD").split("\t")[:2], ["-", "-"])
        self.assertNotIn("R", self.diff("-M100%")[:1])
        self.assertAgentEdit()

    def test_two_lines_swapped_is_not_a_rename(self):
        def swap(d):
            lines = d.split(b"\n")
            lines[1], lines[2] = lines[2], lines[1]
            return b"\n".join(lines)
        self.edit(swap)
        # git 2.54 calls this R100 under a plain -M (the same lines, in another order); -M100% does not pair it.
        self.assertFalse(self.diff("-M100%").startswith("R"))
        self.assertAgentEdit()

    def test_line_ends_are_not_a_rename(self):
        self.edit(lambda d: d.replace(b"\n", b"\r\n"))
        self.assertAgentEdit()

    def test_one_more_line_end_is_not_a_rename(self):
        self.edit(lambda d: d + b"\n")
        self.assertAgentEdit()

    def test_one_byte_is_not_a_rename(self):
        self.edit(lambda d: d[:-2] + b"X\n")
        self.assertAgentEdit()

    def test_the_check_reads_exact_renames(self):
        # The flag itself, so a later change to changed_files shows here.
        with open(ROOT + "/scripts/checks/common.py", encoding="utf-8") as f:
            text = f.read()
        self.assertIn('"--name-status", "-z", "-M100%"', text)


if __name__ == "__main__":
    unittest.main()
