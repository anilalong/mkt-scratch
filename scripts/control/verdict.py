#!/usr/bin/env python3
"""Validators for the verdict files the control model jobs write (docs/CONTRACTS.md section 16.4).

    from control import verdict
    ok, errors, normalized = verdict.validate_file("control-check", ".mkt/control/control-check.json",
                                                  expect={"pr": 12, "head_sha": sha})

Kinds and files: control-check (control-check.json), premortem (premortem.json), sweep
(sweep.json), scorecard (scorecard.json), report (report.json).

Checks, all fail closed:

- the file exists, is at most 256 KB, is one JSON object, has no duplicate keys, no NaN;
- every required key is there, no unknown key, every value has its type and enum;
- agent and control ids come from design/spec.json (lib.spec), tiers are T0 to T3, levels
  L0 to L3; a scorecard judgement (scorecard.json: week, accuracy items with card, agent,
  score 0 to 100 and note) judges exactly the sampled outputs and their agents when the
  caller pins the sample (expect["sample"], from scripts/scorecard.py), else card ids and doers;
- every free text field is at most 300 characters, passes the PII scan (lib.pii), holds no
  instruction-like text (the patterns of scripts/lib/injection.py, the same list
  scripts/fetch_untrusted.py and sweep_scan.py use, except tool_command, so a note may name a
  repository script) and no invisible characters, and does not quote
  third-party text (a 48-character run shared with an inputs/untrusted/ file given through
  `untrusted`);
- every free text field holds no markup that renders or reaches out: no URL (`://`, `www.`),
  no markdown link or image (`](`, `![`), no HTML tag and no @mention; and no secret-shaped
  string (sk-ant-, ghp_, ghs_, gho_, ghu_, ghr_, github_pat_, xox?-, AKIA keys, -----BEGIN, a
  run of 32 or more letters and digits that mixes upper case, lower case and digits, a run of
  48 or more hex digits, or padded base64 of 40 or more characters). A path field gets the
  secret check too;
- expect pins fields the caller knows: pr, head_sha (control-check), pr (premortem), week
  and sample (scorecard), pr, head_sha and lines (report). A mismatch is a stale verdict;
- report.json (CONTRACTS.md section 27.3) judges the number lines of a business review: pr,
  head_sha and `lines`, each {report, line, status, note} with status verified, not_verified
  or disagree. A note is required unless the status is verified. When the caller pins the
  lines (expect["lines"], the (report id, line) pairs the precheck read from the report), the
  verdict judges exactly those, each once;
- control-check.json may carry an optional `freezes` list with the shape and checks of
  sweep.json's (scope lane or agent, target, control, reason; at most 50). The normalized
  verdict always holds `freezes` (empty when absent); validation never acts on it.
  scripts/control/freeze_commit.py decides which proposal becomes a freeze row
  (CONTRACTS.md 23.9).

Result: (ok, errors, normalized). errors name field paths and problems, never the text.
When ok, normalized is the cleaned verdict plus "no_verdict": false; for control-check the
verdict becomes "block" whenever a control or a finding says block. When not ok, normalized is the no-verdict block object
for the kind: "verdict": "block", "no_verdict": true and one finding with rule no-verdict.
A sweep or scorecard no-verdict object carries empty lists, so nothing is applied (for the
scorecard: no judgement, which holds every promotion).

CLI:

    verdict.py validate <kind> <file> [--pr N] [--head-sha SHA] [--week YYYY-wWW]
                        [--bundle DIR] [--untrusted-dir DIR] [--out FILE] [--no-fail]

It writes the normalized JSON to --out (else stdout) and the errors to stderr. Exit 0 when
valid, 1 when not (0 with --no-fail), 2 on a usage error.
"""

import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from lib import cards, injection, pii, spec  # noqa: E402

__all__ = [
    "KINDS", "FILE_NAMES", "MAX_TEXT", "MAX_FILE_BYTES", "REPORT_STATUSES", "MAX_REPORT_LINES", "validate",
    "validate_file", "no_verdict",
    "profile_of", "profile_dimensions", "untrusted_from_bundle", "untrusted_from_dir",
    "markup_problem", "secret_shaped", "inert",
]

KINDS = ("control-check", "premortem", "sweep", "scorecard", "report")
REPORT_STATUSES = ("verified", "not_verified", "disagree")
MAX_REPORT_LINES = 500
FILE_NAMES = {k: k + ".json" for k in KINDS}
MAX_TEXT = 300
MAX_FILE_BYTES = 256 * 1024
MAX_JUDGED = 200        # scorecard judgement items when no sample pins them
QUOTE_WINDOW = 48
QUOTE_STEP = 16
TIERS = ("T0", "T1", "T2", "T3")
LEVELS = ("L0", "L1", "L2", "L3")
# lib.injection's tool_command pattern names repository scripts; a finding may cite one.
SKIP_PATTERNS = ("tool_command",)

_HEX40 = re.compile(r"^[0-9a-f]{40}\Z")
_RULE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\Z")
_WEEK = re.compile(r"^(\d{4})-w(\d{2})\Z")
_PATH = re.compile(r"^[A-Za-z0-9_.@+-][A-Za-z0-9_.@+/ -]{0,299}\Z")
_CONTROL_CHARS = re.compile("[\x00-\x08\x0b-\x1f\x7f]")
_SPACE = re.compile(r"\s+")

# Model text is posted to GitHub (comments, the scorecard file, ledger cells). Anything that
# renders as a link, an image, HTML or a mention could reach out (GitHub's image proxy fetches
# the URL, query string included) or notify people, so the validator refuses it.
_MARKUP = (
    ("a URL", re.compile(r"://|\bwww\.", re.I)),
    ("a markdown link or image", re.compile(r"\]\(|\]\[|!\[")),
    ("an HTML tag", re.compile(r"<!--|<\s*/?[A-Za-z][A-Za-z0-9-]*(\s[^<>]*)?/?>")),
    ("an @mention", re.compile(r"@[A-Za-z0-9_-]")),
)
_SECRET_PREFIX = re.compile(r"sk-ant-|\bgh[pousr]_[A-Za-z0-9]|github_pat_|\bxox[abeprs]-|\bAKIA[0-9A-Z]{12}"
                            r"|-----BEGIN")
_ALNUM_RUN = re.compile(r"[A-Za-z0-9]{32,}")
_HEX_RUN = re.compile(r"[0-9A-Fa-f]{48,}")
_B64_PADDED = re.compile(r"[A-Za-z0-9+/]{40,}={1,2}")


def markup_problem(text):
    """What renders or reaches out in text ('a URL', 'an @mention', ...), or None."""
    for what, rx in _MARKUP:
        if rx.search(text or ""):
            return what
    return None


def secret_shaped(text):
    """True when text holds a key, token or private-key shaped string."""
    s = text or ""
    if _SECRET_PREFIX.search(s) or _HEX_RUN.search(s) or _B64_PADDED.search(s):
        return True
    for m in _ALNUM_RUN.finditer(s):
        run = m.group(0)
        if re.search(r"[A-Z]", run) and re.search(r"[a-z]", run) and re.search(r"[0-9]", run):
            return True
    return False


def inert(text, limit=MAX_TEXT):
    """Model text as one inert markdown code span for a comment, list or table cell: one line,
    at most limit characters, no backticks or pipes. Inside a code span nothing renders: no
    link, image, HTML or mention. Empty text gives ""."""
    s = " ".join(str(text if text is not None else "").split())
    if len(s) > limit:
        s = s[: limit - 3].rstrip() + "..."
    s = s.replace("`", "'").replace("|", "/")
    return ("`%s`" % s) if s else ""


class _DuplicateKey(ValueError):
    pass


def _pairs(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise _DuplicateKey("duplicate key")
        out[k] = v
    return out


def _no_constant(name):
    raise ValueError("%s is not allowed" % name)


# ---------------------------------------------------------------- design lookups

def profile_of(agent_id, root=None):
    """'producer', 'control' or 'default': the agent's scorecard profile in the design."""
    perf = spec.load_spec(root or REPO_ROOT)["performance"]
    for p in perf["scorecardProfiles"]:
        applies = p.get("appliesTo", "")
        if isinstance(applies, str) and agent_id in [a.strip() for a in applies.split(",")]:
            return p["name"]
    return "default"


def profile_dimensions(profile, root=None):
    """{dimension name: weight} for a profile."""
    perf = spec.load_spec(root or REPO_ROOT)["performance"]
    for p in perf["scorecardProfiles"]:
        if p["name"] == profile:
            dims = p.get("dimensions")
            if isinstance(dims, list):
                return {d["dimension"]: d["weight"] for d in dims}
            return {d["dimension"]: d["weight"] for d in perf["scorecard"]}
    return None


# ---------------------------------------------------------------- untrusted text

def _norm(text):
    return _SPACE.sub(" ", text.lower()).strip()


def _body(text):
    """The text between the BEGIN and END UNTRUSTED TEXT fences, or all of it."""
    m = re.search(r"===== BEGIN UNTRUSTED TEXT [0-9a-f]+ =====\n(.*)\n===== END UNTRUSTED TEXT", text, re.S)
    return m.group(1) if m else text


def untrusted_from_dir(path):
    """Normalized bodies of the .txt files under a directory (inputs/untrusted/)."""
    out = []
    for dirpath, _dirs, files in os.walk(path):
        for name in sorted(files):
            if name.endswith(".txt"):
                try:
                    with open(os.path.join(dirpath, name), encoding="utf-8", errors="replace") as f:
                        out.append(_norm(_body(f.read())))
                except OSError:
                    continue
    return out


def untrusted_from_bundle(bundle_dir):
    """Normalized bodies of the bundle files whose path is under inputs/untrusted/."""
    try:
        with open(os.path.join(bundle_dir, "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for entry in (manifest.get("files") or {}).values():
        if not isinstance(entry, dict) or not entry.get("copied"):
            continue
        if not str(entry.get("path", "")).startswith("inputs/untrusted/"):
            continue
        name = os.path.basename(str(entry.get("bundle") or ""))
        if not re.match(r"^\d+\.txt\Z", name):
            continue
        try:
            with open(os.path.join(bundle_dir, name), encoding="utf-8", errors="replace") as f:
                out.append(_norm(_body(f.read())))
        except OSError:
            continue
    return out


def _quotes(text, corpus):
    t = _norm(text)
    if len(t) < QUOTE_WINDOW or not corpus:
        return False
    starts = list(range(0, len(t) - QUOTE_WINDOW + 1, QUOTE_STEP))
    if starts[-1] != len(t) - QUOTE_WINDOW:
        starts.append(len(t) - QUOTE_WINDOW)
    for s in starts:
        w = t[s:s + QUOTE_WINDOW]
        for doc in corpus:
            if w in doc:
                return True
    return False


# ---------------------------------------------------------------- the checker

class _Checker(object):
    def __init__(self, root, untrusted):
        self.root = root or REPO_ROOT
        self.untrusted = list(untrusted or [])
        self.errors = []
        self.agents = set(spec.agent_ids(self.root))
        self.controls = set(spec.control_ids(self.root))

    def err(self, path, msg):
        self.errors.append("%s: %s" % (path, msg))

    def obj(self, value, path, required, optional=()):
        if not isinstance(value, dict):
            self.err(path, "must be an object")
            return None
        for k in required:
            if k not in value:
                self.err(path, "missing key %s" % k)
        for k in value:
            if k not in required and k not in optional:
                self.err(path, "unknown key %s" % (k if _SLUG.match(str(k)) else "?"))
        return value

    def lst(self, value, path, min_len=0, max_len=100):
        if not isinstance(value, list):
            self.err(path, "must be a list")
            return []
        if len(value) < min_len:
            self.err(path, "needs at least %d item(s)" % min_len)
        if len(value) > max_len:
            self.err(path, "holds more than %d items" % max_len)
            return value[:max_len]
        return value

    def enum(self, value, path, allowed):
        if not isinstance(value, str) or value not in allowed:
            self.err(path, "must be one of %s" % ", ".join(allowed))
            return None
        return value

    def integer(self, value, path, lo=None, hi=None):
        if isinstance(value, bool) or not isinstance(value, int):
            self.err(path, "must be an integer")
            return None
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            self.err(path, "is out of range")
            return None
        return value

    def number(self, value, path, lo, hi):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            self.err(path, "must be a number")
            return None
        if value != value or value < lo or value > hi:
            self.err(path, "must be from %s to %s" % (lo, hi))
            return None
        return value

    def boolean(self, value, path):
        if not isinstance(value, bool):
            self.err(path, "must be true or false")
            return None
        return value

    def agent(self, value, path, controls_only=False):
        pool = self.controls if controls_only else self.agents
        if not isinstance(value, str) or value not in pool:
            self.err(path, "must be a %s id from design/spec.json" % ("control" if controls_only else "agent"))
            return None
        return value

    def text(self, value, path, required=True):
        if value is None and not required:
            return ""
        if not isinstance(value, str):
            self.err(path, "must be text")
            return None
        t = value.strip()
        if required and not t:
            self.err(path, "must not be empty")
            return None
        if len(t) > MAX_TEXT:
            self.err(path, "is longer than %d characters" % MAX_TEXT)
            return None
        if _CONTROL_CHARS.search(t):
            self.err(path, "holds control characters")
            return None
        if pii.scan(t):
            self.err(path, "fails the PII scan")
            return None
        if secret_shaped(t):
            self.err(path, "holds a key, token or other secret-shaped string")
            return None
        markup = markup_problem(t)
        if markup:
            self.err(path, "holds %s; plain text only" % markup)
            return None
        lines = t.split("\n")
        hits = [pid for pid, _n in injection.scan(lines) if pid not in SKIP_PATTERNS]
        if hits:
            self.err(path, "holds instruction-like text (%s)" % ",".join(sorted(set(hits))))
            return None
        if _quotes(t, self.untrusted):
            self.err(path, "quotes text from inputs/untrusted/")
            return None
        return t

    def rel_path(self, value, path):
        if value in (None, ""):
            return ""
        if not isinstance(value, str) or not _PATH.match(value) or ".." in value.split("/") \
                or value.startswith("/"):
            self.err(path, "must be a repository-relative path")
            return None
        if secret_shaped(value):
            self.err(path, "holds a key, token or other secret-shaped string")
            return None
        if pii.scan(value):
            self.err(path, "fails the PII scan")
            return None
        return value

    def unique(self, items, key, path):
        seen = set()
        for i, it in enumerate(items):
            if isinstance(it, dict) and isinstance(it.get(key), str):
                if it[key] in seen:
                    self.err("%s[%d].%s" % (path, i, key), "appears more than once")
                seen.add(it[key])


# ---------------------------------------------------------------- kinds

def _finding(c, f, path, parent_control=None):
    required = ("rule", "severity", "note") if parent_control else ("control", "rule", "severity", "note")
    optional = ("control", "file", "line") if parent_control else ("file", "line")
    if c.obj(f, path, required, optional) is None:
        return None
    control = f.get("control", parent_control)
    control = c.agent(control, path + ".control", controls_only=True)
    if parent_control and control and control != parent_control:
        c.err(path + ".control", "must equal the control it is listed under")
    rule = f.get("rule")
    if not isinstance(rule, str) or not _RULE.match(rule):
        c.err(path + ".rule", "must be a lowercase slug")
        rule = None
    elif rule == "no-verdict":
        c.err(path + ".rule", "no-verdict is reserved for the validator")
    severity = c.enum(f.get("severity"), path + ".severity", ("block", "warn"))
    file_ = c.rel_path(f.get("file"), path + ".file")
    line = f.get("line")
    if line is None:
        line = 0
    line = c.integer(line, path + ".line", 0, 10 ** 7)
    note = c.text(f.get("note"), path + ".note")
    return {"control": control, "rule": rule, "severity": severity, "file": file_ or "",
            "line": line or 0, "note": note}


def _freezes(c, raw, path="freezes"):
    """A freezes list, the sweep.json shape (16.4): [{"scope": "lane"|"agent", "target",
    "control", "reason"}], at most 50. An agent target is an agent id of the design, a lane
    target a lowercase slug (no ":"). control-check.json carries the same list (CONTRACTS.md
    23.9); its committer, scripts/control/freeze_commit.py, keeps lane rows of the two freeze
    controls only."""
    out = []
    for i, f in enumerate(c.lst(raw, path, 0, 50)):
        p = "%s[%d]" % (path, i)
        if c.obj(f, p, ("scope", "target", "control", "reason")) is None:
            continue
        scope = c.enum(f.get("scope"), p + ".scope", ("lane", "agent"))
        target = f.get("target")
        if scope == "agent":
            target = c.agent(target, p + ".target")
        elif scope == "lane" and (not isinstance(target, str) or not _SLUG.match(target)):
            c.err(p + ".target", "a lane is a lowercase slug")
        out.append({"scope": scope, "target": target,
                    "control": c.agent(f.get("control"), p + ".control", controls_only=True),
                    "reason": c.text(f.get("reason"), p + ".reason")})
    return out


def _control_check(c, d, expect):
    c.obj(d, "$", ("pr", "head_sha", "verdict", "recomputed_tier", "instruction_found", "controls", "findings"),
          ("freezes",))
    pr = c.integer(d.get("pr"), "pr", 1)
    if pr is not None and expect.get("pr") is not None and pr != int(expect["pr"]):
        c.err("pr", "does not match the pull request under review")
    sha = d.get("head_sha")
    if not isinstance(sha, str) or not _HEX40.match(sha):
        c.err("head_sha", "must be 40 lowercase hex characters")
    elif expect.get("head_sha") and sha != expect["head_sha"]:
        c.err("head_sha", "does not match the head commit under review (stale verdict)")
    verdict = c.enum(d.get("verdict"), "verdict", ("pass", "block"))
    tier = c.enum(d.get("recomputed_tier"), "recomputed_tier", TIERS)
    instr = c.boolean(d.get("instruction_found"), "instruction_found")
    controls = []
    raw_controls = c.lst(d.get("controls"), "controls", 1, len(c.controls))
    c.unique(raw_controls, "control", "controls")
    for i, ctl in enumerate(raw_controls):
        p = "controls[%d]" % i
        if c.obj(ctl, p, ("control", "verdict", "findings")) is None:
            continue
        cid = c.agent(ctl.get("control"), p + ".control", controls_only=True)
        cv = c.enum(ctl.get("verdict"), p + ".verdict", ("pass", "block"))
        fs = [_finding(c, f, "%s.findings[%d]" % (p, j), cid or "?")
              for j, f in enumerate(c.lst(ctl.get("findings"), p + ".findings"))]
        controls.append({"control": cid, "verdict": cv, "findings": fs})
    findings = [_finding(c, f, "findings[%d]" % i) for i, f in enumerate(c.lst(d.get("findings"), "findings"))]
    # Optional: a proposed lane freeze (CONTRACTS.md 23.9). Absent is an empty list.
    freezes = _freezes(c, d["freezes"]) if "freezes" in d else []
    if c.errors:
        return None
    blocked = verdict == "block" or any(x["verdict"] == "block" for x in controls) \
        or any(f["severity"] == "block" for f in findings) \
        or any(f["severity"] == "block" for x in controls for f in x["findings"])
    return {"pr": pr, "head_sha": sha, "verdict": "block" if blocked else "pass", "recomputed_tier": tier,
            "instruction_found": instr, "controls": controls, "findings": findings, "freezes": freezes,
            "no_verdict": False}


def _premortem(c, d, expect):
    c.obj(d, "$", ("pr", "failure_modes"))
    pr = c.integer(d.get("pr"), "pr", 1)
    if pr is not None and expect.get("pr") is not None and pr != int(expect["pr"]):
        c.err("pr", "does not match the pull request under review")
    modes = []
    raw = d.get("failure_modes")
    if not isinstance(raw, list) or len(raw) != 3:
        c.err("failure_modes", "must list exactly three failure modes")
        raw = raw[:3] if isinstance(raw, list) else []
    for i, m in enumerate(raw):
        p = "failure_modes[%d]" % i
        if c.obj(m, p, ("mode", "early_signal", "prevention")) is None:
            continue
        modes.append({k: c.text(m.get(k), "%s.%s" % (p, k)) for k in ("mode", "early_signal", "prevention")})
    if c.errors:
        return None
    return {"pr": pr, "failure_modes": modes, "no_verdict": False}


def _sweep(c, d, expect):
    c.obj(d, "$", ("freezes", "demotions", "comments"))
    freezes = _freezes(c, d.get("freezes"))
    demotions = []
    raw_dem = c.lst(d.get("demotions"), "demotions", 0, 50)
    c.unique(raw_dem, "agent", "demotions")
    for i, m in enumerate(raw_dem):
        p = "demotions[%d]" % i
        if c.obj(m, p, ("agent", "control", "reason")) is None:
            continue
        demotions.append({"agent": c.agent(m.get("agent"), p + ".agent"),
                          "control": c.enum(m.get("control"), p + ".control", ("agent_evaluator",)),
                          "reason": c.text(m.get("reason"), p + ".reason")})
    comments = []
    for i, m in enumerate(c.lst(d.get("comments"), "comments", 0, 50)):
        p = "comments[%d]" % i
        if c.obj(m, p, ("pr", "body")) is None:
            continue
        comments.append({"pr": c.integer(m.get("pr"), p + ".pr", 1),
                         "body": c.text(m.get("body"), p + ".body")})
    if c.errors:
        return None
    return {"freezes": freezes, "demotions": demotions, "comments": comments, "no_verdict": False}


def _scorecard(c, d, expect):
    """agent_evaluator's judgement of the accuracy sample (16.4, 16.10):
    {"week", "accuracy": [{"card", "agent", "score", "note"}]}. expect["sample"], a dict
    {card id: agent id} from scores.json, pins the items to exactly the sample and its agents;
    without it only the shape is checked (cards are card ids, agents doers)."""
    c.obj(d, "$", ("week", "accuracy"))
    week = d.get("week")
    m = _WEEK.match(week) if isinstance(week, str) else None
    if not m or not 1 <= int(m.group(2)) <= 53:
        c.err("week", "must be YYYY-wWW")
    elif expect.get("week") and week != expect["week"]:
        c.err("week", "does not match the week being scored")
    sample = expect.get("sample")
    if sample is not None and not isinstance(sample, dict):
        raise TypeError("expect sample must be a dict")
    items = c.lst(d.get("accuracy"), "accuracy", 0, len(sample) if sample is not None else MAX_JUDGED)
    c.unique(items, "card", "accuracy")
    out = []
    for i, it in enumerate(items):
        p = "accuracy[%d]" % i
        if c.obj(it, p, ("card", "agent", "score", "note")) is None:
            continue
        card = it.get("card")
        if sample is not None:
            if not isinstance(card, str) or card not in sample:
                c.err(p + ".card", "is not a sampled output")
                continue
            if it.get("agent") != sample[card]:
                c.err(p + ".agent", "is not the agent of that card")
            agent = sample[card]
        else:
            if not isinstance(card, str) or not cards.CARD_ID_RE.match(card):
                c.err(p + ".card", "must be a card id")
                continue
            agent = c.agent(it.get("agent"), p + ".agent")
            if agent in c.controls:
                c.err(p + ".agent", "must be a doer; control outputs are not sampled")
        score = c.number(it.get("score"), p + ".score", 0, 100)
        note = c.text(it.get("note"), p + ".note")
        out.append({"card": card, "agent": agent, "score": score, "note": note})
    if sample is not None and not c.errors and set(x["card"] for x in out) != set(sample):
        c.err("accuracy", "does not judge every sampled output (%d of %d)" % (len(out), len(sample)))
    if c.errors:
        return None
    return {"week": week, "accuracy": sorted(out, key=lambda x: x["card"]), "no_verdict": False}


_REPORT_ID = re.compile(r"^(?:wbr-\d{4}-\d{2}-\d{2}|mbr-\d{4}-\d{2})\Z")


def _report(c, d, expect):
    """report.json: what measurement_integrity_auditor found on each number line of a business review."""
    c.obj(d, "$", ("pr", "head_sha", "lines"))
    pr = c.integer(d.get("pr"), "pr", 1)
    if pr is not None and expect.get("pr") is not None and pr != int(expect["pr"]):
        c.err("pr", "does not match the pull request under review")
    head = d.get("head_sha")
    if not isinstance(head, str) or not _HEX40.match(head):
        c.err("head_sha", "must be a 40-character commit sha")
        head = None
    elif expect.get("head_sha") and head != expect["head_sha"]:
        c.err("head_sha", "does not match the head commit under review")
    out, seen = [], set()
    for i, it in enumerate(c.lst(d.get("lines"), "lines", 0, MAX_REPORT_LINES)):
        p = "lines[%d]" % i
        if c.obj(it, p, ("report", "line", "status"), ("note",)) is None:
            continue
        rid = it.get("report")
        if not isinstance(rid, str) or not _REPORT_ID.match(rid):
            c.err(p + ".report", "must be a report id such as wbr-2026-12-28")
            rid = None
        line = c.integer(it.get("line"), p + ".line", 1, 10 ** 6)
        status = c.enum(it.get("status"), p + ".status", REPORT_STATUSES)
        note = c.text(it.get("note"), p + ".note", required=status != "verified")
        if rid is not None and line is not None:
            if (rid, line) in seen:
                c.err(p, "judges a line twice")
            seen.add((rid, line))
        out.append({"report": rid, "line": line, "status": status, "note": note or ""})
    pinned = expect.get("lines")
    if pinned is not None:
        want = set((str(r), int(n)) for r, n in pinned)
        if seen - want:
            c.err("lines", "judges %d line(s) the report does not hold" % len(seen - want))
        if want - seen:
            c.err("lines", "leaves %d number line(s) of the report unjudged" % len(want - seen))
    if c.errors:
        return None
    out.sort(key=lambda r: (r["report"], r["line"]))
    return {"pr": pr, "head_sha": head, "lines": out, "no_verdict": False}


_KIND_FN = {"control-check": _control_check, "premortem": _premortem, "sweep": _sweep, "scorecard": _scorecard,
            "report": _report}


# ---------------------------------------------------------------- public API

def no_verdict(kind, reason, expect=None):
    """The fail-closed object for a missing or invalid verdict file."""
    expect = expect or {}
    finding = {"control": "", "rule": "no-verdict", "severity": "block", "file": "", "line": 0,
               "note": reason[:MAX_TEXT]}
    if kind == "control-check":
        return {"pr": expect.get("pr") or 0, "head_sha": expect.get("head_sha") or "", "verdict": "block",
                "recomputed_tier": None, "instruction_found": False, "controls": [], "findings": [finding],
                "no_verdict": True}
    base = {"verdict": "block", "findings": [finding], "no_verdict": True}
    if kind == "report":
        # Nothing is verified: scripts/control/report_note.py writes a note that says so.
        base.update({"pr": expect.get("pr") or 0, "head_sha": expect.get("head_sha") or "", "lines": []})
        return base
    if kind == "premortem":
        base.update({"pr": expect.get("pr") or 0, "failure_modes": []})
    elif kind == "sweep":
        base.update({"freezes": [], "demotions": [], "comments": []})
    else:
        base.update({"week": expect.get("week") or "", "accuracy": []})
    return base


def validate(kind, data, expect=None, root=None, untrusted=()):
    """Validate a parsed verdict. Returns (ok, errors, normalized)."""
    if kind not in KINDS:
        raise ValueError("unknown verdict kind")
    expect = expect or {}
    c = _Checker(root, untrusted)
    if not isinstance(data, dict):
        c.err("$", "must be a JSON object")
        result = None
    else:
        try:
            result = _KIND_FN[kind](c, data, expect)
        except (TypeError, ValueError, KeyError, AttributeError) as e:  # malformed beyond the checks
            c.err("$", "could not be checked (%s)" % e.__class__.__name__)
            result = None
    if c.errors or result is None:
        errs = c.errors or ["$: invalid"]
        return False, errs, no_verdict(kind, "verdict file failed validation (%d error(s))" % len(errs), expect)
    return True, [], result


def validate_file(kind, path, expect=None, root=None, untrusted=()):
    """Read and validate a verdict file. A missing or unreadable file is a no-verdict block."""
    if kind not in KINDS:
        raise ValueError("unknown verdict kind")
    try:
        size = os.path.getsize(path)
    except OSError:
        return False, ["file: missing"], no_verdict(kind, "verdict file missing", expect)
    if size > MAX_FILE_BYTES:
        return False, ["file: larger than %d bytes" % MAX_FILE_BYTES], \
            no_verdict(kind, "verdict file too large", expect)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f, object_pairs_hook=_pairs, parse_constant=_no_constant)
    except _DuplicateKey:
        return False, ["file: duplicate key"], no_verdict(kind, "verdict file is not valid JSON", expect)
    except (OSError, ValueError, UnicodeDecodeError):
        return False, ["file: not valid JSON"], no_verdict(kind, "verdict file is not valid JSON", expect)
    return validate(kind, data, expect, root, untrusted)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="verdict.py", description="Validate a control verdict file.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("validate")
    p.add_argument("kind", choices=KINDS)
    p.add_argument("file")
    p.add_argument("--pr", type=int)
    p.add_argument("--head-sha")
    p.add_argument("--week")
    p.add_argument("--bundle", help="review bundle; its inputs/untrusted/ files are not to be quoted")
    p.add_argument("--untrusted-dir", help="a directory of untrusted .txt files not to be quoted")
    p.add_argument("--out", help="write the normalized JSON here (default stdout)")
    p.add_argument("--no-fail", action="store_true", help="exit 0 even when the file is invalid")
    args = ap.parse_args(argv)
    if args.cmd != "validate":
        ap.print_help(sys.stderr)
        return 2
    expect = {"pr": args.pr, "head_sha": args.head_sha, "week": args.week}
    corpus = []
    if args.bundle:
        corpus += untrusted_from_bundle(args.bundle)
    if args.untrusted_dir:
        corpus += untrusted_from_dir(args.untrusted_dir)
    ok, errors, normalized = validate_file(args.kind, args.file, expect, untrusted=corpus)
    text = json.dumps(normalized, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        d = os.path.dirname(os.path.abspath(args.out))
        if not os.path.isdir(d):
            os.makedirs(d)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    for e in errors[:50]:
        sys.stderr.write("verdict.py: %s\n" % e)
    if len(errors) > 50:
        sys.stderr.write("verdict.py: ... %d more\n" % (len(errors) - 50))
    sys.stderr.write("verdict.py: %s %s\n" % (args.kind, "valid" if ok else "INVALID (no-verdict block)"))
    return 0 if ok or args.no_fail else 1


if __name__ == "__main__":
    sys.exit(main())
