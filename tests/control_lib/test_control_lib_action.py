"""Structure of .github/actions/control-model/action.yml (docs/CONTRACTS.md section 16.3, steps 2 to 5),
read with the block-YAML reader of tests/checks, and the files it calls."""

import os
import re
import stat
import unittest

from tests.checks.test_checks_workflows import load, walk

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ACTION = os.path.join(ROOT, ".github", "actions", "control-model", "action.yml")


def read_action():
    with open(ACTION, encoding="utf-8") as f:
        return load(f.read())


class ControlModelActionTest(unittest.TestCase):
    def setUp(self):
        self.action = read_action()
        self.steps = self.action["runs"]["steps"]

    def test_composite_with_the_contract_inputs(self):
        self.assertEqual(self.action["name"], "control-model")
        self.assertEqual(self.action["runs"]["using"], "composite")
        inputs = self.action["inputs"]
        self.assertEqual(sorted(inputs), ["max-budget-usd", "max-turns", "name", "prompt", "timeout-seconds",
                                          "vars-file"])
        for key in ("name", "prompt"):
            self.assertEqual(inputs[key]["required"], "true")
        for key, spec in inputs.items():
            self.assertTrue(spec.get("description"), key)

    def test_steps_run_the_scripts_in_order(self):
        runs = [s.get("run", "") for s in self.steps]
        order = ["scripts/fetch_control_memory.sh", "scripts/control/render_prompt.py", "scripts/control/run_model.sh"]
        found = []
        for text in runs:
            for name in order:
                if name in text and "for f in" not in text:
                    found.append(name)
        self.assertEqual(found, order)
        render = [s for s in self.steps if "render_prompt.py" in s.get("run", "") and "for f in" not in s["run"]][0]
        self.assertIn("--out .mkt/control/prompt.md", render["run"])
        model = [s for s in self.steps if "run_model.sh" in s.get("run", "") and "for f in" not in s["run"]][0]
        self.assertEqual(model["env"]["RUN_NAME"], "${{ inputs.name }}")
        self.assertEqual(model["env"]["MKT_CONTROL_TIMEOUT_SECONDS"], "${{ inputs.timeout-seconds }}")
        for flag in ("--name \"$RUN_NAME\"", "--max-turns \"$MAX_TURNS\"", "--max-budget-usd \"$MAX_BUDGET_USD\""):
            self.assertIn(flag, model["run"])

    def test_no_expression_inside_a_run_script(self):
        for s in self.steps:
            if "run" in s:
                with self.subTest(step=s.get("name")):
                    self.assertNotIn("${{", s["run"])
                    self.assertEqual(s.get("shell"), "bash")

    def test_upload_artifact(self):
        uploads = [s for s in self.steps if str(s.get("uses", "")).startswith("actions/upload-artifact@")]
        self.assertEqual(len(uploads), 1)
        up = uploads[0]
        self.assertEqual(up["uses"], "actions/upload-artifact@v4")
        self.assertEqual(up["if"], "always()")
        self.assertEqual(up["with"]["name"], "control-${{ inputs.name }}")
        self.assertEqual(up["with"]["path"], ".mkt/control/")
        self.assertEqual(up["with"]["include-hidden-files"], "true")
        self.assertIs(self.steps[-1], up)

    def test_actions_pinned_to_major_versions(self):
        for path, node in walk(self.action):
            if path and path[-1] == "uses":
                with self.subTest(uses=node):
                    self.assertRegex(node, r"^[a-z0-9-]+/[a-z0-9-]+@v\d+$")

    def test_guard_refuses_the_pull_request_head(self):
        guard = self.steps[0]
        self.assertEqual(guard["env"]["PR_HEAD_SHA"], "${{ github.event.pull_request.head.sha }}")
        self.assertIn('[ "$head" = "$PR_HEAD_SHA" ]', guard["run"])

    def test_called_files_exist(self):
        with open(ACTION, encoding="utf-8") as f:
            text = f.read()
        for rel in sorted(set(re.findall(r"scripts/[A-Za-z0-9_/]+\.(?:sh|py)", text))):
            with self.subTest(file=rel):
                full = os.path.join(ROOT, rel)
                self.assertTrue(os.path.isfile(full), rel)
                self.assertTrue(os.stat(full).st_mode & stat.S_IXUSR, rel)


class ReadmeTest(unittest.TestCase):
    """scripts/control/README.md has a section with one runnable example for every module and CLI in
    scripts/control/, and for scripts/lib/injection.py."""

    def sections(self):
        with open(os.path.join(ROOT, "scripts", "control", "README.md"), encoding="utf-8") as f:
            text = f.read()
        out = {}
        for m in re.finditer(r"^#{2,3} (\S+?):[^\n]*\n(.*?)(?=^#{2,3} |\Z)", text, re.M | re.S):
            out[m.group(1)] = m.group(2)
        return out

    def test_every_module_has_a_section_with_an_example(self):
        secs = self.sections()
        d = os.path.join(ROOT, "scripts", "control")
        names = sorted(n for n in os.listdir(d) if n.endswith((".py", ".sh")) and n != "__init__.py")
        self.assertGreaterEqual(len(names), 22)
        for name in names:
            with self.subTest(module=name):
                self.assertIn(name, secs, "no section for %s" % name)
                blocks = re.findall(r"```bash\n(.*?)```", secs[name], re.S)
                self.assertTrue(blocks, "no example for %s" % name)
                self.assertIn("scripts/control/" + name, "".join(blocks))
        inj = secs.get("scripts/lib/injection.py")
        self.assertIsNotNone(inj)
        self.assertIn("injection.scan_text", "".join(re.findall(r"```bash\n(.*?)```", inj, re.S)))


class ScriptsExecutableTest(unittest.TestCase):
    def test_control_scripts(self):
        d = os.path.join(ROOT, "scripts", "control")
        for name in ("gh.py", "github.py", "state_commit.py", "bundle.py", "verdict.py", "render_prompt.py",
                     "run_model.sh", "switch.py", "limits.py"):
            with self.subTest(script=name):
                path = os.path.join(d, name)
                self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR)
                with open(path, encoding="utf-8") as f:
                    self.assertTrue(f.readline().startswith("#!"))


if __name__ == "__main__":
    unittest.main()
