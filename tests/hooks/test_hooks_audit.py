"""Audit lines (docs/CONTRACTS.md section 9): format, hashing, sanitizing, never raising."""

import calendar
import json
import os
import shutil
import sys
import tempfile
import unittest

from tests.hooks import support

sys.path.insert(0, os.path.join(support.REPO, "scripts"))
from lib import audit  # noqa: E402

NOW = float(calendar.timegm((2026, 10, 15, 22, 13, 20)))


class AuditLib(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-audit-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_format(self):
        tool_input = {"command": "git status", "description": "status"}
        line = audit.format_line(NOW, "abc-123", None, "Bash", tool_input, "allow")
        self.assertTrue(line.endswith("\n"))
        fields = line.rstrip("\n").split("\t")
        self.assertEqual(len(fields), 6)
        self.assertEqual(fields[0], "2026-10-15T22:13:20Z")
        self.assertEqual(fields[1:4], ["abc-123", "main", "Bash"])
        self.assertEqual(fields[4], support.canonical_hash(tool_input))
        self.assertEqual(fields[5], "allow")

    def test_hash_is_canonical(self):
        a = audit.input_hash({"b": 1, "a": "é"})
        b = audit.input_hash(json.loads('{"a": "\\u00e9", "b": 1}'))
        self.assertEqual(a, b)
        self.assertEqual(a, support.canonical_hash({"a": "é", "b": 1}))
        self.assertEqual(len(audit.input_hash(None)), 64)

    def test_sanitizing(self):
        line = audit.format_line(NOW, "../../x\ty\n", "content\twriter\n", "Bash\tx", {}, "deny:Bash Policy\t!")
        fields = line.rstrip("\n").split("\t")
        self.assertEqual(len(fields), 6)
        self.assertEqual(fields[1], "______x_y_")
        self.assertEqual(fields[2], "content_writer_")
        self.assertEqual(fields[3], "Bash_x")
        self.assertEqual(fields[5], "deny:bash-policy--")
        self.assertEqual(audit.sanitize_session(""), "unknown")
        self.assertEqual(audit.sanitize_session(None), "unknown")
        self.assertEqual(audit.decision("allow"), "allow")
        self.assertEqual(audit.decision("fail"), "fail")
        self.assertEqual(audit.decision("kill-switch"), "deny:kill-switch")

    def test_append_path_and_lines(self):
        ok = audit.append(self.tmp, "s1", "content_writer", "Write", {"file_path": "x"}, "allow", now=NOW)
        self.assertTrue(ok)
        path = os.path.join(self.tmp, "ledger", "audit", "2026-10-15", "s1.tsv")
        audit.append(self.tmp, "s1", None, "Bash", {"command": "x"}, "deny:bash-command", now=NOW)
        with open(path) as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].split("\t")[2], "content_writer")
        self.assertEqual(lines[1].split("\t")[5], "deny:bash-command")

    def test_override_dir_and_utc_date(self):
        d = os.path.join(self.tmp, "custom")
        last = float(calendar.timegm((2026, 10, 15, 23, 59, 59)))
        audit.append(self.tmp, "s1", None, "Read", {}, "allow", now=last, audit_dir=d)
        audit.append(self.tmp, "s1", None, "Read", {}, "allow", now=last + 1, audit_dir=d)
        self.assertEqual(sorted(os.listdir(d)), ["2026-10-15", "2026-10-16"])

    def test_never_raises(self):
        blocker = os.path.join(self.tmp, "file")
        with open(blocker, "w") as f:
            f.write("x")
        self.assertFalse(audit.append(self.tmp, "s", None, "Read", {}, "allow", now=NOW, audit_dir=blocker))
        self.assertFalse(audit.append(None, "s", None, "Read", {}, "allow", now=NOW))
        self.assertFalse(audit.append(self.tmp, "s", None, "Read", {}, "allow", now="not a time"))
        self.assertFalse(audit.append(self.tmp, "s", None, "Read", {1, 2}, "allow", now=NOW))

    def test_symlinked_audit_file_not_followed(self):
        day = os.path.join(self.tmp, "ledger", "audit", "2026-10-15")
        os.makedirs(day)
        target = os.path.join(self.tmp, "target.txt")
        with open(target, "w") as f:
            f.write("keep\n")
        os.symlink(target, os.path.join(day, "s1.tsv"))
        self.assertFalse(audit.append(self.tmp, "s1", None, "Read", {}, "allow", now=NOW))
        with open(target) as f:
            self.assertEqual(f.read(), "keep\n")

    def test_symlinked_day_dir_out_of_repo_not_followed(self):
        outside = tempfile.mkdtemp(prefix="mkt-audit-outside-")
        self.addCleanup(shutil.rmtree, outside, True)
        os.makedirs(os.path.join(self.tmp, "ledger", "audit"))
        os.symlink(outside, os.path.join(self.tmp, "ledger", "audit", "2026-10-15"))
        self.assertFalse(audit.append(self.tmp, "s1", None, "Read", {}, "allow", now=NOW))
        self.assertEqual(os.listdir(outside), [])


class AuditHook(support.HookTestCase):

    def test_post_tool_use_writes_allow_line(self):
        tool_input = {"pattern": "secret-pattern-ZEBRA"}
        self.assertEqual(self.post("Grep", tool_input, agent_type="content_writer").code, 0)
        lines = self.audit_lines()
        self.assertEqual(len(lines), 1)
        fields = lines[0].split("\t")
        self.assertEqual(fields[2:4], ["content_writer", "Grep"])
        self.assertEqual(fields[4], support.canonical_hash(tool_input))
        self.assertEqual(fields[5], "allow")
        self.assertNotIn("ZEBRA", lines[0])

    def test_post_tool_use_failure_writes_fail_line(self):
        """Regression (review F6, claude_code): a call that started and then failed left no line."""
        tool_input = {"file_path": "drafts/a.md", "old_string": "missing-ZEBRA", "new_string": "b"}
        data = {"session_id": self.session, "cwd": self.root, "hook_event_name": "PostToolUseFailure",
                "tool_name": "Edit", "tool_input": tool_input, "tool_use_id": "toolu_02",
                "error": "String to replace not found"}
        r = self.run_hook("PostToolUseFailure", data)
        self.assertEqual((r.code, r.stdout), (0, ""), r)
        lines = self.audit_lines()
        self.assertEqual(len(lines), 1)
        fields = lines[0].split("\t")
        self.assertEqual(fields[3:], ["Edit", support.canonical_hash(tool_input), "fail"])
        self.assertNotIn("ZEBRA", lines[0])
        self.assertNotIn("not found", lines[0])
        # A broken hook never blocks or loops on this event.
        os.unlink(os.path.join(self.root, "scripts", "lib", "audit.py"))
        self.assertEqual(self.run_hook("PostToolUseFailure", data).code, 0)

    def test_deny_line_from_pre_tool_use_and_none_on_allow(self):
        self.assertAllowed(self.bash("git status"))
        self.assertEqual(self.audit_lines(), [])
        self.assertDenied(self.bash("git push origin main"), "bash-git-push")
        self.assertEqual(self.audit_lines()[0].split("\t")[5], "deny:bash-git-push")

    def test_default_audit_dir_is_in_the_repository(self):
        env = self.env(MKT_AUDIT_DIR=None)
        self.post("Read", {"file_path": "x"}, env=env)
        lines = self.audit_lines(os.path.join(self.root, "ledger", "audit"))
        self.assertEqual(len(lines), 1)

    def test_hostile_session_id(self):
        self.post("Read", {"file_path": "x"}, session="../../../escape\nline")
        files = self.files_under(self.audit_dir)
        self.assertEqual(len(files), 1)
        self.assertTrue(os.path.realpath(files[0]).startswith(os.path.realpath(self.audit_dir) + os.sep))
        self.assertEqual(os.path.basename(files[0]), "_________escape_line.tsv")

    def test_unwritable_audit_dir_does_not_break_the_hook(self):
        support.write(self.tmp, "audit", "a file, not a directory")
        self.assertEqual(self.post("Read", {"file_path": "x"}).code, 0)
        self.assertDenied(self.bash("curl x"), "bash-command")


if __name__ == "__main__":
    unittest.main()
