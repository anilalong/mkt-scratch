"""scripts/scorecard.py end to end: the real scorecard.yml run by the local Actions runner
(tests/integration/actions_runner.py) against a local origin, the fake gh and a fake claude.

collect gathers the week (cards merged on main, pull requests, the ledger, control/check
statuses, the sweep history of control-state), scorecard.py computes the scores and the
sample, the fake agent_evaluator judges the sample, and publish records both, flags a
mismatch, holds a promotion on it, writes the score demotion with the App token and opens the
scorecard pull request. Also the compute CLI on its own."""

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.control_lib.fakes import FakeGh
from tests.control_sweep.support import closed_prs_path, open_prs_path, trust_with
from tests.integration.actions_runner import APP_TOKEN, Runner
from tests.integration.test_integration_control_flow import (APP_BOT, LEDGER, ON, OWNER, R, TRUST, FlowCase,
                                                             Origin, calls, control_state, iso, memory_routes,
                                                             utc_now)
from tests.scorecard_py import support as S

from control import ladder, trust_apply  # noqa: E402
import scorecard  # noqa: E402

SCRIPT = os.path.join(S.ROOT, "scripts", "scorecard.py")
AGENT_FILE = "---\nname: %s\ndescription: %s agent\n---\n\nROLE: %s\n"


def control_state_history(origin, tmp, times):
    """Push a control-state branch to the origin whose control/state.json commits carry the sweep
    watermark message at the given times, plus one heartbeat commit that must be ignored."""
    d = os.path.join(tmp, "control-state-work")
    os.makedirs(os.path.join(d, "control"))
    origin.git(["init", "-q"], cwd=d)
    entries = [(t, "control-sweep: state.json sweep watermark") for t in times]
    entries.append((times[0] + datetime.timedelta(hours=2), "heartbeat: state.json runs"))
    for i, (t, msg) in enumerate(sorted(entries)):
        with open(os.path.join(d, "control", "state.json"), "w") as f:
            json.dump({"sweep": {"scanned_at": iso(t)}, "n": i}, f)
        origin.git(["add", "-A"], cwd=d)
        origin.git(["commit", "-q", "-m", msg], cwd=d, when=iso(t))
    origin.git(["push", "-q", origin.bare, "HEAD:refs/heads/control-state"], cwd=d)


class ScorecardFlowTest(FlowCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-flow-scorecard-py-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.now = utc_now()
        start = self.now - datetime.timedelta(days=60)
        deadline = (self.now + datetime.timedelta(days=7)).date().isoformat()
        files = {}
        for a in ("content_writer", "seo_strategist"):
            files[".claude/agents/%s.md" % a] = AGENT_FILE % (a, a, a)
        cw = ["B-2026w40-%02d" % (i + 1) for i in range(12)]
        seo = ["B-2026w41-01", "B-2026w41-02"]
        for bid in cw:
            files["briefs/%s.md" % bid] = S.brief_text(bid, deadline=deadline,
                                                       metric_target_mde="baseline 10%, target 12%, sample 1,000, A/B")
        for bid in seo:
            files["briefs/%s.md" % bid] = S.brief_text(bid, owner="seo_strategist", deadline=deadline)
        self.origin = Origin(self.tmp, iso(start), files)
        self.main = self.origin.sha("main")
        self.prs, merges, self.heads = [], [], {}

        def pr(n, agent, bid, merged, text):
            branch = "claude/make/%s/%s" % ((merged - datetime.timedelta(days=1)).date().isoformat(), bid)
            head = self.origin.pull_request(n, branch, {"cards/%s.md" % bid: text, "drafts/x%d.md" % n: "draft\n"},
                                            when=iso(merged - datetime.timedelta(hours=3)))
            self.heads[n] = head
            self.prs.append({"number": n, "head": {"ref": branch, "sha": head}, "base": {"ref": "main", "sha": self.main},
                             "labels": [{"name": "T2"}], "created_at": iso(merged - datetime.timedelta(days=1)),
                             "updated_at": iso(merged), "merged_at": iso(merged), "closed_at": iso(merged)})

        # content_writer: 12 first-pass outputs over 22 days; the last three reached main this week.
        for i, bid in enumerate(cw):
            merged = self.now - datetime.timedelta(days=24) + datetime.timedelta(days=2 * i)
            text = S.card_text(bid, metric_before_after="baseline 10%, result 12%, forecast 12%, n=1,200")
            pr(101 + i, "content_writer", bid, merged, text)
            if i >= 9:
                merges.append((merged, {"cards/%s.md" % bid: text}))
        # seo_strategist at L1: one output blocked by claims_fact_checker (an unapproved claim),
        # one clean. Their cards stay off main, so the sample holds content_writer's outputs only.
        for j, bid in enumerate(seo):
            merged = self.now - datetime.timedelta(days=3 - 2 * j)
            pr(201 + j, "seo_strategist", bid, merged, S.card_text(bid, agent="seo_strategist",
                                                                  next_action="iterate, owner seo_strategist"))
        for when, change in sorted(merges, key=lambda m: m[0]):
            self.origin.commit_main(change, iso(when))
        # The daily sweep applied in full each day at 07:27 UTC.
        times = []
        day = (self.now - datetime.timedelta(days=8)).date()
        while day <= self.now.date():
            t = datetime.datetime(day.year, day.month, day.day, 7, 27, tzinfo=datetime.timezone.utc)
            if t < self.now:
                times.append(t)
            day += datetime.timedelta(days=1)
        control_state_history(self.origin, self.tmp, times)

    def routes(self):
        routes = [{"method": "GET", "path": closed_prs_path(1),
                   "body": sorted(self.prs, key=lambda p: p["updated_at"], reverse=True)},
                  {"method": "GET", "path": open_prs_path(), "pages": [[]]}]
        for p in self.prs:
            merged = ladder.parse_time(p["merged_at"])
            items = [{"context": "control/check", "state": "pending", "created_at": iso(merged - datetime.timedelta(hours=2.9))}]
            if p["number"] == 201:
                items.append({"context": "control/check", "state": "failure",
                              "created_at": iso(merged - datetime.timedelta(hours=2.5))})
            items.append({"context": "control/check", "state": "success",
                          "created_at": iso(merged - datetime.timedelta(hours=1.5))})
            routes.append({"method": "GET", "path": "%s/commits/%s/statuses" % (R, p["head"]["sha"]),
                           "pages": [list(reversed(items))]})
        routes += [
            {"method": "GET", "path": R + "/git/ref/heads/main", "body": {"object": {"sha": self.main}}},
            {"method": "POST", "path": R + "/git/refs", "status": 201, "body": {"ref": "refs/heads/control/scorecard"}},
            {"method": "POST", "path": R + "/pulls", "status": 201,
             "body": {"number": 77, "html_url": "https://github.com/acme/mkt/pull/77"}},
            {"method": "POST", "path": R + "/issues/77/labels", "body": [{"name": "promotion"}]},
            {"method": "GET", "path": R + "/pulls", "pages": [[]]},
        ]
        return routes + memory_routes()

    def files(self):
        files = control_state()
        files[TRUST] = {"content": trust_with(
            levels={"seo_strategist": "L1"},
            first_wake={"content_writer": (self.now - datetime.timedelta(days=30)).date().isoformat(),
                        "seo_strategist": (self.now - datetime.timedelta(days=40)).date().isoformat()}), "sha": "t0"}
        lines = []
        for p in sorted(self.prs, key=lambda x: x["merged_at"]):
            n = p["number"]
            if n == 201:
                lines.append("| %s | 201 | claims_fact_checker | block |  | rules: unapproved-claim; head %s |" % (
                    iso(ladder.parse_time(p["merged_at"]) - datetime.timedelta(hours=2.5)), self.heads[201][:7]))
            lines.append("| %s | %d | control-check | merged | false | 1 commit, 0 not by mkt-bot |" % (p["merged_at"], n))
        files[LEDGER] = {"content": files[LEDGER]["content"] + "\n".join(lines) + "\n", "sha": "l0"}
        return files

    seen = None

    @classmethod
    def judge(cls, agree):
        def model(name, ws):
            if name != "scorecard":
                return None
            # Regression (review F06): the model job's workspace holds the prompt values only, so
            # the fake evaluator judges without the computed values, as the real one must.
            cls.seen = sorted(os.listdir(os.path.join(ws, ".mkt")))
            with open(os.path.join(ws, ".mkt", "scorecard-prompt", "vars.json"), encoding="utf-8") as f:
                v = json.load(f)
            return {"week": v["run"]["week"],
                    "accuracy": [{"card": s["card"], "agent": s["agent"], "score": 100 if agree else 0,
                                  "note": "No violation found in the shipped files." if agree else
                                          "drafts/x110.md line 1 states a number with no source."}
                                 for s in v["sample"]]}
        return model

    def run_flow(self, agree=True, model=None):
        variables = dict(ON, MKT_OWNER_LOGIN=OWNER, MKT_TZ="UTC", MKT_CONTROL_BOT_LOGIN=APP_BOT)
        fake = FakeGh(self.routes(), self.files())
        fake.__enter__()
        self.addCleanup(fake.__exit__, None, None, None)
        runner = Runner(self.tmp, self.origin.bare, fake, variables, model=model or self.judge(agree))
        run = runner.run("scorecard.yml", "schedule")
        art = run.artifacts["scorecard-collect"]
        with open(os.path.join(art, "collect.json"), encoding="utf-8") as f:
            collected = json.load(f)
        with open(os.path.join(art, "scores.json"), encoding="utf-8") as f:
            scores = json.load(f)
        return run, runner, fake, collected, scores

    def test_scores_judgement_and_publish(self):
        run, runner, fake, collected, scores = self.run_flow(agree=True)
        self.assertRun(run, {"collect": "success", "score": "success", "publish": "success"})
        self.assertEqual(len(runner.claude_runs()), 1)
        # collect: the week's three cards, the pull requests and the sweep history.
        self.assertEqual([c["card"] for c in collected["cards"]], ["B-2026w40-10", "B-2026w40-11", "B-2026w40-12"])
        self.assertEqual([c["prs"] for c in collected["cards"]], [[110], [111], [112]])
        self.assertTrue(collected["sweep"]["history"])
        self.assertGreaterEqual(len(collected["sweep"]["runs"]), 7)
        # scorecard.py: every score, all five controls, a sample of one.
        rows = dict((r["agent"], r) for r in scores["scores"])
        cw, seo = rows["content_writer"], rows["seo_strategist"]
        self.assertEqual((cw["profile"], cw["total"], cw["coverage"]), ("producer", 100.0, 1.0))
        self.assertEqual(seo["dimensions"]["Accuracy and truth"], 0.0)
        self.assertEqual(seo["dimensions"]["First-pass gate rate"], 50.0)
        self.assertEqual(seo["total"], 20.0)   # (15 x 0 + 10 x 50) / 25
        # Its two pull requests carry 25 percent of the default weight and no Outcome vs target:
        # insufficient evidence, so no demotion (review F02).
        self.assertEqual((seo["coverage"], seo["sufficient"]), (0.25, False))
        self.assertEqual((scores["controls_scored"], scores["controls"]), (5, 5))
        for c in ("claims_fact_checker", "compliance_policy_reviewer", "budget_controller",
                  "measurement_integrity_auditor", "agent_evaluator"):
            self.assertIsNotNone(rows[c]["total"], c)
        self.assertEqual(rows["claims_fact_checker"]["dimensions"]["False-block rate"], 100.0)
        self.assertEqual(len(scores["sample"]), 1)
        self.assertEqual(scores["sample"][0]["agent"], "content_writer")
        # publish: the file, the label, the demotion, the App token.
        date = collected["date"]
        text = fake.file("control/scorecard/%s:ledger/scorecards/%s.md" % (date, date))
        self.assertIn("Controls scored this week: 5 of 5.", text)
        self.assertIn("Matched: 1 of 1 sampled outputs. Mismatches: none.", text)
        self.assertIn("| content_writer | producer | 100 | 100% |", text)
        block = trust_apply.parse_proposals(text)
        self.assertEqual([(p["agent"], p["from"], p["to"]) for p in block["promotions"]], [("content_writer", "L0", "L1")])
        self.assertEqual(block["demotions_applied"], [])
        self.assertIn("| seo_strategist | default | 20 (insufficient evidence) | 25% |", text)
        self.assertIn("demotion seo_strategist to L0: not written, total 20 with insufficient evidence: coverage 25% "
                      "is under 60%", text)
        self.assertEqual(ladder.parse_trust(fake.file(TRUST))["seo_strategist"]["level"], "L1")
        self.assertIn("scorecard-prompt", self.seen)
        self.assertNotIn("scorecard", self.seen)   # no collect.json, no scores.json
        self.assertEqual(ladder.parse_trust(fake.file(TRUST))["content_writer"]["level"], "L0")
        opened = calls(fake, "POST", R + "/pulls")
        self.assertEqual((len(opened), opened[0]["token"]), (1, APP_TOKEN))
        self.assertEqual(calls(fake, "POST", R + "/issues/77/labels")[0]["body"], {"labels": ["promotion"]})
        # The model's prompt carried the scores and the sample, never a card's text.
        with open(os.path.join(run.jobs["score"]["workspace"], ".mkt", "control", "prompt.md"), encoding="utf-8") as f:
            prompt = f.read()
        self.assertIn("data key=sample", prompt)
        self.assertIn(scores["sample"][0]["card"], prompt)
        self.assertNotIn("Name the export in the first line.", prompt)

    def test_a_mismatch_is_flagged_and_holds_the_promotion(self):
        run, _runner, fake, collected, scores = self.run_flow(agree=False)
        self.assertRun(run, {"collect": "success", "score": "success", "publish": "success"})
        card = scores["sample"][0]["card"]
        date = collected["date"]
        text = fake.file("control/scorecard/%s:ledger/scorecards/%s.md" % (date, date))
        self.assertIn("Matched: 0 of 1 sampled outputs. Mismatches: %s." % card, text)
        self.assertIn("| %s | content_writer | 100 | 0 | -100 | mismatch |" % card, text)
        self.assertIn("promotion content_writer to L1: held, accuracy mismatch on %s: evaluator 0, computed 100" % card,
                      text)
        self.assertEqual(trust_apply.parse_proposals(text)["promotions"], [])
        self.assertEqual(calls(fake, "POST", R + "/issues/77/labels"), [])
        # The computed scores stand.
        self.assertIn("| content_writer | producer | 100 | 100% |", text)

    def test_no_judgement_publishes_the_computed_scores_and_fails_the_job(self):
        run, _runner, fake, collected, _scores = self.run_flow(model=lambda name, ws: None)
        self.assertRun(run, {"collect": "success", "score": "success", "publish": "failure"})
        date = collected["date"]
        text = fake.file("control/scorecard/%s:ledger/scorecards/%s.md" % (date, date))
        self.assertIn("No valid judgement this week (rule `no-verdict`", text)
        self.assertIn("| content_writer | producer | 100 | 100% |", text)
        self.assertIn("promotion content_writer to L1: held, no valid evaluator judgement", text)


class ComputeCliTest(unittest.TestCase):
    def test_compute_reads_cards_at_main_and_writes_outputs(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        repo = os.path.join(tmp, "repo")
        os.makedirs(os.path.join(repo, "cards"))
        os.makedirs(os.path.join(repo, "briefs"))
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@example.com")

        def git(*args):
            return subprocess.run(["git", "-C", repo] + list(args), env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, check=True).stdout.decode().strip()
        git("init", "-q")
        git("config", "commit.gpgsign", "false")
        bid = "B-2026w43-01"
        with open(os.path.join(repo, "cards", bid + ".md"), "w") as f:
            f.write(S.card_text(bid))
        with open(os.path.join(repo, "briefs", bid + ".md"), "w") as f:
            f.write(S.brief_text(bid))
        git("add", "-A")
        git("commit", "-q", "-m", "week")
        sha = git("rev-parse", "HEAD")
        # The working tree changes after the commit; compute reads the commit.
        with open(os.path.join(repo, "cards", bid + ".md"), "w") as f:
            f.write(S.card_text(bid, metric_before_after="baseline 10%, result 12%"))
        collect = S.collect(cards=[S.card_fact(bid)], prs=[S.pr_fact(101, cards=[bid])])
        collect["main_sha"] = sha
        cpath, out, ghout = os.path.join(tmp, "collect.json"), os.path.join(tmp, "out"), os.path.join(tmp, "gh_output")
        with open(cpath, "w") as f:
            json.dump(collect, f)
        p = subprocess.run([sys.executable, SCRIPT, "compute", "--collect", cpath, "--repo-dir", repo, "--out", out],
                           env=dict(os.environ, GITHUB_OUTPUT=ghout), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, 0, p.stderr.decode())
        with open(os.path.join(out, "scores.json")) as f:
            scores = json.load(f)
        self.assertEqual(scores["outputs"][0]["values"]["Outcome vs target"], 50.0)   # result 11% at the commit
        self.assertEqual(sorted(os.listdir(out)), ["scores.json", "vars.json"])
        with open(ghout) as f:
            self.assertEqual(f.read(), "sample_size=1\nscored=1\ncontrols_scored=0\n")
        self.assertIn("1 agents scored, 0 of 5 controls scored, 1 outputs, sample 1", p.stdout.decode())
        # Without the commit in the repository it reads the working tree.
        collect["main_sha"] = "f" * 40
        with open(cpath, "w") as f:
            json.dump(collect, f)
        subprocess.run([sys.executable, SCRIPT, "compute", "--collect", cpath, "--repo-dir", repo, "--out", out],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        with open(os.path.join(out, "scores.json")) as f:
            self.assertEqual(json.load(f)["outputs"][0]["values"]["Outcome vs target"], 100.0)
        # A bad collect file is an error.
        with open(cpath, "w") as f:
            json.dump({"version": 2}, f)
        p = subprocess.run([sys.executable, SCRIPT, "compute", "--collect", cpath, "--out", out],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, 2)
        self.assertIn("not a version 1 collect file", p.stderr.decode())


if __name__ == "__main__":
    unittest.main()
