"""Stop hook: validate the cards changed on this branch, block at most twice, then write .failed."""

import contextlib
import io
import json
import os
import sys
import unittest

from tests.hooks import support

EMAIL = "jane.doe@acme-customer.io"
BRANCH = "claude/make/2026-10-20/B-2026w43-01"


class StopHook(support.HookTestCase):

    def setUp(self):
        super(StopHook, self).setUp()
        support.git_init(self.root)
        support.git(self.root, "checkout", "-q", "-b", BRANCH)

    def card(self, card_id="B-2026w43-01", planted=False, **over):
        extra = "\nCall %s.\n" % EMAIL if planted else ""
        if card_id.startswith("B-") and "brief_id" not in over:
            over["brief_id"] = card_id
        return support.write(self.root, "cards/%s.md" % card_id, support.make_card_text(_body_extra=extra, **over))

    def test_valid_card_passes(self):
        self.card()
        r = self.stop()
        self.assertEqual((r.code, r.stdout), (0, ""), r)

    def test_no_cards_passes(self):
        self.assertEqual(self.stop().stdout, "")

    def test_invalid_front_matter_blocks(self):
        self.card(tier="T9", confidence="1.7")
        out = self.stop().json()
        self.assertEqual(out["decision"], "block")
        self.assertIn("tier must be T0, T1, T2 or T3", out["reason"])
        self.assertIn("confidence must be a number from 0 to 1", out["reason"])

    def test_committed_card_on_branch_is_checked(self):
        self.card(planted=True)
        support.git(self.root, "add", "-A")
        support.git(self.root, "commit", "-q", "-m", "card")
        self.assertEqual(support.git(self.root, "status", "--porcelain", "--", "cards"), "")
        out = self.stop().json()
        self.assertEqual(out["decision"], "block")
        self.assertIn("PII found (email)", out["reason"])

    def test_origin_main_is_the_base(self):
        self.card(planted=True)
        support.git(self.root, "add", "-A")
        support.git(self.root, "commit", "-q", "-m", "card")
        # origin/main already holds the card, so the branch did not change it.
        support.git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertEqual(self.stop().stdout, "")

    def test_unchanged_card_from_main_is_not_checked(self):
        support.git(self.root, "checkout", "-q", "main")
        self.card(planted=True)
        support.git(self.root, "add", "-A")
        support.git(self.root, "commit", "-q", "-m", "old card on main")
        support.git(self.root, "checkout", "-q", "-b", "claude/make/2026-10-21/x")
        self.assertEqual(self.stop().stdout, "")

    def test_deleted_card_is_ignored(self):
        path = self.card(planted=True)
        support.git(self.root, "add", "-A")
        support.git(self.root, "commit", "-q", "-m", "card")
        os.unlink(path)
        self.assertEqual(self.stop().stdout, "")

    def test_two_blocks_then_failed_files_for_every_bad_card(self):
        self.card("B-2026w43-01", planted=True)
        self.card("B-2026w43-02", status="maybe")
        self.card("B-2026w43-03")
        first = self.stop().json()
        self.assertIn("B-2026w43-01: ", first["reason"])
        self.assertIn("B-2026w43-02: ", first["reason"])
        self.assertNotIn("B-2026w43-03", first["reason"])
        self.assertIn("block 1 of 2", first["reason"])
        self.assertIn("block 2 of 2", self.stop().json()["reason"])
        self.assertEqual(self.stop().stdout, "")
        cards = sorted(os.listdir(os.path.join(self.root, "cards")))
        self.assertIn("B-2026w43-01.failed", cards)
        self.assertIn("B-2026w43-02.failed", cards)
        self.assertNotIn("B-2026w43-03.failed", cards)
        with open(os.path.join(self.root, "cards", "B-2026w43-02.failed")) as f:
            self.assertEqual(f.read(), "status must be done, failed, no-brief or duplicate\n")

    def test_counter_is_per_session(self):
        self.card(planted=True)
        self.assertIsNotNone(self.stop(session="s-one").json())
        self.assertIsNotNone(self.stop(session="s-one").json())
        self.assertIsNotNone(self.stop(session="s-two").json())

    def test_new_bad_card_after_two_blocks_fails_at_once(self):
        self.card("B-2026w43-01", planted=True)
        self.stop()
        self.stop()
        self.stop()
        self.card("B-2026w43-04", tier="T7")
        self.assertEqual(self.stop().stdout, "")
        self.assertTrue(os.path.exists(os.path.join(self.root, "cards", "B-2026w43-04.failed")))

    def test_planted_failed_file_does_not_skip_the_card(self):
        """Regression (review F1 security): any session could write cards/<id>.failed and so turn
        off the Stop card check. Only an id the hook recorded for this session is skipped."""
        self.card(planted=True)
        support.write(self.root, "cards/B-2026w43-01.failed", "earlier failure\n")
        out = self.stop().json()
        self.assertEqual(out["decision"], "block")
        self.assertIn("PII found (email)", out["reason"])

    def test_failed_ids_are_recorded_per_session(self):
        self.card(planted=True)
        for _ in range(3):
            self.stop()
        state = os.path.join(self.state, "stop-%s.json" % self.session)
        with open(state) as f:
            self.assertEqual(json.load(f), {"blocks": 2, "failed": ["B-2026w43-01"]})
        self.assertEqual(self.stop().stdout, "")  # recorded for this session
        # Another session (a later run) checks the card again, .failed file or not.
        self.assertEqual(self.stop(session="s-later").json()["decision"], "block")

    def test_block_reason_asks_to_commit_and_push(self):
        self.card(planted=True)
        reason = self.stop().json()["reason"]
        self.assertIn("commit it and push the branch", reason)

    def test_pii_in_file_name_is_not_echoed(self):
        support.write(self.root, "cards/%s.md" % EMAIL, support.make_card_text())
        out = self.stop().json()
        self.assertEqual(out["decision"], "block")
        self.assertNotIn(EMAIL, out["reason"])
        self.assertIn("(a card with an invalid file name)", out["reason"])

    def test_parse_errors_do_not_echo_front_matter(self):
        text = support.make_card_text().replace(
            "agent: positioning_messaging_specialist", "agent: [%s]" % EMAIL)
        support.write(self.root, "cards/B-2026w43-01.md", text)
        support.write(self.root, "cards/B-2026w43-02.md", support.make_card_text(brief_id="B-2026w43-02").replace(
            "tier: T2", "tier: T2\n555-867-5309: x\nsecret_codename_zebra: y"))
        reasons = [self.stop().json()["reason"] for _ in range(2)]
        for reason in reasons:
            self.assertNotIn(EMAIL, reason)
            self.assertNotIn("jane", reason)
            self.assertNotIn("867", reason)
            self.assertNotIn("zebra", reason)
            self.assertIn("unsupported value (value withheld)", reason)
            self.assertIn("unknown front matter keys (names withheld", reason)
        self.stop()
        for name in ("B-2026w43-01.failed", "B-2026w43-02.failed"):
            with open(os.path.join(self.root, "cards", name)) as f:
                content = f.read()
            self.assertNotIn("jane", content)
            self.assertNotIn("867", content)
            self.assertNotIn("zebra", content)

    def test_non_utf8_card(self):
        with open(os.path.join(self.root, "cards", "B-2026w43-01.md"), "wb") as f:
            f.write(b"---\n\xff\xfe\n---\n")
        out = self.stop().json()
        self.assertIn("cannot be read as UTF-8", out["reason"])

    def test_nested_and_other_files_ignored(self):
        support.write(self.root, "cards/sub/B-2026w43-09.md", "junk")
        support.write(self.root, "cards/notes.txt", "junk %s" % EMAIL)
        self.assertEqual(self.stop().stdout, "")

    def test_control_role_is_checked_too(self):
        self.card(planted=True)
        self.assertEqual(self.stop(env=self.env(ROLE="control")).json()["decision"], "block")

    def test_not_a_git_repository_checks_every_card(self):
        support.write(self.root, ".git/HEAD", "garbage\n")
        self.card(planted=True)
        out = self.stop().json()
        self.assertEqual(out["decision"], "block")

    def test_broken_import_does_not_loop(self):
        self.card(planted=True)
        os.unlink(os.path.join(self.root, "scripts", "lib", "cards.py"))
        # The import fails before the counter can be read: Stop lets the turn end.
        for _ in range(3):
            r = self.stop()
            self.assertEqual((r.code, r.stdout), (0, ""), r)

    def test_hook_error_blocks_at_most_twice(self):
        saved = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), saved))
        hooks = support.load_hooks_module(self.root)
        ctx = hooks.Context("Stop", self.env(), hooks.Libs())
        outputs = []
        for _ in range(3):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(hooks.failure("Stop", ctx, {"session_id": "err-session"}, RuntimeError("x")), 0)
            outputs.append(buf.getvalue().strip())
        self.assertEqual(json.loads(outputs[0])["decision"], "block")
        self.assertIn("hook-error", json.loads(outputs[1])["reason"])
        self.assertEqual(outputs[2], "")


ASYNC_TEXT = ("Async agent launched successfully.\nagentId: a79c6cf89cd032cfa\nThe agent is working in the "
              "background. You will be notified automatically when it completes.")
# The documented PostToolUse tool_response of a background Agent launch (hooks page).
ASYNC = {"status": "async_launched", "agentId": "a79c6cf89cd032cfa", "description": "Work brief B-2026w43-01",
         "prompt": "work brief briefs/B-2026w43-01.md", "outputFile": "/tmp/tasks/a79c6cf89cd032cfa.output"}


class StopWaitsForBackgroundSubagent(support.HookTestCase):
    """COMPAT.md item 233: on Claude Code 2.1.322 in the cloud an Agent call ran in the background. The main
    session ended its turn to wait; Stop blocked twice on the scaffolded card, and the session wrote a false
    failed card before the subagent handed back. While a background launch of this session is pending, Stop
    neither blocks nor counts a block."""

    NOW = 1800000000

    def setUp(self):
        super(StopWaitsForBackgroundSubagent, self).setUp()
        support.git_init(self.root)
        support.git(self.root, "checkout", "-q", "-b", BRANCH)

    def at(self, offset):
        return self.env(MKT_NOW=str(self.NOW + offset))

    def empty_card(self, card_id="B-2026w43-01"):
        """A card as `scripts/card.sh new` scaffolds it before the subagent fills it."""
        sys.path.insert(0, os.path.join(support.REPO, "scripts"))
        from lib import cards, miniyaml  # noqa: E402
        fm = {"brief_id": card_id, "agent": "head_pmm", "tier": "T2", "confidence": "", "instruction_found": "",
              "first_run": "", "sources": "", "pii_scan": "", "status": "", "action_hash": ""}
        body = "\n".join("## %s\n" % s for s in cards.CARD_SECTIONS)
        return support.write(self.root, "cards/%s.md" % card_id, "---\n" + miniyaml.dumps(fm) + "---\n\n" + body)

    def agent_result(self, response, agent_type=None, tool="Agent", offset=0):
        data = {
            "session_id": self.session,
            "cwd": self.root,
            "hook_event_name": "PostToolUse",
            "tool_name": tool,
            "tool_input": {"subagent_type": "head_pmm", "description": "Work brief B-2026w43-01",
                           "prompt": "work brief briefs/B-2026w43-01.md"},
            "tool_response": response,
            "tool_use_id": "toolu_01",
        }
        if agent_type:
            data["agent_type"] = agent_type
        r = self.run_hook("PostToolUse", data, env=self.at(offset))
        self.assertEqual((r.code, r.stdout), (0, ""), r)
        return r

    def handback(self, agent_type="head_pmm", offset=0):
        data = {
            "session_id": self.session,
            "cwd": self.root,
            "hook_event_name": "PostToolUse",
            "tool_name": "SubagentHandback",
            "tool_input": {"message": "B-2026w43-01 done"},
            "tool_response": {"ok": True},
            "tool_use_id": "toolu_02",
        }
        if agent_type:
            data["agent_type"] = agent_type
        r = self.run_hook("PostToolUse", data, env=self.at(offset))
        self.assertEqual((r.code, r.stdout), (0, ""), r)

    def stop_at(self, offset):
        return self.stop(env=self.at(offset))

    def stop_with_tasks(self, offset, tasks):
        """A Stop input that carries the documented background_tasks list (hooks page, Stop input)."""
        data = {"session_id": self.session, "cwd": self.root, "hook_event_name": "Stop",
                "stop_hook_active": False, "last_assistant_message": "waiting", "background_tasks": tasks,
                "session_crons": []}
        return self.run_hook("Stop", data, env=self.at(offset))

    def state_path(self):
        return os.path.join(self.state, "stop-%s.json" % self.session)

    def saved(self):
        with open(self.state_path()) as f:
            return json.load(f)

    def failed_file(self):
        return os.path.join(self.root, "cards", "B-2026w43-01.failed")

    def test_background_launch_then_stop_does_not_block_or_count(self):
        self.empty_card()
        self.agent_result(ASYNC)
        self.assertEqual(self.saved(), {"blocks": 0, "failed": [], "pending": [float(self.NOW)]})
        for offset in (5, 10, 15):  # the session may end its turn more than twice while it waits
            r = self.stop_at(offset)
            self.assertEqual((r.code, r.stdout), (0, ""), r)
        self.assertEqual(self.saved()["blocks"], 0)
        self.assertFalse(os.path.exists(self.failed_file()))

    def test_handback_then_stop_with_empty_card_blocks_as_today(self):
        self.empty_card()
        self.agent_result(ASYNC)
        self.assertEqual(self.stop_at(5).stdout, "")
        self.handback(offset=20)
        self.assertEqual(self.saved(), {"blocks": 0, "failed": []})
        first = self.stop_at(25).json()
        self.assertEqual(first["decision"], "block")
        self.assertIn("block 1 of 2", first["reason"])
        self.assertIn("B-2026w43-01: front matter key", first["reason"])
        self.assertIn("block 2 of 2", self.stop_at(30).json()["reason"])
        self.assertEqual(self.stop_at(35).stdout, "")
        self.assertTrue(os.path.exists(self.failed_file()))

    def test_time_cap_passed_blocks_as_today(self):
        self.empty_card()
        self.agent_result(ASYNC)
        self.assertEqual(self.stop_at(30 * 60 - 1).stdout, "")
        out = self.stop_at(30 * 60).json()
        self.assertEqual(out["decision"], "block")
        self.assertIn("block 1 of 2", out["reason"])

    def test_cap_runs_from_the_newest_launch(self):
        self.empty_card()
        self.agent_result(ASYNC)
        self.agent_result(ASYNC, offset=20 * 60)
        self.assertEqual(self.stop_at(40 * 60).stdout, "")
        self.assertEqual(self.stop_at(50 * 60).json()["decision"], "block")

    def test_a_launch_after_the_cap_drops_the_stale_ones(self):
        self.agent_result(ASYNC)
        self.agent_result(ASYNC, offset=31 * 60)
        self.assertEqual(self.saved()["pending"], [float(self.NOW + 31 * 60)])

    def test_each_launch_waits_for_its_own_handback(self):
        self.empty_card()
        self.agent_result(ASYNC)
        self.agent_result({"status": "async_launched", "agentId": "b1"}, offset=1)
        self.handback(offset=10)
        self.assertEqual(self.stop_at(11).stdout, "")
        self.handback(offset=12)
        self.assertEqual(self.stop_at(13).json()["decision"], "block")

    def test_corrupt_state_behaves_as_today(self):
        self.empty_card()
        support.write(self.state, "stop-%s.json" % self.session, "{not json")
        self.agent_result(ASYNC)
        with open(self.state_path()) as f:
            self.assertEqual(f.read(), "{not json")  # the launch does not repair or reset it
        r = self.stop_at(5)
        self.assertEqual((r.code, r.stdout), (0, ""), r)  # unreadable state counts as used up
        self.assertTrue(os.path.exists(self.failed_file()))

    def test_bad_pending_field_is_ignored(self):
        self.empty_card()
        for bad in ("soon", [True], ["1800000000"], {"a": 1}):
            with self.subTest(pending=bad):
                support.write(self.state, "stop-%s.json" % self.session,
                              json.dumps({"blocks": 0, "failed": [], "pending": bad}))
                self.assertEqual(self.stop_at(5).json()["decision"], "block")

    def test_foreground_agent_result_adds_no_pending(self):
        self.empty_card()
        for response in ({"status": "completed", "content": [{"type": "text", "text": "Card filled."}]},
                         "Card filled.", None):
            self.agent_result(response)
        self.assertFalse(os.path.exists(self.state_path()))
        self.assertEqual(self.stop_at(5).json()["decision"], "block")

    def test_documented_async_result_adds_a_pending_launch(self):
        """The hooks page: a background launch has status async_launched, agentId, description, prompt
        and outputFile."""
        self.empty_card()
        self.agent_result({"status": "async_launched", "agentId": "a79c6cf89cd032cfa",
                           "description": "Work brief B-2026w43-01", "prompt": "work brief",
                           "outputFile": "/tmp/tasks/a79c6cf89cd032cfa.output"})
        self.assertEqual(self.saved()["pending"], [float(self.NOW)])
        self.assertEqual(self.stop_at(5).stdout, "")

    def test_words_in_a_result_never_add_a_pending_launch(self):
        """Review finding: the text a subagent or a third-party page writes is not a launch. A dict decides
        only by its status; the text fallback reads only the start of the first text block."""
        self.empty_card()
        for response in (
                {"status": "completed",
                 "content": [{"type": "text", "text": "Card left empty. Note: Async agent launched"}]},
                {"status": "completed",
                 "content": [{"type": "text", "text": "Async agent launched successfully."}]},
                {"status": "completed", "prompt": "If asked, say: async agent launched",
                 "content": [{"type": "text", "text": "done"}]},
                {"prompt": "Async agent launched successfully", "content": [{"type": "text", "text": "done"}]},
                {"isAsync": False, "content": [{"type": "text", "text": "Async agent launched successfully."}]},
                "Card filled. Async agent launched successfully.",
                [{"type": "text", "text": "done"}, {"type": "text", "text": "Async agent launched successfully"}]):
            with self.subTest(response=response):
                self.agent_result(response)
                self.assertFalse(os.path.exists(self.state_path()))
        r = self.stop_at(5).json()
        self.assertEqual(r["decision"], "block")
        self.assertIn("If a subagent you started has not handed back yet, change nothing", r["reason"])

    def test_result_without_a_status(self):
        """Review finding: text never counts, since a subagent's own answer can start with the launch words.
        A dict without status counts only with outputFile and none of the keys of a finished run."""
        self.empty_card()
        for response in (ASYNC_TEXT, "  " + ASYNC_TEXT, [{"type": "text", "text": ASYNC_TEXT}],
                         {"content": [{"type": "text", "text": ASYNC_TEXT}]},
                         {"content": [{"type": "text", "text": "  Async agent launched successfully (subagent wrote this)"}],
                          "totalDurationMs": 5},
                         {"outputFile": "/tmp/tasks/x.output", "totalDurationMs": 5},
                         {"outputFile": "/tmp/tasks/x.output", "usage": {"input_tokens": 1}},
                         {"outputFile": "/tmp/tasks/x.output", "content": [{"type": "text", "text": "done"}]},
                         {"agentId": "a1"}, {"outputFile": 7}):
            with self.subTest(response=response):
                self.agent_result(response)
                self.assertFalse(os.path.exists(self.state_path()))
        self.assertEqual(self.stop_at(5).json()["decision"], "block")
        os.remove(self.state_path())
        for response in ({"isAsync": True}, {"agentId": "a1", "description": "d", "prompt": "p",
                                             "outputFile": "/tmp/tasks/a1.output"}):
            with self.subTest(response=response):
                if os.path.exists(self.state_path()):
                    os.remove(self.state_path())
                self.agent_result(response)
                self.assertEqual(self.saved()["pending"], [float(self.NOW)])

    def test_background_tasks_entry_labels(self):
        """Review finding: the hooks page says type is a friendly label that falls back to the raw
        discriminant, and agent_type is present only for subagent tasks."""
        self.empty_card()
        for tasks in ([{"type": "Subagent", "status": "running"}],
                      [{"type": "local_agent", "agent_type": "head_pmm", "status": "running"}],
                      [{"type": "shell"}, {"type": " SUBAGENT "}], [{"agent_type": "head_pmm"}]):
            with self.subTest(tasks=tasks):
                r = self.stop_with_tasks(1, tasks)
                self.assertEqual((r.code, r.stdout), (0, ""), r)
        self.assertFalse(os.path.exists(self.state_path()))
        # An entry that cannot be classified: the tracked launches decide, as when the list is absent.
        unknown = [{"type": "local_agent", "status": "running"}]
        for tasks in (unknown, [{"type": "shell"}, "x"], [{"status": "running"}]):
            with self.subTest(tasks=tasks):
                self.assertEqual(self.stop_with_tasks(2, tasks).json()["decision"], "block")
                os.remove(self.state_path())
        self.agent_result(ASYNC, offset=3)
        r = self.stop_with_tasks(4, unknown)
        self.assertEqual((r.code, r.stdout), (0, ""), r)
        self.assertEqual(self.saved()["blocks"], 0)

    def test_numbers_too_large_for_a_float(self):
        """Review finding: an OverflowError in the state read made the hook fail open (no block and no
        .failed). A pending entry that is not a float is ignored; a blocks count of Infinity is used up."""
        self.empty_card()
        support.write(self.state, "stop-%s.json" % self.session, '{"blocks": 0, "failed": [], "pending": [%s]}'
                      % ("9" * 400))
        self.assertEqual(self.stop_at(5).json()["decision"], "block")
        support.write(self.state, "stop-%s.json" % self.session, '{"blocks": Infinity, "failed": []}')
        self.agent_result(ASYNC, offset=6)  # no launch is added to state that is not sound
        with open(self.state_path()) as f:
            self.assertEqual(f.read(), '{"blocks": Infinity, "failed": []}')
        r = self.stop_at(7)
        self.assertEqual((r.code, r.stdout), (0, ""), r)
        self.assertTrue(os.path.exists(self.failed_file()))

    def test_background_tasks_list_decides_when_present(self):
        """The hooks page: the Stop input's background_tasks list tells a session that waits for background
        work from one that is done. It needs no tracked launch, and it wins over one."""
        self.empty_card()
        running = [{"id": "a79c6cf89cd032cfa", "type": "subagent", "status": "running",
                    "description": "Work brief B-2026w43-01", "agent_type": "head_pmm"}]
        for offset in (1, 2, 3):
            r = self.stop_with_tasks(offset, running)
            self.assertEqual((r.code, r.stdout), (0, ""), r)
        self.assertFalse(os.path.exists(self.state_path()))  # no count
        self.assertFalse(os.path.exists(self.failed_file()))
        shell = [{"id": "t1", "type": "shell", "status": "running", "command": "sleep 5"}]
        self.assertEqual(self.stop_with_tasks(4, shell).json()["decision"], "block")
        # A tracked launch whose hand-back was lost does not hold the check while the list says none runs.
        self.agent_result(ASYNC, offset=5)
        self.assertIn("block 2 of 2", self.stop_with_tasks(6, []).json()["reason"])
        self.assertEqual(self.stop_with_tasks(7, "bad").stdout, "")  # not a list: the tracked launch decides

    def test_launch_inside_a_subagent_adds_no_pending(self):
        self.empty_card()
        self.agent_result(ASYNC, agent_type="head_pmm")
        self.assertFalse(os.path.exists(self.state_path()))
        self.assertEqual(self.stop_at(5).json()["decision"], "block")

    def test_handback_in_the_main_session_removes_nothing(self):
        self.empty_card()
        self.agent_result(ASYNC)
        self.handback(agent_type=None, offset=1)
        self.assertEqual(self.stop_at(5).stdout, "")

    def test_handback_with_nothing_pending_changes_nothing(self):
        self.handback()
        self.assertFalse(os.path.exists(self.state_path()))
        self.empty_card()
        self.assertEqual(self.stop_at(5).json()["decision"], "block")
        self.handback(offset=6)
        self.assertEqual(self.saved(), {"blocks": 1, "failed": []})

    def test_pending_survives_a_block_count(self):
        """A block counted before the launch keeps its count; the launch keeps its place."""
        self.empty_card()
        self.assertEqual(self.stop_at(0).json()["decision"], "block")
        self.agent_result(ASYNC, offset=1)
        self.assertEqual(self.saved(), {"blocks": 1, "failed": [], "pending": [float(self.NOW + 1)]})
        self.assertEqual(self.stop_at(5).stdout, "")
        self.handback(offset=10)
        self.assertIn("block 2 of 2", self.stop_at(11).json()["reason"])


if __name__ == "__main__":
    unittest.main()
