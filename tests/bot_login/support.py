"""Shared values for the MKT_BOT_LOGIN tests: the unset, empty, malformed and valid cases."""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
CONTROL = os.path.join(SCRIPTS, "control")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

VAR = "MKT_BOT_LOGIN"
BOT = "anilalong-mkt-bot"          # the owner's machine account (the real value on Day 0)
OWNER = "owner-login"
# A malformed value that would be a workflow command if a script printed it; the marker must
# never appear in any output.
MARKER = "planted-7c1e"
PLANTED = "::warning::" + MARKER

UNSET = None
MISSING = ("", "   ", "\t\n")
MALFORMED = (
    "not a login",            # white space inside
    "-leading",               # hyphen first
    "trailing-",              # hyphen last
    "two--hyphens",           # two hyphens in a row
    "a" * 40,                 # longer than 39 characters
    "mkt-control[bot]",       # an App's bot login, not a user
    "under_score",            # no underscore in a user login
    "bot\nname",              # a line break
    PLANTED,                  # a workflow command
)
VALID = (BOT, "A1", "x", "a" * 39, "Mixed-Case-9", " %s " % BOT)

# Names that steer the scripts under test; cleared so the developer's shell cannot leak in.
_CLEAR = ("ROLE", "CLAUDE_CODE_REMOTE", "CLAUDECODE", "GITHUB_ACTIONS", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY",
          "GITHUB_REPOSITORY", "GH_TOKEN", "GITHUB_TOKEN", "GH_BIN", "MKT_REPO_SLUG", "MKT_CONTROL_ENABLED",
          "MKT_OWNER_LOGIN", "MKT_BOT_LOGIN", "MKT_CONTROL_BOT_LOGIN", "MKT_TZ", "MKT_HOOK_TEST", "NOW_DATE",
          "EVENT_ACTION", "PR_NUMBER", "PR_MERGED", "MODE", "HEAD_SHA", "HEAD_REF", "MERGE_SHA",
          "MKT_GUARDRAILS_MODE", "HEARTBEAT_SCHEDULE", "MKT_GUARDRAILS_15MIN")


def clean_env(base=None, **extra):
    env = dict(os.environ if base is None else base)
    for k in _CLEAR:
        env.pop(k, None)
    env.update(extra)
    return env


def with_bot(env, value):
    """env with MKT_BOT_LOGIN set to value, or removed when value is None."""
    env = dict(env)
    if value is None:
        env.pop(VAR, None)
    else:
        env[VAR] = value
    return env


def cases():
    """(label, value, valid) for every case: unset, empty, malformed and valid."""
    out = [("unset", UNSET, False)]
    out += [("empty %r" % v, v, False) for v in MISSING]
    out += [("malformed %r" % v, v, False) for v in MALFORMED]
    out += [("valid %r" % v, v, True) for v in VALID]
    return out


def bad_cases():
    return [(label, value) for label, value, ok in cases() if not ok]
