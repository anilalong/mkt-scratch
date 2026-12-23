"""Result card and brief parsing and validation. See docs/CONTRACTS.md sections 5 and 6.

A blind rerun of a brief (the /rerun skill) writes the card <brief_id>-r<n>, n from 1 to 99
without a leading zero. Its brief_id is the original brief, its action_hash is always none
(a rerun prepares no action), and with status done its sources may not name the earlier
result or third-party input (rerun_source_errors).

Third-party input (CONTRACTS.md section 6, items 6 and 7): a card with instruction_found yes
has tier T2 or T3, and a card whose sources cite a file under inputs/untrusted/ that has a .flag
beside it (read under root) says instruction_found yes. untrusted_sources() names the cited
files, so the hooks and the checks can copy their .flag files into the root they validate in.

The pack (lib.pack) gives the ids and folders: the brief id prefix (B for marketing, E for eng),
whether reruns exist, the routines of the run card ids, the extra card keys (eng: deploy, one of
none, site, api-then-site) and the root of cards/, actions/ and inputs/untrusted/. The constants
below are the marketing values; every function takes an optional pack and uses the active pack
without one.
"""

import hashlib
import os
import posixpath
import re

from . import miniyaml, pii, spec
from . import pack as _pack

__all__ = [
    "CARD_KEYS", "CARD_SECTIONS", "BRIEF_KEYS", "BRIEF_SECTIONS", "BRIEF_ID_RE", "CARD_ID_RE",
    "RERUN_CARD_ID_RE", "RERUN_MAX", "rerun_card_id", "split_rerun_card_id", "rerun_outputs_dir",
    "rerun_source_errors", "untrusted_sources", "INSTRUCTION_TIER_ERROR", "FLAGGED_SOURCE_ERROR",
    "split_front_matter", "sections", "validate_card", "validate_card_text", "validate_brief_text",
    "card_keys",
]

BRIEF_ID_RE = re.compile(r"^B-\d{4}w\d{2}-\d{2}$")
CARD_ID_RE = re.compile(r"^(B-\d{4}w\d{2}-\d{2}(-r[1-9][0-9]?)?|(sense|make|plan|review|retro|smoke)-\d{4}-\d{2}-\d{2})$")
RERUN_CARD_ID_RE = re.compile(r"^(B-[0-9]{4}w[0-9]{2}-[0-9]{2})-r([1-9][0-9]?)\Z")
RERUN_MAX = 99
_HEX64 = re.compile(r"^[0-9a-f]{64}$")

CARD_KEYS = [
    "brief_id", "agent", "tier", "confidence", "instruction_found",
    "first_run", "sources", "pii_scan", "status", "action_hash",
]
CARD_SECTIONS = [
    "brief_id", "status", "what_shipped", "metric_before_after", "confidence", "verdict",
    "claims_used", "sources_read", "instruction_found_in_input", "pii_touched", "cost",
    "gate_results", "risks", "learning", "memory_update", "next_action", "handoff_to",
]
BRIEF_KEYS = ["brief_id", "week", "bet", "owner", "reviewers", "hitl_tier", "deadline", "status", "friday_batch"]
BRIEF_SECTIONS = [
    "brief_id", "bottleneck_link", "hypothesis", "metric_target_mde", "audience", "canvas_version",
    "memory_inputs", "untrusted_inputs", "constraints", "deliverable", "definition_of_done",
    "kill_rule", "budget_cap", "hitl_tier", "owner_and_reviewer", "deadline", "dependencies",
]
_TIERS = {"T0", "T1", "T2", "T3"}


def card_keys(pack=None):
    """The front matter keys of a card: the ten contract keys, then the pack's extra keys."""
    return CARD_KEYS + sorted((pack or _pack.active()).card_keys)


def rerun_card_id(brief_id, n):
    """The card id of the n-th blind rerun of a brief: B-2026w43-01-r1. Raises ValueError."""
    if not BRIEF_ID_RE.match(str(brief_id)) or not isinstance(n, int) or not 1 <= n <= RERUN_MAX:
        raise ValueError("a rerun card id is <brief_id>-r<n> with n from 1 to %d" % RERUN_MAX)
    return "%s-r%d" % (brief_id, n)


def split_rerun_card_id(card_id, pack=None):
    """(brief_id, n) for a rerun card id, else None (always None for a pack without reruns)."""
    pk = pack or _pack.active()
    if pk.rerun_card_id_re is None:
        return None
    m = pk.rerun_card_id_re.match(str(card_id or ""))
    return (m.group(1), int(m.group(2))) if m else None


def rerun_outputs_dir(brief_id, n):
    """The folder a rerun writes its deliverable to: drafts/rerun/<brief_id>/r<n>/."""
    return "drafts/rerun/%s/r%d/" % (brief_id, n)


RERUN_SOURCES_ERROR = ("rerun card: sources name the earlier result or third-party input (cards/, actions/, "
                       "inputs/untrusted/, a URL, or drafts/ outside drafts/rerun/<brief_id>/r<n>/); a blind "
                       "rerun reads none of them, so the card's status must be failed")


def rerun_source_errors(sources, card_id):
    """Errors for a done rerun card whose sources name what a blind rerun must not read.

    Forbidden: any card but the rerun's own, actions/, inputs/untrusted/, URLs, and drafts/
    outside the rerun's own drafts/rerun/<brief_id>/r<n>/. Error text never quotes a source.
    """
    parts = split_rerun_card_id(card_id)
    if not parts:
        return []
    own_dir = rerun_outputs_dir(*parts).lower()
    own_card = "cards/%s.md" % card_id.lower()
    for raw in str(sources or "").split(","):
        item = raw.strip().strip("`").strip()
        if not item or item.lower() == "none":
            continue
        if "://" in item or item.lower().startswith("www."):
            return [RERUN_SOURCES_ERROR]
        p = posixpath.normpath(item.replace("\\", "/")).lower()
        while p.startswith("./"):
            p = p[2:]
        if p == own_card:
            continue
        if p.startswith("cards/") or p.startswith("actions/") or p.startswith("inputs/untrusted/") \
                or p in ("cards", "actions", "inputs/untrusted", "drafts"):
            return [RERUN_SOURCES_ERROR]
        if p.startswith("drafts/") and not (p + "/").startswith(own_dir):
            return [RERUN_SOURCES_ERROR]
    return []


INSTRUCTION_TIER_ERROR = ("instruction_found is yes, so the tier must be T2 or T3: a flagged input never "
                          "goes out at T0 or T1 (scripts/route.sh --instruction-found)")
FLAGGED_SOURCE_ERROR = ("a source under inputs/untrusted/ has a .flag file beside it, so instruction_found "
                        "must be yes (and the tier T2 or T3)")
_UNTRUSTED_IN_TEXT = re.compile(r"(?<![A-Za-z0-9_./-])(inputs/untrusted/[A-Za-z0-9._/-]+)")


def untrusted_sources(text, pack=None):
    """The files under inputs/untrusted/ a card cites in its front matter `sources` or its
    `## sources_read` section, normalised, without a .flag suffix, in order of first mention.
    Paths that leave inputs/untrusted/ after normalisation are dropped. (A pack with a root keeps
    the folder under it: eng/inputs/untrusted/.)"""
    pk = pack or _pack.active()
    folder = pk.path("inputs/untrusted/")
    rx = _UNTRUSTED_IN_TEXT if folder == "inputs/untrusted/" else re.compile(
        r"(?<![A-Za-z0-9_./-])(%s[A-Za-z0-9._/-]+)" % re.escape(folder))
    try:
        fm_text, body = split_front_matter(text)
        fm = miniyaml.loads(fm_text)
    except (ValueError, miniyaml.MiniYamlError):
        return []
    parts = [str(fm.get("sources") or "") if isinstance(fm, dict) else ""]
    parts.append(sections(body).get("sources_read", ""))
    out = []
    for part in parts:
        for m in rx.finditer(part.replace("\\", "/")):
            p = posixpath.normpath(m.group(1).rstrip("."))
            if p.endswith(".flag"):
                p = p[:-len(".flag")]
            if not p.startswith(folder) or p in out:
                continue
            out.append(p)
    return out


def split_front_matter(text):
    """Return (front_matter_text, body). Raises ValueError when there is no front matter."""
    if not text.startswith("---\n") and not text.startswith("---\r\n"):
        raise ValueError("missing front matter: the file must start with '---'")
    rest = text.split("\n", 1)[1]
    m = re.search(r"^---\s*$", rest, re.M)
    if not m:
        raise ValueError("unterminated front matter: no closing '---'")
    return rest[: m.start()], rest[m.end():].lstrip("\n")


def sections(body):
    """Map '## name' headings to their stripped content (up to the next '## ')."""
    out = {}
    current = None
    buf = []
    for line in body.splitlines():
        m = re.match(r"^##\s+(\S.*?)\s*$", line)
        if m and not line.startswith("###"):
            if current is not None:
                out[current] = "\n".join(buf).strip()
            current = m.group(1).strip().strip("`").lower()
            buf = []
        elif current is not None:
            buf.append(line)
    if current is not None:
        out[current] = "\n".join(buf).strip()
    return out


# miniyaml messages can quote a value or key from the file. Errors leave this
# module content-free: the line number and the kind of problem only.
_YAML_SCRUB = (
    (re.compile(r"unsupported value .*$"), "unsupported value (value withheld)"),
    (re.compile(r"duplicate key .*$"), "duplicate key (name withheld)"),
)
UNKNOWN_KEYS_ERROR = "unknown front matter keys (names withheld; only the ten contract keys are allowed)"


def _front_matter_error(e):
    text = str(e)
    for rx, repl in _YAML_SCRUB:
        text = rx.sub(repl, text)
    return "front matter: " + text


def _check_sections(found, required, errors):
    for name in required:
        if name not in found:
            errors.append(f"missing section '## {name}'")
        elif not found[name]:
            errors.append(f"empty section '## {name}' (write 'none' when there is nothing)")


def validate_card_text(text, card_id=None, root=None, pack=None):
    """Validate a result card. Returns a list of error strings (empty means valid).

    Error strings never contain card content.
    """
    pk = pack or _pack.active()
    keys = card_keys(pk)
    errors = []
    try:
        fm_text, body = split_front_matter(text)
        fm = miniyaml.loads(fm_text)
    except (ValueError, miniyaml.MiniYamlError) as e:
        return [_front_matter_error(e)]

    for k in keys:
        if k not in fm or not isinstance(fm[k], str) or fm[k].strip() == "":
            errors.append(f"front matter key '{k}' is missing or empty")
    extra = sorted(set(fm) - set(keys))
    if extra:
        errors.append(UNKNOWN_KEYS_ERROR if not pk.card_keys else
                      "unknown front matter keys (names withheld; only the contract keys and %s are allowed)"
                      % ", ".join(sorted(pk.card_keys)))
    if errors:
        return errors

    bid = fm["brief_id"]
    if bid != "none" and not pk.brief_id_re.match(bid):
        errors.append("brief_id must look like %s, or be 'none'" % pk.example_brief_id)
    rerun = split_rerun_card_id(card_id, pk) if card_id is not None else None
    if card_id is not None:
        if not pk.card_id_re.match(card_id):
            errors.append("card file name must be <brief_id>.md, <brief_id>-r<n>.md or <routine>-<YYYY-MM-DD>.md"
                          if pk.reruns else "card file name must be <brief_id>.md or <routine>-<YYYY-MM-DD>.md")
        elif rerun:
            if bid != rerun[0]:
                errors.append("a rerun card <brief_id>-r<n> carries the original brief's brief_id")
        elif bid != "none" and card_id != bid:
            errors.append("card file name does not match brief_id")
    try:
        known = set(spec.agent_ids(root, pk))
    except (OSError, ValueError):
        known = None
    if known is not None and fm["agent"] not in known:
        errors.append("agent is not an agent id from %s" % pk.spec_path)
    if fm["tier"] not in _TIERS:
        errors.append("tier must be T0, T1, T2 or T3")
    try:
        c = float(fm["confidence"])
        if not 0.0 <= c <= 1.0:
            raise ValueError
    except ValueError:
        errors.append("confidence must be a number from 0 to 1")
    for k in ("instruction_found", "first_run"):
        if fm[k] not in ("yes", "no"):
            errors.append(f"{k} must be yes or no")
    if fm["pii_scan"] not in ("clean", "failed"):
        errors.append("pii_scan must be clean or failed")
    if fm["status"] not in ("done", "failed", "no-brief", "duplicate"):
        errors.append("status must be done, failed, no-brief or duplicate")
    ah = fm["action_hash"]
    if ah != "none" and not _HEX64.match(ah):
        errors.append("action_hash must be 64 lowercase hex characters or none")
    for k, allowed in sorted(pk.card_keys.items()):
        if fm[k] not in allowed:
            errors.append("%s must be %s" % (k, " or ".join(allowed) if len(allowed) < 3 else
                                             ", ".join(allowed[:-1]) + " or " + allowed[-1]))

    if rerun:
        # A rerun prepares no action: a prepared call stays a draft under drafts/rerun/.
        if ah != "none":
            errors.append("a rerun card's action_hash is none: a rerun prepares no action under actions/")
        if fm["status"] == "done":
            errors.extend(rerun_source_errors(fm["sources"], card_id))
    elif root is not None and bid != "none":
        rel_action = pk.path("actions/%s.json" % bid)
        action = os.path.join(root, *rel_action.split("/"))
        if os.path.isfile(action):
            with open(action, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()
            if ah != digest:
                errors.append(f"action_hash does not match sha256 of {rel_action}")
        elif ah != "none":
            errors.append(f"action_hash is set but {rel_action} does not exist")

    if fm["instruction_found"] == "yes" and fm["tier"] in ("T0", "T1"):
        errors.append(INSTRUCTION_TIER_ERROR)
    if root is not None and fm["instruction_found"] == "no":
        for p in untrusted_sources(text, pk):
            if os.path.isfile(os.path.join(root, *(p + ".flag").split("/"))):
                errors.append(FLAGGED_SOURCE_ERROR)
                break

    if fm["status"] in ("done", "failed"):
        _check_sections(sections(body), CARD_SECTIONS, errors)

    findings = pii.scan(text)
    if findings:
        kinds = sorted({f["kind"] for f in findings})
        where = ", ".join(f"line {f['line']}" for f in findings[:5])
        errors.append(f"PII found ({', '.join(kinds)}) at {where}; keep raw PII in the source tool and use pseudonymized ids")
    if fm["pii_scan"] == "failed" and not findings:
        errors.append("pii_scan says failed; fix the card and set pii_scan: clean")
    return errors


def validate_card(path, root=None, pack=None):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    card_id = os.path.splitext(os.path.basename(path))[0]
    if pack is None:
        # The call as it was before packs, so a wrapper of validate_card_text (the injection drill's
        # broken rule, tests/phase2) keeps working.
        return validate_card_text(text, card_id=card_id, root=root)
    return validate_card_text(text, card_id=card_id, root=root, pack=pack)


def validate_brief_text(text, root=None, pack=None):
    pk = pack or _pack.active()
    errors = []
    try:
        fm_text, body = split_front_matter(text)
        fm = miniyaml.loads(fm_text)
    except (ValueError, miniyaml.MiniYamlError) as e:
        return [_front_matter_error(e)]
    for k in BRIEF_KEYS:
        if k not in fm or not isinstance(fm[k], str) or fm[k].strip() == "":
            errors.append(f"front matter key '{k}' is missing or empty")
    if errors:
        return errors
    if not pk.brief_id_re.match(fm["brief_id"]):
        errors.append("brief_id must look like %s" % pk.example_brief_id)
    if not re.match(r"^\d{4}-w\d{2}$", fm["week"]):
        errors.append("week must look like 2026-w43")
    if fm["hitl_tier"] not in _TIERS:
        errors.append("hitl_tier must be T0, T1, T2 or T3")
    if fm["status"] not in ("open", "done", "cancelled"):
        errors.append("status must be open, done or cancelled")
    if fm["friday_batch"] not in ("yes", "no"):
        errors.append("friday_batch must be yes or no")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", fm["deadline"]):
        errors.append("deadline must be YYYY-MM-DD")
    try:
        known = set(spec.agent_ids(root, pk))
        if fm["owner"] not in known:
            errors.append("owner is not an agent id from %s" % pk.spec_path)
        ctl = set(spec.control_ids(root, pk))
        for r in [x.strip() for x in fm["reviewers"].split(",") if x.strip() and x.strip() != "none"]:
            if r not in ctl:
                errors.append(f"reviewer '{r}' is not a control agent")
    except (OSError, ValueError):
        pass
    _check_sections(sections(body), BRIEF_SECTIONS, errors)
    if pii.scan(text):
        errors.append("PII found in the brief")
    return errors
