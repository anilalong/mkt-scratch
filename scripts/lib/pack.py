"""Pack settings: the values one department gives the shared core. See docs/CONTRACTS.md section 26.

A pack is one department (marketing, engineering) on top of the core: the hooks, lib/, the card,
lock and pull request scripts, and the checks. Its settings file pack.json sits in the folder
above the core folder:

    marketing  <repo>/pack.json       core <repo>/scripts    root ""
    eng        <repo>/eng/pack.json   core <repo>/eng/core   root "eng/"

(scripts/template_sync.sh --pack eng writes the second layout into another repository.) When the
folder above the core holds no pack.json, the core uses DEFAULTS, the marketing values that were
constants before packs existed. So a product that has not synced pack.json yet keeps its
behaviour, and a copy of lib/ in a test keeps the marketing values.

Every department folder of a pack (cards/, briefs/, design/spec.json, ledger/audit/, ...) sits
under its root: pack.path("cards") is "cards" for marketing and "eng/cards" for eng. Agent files
stay in .claude/agents/ in every pack, because Claude Code reads them there.

A pack with "paths": "builtin" uses the marketing path classes coded in lib/paths.py. Another pack
names a path classes file (policy/paths.json under its root) with the classes owner, gated, dept
and code (PathPolicy).

Standard library only. Nothing here runs a program or reaches the network. A malformed pack file
raises PackError, and every caller fails closed on it (the hooks deny the call).

    python3 <core>/lib/pack.py get KEY      print one value of the active pack (lists: one line)
    python3 <core>/lib/pack.py check [FILE] validate a pack file and its path classes file
    python3 <core>/lib/pack.py show         print the active pack as JSON
    python3 <core>/lib/pack.py ruleset-patterns [FILE]
                                            print the owner patterns of the pack's path classes file, one per
                                            line, written for GitHub's push ruleset "Restrict file paths"
"""

import json
import os
import re
import sys
import unicodedata

__all__ = [
    "SCHEMA", "PACK_FILE", "PACK_FILES", "DEFAULTS", "CLASSES", "PNPM_DENIED", "PackError", "Pack",
    "PathPolicy", "parse", "load_file", "locate", "load", "core_dir", "active", "repo_root", "glob_match",
    "ruleset_pattern", "bad_path_name", "safe_text", "BAD_PATH_RULE", "BAD_PATH_TEXT",
    "defaults", "main",
]

SCHEMA = 1
PACK_FILE = "pack.json"
# Where an installed pack file may sit, relative to the repository root. .claude/hooks/hooks.py
# keeps the same list (tests/packs checks that they agree). A new pack adds its folder here.
PACK_FILES = ("pack.json", "eng/pack.json")
# The path classes of a path classes file, from the most restrictive to the least. A path that
# matches no pattern is owner (fail closed).
CLASSES = ("owner", "gated", "dept", "code")
# What a doer session may Write or Edit under a path classes file.
WRITABLE_CLASSES = ("gated", "dept", "code")

# pnpm words that no pack may permit: they change dependencies, run a package the repository does
# not hold, or deploy. bash_policy refuses them again at run time.
PNPM_DENIED = (
    "add", "remove", "rm", "uninstall", "un", "update", "up", "upgrade", "dlx", "exec", "x", "create",
    "link", "ln", "unlink", "patch", "patch-commit", "patch-remove", "publish", "pack", "deploy", "env",
    "setup", "self-update", "config", "set", "import", "store", "rebuild", "prune", "dedupe", "fetch",
    "approve-builds", "wrangler", "npx", "node",
)

# The marketing pack: today's values, kept as the defaults (docs/CONTRACTS.md sections 4 to 11).
# pack.json at the root of the template holds the same values (tests/packs keeps them equal).
DEFAULTS = {
    "schema": SCHEMA,
    "id": "marketing",
    "name": "Marketing department",
    "root": "",
    "core": "scripts",
    "branch_prefix": "claude/",
    "routines": [
        {"name": "sense", "prompt": "Run /make sense", "schedule": "17 6 * * 1", "main_role": "head_analytics",
         "lock": True, "environment": "doer"},
        # The saved prompt names the fire payload (decision Y24): the owner app's Run now may send
        # brief_id=<id>, and the make skill's one-brief mode works only that brief.
        {"name": "make", "prompt": "Run /make. If the routine-fire-payload block holds brief_id=<id>, work only that "
                                   "brief.", "schedule": "17 6 * * 1-5", "main_role": "chief_of_staff",
         "lock": True, "environment": "doer"},
        # The weekly plan, one hour after Sense and one hour before the review (docs/CONTRACTS.md
        # section 29.5). The prompt starts the plan skill in the form that asks the owner nothing.
        {"name": "plan", "prompt": "Run /plan routine", "schedule": "17 7 * * 1", "main_role": "cmo",
         "lock": True, "environment": "doer"},
        # The weekly business review, two hours after Sense (docs/CONTRACTS.md section 27.2).
        {"name": "review", "prompt": "Run /make review", "schedule": "17 8 * * 1", "main_role": "chief_of_staff",
         "lock": True, "environment": "doer"},
        {"name": "retro", "prompt": "Run /make retro", "schedule": "17 6 * * 5", "main_role": "cmo",
         "lock": True, "environment": "doer"},
        # The talk routines: one for each head, with no schedule and no lock, in the environment that
        # sets the mode `talk` (docs/CONTRACTS.md section 27.4).
        {"name": "talk-office", "prompt": "Run /talk office", "schedule": "", "main_role": "chief_of_staff",
         "lock": False, "environment": "talk"},
        {"name": "talk-marketing", "prompt": "Run /talk marketing", "schedule": "", "main_role": "cmo",
         "lock": False, "environment": "talk"},
        {"name": "smoke", "prompt": "Run /make smoke", "schedule": "", "main_role": "chief_of_staff",
         "lock": True, "environment": "doer"},
    ],
    "kill_roles": ["chief_of_staff", "head_analytics", "cmo"],
    "logins": {"owner": "MKT_OWNER_LOGIN", "bot": "MKT_BOT_LOGIN"},
    "labels": {
        "all": ["plan", "memory", "gate", "promotion", "overturned", "stale", "friday-batch", "page",
                "integrity", "T2", "T3", "duplicate", "report", "directive"],
        "doer": ["T2", "T3", "friday-batch", "memory", "plan", "duplicate", "report", "directive"],
    },
    "card_ids": {"brief_prefix": "B", "reruns": True},
    "card_keys": {},
    "paths": "builtin",
    "budget": {"calls": 400, "minutes": 45},
    "scripts": ["analytics.sh", "card.sh", "day0.sh", "fetch_control_memory.sh", "fetch_untrusted.sh", "lock.sh",
                "open_pr.sh", "read_snapshot.sh", "route.sh", "wake.sh"],
    "pnpm": None,
    "mode_variable": "MKT_MODE",
    "control_files": [".mkt/control/control-check.json", ".mkt/control/premortem.json",
                      ".mkt/control/sweep.json", ".mkt/control/scorecard.json", ".mkt/control/report.json"],
    "install": None,
}

_KEYS = tuple(DEFAULTS)
_ID = re.compile(r"^[a-z][a-z0-9-]{0,19}\Z")
_ROOT = re.compile(r"^(?:[a-z][a-z0-9-]{0,19}/)?\Z")
_CORE = re.compile(r"^(?:[a-z][a-z0-9-]{0,19}/)?[a-z][a-z0-9_-]{0,19}\Z")
_PREFIX = re.compile(r"^[a-z][a-z0-9-]{0,19}/\Z")
_ROUTINE = re.compile(r"^(?=.{1,20}\Z)[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")
# A talk routine (docs/CONTRACTS.md section 27.4): `talk` or `talk-<name>`, and the environment and the
# mode that every one of them has.
_TALK_ROUTINE = re.compile(r"^talk(?:-[a-z0-9]+)*\Z")
TALK_ENVIRONMENT = "talk"
_ROLE = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z")
_VAR = re.compile(r"^[A-Z][A-Z0-9_]{0,63}\Z")
_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,49}\Z")
_SCRIPT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*\.sh\Z")
_BRIEF_PREFIX = re.compile(r"^[A-Z]\Z")
_CARD_KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}\Z")
_CARD_VALUE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}\Z")
_CRON = re.compile(r"^[0-9*,/-]+( [0-9*,/-]+){4}\Z")
_PNPM_WORD = re.compile(r"^(?:--)?[A-Za-z0-9][A-Za-z0-9:=._-]{0,63}\Z")
_ENVIRONMENT = re.compile(r"^[a-z][a-z0-9-]{0,19}\Z")
_REL_FILE = re.compile(r"^[A-Za-z0-9_.][A-Za-z0-9_./-]{0,199}\Z")
_PROMPT_MAX = 400


class PackError(ValueError):
    """The pack file or its path classes file is missing a value or holds a bad one."""


def _fail(where, what):
    raise PackError("%s: %s" % (where, what))


def _str(data, key, rx, where, empty=False):
    v = data.get(key)
    if not isinstance(v, str) or (not v and not empty) or (v and not rx.match(v)):
        _fail(where, "%s is missing or not valid" % key)
    return v


def _strings(value, rx, where, key, empty=False):
    if not isinstance(value, list) or (not value and not empty):
        _fail(where, "%s must be a list%s" % (key, "" if empty else " with at least one item"))
    out = []
    for item in value:
        if not isinstance(item, str) or not rx.match(item):
            _fail(where, "%s holds an item that is not valid" % key)
        if item in out:
            _fail(where, "%s names %s twice" % (key, item))
        out.append(item)
    return tuple(out)


def _rel_file(value, where, key):
    if not isinstance(value, str) or not _REL_FILE.match(value) or value.startswith("/") \
            or any(seg in ("", ".", "..") for seg in value.split("/")):
        _fail(where, "%s must be a relative path without . or .. segments" % key)
    return value


# --------------------------------------------------------------------------- odd file names

# The rule id that the path checks (eng-paths, protected-paths) print for a name that bad_path_name refuses.
BAD_PATH_RULE = "bad-path-name"
BAD_PATH_TEXT = ("an agent pull request may not add a file name with a line break, a control, invisible, blank or "
                 "private-use character, a backslash, a look-alike of a slash, an invalid byte, a very long name, or a "
                 "part that is empty, ., .., .git or git~1 or ends in a dot or a space")
# Characters that look like a slash or a backslash: fraction slash, division slash, set minus, the box drawing
# diagonals, the mathematical diagonals, the solidus operators, and the small and fullwidth solidus. (The NFKC test in
# bad_path_name folds the fullwidth ones as well; the others have no compatibility mapping, so they are listed.)
_SLASH_LOOKALIKES = frozenset(
    "\u2044\u2215\u2216\u2571\u2572\u27cb\u27cd\u29f5\u29f8\u29f9\u2afb\u2afd\ufe68\uff0f\uff3c")
# Code points that a renderer may draw as nothing: the whole Default_Ignorable_Code_Point list of Unicode 16.0.0
# (DerivedCoreProperties.txt; the same 4,174 code points as \p{Default_Ignorable_Code_Point} in Node 24, which has
# Unicode 16.0). It holds letters and marks that are not in category Cf (the Hangul fillers U+115F, U+1160, U+3164 and
# U+FFA0, the combining grapheme joiner, the Khmer inherent vowels, the Mongolian and other variation selectors), the Cf
# ones (soft hyphen, zero-width, the bidi controls, the tag characters), and 3,769 code points that are not assigned
# yet (U+2065, U+FFF0 to U+FFF8, U+E0000, U+E0002 to U+E001F, U+E0080 to U+E00FF, U+E01F0 to U+E0FFF): unicodedata
# calls those Cn, so no category test sees them, and a browser draws them as nothing (review 2, finding R2-L5: before,
# 3,738 of them passed). The ranges are written out so the rule does not depend on the Unicode version of Python.
# Owner Desk has the same list (src/core/chars.ts).
_HIDDEN_RANGES = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F),
    (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
)
# The longest part and the longest path that are plain, counted in UTF-16 units, as JavaScript counts a string (an emoji
# outside the basic plane is two). NTFS counts a name in UTF-16 units too. Owner Desk: MAX_SEGMENT_CHARS, MAX_PATH_CHARS.
MAX_PART_UNITS = 255
MAX_PATH_UNITS = 500
# The NTFS short name of .git (git~1, git~2, ...): Windows reads it as the .git folder. ASCII digits only.
_GIT_SHORT_NAME = re.compile(r"git~[0-9]+\Z")


def _hidden(cp):
    """True for a Default_Ignorable_Code_Point (_HIDDEN_RANGES): a code point that may draw nothing, assigned or not."""
    return any(lo <= cp <= hi for lo, hi in _HIDDEN_RANGES)


def _utf16_len(text):
    """The length of text in UTF-16 units, as JavaScript's .length counts it (a lone surrogate is one unit)."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def bad_path_name(path):
    """None when a path is a plain name, else the reason as a phrase that follows "the name" (holds a backslash).

    A name is odd when it holds a control character (a line feed, a carriage return, a tab, an escape), U+2028 or
    U+2029, an invisible or direction-changing character (zero-width, byte order mark, soft hyphen, the bidi
    controls, the Hangul fillers, the variation selectors, the tag characters: category Cf or any
    Default_Ignorable_Code_Point, assigned or not, _HIDDEN_RANGES), a blank other than a plain space (a
    no-break space, an ideographic space, the narrow no-break space of a macOS screenshot name: category Zs), a
    private-use character (category Co), a byte that is not UTF-8 (it arrives as a lone surrogate, or as U+FFFD from
    GitHub's API and Node), a backslash, or a look-alike of a slash or a backslash; or when a part between slashes is
    empty, . or .., ends in a dot or a space (Windows drops them), is .git or git~1 (the NTFS short name of .git), or
    folds under NFKC to a slash, a backslash or a dot; or when a part is over 255 characters or the whole path is over
    500 (UTF-16 units). Such a name is read differently by git (which quotes it), a shell, a regular expression (. does
    not match a line feed), GitHub's fnmatch, Windows and macOS, or it hides what it is, so no check may decide on it:
    the path checks fail it, and the classes make it owner (fail closed).

    A plain space inside a name stays plain, so do dots, dashes, accents, letters of any script (Arabic, Japanese,
    Hebrew) and an emoji of one character (one that needs U+FE0F or a joiner is odd). Owner Desk's oddNameReason
    (src/core/paths.ts) is the same rule; the names and verdicts in tests/fixtures/path_names.json are the test of both.

    The path is the repository path as git prints it with -z, decoded as UTF-8 with surrogateescape."""
    if not isinstance(path, str) or not path:
        return "is empty"
    if _utf16_len(path) > MAX_PATH_UNITS:
        return "is too long (over %d characters)" % MAX_PATH_UNITS
    for ch in path:
        if ch == "\\":
            return "holds a backslash"
        if ch in _SLASH_LOOKALIKES:
            return "holds a character that looks like a slash"
        if ch == "\ufffd":
            return "holds U+FFFD, the mark of a byte that is not valid UTF-8"
        cat = unicodedata.category(ch)
        if cat == "Cc":
            return "holds a control character (a line break, a tab or an escape, for example)"
        if cat in ("Zl", "Zp"):
            return "holds a line or paragraph separator"
        if cat == "Cf" or _hidden(ord(ch)):
            return "holds an invisible or direction-changing character"
        if cat == "Cs":
            return "holds a byte that is not valid UTF-8"
        if cat == "Zs" and ch != " ":
            return "holds a blank that is not a plain space (a no-break space or an ideographic space, for example)"
        if cat == "Co":
            return "holds a private-use character"
    for part in path.split("/"):
        if part in ("", ".", ".."):
            return "has an empty, . or .. part"
        if _utf16_len(part) > MAX_PART_UNITS:
            return "has a part that is too long (over %d characters)" % MAX_PART_UNITS
        if part[-1] in ". ":
            return "has a part that ends in a dot or a space"
        low = part.lower()
        if low == ".git":
            return "has a .git part"
        if _GIT_SHORT_NAME.match(low):
            return "has a git~1 part (Windows reads it as .git)"
        folded = unicodedata.normalize("NFKC", part)
        if folded != part and ("/" in folded or "\\" in folded or folded in (".", "..")):
            return "holds a character that folds to a slash, a backslash or a dot"
    return None


def safe_text(text):
    """text with every control, line-break, invisible, blank and invalid character written as an escape (\\n, \\u2028,
    \\xff).

    A file name is the one thing in a check's output that the pull request's author chooses. Printed raw, a line
    feed would start a new log line (a `::error::` line is a workflow command in GitHub Actions) or a new row of the
    step summary table, a byte that is not UTF-8 would stop the print, and a no-break space would look like a plain
    one. So every name goes through here before it is printed."""
    out = []
    for ch in str(text):
        cat = unicodedata.category(ch)
        if cat == "Cs" and 0xDC80 <= ord(ch) <= 0xDCFF:
            out.append("\\x%02x" % (ord(ch) - 0xDC00))           # a byte that was not UTF-8 (surrogateescape)
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif cat in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") or (cat == "Zs" and ch != " ") or _hidden(ord(ch)):
            n = ord(ch)
            out.append("\\x%02x" % n if n < 0x100 else "\\u%04x" % n if n < 0x10000 else "\\U%08x" % n)
        else:
            out.append(ch)
    return "".join(out)


# --------------------------------------------------------------------------- path classes

def _glob_regex(pattern, ignore_case):
    """A compiled regex for a path pattern: * is any run inside one segment, a whole ** segment is
    any number of segments (at the end: everything below, a line break included: the pattern is compiled with
    DOTALL, so .github/** matches .github/workflows/x<LF>.yml). Every other character is literal, so
    apps/web/src/pages/[lang]/privacy.astro matches itself."""
    parts = pattern.split("/")
    rx = ""
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if part == "**":
            rx += ".*" if last else "(?:[^/]+/)*"
            continue
        rx += re.escape(part).replace(r"\*", "[^/]*")
        if not last:
            rx += "/"
    return re.compile("^" + rx + r"\Z", re.S | (re.I if ignore_case else 0))


def ruleset_pattern(pattern):
    """A path classes pattern written for GitHub's push ruleset "Restrict file paths", which reads fnmatch syntax: [
    starts a character class and ? is any one character there, while this file's syntax reads both as literal
    characters. So [ becomes [[], ? becomes [?] and { becomes [{]: apps/web/src/pages/[lang]/privacy.astro becomes
    apps/web/src/pages/[[]lang]/privacy.astro. * and ** keep their meaning."""
    out = []
    for c in pattern:
        out.append("[%s]" % c if c in "[?{" else c)
    return "".join(out)


def glob_match(pattern, path, ignore_case=True):
    """True when a path pattern (the syntax of a path classes file) matches a path."""
    return bool(_glob_regex(pattern, ignore_case).match(path))


def _patterns(value, where, key):
    if not isinstance(value, list):
        _fail(where, "%s must be a list of path patterns" % key)
    out = []
    for p in value:
        if not isinstance(p, str) or not p or len(p) > 300 or p.startswith("/") or "\\" in p \
                or any(ord(c) < 32 or ord(c) == 127 for c in p):
            _fail(where, "%s holds a pattern that is empty, absolute or has a backslash or control character" % key)
        segs = p.split("/")
        if any(s in ("", ".", "..") for s in segs) or any("**" in s and s != "**" for s in segs):
            _fail(where, "%s holds a pattern with an empty, . or .. segment, or ** inside a segment" % key)
        if p in out:
            _fail(where, "%s names a pattern twice" % key)
        out.append(p)
    return tuple(out)


# --------------------------------------------------------------------------- owner page addresses (routes)
#
# Review 2, finding R2-M3. In Astro a file under the pages folder becomes a page or an endpoint at an address, and more
# than one file can make the same address: pages/en/privacy.astro, pages/[x]/privacy.astro,
# pages/[lang]/privacy/index.astro, pages/[lang]/privacy.md and the endpoint pages/[lang]/privacy.ts all make
# /en/privacy. A real build of Astro 7.3.5 gives the address to the file that Astro ranks first; for the same shape the
# endpoint wins, then the folder or the name sorts first. So a new code file could take an owner page's address. The
# rule below does not depend on that order. It reads the file's address the way Astro builds it, and compares it with
# the owner page addresses of the path classes file (key "routes"):
#
#   the file can make the same address, keeping every fixed name of the owner address    -> owner
#   the file can make the same address only through a parameter of its own that stands
#   for a fixed name of the owner address ([lang]/[tool].astro, a catch-all [...slug])   -> gated
#   anything else                                                                        -> its patterns decide
#
# A gated route file still needs your owner-ok on the head; Astro ranks a fixed name above a parameter, so such a file
# loses to the owner page unless the order changes. The same rule reads the public folder, whose files are served at
# their own path. Only ASCII is compared, and only with simple steps, so Owner Desk can repeat the rule exactly:
#
#   1. The path must be under the pages folder or the public folder (ASCII letter case ignored).
#   2. Pages folder: the last part loses its last extension (.astro, .md, .ts or any other; a name with no dot, or
#      only a leading dot, keeps it), and a last part "index" is dropped.
#      Both folders: then a last part "index.html" is dropped, or a last ".html" is cut (Cloudflare serves
#      en/privacy.html at /en/privacy). These names compare without ASCII letter case.
#   3. Each part becomes a kind: "rest" when it holds "[..." (zero or more parts); "param" when it holds "[" or "%"
#      (Astro decodes a percent escape in a file name), or a character that is not ASCII after the fold below;
#      else "name", the folded text. The fold is the letter case rule of Python's re.I for an ASCII pattern: A to Z
#      become a to z, U+0130 and U+0131 become i, U+017F becomes s, U+212A becomes k.
#   4. An owner address is parts of the kinds "name" (lowercase ASCII) and "param" ([lang]); no "rest".
#   5. _route_overlap: 2 when the file's parts can line up with the owner's with a name only on a name or a param of
#      the owner, a param on a param, and a rest on any run of parts that holds no owner name; 1 when they can line up
#      only if a param or a rest of the file covers an owner name; else 0.

_ROUTE_LETTERS = {"\u0130": "i", "\u0131": "i", "\u017f": "s", "\u212a": "k"}
_ROUTE_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*\Z")
_ROUTE_PARAM = re.compile(r"^\[[a-z][a-z0-9_]*\]\Z")
_REST, _PARAM, _NAME = "rest", "param", "name"


def _route_fold(text):
    """text with the letter case rule of Python's re.I for an ASCII pattern applied (see the notes above)."""
    return "".join(_ROUTE_LETTERS.get(ch, chr(ord(ch) + 32) if "A" <= ch <= "Z" else ch) for ch in text)


def _route_part(text):
    """(kind, folded text) of one part of a file's address."""
    if "[..." in text:
        return (_REST, "")
    folded = _route_fold(text)
    if "[" in text or "%" in text or any(ord(ch) > 127 for ch in folded):
        return (_PARAM, "")
    return (_NAME, folded)


def _route_parts(rel, pages):
    """The address parts of a file below a pages folder (pages=True) or a public folder, as (kind, text) pairs."""
    parts = rel.split("/")
    last = parts[-1]
    if pages:
        dot = last.rfind(".")
        if dot > 0:
            last = last[:dot]
        if _route_fold(last) == "index":
            last = ""
    low = _route_fold(last)
    if low == "index.html":
        last = ""
    elif low.endswith(".html") and len(last) > 5:
        last = last[:-5]
    parts = parts[:-1] + ([last] if last else [])
    return tuple(_route_part(p) for p in parts)


def _route_overlap(agent, owner):
    """2, 1 or 0 for two address part lists (see the notes above). The owner list holds no rest."""
    memo = {}

    def best(i, j):
        key = (i, j)
        if key not in memo:
            memo[key] = _route_step(agent, owner, i, j, best)
        return memo[key]

    return best(0, 0)


def _route_step(agent, owner, i, j, best):
    if i == len(agent):
        return 2 if j == len(owner) else 0
    kind, text = agent[i]
    if kind == _REST:
        res = best(i + 1, j)                                  # the rest stands for no more parts
        if j < len(owner):                                    # or for one more part of the owner's
            res = max(res, min(1 if owner[j][0] == _NAME else 2, best(i, j + 1)))
        return res
    if j == len(owner):
        return 0
    okind, otext = owner[j]
    if okind == _PARAM:
        return best(i + 1, j + 1)                             # the owner's parameter takes any one part
    if kind == _NAME:
        return best(i + 1, j + 1) if text == otext else 0
    return min(1, best(i + 1, j + 1))                         # a parameter of the file stands for an owner name


def _routes(value, where):
    """The "routes" object of a path classes file: (pages folder, public folder, owner addresses as part lists)."""
    if not isinstance(value, dict) or set(value) != {"pages", "public", "owner"}:
        _fail(where, "routes must have exactly pages, public and owner")
    dirs = []
    for key in ("pages", "public"):
        d = value[key]
        if not isinstance(d, str) or not _REL_FILE.match(d) or d.endswith("/") or "*" in d or \
                any(seg in ("", ".", "..") for seg in d.split("/")):
            _fail(where, "routes.%s must be a folder of the repository, such as apps/web/src/pages" % key)
        dirs.append(d)
    owner = value["owner"]
    if not isinstance(owner, list) or not owner:
        _fail(where, "routes.owner must list the owner page addresses")
    out = []
    for r in owner:
        segs = r.split("/") if isinstance(r, str) else []
        if not segs or r in out or not all(_ROUTE_NAME.match(s) or _ROUTE_PARAM.match(s) for s in segs) or \
                segs[-1] == "index" or segs[-1].endswith(".html"):
            _fail(where, "routes.owner holds an address that is not lowercase names and [param] parts, or is named "
                         "twice (index and .html are not names)")
        out.append(r)
    parts = tuple((r, tuple((_PARAM, "") if _ROUTE_PARAM.match(s) else (_NAME, s) for s in r.split("/"))) for r in out)
    return dirs[0], dirs[1], parts


class PathPolicy(object):
    """The path classes of a pack (a path classes file, docs/CONTRACTS.md section 26.4).

    classify(path) is the most restrictive class whose patterns match: owner, gated, dept, code;
    owner when none matches, and owner for a name that bad_path_name refuses. owner, gated and script_only
    patterns match without case (they only restrict); dept and code patterns match with case (they permit).
    A file under the routes' pages or public folder that can make an owner page's address is owner or gated
    (route_match), whatever its patterns say (review 2, finding R2-M3).
    branch_only rows name the agent branches (a prefix such as eng/plan/) on which some dept paths may change.
    """

    def __init__(self, data, where="paths"):
        if not isinstance(data, dict):
            _fail(where, "the file is not a JSON object")
        unknown = sorted(set(data) - {"schema", "classes", "script_only", "branch_only", "routes", "notes"})
        if unknown:
            _fail(where, "unknown keys: %s" % ", ".join(unknown))
        if data.get("schema") != SCHEMA:
            _fail(where, "schema must be %d" % SCHEMA)
        classes = data.get("classes")
        if not isinstance(classes, dict) or not classes:
            _fail(where, "classes must be an object")
        bad = sorted(set(classes) - set(CLASSES))
        if bad:
            _fail(where, "unknown classes: %s (known: %s)" % (", ".join(bad), ", ".join(CLASSES)))
        self.patterns = {}
        self._rx = {}
        for cls in CLASSES:
            pats = _patterns(classes.get(cls, []), where, "classes." + cls)
            self.patterns[cls] = pats
            self._rx[cls] = [_glob_regex(p, cls in ("owner", "gated")) for p in pats]
        self.script_only = _patterns(data.get("script_only", []), where, "script_only")
        self._script_rx = [_glob_regex(p, True) for p in self.script_only]
        rows = data.get("branch_only", [])
        if not isinstance(rows, list):
            _fail(where, "branch_only must be a list")
        self.branch_only = []
        for n, row in enumerate(rows, 1):
            if not isinstance(row, dict) or set(row) != {"paths", "branches"}:
                _fail(where, "branch_only row %d must have exactly paths and branches" % n)
            pats = _patterns(row["paths"], where, "branch_only[%d].paths" % n)
            if not pats:
                _fail(where, "branch_only row %d has no paths" % n)
            branches = _strings(row["branches"], re.compile(r"^[a-z][a-z0-9-]{0,19}/(?:[a-z][a-z0-9-]{0,19}/)*\Z"),
                                where, "branch_only[%d].branches" % n)
            self.branch_only.append((pats, [_glob_regex(p, True) for p in pats], branches))
        self.routes = _routes(data["routes"], where) if "routes" in data else None

    def classify(self, path):
        if bad_path_name(path):
            return "owner"
        route_cls = self.route_match(path)[0]
        for cls in CLASSES:
            if cls == route_cls or any(rx.match(path) for rx in self._rx[cls]):
                return cls
        return "owner"

    def route_match(self, path):
        """("owner" or "gated", the owner address) when a file below the pages or the public folder of "routes" can
        make the address of an owner page (the notes above _ROUTE_LETTERS), else (None, None). The strongest
        overlap counts; between equals, the first owner address of the list."""
        if self.routes is None:
            return None, None
        pages, public, owners = self.routes
        p = str(path)
        low = _route_fold(p)
        for root, is_pages in ((pages, True), (public, False)):
            pre = _route_fold(root) + "/"
            if low.startswith(pre) and len(p) > len(pre):
                parts = _route_parts(p[len(pre):], is_pages)
                best, which = 0, None
                for route, oparts in owners:
                    n = _route_overlap(parts, oparts)
                    if n > best:
                        best, which = n, route
                if best:
                    return ("owner" if best == 2 else "gated"), which
                return None, None
        return None, None

    def is_script_only(self, path):
        return any(rx.match(str(path)) for rx in self._script_rx)

    def is_doer_writable(self, rel):
        if self.is_script_only(rel):
            return False
        return self.classify(rel) in WRITABLE_CLASSES

    def branch_ok(self, path, branch):
        """False when a branch_only row names the path and the branch is under none of its
        prefixes. A path no row names is not limited by branch here."""
        for _pats, rxs, branches in self.branch_only:
            if any(rx.match(path) for rx in rxs):
                return any(str(branch or "").startswith(b) for b in branches)
        return True


# --------------------------------------------------------------------------- the pack

def _routines(value, where):
    if not isinstance(value, list) or not value:
        _fail(where, "routines must be a list with at least one routine")
    out = []
    names = []
    keys = {"name", "prompt", "schedule", "main_role", "lock", "environment"}
    for n, r in enumerate(value, 1):
        if not isinstance(r, dict):
            _fail(where, "routine %d is not an object" % n)
        unknown = sorted(set(r) - keys)
        if unknown:
            _fail(where, "routine %d has unknown keys: %s" % (n, ", ".join(unknown)))
        name = _str(r, "name", _ROUTINE, where + " routine %d" % n)
        if name in names:
            _fail(where, "routine %s is named twice" % name)
        names.append(name)
        prompt = r.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > _PROMPT_MAX or "\n" in prompt:
            _fail(where, "routine %s needs a one-line prompt of at most %d characters" % (name, _PROMPT_MAX))
        schedule = r.get("schedule", "")
        if not isinstance(schedule, str) or (schedule and not _CRON.match(schedule)):
            _fail(where, "routine %s has a schedule that is not a five-field cron line or empty" % name)
        role = _str(r, "main_role", _ROLE, where + " routine %s" % name)
        lock = r.get("lock", True)
        if not isinstance(lock, bool):
            _fail(where, "routine %s: lock must be true or false" % name)
        env = r.get("environment", "doer")
        if not isinstance(env, str) or not _ENVIRONMENT.match(env):
            _fail(where, "routine %s: environment must be a short lowercase name" % name)
        if _TALK_ROUTINE.match(name):
            # A talk is fired by hand, by the owner, any number of times a day; its environment sets the mode.
            if schedule or lock or env != TALK_ENVIRONMENT:
                _fail(where, "routine %s: a talk routine has no schedule, no lock and the environment %s"
                      % (name, TALK_ENVIRONMENT))
        elif env == TALK_ENVIRONMENT:
            _fail(where, "routine %s: only a talk routine (talk or talk-<name>) runs in the environment %s"
                  % (name, TALK_ENVIRONMENT))
        out.append({"name": name, "prompt": prompt, "schedule": schedule, "main_role": role, "lock": lock,
                    "environment": env})
    return tuple(out)


def _pnpm(value, where):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"commands", "e2e"}:
        _fail(where, "pnpm must be null or an object with commands and e2e")
    commands = []
    rows = value.get("commands", [])
    if not isinstance(rows, list):
        _fail(where, "pnpm.commands must be a list")
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) - {"words", "modes"} or "words" not in row:
            _fail(where, "pnpm command %d must be an object with words and optional modes" % n)
        words = _strings(row["words"], _PNPM_WORD, where, "pnpm command %d words" % n)
        _pnpm_safe(words, where)
        modes = _strings(row.get("modes", []), _ENVIRONMENT, where, "pnpm command %d modes" % n, empty=True)
        if any(c["words"] == words for c in commands):
            _fail(where, "pnpm command %s is listed twice" % " ".join(words))
        commands.append({"words": words, "modes": modes})
    e2e = value.get("e2e")
    if e2e is not None:
        if not isinstance(e2e, dict) or set(e2e) != {"words", "spec_dir", "spec_suffix", "max_specs"}:
            _fail(where, "pnpm.e2e must have exactly words, spec_dir, spec_suffix and max_specs")
        words = _strings(e2e["words"], _PNPM_WORD, where, "pnpm.e2e.words")
        _pnpm_safe(words, where)
        spec_dir = e2e["spec_dir"]
        if not isinstance(spec_dir, str) or not re.match(r"^[a-z][a-z0-9_-]{0,39}/\Z", spec_dir):
            _fail(where, "pnpm.e2e.spec_dir must be one folder name ending in /")
        suffix = e2e["spec_suffix"]
        if not isinstance(suffix, str) or not re.match(r"^\.[a-z0-9.]{1,19}\Z", suffix):
            _fail(where, "pnpm.e2e.spec_suffix must look like .spec.ts")
        most = e2e["max_specs"]
        if not isinstance(most, int) or isinstance(most, bool) or not 1 <= most <= 20:
            _fail(where, "pnpm.e2e.max_specs must be a whole number from 1 to 20")
        e2e = {"words": words, "spec_dir": spec_dir, "spec_suffix": suffix, "max_specs": most}
    return {"commands": tuple(commands), "e2e": e2e}


def _pnpm_safe(words, where):
    """No pack may permit a pnpm command that changes dependencies, runs an outside package or
    deploys (PNPM_DENIED, every cf: script, any word with deploy), nor an option before the command."""
    if words[0].startswith("-"):
        _fail(where, "pnpm %s: no option may come before the command" % " ".join(words))
    for w in words:
        low = w.lower()
        if low in PNPM_DENIED or low.startswith("cf:") or "deploy" in low or "wrangler" in low:
            _fail(where, "pnpm %s is never permitted" % " ".join(words))
    if words[0] == "install" and list(words) != ["install", "--frozen-lockfile"]:
        _fail(where, "pnpm install is permitted only as pnpm install --frozen-lockfile")
    if words[0] == "run" and (len(words) != 2 or words[1].startswith("-")):
        _fail(where, "pnpm run takes exactly one script name")


def _card_keys(value, where):
    if not isinstance(value, dict):
        _fail(where, "card_keys must be an object (key: list of allowed values)")
    out = {}
    for key in sorted(value):
        if not _CARD_KEY.match(key):
            _fail(where, "card_keys has a key that is not valid")
        out[key] = _strings(value[key], _CARD_VALUE, where, "card_keys." + key)
    return out


def _install(value, where):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"map", "product", "never", "next_steps"}:
        _fail(where, "install must be null or an object with map, product, never and next_steps")
    rows = value.get("map")
    if not isinstance(rows, list) or not rows:
        _fail(where, "install.map must be a list with at least one entry")
    out = []
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) - {"from", "to", "class"} or "from" not in row or "to" not in row:
            _fail(where, "install.map entry %d must have from, to and an optional class" % n)
        src = row["from"]
        if not isinstance(src, str) or not src or src.startswith("/") or \
                any(seg in ("", ".", "..") for seg in src.rstrip("/").split("/")) or "\\" in src:
            _fail(where, "install.map entry %d: from must be a template path" % n)
        dst = row["to"]
        if dst is not None and (not isinstance(dst, str) or dst.startswith("/") or "\\" in dst or
                                (dst and any(seg in ("", ".", "..") for seg in dst.rstrip("/").split("/")))):
            _fail(where, "install.map entry %d: to must be a target path, \"\" (the root) or null" % n)
        if dst is not None and src.endswith("/") != (dst.endswith("/") or dst == ""):
            _fail(where, "install.map entry %d: a folder (ending in /) maps to a folder, a file to a file" % n)
        if dst == "" and not src.startswith("packs/"):
            _fail(where, "install.map entry %d: only a folder of the pack itself may map to the root" % n)
        cls = row.get("class", "template")
        if cls not in ("template", "seeded", "compat"):
            _fail(where, "install.map entry %d: class must be template, seeded or compat" % n)
        if cls == "compat" and (src.endswith("/") or not (dst or "").endswith("COMPAT.md")):
            _fail(where, "install.map entry %d: class compat maps one COMPAT.md file" % n)
        if any(r["from"] == src for r in out):
            _fail(where, "install.map names %s twice" % src)
        out.append({"from": src, "to": dst, "class": cls})
    product = _patterns(value.get("product", []), where, "install.product")
    never = _patterns(value.get("never", []), where, "install.never")
    steps = value.get("next_steps", [])
    if not isinstance(steps, list) or any(not isinstance(s, str) or not s.strip() or len(s) > 400 for s in steps):
        _fail(where, "install.next_steps must be a list of short lines")
    return {"map": tuple(out), "product": product, "never": never, "next_steps": tuple(steps)}


class Pack(object):
    """One validated pack. Build it with parse(), load_file(), load() or active()."""

    def __init__(self, data, base=None, source="defaults"):
        where = source
        if not isinstance(data, dict):
            _fail(where, "the pack file is not a JSON object")
        unknown = sorted(set(data) - set(_KEYS))
        if unknown:
            _fail(where, "unknown keys: %s" % ", ".join(unknown))
        missing = sorted(set(_KEYS) - set(data))
        if missing:
            _fail(where, "missing keys: %s" % ", ".join(missing))
        if data["schema"] != SCHEMA:
            _fail(where, "schema must be %d" % SCHEMA)
        self.data = data
        self.base = base
        self.source = source
        self.id = _str(data, "id", _ID, where)
        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            _fail(where, "name must be a short text")
        self.name = name
        self.root = _str(data, "root", _ROOT, where, empty=True)
        self.core = _str(data, "core", _CORE, where)
        if os.path.dirname(self.core) != self.root.rstrip("/"):
            _fail(where, "core must be a folder directly under root (root %r, core %r)" % (self.root, self.core))
        self.branch_prefix = _str(data, "branch_prefix", _PREFIX, where)
        self.routines = _routines(data["routines"], where)
        self.routine_names = tuple(r["name"] for r in self.routines)
        self.lock_routines = tuple(r["name"] for r in self.routines if r["lock"])
        # {talk routine: the head the owner talks to}
        self.talk_routines = dict((r["name"], r["main_role"]) for r in self.routines
                                  if _TALK_ROUTINE.match(r["name"]))
        self.main_roles = tuple(sorted(set(r["main_role"] for r in self.routines)))
        self.kill_roles = _strings(data["kill_roles"], _ROLE, where, "kill_roles")
        lost = [r for r in self.main_roles if r not in self.kill_roles]
        if lost:
            # A kill row on a main-session role must stop the main session (fail closed).
            _fail(where, "kill_roles must hold every routine's main_role (missing: %s)" % ", ".join(lost))
        logins = data["logins"]
        if not isinstance(logins, dict) or set(logins) != {"owner", "bot"}:
            _fail(where, "logins must have exactly owner and bot")
        self.owner_variable = _str(logins, "owner", _VAR, where + " logins")
        self.bot_variable = _str(logins, "bot", _VAR, where + " logins")
        if self.owner_variable == self.bot_variable:
            _fail(where, "the owner and bot login variables must differ")
        labels = data["labels"]
        if not isinstance(labels, dict) or set(labels) != {"all", "doer"}:
            _fail(where, "labels must have exactly all and doer")
        self.labels = _strings(labels["all"], _LABEL, where, "labels.all")
        self.doer_labels = _strings(labels["doer"], _LABEL, where, "labels.doer", empty=True)
        extra = [l for l in self.doer_labels if l not in self.labels]
        if extra:
            _fail(where, "labels.doer names labels that labels.all lacks: %s" % ", ".join(extra))
        ids = data["card_ids"]
        if not isinstance(ids, dict) or set(ids) != {"brief_prefix", "reruns"} or not isinstance(ids["reruns"], bool):
            _fail(where, "card_ids must have exactly brief_prefix and reruns (true or false)")
        self.brief_prefix = _str(ids, "brief_prefix", _BRIEF_PREFIX, where + " card_ids")
        self.reruns = ids["reruns"]
        self.card_keys = _card_keys(data["card_keys"], where)
        paths = data["paths"]
        if paths != "builtin":
            _rel_file(paths, where, "paths")
        elif self.root:
            _fail(where, "paths builtin holds the marketing classes, which need root \"\"")
        self.paths_source = paths
        budget = data["budget"]
        if not isinstance(budget, dict) or set(budget) != {"calls", "minutes"}:
            _fail(where, "budget must have exactly calls and minutes")
        for k, top in (("calls", 5000), ("minutes", 600)):
            v = budget[k]
            if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= top:
                _fail(where, "budget.%s must be a whole number from 1 to %d" % (k, top))
        self.budget_calls = budget["calls"]
        self.budget_minutes = budget["minutes"]
        self.budget_seconds = budget["minutes"] * 60
        self.scripts = _strings(data["scripts"], _SCRIPT, where, "scripts", empty=True)
        self.pnpm = _pnpm(data["pnpm"], where)
        self.mode_variable = _str(data, "mode_variable", _VAR, where, empty=True)
        self.control_files = tuple(_rel_file(f, where, "control_files") for f in
                                   _strings(data["control_files"], re.compile(r"^\S+\Z"), where, "control_files",
                                            empty=True))
        self.install = _install(data["install"], where)
        body = r"%s-\d{4}w\d{2}-\d{2}" % self.brief_prefix
        self.brief_id_body = body
        self.brief_id_re = re.compile("^" + body + "$")
        self.rerun_card_id_re = re.compile(r"^(%s)-r([1-9][0-9]?)\Z" % body.replace(r"\d", "[0-9]")) \
            if self.reruns else None
        # A talk has no result card (docs/CONTRACTS.md section 27.4), so no card id names a talk routine.
        runs = "|".join(re.escape(n) for n in self.routine_names if n not in self.talk_routines)
        self.card_id_re = re.compile(r"^(%s%s|(%s)-\d{4}-\d{2}-\d{2})$" % (
            body, r"(-r[1-9][0-9]?)?" if self.reruns else "", runs))
        self.example_brief_id = "%s-2026w43-01" % self.brief_prefix
        self.card_path_re = re.compile(r"^%scards/[^/]+\.md\Z" % re.escape(self.root))
        self._policy = None

    # -- paths
    def path(self, rel):
        """A department path under the pack's root: path('cards') is 'eng/cards' for eng."""
        return self.root + rel

    def local(self, repo_root, rel):
        """The file system path of a department path under a repository root."""
        return os.path.join(repo_root, *self.path(rel).split("/"))

    @property
    def spec_path(self):
        return self.path("design/spec.json")

    @property
    def dormant_dir(self):
        return self.path("agents-dormant")

    awake_dir = ".claude/agents"

    def path_policy(self):
        """The PathPolicy of a path classes file, or None for the builtin marketing classes.
        Raises PackError when the file is missing or malformed (callers fail closed)."""
        if self.paths_source == "builtin":
            return None
        if self._policy is None:
            if not self.base:
                _fail(self.source, "the path classes file %s has no folder to be read from" % self.paths_source)
            full = os.path.join(self.base, *self.paths_source.split("/"))
            try:
                with open(full, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError) as e:
                _fail(self.source, "the path classes file %s cannot be read (%s)" % (
                    self.paths_source, e.__class__.__name__))
            self._policy = PathPolicy(data, where=self.path(self.paths_source))
        return self._policy

    # -- branches and routines
    def is_agent_branch(self, name):
        return isinstance(name, str) and name.startswith(self.branch_prefix)

    def routine(self, name):
        for r in self.routines:
            if r["name"] == name:
                return r
        return None

    def to_json(self):
        return dict(self.data)


def parse(data, base=None, source="pack"):
    return Pack(data, base=base, source=source)


def load_file(path):
    """The pack in a pack file. Its path classes file is read from the same folder."""
    try:
        with open(path, encoding="utf-8") as f:
            raw = f.read()
    except OSError as e:
        raise PackError("%s cannot be read (%s)" % (path, e.__class__.__name__))
    try:
        data = json.loads(raw, object_pairs_hook=_no_duplicates)
    except ValueError as e:
        raise PackError("%s is not valid JSON (%s)" % (path, str(e)[:120]))
    return Pack(data, base=os.path.dirname(os.path.abspath(path)), source=os.path.basename(path))


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key %s" % k)
        out[k] = v
    return out


def defaults():
    return Pack(json.loads(json.dumps(DEFAULTS)), base=None, source="defaults")


def locate(repo):
    """The repository-relative pack file of a repository, or None. More than one is an error."""
    found = [p for p in PACK_FILES if os.path.isfile(os.path.join(repo, *p.split("/")))]
    if len(found) > 1:
        raise PackError("more than one pack file: %s" % ", ".join(found))
    return found[0] if found else None


def load(repo):
    """The pack of a repository (marketing defaults when it holds no pack file). The pack file
    must name the core folder it sits above."""
    rel = locate(repo)
    if rel is None:
        return defaults()
    pk = load_file(os.path.join(repo, *rel.split("/")))
    if os.path.dirname(rel) != pk.root.rstrip("/"):
        raise PackError("%s says root %r, which is not its own folder" % (rel, pk.root))
    return pk


def core_dir():
    """The core folder that holds this lib/ (scripts, or eng/core in an installed pack)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


_ACTIVE = {}


def active():
    """The pack of this core: pack.json in the folder above the core, else the marketing defaults.
    Cached for the process."""
    core = core_dir()
    if core not in _ACTIVE:
        path = os.path.join(os.path.dirname(core), PACK_FILE)
        if os.path.isfile(path):
            pk = load_file(path)
            if os.path.basename(core) != os.path.basename(pk.core) or \
                    (pk.root and os.path.basename(os.path.dirname(core)) != pk.root.rstrip("/")):
                raise PackError("%s names core %s, but this core folder is %s" % (
                    pk.path(PACK_FILE), pk.core, os.path.basename(core)))
        else:
            pk = defaults()
        _ACTIVE[core] = pk
    return _ACTIVE[core]


def repo_root():
    """The repository root of this core: the folder above the core, less the pack's root."""
    pk = active()
    up = os.path.dirname(core_dir())
    for _ in [s for s in pk.root.split("/") if s]:
        up = os.path.dirname(up)
    return up


# --------------------------------------------------------------------------- command line

_GET = {
    "id": lambda p: p.id,
    "root": lambda p: p.root,
    "core": lambda p: p.core,
    "branch_prefix": lambda p: p.branch_prefix,
    "routines": lambda p: " ".join(p.routine_names),
    "lock_routines": lambda p: " ".join(p.lock_routines),
    "talk_routines": lambda p: " ".join(sorted(p.talk_routines)),
    "mode_variable": lambda p: p.mode_variable,
    "kill_roles": lambda p: " ".join(p.kill_roles),
    "labels": lambda p: " ".join(p.labels),
    "doer_labels": lambda p: " ".join(p.doer_labels),
    "brief_prefix": lambda p: p.brief_prefix,
    "owner_variable": lambda p: p.owner_variable,
    "bot_variable": lambda p: p.bot_variable,
    "budget_calls": lambda p: str(p.budget_calls),
    "budget_minutes": lambda p: str(p.budget_minutes),
    "scripts": lambda p: " ".join(p.scripts),
    "repo_root": lambda p: repo_root(),
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    usage = "usage: pack.py get KEY | check [FILE] | show | ruleset-patterns [FILE]"
    if not argv:
        sys.stderr.write(usage + "\n")
        return 2
    try:
        if argv[0] == "get" and len(argv) == 2:
            fn = _GET.get(argv[1])
            if fn is None:
                sys.stderr.write("pack.py: unknown key %s (known: %s)\n" % (argv[1][:40], ", ".join(sorted(_GET))))
                return 2
            sys.stdout.write(fn(active()) + "\n")
            return 0
        if argv[0] == "check" and len(argv) in (1, 2):
            pk = load_file(argv[1]) if len(argv) == 2 else active()
            pk.path_policy()
            sys.stdout.write("pack %s: ok (%s)\n" % (pk.id, pk.source))
            return 0
        if argv[0] == "ruleset-patterns" and len(argv) in (1, 2):
            pk = load_file(argv[1]) if len(argv) == 2 else active()
            policy = pk.path_policy()
            if policy is None:
                sys.stderr.write("pack.py: pack %s has the builtin path classes and no owner list\n" % pk.id)
                return 1
            for pat in policy.patterns["owner"]:
                sys.stdout.write(ruleset_pattern(pat) + "\n")
            return 0
        if argv[0] == "show" and len(argv) == 1:
            sys.stdout.write(json.dumps(active().to_json(), indent=2, sort_keys=True) + "\n")
            return 0
    except PackError as e:
        sys.stderr.write("pack.py: %s\n" % e)
        return 1
    sys.stderr.write(usage + "\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
