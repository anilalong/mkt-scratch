"""A fake `gh` for tests: records every call and answers from a scenario file.

Scenario JSON: {"routes": [{"method": "GET", "path": "repos/acme/mkt/pulls", "status": 200,
"body": [...]}, ...]}. A route path without "?" matches any query string. A route may give
"responses": [{"status": ..., "body": ...}, ...], used in order (the last one repeats).
A string body with "raw": true is printed as is. Unmatched calls answer 404.

Like gh, an HTTP status of 400 or more prints the body on stdout, "gh: <message> (HTTP <n>)"
on stderr, and exits 1.
"""

import json
import os
import stat
import sys
import tempfile

FAKE_GH = r'''#!PYTHON
import json, os, sys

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

method = None
path = None
fields = {}
headers = []
i = 1
while i < len(argv):
    a = argv[i]
    if a in ("-X", "--method"):
        method = argv[i + 1]; i += 2; continue
    if a in ("-H", "--header"):
        headers.append(argv[i + 1]); i += 2; continue
    if a in ("-f", "--raw-field", "-F", "--field"):
        k, _, v = argv[i + 1].partition("=")
        if a in ("-F", "--field") and v.startswith("@"):
            with open(v[1:]) as fh:
                v = fh.read()
        elif a in ("-F", "--field") and v in ("true", "false"):
            v = (v == "true")
        if k.endswith("[]"):
            fields.setdefault(k, []).append(v)
        else:
            fields[k] = v
        i += 2; continue
    if path is None and not a.startswith("-"):
        path = a; i += 1; continue
    i += 1
if method is None:
    method = "POST" if fields else "GET"
path = (path or "").lstrip("/")
record({"argv": argv, "method": method, "path": path, "fields": fields, "headers": headers})

with open(scenario_path) as f:
    scenario = json.load(f)
try:
    with open(state_path) as f:
        state = json.load(f)
except (OSError, ValueError):
    state = {}

match = None
for n, route in enumerate(scenario.get("routes", [])):
    if route.get("method", "GET") != method:
        continue
    rp = route["path"]
    if rp == path or ("?" not in rp and path.split("?")[0] == rp):
        match = (n, route)
        break

if match is None:
    status, body, raw = 404, {"message": "Not Found"}, False
else:
    n, route = match
    if "responses" in route:
        k = state.get(str(n), 0)
        resp = route["responses"][min(k, len(route["responses"]) - 1)]
        state[str(n)] = k + 1
        with open(state_path, "w") as f:
            json.dump(state, f)
    else:
        resp = route
    status, body, raw = resp.get("status", 200), resp.get("body"), resp.get("raw", False)

out = body if (raw and isinstance(body, str)) else json.dumps(body)
sys.stdout.write(out)
if status >= 400:
    msg = body.get("message", "error") if isinstance(body, dict) else "error"
    sys.stderr.write("gh: %s (HTTP %d)\n" % (msg, status))
    sys.exit(1)
sys.exit(0)
'''


class FakeGh(object):
    """Context manager: a temp dir with a fake gh on PATH. Use .env() for subprocess env."""

    def __init__(self, routes=None):
        self.routes = routes or []

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.bin = os.path.join(d, "bin")
        os.mkdir(self.bin)
        gh = os.path.join(self.bin, "gh")
        with open(gh, "w") as f:
            f.write(FAKE_GH.replace("PYTHON", sys.executable, 1))
        os.chmod(gh, os.stat(gh).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.log = os.path.join(d, "calls.jsonl")
        self.scenario = os.path.join(d, "scenario.json")
        self.set_routes(self.routes)
        return self

    def __exit__(self, *exc):
        self.tmp.cleanup()

    def set_routes(self, routes):
        self.routes = routes
        with open(self.scenario, "w") as f:
            json.dump({"routes": routes}, f)
        if os.path.exists(self.scenario + ".state"):
            os.remove(self.scenario + ".state")

    def env(self, **extra):
        env = {k: v for k, v in os.environ.items()
               if k not in ("GITHUB_ACTIONS", "CLAUDE_CODE_REMOTE", "CLAUDE_PROJECT_DIR", "ROLE",
                            "MKT_HOOK_TEST", "MKT_REPO_SLUG", "MKT_NOW", "GH_TOKEN", "GITHUB_TOKEN")}
        env["PATH"] = self.bin + os.pathsep + env.get("PATH", "")
        env["FAKE_GH_LOG"] = self.log
        env["FAKE_GH_SCENARIO"] = self.scenario
        env["GITHUB_REPOSITORY"] = "acme/mkt"
        env.update(extra)
        return env

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f if line.strip()]

    def calls_to(self, method, path_start):
        return [c for c in self.calls() if c.get("method") == method and c.get("path", "").startswith(path_start)]
