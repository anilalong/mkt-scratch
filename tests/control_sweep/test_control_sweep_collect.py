"""scripts/control/scorecard_collect.py against a temporary repository and a fake gh: cards of
the week, pull request outcomes per agent, the first-pass streak, level data, breaches, the L0
clock with pauses from the enable-list history, control false-block rates, control/check
latency and SLA, and the prompt values."""

import datetime
import os
import subprocess
import sys
import tempfile
import unittest

from tests.control_lib.fakes import FakeGh
from tests.control_sweep.support import (R, ROOT, GitRepos, card, closed_prs_path, layout, open_prs_path,
                                         read_json, state_files, trust_with)

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import ladder, render_prompt, scorecard_collect  # noqa: E402

NOW = ladder.parse_time("2026-10-23T05:17:00Z")
AGENT_FILE = "---\nname: x\n---\n"


def enable_list(paused):
    return "product_type: \"\"\nday0: \"\"\nphase: \"\"\ncanvas_gate: no\nawake: []\npaused: %s\n" % (
        "[]" if not paused else "\n" + "".join("  - %s\n" % p for p in paused))


class CollectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        g = cls.g = GitRepos()
        c0 = g.commit({".claude/agents/content_writer.md": AGENT_FILE, ".claude/agents/seo_strategist.md": AGENT_FILE,
                       ".claude/agents/launch_specialist.md": AGENT_FILE,
                       ".claude/agents/claims_fact_checker.md": AGENT_FILE,
                       "memory/enable-list.yaml": enable_list([])}, "2026-08-01T08:00:00+00:00")
        g.commit({"memory/enable-list.yaml": enable_list(["launch_specialist"])}, "2026-09-01T08:00:00+00:00")
        g.commit({"memory/enable-list.yaml": enable_list([])}, "2026-09-11T08:00:00+00:00")
        g.commit({"cards/B-2026w43-01.md": card("content_writer", confidence="0.9"),
                  "cards/B-2026w43-02.md": card("seo_strategist", "B-2026w43-02", status="failed",
                                                instruction_found="yes")}, "2026-10-20T08:00:00+00:00")
        g.push("main")
        cls.base = c0
        cls.heads = {}
        for n in list(range(101, 113)) + [201, 202, 203]:
            agent = "content_writer" if n < 200 else "seo_strategist"
            g.git(["checkout", "-q", "-b", "pr-%d" % n, c0])
            cls.heads[n] = g.commit({"cards/B-2026w40-%02d.md" % (n % 100): card(agent, "B-2026w40-%02d" % (n % 100)),
                                     "drafts/x%d.md" % n: "draft\n"}, "2026-09-20T08:00:00+00:00")
            g.push_ref("refs/pull/%d/head" % n)
            g.checkout("main")

    @classmethod
    def tearDownClass(cls):
        cls.g.cleanup()

    def pr(self, n, merged, closed=None, ref=None, created=None):
        return {"number": n, "head": {"ref": ref or "claude/make/2026-10-01/B-2026w40-%02d" % (n % 100),
                                      "sha": self.heads.get(n, "f" * 40)},
                "base": {"ref": "main", "sha": self.base}, "labels": [{"name": "T2"}],
                "created_at": created or "2026-09-20T09:00:00Z", "updated_at": merged or closed,
                "merged_at": merged, "closed_at": closed or merged}

    def routes(self):
        merged = {101 + i: (datetime.datetime(2026, 9, 28, 12, tzinfo=datetime.timezone.utc)
                            + datetime.timedelta(days=2 * i)).strftime("%Y-%m-%dT%H:%M:%SZ") for i in range(12)}
        # The pull requests with statuses open when their first control/check status lands, so the
        # SLA clock (from the PR's creation) and the first status agree.
        opened = {110: "2026-10-16T10:00:00Z", 111: "2026-10-17T10:00:00Z", 112: "2026-10-19T10:00:00Z",
                  201: "2026-10-17T10:00:00Z", 202: "2026-10-19T10:00:00Z", 203: "2026-10-20T10:00:00Z"}
        closed = [self.pr(n, merged[n], created=opened.get(n)) for n in sorted(merged, reverse=True)]
        closed += [self.pr(201, "2026-10-18T12:00:00Z", created=opened[201]),
                   self.pr(202, "2026-10-20T12:00:00Z", created=opened[202]),
                   self.pr(203, None, "2026-10-21T12:00:00Z", created=opened[203]),
                   self.pr(250, "2026-10-21T12:00:00Z", ref="owner-fix")]
        closed.sort(key=lambda p: p["updated_at"], reverse=True)
        open_ = [self.pr(301, None, None, ref="claude/make/2026-10-22/B-2026w43-09", created="2026-10-22T05:00:00Z")]
        open_[0]["closed_at"] = None

        def statuses(*items):
            return [{"context": "control/check", "state": s, "created_at": t} for t, s in items] + \
                [{"context": "protected-paths", "state": "failure", "created_at": "2026-10-01T00:00:00Z"}]
        st = {
            110: statuses(("2026-10-16T10:00:00Z", "pending"), ("2026-10-16T11:00:00Z", "success")),
            111: statuses(("2026-10-17T10:00:00Z", "pending"), ("2026-10-17T11:00:00Z", "success")),
            112: statuses(("2026-10-19T10:00:00Z", "pending"), ("2026-10-19T15:00:00Z", "success")),
            201: statuses(("2026-10-17T10:00:00Z", "pending"), ("2026-10-17T10:30:00Z", "failure"),
                          ("2026-10-17T13:00:00Z", "success")),
            202: statuses(("2026-10-19T10:00:00Z", "success")),
            203: statuses(("2026-10-20T10:00:00Z", "pending"), ("2026-10-20T12:00:00Z", "success")),
            301: [],
        }
        routes = [{"method": "GET", "path": closed_prs_path(1), "body": closed},
                  {"method": "GET", "path": open_prs_path(), "pages": [open_]}]
        for n, items in st.items():
            sha = self.heads.get(n, "f" * 40)
            routes.append({"method": "GET", "path": "%s/commits/%s/statuses" % (R, sha), "pages": [list(reversed(items))]})
        return routes

    def files(self):
        ledger = layout("ledger/controls.md") + "\n".join([
            "| 2026-09-20T09:00:00Z |  | agent_evaluator | promotion |  | seo_strategist L0->L1: scorecard PR #90 merged |",
            "| 2026-10-01T09:00:00Z |  | compliance_policy_reviewer | freeze |  | agent seo_strategist: injection hit |",
            "| 2026-10-17T10:30:00Z | 201 | claims_fact_checker | block |  | unapproved-claim |",
            "| 2026-10-17T12:00:00Z | 201 | control-check | overturned |  | owner: claim is on the sheet |",
            "| 2026-10-19T09:00:00Z | 300 | compliance_policy_reviewer | block |  | disclosure-missing |",
            "| 2026-10-18T12:00:00Z | 111 | control-check | merged | false |  |",
            "| 2026-10-18T12:00:00Z | 201 | control-check | merged | false |  |",
            "| 2026-10-20T12:00:00Z | 112 | control-check | merged | true |  |",
            "| 2026-10-20T12:00:00Z | 202 | control-check | merged | false |  |",
            "| 2026-10-20T07:17:00Z | 202 | control-sweep | sla-miss |  | T2 pull request without an owner action |",
        ]) + "\n"
        trust = trust_with(levels={"seo_strategist": "L1"},
                           first_wake={"content_writer": "2026-09-10", "seo_strategist": "2026-08-01",
                                       "launch_specialist": "2026-08-01"})
        return state_files(trust=trust, controls=ledger)

    def collect(self):
        repo = self.g.clone("collect-%d" % len(os.listdir(self.g.tmp)))
        with FakeGh(self.routes(), self.files()) as fake, fake.patched(MKT_TZ="UTC"):
            data = scorecard_collect.collect(repo, now=NOW, slug="acme/mkt")
        return data

    @classmethod
    def data(cls):
        if not hasattr(cls, "_data"):
            cls._data = cls().collect()
        return cls._data

    def test_run_fields_and_profiles(self):
        d = self.data()
        self.assertEqual((d["week"], d["date"]), ("2026-w43", "2026-10-23"))
        self.assertEqual(d["awake"], ["claims_fact_checker", "content_writer", "launch_specialist", "seo_strategist"])
        self.assertEqual(sorted(d["agents"]), ["content_writer", "launch_specialist", "seo_strategist"])
        self.assertEqual(sorted(d["controls"]), sorted(["budget_controller", "compliance_policy_reviewer",
                                                         "claims_fact_checker", "measurement_integrity_auditor",
                                                         "agent_evaluator"]))
        self.assertEqual(d["profiles"]["producer"]["First-pass gate rate"], 25)
        self.assertEqual(sum(d["profiles"]["default"].values()), 100)
        self.assertEqual(d["errors"], [])

    def test_content_writer(self):
        a = self.data()["agents"]["content_writer"]
        self.assertEqual(a["profile"], "producer")
        self.assertEqual(a["first_pass"], {"streak": 12, "streak_days": 22.0, "outputs": 12, "first_pass_outputs": 12,
                                           "skipped": 0})
        self.assertEqual({k: a["prs_7d"][k] for k in ("closed", "merged", "merged_unedited", "merged_edited",
                                                       "merged_no_ledger_line", "returned", "blocked")},
                         {"closed": 3, "merged": 3, "merged_unedited": 1, "merged_edited": 1,
                          "merged_no_ledger_line": 1, "returned": 0, "blocked": 0})
        self.assertEqual(a["prs_7d"]["numbers"], [110, 111, 112])
        self.assertEqual(a["cards_7d"]["count"], 1)
        self.assertEqual(a["cards_7d"]["mean_confidence"], 0.9)
        self.assertEqual((a["level"], a["level_since"]), ("L0", "2026-09-10T00:00:00Z"))
        self.assertEqual((a["t2_merged_at_level"], a["unedited_share_at_level"]), (2, 0.5))
        self.assertEqual(a["l0_clock"], {"active_days": 43, "retirement_due": False})

    def test_seo_strategist(self):
        a = self.data()["agents"]["seo_strategist"]
        self.assertEqual(a["profile"], "default")
        self.assertEqual(a["first_pass"]["streak"], 0)   # the newest output was returned
        p = a["prs_7d"]
        self.assertEqual((p["merged"], p["merged_unedited"], p["returned"], p["blocked"], p["overturned"]),
                         (2, 2, 1, 1, 1))
        self.assertEqual(a["cards_7d"]["status"]["failed"], 1)
        self.assertEqual(a["cards_7d"]["instruction_found"], 1)
        self.assertEqual((a["level"], a["level_since"]), ("L1", "2026-09-20T09:00:00Z"))
        self.assertEqual(a["days_at_level"], 32.8)
        self.assertEqual((a["t2_merged_at_level"], a["unedited_share_at_level"]), (2, 1.0))
        self.assertEqual(a["breaches_at_level"], 1)

    def test_l0_clock_counts_pauses(self):
        d = self.data()
        a = d["agents"]["launch_specialist"]
        self.assertEqual(a["l0_clock"], {"active_days": 73, "retirement_due": True})   # 83 days less 10 paused
        self.assertEqual(d["retirement_due"], ["launch_specialist"])

    def test_controls_and_control_check(self):
        d = self.data()
        c = d["controls"]["claims_fact_checker"]
        self.assertEqual((c["blocks_7d"], c["overturned_7d"], c["false_block_rate_7d"]), (1, 1, 1.0))
        c = d["controls"]["compliance_policy_reviewer"]
        self.assertEqual((c["blocks_7d"], c["overturned_7d"], c["false_block_rate_7d"]), (1, 0, 0.0))
        self.assertIsNone(d["controls"]["budget_controller"]["false_block_rate_7d"])
        self.assertEqual(d["controls"]["agent_evaluator"]["level"], "L3")
        cc = d["control_check"]
        # Blocked in 7 days: 201 (overturned) and 300 (not): a rate of one half, from the ledger.
        self.assertEqual((cc["prs"], cc["failures"], cc["errors"], cc["blocked_7d"], cc["overturned"],
                          cc["false_block_rate"]), (7, 1, 0, 2, 1, 0.5))
        self.assertEqual((cc["blocked_28d"], cc["overturned_28d"], cc["false_block_rate_28d"]), (2, 1, 0.5))
        self.assertEqual(cc["latency_hours"], {"median": 1.0, "p90": 2.0, "max": 5.0})
        self.assertEqual((cc["sla_met"], cc["sla_missed"], cc["sla_open"]), (5, 2, 0))
        self.assertEqual(cc["sla_adherence"], round(5 / 7.0, 4))
        self.assertEqual(d["owner"]["sla_misses_7d"], 1)

    def test_prompt_values_render(self):
        # collect writes collect.json; scripts/scorecard.py computes the scores and the prompt values.
        import scorecard
        tmp = tempfile.mkdtemp(dir=self.g.tmp)
        scorecard_collect.write_outputs(tmp, self.data())
        self.assertEqual(sorted(os.listdir(tmp)), ["collect.json"])
        collected = read_json(os.path.join(tmp, "collect.json"))
        scorecard.write_outputs(tmp, scorecard.compute(collected, scorecard.load_texts(self.g.work, collected)))
        unused = render_prompt.render_file("scorecard", os.path.join(tmp, "vars.json"), os.path.join(tmp, "p.md"))
        self.assertEqual(unused, [])
        self.assertEqual(sorted(read_json(os.path.join(tmp, "vars.json"))), ["run", "sample"])

    def test_facts_for_the_scorecard(self):
        d = self.data()
        cards = dict((c["card"], c) for c in d["cards"])
        self.assertEqual(sorted(cards), ["B-2026w43-01", "B-2026w43-02"])
        self.assertEqual((cards["B-2026w43-01"]["agent"], cards["B-2026w43-01"]["merged_on"]),
                         ("content_writer", "2026-10-20"))
        prs = dict((p["pr"], p) for p in d["prs"])
        self.assertEqual(prs[101]["cards"], ["B-2026w40-01"])
        self.assertEqual((prs[111]["merged"], prs[111]["edited"], prs[111]["blocked"]), (True, False, False))
        self.assertEqual((prs[201]["blocked"], prs[203]["merged"], prs[203]["edited"]), (True, False, None))
        blocks = [r for r in d["ledger"] if r["event"] == "block"]
        self.assertEqual([(r["pr"], r["control"], r["rules"]) for r in blocks],
                         [(201, "claims_fact_checker", []), (300, "compliance_policy_reviewer", [])])
        self.assertTrue(all("reason" not in r for r in d["ledger"]))
        self.assertEqual(d["sweep"], {"history": False, "runs": []})
        self.assertTrue(all(len(c["head"]) == 7 for c in d["control_check"]["per_pr"]))

    def test_pause_intervals(self):
        repo = self.g.clone("pauses")
        sha = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], stdout=subprocess.PIPE).stdout.decode().strip()
        self.assertEqual(scorecard_collect.pause_intervals(repo, sha),
                         {"launch_specialist": [(datetime.date(2026, 9, 1), datetime.date(2026, 9, 11))]})

    def test_check_statuses_cases(self):
        t = ladder.parse_time
        f = scorecard_collect.check_statuses
        self.assertEqual(f([], t("2026-10-23T04:00:00Z"), NOW)["sla"], "open")
        self.assertEqual(f([], t("2026-10-22T04:00:00Z"), NOW)["sla"], "missed")
        pending = [{"context": "control/check", "state": "pending", "created_at": "2026-10-23T00:00:00Z"}]
        self.assertEqual(f(pending, None, NOW)["sla"], "missed")

    def test_sla_runs_from_the_pull_request_not_the_first_status(self):
        # Regression (roadmap F5): latency started at the first status, so a check that started
        # 5.5 hours late still met the SLA; and an error counted as a failure and a met SLA.
        t = ladder.parse_time
        f = scorecard_collect.check_statuses
        st = [{"context": "control/check", "state": "success", "created_at": "2026-10-20T15:40:00Z"},
              {"context": "control/check", "state": "pending", "created_at": "2026-10-20T15:30:00Z"}]
        r = f(st, t("2026-10-20T10:00:00Z"), NOW)
        self.assertEqual((r["sla"], r["latency_hours"], r["start_at"]), ("missed", 5.67, "2026-10-20T10:00:00Z"))
        # A later push restarts the clock at the head commit's time.
        r = f(st, t("2026-10-20T10:00:00Z"), NOW, pushed_at=t("2026-10-20T15:00:00Z"))
        self.assertEqual((r["sla"], r["latency_hours"]), ("met", 0.67))
        crashed = [{"context": "control/check", "state": "error", "created_at": "2026-10-20T10:05:00Z"},
                   {"context": "control/check", "state": "pending", "created_at": "2026-10-20T10:01:00Z"}]
        r = f(crashed, t("2026-10-20T10:00:00Z"), NOW)
        self.assertEqual((r["failed"], r["errored"], r["sla"], r["final_at"]), (False, True, "missed", None))
        r = f(crashed, t("2026-10-23T03:00:00Z"), NOW)
        self.assertEqual(r["sla"], "open")

    def test_stale_and_stop_all_closes_do_not_break_the_streak(self):
        # Regression (roadmap F8): a stale close by the sweep (owner inaction) reset the L1 streak.
        now = ladder.parse_time("2026-11-20T05:17:00Z")
        prs = []
        for i in range(11):
            at = now - datetime.timedelta(days=1 + 2 * i)
            prs.append({"pr": 100 + i, "agents": ["head_pmm"], "t2": True, "stale": i == 1,
                        "merged_at": None if i in (1, 3) else at, "closed_at": at})
        idx = {"merged": {}, "blocks": {}, "overturned": {}, "stop_all": {103}}
        m = scorecard_collect.agent_metrics("head_pmm", {"level": "L0", "first_wake": "2026-10-20"}, prs, [], [],
                                            idx, now, now - datetime.timedelta(days=7), now.date(), [], {"head_pmm"})
        self.assertEqual((m["first_pass"]["streak"], m["first_pass"]["skipped"]), (9, 2))
        # An owner close (no stale label, no STOP ALL line) still breaks it.
        prs[1]["stale"] = False
        m = scorecard_collect.agent_metrics("head_pmm", {"level": "L0", "first_wake": "2026-10-20"}, prs, [], [],
                                            idx, now, now - datetime.timedelta(days=7), now.date(), [], {"head_pmm"})
        self.assertEqual(m["first_pass"]["streak"], 1)

    def test_rerun_pull_requests_are_not_gate_results(self):
        # Integration of /rerun and the scorecard (CONTRACTS.md 16.6): a closed rerun would break
        # the owner's streak a second time for one failure, and a merged one would count as a
        # first-pass output and in the unedited share.
        now = ladder.parse_time("2026-11-20T05:17:00Z")
        prs = []
        for i in range(12):
            at = now - datetime.timedelta(days=1 + 2 * i)
            rerun = i in (0, 2)
            prs.append({"pr": 100 + i, "agents": ["head_pmm"], "t2": True, "stale": False,
                        "head_ref": ("claude/rerun/2026-11-%02d/B-2026w45-01" % (19 - 2 * i)) if rerun
                        else "claude/make/2026-11-%02d/B-2026w45-%02d" % (19 - 2 * i, i),
                        "rerun": rerun, "merged_at": None if i == 2 else at, "closed_at": at})
        idx = {"merged": {100: {"edited": True}, 101: {"edited": False}}, "blocks": {}, "overturned": {},
               "stop_all": set()}
        m = scorecard_collect.agent_metrics("head_pmm", {"level": "L0", "first_wake": "2026-10-20"}, prs, [], [],
                                            idx, now, now - datetime.timedelta(days=7), now.date(), [], {"head_pmm"})
        self.assertEqual((m["first_pass"]["streak"], m["first_pass"]["skipped"],
                          m["first_pass"]["first_pass_outputs"]), (10, 2, 10))
        self.assertEqual((m["t2_merged_at_level"], m["unedited_share_at_level"]), (1, 1.0))
        facts = dict((p["pr"], p) for p in scorecard_collect.pr_facts(
            [dict(p, head_sha="a" * 40) for p in prs], dict(idx, blocks={})))
        self.assertEqual((facts[100]["rerun"], facts[100]["skipped"]), (True, True))
        self.assertEqual((facts[102]["rerun"], facts[102]["skipped"]), (True, True))
        self.assertEqual((facts[101]["rerun"], facts[101]["skipped"]), (False, False))
        summary = scorecard_collect._pr_summary({"number": 7, "head": {"ref": "claude/rerun/2026-11-19/B-2026w45-01"},
                                                 "labels": []})
        self.assertTrue(summary["rerun"])

    def test_first_wake_comes_from_git_when_trust_has_none(self):
        # Regression (roadmap F10): an agent woken after Day 0 without scripts/set_first_wake.sh
        # had no L0 clock and nothing said so.
        repo = self.g.clone("wake-%d" % len(os.listdir(self.g.tmp)))
        main = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], stdout=subprocess.PIPE).stdout.decode().strip()
        from datetime import timezone
        self.assertEqual(scorecard_collect.first_wake_from_git(repo, main, "content_writer", timezone.utc),
                         "2026-08-01")
        self.assertIsNone(scorecard_collect.first_wake_from_git(repo, main, "head_pmm", timezone.utc))
        files = self.files()
        files["control-state:control/trust.yaml"]["content"] = trust_with(
            levels={"seo_strategist": "L1"}, first_wake={"seo_strategist": "2026-08-01", "launch_specialist": "2026-08-01"})
        with FakeGh(self.routes(), files) as fake, fake.patched(MKT_TZ="UTC"):
            data = scorecard_collect.collect(repo, now=NOW, slug="acme/mkt")
        a = data["agents"]["content_writer"]
        self.assertEqual((a["first_wake"], a["first_wake_source"]), ("2026-08-01", "git"))
        self.assertEqual(a["l0_clock"]["active_days"], 83)
        self.assertIn("content_writer", data["retirement_due"])
        self.assertEqual(data["clock"], {"content_writer": {"first_wake": "2026-08-01", "source": "git"}})
        self.assertTrue(any("content_writer has no first_wake" in e and "set_first_wake.sh" in e
                            for e in data["errors"]))

    def test_cli_without_trust_fails(self):
        repo = self.g.clone("cli")
        with FakeGh([]) as fake:
            p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "control", "scorecard_collect.py"),
                                "--repo-dir", repo, "--out", os.path.join(self.g.tmp, "cli-out"),
                                "--now", "2026-10-23T05:17:00Z"], env=fake.env(MKT_TZ="UTC"),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, 2)
        self.assertIn("control/trust.yaml", p.stderr.decode())


def brief(bid, owner):
    return ("---\nbrief_id: %s\nweek: 2026-w43\nbet: 1\nowner: %s\nreviewers: claims_fact_checker\nhitl_tier: T2\n"
            "deadline: 2026-10-23\nstatus: open\nfriday_batch: no\n---\n\n## brief_id\n\n%s\n" % (bid, owner, bid))


class AttributionTest(unittest.TestCase):
    """Regressions (review F04 and F05): a card counted for whatever agent it named, and a
    claude/rerun/ branch was exempt from the ladder on its name alone."""

    @classmethod
    def setUpClass(cls):
        g = cls.g = GitRepos()
        cls.base = g.commit({"briefs/B-2026w43-01.md": brief("B-2026w43-01", "content_writer"),
                             "briefs/B-2026w43-05.md": brief("B-2026w43-05", "content_writer")},
                            "2026-10-01T08:00:00+00:00")
        cls.heads = {}
        specs = {
            # An ordinary deliverable whose card names another agent than the brief's owner.
            401: ("claude/make/2026-10-20/B-2026w43-01",
                  {"cards/B-2026w43-01.md": card("head_analytics", "B-2026w43-01"), "drafts/a.md": "a\n"}),
            # A blind rerun that stays in its scope.
            402: ("claude/rerun/2026-10-21/B-2026w43-05",
                  {"cards/B-2026w43-05-r1.md": card("content_writer", "B-2026w43-05"),
                   "drafts/rerun/B-2026w43-05/r1/a.md": "a\n", "ledger/audit/2026-10-21/s.tsv": "x\n"}),
            # An ordinary output pushed to a rerun branch.
            403: ("claude/rerun/2026-10-21/B-2026w43-05",
                  {"cards/B-2026w43-05.md": card("content_writer", "B-2026w43-05"), "drafts/hero.md": "h\n"}),
        }
        for n, (ref, files) in specs.items():
            g.branch("pr-%d" % n, "main")
            cls.heads[n] = g.commit(files, "2026-10-20T08:00:00+00:00")
            g.checkout("main")
        cls.refs = dict((n, ref) for n, (ref, _f) in specs.items())

    @classmethod
    def tearDownClass(cls):
        cls.g.cleanup()

    def summaries(self):
        out = []
        for n in sorted(self.heads):
            p = scorecard_collect._pr_summary({"number": n, "head": {"ref": self.refs[n], "sha": self.heads[n]},
                                               "base": {"ref": "main", "sha": self.base}, "labels": [],
                                               "created_at": "2026-10-20T07:00:00Z",
                                               "closed_at": "2026-10-20T09:00:00Z", "merged_at": None})
            out.append(p)
        return out

    def test_a_card_counts_for_the_briefs_owner(self):
        errors = []
        prs = dict((p["pr"], p) for p in scorecard_collect.attribute_prs(self.g.work, self.base, self.summaries(),
                                                                         errors=errors))
        self.assertEqual(prs[401]["agents"], ["content_writer"])
        self.assertEqual(prs[401]["card_owner_mismatches"],
                         [{"card": "B-2026w43-01", "card_agent": "head_analytics", "owner": "content_writer"}])
        self.assertTrue(any("pull request 401: cards/B-2026w43-01.md names agent head_analytics" in e for e in errors))
        facts = dict((f["pr"], f) for f in scorecard_collect.pr_facts(
            list(prs.values()), {"merged": {}, "blocks": {}, "overturned": {}, "stop_all": set()}))
        self.assertEqual(facts[401]["card_owner_mismatches"][0]["owner"], "content_writer")

    def test_a_rerun_is_one_only_inside_its_scope(self):
        errors = []
        prs = dict((p["pr"], p) for p in scorecard_collect.attribute_prs(self.g.work, self.base, self.summaries(),
                                                                         errors=errors))
        self.assertTrue(prs[402]["rerun"])
        self.assertFalse(prs[403]["rerun"])
        self.assertTrue(any("pull request 403: a claude/rerun/ branch that changes 2 path(s) outside" in e
                            for e in errors), errors)
        idx = {"merged": {}, "blocks": {}, "overturned": {}, "stop_all": set()}
        facts = dict((f["pr"], f) for f in scorecard_collect.pr_facts(list(prs.values()), idx))
        self.assertEqual((facts[402]["rerun"], facts[402]["skipped"]), (True, True))
        self.assertEqual((facts[403]["rerun"], facts[403]["skipped"]), (False, False))
        # The closed ordinary output on the rerun branch breaks content_writer's streak.
        now = ladder.parse_time("2026-10-23T05:17:00Z")
        m = scorecard_collect.agent_metrics("content_writer", {"level": "L0", "first_wake": "2026-10-01"},
                                            list(prs.values()), [], [], idx, now, now - datetime.timedelta(days=7),
                                            now.date(), [], {"content_writer"})
        self.assertEqual((m["first_pass"]["streak"], m["first_pass"]["skipped"]), (0, 1))

    def test_an_unreadable_head_is_never_a_rerun(self):
        p = scorecard_collect._pr_summary({"number": 9, "head": {"ref": self.refs[402], "sha": "e" * 40},
                                           "base": {"ref": "main", "sha": self.base}, "labels": []})
        self.assertTrue(p["rerun"])   # the branch claims it ...
        scorecard_collect.attribute_prs(self.g.work, self.base, [p], remote="nowhere", errors=[])
        self.assertFalse(p["rerun"])  # ... and nothing confirms it

    def test_the_weeks_cards_count_for_the_briefs_owner(self):
        g = self.g
        g.checkout("main")
        sha = g.commit({"cards/B-2026w43-01.md": card("head_analytics", "B-2026w43-01")}, "2026-10-21T08:00:00+00:00")
        try:
            errors = []
            rows = scorecard_collect.merged_cards(g.work, sha, ladder.parse_time("2026-10-16T05:17:00Z"),
                                                  errors=errors)
            self.assertEqual([(r["agent"], r["card_agent"]) for r in rows], [("content_writer", "head_analytics")])
            self.assertEqual(len(errors), 1)
        finally:
            g.git(["reset", "-q", "--hard", self.base])


if __name__ == "__main__":
    unittest.main()
