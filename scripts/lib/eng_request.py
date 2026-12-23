"""The request from marketing to engineering: drafts/eng-requests/<brief_id>.md (docs/CONTRACTS.md
section 3.1; build plan E3, plans/build/engineering.md section 4.1).

A marketing agent whose work needs a code change on the product site writes this file in its normal
T2 pull request. Your merge approves the request; the owner app then sends it to the code
repository as an issue. The request is data for engineering, never an instruction to it.

validate_request_text(text, brief_id, root=None, pack=None) returns a list of errors; an empty list
means the request is valid. Errors name keys, sections and rules only, never the file's text.

Front matter (flat `key: value`, as in briefs), every key required, no other key:

    request_id        R-<brief_id>
    from_brief        the marketing brief id; it is the file name
    from_agent        an agent id of the spec (the brief's owner; protected-paths checks that)
    kind              tracking, page, seo, copy, speed, rtl, variant or fix
    pages             none, or a comma list of site paths that start with /
    languages         all, or a comma list of language codes (en, ar, pt-BR)
    metric            the metric line of the brief, one line
    needs_api_deploy  yes, no or unknown
    deadline          YYYY-MM-DD
    copy_source       none, or a path under drafts/ that exists (with a root)

Sections, in this order, none empty: goal, user_visible_change, acceptance (numbered checks that
a test can confirm: at least one line "1. ..."), events (names and values, or none), copy, constraints,
links (it names briefs/<brief_id>.md and cards/<brief_id>.md). The whole file passes the PII scan.

Standard library only.
"""

import datetime
import os
import posixpath
import re

from . import miniyaml, pii, spec
from . import pack as _pack
from .cards import sections, split_front_matter

__all__ = ["FOLDER", "KEYS", "SECTIONS", "KINDS", "MAX_CHARS", "request_path", "path_brief_id",
           "validate_request_text", "validate_request"]

FOLDER = "drafts/eng-requests"
KEYS = ("request_id", "from_brief", "from_agent", "kind", "pages", "languages", "metric", "needs_api_deploy",
        "deadline", "copy_source")
SECTIONS = ("goal", "user_visible_change", "acceptance", "events", "copy", "constraints", "links")
KINDS = ("tracking", "page", "seo", "copy", "speed", "rtl", "variant", "fix")
DEPLOY = ("yes", "no", "unknown")
# The issue body that carries the request holds at most 65,536 characters; the request stays well
# under it, with room for the links the owner app adds.
MAX_CHARS = 20000
MAX_ITEMS = 50

_SITE_PATH = re.compile(r"^/[A-Za-z0-9._~%/-]{0,199}\Z")
_LANGUAGE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})?\Z")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
_NUMBERED = re.compile(r"(?m)^\s*\d{1,3}\.\s+\S")
_DRAFT = re.compile(r"^drafts/[A-Za-z0-9._/-]{1,200}\Z")


def request_path(brief_id, pack=None):
    """drafts/eng-requests/<brief_id>.md under the pack's root."""
    return (pack or _pack.active()).path("%s/%s.md" % (FOLDER, brief_id))


def path_brief_id(path, pack=None):
    """The brief id a request path names, or None when the path is not drafts/eng-requests/<brief_id>.md."""
    pk = pack or _pack.active()
    folder = pk.path(FOLDER) + "/"
    if not isinstance(path, str) or not path.startswith(folder) or not path.endswith(".md"):
        return None
    stem = path[len(folder):-3]
    return stem if pk.brief_id_re.match(stem) else None


def _list(value):
    return [v.strip() for v in value.split(",")]


def validate_request_text(text, brief_id, root=None, pack=None):
    """The errors of one request for brief_id (the file name's id). root: a folder that holds the
    repository's files (the working tree or the head commit's files) for the copy_source and agent
    checks; None skips the copy_source file check."""
    pk = pack or _pack.active()
    errors = []
    if not isinstance(text, str):
        return ["the request is not text"]
    if len(text) > MAX_CHARS:
        errors.append("the request is longer than %d characters" % MAX_CHARS)
    try:
        fm_text, body = split_front_matter(text)
        fm = miniyaml.loads(fm_text)
    except (ValueError, miniyaml.MiniYamlError):
        return errors + ["the front matter does not parse (flat key: value lines between --- lines)"]
    if not isinstance(fm, dict):
        return errors + ["the front matter does not parse (flat key: value lines between --- lines)"]
    extra = [k for k in fm if k not in KEYS]
    if extra:
        errors.append("unknown front matter keys (names withheld; only the request keys are allowed)")
    for k in KEYS:
        if not isinstance(fm.get(k), str) or not fm.get(k).strip():
            errors.append("front matter key '%s' is missing or empty" % k)
    if errors:
        return errors
    v = dict((k, fm[k].strip()) for k in KEYS)

    if not pk.brief_id_re.match(brief_id or ""):
        errors.append("the file name is not <brief_id>.md")
    if v["from_brief"] != brief_id:
        errors.append("from_brief must be the brief id of the file name")
    if v["request_id"] != "R-" + v["from_brief"]:
        errors.append("request_id must be R-<from_brief>")
    try:
        if v["from_agent"] not in set(spec.agent_ids(root, pk)):
            errors.append("from_agent is not an agent id from %s" % pk.spec_path)
    except (OSError, ValueError):
        errors.append("from_agent cannot be checked: %s cannot be read" % pk.spec_path)
    if v["kind"] not in KINDS:
        errors.append("kind must be one of %s" % ", ".join(KINDS))
    if v["pages"] != "none":
        pages = _list(v["pages"])
        if len(pages) > MAX_ITEMS:
            errors.append("pages lists more than %d paths" % MAX_ITEMS)
        if any(not _SITE_PATH.match(p) or ".." in p.split("/") or "//" in p for p in pages):
            errors.append("pages must be none or a comma list of site paths that start with /")
        elif len(set(pages)) != len(pages):
            errors.append("pages names a path twice")
    if v["languages"] != "all":
        langs = _list(v["languages"])
        if len(langs) > MAX_ITEMS or any(not _LANGUAGE.match(code) for code in langs):
            errors.append("languages must be all or a comma list of language codes such as en, ar, pt-BR")
        elif len(set(langs)) != len(langs):
            errors.append("languages names a code twice")
    if "\n" in fm["metric"] or len(v["metric"]) > 300:
        errors.append("metric must be one line of at most 300 characters")
    if v["needs_api_deploy"] not in DEPLOY:
        errors.append("needs_api_deploy must be yes, no or unknown")
    if not _DATE.match(v["deadline"]):
        errors.append("deadline must be YYYY-MM-DD")
    else:
        try:
            datetime.date(int(v["deadline"][:4]), int(v["deadline"][5:7]), int(v["deadline"][8:10]))
        except ValueError:
            errors.append("deadline is not a real date")
    if v["copy_source"] != "none":
        src = v["copy_source"]
        norm = posixpath.normpath(src)
        if not _DRAFT.match(src) or norm != src or norm.startswith("../") or src.startswith(pk.path(FOLDER) + "/"):
            errors.append("copy_source must be none or a path under drafts/ (not a request)")
        elif root is not None and not os.path.isfile(os.path.join(root, *src.split("/"))):
            errors.append("copy_source names a file that does not exist")

    found = sections(body)
    order = [name for name in found if name in SECTIONS]
    for name in SECTIONS:
        if name not in found:
            errors.append("missing section '## %s'" % name)
        elif not found[name]:
            errors.append("empty section '## %s' (write 'none' when there is nothing)" % name)
    if all(name in found for name in SECTIONS) and order != list(SECTIONS):
        errors.append("the sections are not in the order %s" % ", ".join(SECTIONS))
    if any(name not in SECTIONS for name in found):
        errors.append("unknown sections (names withheld; only the request sections are allowed)")
    if found.get("acceptance") and not _NUMBERED.search(found["acceptance"]):
        errors.append("acceptance must hold numbered checks (1. ...) that a test can confirm")
    links = found.get("links") or ""
    for need in (pk.path("briefs/%s.md" % brief_id), pk.path("cards/%s.md" % brief_id)):
        if found.get("links") and need not in links:
            errors.append("links must name %s" % need.replace(brief_id, "<brief_id>"))
    if pii.scan(text):
        errors.append("the request fails the PII scan: pseudonymized ids only")
    return errors


def validate_request(path, root=None, pack=None):
    """Validate a request file. root: where copy_source is looked for (default: the repository)."""
    pk = pack or _pack.active()
    rel = path.replace(os.sep, "/")
    if root is not None:
        rel_root = os.path.relpath(os.path.abspath(path), os.path.abspath(root)).replace(os.sep, "/")
        if not rel_root.startswith(".."):
            rel = rel_root
    bid = path_brief_id(rel, pk)
    if bid is None:
        return ["the path must be %s/<brief_id>.md" % pk.path(FOLDER)]
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return ["the file cannot be read as UTF-8 text"]
    return validate_request_text(text, bid, root=root, pack=pk)
