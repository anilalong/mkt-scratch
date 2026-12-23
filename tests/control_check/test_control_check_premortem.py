"""scripts/control/post_premortem.py: the plan bundle before the model and the marked comment after it
(docs/CONTRACTS.md sections 16.1 and 16.4)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.checks.gitrepo import DATE, TempRepo
from tests.control_check.support import CONTROL, ROOT, SHA, clean_env, good_brief
from tests.control_lib.fakes import FakeGh

sys.path.insert(0, os.path.join(ROOT, "scripts"))

from control import post_premortem, render_prompt  # noqa: E402

SCRIPT = os.path.join(CONTROL, "post_premortem.py")
FIXTURE = os.path.join(ROOT, "tests", "control_lib", "fixtures", "premortem.json")
PLAN = "claude/plan/" + DATE


def tearDownModule():
    TempRepo.cleanup_template()


def fixture(pr=12):
    with open(FIXTURE, encoding="utf-8") as f:
        data = json.load(f)
    data["pr"] = pr
    return data


class PrepareTest(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo.from_template()
        self.tmp = tempfile.mkdtemp(prefix="mkt-pm-")
        self.out = os.path.join(self.tmp, "premortem")

    def tearDown(self):
        self.repo.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def prepare(self):
        e = clean_env(self.repo.env())
        e.update({"BASE_SHA": self.repo.sha("main"), "HEAD_SHA": self.repo.sha("HEAD"), "HEAD_REF": PLAN,
                  "BASE_REF": "main", "PR_NUMBER": "30", "PR_LABELS": '["plan"]',
                  "GITHUB_OUTPUT": os.path.join(self.tmp, "out.txt")})
        p = subprocess.run([sys.executable, SCRIPT, "prepare", "--repo", self.repo.path, "--out-dir", self.out],
                           env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.repo.path)
        outs = ""
        if os.path.exists(os.path.join(self.tmp, "out.txt")):
            with open(os.path.join(self.tmp, "out.txt")) as fh:
                outs = fh.read()
        return p, outs

    def test_bundle_keeps_only_plan_and_briefs(self):
        self.repo.branch(PLAN)
        self.repo.write("plan/2026-w43.md", "# Plan w43\n\nBet 1: hero test.\n")
        self.repo.write("briefs/B-2026w43-01.md", good_brief())
        self.repo.write("drafts/notes.md", "draft text\n")
        self.repo.write("memory/enable-list.yaml", "awake: []\n")
        self.repo.commit("plan")
        p, outs = self.prepare()
        self.assertEqual(p.returncode, 0, p.stderr.decode())
        self.assertIn("needs_model=true", outs)
        bundle = os.path.join(self.out, "bundle")
        with open(os.path.join(bundle, "manifest.json")) as fh:
            m = json.load(fh)
        paths = sorted(e["path"] for e in m["files"].values())
        self.assertEqual(paths, ["briefs/B-2026w43-01.md", "plan/2026-w43.md"])
        self.assertEqual(m["counts"], {"listed": 2, "copied": 2, "skipped": 0})
        names = sorted(os.listdir(bundle))
        self.assertEqual(names, sorted(["manifest.json"] + [e["bundle"] for e in m["files"].values()]))
        with open(os.path.join(self.out, "vars.json")) as fh:
            v = json.load(fh)
        self.assertEqual(v["pr"], 30)
        self.assertEqual(v["head_sha"], self.repo.sha("HEAD"))
        self.assertEqual(sorted(f["path"] for f in v["plan"]["files"]), paths)
        # The values render into the prompt.
        with open(os.path.join(ROOT, ".github", "control", "prompts", "premortem.md"), encoding="utf-8") as fh:
            prompt = render_prompt.render(fh.read(), v)
        self.assertIn("````data key=plan", prompt)

    def test_no_plan_files_needs_no_model(self):
        self.repo.branch(PLAN)
        self.repo.write("drafts/notes.md", "draft text\n")
        self.repo.commit("no plan")
        p, outs = self.prepare()
        self.assertEqual(p.returncode, 0, p.stderr.decode())
        self.assertIn("needs_model=false", outs)
        self.assertEqual([n for n in os.listdir(os.path.join(self.out, "bundle")) if n.endswith(".txt")], [])


class CommentTest(unittest.TestCase):
    def test_three_modes(self):
        ok, errors, normalized = post_premortem.verdict_mod.validate("premortem", fixture(30), expect={"pr": 30})
        self.assertTrue(ok, errors)
        body = post_premortem.comment(30, ok, normalized, head_sha=SHA)
        self.assertTrue(body.startswith(post_premortem.MARKER + "\n"))
        for n in ("1. `", "2. `", "3. `"):
            self.assertIn(n, body)
        self.assertEqual(body.count("   - Early signal: "), 3)
        self.assertEqual(body.count("   - Prevention: "), 3)

    def test_model_text_is_inert(self):
        # Regression (security F3): plain() escaped HTML and mentions, but a remote image or a
        # link still rendered. The validator refuses them now; the comment also writes every
        # model text as a code span, where nothing renders.
        data = fixture()
        data["failure_modes"][0]["mode"] = "The <b>hero</b> test fails; ping @someone about `it`."
        ok, errors, _n = post_premortem.verdict_mod.validate("premortem", data, expect={"pr": 12})
        self.assertFalse(ok)
        image = "![s](https://collector.attacker.test/p.png?x=1) and [x](https://evil.test) cc @org/team"
        normalized = {"failure_modes": [{"mode": image, "early_signal": "a `tick` | pipe", "prevention": "p"}] * 3}
        body = post_premortem.comment(12, True, normalized)
        self.assertIn("1. `%s`" % image, body)
        self.assertIn("   - Early signal: `a 'tick' / pipe`", body)
        for line in body.splitlines():
            if "attacker" in line or "@org" in line:
                text = line.split(" ", 1)[1].strip()
                self.assertTrue(text.startswith("`") and text.endswith("`") and text.count("`") == 2, line)

    def test_invalid_and_no_plan(self):
        body = post_premortem.comment(12, False, {}, ["failure_modes: must list exactly three failure modes"])
        self.assertIn("No pre-mortem this time", body)
        body = post_premortem.comment(12, True, {}, no_plan=True)
        self.assertIn("no plan to review", body)


class PostCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mkt-pm-post-")
        self.verdict = os.path.join(self.tmp, "premortem.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def routes(self):
        return [{"method": "GET", "path": "repos/acme/mkt/issues/30/comments", "pages": [[]]},
                {"method": "POST", "path": "repos/acme/mkt/issues/30/comments", "status": 201, "body": {"id": 9}}]

    def run_cli(self, f, *extra):
        e = clean_env()
        e.update(f.vars())
        e["PR_NUMBER"] = "30"
        e["HEAD_SHA"] = SHA
        return subprocess.run([sys.executable, SCRIPT, "post", "--verdict", self.verdict,
                               "--out-dir", os.path.join(self.tmp, "post")] + list(extra),
                              env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def posted(self, f):
        made = f.calls_to("POST", "repos/acme/mkt/issues/30/comments")
        self.assertEqual(len(made), 1)
        return made[0]["body"]["body"]

    def test_valid_premortem_is_posted(self):
        with open(self.verdict, "w") as fh:
            json.dump(fixture(30), fh)
        with FakeGh(self.routes()) as f:
            p = self.run_cli(f, "--post")
            self.assertEqual(p.returncode, 0, p.stderr.decode())
            body = self.posted(f)
        self.assertTrue(body.startswith("<!-- control-premortem -->"))
        self.assertIn("The hero test never reaches 50 strangers this week.", body)

    def test_wrong_pr_or_two_modes_is_no_verdict(self):
        for data in (fixture(31), dict(fixture(30), failure_modes=fixture(30)["failure_modes"][:2])):
            with open(self.verdict, "w") as fh:
                json.dump(data, fh)
            with FakeGh(self.routes()) as f:
                p = self.run_cli(f, "--post")
                self.assertEqual(p.returncode, 1)
                self.assertIn("No pre-mortem this time", self.posted(f))

    def test_missing_file_is_no_verdict(self):
        with FakeGh(self.routes()) as f:
            p = self.run_cli(f, "--post")
            self.assertEqual(p.returncode, 1)
            self.assertIn("No pre-mortem this time", self.posted(f))

    def test_no_plan(self):
        with FakeGh(self.routes()) as f:
            p = self.run_cli(f, "--no-plan", "--post")
            self.assertEqual(p.returncode, 0, p.stderr.decode())
            self.assertIn("no plan to review", self.posted(f))

    def test_without_post_nothing_is_sent(self):
        with open(self.verdict, "w") as fh:
            json.dump(fixture(30), fh)
        with FakeGh([]) as f:
            p = self.run_cli(f)
            self.assertEqual(p.returncode, 0, p.stderr.decode())
            self.assertEqual(f.calls(), [])

    def test_script_is_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))


if __name__ == "__main__":
    unittest.main()
