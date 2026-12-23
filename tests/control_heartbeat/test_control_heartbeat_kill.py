"""scripts/control/kill_apply.py: input validation, and kill rows added and cleared on
control-state through a fake gh."""

import os
import subprocess
import sys
import tempfile
import unittest

from tests.control_heartbeat import support as s
from tests.control_lib.fakes import FakeGh

from control import kill_apply as ka  # noqa: E402
from lib import killswitch  # noqa: E402

SCRIPT = os.path.join(s.ROOT, "scripts", "control", "kill_apply.py")
KILL = "control-state:control/kill.yaml"


class ValidateTest(unittest.TestCase):
    def test_accepted(self):
        self.assertEqual(ka.validate("add", "all", "", "", "stop now")["target"], "")
        self.assertEqual(ka.validate("add", "all", "*", "", "stop now")["target"], "")
        self.assertEqual(ka.validate("add", "agent", "content_writer", "", "planted claim")["target"], "content_writer")
        self.assertEqual(ka.validate("add", "agent", "budget_controller", "", "r")["target"], "budget_controller")
        self.assertEqual(ka.validate("add", "pod", "organic", "", "r")["target"], "organic")
        lane = ka.validate("add", "lane", "email", "crm_email_push_specialist, head_lifecycle", "r")
        self.assertEqual(lane["agents"], "crm_email_push_specialist,head_lifecycle")
        self.assertEqual(ka.validate("add", "channel", "", "", "r")["target"], "")
        self.assertTrue(ka.validate("clear", "all", "*", "", "resume")["everything"])
        self.assertFalse(ka.validate("clear", "all", "", "", "resume")["everything"])
        self.assertEqual(ka.validate(" ADD ", "Agent", " content_writer ", "", "  two\nlines ")["reason"], "two lines")

    def test_refused(self):
        cases = [
            ("stop", "all", "", "", "r"),                       # unknown action
            ("add", "everything", "", "", "r"),                 # unknown scope
            ("add", "all", "content_writer", "", "r"),          # all takes no target
            ("add", "agent", "", "", "r"),                      # agent needs an id
            ("add", "agent", "ghost_writer", "", "r"),          # not in the spec
            ("add", "pod", "content_writer", "", "r"),          # an agent is not a pod
            ("add", "lane", "Email Lane", "", "r"),             # not a slug
            ("add", "agent", "content_writer", "seo_strategist", "r"),   # agents on an agent row
            ("add", "lane", "email", "nobody_here", "r"),       # unknown agent in agents
            ("clear", "lane", "email", "content_writer", "r"),  # clear takes no agents
            ("add", "all", "", "", ""),                         # reason required
            ("add", "all", "", "", "x" * 141),                  # reason too long
            ("add", "all", "", "", "mail jane.doe@acme-corp.com"),   # PII
        ]
        for c in cases:
            with self.subTest(inputs=c):
                with self.assertRaises(ka.Refused):
                    ka.validate(*c)


class ApplyTest(unittest.TestCase):
    def files(self, kill=None):
        return {KILL: {"content": kill if kill is not None else s.layout("kill.yaml"), "sha": "k1"}}

    def test_add_then_add_again_is_one_row(self):
        with FakeGh(files=self.files()) as fg, fg.patched():
            res = ka.apply(ka.validate("add", "agent", "content_writer", "", "planted claim"))
            self.assertTrue(res["changed"])
            self.assertRegex(res["committed_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
            text = fg.file(KILL)
            rows = killswitch.parse(text)
            self.assertEqual([(r["scope"], r["target"], r["reason"]) for r in rows],
                             [("agent", "content_writer", "planted claim")])
            self.assertIn("by: kill", text)
            again = ka.apply(ka.validate("add", "agent", "content_writer", "", "planted claim"))
            self.assertFalse(again["changed"])
            self.assertEqual(len(killswitch.parse(fg.file(KILL))), 1)
            self.assertEqual(again["committed_at"], res_at(text))
            self.assertEqual([c["message"] for c in fg.state()["commits"]], ["kill: kill add agent content_writer"])

    def test_scope_all_and_clear(self):
        with FakeGh(files=self.files()) as fg, fg.patched():
            ka.apply(ka.validate("add", "all", "", "", "STOP ALL drill"))
            ka.apply(ka.validate("add", "pod", "organic", "", "organic pod"))
            rows = killswitch.parse(fg.file(KILL))
            self.assertEqual([(r["scope"], r["target"]) for r in rows], [("all", ""), ("pod", "organic")])
            res = ka.apply(ka.validate("clear", "all", "", "", "drill over"))
            self.assertTrue(res["changed"])
            self.assertEqual([(r["scope"], r["target"]) for r in killswitch.parse(fg.file(KILL))], [("pod", "organic")])
            ka.apply(ka.validate("clear", "all", "*", "", "all clear"))
            text = fg.file(KILL)
            self.assertEqual(killswitch.parse(text), [])
            self.assertIn("rows: []", text)
            self.assertTrue(text.startswith("# control/kill.yaml"))
            none = ka.apply(ka.validate("clear", "agent", "content_writer", "", "nothing there"))
            self.assertFalse(none["changed"])

    def test_commit_time_comes_from_github(self):
        commit = "c" * 40
        routes = [{"method": "GET", "path": s.R + "/git/commits/" + commit,
                   "body": {"sha": commit, "committer": {"date": "2026-10-20T08:00:05Z"}}}]
        with FakeGh(routes=routes) as fg, fg.patched():
            self.assertEqual(ka.commit_time(commit), "2026-10-20T08:00:05Z")
            self.assertEqual(ka.commit_time("d" * 40), "")   # 404: unknown, not an error
            self.assertEqual(ka.commit_time("c1"), "")

    def test_cli_reads_env_and_writes_outputs(self):
        with tempfile.TemporaryDirectory() as d, FakeGh(files=self.files()) as fg:
            out = os.path.join(d, "out")
            summary = os.path.join(d, "summary")
            e = fg.env(KILL_ACTION="add", KILL_SCOPE="all", KILL_TARGET="", KILL_AGENTS="", KILL_REASON="drill",
                       GITHUB_OUTPUT=out, GITHUB_STEP_SUMMARY=summary)
            p = subprocess.run([sys.executable, SCRIPT], env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("kill add: row added, scope all", p.stdout)
            with open(out) as f:
                outputs = dict(line.split("=", 1) for line in f.read().splitlines())
            self.assertEqual(outputs["changed"], "true")
            self.assertRegex(outputs["committed_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
            with open(summary) as fh:
                self.assertNotIn("drill", fh.read(), "the reason is not echoed")
            bad = fg.env(KILL_ACTION="add", KILL_SCOPE="agent", KILL_TARGET="nobody", KILL_REASON="x")
            p = subprocess.run([sys.executable, SCRIPT], env=bad, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True)
            self.assertEqual(p.returncode, 1)
            self.assertIn("refused", p.stderr)
            self.assertEqual(len(killswitch.parse(fg.file(KILL))), 1)

    def test_unreadable_kill_file_is_refused_not_overwritten(self):
        with FakeGh(files=self.files("rows: [oops\n")) as fg, fg.patched():
            with self.assertRaises(Exception) as cm:
                ka.apply(ka.validate("add", "all", "", "", "x"))
            self.assertEqual(cm.exception.__class__.__name__, "Refused")
            self.assertEqual(fg.file(KILL), "rows: [oops\n")


def res_at(text):
    for line in text.splitlines():
        if line.strip().startswith("at:"):
            return line.split(":", 1)[1].strip()
    return ""


if __name__ == "__main__":
    unittest.main()
