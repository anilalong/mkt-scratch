"""Kill switch: control/kill.yaml on the control-state branch. See docs/CONTRACTS.md section 7.

Production source:

    gh api repos/<slug>/contents/control/kill.yaml?ref=control-state -H "Accept: application/vnd.github.raw"

with a 10-second timeout and a 60-second cache in <state dir>/kill-<sha1 of slug>.json.
Tests read a local file instead (MKT_KILL_FILE; the hook decides when that is allowed).
Any failure raises KillUnreadable, and the hook denies the call (fail closed).
"""

import hashlib
import json
import os
import subprocess

from . import miniyaml
from . import pack as _pack

__all__ = [
    "SCOPES", "CACHE_SECONDS", "FETCH_TIMEOUT", "MAIN_SESSION_ROLES", "KillUnreadable",
    "parse", "main_session_roles", "callers", "matches", "first_match", "cache_path", "fetch_gh", "load_rows",
]

SCOPES = ("all", "pod", "lane", "channel", "agent")

# The roles the main session plays: Make (chief_of_staff), Sense (head_analytics),
# Retro and /plan (cmo), per .claude/skills/make/SKILL.md and plan/SKILL.md. The main
# session sends no agent_type, so a call without one is treated as a call by each of
# these roles. Over-matching fails closed, which is right for a kill switch.
# This is the marketing pack's kill_roles; the functions below read the active pack's
# (eng: eng_lead), and lib.pack refuses a pack whose kill_roles lack a routine's main role.
MAIN_SESSION_ROLES = ("chief_of_staff", "head_analytics", "cmo")
CACHE_SECONDS = 60
FETCH_TIMEOUT = 10


class KillUnreadable(Exception):
    """The kill file could not be fetched or parsed. The caller must deny."""


def _str(row, key):
    v = row.get(key, "")
    if not isinstance(v, str):
        raise KillUnreadable("row field '%s' must be a single value" % key)
    return v.strip()


def parse(text):
    """Return the normalized rows. Raises KillUnreadable on anything malformed.

    An empty file (or one holding only comments) means nothing is killed, the same
    as 'rows: []'.
    """
    if not isinstance(text, str):
        raise KillUnreadable("kill.yaml is not text")
    try:
        data = miniyaml.loads(text)
    except miniyaml.MiniYamlError as e:
        raise KillUnreadable("kill.yaml does not parse: %s" % e)
    if data == {}:
        return []
    if "rows" not in data:
        raise KillUnreadable("kill.yaml has no 'rows' key")
    rows = data["rows"]
    if not isinstance(rows, list):
        raise KillUnreadable("'rows' must be a list ('rows: []' when empty)")
    out = []
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise KillUnreadable("row %d is not a map" % n)
        scope = _str(row, "scope")
        if scope not in SCOPES:
            raise KillUnreadable("row %d has an unknown scope" % n)
        target = _str(row, "target")
        if scope in ("agent", "pod") and not target:
            raise KillUnreadable("row %d (%s) has no target" % (n, scope))
        agents = [a.strip() for a in _str(row, "agents").split(",") if a.strip()]
        out.append({
            "scope": scope,
            "target": target,
            "agents": agents,
            "reason": _str(row, "reason"),
        })
    return out


def main_session_roles(pack=None):
    """The roles a call without agent_type is matched as: the pack's kill_roles."""
    return tuple((pack or _pack.active()).kill_roles)


def callers(agent_type, roles=None):
    """The agent ids a call is made as: agent_type, or every main-session role when it is absent."""
    if isinstance(agent_type, str) and agent_type:
        return [agent_type]
    return list(main_session_roles() if roles is None else roles)


def matches(row, agent_type, pod_of, roles=None):
    """True when the row covers a call by agent_type (None means the main session).

    pod_of(agent_id) returns the agent's pod or None. A call without agent_type is
    made by the main session, which plays chief_of_staff, head_analytics or cmo (the
    pack's kill_roles, or roles when given); a row that covers any of them covers the call.
    """
    scope = row.get("scope")
    if scope == "all":
        return True
    who = callers(agent_type, roles)
    if scope == "agent":
        target = row.get("target")
        return bool(target) and target in who
    if scope == "pod":
        target = row.get("target")
        return bool(target) and any(pod_of(a) == target for a in who)
    if scope in ("lane", "channel"):
        agents = row.get("agents") or []
        if not agents:
            return True  # release 1 has no lane map: an empty list covers every call
        return any(a in agents for a in who)
    return True  # unknown scope: fail closed


def first_match(rows, agent_type, pod_of, roles=None):
    for row in rows:
        if matches(row, agent_type, pod_of, roles):
            return row
    return None


def cache_path(state_dir, slug):
    return os.path.join(state_dir, "kill-%s.json" % hashlib.sha1(slug.encode("utf-8")).hexdigest())


def fetch_gh(slug, timeout=FETCH_TIMEOUT):
    """Return the raw text of control/kill.yaml on control-state. Raises KillUnreadable."""
    cmd = [
        "gh", "api",
        "repos/%s/contents/control/kill.yaml?ref=control-state" % slug,
        "-H", "Accept: application/vnd.github.raw",
    ]
    try:
        p = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise KillUnreadable("gh api timed out after %d seconds" % timeout)
    except OSError as e:
        raise KillUnreadable("gh could not run (%s)" % e.__class__.__name__)
    if p.returncode != 0:
        raise KillUnreadable("gh api exited with status %d" % p.returncode)
    try:
        return p.stdout.decode("utf-8")
    except UnicodeDecodeError:
        raise KillUnreadable("kill.yaml is not UTF-8")


def _read_file(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise KillUnreadable("kill file cannot be read (%s)" % e.__class__.__name__)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise KillUnreadable("kill file is not UTF-8")


def _read_cache(path, source, key, now):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("source") != source or data.get("key") != key:
            return None
        age = now - float(data["fetched_at"])
        if not 0 <= age < CACHE_SECONDS:
            return None
        rows = data["rows"]
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            return None
        return rows
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _write_cache(path, record):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(record, f)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def load_rows(slug, state_dir, now, kill_file=None, fetch=None):
    """Return the kill rows, from the cache when it is under 60 seconds old.

    slug: owner/repo (required for the production source).
    kill_file: a local file to read instead of GitHub (tests only).
    fetch: optional replacement for fetch_gh (unit tests).
    Raises KillUnreadable on any failure; a failed fetch never falls back to a stale cache.
    """
    if kill_file:
        source = "file:" + os.path.abspath(kill_file)
        key = slug or source
    else:
        if not slug:
            raise KillUnreadable("the repository slug is unknown, so kill.yaml cannot be read")
        source = "gh"
        key = slug
    path = cache_path(state_dir, key) if state_dir else None
    if path:
        cached = _read_cache(path, source, key, now)
        if cached is not None:
            return cached
    if kill_file:
        text = _read_file(kill_file)
    else:
        text = (fetch or fetch_gh)(slug)
    rows = parse(text)
    if path:
        _write_cache(path, {"source": source, "key": key, "fetched_at": now, "rows": rows})
    return rows
