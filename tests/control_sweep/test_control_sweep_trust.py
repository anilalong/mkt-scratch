"""scripts/control/trust_apply.py: the merged-PR guards, the proposals block, and the
re-validation of every promotion against the ladder and the current control/trust.yaml (two-level
jumps, unknown agents, controls and stale proposals refused; one level written; reruns safe)."""

import json
import os
import subprocess
import sys
import unittest

from tests.control_lib.fakes import FakeGh
from tests.control_sweep.support import R, ROOT, state_files, trust_with

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import ladder, trust_apply  # noqa: E402

SCRIPT = os.path.join(ROOT, "scripts", "control", "trust_apply.py")
BRANCH = "control/scorecard/2026-10-23"
PATH = "ledger/scorecards/2026-10-23.md"
MERGE = "d" * 40
OWNER = "owner-anil"
BOT = "mkt-control[bot]"
MACHINE = "anilalong-mkt-bot"   # MKT_BOT_LOGIN: required, no default

GOOD = {"agent": "content_writer", "from": "L0", "to": "L1", "score": 84.5, "first_pass_streak": 12,
        "first_pass_streak_days": 22.0, "breaches": 0, "evidence": "12 first-pass outputs over 22 days."}
L2_OK = {"days_at_level": 40, "unedited_share": 0.9, "t2_merged": 6, "forecast_error": 0.1, "breaches": 0}


def scorecard_text(promotions):
    return "# Scorecard 2026-w43\n\nText.\n\n## Proposals block\n\n" + \
        trust_apply.render_proposals("2026-w43", promotions, [], [])


def pr(**over):
    data = {"number": 77, "merged": True, "merged_at": "2026-10-23T18:00:00Z", "merge_commit_sha": MERGE,
            "base": {"ref": "main"}, "head": {"ref": BRANCH}, "labels": [{"name": "promotion"}],
            "user": {"login": BOT}, "merged_by": {"login": OWNER}}
    data.update(over)
    return data


FILES = [{"filename": PATH, "status": "added"}]
COMMITS = [{"author": {"login": BOT}}, {"author": {"login": OWNER}}]


def trust():
    return trust_with(levels={"seo_strategist": "L1", "head_pmm": "L2"})


def routes(pr_body=None, files=None, commits=None):
    return [
        {"method": "GET", "path": R + "/pulls/77", "body": pr_body or pr()},
        {"method": "GET", "path": R + "/pulls/77/files", "pages": [files if files is not None else FILES]},
        {"method": "GET", "path": R + "/pulls/77/commits", "pages": [commits if commits is not None else COMMITS]},
    ]


def gh_files(text):
    files = state_files(trust=trust())
    files[MERGE + ":" + PATH] = {"content": text, "sha": "f1"}
    return files


class GuardTest(unittest.TestCase):
    CASES = [
        ("not merged", dict(merged=False), None, None, None, "not merged"),
        ("into another branch", dict(base={"ref": "dev"}), None, None, None, "does not target main"),
        ("no label", dict(labels=[{"name": "T2"}]), None, None, None, "label promotion"),
        ("doer branch", dict(head={"ref": "claude/make/2026-10-23/x"}), None, None, None, "control/scorecard"),
        ("GITHUB_TOKEN author", dict(user={"login": "github-actions[bot]"}), None, None, None, "mkt-control App"),
        ("doer author", dict(user={"login": "mkt-bot"}), None, None, None, "mkt-control App"),
        ("merged by someone else", dict(merged_by={"login": "mkt-bot"}), None, None, None, "merged by the owner"),
        ("two files", {}, FILES + [{"filename": "README.md", "status": "modified"}], None, None, "exactly one file"),
        ("wrong path", {}, [{"filename": "ledger/usage.md", "status": "modified"}], None, None, "exactly one file"),
        ("removed", {}, [{"filename": PATH, "status": "removed"}], None, None, "added or modified"),
        ("foreign commit", {}, None, [{"author": {"login": "mkt-bot"}}], None, "authored by someone other"),
        ("unlinked commit", {}, None, [{"author": None}], None, "authored by someone other"),
        ("named App mismatch", {}, None, None, "other-app[bot]", "mkt-control App"),
    ]

    def test_guards(self):
        for name, over, files, commits, control_bot, frag in self.CASES:
            with self.subTest(case=name):
                with self.assertRaises(trust_apply.Refused) as cm:
                    trust_apply.check_pull_request(pr(**over), files if files is not None else FILES,
                                                   commits if commits is not None else COMMITS, OWNER, control_bot)
                self.assertIn(frag, str(cm.exception))

    def test_passes(self):
        self.assertEqual(trust_apply.check_pull_request(pr(), FILES, COMMITS, OWNER, BOT), PATH)
        # Without MKT_OWNER_LOGIN a person (not a bot, not the machine account) must merge.
        self.assertEqual(trust_apply.check_pull_request(pr(), FILES, [{"author": {"login": BOT}}], None, None,
                                                        MACHINE), PATH)
        with self.assertRaises(trust_apply.Refused):
            trust_apply.check_pull_request(pr(merged_by={"login": MACHINE}), FILES, COMMITS, None, None, MACHINE)
        with self.assertRaises(trust_apply.Refused):
            trust_apply.check_pull_request(pr(merged_by={"login": "renovate[bot]"}), FILES, COMMITS, None, None,
                                           MACHINE)


class BlockTest(unittest.TestCase):
    def test_round_trip(self):
        text = scorecard_text([GOOD])
        block = trust_apply.parse_proposals(text)
        self.assertEqual(block["promotions"][0]["agent"], "content_writer")
        self.assertEqual(block["promotions"][0]["score"], "84.5")

    def test_bad_blocks(self):
        good = scorecard_text([GOOD])
        cases = {
            "no marker": good.replace(trust_apply.PROPOSALS_MARKER, "<!-- other -->"),
            "two markers": good + "\n" + trust_apply.PROPOSALS_MARKER + "\n```yaml\nweek: x\n```\n",
            "no fence": good.replace("```yaml", "yaml"),
            "unclosed": good.rstrip("\n").rsplit("```", 1)[0],
            "bad yaml": good.replace("week: 2026-w43", "week: [unclosed"),
            "not a list": good.replace("retirements: []", "retirements: soon"),
        }
        for name, text in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(trust_apply.Refused):
                    trust_apply.parse_proposals(text)


class RevalidationTest(unittest.TestCase):
    def test_rejections(self):
        t = ladder.parse_trust(trust())
        proposals = {"promotions": [
            dict(GOOD),
            dict(GOOD, agent="seo_strategist", **{"from": "L0", "to": "L2"}),
            dict(GOOD, agent="positioning_messaging_specialist", to="L2"),
            dict(GOOD, agent="growth_hacker"),
            dict(GOOD, agent="claims_fact_checker", **{"from": "L2", "to": "L3"}),
            dict(GOOD, agent="head_pmm", **dict(L2_OK, **{"from": "L1", "to": "L2"})),
            dict(GOOD, agent="seo_strategist", **dict(L2_OK, **{"from": "L1", "to": "L2", "forecast_error": ""})),
            dict(GOOD, agent="content_writer"),
            dict(GOOD, agent="customer_research_specialist", first_pass_streak=9),
        ]}
        res = trust_apply.apply_promotions(proposals, t, 77, "2026-10-23T18:00:00Z", write=False)
        got = [(r["agent"], r["applied"], r["note"].split(":")[0] if not r["applied"] else "") for r in res]
        self.assertEqual([g[:2] for g in got], [
            ("content_writer", True), ("seo_strategist", False), ("positioning_messaging_specialist", False),
            ("growth_hacker", False), ("claims_fact_checker", False), ("head_pmm", False),
            ("seo_strategist", False), ("content_writer", False), ("customer_research_specialist", False)])
        notes = [r["note"] for r in res]
        self.assertIn("level changed since the proposal", notes[1])
        self.assertIn("more than one level", notes[2])
        self.assertIn("not an agent", notes[3])
        self.assertIn("controls stay at L3", notes[4])
        self.assertIn("level changed since the proposal", notes[5])   # head_pmm is L2 already
        self.assertIn("listed twice", notes[6])
        self.assertIn("listed twice", notes[7])
        self.assertIn("streak 9", notes[8])
        # trust is not touched with write=False.
        self.assertEqual(t["content_writer"]["level"], "L0")


class RunTest(unittest.TestCase):
    def run_trust(self, fake, **kw):
        with fake.patched():
            return trust_apply.run(77, owner=OWNER, control_bot=BOT, slug="acme/mkt", **kw)

    def test_writes_one_level_and_refuses_the_rest(self):
        text = scorecard_text([GOOD, dict(GOOD, agent="seo_strategist", **{"from": "L1", "to": "L3"}),
                               dict(GOOD, agent="budget_controller", **{"from": "L3", "to": "L3"})])
        with FakeGh(routes(), gh_files(text)) as fake:
            code, summary = self.run_trust(fake)
            levels = ladder.parse_trust(fake.file("control-state:control/trust.yaml"))
            rows = ladder.parse_ledger(fake.file("control-state:control/ledger/controls.md"))
            commits = [c["message"] for c in fake.state()["commits"]]
        self.assertEqual(code, 1)
        self.assertEqual(levels["content_writer"]["level"], "L1")
        self.assertEqual(levels["seo_strategist"]["level"], "L1")
        self.assertEqual(levels["budget_controller"]["level"], "L3")
        self.assertEqual([(r["event"], r["subject"], r["from"], r["to"], r["pr"], r["time"]) for r in rows],
                         [("promotion", "content_writer", "L0", "L1", 77, "2026-10-23T18:00:00Z")])
        self.assertTrue(all(m.startswith("trust: ") for m in commits))
        self.assertEqual([p["applied"] for p in summary["promotions"]], [True, False, False])

    def test_clean_run_and_rerun(self):
        text = scorecard_text([GOOD])
        with FakeGh(routes(), gh_files(text)) as fake:
            code, summary = self.run_trust(fake)
            self.assertEqual(code, 0, summary)
            n = len(fake.state()["commits"])
            code, summary = self.run_trust(fake)
            self.assertEqual(len(fake.state()["commits"]), n)
        self.assertEqual(code, 0, summary)
        self.assertEqual(summary["promotions"][0]["note"], "already applied in this run")

    def test_promotion_by_hand_meanwhile_is_refused(self):
        text = scorecard_text([GOOD])
        files = gh_files(text)
        files["control-state:control/trust.yaml"]["content"] = trust_with(levels={"content_writer": "L1"})
        with FakeGh(routes(), files) as fake:
            code, summary = self.run_trust(fake)
            self.assertEqual(fake.state()["commits"], [])
        self.assertEqual(code, 1)
        self.assertIn("is at L1, not L0", summary["promotions"][0]["note"])

    def test_cli(self):
        text = scorecard_text([GOOD])
        with FakeGh(routes(), gh_files(text)) as fake:
            env = fake.env(MKT_OWNER_LOGIN=OWNER, MKT_CONTROL_BOT_LOGIN=BOT, MKT_BOT_LOGIN=MACHINE)
            p = subprocess.run([sys.executable, SCRIPT, "--pr", "77"], env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE)
            self.assertEqual(p.returncode, 0, p.stderr.decode())
            self.assertEqual(json.loads(p.stdout.decode())["promotions"][0]["applied"], True)
        with FakeGh(routes(pr_body=pr(merged_by={"login": "someone"})), gh_files(text)) as fake:
            env = fake.env(MKT_OWNER_LOGIN=OWNER, MKT_BOT_LOGIN=MACHINE)
            p = subprocess.run([sys.executable, SCRIPT, "--pr", "77"], env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE)
            self.assertEqual(p.returncode, 1)
            self.assertIn("refused", p.stderr.decode())
            self.assertEqual(fake.state()["commits"], [])
        p = subprocess.run([sys.executable, SCRIPT, "--pr", "x"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, 2)


if __name__ == "__main__":
    unittest.main()
