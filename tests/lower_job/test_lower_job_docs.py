"""Lowering spend is always allowed: a kill row, a freeze or the 72-hour pause never stops a lower.
Confirmed against the roadmap, CLAUDE.md and CONTRACTS.md, and documented where the lower job's
readers look (lower.py, heartbeat.yml, the contract text)."""

import os
import re
import unittest

from tests.lower_job import support as s


def read(rel):
    with open(os.path.join(s.ROOT, *rel.split("/")), encoding="utf-8") as f:
        return f.read()


def flat(text):
    """One line: comment and quote markers at line starts dropped, white space collapsed."""
    return re.sub(r"\s+", " ", re.sub(r"(?m)^\s*[#>] ?", "", text))


class SourcesTest(unittest.TestCase):
    """The rule rests on these sentences; if one changes, the rule needs a new look."""

    def test_the_roadmap_keeps_the_controls_running(self):
        roadmap = flat(read("docs/roadmap.md"))
        self.assertIn("After 72 hours without an owner action, T1 and T2 external actions pause; controls keep "
                      "running.", roadmap)
        self.assertIn("The Budget Controller's lower-only actions run in a second no-model job with a spend-scope "
                      "key, a vendor key limited to pause and reduce.", roadmap)
        self.assertIn("runs STOP ALL as the Chief of Staff and the Budget Controller", roadmap)
        self.assertIn("One overspend event: all paid pauses until you raise the cap.", roadmap)

    def test_claude_md_gives_the_controls_pause_and_lower(self):
        self.assertIn("controls hold L3 only for block, pause, freeze, lower and demote", flat(read("CLAUDE.md")))

    def test_contracts_never_stop_what_reduces_what_is_live(self):
        contracts = flat(read("docs/CONTRACTS.md"))
        self.assertIn("Kill rows, freezes and `pause_72h` never stop an undo: it reduces what is live.", contracts)


class DocumentedTest(unittest.TestCase):
    def test_lower_py_says_so_and_reads_neither_file(self):
        text = read("scripts/control/lower.py")
        doc = flat(text.split('"""', 2)[1])
        self.assertIn("A kill row, a freeze row, a takedown row and the 72-hour pause (pause_72h) are never read "
                      "here: lowering spend is always allowed.", doc)
        code = text.split('"""', 2)[2]
        for name in ("kill.yaml", "state.json", "KILL_PATH", "STATE_PATH", "pause_72h", "freezes", "takedowns"):
            self.assertNotIn(name, code, "lower.py's code never reads %s" % name)

    def test_the_workflow_says_so(self):
        head = flat(read(".github/workflows/heartbeat.yml").split("name: heartbeat", 1)[0])
        self.assertIn("It never reads kill rows, freezes or pause_72h: lowering spend is always allowed.", head)

    def test_the_contract_text_says_so(self):
        """CONTRACTS.md section 23.10, merged from the builder's pending text."""
        text = flat(read("docs/CONTRACTS.md"))
        for needle in ("a kill row (any scope, `budget_controller` included), a freeze row, a takedown row and "
                       "`pause_72h` never stop a pause or a lower",
                       "Lowering spend is always allowed",
                       "CLAUDE.md rule 14",
                       "controls keep running",
                       "STOP ALL as the Chief of Staff and the Budget Controller"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
