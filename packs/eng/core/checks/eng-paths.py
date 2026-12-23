#!/usr/bin/env python3
"""eng-paths: a pull request in the code repository changes only what agents may change (build plan section 6.6,
decisions Y21 and Y22, step C4; engineering draft 6.3).

Rules, on every pull request that is not wholly the owner's:

- bad-path-name   a changed path has a name with a line break, another control, invisible or blank character, a
                  private-use character, a backslash, a look-alike of a slash, an invalid byte, a very long name, or a
                  part that is empty, ., .., .git or git~1 or ends in a dot or a space (lib/pack.py bad_path_name, the
                  same rule as Owner Desk's). Git quotes such a name, a regular expression or fnmatch may read it
                  differently, and GitHub's own handling of it is not verified, so no other rule may decide on it.
                  Always fails; the classes make such a name owner as well. On a push to main (--tree) a name like
                  this in the tree fails too.
- owner-path      a path of the class owner (eng/policy/paths.json) changes. Always fails. A file below the pages or
                  public folder that can make an owner page's address is owner or gated by the routes rule
                  (lib/pack.py), and the line says which address.
- gated-path      a path of the class gated changes without the owner's owner-ok on the current head commit
                  (checks/owner_ok.py). A budget file whose change only tightens or adds passes without it.
- dept-branch     a department path (eng/cards/, eng/plan/, ...) changes outside an eng/ branch, or outside the
                  branches its branch_only row names.
- file-type       an added or changed file is not a regular file (a symbolic link or a submodule).
- owner-key       a key of an i18n file that starts with an owner prefix (eng/policy/eng-paths.json, Y22) is added,
                  changed or removed.
- i18n-unreadable an i18n file at the head is not a flat JSON object of strings, or names a key twice.
- test-removed    a test file is deleted or renamed away, a test file that a runner collected is renamed or moved
                  where no runner collects it (eng/policy/eng-paths.json tests.runners: x.test.ts to x.spec.ts, or an
                  e2e spec moved out of e2e/), or a test file holds fewer test cases than before (comments ignored).
- test-skipped    a test file gains .skip, .only, .fixme, .todo, .fails, skipIf, runIf, xit or fit, a computed member
                  of test, it, describe, suite or bench (describe['sk' + 'ip']), or an alias of one of them
                  (const later = describe).
- test-weakened   a test file holds fewer expect or assert calls than before (the test cases stay, their checks go).
- frozen          a key or path of eng/policy/freeze.json changes before its date.

owner-ok never covers bad-path-name, owner-path, owner-key, test-removed, test-skipped, test-weakened or frozen: those
change only by the owner's own pull request (a bad name: not at all, the owner renames it).

Not applicable (exit 0) only for an owner pull request: a branch outside eng/, opened by the owner, every commit
authored by the owner and committed by the owner or GitHub's web-flow, and no commit by the machine account. Only
--live can see the commits (the REST API); without it every pull request is checked.

Inputs: BASE_SHA, HEAD_SHA, HEAD_REF, PR_LABELS (checks/common.py); PR_NUMBER (with --live); ENG_OWNER_LOGIN and
ENG_BOT_LOGIN (the pack's logins); EVENT_ACTION, EVENT_LABEL, EVENT_SENDER (owner_ok.py); NOW_DATE outside Actions.

    python3 eng/core/checks/eng-paths.py [--live]     check one pull request
    python3 eng/core/checks/eng-paths.py --tree       check the policy files and count the classes of HEAD_SHA's tree
                                                      (a push to main)

The rules and policy files come from the folder of this script (in CI the base commit), so a pull request cannot
change the rules it is checked against. Exit codes: 0 pass or not applicable, 1 a rule failed, 2 the check could not
run. Output names paths, keys, logins and rule ids, never file content.
"""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from checks import common, owner_ok  # noqa: E402
from lib import pack  # noqa: E402

CHECK = "eng-paths"
PACK = common.PACK
PREFIX = PACK.branch_prefix
WEB_FLOW = "web-flow"
MAX_API_COMMITS = 250
REGULAR_MODES = ("100644", "100755")

RULES = {
    pack.BAD_PATH_RULE: pack.BAD_PATH_TEXT,
    "owner-path": "an owner-only path; only your own pull request may change it",
    "gated-path": "a gated path; it needs your owner-ok label on the current head commit",
    "dept-branch": "a department path that this branch may not change",
    "file-type": "agent pull requests add regular files only, no symbolic links or submodules",
    "owner-key": "an owner i18n key (Y22); only your own pull request may change it",
    "i18n-unreadable": "the i18n file must be a flat JSON object of strings with each key once",
    "test-removed": "a test file was deleted or lost test cases",
    "test-skipped": "a test file gained a skip, only, fixme, todo or fails marker, or a computed or aliased test function",
    "test-weakened": "a test file lost expect or assert calls",
    "frozen": "a frozen key or path (eng/policy/freeze.json) changed before its date",
}

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")


# ----------------------------------------------------------------------------------------------- policy files

def _policy_file(name):
    return PACK.local(common.CODE_ROOT, "policy/" + name)


def _load_json(path, what):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f, object_pairs_hook=_no_duplicates)
    except (OSError, ValueError) as e:
        raise common.CheckError("%s cannot be read (%s)" % (what, e.__class__.__name__))


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key")
        out[k] = v
    return out


def _patterns(value, what):
    if not isinstance(value, list) or not all(isinstance(p, str) and p for p in value):
        raise common.CheckError("%s must be a list of path patterns" % what)
    return value


def load_settings():
    """eng/policy/eng-paths.json, checked. A fault stops the check (exit 2)."""
    data = _load_json(_policy_file("eng-paths.json"), "eng/policy/eng-paths.json")
    if not isinstance(data, dict) or data.get("schema") != 1 or \
            set(data) - {"schema", "notes", "i18n", "tests", "budgets"}:
        raise common.CheckError("eng/policy/eng-paths.json must be schema 1 with i18n, tests and budgets")
    i18n = data.get("i18n") or {}
    prefixes = i18n.get("owner_prefixes")
    if not isinstance(prefixes, list) or not prefixes or not all(isinstance(p, str) and p.endswith(".") for p in prefixes):
        raise common.CheckError("eng-paths.json i18n.owner_prefixes must list prefixes that end in a dot")
    budgets = data.get("budgets") or {}
    if set(budgets) != {"lighthouse", "size_limit"} or not all(isinstance(v, str) and v for v in budgets.values()):
        raise common.CheckError("eng-paths.json budgets must name lighthouse and size_limit")
    return {
        "i18n_files": _patterns(i18n.get("files"), "eng-paths.json i18n.files"),
        "i18n_exclude": _patterns(i18n.get("exclude", []), "eng-paths.json i18n.exclude"),
        "owner_prefixes": tuple(prefixes),
        "test_files": _patterns((data.get("tests") or {}).get("files"), "eng-paths.json tests.files"),
        "runners": _runners((data.get("tests") or {}).get("runners")),
        "lighthouse": budgets["lighthouse"],
        "size_limit": budgets["size_limit"],
    }


def _runners(value):
    """{runner: [patterns]} of tests.runners: what each test runner collects. Required: without it the check cannot
    tell a test that stops running."""
    if not isinstance(value, dict) or not value:
        raise common.CheckError("eng-paths.json tests.runners must name each runner and the files it collects")
    return dict((name, _patterns(pats, "eng-paths.json tests.runners." + str(name))) for name, pats in value.items())


def load_freeze():
    """eng/policy/freeze.json: [{until, keys, paths, reason}]. A fault stops the check (exit 2)."""
    data = _load_json(_policy_file("freeze.json"), "eng/policy/freeze.json")
    if not isinstance(data, dict) or data.get("schema") != 1 or set(data) - {"schema", "notes", "entries"} or \
            not isinstance(data.get("entries"), list):
        raise common.CheckError("eng/policy/freeze.json must be schema 1 with a list of entries")
    out = []
    for n, e in enumerate(data["entries"], 1):
        if not isinstance(e, dict) or set(e) - {"until", "keys", "paths", "reason", "approved"} or \
                not _DATE.match(str(e.get("until", ""))) or common.parse_date(e.get("until")) is None:
            raise common.CheckError("freeze.json entry %d needs until (YYYY-MM-DD) and only known keys" % n)
        keys = e.get("keys", [])
        if not isinstance(keys, list) or not all(isinstance(k, str) and k for k in keys):
            raise common.CheckError("freeze.json entry %d: keys must be a list of i18n keys" % n)
        paths_ = _patterns(e.get("paths", []), "freeze.json entry %d paths" % n)
        if not keys and not paths_:
            raise common.CheckError("freeze.json entry %d names no key and no path" % n)
        if not isinstance(e.get("reason"), str) or not e["reason"].strip():
            raise common.CheckError("freeze.json entry %d needs a reason" % n)
        out.append({"until": common.parse_date(e["until"]), "keys": keys, "paths": paths_})
    return out


def _match(patterns, path, ignore_case=False):
    return any(pack.glob_match(p, path, ignore_case) for p in patterns)


def key_frozen(entry, key):
    for k in entry["keys"]:
        if k.endswith("*") and key.startswith(k[:-1]):
            return True
        if key == k:
            return True
    return False


# ----------------------------------------------------------------------------------------------- i18n

def read_i18n(text):
    """{key: value} of a flat i18n file, or None when it is not a flat JSON object of strings with unique keys."""
    if text is None:
        return {}
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicates)
    except ValueError:
        return None
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        return None
    return data


def changed_keys(before, after):
    keys = set(before) | set(after)
    return sorted(k for k in keys if before.get(k) != after.get(k))


# ----------------------------------------------------------------------------------------------- tests

def strip_js(text):
    """The code of a JS or TS file with comments removed and the inside of strings, templates and regular expressions
    blanked, so a commented-out test does not count and a string that says "test(" does not either. A template's
    substitutions stay code."""
    out = []
    i = 0
    n = len(text)
    subs = []           # the brace depth at which each open ${ started
    depth = 0
    last = ""           # the last significant character of code
    in_template = False
    while i < n:
        c = text[i]
        if in_template:
            if c == "\\":
                i += 2
            elif c == "`":
                out.append("`")
                i += 1
                in_template = False
                last = "`"
            elif text.startswith("${", i):
                out.append("${")
                i += 2
                depth += 1
                subs.append(depth)
                in_template = False
                last = "{"
            else:
                if c == "\n":
                    out.append("\n")
                i += 1
            continue
        if c == "}" and subs and depth == subs[-1]:
            subs.pop()
            depth -= 1
            out.append("}")
            i += 1
            in_template = True
            continue
        if text.startswith("//", i):
            e = text.find("\n", i)
            i = n if e < 0 else e
            continue
        if text.startswith("/*", i):
            e = text.find("*/", i + 2)
            i = n if e < 0 else e + 2
            out.append(" ")
            continue
        if c in "'\"":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            out.append(c + c)
            i = j + 1
            last = c
            continue
        if c == "`":
            out.append("`")
            i += 1
            in_template = True
            continue
        if c == "/" and (last == "" or last in "(,=:[!&|?{};+-*%<>~^"):
            j = i + 1
            cls = False
            while j < n and text[j] != "\n":
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "[":
                    cls = True
                elif text[j] == "]":
                    cls = False
                elif text[j] == "/" and not cls:
                    break
                j += 1
            out.append("//")
            i = j + 1
            last = "/"
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        out.append(c)
        if not c.isspace():
            last = c
        i += 1
    return "".join(out)


ASSERT_CALL = re.compile(r"(?<![\w.$])(?:expect|assert)\s*(?:\(|\??\.\s*[A-Za-z_])")
COMPUTED_TEST = re.compile(r"(?<![\w.$])(?:test|it|describe|suite|bench)\s*(?:\?\.\s*)?\[")
# An assignment (never ==, !=, <=, >= or =>) whose value is a bare test function: const later = describe.
ALIASED_TEST = re.compile(r"(?<![=!<>])=\s*(?:test|it|describe|suite|bench)\b(?!\s*(?:\??\.|\(|\[|\w|=))")
TEST_DECL = re.compile(r"(?<![\w.$])(?:test|it)\s*(?:\(|\.\s*(?:each|concurrent|sequential|skip|only|fixme|todo|fails|fail|"
                       r"slow|skipIf|runIf)\b)")
SKIP_MARK = re.compile(r"(?<![\w$])(?:test|it|describe|suite|bench)(?:\s*\??\.\s*[A-Za-z_]\w*)*?\s*\??\.\s*"
                       r"(?:skip|only|fixme|todo|skipIf|runIf|fails|fail)\b"
                       r"|(?<![\w.$])(?:xit|xtest|xdescribe|fit|fdescribe)\s*\(")


def count_tests(text):
    """(test cases, skip markers, assertions) in a test file, comments and strings ignored. A skip marker is a .skip
    or similar, a computed member of a test function (describe['sk' + 'ip']), or an alias of one."""
    if text is None:
        return 0, 0, 0
    code = strip_js(text)
    skips = len(SKIP_MARK.findall(code)) + len(COMPUTED_TEST.findall(code)) + len(ALIASED_TEST.findall(code))
    return len(TEST_DECL.findall(code)), skips, len(ASSERT_CALL.findall(code))


# ----------------------------------------------------------------------------------------------- budgets

_LEVEL = {"off": 0, "warn": 1, "error": 2}


def _assertions(data):
    try:
        return data["ci"]["assert"]["assertions"]
    except (KeyError, TypeError):
        return None


def lighthouse_tightened(before_text, after_text):
    """True when the Lighthouse config only adds URLs or assertions, or raises scores and levels. Anything else (a
    removed URL, a lower score, another setting) is False: it needs your owner-ok."""
    try:
        before = json.loads(before_text)
        after = json.loads(after_text)
    except (TypeError, ValueError):
        return False
    try:
        b_urls = before["ci"]["collect"]["url"]
        a_urls = after["ci"]["collect"]["url"]
    except (KeyError, TypeError):
        return False
    if not isinstance(b_urls, list) or not isinstance(a_urls, list) or not set(b_urls) <= set(a_urls):
        return False
    b_as = _assertions(before)
    a_as = _assertions(after)
    if not isinstance(b_as, dict) or not isinstance(a_as, dict) or not set(b_as) <= set(a_as):
        return False
    norm = json.loads(json.dumps(after))
    norm["ci"]["collect"]["url"] = b_urls
    n_as = _assertions(norm)
    for key in list(n_as):
        if key not in b_as:
            del n_as[key]
            continue
        b, a = b_as[key], a_as[key]
        if isinstance(b, list) and isinstance(a, list) and len(b) == len(a) and len(b) in (1, 2):
            if _LEVEL.get(a[0], -1) < _LEVEL.get(b[0], 99):
                return False
            if len(b) == 2:
                if not isinstance(a[1], dict) or not isinstance(b[1], dict):
                    return False
                bs, as_ = b[1].get("minScore"), a[1].get("minScore")
                if bs is not None and (not isinstance(as_, (int, float)) or as_ < bs):
                    return False
                rest_a = dict((k, v) for k, v in a[1].items() if k != "minScore")
                rest_b = dict((k, v) for k, v in b[1].items() if k != "minScore")
                if rest_a != rest_b or (bs is None) != (as_ is None):
                    return False
            n_as[key] = b
        elif a != b:
            return False
    return norm == before


_LIMIT = re.compile(r"""limit:\s*(['"])\s*([0-9]+(?:\.[0-9]+)?)\s*(B|kB|KB|MB|GB|ms|s)\s*\1""")
_UNIT = {"B": 1, "kB": 1024, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3, "ms": 1, "s": 1000}


def size_limit_tightened(before_text, after_text):
    """True when the size-limit config differs only in lower or equal limit values. Any other change (an entry, a path,
    code) is False: the file runs as code in CI, so it needs your owner-ok."""
    if before_text is None or after_text is None:
        return False
    b = list(_LIMIT.finditer(before_text))
    a = list(_LIMIT.finditer(after_text))
    if len(a) != len(b) or _LIMIT.sub("limit: L", before_text) != _LIMIT.sub("limit: L", after_text):
        return False
    for mb, ma in zip(b, a):
        if (mb.group(3) in ("ms", "s")) != (ma.group(3) in ("ms", "s")):
            return False
        if float(ma.group(2)) * _UNIT[ma.group(3)] > float(mb.group(2)) * _UNIT[mb.group(3)]:
            return False
    return True


# ----------------------------------------------------------------------------------------------- who wrote the PR

def logins():
    owner = os.environ.get(PACK.owner_variable, "").strip()
    bot = os.environ.get(PACK.bot_variable, "").strip()
    if not owner:
        raise common.CheckError("%s is not set" % PACK.owner_variable)
    if not bot:
        raise common.CheckError("%s is not set" % PACK.bot_variable)
    return owner, bot


def owner_pr(ref, owner, bot, live, notes):
    """True only when the pull request is wholly the owner's (see the module text). Without --live: False."""
    if common.branch_kind(ref) != "owner":
        return False
    if not live:
        notes.append("without --live the commits are not read; every pull request is checked")
        return False
    number = os.environ.get("PR_NUMBER", "").strip()
    if not number.isdigit():
        raise common.CheckError("PR_NUMBER is not set")
    from control import github
    try:
        pr = github.get_pr(int(number)) or {}
        commits = github.list_pr_commits(int(number)) or []
    except Exception as e:  # noqa: BLE001 - the check cannot decide without them
        raise common.CheckError("cannot read the pull request or its commits (%s)" % e.__class__.__name__)
    author = ((pr.get("user") or {}).get("login") or "").lower()
    if author != owner.lower():
        notes.append("the pull request was not opened by the owner login")
        return False
    if not commits or len(commits) >= MAX_API_COMMITS:
        notes.append("the commit list is empty or longer than the API shows")
        return False
    for c in commits:
        a = ((c.get("author") or {}).get("login") or "").lower()
        m = ((c.get("committer") or {}).get("login") or "").lower()
        if bot.lower() in (a, m):
            notes.append("a commit by the machine account")
            return False
        if a != owner.lower() or m not in (owner.lower(), WEB_FLOW):
            notes.append("a commit that is not the owner's")
            return False
    return True


# ----------------------------------------------------------------------------------------------- the check

def check_pr(live):
    base, head = common.pr_context()
    ref = common.head_ref()
    owner, bot = logins()
    policy = PACK.path_policy()
    if policy is None:
        raise common.CheckError("the pack has no path classes file")
    settings = load_settings()
    freeze = load_freeze()
    today = common.now_date(head)
    notes = []
    if owner_pr(ref, owner, bot, live, notes):
        return common.not_applicable(CHECK, "owner PR")

    report = common.Report(CHECK)
    for n in notes:
        report.note(n)
    changes = common.changed_files(base, head)
    if not changes:
        return report.finish("no changed files")
    mb_proc = common.git(["merge-base", base, head], check=False)
    mb = mb_proc.stdout.decode("utf-8").strip() if mb_proc.returncode == 0 else base
    labels = common.labels()
    ok_notes = []
    has_owner_ok = owner_ok.covers(head, labels, live=live, notes=ok_notes)
    for n in ok_notes:
        report.note(n)
    kind = common.branch_kind(ref)
    modes = common.new_modes(base, head)
    active = [e for e in freeze if today < e["until"]]
    counts = {}

    bad_names = common.fail_bad_names(changes, report)

    for ch in changes:
        for p in ch.paths():
            cls = policy.classify(p)       # owner for a bad name
            counts[cls] = counts.get(cls, 0) + 1
            if p in bad_names:
                continue                   # already failed as bad-path-name; no other rule decides on it
            why = _route_why(policy, p)
            if cls == "owner":
                report.fail("owner-path", p, RULES["owner-path"] + why)
            elif cls == "gated":
                if p in (settings["lighthouse"], settings["size_limit"]) and ch.status == "M" and \
                        _budget_tightened(p, settings, mb, head):
                    report.note("%s: the budget only tightens or adds; no owner-ok needed" % p)
                elif not has_owner_ok:
                    report.fail("gated-path", p, RULES["gated-path"] + why + (" (the label is on, but not for this head)"
                                                                             if owner_ok.LABEL in labels else ""))
                else:
                    report.note("%s: gated, with your owner-ok on this head%s" % (p, why))
            elif cls == "dept":
                if kind == "owner" or not policy.branch_ok(p, ref):
                    report.fail("dept-branch", p, "%s (branch %s)" % (RULES["dept-branch"], ref or "unknown"))
            for e in active:
                if _match(e["paths"], p):
                    report.fail("frozen", p, "frozen until %s" % e["until"].isoformat())
        if ch.status != "D" and ch.path in modes and modes[ch.path] not in REGULAR_MODES:
            report.fail("file-type", ch.path, RULES["file-type"] + " (mode %s)" % modes[ch.path])
        _check_i18n(ch, settings, active, mb, head, report)
        _check_tests(ch, settings, mb, head, report)

    summary = ", ".join("%s %d" % (c, counts[c]) for c in pack.CLASSES if counts.get(c))
    return report.finish("%d changed file(s): %s" % (len(changes), summary or "none"))


def _route_why(policy, path):
    """Why the route rule (eng/policy/paths.json routes, review 2 finding R2-M3) made a path owner or gated, or ''."""
    cls, route = policy.route_match(path)
    if cls == "owner":
        return " (it can make the address of the owner page /%s)" % route
    if cls == "gated":
        return (" (a parameter of it can stand for the owner page /%s: read what its getStaticPaths returns)" % route)
    return ""


def _budget_tightened(path, settings, mb, head):
    before = common.show(mb, path)
    after = common.show(head, path)
    if path == settings["lighthouse"]:
        return lighthouse_tightened(before, after)
    return size_limit_tightened(before, after)


def _is_i18n(path, settings):
    return _match(settings["i18n_files"], path) and not _match(settings["i18n_exclude"], path)


def _check_i18n(ch, settings, active, mb, head, report):
    # A file that is absent on one side has no keys there: a deleted or renamed file removes every key, a new file adds
    # every key.
    for p in ch.paths():
        if not _is_i18n(p, settings):
            continue
        before = read_i18n(common.show(mb, p))
        after = read_i18n(common.show(head, p))
        if after is None:
            report.fail("i18n-unreadable", p, RULES["i18n-unreadable"])
            continue
        if before is None:
            report.fail("i18n-unreadable", p, "the base version cannot be read; the check cannot compare keys")
            continue
        for key in changed_keys(before, after):
            if key.startswith(settings["owner_prefixes"]):
                report.fail("owner-key", p, key)
            for e in active:
                if key_frozen(e, key):
                    report.fail("frozen", p, "%s is frozen until %s" % (key, e["until"].isoformat()))


def _is_test(path, settings):
    return _match(settings["test_files"], path, ignore_case=True)


def _collected(path, settings):
    """The runners that collect this path (tests.runners), by name."""
    return sorted(name for name, pats in settings["runners"].items() if _match(pats, path))


def _check_tests(ch, settings, mb, head, report):
    if ch.status == "D" and _is_test(ch.path, settings):
        report.fail("test-removed", ch.path, "the test file is deleted")
        return
    if ch.status == "R" and _is_test(ch.old_path, settings) and not _is_test(ch.path, settings):
        report.fail("test-removed", ch.old_path, "the test file is renamed to a name that is not a test file")
        return
    if ch.status == "R" and _collected(ch.old_path, settings) and not _collected(ch.path, settings):
        report.fail("test-removed", ch.old_path, "the test file moved to %s, where no test runner collects it (%s "
                                                 "collected it)" % (ch.path, ", ".join(_collected(ch.old_path, settings))))
        return
    if ch.status == "D" or not _is_test(ch.path, settings):
        return
    before_path = ch.old_path if ch.status in ("R", "C") else ch.path
    b_cases, b_skips, b_asserts = count_tests(common.show(mb, before_path))
    a_cases, a_skips, a_asserts = count_tests(common.show(head, ch.path))
    if a_cases < b_cases:
        report.fail("test-removed", ch.path, "%d test case(s) before, %d now" % (b_cases, a_cases))
    if a_skips > b_skips:
        report.fail("test-skipped", ch.path, "%d marker(s) before, %d now" % (b_skips, a_skips))
    if a_asserts < b_asserts:
        report.fail("test-weakened", ch.path, "%d expect or assert call(s) before, %d now" % (b_asserts, a_asserts))


def check_tree():
    """The policy files are valid; the classes of HEAD_SHA's tree are counted. For a push to main."""
    head = os.environ.get("HEAD_SHA", "").strip()
    if not head:
        raise common.CheckError("HEAD_SHA is not set")
    proc = common.git(["rev-parse", "--verify", "--quiet", head + "^{commit}"], check=False)
    if proc.returncode != 0:
        raise common.CheckError("HEAD_SHA does not name a commit in this repository")
    policy = PACK.path_policy()
    if policy is None:
        raise common.CheckError("the pack has no path classes file")
    load_settings()
    load_freeze()
    out = common.git(["ls-tree", "-r", "-z", "--name-only", head]).stdout.decode("utf-8", "surrogateescape")
    counts = {}
    report = common.Report(CHECK)
    for p in out.split("\0"):
        if p:
            c = policy.classify(p)
            counts[c] = counts.get(c, 0) + 1
            reason = pack.bad_path_name(p)
            if reason:
                report.fail(pack.BAD_PATH_RULE, p, "main holds a file whose name %s; rename or remove it" % reason)
    return report.finish("policy files valid; tree: %s" % ", ".join("%s %d" % (c, counts.get(c, 0)) for c in pack.CLASSES))


def main_cli(argv):
    if argv == ["--tree"]:
        return check_tree()
    if argv in ([], ["--live"]):
        return check_pr(live=argv == ["--live"])
    print("usage: eng-paths.py [--live] | --tree")
    return 2


if __name__ == "__main__":
    common.main(CHECK, lambda: main_cli(sys.argv[1:]))
