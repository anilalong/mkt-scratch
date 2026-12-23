"""The eng workflows (packs/eng/files/.github/workflows/), checked as files: YAML, triggers,
permissions, pinned actions, secrets, environments, the scripts they call and the artifacts they
pass (packs/eng/WORKFLOWS.md; plan 6.6).

The YAML subset reader of tests/checks parses every file. When Ruby is on the machine, its YAML
parser reads each file too, as a second opinion on the syntax.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import unittest

from tests.checks.test_checks_workflows import walk
from tests.packs import support as ps
from tests.packs_eng import wf_support as s

# The deploy build is a job of the code repository's ci.yml (eng/runbooks/deploy.md; plan 6.5 step 7),
# so the pack has no deploy workflow.
EXPECTED = {
    "privacy-guard.yml", "eng-paths.yml", "eng-owner-ok.yml", "eng-review.yml", "eng-merge-audit.yml",
    "eng-request-guard.yml", "eng-kill.yml", "eng-heartbeat.yml",
}
PR_TYPES = ["opened", "synchronize", "reopened", "ready_for_review", "labeled", "unlabeled"]
TRIGGERS = {
    "privacy-guard.yml": {"pull_request": {"branches": ["main"], "types": PR_TYPES},
                          "push": {"branches": ["main"]}},
    "eng-paths.yml": {"pull_request": {"branches": ["main"], "types": PR_TYPES + ["edited"]},
                      "push": {"branches": ["main"]}},
    "eng-owner-ok.yml": {"pull_request_target": {"branches": ["main"], "types": ["labeled", "unlabeled"]}},
    "eng-review.yml": {"pull_request_target": {"branches": ["main"], "types": PR_TYPES}},
    "eng-merge-audit.yml": {"pull_request_target": {"branches": ["main"], "types": ["closed"]}},
    "eng-request-guard.yml": {"issues": {"types": ["opened", "edited", "labeled", "unlabeled", "reopened"]},
                              "label": {"types": ["created", "edited", "deleted"]}},
    "eng-heartbeat.yml": {"schedule": [{"cron": "23 * * * *"}, {"cron": "41 5 * * *"}], "workflow_dispatch": None},
}
# Every job and the exact rights its GITHUB_TOKEN gets.
PERMISSIONS = {
    "privacy-guard.yml": {
        "build": {"contents": "read"},
        "privacy-guard": {"contents": "read", "pull-requests": "read", "issues": "read", "statuses": "read"},
        "page": {"contents": "read", "issues": "write"},
    },
    "eng-paths.yml": {
        "eng-paths": {"contents": "read", "pull-requests": "read", "issues": "read", "statuses": "read"},
        "page": {"contents": "read", "issues": "write"},
    },
    "eng-owner-ok.yml": {"record": {"contents": "read", "issues": "write", "pull-requests": "write", "statuses": "write"}},
    "eng-review.yml": {
        "precheck": {"contents": "read", "pull-requests": "read", "issues": "read", "statuses": "write"},
        "review": {"contents": "read", "pull-requests": "read"},
        "post": {"contents": "read", "pull-requests": "write", "statuses": "write"},
    },
    "eng-merge-audit.yml": {"audit": {"contents": "read", "pull-requests": "read", "issues": "write", "checks": "read",
                                      "statuses": "read"}},
    "eng-request-guard.yml": {"guard": {"contents": "read", "issues": "write"}},
    "eng-kill.yml": {"commit": {"contents": "read"}},
    "eng-heartbeat.yml": {"check": {"contents": "read", "pull-requests": "read", "issues": "write"},
                          "audit": {"contents": "read", "issues": "write"}},
}
# The only jobs that declare an Actions environment, and the only ones that read a secret.
ENVIRONMENT = "eng-control"
SECRET_JOBS = {
    ("eng-review.yml", "review"): {"ANTHROPIC_API_KEY"},
    ("eng-kill.yml", "commit"): {"ENG_CONTROL_APP_CLIENT_ID", "ENG_CONTROL_APP_PRIVATE_KEY"},
}
# The checks of steps C3 and C4 run from the rules commit, which may predate the pack install. A
# workflow requires each one with a clear message before it calls it.
BASE_REQUIRED = {"eng/core/checks/eng-paths.py", "eng/core/checks/owner_ok.py", "scripts/privacy-guard.mjs"}
SUBCOMMANDS = {
    "eng_review.py": ("precheck", "post", "validate"), "eng_alarm.py": ("red-main",),
    "owner_label.py": ("record", "wait"), "eng_heartbeat.py": ("check", "audit"),
    "eng_common.py": ("require-owner-actor",), "github.py": ("post-status",),
}
# The arguments each check script accepts (its usage line): the workflows may pass no other.
CHECK_ARGS = {
    "eng/core/checks/eng-paths.py": ("--live", "--tree"),
    "eng/core/checks/owner_ok.py": ("--live",),
    "scripts/privacy-guard.mjs": ("source", "dist --root .privacy-guard/dist"),
}
USES = re.compile(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)@([0-9a-f]{40})$")
USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)\s*(#.*)?$")
VERSION_COMMENT = re.compile(r"^# v\d+\.\d+\.\d+$")
SECRET = re.compile(r"\$\{\{[^}]*\bsecrets\.([A-Za-z0-9_]+)")
VAR = re.compile(r"\bvars\.([A-Z][A-Z0-9_]*)")


def _as_text(node):
    """A full YAML reader's result in the subset reader's form: scalars as text, `true` keys as on."""
    if isinstance(node, dict):
        return dict(("on" if k == "true" else k, _as_text(v)) for k, v in node.items())
    if isinstance(node, list):
        return [_as_text(v) for v in node]
    if isinstance(node, bool):
        return "true" if node else "false"
    if isinstance(node, (int, float)):
        return str(node)
    return node


def jobs(wf):
    return wf["jobs"]


def steps(job):
    return job.get("steps") or []


def doc_pins():
    """{action: sha} from the table in WORKFLOWS.md."""
    out = {}
    for m in re.finditer(r"^\| `([^`]+/[^`]+)` \| v[\d.]+ \| `([0-9a-f]{40})` \|$", s.read(s.DOC), re.M):
        out[m.group(1)] = m.group(2)
    return out


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.wfs = s.workflows()

    def test_the_set_of_workflows(self):
        self.assertEqual(set(self.wfs), EXPECTED)

    def test_name_equals_the_file(self):
        for name, (_text, wf) in self.wfs.items():
            with self.subTest(workflow=name):
                self.assertEqual(wf["name"], name[:-4])

    def test_ruby_yaml_reads_every_file(self):
        ruby = shutil.which("ruby")
        if not ruby:
            self.skipTest("ruby is not on this machine; the subset reader alone checked the files")
        for name in sorted(self.wfs):
            with self.subTest(workflow=name):
                p = subprocess.run([ruby, "-ryaml", "-rjson", "-e",
                                    "puts JSON.generate(YAML.safe_load(File.read(ARGV[0])))",
                                    os.path.join(s.WORKFLOW_DIR, name)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
                self.assertEqual(p.returncode, 0, p.stderr)
                # YAML 1.1 reads the key `on` as true; GitHub reads it as `on`. The subset reader keeps
                # every scalar as text. Beyond that, both readers must agree on every value.
                self.assertEqual(_as_text(json.loads(p.stdout)), self.wfs[name][1])

    def test_triggers(self):
        for name, want in TRIGGERS.items():
            with self.subTest(workflow=name):
                self.assertEqual(self.wfs[name][1]["on"], want)
        on = self.wfs["eng-kill.yml"][1]["on"]
        self.assertEqual(list(on), ["workflow_dispatch"])
        inputs = on["workflow_dispatch"]["inputs"]
        self.assertEqual(inputs["action"]["options"], ["add", "clear"])
        self.assertEqual(inputs["scope"]["options"], ["all", "agent"])
        self.assertEqual(inputs["reason"]["required"], "true")

    def test_no_pull_request_trigger_reaches_a_secret_or_an_environment(self):
        for name, (text, wf) in self.wfs.items():
            if "pull_request" not in wf["on"]:
                continue
            with self.subTest(workflow=name):
                self.assertNotIn("secrets.", text)
                for job_id, job in jobs(wf).items():
                    self.assertNotIn("environment", job, job_id)
                self.assertNotIn("pull_request_target", wf["on"])


class PermissionsTest(unittest.TestCase):
    def setUp(self):
        self.wfs = s.workflows()

    def test_workflow_level_grants_nothing(self):
        for name, (_text, wf) in self.wfs.items():
            with self.subTest(workflow=name):
                self.assertEqual(wf["permissions"], {})

    def test_every_job_has_exactly_its_rights_and_a_timeout(self):
        for name, want in PERMISSIONS.items():
            wf = self.wfs[name][1]
            self.assertEqual(set(jobs(wf)), set(want), name)
            for job_id, job in jobs(wf).items():
                with self.subTest(workflow=name, job=job_id):
                    self.assertEqual(job["permissions"], want[job_id])
                    self.assertTrue(job["runs-on"].startswith("ubuntu-"))
                    self.assertTrue(1 <= int(job["timeout-minutes"]) <= 45)

    def test_no_write_right_beyond_statuses_issues_and_pull_requests(self):
        for name, want in PERMISSIONS.items():
            for job_id, rights in want.items():
                for scope, level in rights.items():
                    if level == "write":
                        self.assertIn(scope, ("statuses", "issues", "pull-requests"), (name, job_id))


class ActionsTest(unittest.TestCase):
    def setUp(self):
        self.wfs = s.workflows()

    def test_every_action_is_pinned_to_a_commit_with_its_version(self):
        pins = doc_pins()
        self.assertEqual(len(pins), 6)
        seen = {}
        for name, (text, _wf) in self.wfs.items():
            for line in text.splitlines():
                m = USES_LINE.match(line)
                if not m:
                    continue
                with self.subTest(workflow=name, line=line.strip()):
                    ref, comment = m.group(1), (m.group(2) or "").strip()
                    u = USES.match(ref)
                    self.assertIsNotNone(u, "pin the action to a full commit SHA")
                    self.assertRegex(comment, VERSION_COMMENT)
                    self.assertEqual(pins.get(u.group(1)), u.group(2), "the SHA must be the one in WORKFLOWS.md")
                    seen.setdefault(u.group(1), set()).add((u.group(2), comment))
        for action, versions in seen.items():
            self.assertEqual(len(versions), 1, "one pin per action across the workflows: %s" % action)

    def test_no_local_or_docker_action(self):
        for name, (_text, wf) in self.wfs.items():
            for path, node in walk(wf):
                if path and path[-1] == "uses":
                    self.assertFalse(node.startswith(("./", "docker://")), (name, node))


class SecretsTest(unittest.TestCase):
    def setUp(self):
        self.wfs = s.workflows()

    def test_secrets_only_in_the_environment_jobs(self):
        found = {}
        for name, (_text, wf) in self.wfs.items():
            for job_id, job in jobs(wf).items():
                names = set()
                for _path, node in walk(job):
                    if isinstance(node, str):
                        names.update(SECRET.findall(node))
                if names:
                    found[(name, job_id)] = names
        self.assertEqual(found, SECRET_JOBS)

    def test_environment_only_on_the_secret_jobs(self):
        envs = {}
        for name, (_text, wf) in self.wfs.items():
            for job_id, job in jobs(wf).items():
                if "environment" in job:
                    envs[(name, job_id)] = job["environment"]
        self.assertEqual(envs, dict((k, ENVIRONMENT) for k in SECRET_JOBS))

    def test_the_secret_jobs_run_on_main_only(self):
        review = s.workflows()["eng-review.yml"][1]
        self.assertEqual(review["on"]["pull_request_target"]["branches"], ["main"])
        kill = self.wfs["eng-kill.yml"][0]
        self.assertIn('if [ "$RUN_REF" != "refs/heads/main" ]', kill)

    def test_no_github_token_secret(self):
        for name, (text, _wf) in self.wfs.items():
            self.assertNotIn("secrets.GITHUB_TOKEN", text, name)


class RunLinesTest(unittest.TestCase):
    def setUp(self):
        self.wfs = s.workflows()

    def run_lines(self):
        for name, (_text, wf) in self.wfs.items():
            for job_id, job in jobs(wf).items():
                for st in steps(job):
                    if "run" in st:
                        yield name, job_id, st

    def job_text_before(self, name, job_id, step):
        """The run text of a job's steps up to and including step."""
        out = []
        for st in steps(jobs(self.wfs[name][1])[job_id]):
            out.append(st.get("run", ""))
            if st is step:
                break
        return "\n".join(out)

    def test_no_expression_in_a_run_line(self):
        for name, job_id, st in self.run_lines():
            with self.subTest(workflow=name, job=job_id, step=st.get("name")):
                self.assertNotIn("${{", st["run"])

    def test_every_step_has_a_name(self):
        for name, (_text, wf) in self.wfs.items():
            for job_id, job in jobs(wf).items():
                for st in steps(job):
                    self.assertTrue(st.get("name"), (name, job_id, st))

    def test_scripts_exist_in_the_installed_layout_with_their_subcommands(self):
        """Every script a run line calls is installed. The checks of steps C3 and C4 run from the rules
        commit, so the workflows require them with a clear message before they call them. A subcommand
        of an eng script is one of its argparse subcommands; a check script gets only the arguments
        its usage line names."""
        import tempfile
        tmp = tempfile.mkdtemp(prefix="mkt-eng-wf-layout-")
        self.addCleanup(shutil.rmtree, tmp, True)
        ps.install_pack(tmp, "eng")
        seen = set()
        for name, job_id, st in self.run_lines():
            for line in st["run"].splitlines():
                for m in re.finditer(r"\b(?:python3|bash|node)\s+((?:eng/core|scripts)/\S+)((?:\s+[a-z-][a-z-]*)*)", line):
                    path, sub = m.group(1), m.group(2).strip()
                    with self.subTest(workflow=name, job=job_id, script=path):
                        full = os.path.join(tmp, *path.split("/"))
                        self.assertTrue(os.path.isfile(full), path)
                        if path in BASE_REQUIRED:
                            before = self.job_text_before(name, job_id, st)
                            self.assertIn("if [ ! -f %s ]" % path, before)
                            call = re.search(r"(?:python3|node|bash)\s+" + re.escape(path), before)
                            self.assertLess(before.index("if [ ! -f %s ]" % path), call.start())
                        if path in CHECK_ARGS:
                            args = line.split(path, 1)[1].split(";")[0].strip()
                            self.assertIn(args, CHECK_ARGS[path])
                            seen.add((path, args))
                        elif os.path.basename(path) in SUBCOMMANDS and sub:
                            sub = sub.split()[0]
                            self.assertIn(sub, SUBCOMMANDS[os.path.basename(path)])
                            self.assertIn('"%s"' % sub, s.read(full))
        self.assertEqual(seen, set((p, a) for p, args in CHECK_ARGS.items() for a in args))

    def test_the_check_scripts_accept_the_workflow_arguments(self):
        """The installed check scripts take the arguments the workflows pass: with no event in the
        environment they stop with "cannot run" (exit 2), never with their usage line."""
        import tempfile
        tmp = tempfile.mkdtemp(prefix="mkt-eng-wf-args-")
        self.addCleanup(shutil.rmtree, tmp, True)
        ps.install_pack(tmp, "eng")
        subprocess.run(["git", "init", "-q", tmp], check=True, env=s.base_env())
        node = shutil.which("node")
        for path, variants in CHECK_ARGS.items():
            for args in variants:
                if path.endswith(".mjs") and not node:
                    continue
                with self.subTest(script=path, args=args):
                    cmd = ([node] if path.endswith(".mjs") else ["python3"]) + [path] + args.split()
                    p = subprocess.run(cmd, cwd=tmp, env=s.base_env(HEAD_SHA=None, BASE_SHA=None),
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                                       timeout=60)
                    self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                    self.assertNotIn("usage", (p.stdout + p.stderr).lower())

    def test_pull_request_target_never_checks_out_the_head(self):
        for name, (_text, wf) in self.wfs.items():
            if "pull_request_target" not in wf["on"]:
                continue
            for job_id, job in jobs(wf).items():
                for st in steps(job):
                    if str(st.get("uses", "")).startswith("actions/checkout@"):
                        with self.subTest(workflow=name, job=job_id):
                            self.assertEqual((st.get("with") or {}).get("ref"), "main")

    def test_checkouts_keep_no_credentials_unless_they_fetch_the_head(self):
        allowed = {("eng-paths.yml", "eng-paths"), ("eng-review.yml", "precheck")}
        for name, (_text, wf) in self.wfs.items():
            for job_id, job in jobs(wf).items():
                for i, st in enumerate(steps(job)):
                    if not str(st.get("uses", "")).startswith("actions/checkout@"):
                        continue
                    with self.subTest(workflow=name, job=job_id):
                        persist = (st.get("with") or {}).get("persist-credentials")
                        if (name, job_id) in allowed:
                            self.assertIsNone(persist)
                            after = " ".join(x.get("run", "") for x in steps(job)[i + 1:])
                            self.assertIn("refs/pull/${PR_NUMBER}/head", after)
                        else:
                            self.assertEqual(persist, "false")


class RequiredChecksTest(unittest.TestCase):
    def setUp(self):
        self.wfs = s.workflows()

    def test_the_required_jobs_are_never_skipped(self):
        """GitHub counts a skipped required check as passed."""
        pg = jobs(self.wfs["privacy-guard.yml"][1])
        self.assertEqual(pg["privacy-guard"]["name"], "privacy-guard")
        self.assertEqual(pg["privacy-guard"]["if"], "always()")
        self.assertEqual(pg["privacy-guard"]["needs"], "build")
        self.assertNotIn("if", pg["build"])
        ep = jobs(self.wfs["eng-paths.yml"][1])
        self.assertEqual(ep["eng-paths"]["name"], "eng-paths")
        self.assertNotIn("if", ep["eng-paths"])
        for job in (pg["privacy-guard"], pg["build"], ep["eng-paths"]):
            self.assertNotIn("continue-on-error", job)
            for st in steps(job):
                self.assertNotIn("if", st)
                self.assertNotIn("continue-on-error", st)

    def test_the_guard_job_fails_when_the_build_did_not_succeed(self):
        st = [x for x in steps(jobs(self.wfs["privacy-guard.yml"][1])["privacy-guard"])
              if x.get("name") == "Require the build"][0]
        self.assertEqual(st["env"]["BUILD_RESULT"], "${{ needs.build.result }}")
        self.assertIn('[ "$BUILD_RESULT" != "success" ]', st["run"])

    def test_the_guard_runs_from_the_rules_commit_on_the_head_as_git_objects(self):
        """The C3 guard reads the commit under check from git objects (HEAD_SHA) and its allowlist from
        its own commit. The guard job installs nothing and runs no code of the pull request."""
        job = jobs(self.wfs["privacy-guard.yml"][1])["privacy-guard"]
        checkout = [x for x in steps(job) if str(x.get("uses", "")).startswith("actions/checkout@")]
        self.assertEqual(len(checkout), 1)
        self.assertEqual(checkout[0]["with"]["ref"], "${{ github.event.pull_request.base.sha || github.sha }}")
        self.assertEqual(checkout[0]["with"]["fetch-depth"], "0")
        runs = "\n".join(x.get("run", "") for x in steps(job))
        self.assertIn('git cat-file -e "${HEAD_SHA}^{commit}"', runs)
        self.assertIn("node scripts/privacy-guard.mjs source\n", runs + "\n")
        self.assertIn("node scripts/privacy-guard.mjs dist --root .privacy-guard/dist", runs)
        for word in ("pnpm", "npm ", "worktree", "checkout --"):
            self.assertNotIn(word, runs)
        self.assertFalse(any(str(x.get("uses", "")).startswith("pnpm/") for x in steps(job)))
        names = [x["name"] for x in steps(job)]
        self.assertLess(names.index("Read your owner-ok for this head"), names.index("Scan the source"))
        scan = [x for x in steps(job) if x["name"] == "Scan the source"][0]
        self.assertEqual(scan["env"]["OWNER_OK_SHA"], "${{ steps.ok.outputs.OWNER_OK_SHA }}")
        ok = [x for x in steps(job) if x["name"] == "Read your owner-ok for this head"][0]
        self.assertEqual(ok["id"], "ok")
        self.assertIn("python3 eng/core/checks/owner_ok.py --live", ok["run"])
        # The event table rule compares a pull request with its base; a push to main has no BASE_SHA.
        self.assertEqual(job["env"]["BASE_SHA"], "${{ github.event.pull_request.base.sha }}")
        self.assertEqual(job["env"]["EVENT_SENDER"], "${{ github.event.sender.login }}")
        build = "\n".join(x.get("run", "") for x in steps(jobs(self.wfs["privacy-guard.yml"][1])["build"]))
        self.assertIn("pnpm build", build)
        self.assertNotIn("privacy-guard.mjs", build)

    def test_eng_paths_checks_pull_requests_live_and_main_as_a_tree(self):
        job = jobs(self.wfs["eng-paths.yml"][1])["eng-paths"]
        run = [x for x in steps(job) if x["name"] == "Run eng-paths"][0]["run"]
        self.assertIn('if [ "$EVENT_NAME" = "push" ]; then\n  python3 eng/core/checks/eng-paths.py --tree\n'
                      'else\n  python3 eng/core/checks/eng-paths.py --live\nfi', run)
        for var in ("EVENT_SENDER", "EVENT_ACTION", "EVENT_LABEL", "PR_LABELS", "PR_NUMBER", "HEAD_REF",
                    "ENG_OWNER_LOGIN", "ENG_BOT_LOGIN"):
            self.assertIn(var, job["env"])
        self.assertEqual(job["env"]["BASE_SHA"], "${{ github.event.pull_request.base.sha }}")

    def test_a_red_run_on_main_pages(self):
        for name, check in (("privacy-guard.yml", "privacy-guard"), ("eng-paths.yml", "eng-paths")):
            page = jobs(self.wfs[name][1])["page"]
            with self.subTest(workflow=name):
                self.assertEqual(page["needs"], check)
                self.assertEqual(page["if"], "always() && github.event_name == 'push' && needs.%s.result != "
                                             "'success'" % check)
                run = steps(page)[-1]
                self.assertEqual(run["run"], "python3 eng/core/control/eng_alarm.py red-main --check %s" % check)
                self.assertEqual(run["env"]["CHECK_RESULT"], "${{ needs.%s.result }}" % check)

    def test_pull_request_runs_cancel_and_main_runs_do_not(self):
        for name in ("privacy-guard.yml", "eng-paths.yml"):
            c = self.wfs[name][1]["concurrency"]
            self.assertEqual(c["cancel-in-progress"], "${{ github.event_name == 'pull_request' }}")
            self.assertIn("github.event.pull_request.number || github.sha", c["group"])


class ReviewWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.wf = s.workflows()["eng-review.yml"][1]
        self.jobs = jobs(self.wf)

    def test_model_limits_are_y28(self):
        from tests.packs_eng.test_eng_review import constants
        c = constants()
        run = [x for x in steps(self.jobs["review"]) if x.get("run", "").startswith("bash ")][0]["run"]
        argv = shlex.split(run)
        self.assertEqual(argv[:2], ["bash", "eng/core/control/run_model.sh"])
        opts = dict(zip(argv[2::2], argv[3::2]))
        self.assertEqual(opts, {"--name": "eng-review", "--max-turns": str(c["MAX_TURNS"]),
                                "--max-budget-usd": c["MAX_BUDGET_USD"], "--timeout-seconds": str(c["TIMEOUT_SECONDS"])})
        self.assertEqual((c["MAX_TURNS"], c["MAX_BUDGET_USD"], c["MODEL"]), (30, "1.50", "sonnet"))
        self.assertEqual(self.jobs["review"]["env"]["MKT_CONTROL_MODEL"], "sonnet")
        self.assertGreater(int(self.jobs["review"]["timeout-minutes"]) * 60, c["TIMEOUT_SECONDS"] + 300)

    def test_the_jobs_chain_and_the_model_job_is_the_only_one_with_the_key(self):
        self.assertEqual(self.jobs["review"]["needs"], "precheck")
        self.assertEqual(self.jobs["review"]["if"], "needs.precheck.outputs.needs_model == 'true'")
        self.assertEqual(self.jobs["post"]["needs"], ["precheck", "review"])
        self.assertEqual(self.jobs["post"]["if"], "${{ !cancelled() && needs.precheck.outputs.needs_model == 'true' }}")
        self.assertEqual(self.jobs["precheck"]["if"],
                         "(github.event.action != 'labeled' && github.event.action != 'unlabeled') || "
                         "github.event.label.name == 'eng-overturned'")
        # Review finding: the key sat in the job env, so every step saw it, the npm install of claude included.
        self.assertNotIn("ANTHROPIC_API_KEY", self.jobs["review"]["env"])
        holders = [x["name"] for x in steps(self.jobs["review"]) if "ANTHROPIC_API_KEY" in (x.get("env") or {})]
        self.assertEqual(holders, ["Review with the Code Reviewer"])
        model = [x for x in steps(self.jobs["review"]) if x.get("name") == "Review with the Code Reviewer"][0]
        self.assertEqual(model["env"]["ANTHROPIC_API_KEY"], "${{ secrets.ANTHROPIC_API_KEY }}")

    def test_unlabeled_runs_for_the_overturn_take_back(self):
        on = self.wf.get("on") or self.wf.get(True)
        self.assertIn("unlabeled", on["pull_request_target"]["types"])

    def test_claude_is_installed_pinned_without_scripts_before_the_key(self):
        names = [x.get("name") for x in steps(self.jobs["review"])]
        self.assertLess(names.index("Install the pinned Claude Code"), names.index("Review with the Code Reviewer"))
        install = [x for x in steps(self.jobs["review"]) if x.get("name") == "Install the pinned Claude Code"][0]
        self.assertNotIn("env", install)
        for needle in ("npm pack", "--ignore-scripts", "openssl dgst -sha512", "$CLAUDE_INTEGRITY",
                       "$CLAUDE_NATIVE_INTEGRITY", "install.cjs"):
            self.assertIn(needle, install["run"])
        env = self.jobs["review"]["env"]
        self.assertRegex(env["CLAUDE_VERSION"], r"^\d+\.\d+\.\d+$")
        for k in ("CLAUDE_INTEGRITY", "CLAUDE_NATIVE_INTEGRITY"):
            self.assertRegex(env[k], r"^sha512-[A-Za-z0-9+/]{86}==$")
        self.assertNotIn("vars.", str(env))

    def test_artifacts_flow_from_upload_to_download(self):
        uploads, downloads = {}, []
        for job_id, job in self.jobs.items():
            for st in steps(job):
                u = str(st.get("uses", ""))
                if u.startswith("actions/upload-artifact@"):
                    uploads[st["with"]["name"]] = job_id
                if u.startswith("actions/download-artifact@"):
                    downloads.append((job_id, st["with"]["name"]))
        self.assertEqual(uploads, {"eng-review-precheck": "precheck", "eng-review-model": "review"})
        for job_id, name in downloads:
            needs = self.jobs[job_id]["needs"]
            needs = needs if isinstance(needs, list) else [needs]
            self.assertIn(uploads[name], needs, (job_id, name))

    def test_the_verdict_file_is_the_packs_control_file(self):
        pk = ps.eng_pack()
        self.assertEqual(pk.control_files, (".mkt/control/eng-review.json",))
        post = [x for x in steps(self.jobs["post"]) if "eng_review.py post" in x.get("run", "")][0]["run"]
        self.assertIn("--verdict .mkt/control/eng-review.json", post)

    def test_error_status_when_a_job_cannot_run(self):
        conditions = {"precheck": "failure() && steps.precheck.outputs.mode != 'cannot-run'", "post": "failure()"}
        for job_id, condition in conditions.items():
            last = steps(self.jobs[job_id])[-1]
            self.assertEqual(last["if"], condition)
            self.assertIn("github.py post-status \"$HEAD_SHA\" error eng/review", last["run"])


class OtherWorkflowsTest(unittest.TestCase):
    def setUp(self):
        self.wfs = s.workflows()

    def test_owner_ok_runs_only_for_the_two_labels(self):
        job = jobs(self.wfs["eng-owner-ok.yml"][1])["record"]
        self.assertEqual(job["if"], "github.event.label.name == 'owner-ok' || github.event.label.name == 'eng-overturned'")
        env = steps(job)[-1]["env"]
        self.assertEqual(env["EVENT_SENDER"], "${{ github.event.sender.login }}")
        self.assertEqual(env["HEAD_SHA"], "${{ github.event.pull_request.head.sha }}")

    def test_merge_audit_runs_the_template_audit_alone(self):
        """Rule 2 of merge_audit.py (milestone M1) pages a merge by anyone but you, so one merge pages
        once."""
        job = jobs(self.wfs["eng-merge-audit.yml"][1])["audit"]
        self.assertEqual(job["if"], "github.event.pull_request.merged == true")
        runs = [x for x in steps(job) if "run" in x]
        self.assertEqual([x["run"] for x in runs], ['python3 eng/core/control/merge_audit.py --pr "$PR_NUMBER"'])
        self.assertNotIn("concurrency", self.wfs["eng-merge-audit.yml"][1])

    def test_request_guard_runs_on_labelled_issues_and_the_label(self):
        job = jobs(self.wfs["eng-request-guard.yml"][1])["guard"]
        self.assertEqual(job["if"], "(github.event_name == 'issues' && (contains(github.event.issue.labels.*.name, "
                                    "'eng-request') || github.event.label.name == 'eng-request')) || "
                                    "(github.event_name == 'label' && (github.event.label.name == 'eng-request' || "
                                    "github.event.changes.name.from == 'eng-request'))")
        # Review finding: GitHub cancels a pending run of a group when a newer one queues.
        self.assertNotIn("concurrency", self.wfs["eng-request-guard.yml"][1])
        env = steps(job)[-1]["env"]
        for k in ("EVENT_NAME", "EVENT_LABEL", "LABEL_OLD_NAME", "ISSUE_AUTHOR", "ISSUE_LABELS", "IS_PULL_REQUEST"):
            self.assertIn(k, env)

    def test_kill_checks_the_owner_before_the_token(self):
        names = [x["name"] for x in steps(jobs(self.wfs["eng-kill.yml"][1])["commit"])]
        self.assertLess(names.index("Require you for a clear"), names.index("Mint the engineering control token"))
        self.assertLess(names.index("Check the request"), names.index("Mint the engineering control token"))
        mint = [x for x in steps(jobs(self.wfs["eng-kill.yml"][1])["commit"]) if x.get("id") == "app"][0]
        self.assertEqual(mint["with"]["permission-contents"], "write")
        self.assertNotIn("concurrency", self.wfs["eng-kill.yml"][1])

    def test_heartbeat_is_switched(self):
        job = jobs(self.wfs["eng-heartbeat.yml"][1])["check"]
        self.assertEqual(job["if"], "vars.ENG_HEARTBEAT_ENABLED == 'true' && github.event.schedule != '41 5 * * *'")

    def test_the_daily_audit_runs_without_the_switch(self):
        """Review finding: the eng pack had no daily audit of ruleset bypasses and control-state commits."""
        job = jobs(self.wfs["eng-heartbeat.yml"][1])["audit"]
        self.assertEqual(job["if"], "github.event.schedule == '41 5 * * *' || github.event_name == 'workflow_dispatch'")
        self.assertEqual(steps(job)[-1]["run"], "python3 eng/core/control/eng_heartbeat.py audit")

    def test_the_deploy_build_job_uses_the_same_pins(self):
        """The deploy-build job that eng/runbooks/deploy.md gives for ci.yml pins the actions of WORKFLOWS.md
        and runs privacy-guard again on the source and the built site (plan 6.6)."""
        runbook = s.read(os.path.join(s.PACK_DIR, "runbooks", "deploy.md"))
        job = re.search(r"```yaml\n(.*?)```", runbook, re.S).group(1)
        pins = doc_pins()
        uses = re.findall(r"uses:\s*(\S+)\s*#\s*(v[\d.]+)", job)
        self.assertEqual(len(uses), len(re.findall(r"uses:", job)))
        for ref, _version in uses:
            action, sha = ref.split("@")
            self.assertEqual(pins.get(action), sha, ref)
        self.assertIn("node scripts/privacy-guard.mjs source", job)
        self.assertIn("node scripts/privacy-guard.mjs dist", job)
        self.assertLess(job.index("privacy-guard.mjs dist"), job.index("check-deploy.mjs"))
        self.assertLess(job.index("pnpm build"), job.index("privacy-guard.mjs dist"))

    def test_every_variable_is_in_the_doc(self):
        doc = s.read(s.DOC)
        for name, (text, _wf) in self.wfs.items():
            for var in set(VAR.findall(text)):
                with self.subTest(workflow=name, variable=var):
                    self.assertIn("`%s`" % var, doc)
        for secret in set().union(*SECRET_JOBS.values()):
            self.assertIn("`%s`" % secret, doc)


class InstallTest(unittest.TestCase):
    def test_the_install_puts_the_files_under_github(self):
        import tempfile
        tmp = tempfile.mkdtemp(prefix="mkt-eng-wf-install-")
        self.addCleanup(shutil.rmtree, tmp, True)
        targets = ps.install_pack(tmp, "eng")
        for name in EXPECTED:
            self.assertIn(".github/workflows/" + name, targets)
        for rel in (".github/CODEOWNERS", ".github/eng-control/prompts/code-review.md", "eng/WORKFLOWS.md"):
            self.assertIn(rel, targets)
        self.assertNotIn(".github/workflows/ci.yml", targets)
        self.assertEqual(s.read(os.path.join(tmp, ".github", "CODEOWNERS")).splitlines()[-1], "* @anilalong")


if __name__ == "__main__":
    unittest.main()
