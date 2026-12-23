#!/usr/bin/env python3
"""owner-routes: which files can make the address of an owner page, what the build wrote at each such address, and
which code files the build steps after `astro build` import (review 2, finding R2-M3; drill L of
eng/runbooks/drills.md). A tool for you, not a required check.

    python3 eng/core/checks/owner_routes.py [--dist DIR] [--log FILE]

1. Tree. Every file of the HEAD tree below the pages and public folders of eng/policy/paths.json "routes" that can make
   an owner page's address (lib/pack.py PathPolicy.route_match), with its class and the address. A file is "named"
   when an owner pattern names it (the owner page itself), "route" when only the route rule holds it. A file that the
   route rule makes owner and no owner pattern names is a finding: two files can make that address.
2. Build steps. The files that the "build" script of each package.json runs with node, and what they import (static
   and literal dynamic imports, ssrLoadModule('/...') from the repository root, @scope/name through the workspace's
   package.json exports), followed through owner files. Each gated or code file reached is listed with the owner file
   that imports it. Not a finding: read whether a value of a code file decides where the step writes (choice 16 of
   eng/policy/README.md). A computed import or a file read with readFileSync is not seen.
3. --dist DIR (the built site, apps/web/dist). Every built file whose address has the shape of an owner page's
   address, by address. Findings: one address served by two files (en/privacy/index.html beside en/privacy.html or
   beside a file en/privacy); a file that is not the one a page writes (en/privacy/index.html or en/privacy.html; for
   an address with a dot, such as robots.txt, the file itself); a page that is not an HTML document, whose <html lang>
   is not the language of its address, or whose canonical link names another address; a text address (robots.txt)
   that is not UTF-8 text; and an owner address with no built file, for each language that another owner page of the
   tree was built in. This checks the shape of each page, not who wrote it: a page that copies the owner page's
   language and canonical link passes. Cloudflare serves en/privacy.html at /en/privacy too (not verified which
   one wins).
4. --log FILE (what pnpm build printed). Each line in which Astro says that two routes make one address ("Could not
   render ... conflicts with higher priority route ..."). A finding: such a line for an owner page's address, unless
   the route that Astro kept is the owner route itself and the other route differs from it.

Run it on main in your clone, after pnpm build: then the build ran code that you approved. On an agent's branch the
build runs the agent's code, and that code also writes the log and the built files, so the output proves nothing
there; the eng-paths check (the routes rule) is the wall for a pull request. Exit codes: 0 no finding, 1 a finding,
2 the tool could not run. The output names paths, addresses, classes and the lang and canonical values it read.
"""

import json
import os
import posixpath
import re
import sys
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from checks import common  # noqa: E402
from lib import pack  # noqa: E402

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_NODE_RUN = re.compile(r"""(?:^|[\s;&|(])node\s+(?:-\S+\s+)*([^\s;&|()'"]+)""")
_IMPORT = re.compile(r"""\bfrom\s*['"]([^'"\n]+)['"]|\bimport\s*\(?\s*['"]([^'"\n]+)['"]|"""
                     r"""\brequire\(\s*['"]([^'"\n]+)['"]|\bssrLoadModule\(\s*['"]([^'"\n]+)['"]""")
_TRY = ("", ".ts", ".tsx", ".mts", ".mjs", ".js", ".cjs", ".json", "/index.ts", "/index.mjs", "/index.js")
_HTML_TAG = re.compile(r"<html\b[^>]*>", re.I)
_LANG = re.compile(r"""\slang\s*=\s*["']?([^"'\s>]*)""", re.I)
_LINK = re.compile(r"<link\b[^>]*>", re.I)
_CANONICAL = re.compile(r"""\srel\s*=\s*["']?canonical["'\s>/]""", re.I)
_HREF = re.compile(r"""\shref\s*=\s*["']([^"']*)["']""", re.I)
_CONFLICT = re.compile(r"Could not render `([^`]*)` from route `([^`]*)` as it conflicts with higher priority route "
                       r"`([^`]*)`")


def _owner_address(policy, rel):
    """The owner address (as in routes.owner) whose shape a served path has, or None. rel has no leading slash."""
    parts = pack._route_parts(rel, False)
    for route, oparts in policy.routes[2]:
        if pack._route_overlap(parts, oparts) == 2:
            return route
    return None


def _served_key(rel):
    """The address that Cloudflare serves a built file at, without the leading slash: en/privacy for
    en/privacy/index.html, en/privacy.html and en/privacy. Letter case is ignored, as on a Mac."""
    low = rel.lower()
    if low == "index.html" or low.endswith("/index.html"):
        rel = rel[:-len("index.html")].rstrip("/")
    elif low.endswith(".html") and len(rel) > 5:
        rel = rel[:-5]
    return rel.lower()


def _tree():
    raw = common.git(["ls-tree", "-r", "-z", "--name-only", "HEAD"]).stdout.decode("utf-8", "surrogateescape")
    return sorted(x for x in raw.split("\0") if x)


def tree_findings(policy, tree, out):
    """Lines for the HEAD tree; returns (the number of findings, the owner addresses that an owner pattern's file
    makes)."""
    owner_rx = policy._rx["owner"]
    found = 0
    named_routes = set()
    out.append("Files that can make an owner page's address (HEAD):")
    for p in tree:
        rcls, route = policy.route_match(p)
        if rcls is None:
            continue
        named = any(rx.match(p) for rx in owner_rx)
        cls = policy.classify(p)
        line = "  %-5s %-5s /%s  %s" % (cls, "named" if named else "route", route, common.safe_text(p))
        if named and rcls == "owner":
            named_routes.add(route)
        if rcls == "owner" and not named:
            found += 1
            line += "  FINDING: two files can make /%s; only the owner page may" % route
        elif rcls == "gated":
            line += "  (read what its getStaticPaths returns)"
        out.append(line)
    return found, named_routes


def _workspace(tree):
    """{package name: (folder, exports)} for each package.json of the tree, and the build scripts as
    (package.json path, script text)."""
    names, builds = {}, []
    for p in tree:
        if posixpath.basename(p) != "package.json" or "node_modules/" in p:
            continue
        try:
            data = json.loads(common.show("HEAD", p) or "{}")
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        folder = posixpath.dirname(p)
        if isinstance(data.get("name"), str):
            exports = data.get("exports")
            if not isinstance(exports, dict):
                exports = {".": exports if isinstance(exports, str) else data.get("main") or "./index"}
            names[data["name"]] = (folder, exports)
        scripts = data.get("scripts")
        if isinstance(scripts, dict) and isinstance(scripts.get("build"), str):
            builds.append((p, scripts["build"]))
    return names, builds


def _export_target(exports, sub):
    target = exports.get(sub)
    if target is None and sub != ".":
        for key, value in exports.items():
            if isinstance(key, str) and key.endswith("/*") and sub.startswith(key[:-1]) and isinstance(value, str):
                target = value.replace("*", sub[len(key) - 1:])
                break
    if isinstance(target, dict):
        target = target.get("import") or target.get("default")
    return target if isinstance(target, str) else None


def _resolve(spec, importer, names, files):
    """The tree path an import names, or None (a package from outside the workspace, a node: module)."""
    if spec.startswith("./") or spec.startswith("../"):
        base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), spec))
    elif spec.startswith("/"):
        base = posixpath.normpath(spec.lstrip("/"))
    else:
        bits = spec.split("/")
        n = 2 if spec.startswith("@") else 1
        name = "/".join(bits[:n])
        if name not in names:
            return None
        folder, exports = names[name]
        target = _export_target(exports, "/".join(["."] + bits[n:]))
        if target is None:
            return None
        base = posixpath.normpath(posixpath.join(folder, target))
    if base.startswith("../") or base == "..":
        return None
    for ext in _TRY:
        if base + ext in files:
            return base + ext
    if base.endswith(".js") and base[:-3] + ".ts" in files:
        return base[:-3] + ".ts"
    return None


def build_imports(policy, tree, out):
    """Lines for the gated and code files that the build steps import (not findings)."""
    files = set(tree)
    names, builds = _workspace(tree)
    seen = {}
    todo = []
    for pj, script in builds:
        for m in _NODE_RUN.finditer(script):
            f = posixpath.normpath(posixpath.join(posixpath.dirname(pj), m.group(1)))
            if f in files and f not in seen:
                seen[f] = pj + ' "build"'
                todo.append(f)
    reached = []
    while todo:
        f = todo.pop(0)
        cls = policy.classify(f)
        if cls != "owner":
            reached.append((cls, f, seen[f]))
            continue
        text = common.show("HEAD", f) or ""
        for m in _IMPORT.finditer(text):
            spec = next(g for g in m.groups() if g)
            r = _resolve(spec, f, names, files)
            if r is not None and r not in seen:
                seen[r] = f
                todo.append(r)
    out.append("Gated and code files that a build step imports (read whether one decides where the step writes):")
    for cls, f, by in sorted(reached):
        out.append("  %-5s %s  <- %s" % (cls, common.safe_text(f), common.safe_text(by)))
    if not reached:
        out.append("  none")


def _expected_files(route, key):
    """The built files that an owner page writes for its address key (lowercase, no leading slash)."""
    if "." in route.split("/")[-1]:
        return [key]
    return [key + "/index.html", key + ".html"]


def _page_problems(data, route, key):
    """What is wrong with the one built file at an owner address, as short phrases (none when its shape is right)."""
    if "." in route.split("/")[-1]:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return ["not UTF-8 text"]
        return ["not text (a NUL byte)"] if b"\0" in data else []
    text = data.decode("utf-8", "replace")
    if not text.lstrip("﻿ \t\r\n")[:14].lower() == "<!doctype html":
        return ["not an HTML page"]
    problems = []
    lang = None
    rparts, kparts = route.split("/"), key.split("/")
    if len(rparts) == len(kparts):
        for r, k in zip(rparts, kparts):
            if r == "[lang]":
                lang = k
    tag = _HTML_TAG.search(text)
    if lang is not None:
        m = _LANG.search(tag.group(0)) if tag else None
        said = m.group(1) if m else ""
        if said.lower() != lang:
            problems.append("its <html lang> is %r, not %r" % (common.safe_text(said), lang))
    for link in _LINK.finditer(text):
        if _CANONICAL.search(link.group(0)):
            href = _HREF.search(link.group(0))
            path = urlsplit(href.group(1)).path.strip("/").lower() if href else ""
            if path != key:
                problems.append("its canonical link names /%s" % common.safe_text(path))
            break
    return problems


def dist_findings(policy, dist, named_routes, out):
    """Lines for a built site; returns the number of findings."""
    by_key, route_of = {}, {}
    for top, dirs, files in os.walk(dist):
        dirs.sort()
        for name in sorted(files):
            rel = os.path.relpath(os.path.join(top, name), dist).replace(os.sep, "/")
            route = _owner_address(policy, rel)
            if route is None:
                continue
            key = _served_key(rel)
            by_key.setdefault(key, []).append(rel)
            route_of[key] = route
    # The languages that an owner page was built in: each owner address of a named owner page is expected in each.
    values = {}
    for key, route in route_of.items():
        rparts, kparts = route.split("/"), key.split("/")
        if route in named_routes and len(rparts) == len(kparts):
            for r, k in zip(rparts, kparts):
                if r.startswith("["):
                    values.setdefault(r, set()).add(k)
    missing = []
    for route in sorted(named_routes):
        params = [r for r in route.split("/") if r.startswith("[")]
        if not params:
            keys = [route]
        elif len(params) == 1:
            keys = [route.replace(params[0], v) for v in sorted(values.get(params[0], ()))]
        else:
            keys = []
        missing.extend((k, route) for k in keys if k not in by_key)
    found = 0
    out.append("Built files at an owner page's address (%s):" % common.safe_text(dist))
    for key in sorted(set(by_key) | set(k for k, _ in missing)):
        files = by_key.get(key, [])
        line = "  /%s  %s" % (common.safe_text(key), ", ".join(common.safe_text(f) for f in files) or "-")
        problems = []
        if not files:
            problems.append("no built file at this owner address")
        elif len(files) > 1:
            problems.append("more than one file serves this address")
        else:
            route = route_of[key]
            if files[0] not in _expected_files(route, key):
                problems.append("not the file a page writes for /%s" % route)
            else:
                with open(os.path.join(dist, *files[0].split("/")), "rb") as f:
                    problems.extend(_page_problems(f.read(), route, key))
        if problems:
            found += 1
            line += "  FINDING: " + "; ".join(problems)
        out.append(line)
    if not by_key and not missing:
        out.append("  none")
    out.append("  (%d owner addresses)" % len(set(by_key) | set(k for k, _ in missing)))
    return found


def log_findings(policy, text, out):
    """Lines for a build log; returns the number of findings."""
    found = 0
    out.append("Routes that Astro says make the same address:")
    seen = False
    for line in _ANSI.sub("", text).splitlines():
        m = _CONFLICT.search(line)
        if not m:
            continue
        seen = True
        url, lost, kept = m.group(1), m.group(2), m.group(3)
        route = _owner_address(policy, url.strip("/"))
        row = "  %s  kept %s  dropped %s" % (common.safe_text(url), common.safe_text(kept), common.safe_text(lost))
        if route is not None and (kept != "/" + route or lost == kept):
            found += 1
            row += "  FINDING: the owner page /%s does not hold this address alone" % route
        out.append(row)
    if not seen:
        out.append("  none")
    return found


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    dist = log = None
    while argv:
        flag = argv.pop(0)
        if flag in ("--dist", "--log") and argv:
            if flag == "--dist":
                dist = argv.pop(0)
            else:
                log = argv.pop(0)
        else:
            sys.stderr.write("usage: owner_routes.py [--dist DIR] [--log FILE]\n")
            return 2
    try:
        policy = common.PACK.path_policy()
        if policy is None or policy.routes is None:
            raise common.CheckError("the path classes file has no routes")
        out = []
        tree = _tree()
        found, named_routes = tree_findings(policy, tree, out)
        build_imports(policy, tree, out)
        if dist is not None:
            if not os.path.isdir(dist):
                raise common.CheckError("%s is not a folder" % dist)
            found += dist_findings(policy, dist, named_routes, out)
        if log is not None:
            with open(log, encoding="utf-8", errors="replace") as f:
                found += log_findings(policy, f.read(), out)
    except (common.CheckError, pack.PackError, OSError) as e:
        sys.stderr.write("owner-routes: cannot run: %s\n" % common.safe_text(str(e)))
        return 2
    print("\n".join(out))
    print("owner-routes: %s" % ("%d finding(s)" % found if found else "no finding"))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
