"""scripts/export_agents.py and scripts/export_agents.sh: modes, drift check, determinism."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(ROOT, "scripts", "export_agents.py")
WRAPPER = os.path.join(ROOT, "scripts", "export_agents.sh")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from lib import spec  # noqa: E402
from tests.repo_state import IN_PRODUCT, seed_read  # noqa: E402

ROLE_VARS = ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS", "CLAUDE_PROJECT_DIR", "MKT_HOOK_TEST")
# One file for each agent of design/spec.json. The count is the spec's, never a number written here.
AGENTS = len(spec.agent_ids(ROOT))


def clean_env(**extra):
    env = dict((k, v) for k, v in os.environ.items() if k not in ROLE_VARS)
    env.update(extra)
    return env


def run(args, script=SCRIPT, env=None, cwd=None):
    cmd = [script] + list(args) if script.endswith(".sh") else [sys.executable, script] + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, env=env or clean_env(), cwd=cwd or ROOT,
                       timeout=120)
    return p.returncode, p.stdout, p.stderr


def read_dir(d):
    out = {}
    for name in sorted(os.listdir(d)):
        with open(os.path.join(d, name), "rb") as f:
            out[name] = f.read()
    return out


def committed_agents():
    """The committed agent files by name: agents-dormant/, plus .claude/agents/ in a product
    past Day 0 (a wake moves the file unchanged)."""
    out = read_dir(os.path.join(ROOT, "agents-dormant"))
    awake = os.path.join(ROOT, ".claude", "agents")
    if os.path.isdir(awake):
        out.update({n: b for n, b in read_dir(awake).items() if n.endswith(".md")})
    return dict(sorted(out.items()))


def seed_agents():
    """The agent files by name as the template ships them: rendered with the template's seed
    model map (a product's own map changes the model: lines, the week-4 model decision)."""
    import export_agents
    import json
    models = json.loads(seed_read("design/agent-models.json"))
    rendered = export_agents.render_all(spec.load_spec(ROOT), None, models)
    return dict((aid + ".md", text.encode("utf-8")) for aid, text in sorted(rendered.items()))


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-agents-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_scripts_are_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        self.assertTrue(os.access(WRAPPER, os.X_OK))

    def test_check_passes_on_committed_output(self):
        code, out, err = run(["--check"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("%d agent file(s) match" % AGENTS, out)

    def test_wrapper_check_passes_from_another_directory(self):
        code, out, err = run(["--check"], script=WRAPPER, cwd=self.tmp)
        self.assertEqual(code, 0, out + err)

    def test_check_passes_in_doer_and_control_roles(self):
        for env in (clean_env(ROLE="doer"), clean_env(ROLE="control"), clean_env(GITHUB_ACTIONS="true")):
            code, out, err = run(["--check"], env=env)
            self.assertEqual(code, 0, out + err)

    def test_out_matches_committed_files(self):
        code, out, err = run(["--out", self.tmp])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(read_dir(self.tmp), committed_agents())

    def test_deterministic_across_two_runs(self):
        a, b = os.path.join(self.tmp, "a"), os.path.join(self.tmp, "b")
        self.assertEqual(run(["--out", a])[0], 0)
        self.assertEqual(run(["--out", b])[0], 0)
        da, db = read_dir(a), read_dir(b)
        self.assertEqual(len(da), AGENTS)
        self.assertEqual(da, db)

    def test_check_fails_after_one_byte_edit(self):
        self.assertEqual(run(["--out", self.tmp])[0], 0)
        self.assertEqual(run(["--check", "--out", self.tmp])[0], 0)
        path = os.path.join(self.tmp, "content_writer.md")
        with open(path, "rb") as f:
            data = bytearray(f.read())
        i = data.index(b"MISSION") + 1
        data[i] = ord("x")
        with open(path, "wb") as f:
            f.write(bytes(data))
        code, out, err = run(["--check", "--out", self.tmp])
        self.assertEqual(code, 1, out + err)
        self.assertIn("content_writer.md (differs)", out)
        self.assertNotIn("cmo.md", out)

    def test_check_does_not_write(self):
        self.assertEqual(run(["--out", self.tmp])[0], 0)
        path = os.path.join(self.tmp, "cmo.md")
        with open(path, "ab") as f:
            f.write(b"x")
        os.remove(os.path.join(self.tmp, "head_paid.md"))
        before = read_dir(self.tmp)
        code, out, _ = run(["--check", "--out", self.tmp])
        self.assertEqual(code, 1)
        self.assertIn("cmo.md (differs)", out)
        self.assertIn("head_paid.md (missing)", out)
        self.assertEqual(read_dir(self.tmp), before)

    def test_check_flags_stray_file(self):
        self.assertEqual(run(["--out", self.tmp])[0], 0)
        with open(os.path.join(self.tmp, "ghost_agent.md"), "w") as f:
            f.write("x\n")
        code, out, _ = run(["--check", "--out", self.tmp])
        self.assertEqual(code, 1)
        self.assertIn("ghost_agent.md (not an agent in design/spec.json)", out)

    def test_write_repairs_drift(self):
        self.assertEqual(run(["--out", self.tmp])[0], 0)
        path = os.path.join(self.tmp, "seo_strategist.md")
        with open(path, "wb") as f:
            f.write(b"broken\n")
        code, out, _ = run(["--out", self.tmp])
        self.assertEqual(code, 0)
        self.assertIn("seo_strategist.md", out)
        self.assertIn("1 file(s) written, %d unchanged" % (AGENTS - 1), out)
        self.assertEqual(run(["--check", "--out", self.tmp])[0], 0)

    def test_ids_limits_the_run(self):
        code, out, err = run(["--ids", "cmo,budget_controller", "--out", self.tmp])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sorted(os.listdir(self.tmp)), ["budget_controller.md", "cmo.md"])
        code, out, _ = run(["--check", "--ids", "cmo", "--out", self.tmp])
        self.assertEqual(code, 0, out)
        code, out, _ = run(["--check", "--out", self.tmp])
        self.assertEqual(code, 1)
        self.assertIn("head_pmm.md (missing)", out)

    def test_unknown_id_is_a_usage_error(self):
        code, _, err = run(["--ids", "cmo,nobody", "--out", self.tmp])
        self.assertEqual(code, 2)
        self.assertIn("unknown agent id: nobody", err)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_writes_refused_outside_owner_local(self):
        for env in (clean_env(ROLE="doer"), clean_env(ROLE="control"), clean_env(CLAUDE_CODE_REMOTE="true")):
            code, _, err = run(["--out", self.tmp], env=env)
            self.assertEqual(code, 2)
            self.assertIn("owner-only", err)
        self.assertEqual(os.listdir(self.tmp), [])


class ModelMapTest(unittest.TestCase):
    """D7: the model: line comes from design/agent-models.json, so the week-4 model decision PR
    edits that file and re-exports instead of making --check report drift."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-agents-models-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_models(self, data):
        import json
        path = os.path.join(self.tmp, "models.json")
        with open(path, "w") as f:
            json.dump(data, f)
        return path

    def test_shipped_map_has_every_agent_at_sonnet(self):
        import json
        import export_agents
        data = json.loads(seed_read("design/agent-models.json"))
        self.assertEqual(sorted(data), sorted(spec.agent_ids(ROOT)))
        self.assertEqual(set(data.values()), {"sonnet"})
        with open(os.path.join(ROOT, "design", "agent-models.json"), encoding="utf-8") as f:
            live = json.load(f)
        if IN_PRODUCT:
            # A product's map changes with its model decisions; it still names spec agents and aliases only.
            self.assertLessEqual(set(live), set(spec.agent_ids(ROOT)))
            self.assertLessEqual(set(live.values()), set(export_agents.MODEL_ALIASES))
        else:
            self.assertEqual(live, data)

    def test_map_sets_the_model_line_only(self):
        models = self.write_models({"cmo": "opus", "seo_strategist": "haiku"})
        out = os.path.join(self.tmp, "out")
        code, o, e = run(["--out", out, "--models", models])
        self.assertEqual(code, 0, o + e)
        base = seed_agents()
        if not IN_PRODUCT:
            self.assertEqual(base, committed_agents())
        got = read_dir(out)
        for name in sorted(base):
            with self.subTest(agent=name):
                if name in ("cmo.md", "seo_strategist.md"):
                    want = {"cmo.md": b"model: opus\n", "seo_strategist.md": b"model: haiku\n"}[name]
                    self.assertEqual(got[name], base[name].replace(b"model: sonnet\n", want, 1))
                    self.assertNotEqual(got[name], base[name])
                else:
                    self.assertEqual(got[name], base[name])
        # The re-exported files pass the check against the same map, and drift against the default.
        self.assertEqual(run(["--check", "--out", out, "--models", models])[0], 0)
        if IN_PRODUCT:
            # A product's own map is live data (it may equal this test's map); drift is checked
            # against the template's seed map, the default the template ships.
            import json
            seed_map = os.path.join(self.tmp, "seed-models.json")
            with open(seed_map, "w") as f:
                json.dump(json.loads(seed_read("design/agent-models.json")), f)
            self.assertEqual(run(["--check", "--out", out, "--models", seed_map])[0], 1)
        else:
            self.assertEqual(run(["--check", "--out", out])[0], 1)

    def test_bad_maps_are_refused(self):
        for data in ({"nobody": "opus"}, {"cmo": "gpt"}, ["cmo"]):
            with self.subTest(data=data):
                code, o, e = run(["--check", "--models", self.write_models(data)])
                self.assertEqual(code, 2, o + e)
        code, o, e = run(["--check", "--models", os.path.join(self.tmp, "missing.json")])
        self.assertEqual(code, 2, o + e)


class AwakeLayoutTest(unittest.TestCase):
    """Without --out, a woken agent is checked in .claude/agents/ (a product repository)."""

    def setUp(self):
        self.repo = tempfile.mkdtemp(prefix="mkt-agents-repo-")
        os.makedirs(os.path.join(self.repo, "scripts", "lib"))
        os.makedirs(os.path.join(self.repo, "design"))
        os.makedirs(os.path.join(self.repo, ".claude", "agents"))
        shutil.copy(SCRIPT, os.path.join(self.repo, "scripts"))
        for name in os.listdir(os.path.join(ROOT, "scripts", "lib")):
            if name.endswith(".py"):
                shutil.copy(os.path.join(ROOT, "scripts", "lib", name), os.path.join(self.repo, "scripts", "lib"))
        shutil.copy(os.path.join(ROOT, "design", "spec.json"), os.path.join(self.repo, "design"))
        os.makedirs(os.path.join(self.repo, "agents-dormant"))   # every agent dormant, as the template ships them
        for name, data in seed_agents().items():
            with open(os.path.join(self.repo, "agents-dormant", name), "wb") as f:
                f.write(data)
        with open(os.path.join(self.repo, ".claude", "agents", ".gitkeep"), "w"):
            pass
        self.script = os.path.join(self.repo, "scripts", "export_agents.py")

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)

    def wake(self, aid):
        os.rename(os.path.join(self.repo, "agents-dormant", aid + ".md"),
                  os.path.join(self.repo, ".claude", "agents", aid + ".md"))

    def test_woken_agents_still_pass(self):
        for aid in spec.foundation_agents("Free online tool", ROOT):
            self.wake(aid)
        code, out, err = run(["--check"], script=self.script, cwd=self.repo)
        self.assertEqual(code, 0, out + err)

    def test_edited_awake_file_drifts_and_write_repairs_in_place(self):
        self.wake("cmo")
        awake = os.path.join(self.repo, ".claude", "agents", "cmo.md")
        with open(awake, "a") as f:
            f.write("extra\n")
        code, out, _ = run(["--check"], script=self.script, cwd=self.repo)
        self.assertEqual(code, 1)
        self.assertIn(os.path.join(".claude", "agents", "cmo.md") + " (differs)", out)
        code, out, err = run([], script=self.script, cwd=self.repo)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "agents-dormant", "cmo.md")))
        self.assertEqual(run(["--check"], script=self.script, cwd=self.repo)[0], 0)

    def test_file_in_both_places_fails(self):
        shutil.copy(os.path.join(self.repo, "agents-dormant", "cmo.md"),
                    os.path.join(self.repo, ".claude", "agents", "cmo.md"))
        code, _, err = run(["--check"], script=self.script, cwd=self.repo)
        self.assertEqual(code, 1)
        self.assertIn("present in both", err)
        code, _, err = run([], script=self.script, cwd=self.repo)
        self.assertEqual(code, 1)

    def test_missing_file_fails_check(self):
        os.remove(os.path.join(self.repo, "agents-dormant", "pr_specialist.md"))
        code, out, _ = run(["--check"], script=self.script, cwd=self.repo)
        self.assertEqual(code, 1)
        self.assertIn(os.path.join("agents-dormant", "pr_specialist.md") + " (missing)", out)


class RenderTest(unittest.TestCase):
    """In-process checks of the renderer."""

    @classmethod
    def setUpClass(cls):
        import export_agents
        cls.ea = export_agents
        cls.sp = spec.load_spec(ROOT)

    def test_render_all_is_sorted_and_complete(self):
        out = self.ea.render_all(self.sp)
        self.assertEqual(list(out), sorted(a["id"] for a in self.sp["agents"]))

    def test_long_mission_is_rejected(self):
        a = dict(self.sp["agents"][0])
        a["mission"] = "x" * 240
        with self.assertRaises(self.ea.ExportError):
            self.ea.description(a)

    def test_quote_in_mission_is_rejected(self):
        a = dict(self.sp["agents"][0])
        a["mission"] = 'Say "hi".'
        with self.assertRaises(self.ea.ExportError):
            self.ea.description(a)

    def test_spec_text_has_no_trailing_newline_and_empty_lists_render(self):
        a = dict(self.sp["agents"][1])
        a["objectives"] = []
        text = self.ea.spec_text(a, self.sp)
        self.assertFalse(text.endswith("\n"))
        self.assertIn("\nOBJECTIVES\n\n\nKPIs (report weekly: target vs actual)\n", text)


if __name__ == "__main__":
    unittest.main()
