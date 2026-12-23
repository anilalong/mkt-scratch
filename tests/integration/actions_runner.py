"""A small local stand-in for the GitHub Actions runner, for the end-to-end control-plane tests.

It runs a workflow file from a checkout of main the way GitHub does, for the parts the
control workflows use: jobs in `needs` order with their `if`, `env`, `outputs` and steps; run
steps under `bash --noprofile --norc -eo pipefail`; step outputs through GITHUB_OUTPUT;
`continue-on-error`; and the expressions the files use (contexts github, inputs, vars,
secrets, steps, needs; operators ==, !=, &&, ||, !; functions success, failure, always,
cancelled, contains, toJSON). String comparison ignores case, as on GitHub (docs: "Operators":
"GitHub ignores case when comparing strings"), so `vars.X == 'true'` also holds for `TRUE`.

Secrets live only in the Actions environment `control`, whose deployment branch rule allows
main only (docs/CONTRACTS.md 16.2): a job sees the secrets context only when it declares
`environment: control`, and such a job fails before its first step when the run's GITHUB_REF
is not refs/heads/main (a dispatch from another branch). There are no repository secrets.

Actions it knows; any other `uses:` fails the step:

- actions/checkout@v4          clones the local origin and checks out `with.ref`, which must be main
- actions/setup-python@v5      nothing (python3 on PATH is the test interpreter)
- actions/upload-artifact@v4   copies the path into the run's artifact store (one upload per name;
                               a path under a dot directory needs include-hidden-files: true)
- actions/download-artifact@v4 copies an artifact of this run into the path
- actions/create-github-app-token@v3  checks it gets the App's client id and private key from the
                               environment secrets; outputs APP_TOKEN
- ./.github/actions/control-model     the composite action from the checkout, step by step

GitHub is the fake gh of tests/control_lib/fakes.py, both as `gh` on PATH and as GH_BIN, with
FAKE_GH_RECORD_TOKEN=1 so a test can see which token each call carried. claude is the fake
claude: before each control-model step the scenario's `model(name, workspace)` callback returns
the verdict the fake writes to .mkt/control/<name>.json (None: the model writes nothing).
Nothing here reaches the network or a real gh or claude.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

from tests.checks.test_checks_workflows import load
from tests.control_lib import fakes

GITHUB_TOKEN = "ghs-github-token-not-real"
APP_TOKEN = "app-token-not-real"
# The secrets of the Actions environment `control`.
SECRETS = {
    "ANTHROPIC_API_KEY": "test-anthropic-key-not-real",
    "MKT_CONTROL_APP_CLIENT_ID": "Iv23-test-client-id",
    "MKT_CONTROL_APP_PRIVATE_KEY": "-----BEGIN FAKE KEY-----",
}
ENVIRONMENT = "control"
ENVIRONMENT_BRANCH = "refs/heads/main"
SLUG = fakes.FakeGh.SLUG
RUN_ID = "4242"
SERVER = "https://github.com"
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
MODEL_ACTION = "./.github/actions/control-model"


class ExpressionError(Exception):
    pass


# ---------------------------------------------------------------- expressions

_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<str>'(?:[^']|'')*')
  | (?P<num>\d+(?:\.\d+)?)
  | (?P<op>==|!=|<=|>=|&&|\|\||[!<>(),])
  | (?P<path>[A-Za-z_][A-Za-z0-9_-]*(?:\.(?:[A-Za-z_][A-Za-z0-9_-]*|\*))*)
""", re.X)
_EXPR = re.compile(r"\$\{\{(.*?)\}\}", re.S)
_FUNCTIONS = ("success", "failure", "always", "cancelled", "contains", "tojson", "startswith", "endswith")


def _translate(text):
    out = []
    pos = 0
    tokens = []
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise ExpressionError("cannot read the expression at %r" % text[pos:pos + 20])
        pos = m.end()
        if m.lastgroup != "ws":
            tokens.append((m.lastgroup, m.group(0)))
    for i, (kind, tok) in enumerate(tokens):
        if kind == "str":
            out.append("_s(%r)" % tok[1:-1].replace("''", "'"))
        elif kind == "num":
            out.append(tok)
        elif kind == "op":
            out.append({"&&": " and ", "||": " or ", "!": " not "}.get(tok, " %s " % tok))
        else:
            nxt = tokens[i + 1][1] if i + 1 < len(tokens) else ""
            low = tok.lower()
            if nxt == "(":
                if low not in _FUNCTIONS:
                    raise ExpressionError("unknown function %s" % tok)
                out.append("_fn_" + low)
            elif low in ("true", "false", "null"):
                out.append({"true": "True", "false": "False", "null": "None"}[low])
            else:
                out.append("_get(%r)" % tok)
    return "".join(out)


def _walk(value, parts):
    """A property path. docs.github.com, "Contexts": "If you attempt to dereference a nonexistent
    property, it will evaluate to an empty string", such as an output of a job that was skipped."""
    for i, p in enumerate(parts):
        if p == "*":
            items = value if isinstance(value, list) else (list(value.values()) if isinstance(value, dict) else [])
            return [_walk(x, parts[i + 1:]) for x in items]
        if isinstance(value, dict):
            hit = None
            for k in value:
                if k.lower() == p.lower():
                    hit = k
                    break
            if hit is None:
                return ""
            value = dict.get(value, hit)
        else:
            return ""
    return value


class _CaseBlind(str):
    """A string that compares with == and != ignoring case, as GitHub's expressions do."""

    def __eq__(self, other):
        if isinstance(other, str):
            return self.lower() == other.lower()
        return str.__eq__(self, other)

    def __ne__(self, other):
        eq = self.__eq__(other)
        return eq if eq is NotImplemented else not eq

    __hash__ = str.__hash__


def _case_blind(value):
    return _CaseBlind(value) if isinstance(value, str) and not isinstance(value, _CaseBlind) else value


def evaluate(text, ctx, status):
    """Evaluate one expression (without ${{ }}) against ctx; status gives the status functions."""
    src = _translate(text.strip())

    def contains(search, item):
        if isinstance(search, list):
            return any(str(x).lower() == str(item).lower() for x in search)
        return str(item).lower() in str(search or "").lower()

    ns = {
        "__builtins__": {},
        "_s": _CaseBlind,
        "_get": lambda path: _case_blind(_walk(ctx, path.split("."))),
        "_fn_success": lambda: status("success"),
        "_fn_failure": lambda: status("failure"),
        "_fn_always": lambda: True,
        "_fn_cancelled": lambda: False,
        "_fn_contains": contains,
        "_fn_tojson": lambda v: json.dumps(v, indent=2),
        "_fn_startswith": lambda a, b: str(a or "").lower().startswith(str(b or "").lower()),
        "_fn_endswith": lambda a, b: str(a or "").lower().endswith(str(b or "").lower()),
    }
    try:
        return eval(src, ns)  # noqa: S307 - a translated workflow expression, test-only
    except Exception as e:  # noqa: BLE001
        raise ExpressionError("%s in %r (%s)" % (e.__class__.__name__, text, src))


def to_text(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (dict, list)):
        return json.dumps(value, indent=2)
    return str(value)


def interpolate(value, ctx, status):
    if not isinstance(value, str) or "${{" not in value:
        return value
    return _EXPR.sub(lambda m: to_text(evaluate(m.group(1), ctx, status)), value)


_STATUS_CALL = re.compile(r"\b(?:success|failure|always|cancelled)\s*\(", re.I)


def condition(value, ctx, status):
    """A job or step `if:`. Without a status function GitHub adds success() (docs: "Expressions")."""
    s = str(value).strip()
    m = _EXPR.fullmatch(s)
    if m:
        s = m.group(1)
    if not _STATUS_CALL.search(s) and not status("success"):
        return False
    v = evaluate(s, ctx, status)
    return bool(v) and v != "false"


# ---------------------------------------------------------------- the runner

def parse_output_file(path):
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)<<(.+)$", line)
        if m:
            key, delim, body = m.group(1), m.group(2), []
            i += 1
            while i < len(lines) and lines[i] != delim:
                body.append(lines[i])
                i += 1
            out[key] = "\n".join(body)
        elif "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
        i += 1
    return out


class Run(object):
    """One workflow run: per job its result, outputs and step log."""

    def __init__(self, name):
        self.name = name
        self.jobs = {}
        self.artifacts = {}
        self.log = []

    def result(self, job):
        return self.jobs[job]["result"]

    def outputs(self, job):
        return self.jobs[job]["outputs"]

    def text(self):
        return "\n".join(self.log)


class Runner(object):
    """Runs workflow files against a local origin with a FakeGh and a fake claude."""

    def __init__(self, tmp, origin, fake, variables=None, model=None, extra_env=None):
        self.tmp = tmp
        self.origin = origin
        self.fake = fake
        self.vars = dict(variables or {})
        self.model = model or (lambda name, ws: None)
        self.extra_env = dict(extra_env or {})
        self.tools = os.path.join(tmp, "tools")
        if not os.path.isdir(self.tools):
            os.makedirs(self.tools)
            os.symlink(sys.executable, os.path.join(self.tools, "python3"))
            git = shutil.which("git")
            if git:
                os.symlink(git, os.path.join(self.tools, "git"))
        self.claude_dir = os.path.join(tmp, "claude-bin")
        if not os.path.isdir(self.claude_dir):
            os.makedirs(self.claude_dir)
            fakes.write_fake_claude(self.claude_dir)
        self.claude_log = os.path.join(tmp, "claude.jsonl")
        self.gitconfig = os.path.join(tmp, "gitconfig")
        with open(self.gitconfig, "w") as f:
            f.write("[user]\n\tname = runner\n\temail = runner@example.com\n[commit]\n\tgpgsign = false\n"
                    "[init]\n\tdefaultBranch = main\n[advice]\n\tdetachedHead = false\n"
                    # No automatic maintenance: a detached gc packs loose objects while a
                    # clone of the origin copies them ("failed to copy file").
                    "[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n[receive]\n\tautogc = false\n")

    # -- public

    def claude_runs(self):
        if not os.path.exists(self.claude_log):
            return []
        with open(self.claude_log) as f:
            return [json.loads(line) for line in f if line.strip()]

    def run(self, workflow, event_name, event=None, inputs=None, ref="refs/heads/main"):
        base = tempfile.mkdtemp(prefix="run-", dir=self.tmp)
        main = os.path.join(base, "main")
        self._git(["clone", "-q", self.origin, main], cwd=base)
        with open(os.path.join(main, ".github", "workflows", workflow), encoding="utf-8") as f:
            wf = load(f.read())
        event = event or {}
        dispatch = ((wf.get("on") or {}).get("workflow_dispatch") or {}).get("inputs") or {}
        given = dict(inputs or {})
        resolved = {}
        for k, spec in dispatch.items():
            resolved[k] = given.get(k, spec.get("default", "")) if isinstance(spec, dict) else given.get(k, "")
        if event_name == "workflow_dispatch":
            event = dict(event, inputs=resolved)
        if "repository" not in event:
            # Every webhook payload names its repository; its default branch is main here.
            event = dict(event, repository={"full_name": SLUG, "default_branch": "main"})
        github = {"event": event, "event_name": event_name, "repository": SLUG, "run_id": RUN_ID, "run_attempt": "1",
                  "server_url": SERVER, "token": GITHUB_TOKEN, "ref": ref, "workflow": wf.get("name"),
                  "action": event.get("action")}
        pr = event.get("pull_request") or {}
        if pr:
            github["head_ref"] = (pr.get("head") or {}).get("ref")
            github["base_ref"] = (pr.get("base") or {}).get("ref")
        run = Run(workflow)
        ctx_base = {"github": github, "inputs": resolved, "vars": _Defaulting(self.vars),
                    "secrets": _Defaulting({})}
        for job_id in _order(wf["jobs"]):
            self._job(run, wf, job_id, base, ctx_base)
        return run

    # -- jobs and steps

    def _job(self, run, wf, job_id, base, ctx_base):
        job = wf["jobs"][job_id]
        needs = job.get("needs") or []
        needs = [needs] if isinstance(needs, str) else list(needs)
        needs_ctx = {n: {"result": run.jobs[n]["result"], "outputs": run.jobs[n]["outputs"]} for n in needs}

        def job_status(kind):
            results = [needs_ctx[n]["result"] for n in needs]
            if kind == "success":
                return all(r == "success" for r in results)
            return any(r == "failure" for r in results)

        ctx = dict(ctx_base, needs=needs_ctx, steps={})
        cond = job.get("if")
        go = job_status("success") if cond is None else condition(cond, ctx, job_status)
        if not go:
            run.jobs[job_id] = {"result": "skipped", "outputs": {}, "steps": {}}
            run.log.append("job %s: skipped" % job_id)
            return
        environment = job.get("environment")
        if isinstance(environment, dict):
            environment = environment.get("name")
        if environment:
            ref = ctx_base["github"].get("ref")
            if environment != ENVIRONMENT or ref != ENVIRONMENT_BRANCH:
                run.jobs[job_id] = {"result": "failure", "outputs": {}, "steps": {}}
                run.log.append("job %s: failure (environment %s does not allow %s)" % (job_id, environment, ref))
                return
            ctx["secrets"] = _Defaulting(SECRETS)
        ws = os.path.join(base, job_id)
        os.makedirs(ws)
        state = {"failed": False}

        def step_status(kind):
            return (not state["failed"]) if kind == "success" else state["failed"]

        job_env = {k: to_text(interpolate(v, ctx, step_status)) for k, v in (job.get("env") or {}).items()}
        timeout = min(int(job.get("timeout-minutes") or 10) * 60, 600)
        run.log.append("job %s: start" % job_id)
        self._steps(run, job.get("steps") or [], ws, ctx, job_env, state, step_status, timeout, base)
        outputs = {k: to_text(interpolate(v, ctx, step_status)) for k, v in (job.get("outputs") or {}).items()}
        result = "failure" if state["failed"] else "success"
        run.jobs[job_id] = {"result": result, "outputs": outputs, "steps": ctx["steps"], "workspace": ws}
        run.log.append("job %s: %s %s" % (job_id, result, json.dumps(outputs, sort_keys=True)))

    def _steps(self, run, steps, ws, ctx, job_env, state, step_status, timeout, base):
        for i, st in enumerate(steps):
            name = st.get("name") or st.get("uses") or "step %d" % i
            cond = st.get("if")
            go = (not state["failed"]) if cond is None else condition(cond, ctx, step_status)
            sid = st.get("id")
            if not go:
                if sid:
                    ctx["steps"][sid] = {"outputs": {}, "outcome": "skipped", "conclusion": "skipped"}
                run.log.append("  step %s: skipped" % name)
                continue
            env = dict(job_env)
            env.update({k: to_text(interpolate(v, ctx, step_status)) for k, v in (st.get("env") or {}).items()})
            try:
                if "run" in st:
                    ok, outputs = self._shell(run, name, st["run"], ws, env, timeout)
                else:
                    ok, outputs = self._uses(run, st, ws, ctx, env, step_status, timeout, base)
            except ExpressionError as e:
                ok, outputs = False, {}
                run.log.append("  step %s: expression error %s" % (name, e))
            outcome = "success" if ok else "failure"
            soft = str(st.get("continue-on-error", "")).strip() == "true"
            if sid:
                ctx["steps"][sid] = {"outputs": outputs, "outcome": outcome,
                                     "conclusion": "success" if (ok or soft) else "failure"}
            run.log.append("  step %s: %s%s" % (name, outcome, " (continue-on-error)" if (soft and not ok) else ""))
            if not ok and not soft:
                state["failed"] = True

    def _env(self, ws, env):
        e = {
            "PATH": os.pathsep.join([self.fake.bin, self.tools, SYSTEM_PATH]),
            "HOME": self.tmp, "TMPDIR": self.tmp, "RUNNER_TEMP": self.tmp, "LANG": "C.UTF-8",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": self.gitconfig,
            "GITHUB_REPOSITORY": SLUG, "GITHUB_RUN_ID": RUN_ID, "GITHUB_SERVER_URL": SERVER,
            "GITHUB_WORKSPACE": ws, "CI": "true",
            "CLAUDE_BIN": os.path.join(self.claude_dir, "claude"), "FAKE_CLAUDE_LOG": self.claude_log,
            "FAKE_GH_RECORD_TOKEN": "1",
        }
        e.update({k: v for k, v in self.fake.vars().items() if k != "GH_TOKEN"})
        e.update(self.extra_env)
        e.update(env)
        return e

    def _shell(self, run, name, script, ws, env, timeout):
        step_dir = tempfile.mkdtemp(prefix="step-", dir=self.tmp)
        path = os.path.join(step_dir, "run.sh")
        with open(path, "w", encoding="utf-8") as f:
            f.write(script)
        out_file = os.path.join(step_dir, "output")
        open(out_file, "w").close()
        e = self._env(ws, env)
        e["GITHUB_OUTPUT"] = out_file
        e["GITHUB_STEP_SUMMARY"] = os.path.join(step_dir, "summary.md")
        p = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", path], cwd=ws, env=e,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                           timeout=timeout)
        run.log.append("  step %s: exit %d\n%s" % (name, p.returncode, _indent(p.stdout)))
        return p.returncode == 0, parse_output_file(out_file)

    def _uses(self, run, st, ws, ctx, env, step_status, timeout, base):
        uses = st["uses"]
        w = {k: to_text(interpolate(v, ctx, step_status)) for k, v in (st.get("with") or {}).items()}
        if uses == "actions/checkout@v4":
            if w.get("ref") != "main":
                run.log.append("  checkout refused: ref %r is not main" % w.get("ref"))
                return False, {}
            tmp = os.path.join(tempfile.mkdtemp(prefix="clone-", dir=base), "repo")
            self._git(["clone", "-q", self.origin, tmp], cwd=base)
            self._git(["checkout", "-q", "main"], cwd=tmp)
            for name in os.listdir(tmp):
                shutil.move(os.path.join(tmp, name), os.path.join(ws, name))
            os.rmdir(tmp)
            return True, {}
        if uses == "actions/setup-python@v5":
            return True, {}
        if uses == "actions/upload-artifact@v4":
            src = os.path.join(ws, w["path"])
            hidden = any(part.startswith(".") for part in w["path"].strip("/").split("/"))
            if hidden and w.get("include-hidden-files") != "true":
                run.log.append("  upload %s: the path is hidden and include-hidden-files is not true" % w["name"])
                return False, {}
            if w["name"] in run.artifacts:
                run.log.append("  upload %s: an artifact with this name exists in the run" % w["name"])
                return False, {}
            if not os.path.isdir(src) or not os.listdir(src):
                if w.get("if-no-files-found", "warn") == "error":
                    run.log.append("  upload %s: no files" % w["name"])
                    return False, {}
                return True, {}
            dest = os.path.join(base, "artifacts", w["name"])
            shutil.copytree(src, dest, symlinks=True)
            run.artifacts[w["name"]] = dest
            return True, {}
        if uses == "actions/download-artifact@v4":
            if w["name"] not in run.artifacts:
                run.log.append("  download %s: no such artifact in this run" % w["name"])
                return False, {}
            dest = os.path.join(ws, w.get("path") or ".")
            shutil.copytree(run.artifacts[w["name"]], dest, symlinks=True, dirs_exist_ok=True)
            return True, {}
        if uses == "actions/create-github-app-token@v3":
            ok = w.get("client-id") == SECRETS["MKT_CONTROL_APP_CLIENT_ID"] and \
                w.get("private-key") == SECRETS["MKT_CONTROL_APP_PRIVATE_KEY"] and "app-id" not in w
            run.log.append("  app token: %s" % ("minted" if ok else "refused (secrets missing)"))
            return ok, ({"token": APP_TOKEN} if ok else {})
        if uses == MODEL_ACTION:
            return self._composite(run, w, ws, ctx, env, timeout, base)
        run.log.append("  unknown action %s" % uses)
        return False, {}

    def _composite(self, run, w, ws, outer_ctx, env, timeout, base):
        path = os.path.join(ws, MODEL_ACTION, "action.yml")
        with open(path, encoding="utf-8") as f:
            action = load(f.read())
        inputs = {}
        for k, spec in (action.get("inputs") or {}).items():
            if k in w:
                inputs[k] = w[k]
            elif str(spec.get("required")) == "true":
                run.log.append("  control-model: input %s is required" % k)
                return False, {}
            else:
                inputs[k] = spec.get("default", "")
        name = inputs["name"]
        verdict = self.model(name, ws)
        target = os.path.join(ws, ".mkt", "control", name + ".json")
        env = dict(env)
        if verdict is not None:
            fixture = os.path.join(tempfile.mkdtemp(prefix="verdict-", dir=self.tmp), name + ".json")
            with open(fixture, "w", encoding="utf-8") as f:
                json.dump(verdict, f)
            env["FAKE_CLAUDE_FIXTURE"] = fixture
            env["FAKE_CLAUDE_TARGET"] = target
        ctx = dict(outer_ctx, inputs=inputs, steps={})
        state = {"failed": False}

        def step_status(kind):
            return (not state["failed"]) if kind == "success" else state["failed"]

        run.log.append("  control-model %s: start" % name)
        self._steps(run, action["runs"]["steps"], ws, ctx, env, state, step_status, timeout, base)
        return not state["failed"], {}

    def _git(self, args, cwd):
        e = {"PATH": os.pathsep.join([self.tools, SYSTEM_PATH]), "HOME": self.tmp, "GIT_CONFIG_NOSYSTEM": "1",
             "GIT_CONFIG_GLOBAL": self.gitconfig, "LANG": "C"}
        p = subprocess.run(["git"] + args, cwd=cwd, env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
        if p.returncode != 0:
            raise AssertionError("git %s failed: %s" % (" ".join(args), p.stderr))
        return p.stdout.strip()


class _Defaulting(dict):
    """vars and secrets: an unset name reads as the empty string, as on GitHub."""

    def get(self, key, default=None):
        return dict.get(self, key, "")


def _order(jobs):
    done = []
    pending = list(jobs)
    while pending:
        for j in pending:
            needs = jobs[j].get("needs") or []
            needs = [needs] if isinstance(needs, str) else needs
            if all(n in done for n in needs):
                done.append(j)
                pending.remove(j)
                break
        else:
            raise AssertionError("a needs cycle among %s" % pending)
    return done


def _indent(text):
    return "\n".join("    | " + line for line in (text or "").rstrip("\n").split("\n")) if text else ""
