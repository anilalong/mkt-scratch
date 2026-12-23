"""scripts/deploy-from-ci.sh (packs/eng/runbooks/, decision Y37): it deploys only a CI build
whose run, commit and sha256 check out, in the deploy order of the class, and never in a session.

gh, pnpm and node are fakes on PATH; git is real, except that `git remote get-url origin` names
GitHub and `git fetch` does nothing. The script runs under /bin/bash (bash 3.2 on macOS)."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

from tests.packs_eng import support

SCRIPT = support.pack_file("runbooks/deploy-from-ci.sh")
BASH = "/bin/bash" if os.path.exists("/bin/bash") else "bash"
RUN = "123456"
REAL_GIT = shutil.which("git")
PROJECTS = ("chromium", "webkit", "firefox", "mobile-safari", "mobile-chrome")

FAKE_GH = r'''#!%(python)s
import json, os, shutil, sys
d = os.environ["FAKE_DIR"]
args = sys.argv[1:]
with open(os.path.join(d, "calls.log"), "a") as f:
    f.write("gh " + " ".join(args) + "\n")
def read(name):
    with open(os.path.join(d, name)) as f:
        return f.read()
if args[:1] == ["api"]:
    ep = args[1]
    if ep.endswith("/annotations"):
        sys.stdout.write(read("annotation.txt"))
    elif "/jobs" in ep:
        sys.stdout.write(read("jobs.tsv"))
    elif "/actions/runs/" in ep:
        sys.stdout.write(read("run.tsv"))
    else:
        sys.exit(1)
elif args[:2] == ["run", "download"]:
    dest = args[args.index("--dir") + 1]
    for name in os.listdir(os.path.join(d, "artifact")):
        shutil.copy(os.path.join(d, "artifact", name), dest)
else:
    sys.exit(1)
'''

FAKE_LOGGER = r'''#!%(python)s
import os, sys
d = os.environ["FAKE_DIR"]
with open(os.path.join(d, "calls.log"), "a") as f:
    f.write("%(name)s " + " ".join(sys.argv[1:]) + "\n")
fail = os.environ.get("FAKE_FAIL", "")
if fail and fail in " ".join(["%(name)s"] + sys.argv[1:]):
    sys.exit(1)
'''

FAKE_GIT = r'''#!%(python)s
import os, sys
args = sys.argv[1:]
if args == ["remote", "get-url", "origin"]:
    print("https://github.com/airalong/unplugpdf.git")
    sys.exit(0)
if args[:1] == ["fetch"]:
    sys.exit(0)
os.execv(%(git)r, [%(git)r] + args)
'''


class DeployScriptCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="eng-deploy-")
        self.fake = os.path.join(self.tmp, "fake")
        self.bin = os.path.join(self.tmp, "bin")
        self.repo = os.path.join(self.tmp, "unplugpdf")
        for d in (self.fake, os.path.join(self.fake, "artifact"), self.bin, self.repo):
            os.makedirs(d)
        self.tool("gh", FAKE_GH % {"python": sys.executable})
        for name in ("pnpm", "node"):
            self.tool(name, FAKE_LOGGER % {"python": sys.executable, "name": name})
        self.tool("git", FAKE_GIT % {"python": sys.executable, "git": REAL_GIT})
        self.git("init", "-q")
        self.write_repo("README.md", "code\n")
        self.write_repo(".gitignore", "dist/\n")
        self.write_repo("scripts/check-deploy.mjs", "// the owner's check\n")
        self.write_repo("apps/web/.keep", "")
        self.commit = self.commit_all("code")
        self.git("update-ref", "refs/remotes/origin/main", self.commit)
        self.set_run(self.commit)
        self.set_jobs()
        self.sha = self.set_artifact(self.commit)
        self.set_annotation(self.sha)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- the fakes
    def tool(self, name, text):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)

    def env(self, **extra):
        env = support.clean_env(FAKE_DIR=self.fake, CLOUDFLARE_API_TOKEN="test-only-not-a-token")
        env["PATH"] = self.bin + os.pathsep + env.get("PATH", "")
        for k, v in extra.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        return env

    def git(self, *args):
        p = subprocess.run([REAL_GIT, "-C", self.repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, env=support.clean_env(), check=True)
        return p.stdout.strip()

    def write_repo(self, rel, text):
        path = os.path.join(self.repo, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def commit_all(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def fake_write(self, name, text):
        with open(os.path.join(self.fake, name), "w") as f:
            f.write(text)

    def set_run(self, sha, path=".github/workflows/ci.yml", event="workflow_dispatch", branch="main",
                status="completed", conclusion="success"):
        self.fake_write("run.tsv", "\t".join([path, event, branch, sha, status, conclusion]) + "\n")

    def set_jobs(self, skip=(), deploy_ok=True):
        rows = ["changes\tsuccess\t1"]
        rows += ["e2e (%s)\tsuccess\t%d" % (p, 10 + n) for n, p in enumerate(PROJECTS) if p not in skip]
        rows.append("deploy-build\t%s\t77" % ("success" if deploy_ok else "failure"))
        self.fake_write("jobs.tsv", "\n".join(rows) + "\n")

    def set_annotation(self, sha):
        self.fake_write("annotation.txt", sha + "\n")

    def set_artifact(self, commit, members=None, sha_override=None, run=RUN):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for name, data, kind in (members or [("dist/index.html", b"<html>site</html>", tarfile.REGTYPE),
                                                  ("dist/_astro/app.js", b"export {}", tarfile.REGTYPE)]):
                info = tarfile.TarInfo(name)
                info.type = kind
                if kind == tarfile.SYMTYPE:
                    info.linkname = "/etc/passwd"
                    tar.addfile(info)
                else:
                    info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
        data = buf.getvalue()
        sha = hashlib.sha256(data).hexdigest()
        art = os.path.join(self.fake, "artifact")
        with open(os.path.join(art, "site.tar.gz"), "wb") as f:
            f.write(data)
        with open(os.path.join(art, "site.tar.gz.sha256"), "w") as f:
            f.write("%s  site.tar.gz\n" % (sha_override or sha))
        with open(os.path.join(art, "build.json"), "w") as f:
            json.dump({"commit": commit, "run_id": run, "sha256": sha_override or sha}, f)
        return sha

    def deploy(self, *args, **env):
        p = subprocess.run([BASH, SCRIPT, "--run", RUN] + list(args), cwd=self.repo, env=self.env(**env),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=120)
        return p.returncode, p.stdout, p.stderr

    def calls(self):
        path = os.path.join(self.fake, "calls.log")
        if not os.path.isfile(path):
            return []
        with open(path) as f:
            return [line.rstrip("\n") for line in f]

    def deploys(self):
        return [c for c in self.calls() if c.startswith("pnpm --filter @unplugpdf/web exec wrangler deploy")]

    def assertRefused(self, result, needle, code=1):
        rc, out, err = result
        self.assertEqual(rc, code, out + err)
        self.assertIn(needle, err)
        self.assertEqual(self.deploys(), [])


class DeployTest(DeployScriptCase):
    def test_site(self):
        rc, out, err = self.deploy("--class", "site")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.deploys(), ["pnpm --filter @unplugpdf/web exec wrangler deploy"])
        self.assertIn("node scripts/check-deploy.mjs", self.calls())
        self.assertIn("pnpm install --frozen-lockfile --ignore-scripts", self.calls())
        self.assertFalse(any(c.startswith("pnpm build") or "cf:" in c for c in self.calls()))
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "apps", "web", "dist", "index.html")))
        self.assertIn("deployed: run %s, commit %s, class site, sha256 %s" % (RUN, self.commit, self.sha), out)

    def test_api_then_site_puts_the_api_first(self):
        rc, out, err = self.deploy("--class", "api-then-site", "--sha256", self.sha)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.deploys(), ["pnpm --filter @unplugpdf/web exec wrangler deploy --config api/wrangler.jsonc",
                                          "pnpm --filter @unplugpdf/web exec wrangler deploy"])

    def test_a_failed_api_deploy_stops_before_the_site(self):
        rc, out, err = self.deploy("--class", "api-then-site", FAKE_FAIL="--config api/wrangler.jsonc")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("the API Worker deploy failed", err)
        self.assertEqual(len(self.deploys()), 1)

    def test_dry_run_needs_no_token_and_deploys_nothing(self):
        rc, out, err = self.deploy("--dry-run", CLOUDFLARE_API_TOKEN=None)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.deploys(), ["pnpm --filter @unplugpdf/web exec wrangler deploy --dry-run"])
        self.assertIn("dry run, nothing deployed", out)

    def test_rollback_takes_an_earlier_build_and_puts_the_site_first(self):
        self.write_repo("README.md", "code v2\n")
        newer = self.commit_all("v2")
        self.git("update-ref", "refs/remotes/origin/main", newer)
        self.git("switch", "-q", "--detach", self.commit)
        self.assertRefused(self.deploy("--class", "api-then-site"), "use --rollback")
        rc, out, err = self.deploy("--class", "api-then-site", "--rollback")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.deploys(), ["pnpm --filter @unplugpdf/web exec wrangler deploy",
                                          "pnpm --filter @unplugpdf/web exec wrangler deploy --config api/wrangler.jsonc"])


class RefusalTest(DeployScriptCase):
    def test_inside_a_claude_session(self):
        for var in ("CLAUDECODE", "ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS"):
            with self.subTest(var=var):
                self.assertRefused(self.deploy(**{var: "1"}), "owner tool", code=2)
        self.assertEqual(self.calls(), [])

    def test_without_the_token(self):
        self.assertRefused(self.deploy(CLOUDFLARE_API_TOKEN=None), "CLOUDFLARE_API_TOKEN")

    def test_usage(self):
        for args in (["--class", "everything"], ["--sha256", "xyz"], ["--nope"]):
            with self.subTest(args=args):
                self.assertRefused(self.deploy(*args), "usage", code=2)

    def test_a_dirty_tree(self):
        self.write_repo("README.md", "changed\n")
        self.assertRefused(self.deploy(), "working tree has changes")

    def test_the_run(self):
        cases = [
            (dict(path=".github/workflows/other.yml"), "is not a CI run"),
            (dict(event="push"), "was not started by hand"),
            (dict(branch="eng/make/2026-11-03/E-2026w45-01"), "did not run on main"),
            (dict(conclusion="failure"), "not completed/success"),
        ]
        for kwargs, needle in cases:
            with self.subTest(case=needle):
                self.set_run(self.commit, **kwargs)
                self.assertRefused(self.deploy(), needle)

    def test_every_browser_and_the_build_job(self):
        self.set_jobs(skip=("webkit",))
        self.assertRefused(self.deploy(), "e2e (webkit)")
        self.set_jobs(deploy_ok=False)
        self.assertRefused(self.deploy(), "no passed job deploy-build")

    def test_the_commit(self):
        other = "f" * 40
        self.set_run(other)
        self.assertRefused(self.deploy(), "but main is")
        self.write_repo("README.md", "code v2\n")
        self.commit_all("v2")
        self.set_run(self.commit)
        self.git("update-ref", "refs/remotes/origin/main", self.commit)
        self.assertRefused(self.deploy(), "this checkout is not at")

    def test_the_sha256(self):
        self.set_annotation("0" * 64)
        self.assertRefused(self.deploy(), "the sha256 that job deploy-build printed")
        self.set_annotation(self.sha)
        self.assertRefused(self.deploy("--sha256", "1" * 64), "does not match --sha256")
        self.set_artifact(self.commit, sha_override="2" * 64)
        self.assertRefused(self.deploy(), "does not match site.tar.gz.sha256")

    def test_build_json(self):
        self.set_annotation(self.set_artifact("e" * 40))
        self.assertRefused(self.deploy(), "build.json names commit")
        self.set_annotation(self.set_artifact(self.commit, run="999"))
        self.assertRefused(self.deploy(), "build.json names run")

    def test_the_archive(self):
        for members, needle in (
                ([("dist/../evil.txt", b"x", tarfile.REGTYPE)], "a .. path"),
                ([("etc/evil.txt", b"x", tarfile.REGTYPE)], "outside dist/"),
                ([("dist/link", b"", tarfile.SYMTYPE)], "a link or a special file")):
            with self.subTest(case=needle):
                self.set_annotation(self.set_artifact(self.commit, members=members))
                self.assertRefused(self.deploy(), needle)
                self.assertFalse(os.path.exists(os.path.join(self.repo, "evil.txt")))

    def test_check_deploy_refuses(self):
        self.assertRefused(self.deploy(FAKE_FAIL="node scripts/check-deploy.mjs"), "check-deploy.mjs refused")


if __name__ == "__main__":
    unittest.main()
