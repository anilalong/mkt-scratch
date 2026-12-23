"""Audit lines for tool calls. See docs/CONTRACTS.md section 9.

One TSV line per tool call, appended to ledger/audit/<YYYY-MM-DD>/<session_id>.tsv
(UTC date; under the pack's root, eng/ledger/audit/ for eng):

    <ISO-8601 UTC time>\t<session_id>\t<agent_type or main>\t<tool_name>\t<sha256 of tool_input>\t<allow | fail | deny:<rule>>

allow: PostToolUse (the call ran and succeeded). fail: PostToolUseFailure (the call
started and then failed). deny:<rule>: PreToolUse denied it. No tool input, output
or file content ever enters the line: the input is reduced to the sha256 of its
canonical JSON. A write failure never raises.
"""

import hashlib
import json
import os
import re
import time

from . import pack as _pack

__all__ = [
    "sanitize_session", "sanitize_name", "decision", "input_hash",
    "format_line", "audit_path", "append",
]

_SESSION_BAD = re.compile(r"[^A-Za-z0-9_-]")
_NAME_BAD = re.compile(r"[^A-Za-z0-9_.:-]")
_RULE_BAD = re.compile(r"[^a-z0-9_.:-]")


def sanitize_session(session_id):
    """Session id reduced to [A-Za-z0-9_-], at most 128 characters; 'unknown' when empty."""
    s = session_id if isinstance(session_id, str) else ""
    s = _SESSION_BAD.sub("_", s)[:128]
    return s or "unknown"


def sanitize_name(value, default):
    """Agent type or tool name reduced to [A-Za-z0-9_.:-], at most 128 characters."""
    s = value if isinstance(value, str) else ""
    s = _NAME_BAD.sub("_", s)[:128]
    return s or default


def decision(value):
    """'allow', 'fail', or 'deny:<rule>' with the rule reduced to [a-z0-9_.:-]."""
    if value in ("allow", "fail"):
        return value
    v = value if isinstance(value, str) else ""
    rule = v[5:] if v.startswith("deny:") else v
    rule = _RULE_BAD.sub("-", rule.lower())[:64] or "unknown"
    return "deny:" + rule


def input_hash(tool_input):
    """sha256 of json.dumps(tool_input, sort_keys=True, separators=(',', ':'), ensure_ascii=False)."""
    text = json.dumps(tool_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def format_line(now, session_id, agent_type, tool_name, tool_input, decision_value):
    """The audit line, newline included. Exactly six tab-separated fields."""
    fields = [
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        sanitize_session(session_id),
        sanitize_name(agent_type, "main"),
        sanitize_name(tool_name, "unknown"),
        input_hash(tool_input),
        decision(decision_value),
    ]
    return "\t".join(fields) + "\n"


def audit_path(root, session_id, now, audit_dir=None, pack=None):
    base = audit_dir or (pack or _pack.active()).local(root, "ledger/audit")
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    return os.path.join(base, day, sanitize_session(session_id) + ".tsv")


def _inside(path, base):
    rp = os.path.realpath(path)
    rb = os.path.realpath(base)
    return rp == rb or rp.startswith(rb.rstrip(os.sep) + os.sep)


def append(root, session_id, agent_type, tool_name, tool_input, decision_value,
           now=None, audit_dir=None, pack=None):
    """Append one audit line. Returns True on success, False on any failure. Never raises."""
    try:
        now = time.time() if now is None else float(now)
        path = audit_path(root, session_id, now, audit_dir, pack)
        day_dir = os.path.dirname(path)
        os.makedirs(day_dir, exist_ok=True)
        # The default audit directory sits on a doer-writable path; never follow
        # a symlink out of the repository.
        if audit_dir is None and not _inside(day_dir, root):
            return False
        line = format_line(now, session_id, agent_type, tool_name, tool_input, decision_value)
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags, 0o644)
        try:
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)
        return True
    except Exception:  # noqa: BLE001 - an audit failure must never break a hook
        return False
