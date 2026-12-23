"""scripts/gen_agents.py and scripts/gen_agents.sh: byte-for-byte reproduction, the --check drift
mode, trust sources, roles, and a wake through scripts/wake.sh staying drift-free.

Every run that writes works on a temporary copy of the repository's generator files and scripts/.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from tests.generator.support import (
    ROOT, SEED_TRUST, clean_env, copy_tree, gen_agents, git, git_init, miniyaml, read, recorded_trust, run_gen,
    snapshot_files, spec, trust_text,
)
from tests.repo_state import IN_PRODUCT

# One file for each agent of design/spec.json, and policy/scopes.yaml.
AGENTS = len(spec()["agents"])
FILES = AGENTS + 1


class InProcess(unittest.TestCase):
    def test_generator_reproduces_every_committed_file_byte_for_byte(self):
        sp, _models, awake, rendered = gen_agents.load_inputs(ROOT)
        self.assertEqual(len(rendered), AGENTS)
        for aid, data in rendered.items():
            rel = ("%s/%s.md" % (".claude/agents" if aid in awake else "agents-dormant", aid))
            with self.subTest(file=rel):
                self.assertEqual(read(os.path.join(ROOT, *rel.split("/")), "rb"), data)
        # A product regenerates policy/scopes.yaml after a promotion: the output for the levels it records.
        trust = recorded_trust(sp) if IN_PRODUCT else gen_agents.seed_trust(sp)
        self.assertEqual(read(os.path.join(ROOT, "policy", "scopes.yaml"), "rb"),
                         gen_agents.render_scopes(sp, trust).encode("utf-8"))

    def test_same_content_as_export_agents(self):
        import export_agents
        sp = spec()
        models = export_agents.load_models(os.path.join(ROOT, "design", "agent-models.json"),
                                           set(a["id"] for a in sp["agents"]))
        _sp, _m, _awake, rendered = gen_agents.load_inputs(ROOT)
        exported = export_agents.render_all(sp, None, models)
        self.assertEqual(sorted(rendered), sorted(exported))
        for aid in exported:
            self.assertEqual(rendered[aid], exported[aid].encode("utf-8"), aid)

    def test_check_tree_on_the_repository_is_clean(self):
        sp = spec()
        trust = recorded_trust(sp) if IN_PRODUCT else gen_agents.seed_trust(sp)
        findings, notes = gen_agents.check_tree(ROOT, trust, "seed")
        self.assertEqual((findings, notes), ([], []))


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-gen-")
        self.root = copy_tree(os.path.join(self.tmp, "repo"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def edit_one_byte(self, rel):
        data = bytearray(read(self.path(rel), "rb"))
        i = len(data) // 2
        data[i] = ord("X") if data[i] != ord("X") else ord("Y")
        with open(self.path(rel), "wb") as f:
            f.write(bytes(data))

    def test_scripts_are_executable_and_the_wrapper_runs_from_anywhere(self):
        for name in ("gen_agents.py", "gen_agents.sh"):
            self.assertTrue(os.access(os.path.join(ROOT, "scripts", name), os.X_OK), name)
        p = subprocess.run([os.path.join(self.root, "scripts", "gen_agents.sh"), "--check"], cwd=self.tmp,
                           env=clean_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout.decode() + p.stderr.decode())
        self.assertIn(b"%d agent file(s) and policy/scopes.yaml match the generator" % AGENTS, p.stdout)

    def test_check_passes_on_a_copy_with_each_trust_source(self):
        code, out, err = run_gen(self.root, "--check")
        self.assertEqual(code, 0, out + err)
        self.assertIn("trust levels from the levels policy/scopes.yaml records", out)
        code, out, err = run_gen(self.root, "--check", "--trust", SEED_TRUST)
        self.assertEqual(code, 0, out + err)
        self.assertIn("control/trust.yaml from %s" % SEED_TRUST, out)
        os.remove(self.path("policy/scopes.yaml"))
        code, out, err = run_gen(self.root, "--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("the seed levels of docs/CONTRACTS.md section 7", out)
        self.assertIn("policy/scopes.yaml (missing)", out)

    def test_writes_reproduce_the_committed_files_byte_for_byte(self):
        before = snapshot_files(self.root)
        for name in os.listdir(self.path("agents-dormant")):
            os.remove(os.path.join(self.path("agents-dormant"), name))
        os.remove(self.path("policy/scopes.yaml"))
        code, out, err = run_gen(self.root)
        self.assertEqual(code, 0, out + err)
        self.assertIn("%d file(s) written, 0 unchanged" % FILES, out)
        self.assertEqual(snapshot_files(self.root), before)
        code, out, err = run_gen(self.root)
        self.assertIn("0 file(s) written, %d unchanged" % FILES, out)
        self.assertEqual(snapshot_files(self.root), before)

    def test_one_byte_edit_drifts_and_a_write_repairs_it(self):
        for rel in ("agents-dormant/content_writer.md", "policy/scopes.yaml"):
            with self.subTest(file=rel):
                good = read(self.path(rel), "rb")
                self.edit_one_byte(rel)
                before = snapshot_files(self.root)
                code, out, err = run_gen(self.root, "--check", "--trust", SEED_TRUST)
                self.assertEqual(code, 1, out + err)
                self.assertIn("1 file(s) drifted", out)
                self.assertIn(rel + " (", out)
                self.assertEqual(snapshot_files(self.root), before, "--check writes nothing")
                code, out, err = run_gen(self.root, "--trust", SEED_TRUST)
                self.assertEqual(code, 0, out + err)
                self.assertIn("wrote " + rel, out)
                self.assertEqual(read(self.path(rel), "rb"), good)
                self.assertEqual(run_gen(self.root, "--check", "--trust", SEED_TRUST)[0], 0)

    def test_wrong_folder_duplicate_and_stray_files(self):
        os.rename(self.path("agents-dormant/cmo.md"), self.path(".claude/agents/cmo.md"))
        code, out, _err = run_gen(self.root, "--check")
        self.assertEqual(code, 1)
        self.assertIn(".claude/agents/cmo.md (in the wrong folder: memory/enable-list.yaml lists cmo as not awake", out)
        before = snapshot_files(self.root)
        code, _out, err = run_gen(self.root)
        self.assertEqual(code, 1)
        self.assertIn("nothing written", err)
        self.assertEqual(snapshot_files(self.root), before)
        shutil.copyfile(self.path(".claude/agents/cmo.md"), self.path("agents-dormant/cmo.md"))
        code, out, _err = run_gen(self.root, "--check")
        self.assertIn(".claude/agents/cmo.md (a second copy of agents-dormant/cmo.md)", out)
        os.remove(self.path(".claude/agents/cmo.md"))
        with open(self.path("agents-dormant/not_an_agent.md"), "w") as f:
            f.write("x\n")
        code, out, _err = run_gen(self.root, "--check")
        self.assertEqual(code, 1)
        self.assertIn("agents-dormant/not_an_agent.md (not an agent in design/spec.json)", out)
        code, _out, err = run_gen(self.root)
        self.assertEqual(code, 0)
        self.assertIn("warning: agents-dormant/not_an_agent.md", err)

    def test_awake_agents_live_in_claude_agents(self):
        """An enable list that names agents puts their files in .claude/agents/; the content is the same."""
        data = miniyaml.loads(read(self.path("memory/enable-list.yaml")))
        data["awake"] = ["cmo", "head_pmm"]
        with open(self.path("memory/enable-list.yaml"), "w") as f:
            f.write(miniyaml.dumps(data))
        code, out, _err = run_gen(self.root, "--check")
        self.assertEqual(code, 1)
        self.assertIn("agents-dormant/cmo.md (in the wrong folder: memory/enable-list.yaml lists cmo as awake", out)
        for aid in ("cmo", "head_pmm"):
            os.rename(self.path("agents-dormant/%s.md" % aid), self.path(".claude/agents/%s.md" % aid))
        self.assertEqual(run_gen(self.root, "--check")[0], 0)

    def test_writes_refused_under_a_role_and_check_allowed(self):
        os.remove(self.path("policy/scopes.yaml"))
        before = snapshot_files(self.root)
        for env in ({"ROLE": "doer"}, {"ROLE": "control"}, {"ROLE": "anything"}, {"CLAUDE_CODE_REMOTE": "true"},
                    {"GITHUB_ACTIONS": "true"}):
            with self.subTest(env=env):
                code, _out, err = run_gen(self.root, **env)
                self.assertEqual(code, 2)
                self.assertRegex(err, r"owner tool")
                self.assertEqual(snapshot_files(self.root), before)
                code, out, _err = run_gen(self.root, "--check", **env)
                self.assertEqual(code, 1, out)
                self.assertIn("policy/scopes.yaml (missing)", out)

    def test_usage_errors(self):
        self.assertEqual(run_gen(self.root, "--trust", SEED_TRUST, "--trust-ref", "x")[0], 2)
        code, _out, err = run_gen(self.root, "--trust", os.path.join(self.tmp, "nope.yaml"))
        self.assertEqual(code, 2)
        self.assertIn("cannot be read", err)
        data = miniyaml.loads(read(self.path("memory/enable-list.yaml")))
        data["awake"] = ["not_an_agent"]
        with open(self.path("memory/enable-list.yaml"), "w") as f:
            f.write(miniyaml.dumps(data))
        code, _out, err = run_gen(self.root, "--check")
        self.assertEqual(code, 2)
        self.assertIn("not_an_agent", err)

    def test_trust_from_mkt_copy_and_from_a_git_ref(self):
        os.makedirs(self.path(".mkt/control-memory"))
        with open(self.path(".mkt/control-memory/trust.yaml"), "w") as f:
            f.write(trust_text(levels={"content_writer": "L2"}))
        code, out, err = run_gen(self.root, "--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("copied to .mkt/control-memory/trust.yaml", out)
        self.assertIn("content_writer L0 -> L2", out)
        code, out, err = run_gen(self.root)
        self.assertEqual(code, 0, err)
        scopes = miniyaml.loads(read(self.path("policy/scopes.yaml")))
        cw = [g for g in scopes["grants"] if g["lane"] == "webflow:wl" and g["agent"] == "content_writer"][0]
        self.assertEqual((cw["at_level"], cw["effective"]), ("WL", gen_agents.NOT_GRANTED))
        shutil.rmtree(self.path(".mkt"))
        # Without a copy, the levels the file records stay (a regeneration keeps them).
        self.assertEqual(run_gen(self.root, "--check")[0], 0)

        git_init(self.root)
        git(self.root, "checkout", "-q", "--orphan", "control-state")
        git(self.root, "rm", "-rq", "--cached", ".")
        os.makedirs(self.path("control"))
        with open(self.path("control/trust.yaml"), "w") as f:
            f.write(trust_text(levels={"content_writer": "L1"}))
        git(self.root, "add", "control/trust.yaml")
        git(self.root, "commit", "-q", "-m", "owner: trust")
        git(self.root, "checkout", "-q", "-f", "main")
        code, out, _err = run_gen(self.root, "--check", "--trust-ref", "control-state")
        self.assertEqual(code, 1)
        self.assertIn("control/trust.yaml at control-state", out)
        self.assertIn("content_writer L2 -> L1", out)
        self.assertEqual(run_gen(self.root, "--trust-ref", "control-state")[0], 0)
        self.assertEqual(run_gen(self.root, "--check", "--trust-ref", "control-state")[0], 0)
        code, _out, err = run_gen(self.root, "--check", "--trust-ref", "no-such-branch")
        self.assertEqual(code, 2)
        self.assertIn("git fetch origin control-state", err)
        self.assertEqual(run_gen(self.root, "--check", "--trust-ref", "--upload-pack=x")[0], 2)


class WakeStaysDriftFree(unittest.TestCase):
    """A wake or a pause through scripts/wake.sh (git mv plus the enable list) leaves no drift."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-gen-wake-")
        self.root = copy_tree(os.path.join(self.tmp, "repo"))
        git_init(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def script(self, name, *args):
        p = subprocess.run(["bash", os.path.join(self.root, "scripts", name)] + list(args), cwd=self.root,
                           env=clean_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        return p.returncode, p.stdout.decode() + p.stderr.decode()

    def test_wake_and_pause(self):
        code, out = self.script("wake.sh", "wake", "cmo", "chief_of_staff", "head_pmm", "budget_controller")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".claude", "agents", "cmo.md")))
        code, out = self.script("gen_agents.sh", "--check")
        self.assertEqual(code, 0, out)
        code, out = self.script("export_agents.sh", "--check")
        self.assertEqual(code, 0, out)
        status = git(self.root, "status", "--porcelain")
        self.assertNotIn("policy/scopes.yaml", status, "a wake does not change policy/scopes.yaml")
        code, out = self.script("wake.sh", "pause", "head_pmm")
        self.assertEqual(code, 0, out)
        code, out = self.script("gen_agents.sh", "--check")
        self.assertEqual(code, 0, out)
        # A regeneration after the wake writes nothing.
        code, out = self.script("gen_agents.sh")
        self.assertEqual(code, 0, out)
        self.assertIn("0 file(s) written, %d unchanged" % FILES, out)


class SessionPolicy(unittest.TestCase):
    def test_bash_policy_denies_the_generator_to_sessions(self):
        from lib import bash_policy
        self.assertNotIn("gen_agents.sh", bash_policy.DOER_SCRIPTS)
        for cmd in ("scripts/gen_agents.sh", "bash scripts/gen_agents.sh --check", "./scripts/gen_agents.sh --trust x"):
            with self.subTest(cmd=cmd):
                ok, rule, _ = bash_policy.check(cmd, "acme/mkt-demo", ROOT, cwd=ROOT)
                self.assertEqual((ok, rule), (False, "bash-script"))

    def test_python_39_compatible(self):
        py39 = "/usr/bin/python3"
        if not os.path.exists(py39):
            self.skipTest("no system python3")
        for rel in ("scripts/gen_agents.py", "scripts/checks/agents-drift.py"):
            p = subprocess.run([py39, "-c", "import ast,sys; ast.parse(open(sys.argv[1]).read())",
                                os.path.join(ROOT, rel)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(p.returncode, 0, p.stderr.decode())


if __name__ == "__main__":
    unittest.main()
