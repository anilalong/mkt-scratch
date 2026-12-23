import datetime
import unittest

from tests.checks.gitrepo import (
    DATE, TempRepo, agents_through, day0_changes, enable_list_text, first_phase, merged_state, phase,
)
from tests.repo_state import template_seed_only

import os  # noqa: E402

from tests.checks.gitrepo import ROOT  # noqa: E402
from lib import spec  # noqa: E402  (tests.checks.gitrepo puts scripts/ on the path)

CHECK = "enable-list"
PLAN = "claude/plan/2026-11-02"
INTAKE = "claude/intake/" + DATE
FREE = "Free online tool"
D0 = datetime.date(2026, 10, 20)


def days_after(n, start=D0):
    return (start + datetime.timedelta(days=n)).isoformat()


def tearDownModule():
    TempRepo.cleanup_template()


class EnableListTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()

    def tearDown(self):
        self.repo.close()

    def run_check(self, ref=PLAN, now=None, extra_env=None):
        return self.repo.run_check(CHECK, ref, now=now or days_after(14), extra_env=extra_env)

    def assertFails(self, rule, now=None, subject=None, ref=PLAN, extra_env=None):
        code, out, summary = self.run_check(ref, now, extra_env)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL %s" % rule + ((" " + subject) if subject else ""), out)
        self.assertIn(rule, summary)
        return out

    def assertPasses(self, now=None, ref=PLAN, extra_env=None):
        code, out, summary = self.run_check(ref, now, extra_env)
        self.assertEqual(code, 0, out)
        self.assertIn("pass", out)
        self.assertIn("Pass", summary)
        return out

    def plan_pr(self, wake=(), pause=(), phase_name=None, canvas_gate=None, paused_list=None, awake_list=None,
                product_type=FREE, day0=DATE, commit_date=None):
        """On a plan branch, rename agents and rewrite the enable list to match."""
        self.repo.branch(PLAN)
        from lib import miniyaml
        cur = miniyaml.loads(self.repo.read("memory/enable-list.yaml"))
        for a in wake:
            self.repo.wake(a)
        for a in pause:
            self.repo.pause(a)
        awake = [a for a in cur["awake"] if a not in pause] + [a for a in wake if a not in cur["awake"]]
        paused = list(cur["paused"]) + [a for a in pause if a not in cur["paused"]]
        self.repo.write("memory/enable-list.yaml", enable_list_text(
            product_type=product_type, day0=day0,
            phase=phase_name if phase_name is not None else cur["phase"],
            canvas_gate=canvas_gate if canvas_gate is not None else cur["canvas_gate"],
            awake=awake if awake_list is None else awake_list,
            paused=paused if paused_list is None else paused_list))
        if commit_date:
            self.repo.commit("plan", date=commit_date)
        else:
            self.repo.commit("plan")

    # Not applicable.

    def test_unrelated_change_is_not_applicable(self):
        self.repo.branch(PLAN)
        self.repo.write("plan/2026-w45.md", "plan\n")
        self.repo.commit()
        code, out, summary = self.run_check()
        self.assertEqual(code, 0, out)
        self.assertIn("not applicable", out)
        self.assertIn("Not applicable", summary)

    def test_before_day0_is_not_applicable(self):
        self.repo.branch("owner/dormant-text")
        self.repo.append("agents-dormant/cmo.md", "Better prompt.\n")
        self.repo.append("memory/enable-list.yaml", "\n")
        self.repo.commit()
        code, out, _ = self.run_check(ref="owner/dormant-text")
        self.assertEqual(code, 0, out)
        self.assertIn("before Day 0", out)

    # Day 0.

    def test_day0_pr_passes_for_every_product_type(self):
        for pt in ("Free online tool", "Mobile app", "Prosumer SaaS", "B2B SaaS"):
            self.repo.checkout("main")
            self.repo.branch(INTAKE + "-" + pt.replace(" ", "-").lower())
            day0_changes(self.repo, product_type=pt)
            self.repo.commit("day 0")
            out = self.assertPasses(now=DATE, ref=INTAKE)
            self.assertIn("cap 12", out)

    def test_day0_in_the_future_fails(self):
        self.repo.branch(INTAKE)
        day0_changes(self.repo)
        self.repo.commit("day 0")
        out = self.assertFails("day0", now="2026-10-18", ref=INTAKE)
        self.assertIn("more than 1 day after the check date", out)

    def test_day0_one_day_ahead_passes_for_a_zone_ahead_of_utc(self):
        # Run dates follow MKT_TZ; a zone ahead of UTC writes the next date while CI is on the UTC date.
        self.repo.branch(INTAKE)
        day0_changes(self.repo)
        self.repo.commit("day 0")
        self.assertPasses(now="2026-10-19", ref=INTAKE)

    def test_new_day0_too_old_fails(self):
        self.repo.branch(INTAKE)
        day0_changes(self.repo, day0="2026-01-05")
        self.repo.commit("day 0")
        out = self.assertFails("day0", now=DATE, ref=INTAKE)
        self.assertIn("within 14 days", out)

    def test_backdated_commit_cannot_backdate_a_new_day0(self):
        self.repo.branch(INTAKE)
        day0_changes(self.repo, day0="2025-01-06")
        self.repo.commit("day 0", date="2025-01-06T09:00:00+00:00")
        code, out, _ = self.repo.run_check(CHECK, INTAKE)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL day0", out)

    def test_day0_must_start_in_first_phase(self):
        self.repo.branch(INTAKE)
        day0_changes(self.repo)
        self.repo.write("memory/enable-list.yaml", enable_list_text(
            product_type=FREE, day0=DATE, phase=phase(FREE, 1)["name"], awake=agents_through(FREE, 0)))
        self.repo.commit("day 0")
        self.assertFails("phase", now=DATE, ref=INTAKE)

    def test_invalid_product_type_fails(self):
        self.repo.branch(INTAKE)
        day0_changes(self.repo)
        self.repo.write("memory/enable-list.yaml", enable_list_text(
            product_type="Game", day0=DATE, phase="Foundation", awake=agents_through(FREE, 0)))
        self.repo.commit("day 0")
        self.assertFails("product-type", now=DATE, ref=INTAKE)

    def test_agents_awake_without_product_type_fails(self):
        self.repo.branch(INTAKE)
        self.repo.wake("cmo")
        self.repo.commit()
        out = self.assertFails("product-type", now=DATE, ref=INTAKE)
        self.assertIn("FAIL awake-files .claude/agents/cmo.md", out)

    def test_unparseable_enable_list_fails(self):
        merged_state(self.repo)
        self.repo.branch(PLAN)
        self.repo.write("memory/enable-list.yaml", "awake: [cmo, head_pmm]\n")
        self.repo.commit()
        self.assertFails("parse")

    def test_deleted_enable_list_fails(self):
        merged_state(self.repo)
        self.repo.branch(PLAN)
        self.repo.rm("memory/enable-list.yaml")
        self.repo.commit()
        self.assertFails("parse", subject="memory/enable-list.yaml")

    # Ids and the awake list.

    def test_awake_list_must_match_files(self):
        merged_state(self.repo)
        self.plan_pr(awake_list=agents_through(FREE, 0)[:-1] + ["head_organic"])
        out = self.assertFails("awake-files", subject="awake: head_organic")
        self.assertIn("FAIL awake-files .claude/agents/agent_evaluator.md", out)

    def test_unknown_id_fails(self):
        merged_state(self.repo)
        self.plan_pr(paused_list=["ghost_agent"])
        self.assertFails("unknown-id", subject="paused: ghost_agent")

    def test_duplicate_id_fails(self):
        merged_state(self.repo)
        self.plan_pr(awake_list=agents_through(FREE, 0) + ["cmo"])
        self.assertFails("awake-files", subject="awake: cmo")

    def test_paused_agent_with_file_fails(self):
        merged_state(self.repo, last_phase=1, canvas_gate="yes")
        self.plan_pr(paused_list=["launch_specialist"])
        self.assertFails("paused-awake", subject=".claude/agents/launch_specialist.md")

    def test_pause_by_rename_passes(self):
        merged_state(self.repo, last_phase=1, canvas_gate="yes")
        self.plan_pr(pause=["launch_specialist"])
        self.assertPasses()

    # Managers.

    def test_manager_must_be_awake(self):
        merged_state(self.repo, canvas_gate="yes")
        self.plan_pr(wake=["seo_strategist"], phase_name=phase(FREE, 1)["name"])
        out = self.assertFails("manager", subject=".claude/agents/seo_strategist.md")
        self.assertIn("head_organic", out)

    def test_manager_woken_in_same_pr_passes(self):
        merged_state(self.repo, canvas_gate="yes")
        self.plan_pr(wake=["head_organic", "seo_strategist", "content_writer"], phase_name=phase(FREE, 1)["name"])
        self.assertPasses()

    def test_pausing_a_manager_with_awake_reports_fails(self):
        merged_state(self.repo, last_phase=1, canvas_gate="yes")
        self.plan_pr(pause=["head_organic"])
        self.assertFails("manager", subject=".claude/agents/seo_strategist.md")

    # Phases.

    def test_wake_from_next_phase_passes(self):
        merged_state(self.repo)
        self.plan_pr(wake=["attribution_specialist"], phase_name=phase(FREE, 1)["name"])
        self.assertPasses()

    def test_wake_beyond_next_phase_fails(self):
        merged_state(self.repo, canvas_gate="yes")
        self.plan_pr(wake=["pricing_packaging_specialist"], phase_name=phase(FREE, 1)["name"])
        self.assertFails("wake-phase", subject=".claude/agents/pricing_packaging_specialist.md")

    def test_phase_may_not_jump_two(self):
        merged_state(self.repo, canvas_gate="yes")
        self.plan_pr(wake=["pricing_packaging_specialist"], phase_name=phase(FREE, 3)["name"])
        out = self.assertFails("phase", subject="phase")
        self.assertIn("FAIL wake-phase", out)

    def test_phase_may_not_move_back(self):
        merged_state(self.repo, last_phase=1, canvas_gate="yes")
        self.plan_pr(phase_name=first_phase(FREE))
        self.assertFails("phase", subject="phase")

    def test_unknown_phase_fails(self):
        merged_state(self.repo)
        self.plan_pr(phase_name="Growth")
        self.assertFails("phase", subject="phase")

    # Caps.

    def test_first_phase_cap_is_12(self):
        # The phase cap counts the marketing pods and the control pod. chief_of_staff is of the
        # office, which has its own cap (docs/CONTRACTS.md section 27.1), so the Foundation set
        # counts 11 here and the 13th counted agent is the second new wake.
        merged_state(self.repo)
        self.plan_pr(wake=["attribution_specialist", "experimentation_specialist"])
        out = self.assertFails("cap", subject=".claude/agents")
        self.assertIn("13 agents awake; the cap is 12", out)

    def test_the_office_is_not_counted_toward_the_phase_cap(self):
        merged_state(self.repo)
        self.plan_pr(wake=["attribution_specialist"])
        out = self.assertPasses()
        self.assertIn("12 agents awake, cap 12 (first rollout phase)", out)
        self.assertIn("1 of the office department awake, cap 1 (not counted above)", out)

    def test_cap_25_through_week_13_then_30(self):
        merged_state(self.repo, last_phase=1, canvas_gate="yes")
        self.plan_pr(wake=["crm_email_push_specialist", "retention_winback_specialist"],
                     phase_name=phase(FREE, 2)["name"])
        out = self.assertFails("cap", now=days_after(97))
        self.assertIn("26 agents awake; the cap is 25 (week 13", out)
        out = self.assertPasses(now=days_after(98))
        self.assertIn("cap 30 (week 14", out)

    # Departments with their own cap and phases (the office, finance).

    def test_finance_wakes_in_the_first_phase_of_every_product_type(self):
        for product_type in spec.product_types(ROOT):
            with self.subTest(product_type=product_type):
                self.repo.close()
                self.repo = TempRepo.from_template()
                merged_state(self.repo, product_type=product_type)
                self.plan_pr(wake=["finance_lead"], product_type=product_type)
                out = self.assertPasses()
                self.assertIn("11 agents awake, cap 12 (first rollout phase)", out)
                self.assertIn("1 of the office department awake, cap 1 (not counted above)", out)
                self.assertIn("1 of the finance department awake, cap 2 (not counted above)", out)
                self.assertIn("newly awake: finance_lead", out)

    def test_every_department_agent_has_a_phase_in_every_rollout(self):
        """An agent of a department with its own cap can wake only through a phase of that
        department, so each rollout must list every such agent, and name a real phase in from."""
        pods = dict((d["id"], d["pods"]) for d in spec.departments(ROOT))
        for product_type in spec.product_types(ROOT):
            rollout = spec.rollout(product_type, ROOT)
            names = [ph["name"] for ph in rollout["phases"]]
            rows = spec.department_rollout(product_type, ROOT)
            self.assertEqual([r["department"] for r in rows], ["office", "finance"])
            for row in rows:
                with self.subTest(product_type=product_type, department=row["department"]):
                    members = sorted(a["id"] for a in spec.agents(ROOT) if a["pod"] in pods[row["department"]])
                    listed = sorted(i for ph in row["phases"] for i in ph["agents"])
                    self.assertEqual(listed, members)
                    self.assertIsInstance(row["cap"], int)
                    self.assertGreaterEqual(row["cap"], len(members))
                    for ph in row["phases"]:
                        self.assertIn(ph["from"], names)
                        self.assertTrue(ph["name"])

    def test_cap_uses_head_commit_date_without_now_date(self):
        merged_state(self.repo, day0="2025-01-06", last_phase=1, canvas_gate="yes")
        self.plan_pr(wake=["crm_email_push_specialist", "retention_winback_specialist"],
                     phase_name=phase(FREE, 2)["name"], day0="2025-01-06",
                     commit_date="2025-04-13T12:00:00+00:00")  # day 97, week 13
        code, out, _ = self.repo.run_check(CHECK, PLAN)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL cap", out)
        self.repo.commit("later commit", date="2025-04-14T12:00:00+00:00")  # day 98, week 14
        code, out, _ = self.repo.run_check(CHECK, PLAN)
        self.assertEqual(code, 0, out)

    def test_future_commit_date_does_not_raise_the_cap(self):
        today = datetime.datetime.now(datetime.timezone.utc).date()
        day0 = (today - datetime.timedelta(days=10)).isoformat()
        merged_state(self.repo, day0=day0, last_phase=1, canvas_gate="yes")
        self.plan_pr(wake=["crm_email_push_specialist", "retention_winback_specialist"],
                     phase_name=phase(FREE, 2)["name"], day0=day0,
                     commit_date="2099-01-01T00:00:00+00:00")
        code, out, _ = self.repo.run_check(CHECK, PLAN)
        self.assertEqual(code, 1, out)
        self.assertIn("the cap is 25", out)

    def test_now_date_is_ignored_inside_github_actions(self):
        merged_state(self.repo, day0="2025-01-06", last_phase=1, canvas_gate="yes")
        self.plan_pr(wake=["crm_email_push_specialist", "retention_winback_specialist"],
                     phase_name=phase(FREE, 2)["name"], day0="2025-01-06",
                     commit_date="2025-04-13T12:00:00+00:00")
        self.assertFails("cap", now="2026-01-01", extra_env={"GITHUB_ACTIONS": "true"})

    # Canvas gate.

    def test_channel_agent_needs_canvas_gate(self):
        merged_state(self.repo)
        self.plan_pr(wake=["head_organic"], phase_name=phase(FREE, 1)["name"])
        self.assertFails("wake-channel", subject=".claude/agents/head_organic.md")

    def test_canvas_gate_flipped_in_same_pr_is_not_enough(self):
        merged_state(self.repo)
        self.plan_pr(wake=["head_organic"], phase_name=phase(FREE, 1)["name"], canvas_gate="yes")
        self.assertFails("wake-channel", subject=".claude/agents/head_organic.md")

    def test_channel_agent_wakes_after_gate_merged(self):
        merged_state(self.repo, canvas_gate="yes")
        self.plan_pr(wake=["head_organic", "head_lifecycle"], phase_name=phase(FREE, 1)["name"])
        self.assertPasses()

    def test_invalid_canvas_gate_value_fails(self):
        merged_state(self.repo)
        self.plan_pr(canvas_gate="maybe")
        self.assertFails("canvas-gate", subject="canvas_gate")

    # Frozen Day 0 fields.

    def test_day0_may_not_change(self):
        merged_state(self.repo)
        self.plan_pr(day0="2026-07-01")
        self.assertFails("day0", subject="day0")

    def test_product_type_may_not_change(self):
        merged_state(self.repo)
        self.plan_pr(product_type="Mobile app", phase_name=first_phase("Mobile app"))
        self.assertFails("product-type", subject="product_type")

    def test_blanking_the_enable_list_after_day0_fails(self):
        """Regression (review F6, github_git): a plan PR that moves every agent back to
        agents-dormant and writes the empty enable list was 'not applicable'."""
        merged_state(self.repo)
        awake = agents_through(FREE, 0)
        self.repo.branch(PLAN)
        for a in awake:
            self.repo.pause(a)
        self.repo.write("memory/enable-list.yaml", enable_list_text())
        self.repo.commit("blank")
        out = self.assertFails("day0", subject="day0")
        self.assertNotIn("not applicable", out)
        self.assertIn("FAIL product-type product_type", out)
        self.assertIn("FAIL control-moved .claude/agents/budget_controller.md", out)

    def test_control_agent_may_not_be_paused(self):
        merged_state(self.repo, last_phase=1, canvas_gate="yes")
        self.plan_pr(pause=["agent_evaluator"])
        self.assertFails("control-moved", subject=".claude/agents/agent_evaluator.md")

    def test_control_agent_in_paused_list_fails(self):
        merged_state(self.repo, last_phase=1, canvas_gate="yes")
        self.plan_pr(paused_list=["claims_fact_checker"])
        self.assertFails("control-moved", subject="paused: claims_fact_checker")


class ShippedEnableListTest(unittest.TestCase):
    """The shipped memory/enable-list.yaml is the before-Day-0 state the check expects."""

    @template_seed_only("the shipped blank enable list")
    def test_shipped_file(self):
        import os
        from tests.checks import gitrepo
        from lib import miniyaml
        path = os.path.join(gitrepo.ROOT, "memory", "enable-list.yaml")
        if not os.path.isfile(path):
            self.skipTest("memory/enable-list.yaml is not in the template yet")
        data = miniyaml.load(path)
        self.assertEqual(data["product_type"], "")
        self.assertEqual(data["day0"], "")
        self.assertEqual(data["phase"], "")
        self.assertIn(data["canvas_gate"], ("no", ""))
        self.assertEqual(data["awake"], [])
        self.assertEqual(data["paused"], [])


class DepartmentRulesTest(unittest.TestCase):
    """The pure parts of the department rules, on made-up rows: (department, cap, pods, phases)."""

    @classmethod
    def setUpClass(cls):
        import importlib.util
        path = os.path.join(ROOT, "scripts", "checks", "enable-list.py")
        module_spec = importlib.util.spec_from_file_location("enable_list_check", path)
        cls.check = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(cls.check)

    PODS = {"a1": "alpha", "a2": "alpha", "a3": "alpha", "b1": "beta", "m1": "main", "c1": "control"}
    ROLLOUT = {"phases": [{"name": "One", "agents": ["m1"]}, {"name": "Two", "agents": []},
                          {"name": "Three", "agents": []}]}
    ROWS = [("alpha", 2, ["alpha"], [{"name": "A early", "from": "One", "agents": ["a1"]},
                                     {"name": "A late", "from": "Three", "agents": ["a2", "a3", "b1", "m1"]},
                                     {"name": "A never", "from": "Nowhere", "agents": ["a3"]}]),
            ("beta", 0, ["beta"], [{"name": "B", "from": "Two", "agents": ["b1"]}])]

    def pod_of(self, agent_id):
        return self.PODS.get(agent_id)

    def test_own_cap_takes_only_the_agents_of_a_department_s_pods(self):
        own = self.check._own_cap(["a1", "a2", "b1", "m1", "c1", "nobody"], self.ROWS, self.pod_of)
        self.assertEqual(own, {"a1": "alpha", "a2": "alpha", "b1": "beta"})

    def test_counts_against_each_cap(self):
        own = self.check._own_cap(["a1", "a2", "a3", "b1", "m1"], self.ROWS, self.pod_of)
        self.assertEqual(self.check._department_counts(own, self.ROWS), [("alpha", 3, 2), ("beta", 1, 0)])

    def test_a_department_phase_opens_with_the_rollout_phase_it_names(self):
        wakes = self.check._department_wakes
        self.assertEqual(wakes(self.ROWS, self.ROLLOUT, 0, self.pod_of), {"a1"})
        self.assertEqual(wakes(self.ROWS, self.ROLLOUT, 1, self.pod_of), {"a1", "b1"})
        # b1 and m1 are listed by alpha but are not of its pods; a phase from an unknown name never opens.
        self.assertEqual(wakes(self.ROWS, self.ROLLOUT, 2, self.pod_of), {"a1", "a2", "a3", "b1"})

    def test_rows_fail_closed(self):
        from lib import spec as spec_lib
        saved = spec_lib.departments, spec_lib.department_rollout
        try:
            spec_lib.departments = lambda root=None, pack=None: [{"id": "alpha", "pods": ["alpha", 7]}]
            spec_lib.department_rollout = lambda product_type, root=None: [
                {"department": "alpha", "cap": "3", "phases": [{"name": "A", "from": "One", "agents": ["a1"]}, "junk"]},
                {"department": "ghost", "cap": 5, "phases": None},
                {"department": "alpha", "cap": True},
                {"department": "alpha", "cap": -1},
                {"department": "alpha", "cap": 2}]
            rows = self.check._department_rows("any", ROOT)
        finally:
            spec_lib.departments, spec_lib.department_rollout = saved
        self.assertEqual([(d, cap, pods) for d, cap, pods, _ in rows],
                         [("alpha", 0, ["alpha"]), ("ghost", 5, []), ("alpha", 0, ["alpha"]),
                          ("alpha", 0, ["alpha"]), ("alpha", 2, ["alpha"])])
        self.assertEqual(rows[0][3], [{"name": "A", "from": "One", "agents": ["a1"]}])
        self.assertEqual(rows[1][3], [])


if __name__ == "__main__":
    unittest.main()
