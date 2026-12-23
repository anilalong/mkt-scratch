"""Structure tests for the check workflows.

PyYAML and actionlint are not available, so a small block-YAML reader covers
the subset these files use: mappings, sequences, quoted and plain scalars,
flow lists and `|` block scalars.
"""

import os
import re
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORKFLOWS = os.path.join(ROOT, ".github", "workflows")
REQUIRED = ["intake-check", "protected-paths", "enable-list", "agents-drift", "mandate-check"]
TYPES = ["opened", "synchronize", "reopened", "labeled", "unlabeled", "edited"]


class YamlSubsetError(ValueError):
    pass


def _strip_comment(line):
    out, quote = [], None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _scalar(v):
    v = v.strip()
    if v.startswith("[") and v.endswith("]"):
        inner = v[1:-1].strip()
        return [_scalar(x) for x in inner.split(",")] if inner else []
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        return v[1:-1]
    if v in ("{}",):
        return {}
    return v


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def load(text):
    if "\t" in text:
        raise YamlSubsetError("tab character")
    raw = text.splitlines()
    lines = []
    for n, line in enumerate(raw):
        lines.append([n + 1, line])
    value, i = _block(lines, _next(lines, 0), None)
    i = _next(lines, i)
    if i < len(lines):
        raise YamlSubsetError("line %d: unexpected content" % lines[i][0])
    return value


def _next(lines, i):
    while i < len(lines):
        s = _strip_comment(lines[i][1])
        if s.strip():
            return i
        i += 1
    return i


def _block(lines, i, parent_indent):
    if i >= len(lines):
        return None, i
    ind = _indent(lines[i][1])
    if parent_indent is not None and ind <= parent_indent and not lines[i][1].lstrip().startswith("- "):
        return None, i
    if lines[i][1].lstrip().startswith("- ") or lines[i][1].strip() == "-":
        return _seq(lines, i, ind)
    return _map(lines, i, ind)


def _map(lines, i, ind):
    out = {}
    while True:
        i = _next(lines, i)
        if i >= len(lines):
            return out, i
        n, line = lines[i]
        if _indent(line) < ind:
            return out, i
        if _indent(line) > ind:
            raise YamlSubsetError("line %d: bad indentation" % n)
        s = _strip_comment(line).strip()
        if s.startswith("- "):
            return out, i
        m = re.match(r"^([A-Za-z0-9_.\-]+):(?:\s+(.*))?$", s)
        if not m:
            raise YamlSubsetError("line %d: expected key: value" % n)
        key, rest = m.group(1), (m.group(2) or "").strip()
        if key in out:
            raise YamlSubsetError("line %d: duplicate key %s" % (n, key))
        i += 1
        if rest in ("|", "|-", ">", ">-"):
            body = []
            while i < len(lines) and (not lines[i][1].strip() or _indent(lines[i][1]) > ind):
                body.append(lines[i][1])
                i += 1
            pad = min([_indent(b) for b in body if b.strip()] or [0])
            out[key] = "\n".join(b[pad:] for b in body).strip("\n") + "\n"
        elif rest == "":
            j = _next(lines, i)
            if j < len(lines) and (_indent(lines[j][1]) > ind or
                                   (_indent(lines[j][1]) == ind and lines[j][1].lstrip().startswith("- "))):
                out[key], i = _block(lines, j, ind - 1 if lines[j][1].lstrip().startswith("- ") else ind)
            else:
                out[key] = None
        else:
            out[key] = _scalar(rest)


def _seq(lines, i, ind):
    out = []
    while True:
        i = _next(lines, i)
        if i >= len(lines):
            return out, i
        n, line = lines[i]
        if _indent(line) != ind or not line.lstrip().startswith("-"):
            if _indent(line) > ind:
                raise YamlSubsetError("line %d: bad indentation in list" % n)
            return out, i
        content = _strip_comment(line).strip()[1:].strip()
        if re.match(r"^[A-Za-z0-9_.\-]+:(\s|$)", content):
            lines[i] = [n, " " * (ind + 2) + content]
            item, i = _map(lines, i, ind + 2)
            out.append(item)
        else:
            out.append(_scalar(content))
            i += 1


def read(name):
    with open(os.path.join(WORKFLOWS, name), encoding="utf-8") as f:
        return f.read()


def walk(node, path=()):
    yield path, node
    if isinstance(node, dict):
        for k, v in node.items():
            for x in walk(v, path + (k,)):
                yield x
    elif isinstance(node, list):
        for i, v in enumerate(node):
            for x in walk(v, path + (i,)):
                yield x


class YamlReaderTest(unittest.TestCase):
    def test_reader_handles_the_subset(self):
        doc = load("a: 1\nb:\n  c: [x, y]\n  d:\n    - e: f\n      g: 'h'\n    - plain\nr: |\n  one\n  two\n")
        self.assertEqual(doc, {"a": "1", "b": {"c": ["x", "y"], "d": [{"e": "f", "g": "h"}, "plain"]},
                               "r": "one\ntwo\n"})

    def test_reader_rejects_bad_indentation(self):
        with self.assertRaises(YamlSubsetError):
            load("a:\n  b: 1\n   c: 2\n")
        with self.assertRaises(YamlSubsetError):
            load("a: 1\na: 2\n")


class RequiredCheckWorkflowTest(unittest.TestCase):
    def test_each_required_check(self):
        for check in REQUIRED:
            with self.subTest(check=check):
                text = read(check + ".yml")
                wf = load(text)
                self.assertEqual(wf["name"], check)
                self.assertEqual(sorted(wf["on"].keys()), ["pull_request"])
                pr = wf["on"]["pull_request"]
                self.assertEqual(pr["types"], TYPES)
                # Only pull requests into main: the check code comes from the base commit.
                self.assertEqual(pr["branches"], ["main"])
                for f in ("paths", "paths-ignore", "branches-ignore"):
                    self.assertNotIn(f, pr)
                self.assertEqual(wf["permissions"], {"contents": "read", "pull-requests": "read"})

                self.assertEqual(list(wf["jobs"].keys()), [check], "job id must equal the check name")
                job = wf["jobs"][check]
                self.assertEqual(job["name"], check)
                self.assertTrue(job["runs-on"].startswith("ubuntu-"))
                for path, _node in walk(wf):
                    self.assertNotIn("if", path, "a required check must never be skipped")
                self.assertNotIn("continue-on-error", job)

                steps = job["steps"]
                # The first step fails unless the base is the default branch.
                guard = steps[0]
                self.assertIn("run", guard)
                self.assertEqual(guard["env"]["BASE_REF"], "${{ github.event.pull_request.base.ref }}")
                self.assertEqual(guard["env"]["DEFAULT_BRANCH"], "${{ github.event.repository.default_branch }}")
                self.assertIn("exit 1", guard["run"])
                # No bootstrap: the pull request's own copy of a check never runs.
                for st in steps:
                    self.assertNotIn("HEAD_SHA\"", st.get("run") or "")
                    self.assertNotIn("git checkout", st.get("run") or "")
                uses = [s.get("uses") for s in steps if s.get("uses")]
                self.assertIn("actions/checkout@v4", uses)
                self.assertIn("actions/setup-python@v5", uses)
                checkout = [s for s in steps if s.get("uses") == "actions/checkout@v4"][0]
                self.assertEqual(checkout["with"]["fetch-depth"], "0")
                # The check code runs from the base commit; the PR head is fetched as data.
                self.assertEqual(checkout["with"]["ref"], "${{ github.event.pull_request.base.sha }}")
                self.assertTrue(any("refs/pull/${PR_NUMBER}/head" in (s.get("run") or "") for s in steps))
                py = [s for s in steps if s.get("uses") == "actions/setup-python@v5"][0]
                self.assertEqual(py["with"]["python-version"], "3.12")

                run_steps = [s for s in steps if "python3 scripts/checks/%s.py" % check in (s.get("run") or "")]
                self.assertEqual(len(run_steps), 1)
                env = run_steps[0]["env"]
                self.assertEqual(env["BASE_SHA"], "${{ github.event.pull_request.base.sha }}")
                self.assertEqual(env["HEAD_SHA"], "${{ github.event.pull_request.head.sha }}")
                self.assertEqual(env["HEAD_REF"], "${{ github.head_ref }}")
                self.assertEqual(env["PR_LABELS"], "${{ toJSON(github.event.pull_request.labels.*.name) }}")
                self.assertTrue(os.path.isfile(os.path.join(ROOT, "scripts", "checks", check + ".py")))

                for s in steps:
                    self.assertNotIn("${{", s.get("run") or "", "expressions go through env, not into run")

    def test_run_blocks_are_valid_bash(self):
        for name in [c + ".yml" for c in REQUIRED] + ["tests.yml"]:
            wf = load(read(name))
            for job in wf["jobs"].values():
                for step in job["steps"]:
                    script = step.get("run")
                    if not script:
                        continue
                    proc = subprocess.run(["bash", "-n"], input=script.encode(), stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE)
                    self.assertEqual(proc.returncode, 0, "%s: %s" % (name, proc.stderr.decode()))

    def test_check_scripts_are_executable(self):
        for check in REQUIRED:
            p = os.path.join(ROOT, "scripts", "checks", check + ".py")
            self.assertTrue(os.access(p, os.X_OK), p)


class MandateCheckFirstRunTest(unittest.TestCase):
    """docs/CONTRACTS.md section 29.2, "A repository with no mandate yet": the run step of
    mandate-check.yml answers "not applicable" only when the base commit holds no mandate at all. The
    step is run here with bash in folders that stand for the base checkout."""

    def script(self):
        wf = load(read("mandate-check.yml"))
        steps = [s for s in wf["jobs"]["mandate-check"]["steps"]
                 if "python3 scripts/checks/mandate-check.py" in (s.get("run") or "")]
        self.assertEqual(len(steps), 1)
        return steps[0]["run"]

    def run_step(self, files):
        with tempfile.TemporaryDirectory() as d:
            for rel, text in files.items():
                path = os.path.join(d, *rel.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write(text)
            proc = subprocess.run(["bash", "-e", "-c", self.script()], cwd=d, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT)
            return proc.returncode, proc.stdout.decode()

    def test_a_base_with_no_mandate_at_all_is_not_applicable(self):
        code, out = self.run_step({"scripts/checks/agents-drift.py": "", "policy/README.md": "# Policy\n"})
        self.assertEqual(code, 0, out)
        self.assertIn("mandate-check: not applicable (the base commit holds no mandate and no mandate check", out)

    def test_a_base_with_a_mandate_or_its_loader_and_no_check_fails(self):
        for files in ({"policy/mandate.yaml": "schema: 1\n"}, {"scripts/lib/mandate.py": ""},
                      {"policy/mandate.yaml": "schema: 1\n", "scripts/lib/mandate.py": ""}):
            with self.subTest(files=sorted(files)):
                code, out = self.run_step(files)
                self.assertEqual(code, 1, out)
                self.assertIn("no scripts/checks/mandate-check.py; the check cannot run", out)
                self.assertNotIn("not applicable", out)

    def test_a_base_with_the_check_runs_the_base_s_check(self):
        stub = "import sys\nprint('the check of the base ran')\nsys.exit(3)\n"
        for extra in ({}, {"policy/mandate.yaml": "schema: 1\n", "scripts/lib/mandate.py": ""}):
            with self.subTest(extra=sorted(extra)):
                files = {"scripts/checks/mandate-check.py": stub}
                files.update(extra)
                code, out = self.run_step(files)
                self.assertEqual(code, 3, out)
                self.assertIn("the check of the base ran", out)
                self.assertNotIn("not applicable", out)

    def test_only_this_workflow_has_a_first_run_rule(self):
        for check in REQUIRED:
            text = read(check + ".yml")
            with self.subTest(check=check):
                self.assertEqual("not applicable (the base commit holds no" in text, check == "mandate-check")


class TestsWorkflowTest(unittest.TestCase):
    def test_tests_workflow(self):
        wf = load(read("tests.yml"))
        self.assertEqual(wf["name"], "tests")
        self.assertEqual(sorted(wf["on"]), ["pull_request", "push"])
        # No path filter: every folder is read by some test (see the comment in tests.yml).
        self.assertIsNone(wf["on"]["pull_request"])
        self.assertEqual(wf["on"]["push"], {"branches": ["main"]})
        self.assertEqual(wf["permissions"], {"contents": "read"})

    def test_tests_workflow_cancels_only_older_pull_request_runs(self):
        wf = load(read("tests.yml"))
        self.assertEqual(wf["concurrency"], {
            "group": "tests-${{ github.event_name == 'pull_request' && format('pr-{0}', "
                     "github.event.pull_request.number) || format('run-{0}', github.run_id) }}",
            "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
        })

    def test_tests_workflow_keeps_its_job(self):
        wf = load(read("tests.yml"))
        runs = [s.get("run") or "" for job in wf["jobs"].values() for s in job["steps"]]
        self.assertTrue(any("python3 -m unittest discover -s tests -p 'test_*.py' -t ." in r for r in runs))
        for job in wf["jobs"].values():
            self.assertNotIn(job.get("name"), REQUIRED)
        # The suite takes about 15 minutes on GitHub; 15 was too short (2026-11-06).
        self.assertEqual(wf["jobs"]["unit-tests"]["timeout-minutes"], "25")

    def test_every_workflow_parses(self):
        for name in sorted(os.listdir(WORKFLOWS)):
            if name in [c + ".yml" for c in REQUIRED] + ["tests.yml"]:
                with self.subTest(workflow=name):
                    self.assertIsInstance(load(read(name)), dict)


if __name__ == "__main__":
    unittest.main()
