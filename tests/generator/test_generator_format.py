"""The agent file format (docs/CONTRACTS.md section 19, "A change to the rendering"; scripts/lib/spec.py).

The required check agents-drift renders the agent files with the generator of the base commit, and the
tests render them with the generator of the pull request. Both must give the committed files. So new
wording lands in two pull requests: the first adds it to the generator for the next format number and
changes no file, the second raises `agentFileFormat` in design/spec.json and regenerates.
"""

import copy
import unittest

from tests.generator.support import ROOT, gen_agents, spec
from lib import spec as spec_lib  # noqa: E402
import export_agents  # noqa: E402

KEY = "agentFileFormat"


def with_format(sp, value):
    out = copy.deepcopy(sp)
    if value is None:
        out.pop(KEY, None)
    else:
        out[KEY] = value
    return out


def rendered(sp, aid):
    agent = [a for a in sp["agents"] if a["id"] == aid][0]
    return export_agents.render(agent, sp)


class FormatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sp = spec()

    def test_the_names(self):
        self.assertEqual(spec_lib.AGENT_FILE_FORMAT_KEY, KEY)
        self.assertEqual(spec_lib.AGENT_FILE_FORMATS, tuple(range(1, len(spec_lib.AGENT_FILE_FORMATS) + 1)))
        for name in ("AGENT_FILE_FORMAT_KEY", "AGENT_FILE_FORMATS", "FormatError", "agent_file_format",
                     "agent_file_sections"):
            self.assertIn(name, spec_lib.__all__)

    def test_a_design_without_the_key_is_format_1(self):
        self.assertEqual(spec_lib.agent_file_format(with_format(self.sp, None)), 1)
        self.assertEqual(spec_lib.agent_file_format({}), 1)
        for n in spec_lib.AGENT_FILE_FORMATS:
            self.assertEqual(spec_lib.agent_file_format(with_format(self.sp, n)), n)

    def test_an_unknown_format_is_an_error_never_a_guess(self):
        newest = spec_lib.AGENT_FILE_FORMATS[-1]
        for bad in (0, -1, newest + 1, True, False, "2", 2.0, [2], None):
            sp = copy.deepcopy(self.sp)
            sp[KEY] = bad
            with self.subTest(value=bad):
                with self.assertRaises(spec_lib.FormatError):
                    spec_lib.agent_file_format(sp)
                # No file is rendered, and the error names the key and no value.
                with self.assertRaises(export_agents.ExportError) as caught:
                    export_agents.render_all(sp)
                self.assertIn(KEY, str(caught.exception))
        self.assertTrue(issubclass(spec_lib.FormatError, ValueError))

    def test_the_design_is_at_most_one_format_behind_the_generator(self):
        # One behind: the pull request that adds new wording has merged, and the one that raises the
        # number and regenerates has not. Two behind would mean a second change before the first one landed.
        fmt = spec_lib.agent_file_format(self.sp)
        self.assertIn(fmt, spec_lib.AGENT_FILE_FORMATS[-2:])

    def test_the_template_s_design_names_format_2(self):
        # Raised by the pull request owner/aw-2-5-agent-files (COMPAT.md item 244). A product past Day 0
        # reaches the number with the sync that brings the design.
        from tests.repo_state import IN_PRODUCT
        if not IN_PRODUCT:
            self.assertEqual(self.sp.get(KEY), 2)
            self.assertEqual(list(self.sp)[-1], KEY)

    def test_the_committed_files_are_the_design_s_format(self):
        _sp, _models, awake, files = gen_agents.load_inputs(ROOT)
        fmt = spec_lib.agent_file_format(self.sp)
        count = len(spec_lib.agent_file_sections(fmt))
        line = "It lists all %d memory sections and where each lives." % count
        for aid, data in sorted(files.items()):
            with self.subTest(agent=aid):
                self.assertIn(line, data.decode("utf-8"))

    def test_format_1_names_the_sections_0_to_17(self):
        rows = spec_lib.agent_file_sections(1)
        self.assertEqual([r[0] for r in rows], list(range(18)))
        sp = with_format(self.sp, 1)
        for aid in ("finance_lead", "chief_of_staff", "content_writer", "claims_fact_checker"):
            with self.subTest(agent=aid):
                text = rendered(sp, aid)
                self.assertIn("It lists all 18 memory sections", text)
                self.assertNotIn("memory/18-", text)
                self.assertNotIn("memory/19-", text)
        self.assertIn("- You own no memory section.", rendered(sp, "finance_lead"))
        self.assertIn("- memory/16-calendar-availability.md: your own memory section", rendered(sp, "chief_of_staff"))
        self.assertNotIn("also your own memory section", rendered(sp, "chief_of_staff"))

    def test_format_2_names_the_sections_18_and_19(self):
        rows = spec_lib.agent_file_sections(2)
        self.assertEqual(rows, list(spec_lib.MEMORY_SECTIONS))
        self.assertEqual([r[0] for r in rows], list(range(20)))
        sp = with_format(self.sp, 2)
        for aid in ("finance_lead", "chief_of_staff", "content_writer", "claims_fact_checker"):
            with self.subTest(agent=aid):
                self.assertIn("It lists all 20 memory sections", rendered(sp, aid))
        finance = rendered(sp, "finance_lead")
        self.assertIn("- memory/18-revenue-ledger.md: your own memory section, 18 Revenue ledger and company P&L.",
                      finance)
        self.assertNotIn("You own no memory section", finance)
        chief = rendered(sp, "chief_of_staff")
        self.assertIn("- memory/16-calendar-availability.md: your own memory section", chief)
        self.assertIn("- memory/19-company-plan.md: also your own memory section, 19 Company plan and request log, "
                      "under the same rules: its own pull request, this one file only.", chief)

    def test_the_review_routine_is_named_from_format_2(self):
        one, two = rendered(with_format(self.sp, 1), "chief_of_staff"), rendered(with_format(self.sp, 2),
                                                                                 "chief_of_staff")
        self.assertIn("as the main-session role of the Make routine.", one)
        self.assertNotIn("Review routine", one)
        self.assertIn("as the main-session role of the Make or Review routine.", two)
        self.assertEqual(export_agents.main_session_routines("chief_of_staff", with_format(self.sp, None)), "Make")
        for aid in ("head_analytics", "cmo"):
            for fmt in (1, 2):
                self.assertEqual(export_agents.main_session_routines(aid, with_format(self.sp, fmt)),
                                 export_agents.MAIN_SESSION_ROLES[aid])
        self.assertLessEqual(set(export_agents.MAIN_SESSION_ROLES_FORMAT_2), set(export_agents.MAIN_SESSION_ROLES))

    def test_the_report_check_is_named_from_format_2(self):
        aid = "measurement_integrity_auditor"
        line = "  - control-check, on a pull request with a business review (label report):"
        one, two = rendered(with_format(self.sp, 1), aid), rendered(with_format(self.sp, 2), aid)
        self.assertNotIn(line, one)
        self.assertIn(line, two)
        self.assertEqual(export_agents.control_workflows(aid, with_format(self.sp, None)),
                         export_agents.CONTROL_WORKFLOWS[aid])
        self.assertEqual(export_agents.control_workflows(aid, with_format(self.sp, 2)),
                         export_agents.CONTROL_WORKFLOWS[aid] + export_agents.CONTROL_WORKFLOWS_FORMAT_2[aid])
        # Every control agent keeps its lines of format 1, in their order, in every format.
        for cid in export_agents.CONTROL_WORKFLOWS:
            self.assertEqual(export_agents.control_workflows(cid, with_format(self.sp, 2))[
                :len(export_agents.CONTROL_WORKFLOWS[cid])], export_agents.CONTROL_WORKFLOWS[cid])
        self.assertLessEqual(set(export_agents.CONTROL_WORKFLOWS_FORMAT_2), set(export_agents.CONTROL_WORKFLOWS))

    def test_the_contract_lists_every_format(self):
        import os
        import re
        with open(os.path.join(ROOT, "docs", "CONTRACTS.md"), encoding="utf-8") as f:
            text = f.read()
        block = text.split("**A change to the rendering: the agent file format.**", 1)[1].split("\n## ", 1)[0]
        rows = [int(n) for n in re.findall(r"(?m)^\| (\d+) \| ", block)]
        self.assertEqual(tuple(rows), spec_lib.AGENT_FILE_FORMATS)
        for needle in ("`agentFileFormat`", "a design without the key is format 1", "1. **The code.**",
                       "2. **The number.**", "never read the format", "is an error (rule `input`)",
                       "at most one number behind the generator"):
            with self.subTest(needle=needle):
                self.assertIn(needle, block)

    def test_who_may_write_a_section_never_reads_the_format(self):
        # The write rules (hooks, protected-paths) use the whole table, whatever the files say.
        self.assertEqual(spec_lib.memory_section_for_owner("finance_lead")[0], 18)
        self.assertEqual([r[0] for r in spec_lib.memory_sections_for_owner("chief_of_staff")], [16, 19])

    def test_a_format_changes_the_wording_and_nothing_else(self):
        # Between two formats only lines of the repository section differ: the front matter (tools,
        # model, turns) and the design text stay, so raising the number changes no agent's scope.
        one, two = with_format(self.sp, 1), with_format(self.sp, 2)
        for a in self.sp["agents"]:
            with self.subTest(agent=a["id"]):
                r1, r2 = rendered(one, a["id"]), rendered(two, a["id"])
                self.assertNotEqual(r1, r2)
                head1, head2 = r1.split("HOW YOU WORK IN THIS REPOSITORY", 1)[0], r2.split(
                    "HOW YOU WORK IN THIS REPOSITORY", 1)[0]
                self.assertEqual(head1, head2)
        trust = gen_agents.seed_trust(self.sp)
        self.assertEqual(gen_agents.render_scopes(one, trust), gen_agents.render_scopes(two, trust))


if __name__ == "__main__":
    unittest.main()
