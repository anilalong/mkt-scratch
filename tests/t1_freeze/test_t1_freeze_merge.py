"""t1_merge.py: the mkt-control merge of a gated T1 pull request, and every refusal path. It
merges only when control/check and gate/t1 are both success on the head and every rule still
holds; anything else refuses and sends no merge."""

import json
import os
import subprocess
import unittest

from tests.control_lib.fakes import FakeGh
from tests.t1_freeze import support as s

from control import t1_merge  # noqa: E402

SHA = "a" * 40
R = s.R
GREEN = [s.status("gate/t1", "success", "pass 9/10 by head_pmm #7"),
         s.status("gate/t1", "pending", "gate review by head_pmm running"),
         s.status("control/check", "success", "pass: 2 controls, tier T2")]
SCRIPT = os.path.join(s.ROOT, "scripts", "control", "t1_merge.py")


def files_store(card=None, action=s.ACTION_TEXT, **cs):
    cs.setdefault("controls", s.controls_ledger(s.gate_line(pr=7, head=SHA)))
    files = s.control_state(**cs)
    files["%s:%s" % (SHA, s.CARD)] = {"content": card if card is not None else s.card(), "sha": "c1"}
    files["%s:%s" % (SHA, s.ACTION)] = {"content": action, "sha": "a1"}
    return files


def routes(pr=None, statuses=None, files=None, merge_status=200):
    return [
        {"method": "GET", "path": R + "/pulls/7", "body": pr or s.pr_json(head_sha=SHA)},
        {"method": "GET", "path": R + "/commits/%s/statuses" % SHA, "pages": [statuses if statuses is not None else GREEN]},
        {"method": "GET", "path": R + "/pulls/7/files", "pages": [files if files is not None else s.pr_files()]},
        {"method": "PUT", "path": R + "/pulls/7/merge", "status": merge_status,
         "body": {"merged": True, "sha": "m" * 40} if merge_status == 200 else {"message": "Not mergeable"}},
    ]


class MergeTest(unittest.TestCase):
    def merge(self, fake, lane_vars=None, dry_run=False, enabled="true"):
        with s.no_session(MKT_CONTROL_ENABLED=enabled), fake.patched():
            return t1_merge.merge(7, SHA, json.dumps(lane_vars if lane_vars is not None else s.ON_VARS), dry_run)

    def merges(self, fake):
        return fake.calls_to("PUT", R + "/pulls/7/merge")

    def test_merges_at_the_gated_head(self):
        with FakeGh(routes(), files_store()) as fake:
            res = self.merge(fake)
            self.assertEqual(res["merged"], True)
            self.assertEqual((res["lane"], res["agent"], res["action_id"], res["score"]),
                             (s.LANE, s.AGENT, s.BRIEF, 9))
            put = self.merges(fake)
            self.assertEqual(len(put), 1)
            self.assertEqual(put[0]["body"]["sha"], SHA, "GitHub refuses the merge when the head moved")
            self.assertEqual(put[0]["body"]["merge_method"], "merge")
            self.assertNotIn("PUT", [c["method"] for c in fake.calls() if "/contents/" in c["path"]],
                             "the merge writes nothing on control-state")

    def test_dry_run_merges_nothing(self):
        with FakeGh(routes(), files_store()) as fake:
            res = self.merge(fake, dry_run=True)
            self.assertFalse(res["merged"])
            self.assertEqual(self.merges(fake), [])

    def assertRefused(self, fake, word, **kw):
        with self.assertRaises(t1_merge.MergeRefused) as cm:
            self.merge(fake, **kw)
        self.assertIn(word, str(cm.exception))
        self.assertEqual(self.merges(fake), [], "a refusal sends no merge")

    def test_switches(self):
        with FakeGh(routes(), files_store()) as fake:
            self.assertRefused(fake, "switch", enabled="TRUE")
            self.assertRefused(fake, "t1-off", lane_vars=dict(s.ON_VARS, MKT_LANE_DRYRUN_NOOP_T1="false"))
            self.assertRefused(fake, "lane-closed", lane_vars={"MKT_LANE_DRYRUN_NOOP_T1": "true"})
            self.assertRefused(fake, "lane-closed", lane_vars={})

    def test_statuses_must_both_be_success_by_the_app(self):
        cases = {
            "control-check": [s.status("gate/t1", "success", "pass 9/10 by head_pmm #7"),
                              s.status("control/check", "failure")],
            "control-check ": [s.status("gate/t1", "success", "pass 9/10 by head_pmm #7")],
            "gate": [s.status("gate/t1", "failure", "below 8: 5/10 by head_pmm #7"),
                     s.status("control/check", "success")],
            "gate ": [s.status("gate/t1", "pending", "gate review by head_pmm running"),
                      s.status("control/check", "success")],
            "gate  ": [s.status("gate/t1", "success", "pass 9/10 by head_pmm #7", creator="mkt-bot"),
                       s.status("control/check", "success")],
            "gate   ": [s.status("gate/t1", "success", "pass 7/10 by head_pmm #7"),
                        s.status("control/check", "success")],
            "control-check  ": [s.status("gate/t1", "success", "pass 9/10 by head_pmm #7"),
                                s.status("control/check", "success", creator="mkt-bot")],
            # F4: any workflow's GITHUB_TOKEN posts as github-actions[bot].
            "gate    ": [s.status("gate/t1", "success", "pass 10/10 by head_pmm #7", creator=s.BOT),
                         s.status("control/check", "success")],
            "control-check   ": [s.status("gate/t1", "success", "pass 9/10 by head_pmm #7"),
                                 s.status("control/check", "success", creator=s.BOT)],
            # F8: a pass posted for another pull request with the same head.
            "gate     ": [s.status("gate/t1", "success", "pass 9/10 by head_pmm #8"),
                          s.status("control/check", "success")],
            # The same for the App's control/check (it names its pull request since the main copy).
            "control-check    ": [s.status("gate/t1", "success", "pass 9/10 by head_pmm #7"),
                                  s.status("control/check", "success", pr=8)],
        }
        for word, statuses in cases.items():
            with self.subTest(case=statuses), FakeGh(routes(statuses=statuses), files_store()) as fake:
                self.assertRefused(fake, word.strip())

    def test_the_forged_statuses_of_the_review_are_refused(self):
        # The review's repro: "pass 10/10" and control/check success, both by github-actions[bot],
        # target_url a run of another workflow. Nothing merges.
        forged = s.status("gate/t1", "success", "pass 10/10 by head_pmm", creator=s.BOT)
        forged["target_url"] = "https://github.com/acme/mkt/actions/runs/999"
        statuses = [forged, s.status("control/check", "success", "pass: 2 controls, tier T2", creator=s.BOT)]
        with FakeGh(routes(statuses=statuses), files_store()) as fake:
            self.assertRefused(fake, "control-check")

    def test_without_the_app_login_nothing_merges(self):
        for bot in ("", s.BOT):
            with self.subTest(bot=bot), FakeGh(routes(), files_store()) as fake:
                with s.no_session(MKT_CONTROL_ENABLED="true", MKT_CONTROL_BOT_LOGIN=bot), fake.patched():
                    with self.assertRaises(t1_merge.MergeRefused) as cm:
                        t1_merge.merge(7, SHA, json.dumps(s.ON_VARS))
                self.assertIn("no-control-bot", str(cm.exception))
                self.assertEqual(self.merges(fake), [])

    def test_the_gate_ledger_must_hold_the_pass_as_the_newest_review(self):
        cases = {
            "nothing in the ledger": s.controls_ledger(),
            "a newer review below 8": s.controls_ledger(s.gate_line(pr=7, head=SHA), s.gate_line(
                pr=7, head=SHA, result="below 8: 4/10 by head_pmm", at="2026-10-20T08:58:00Z")),
            "the pass of another head": s.controls_ledger(s.gate_line(pr=7, head="b" * 40)),
            "reviewed on another pull request since": s.controls_ledger(s.gate_line(pr=7, head=SHA),
                                                                         s.gate_line(pr=9, head=SHA)),
        }
        for name, ledger in cases.items():
            with self.subTest(case=name), FakeGh(routes(), files_store(controls=ledger)) as fake:
                self.assertRefused(fake, "gate: the newest review")

    def test_the_pull_request(self):
        cases = {
            "head": s.pr_json(head_sha="b" * 40),
            "fork-pr": s.pr_json(head_sha=SHA, repo="someone/fork"),
            "not-agent-branch": s.pr_json(head_sha=SHA, ref="feature/x"),
            "unknown-lane": s.pr_json(head_sha=SHA, base="live/nope"),
            "pr: not open": s.pr_json(head_sha=SHA, state="closed"),
            "draft": s.pr_json(head_sha=SHA, draft=True),
            "merged at another head": s.pr_json(head_sha="b" * 40, merged=True),
        }
        for word, pr in cases.items():
            with self.subTest(case=word), FakeGh(routes(pr=pr), files_store()) as fake:
                self.assertRefused(fake, word)

    def test_already_merged_at_this_head_is_done(self):
        pr = s.pr_json(head_sha=SHA, merged=True, state="closed")
        pr["merge_commit_sha"] = "m" * 40
        with FakeGh(routes(pr=pr), files_store()) as fake:
            res = self.merge(fake)
            self.assertTrue(res["already"])
            self.assertEqual(self.merges(fake), [])

    def test_the_files(self):
        cases = {
            "t1-action": s.pr_files(s.ACTION, "actions/B-2026w43-03.json", s.CARD),
            "t1-action ": s.pr_files(s.CARD, "drafts/post.md"),
            "t1-action  ": s.pr_files(s.ACTION, s.CARD, **{s.ACTION: "modified"}),
            "card-invalid": s.pr_files(s.ACTION, "drafts/post.md"),
            "t1-scope": s.pr_files(s.ACTION, s.CARD, "memory/01-product-facts.md"),
            "t1-scope ": s.pr_files(s.ACTION, s.CARD, "drafts/old.md", **{"drafts/old.md": "removed"}),
            "instruction-found": s.pr_files(s.ACTION, s.CARD, "inputs/untrusted/2026-10-20/a.txt.flag"),
        }
        for word, files in cases.items():
            with self.subTest(case=word), FakeGh(routes(files=files), files_store()) as fake:
                self.assertRefused(fake, word.strip())

    def test_the_card_at_the_head(self):
        for word, card in (("card-tier", s.card(tier="T2")), ("card-invalid", s.card(action_text="{}\n")),
                           ("card-tier", s.card(status="failed"))):
            with self.subTest(case=word), FakeGh(routes(), files_store(card=card)) as fake:
                self.assertRefused(fake, word)
        with FakeGh(routes(), files_store(action='{"other": 1}\n')) as fake:
            self.assertRefused(fake, "card-invalid")

    def test_the_router_must_keep_the_action_at_t1(self):
        with FakeGh(routes(), files_store(card=s.card(confidence="0.5"))) as fake:
            self.assertRefused(fake, "tier-above-t1")
        files = s.pr_files(s.ACTION, s.CARD, "inputs/untrusted/2026-10-20/a.txt")
        with FakeGh(routes(files=files), files_store()) as fake:
            self.assertRefused(fake, "tier-above-t1")

    def test_control_state(self):
        cases = {
            "pause-72h": dict(state=s.state_text(pause_72h=True)),
            "killed": dict(kill=s.kill_text([{"scope": "lane", "target": "dryrun-noop"}])),
            "killed ": dict(kill=s.kill_text([{"scope": "agent", "target": s.AGENT}])),
            "frozen": dict(state=s.state_text(freezes=[{"scope": "agent", "target": s.AGENT}])),
            "not-l2": dict(trust=s.eligible_trust(level="L1")),
            "not-l2 ": dict(trust=s.eligible_trust(lanes="")),
            "control-state": dict(kill="rows: [\n"),
        }
        for word, cs in cases.items():
            with self.subTest(case=word), FakeGh(routes(), files_store(**cs)) as fake:
                self.assertRefused(fake, word.strip())

    def test_the_lane_registry(self):
        # The card names an agent that policy/lanes.yaml does not list for dryrun:noop.
        other = s.off_lane_agent()
        trust = s.eligible_trust(extra={other: {"level": "L2", "lanes": "dryrun:noop=L2"}})
        with FakeGh(routes(), files_store(card=s.card(agent=other), trust=trust)) as fake:
            self.assertRefused(fake, "agent-not-on-lane")
        # A WL lane of the design that policy/lanes.yaml does not register has no ship workflow.
        base = "live/" + s.unregistered_wl_lane().replace(":", "-")
        with FakeGh(routes(pr=s.pr_json(head_sha=SHA, base=base)), files_store()) as fake:
            self.assertRefused(fake, "lane-not-registered")

    def test_github_refusing_the_merge_is_a_refusal(self):
        for status in (405, 409):
            with self.subTest(status=status), FakeGh(routes(merge_status=status), files_store()) as fake:
                with s.no_session(MKT_CONTROL_ENABLED="true"), fake.patched():
                    with self.assertRaises(t1_merge.MergeRefused):
                        t1_merge.merge(7, SHA, json.dumps(s.ON_VARS))

    def test_cli_exit_codes(self):
        with FakeGh(routes(), files_store()) as fake:
            env = s.clean_env(**fake.vars())
            env.update(MKT_CONTROL_ENABLED="true", LANE_VARS=json.dumps(s.ON_VARS))
            p = subprocess.run(["python3", SCRIPT, "run", "--pr", "7", "--head-sha", SHA], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue(json.loads(p.stdout)["merged"])
            p = subprocess.run(["python3", SCRIPT, "run", "--pr", "7", "--head-sha", SHA],
                               env=dict(env, LANE_VARS=json.dumps({"MKT_LANE_DRYRUN_NOOP_ENABLED": "true"})),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(p.returncode, 1)
            self.assertIn("t1-off", json.loads(p.stdout)["refused"])
            p = subprocess.run(["python3", SCRIPT, "run", "--pr", "7", "--head-sha", SHA],
                               env=dict(env, ROLE="doer"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True)
            self.assertEqual(p.returncode, 1, "a session never merges")
            self.assertEqual(len(self.merges(fake)), 1)


if __name__ == "__main__":
    unittest.main()
