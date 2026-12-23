"""Fakes for the control-plane tests: a gh that records calls, and a claude that writes a verdict.

FakeGh scenario JSON:

    {"routes": [{"method": "GET", "path": "repos/acme/mkt/pulls", "status": 200, "body": [...]}, ...],
     "files": {"control-state:control/kill.yaml": {"content": "...", "sha": "s1"}}}

- A route path with "?" must match the request path exactly; without "?" it matches any query.
- "responses": [...] are used in order (the last repeats). "pages": [...] prints each body in turn,
  the way gh --paginate does. A response {"passthrough": true} falls through to the files store.
  A response may carry "mutate": {"<branch>:<path>": "<new content>"}, applied before it answers
  (another writer got there first).
- Without a matching route, the contents API runs against "files": GET .../contents/<path>?ref=<b>
  (path and ref URL-decoded, as GitHub does)
  and PUT .../contents/<path> with a sha precondition (409 on a stale sha, 422 when a sha is
  missing for an existing file). Every PUT is appended to "commits" in the state file.
- Unmatched calls answer 404. HTTP 400 or more prints the body on stdout, "gh: <message> (HTTP n)"
  on stderr, and exits 1, like gh.

Each call is recorded: argv, method, path, headers, body (parsed JSON of --input), paginate, and
whether a token was in the environment (never its value). With FAKE_GH_RECORD_TOKEN=1 the GH_TOKEN
value is recorded too, for tests that hand out fake tokens and check which one a call used.
"""

import base64
import json
import os
import stat
import sys
import tempfile
from unittest import mock

FAKE_GH = r'''#!PYTHON
import base64, hashlib, json, os, sys
from urllib.parse import unquote

argv = sys.argv[1:]
log_path = os.environ["FAKE_GH_LOG"]
scenario_path = os.environ["FAKE_GH_SCENARIO"]
state_path = scenario_path + ".state"

def record(entry):
    with open(log_path, "a") as f:
        f.write(json.dumps(entry) + "\n")

if not argv or argv[0] != "api":
    record({"argv": argv, "unsupported": True})
    sys.stderr.write("fake gh: only 'gh api' is supported\n")
    sys.exit(4)

method, path, headers, body, paginate = None, None, [], None, False
i = 1
while i < len(argv):
    a = argv[i]
    if a in ("-X", "--method"):
        method = argv[i + 1]; i += 2; continue
    if a in ("-H", "--header"):
        headers.append(argv[i + 1]); i += 2; continue
    if a == "--input":
        src = argv[i + 1]
        raw = sys.stdin.read() if src == "-" else open(src).read()
        body = json.loads(raw) if raw.strip() else None
        i += 2; continue
    if a == "--paginate":
        paginate = True; i += 1; continue
    if path is None and not a.startswith("-"):
        path = a; i += 1; continue
    i += 1
method = method or ("POST" if body is not None else "GET")
path = (path or "").lstrip("/")
entry = {"argv": argv, "method": method, "path": path, "headers": headers, "body": body,
         "paginate": paginate, "has_token": bool(os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN"))}
if os.environ.get("FAKE_GH_RECORD_TOKEN") == "1":
    entry["token"] = os.environ.get("GH_TOKEN", "")
record(entry)

with open(scenario_path) as f:
    scenario = json.load(f)
try:
    with open(state_path) as f:
        state = json.load(f)
except (OSError, ValueError):
    state = {}
state.setdefault("counters", {})
state.setdefault("files", scenario.get("files", {}))
state.setdefault("commits", [])

def save():
    with open(state_path, "w") as f:
        json.dump(state, f)

def answer(status, body, raw=False):
    save()
    out = body if (raw and isinstance(body, str)) else json.dumps(body)
    if body is not None:
        sys.stdout.write(out)
    if status >= 400:
        msg = body.get("message", "error") if isinstance(body, dict) else "error"
        sys.stderr.write("gh: %s (HTTP %d)\n" % (msg, status))
        sys.exit(1)
    sys.exit(0)

def files_store():
    bare, _, query = path.partition("?")
    parts = bare.split("/")
    if len(parts) < 5 or parts[0] != "repos" or parts[3] != "contents":
        return answer(404, {"message": "Not Found"})
    fpath = unquote("/".join(parts[4:]))
    if method == "GET":
        ref = "main"
        for kv in query.split("&"):
            if kv.startswith("ref="):
                ref = unquote(kv[4:])
        f = state["files"].get(ref + ":" + fpath)
        if f is None:
            return answer(404, {"message": "Not Found"})
        data = f["content"].encode("utf-8")
        return answer(200, {"type": "file", "encoding": "base64", "size": len(data), "path": fpath,
                            "sha": f["sha"], "content": base64.b64encode(data).decode("ascii")})
    if method == "PUT":
        branch = (body or {}).get("branch", "main")
        key = branch + ":" + fpath
        cur = state["files"].get(key)
        if cur is not None and (body or {}).get("sha") != cur["sha"]:
            if not (body or {}).get("sha"):
                return answer(422, {"message": "Invalid request. \"sha\" wasn't supplied."})
            return answer(409, {"message": "%s does not match %s" % (fpath, (body or {}).get("sha"))})
        if cur is None and (body or {}).get("sha"):
            return answer(404, {"message": "Not Found"})
        text = base64.b64decode(body["content"]).decode("utf-8")
        new_sha = hashlib.sha1(text.encode("utf-8")).hexdigest()
        state["files"][key] = {"content": text, "sha": new_sha}
        state["commits"].append({"key": key, "message": body.get("message"), "sha": new_sha})
        return answer(201 if cur is None else 200,
                      {"content": {"sha": new_sha, "path": fpath}, "commit": {"sha": "c%d" % len(state["commits"])}})
    return answer(404, {"message": "Not Found"})

match = None
for n, route in enumerate(scenario.get("routes", [])):
    if route.get("method", "GET") != method:
        continue
    rp = route["path"]
    if rp == path or ("?" not in rp and path.split("?")[0] == rp):
        match = (n, route)
        break

if match is None:
    files_store()

n, route = match
if "pages" in route:
    save()
    for page in route["pages"]:
        sys.stdout.write(json.dumps(page))
    sys.exit(0)
if "responses" in route:
    k = state["counters"].get(str(n), 0)
    resp = route["responses"][min(k, len(route["responses"]) - 1)]
    state["counters"][str(n)] = k + 1
else:
    resp = route
for key, text in (resp.get("mutate") or {}).items():
    state["files"][key] = {"content": text, "sha": hashlib.sha1(text.encode("utf-8")).hexdigest()}
if resp.get("passthrough"):
    files_store()
answer(resp.get("status", 200), resp.get("body"), resp.get("raw", False))
'''


class FakeGh(object):
    """Context manager: a temp dir with a fake gh. env() for subprocesses, patched() in-process."""

    SLUG = "acme/mkt"

    def __init__(self, routes=None, files=None):
        self.routes = routes or []
        self.files = files or {}

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.bin = os.path.join(d, "bin")
        os.mkdir(self.bin)
        self.gh = os.path.join(self.bin, "gh")
        with open(self.gh, "w") as f:
            f.write(FAKE_GH.replace("PYTHON", sys.executable, 1))
        os.chmod(self.gh, os.stat(self.gh).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.log = os.path.join(d, "calls.jsonl")
        self.scenario = os.path.join(d, "scenario.json")
        self.set(self.routes, self.files)
        return self

    def __exit__(self, *exc):
        self.tmp.cleanup()

    def set(self, routes=None, files=None):
        self.routes = routes if routes is not None else self.routes
        self.files = files if files is not None else self.files
        with open(self.scenario, "w") as f:
            json.dump({"routes": self.routes, "files": self.files}, f)
        for p in (self.scenario + ".state", self.log):
            if os.path.exists(p):
                os.remove(p)

    def vars(self):
        return {
            "GH_BIN": self.gh,
            "FAKE_GH_LOG": self.log,
            "FAKE_GH_SCENARIO": self.scenario,
            "GITHUB_REPOSITORY": self.SLUG,
            "GH_TOKEN": "test-token-not-real",
            "MKT_GH_BACKOFF_SECONDS": "0",
        }

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items()
               if k not in ("GITHUB_ACTIONS", "CLAUDE_CODE_REMOTE", "ROLE", "MKT_HOOK_TEST", "GH_TOKEN",
                            "GITHUB_TOKEN", "MKT_COMMENT_AUTHOR")}
        env.update(self.vars())
        env.update(extra)
        return env

    def patched(self, **extra):
        values = self.vars()
        values.update(extra)
        return mock.patch.dict(os.environ, values)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f if line.strip()]

    def calls_to(self, method, path_start):
        return [c for c in self.calls() if c.get("method") == method and c.get("path", "").startswith(path_start)]

    def state(self):
        try:
            with open(self.scenario + ".state") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {"files": self.files, "commits": []}

    def file(self, key):
        f = self.state()["files"].get(key)
        return f["content"] if f else None


def contents_body(text, sha):
    """A contents API GET response for a file."""
    data = text.encode("utf-8")
    return {"type": "file", "encoding": "base64", "size": len(data), "sha": sha,
            "content": base64.b64encode(data).decode("ascii")}


FAKE_CLAUDE = r'''#!PYTHON
import json, os, sys, time

if sys.argv[1:] == ["--version"]:
    vfile = os.path.abspath(__file__) + ".version"
    version = open(vfile).read().strip() if os.path.exists(vfile) else "2.1.296"
    print(version + " (Claude Code)")
    sys.exit(0)
keep = {}
for k, v in os.environ.items():
    if k.startswith("CLAUDE") or k.startswith("MKT_") or k in ("ROLE", "DISABLE_AUTOUPDATER"):
        keep[k] = v
entry = {"argv": sys.argv[1:], "env": keep, "cwd": os.getcwd(), "stdin": sys.stdin.read(),
         "has_api_key": bool(os.environ.get("ANTHROPIC_API_KEY")), "has_gh_token": bool(os.environ.get("GH_TOKEN"))}
with open(os.environ["FAKE_CLAUDE_LOG"], "a") as f:
    f.write(json.dumps(entry) + "\n")
sleep = float(os.environ.get("FAKE_CLAUDE_SLEEP", "0") or 0)
if sleep:
    time.sleep(sleep)
target = os.environ.get("FAKE_CLAUDE_TARGET")
fixture = os.environ.get("FAKE_CLAUDE_FIXTURE")
if target and fixture:
    with open(fixture) as src, open(target, "w") as dst:
        dst.write(src.read())
extra = os.environ.get("FAKE_CLAUDE_EXTRA")
if extra:
    with open(extra, "w") as f:
        f.write("written by the model\n")
link = os.environ.get("FAKE_CLAUDE_SYMLINK")
if link:
    os.symlink("/etc/hosts", link)
sys.stderr.write("fake claude: done\n")
print(json.dumps({"type": "result", "subtype": os.environ.get("FAKE_CLAUDE_SUBTYPE", "success"),
                  "is_error": False, "num_turns": 4, "total_cost_usd": 0.42, "duration_ms": 1234,
                  "session_id": "sess-1", "result": "FINAL TEXT THAT MUST NOT BE STORED"}))
sys.exit(int(os.environ.get("FAKE_CLAUDE_EXIT", "0")))
'''


def write_fake_claude(directory, name="claude", version=None):
    """A fake claude: --version prints `version` (default 2.1.296); a run logs to $FAKE_CLAUDE_LOG,
    copies $FAKE_CLAUDE_FIXTURE to $FAKE_CLAUDE_TARGET, prints a JSON result and exits $FAKE_CLAUDE_EXIT."""
    path = os.path.join(directory, name)
    with open(path, "w") as f:
        f.write(FAKE_CLAUDE.replace("PYTHON", sys.executable, 1))
    os.chmod(path, 0o755)
    if version is not None:
        with open(path + ".version", "w") as f:
            f.write(version + "\n")
    return path


FAKE_NPM = r'''#!PYTHON
import json, os, sys
with open(os.environ["FAKE_NPM_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
target = os.environ.get("FAKE_NPM_INSTALL_DIR")
if os.environ.get("FAKE_NPM_FAIL") or not target:
    sys.stderr.write("npm ERR! fake failure\n")
    sys.exit(1)
sys.path.insert(0, os.environ["FAKE_NPM_HELPERS"])
import fakes
fakes.write_fake_claude(target, version=os.environ.get("FAKE_NPM_CLAUDE_VERSION", "2.1.296"))
'''


def write_fake_npm(directory):
    """A fake npm that logs its argv to $FAKE_NPM_LOG and installs a fake claude into $FAKE_NPM_INSTALL_DIR."""
    path = os.path.join(directory, "npm")
    with open(path, "w") as f:
        f.write(FAKE_NPM.replace("PYTHON", sys.executable, 1))
    os.chmod(path, 0o755)
    return path


HELPERS_DIR = os.path.dirname(os.path.abspath(__file__))
