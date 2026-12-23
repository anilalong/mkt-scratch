#!/usr/bin/env python3
"""The control-plane switch: the repository variable MKT_CONTROL_ENABLED (docs/CONTRACTS.md 16.2).

The control plane is on only when MKT_CONTROL_ENABLED is exactly `true` (lowercase, nothing
around it). Unset, empty, `false`, `TRUE`, ` true` and every other value mean off.

GitHub's `==` in a workflow expression ignores case, so a job-level
`if: vars.MKT_CONTROL_ENABLED == 'true'` also lets `TRUE` through. That `if` only saves a
runner while the switch is off; the exact decision is this module's:

- control-check: precheck.py calls enabled() and, while off, posts failure "control plane not
  enabled yet" on agent pull requests and never asks for the model or the ledger.
- control-sweep, scorecard, heartbeat, control-premortem and trust: the first step of their
  first job runs `switch.py require`, which stops the job (exit 1) on any value other than
  exactly `true`, so nothing after it runs: no model, no App token.

    from control import switch
    switch.enabled()                      # True only for exactly "true"

Required logins. A variable that names a GitHub account has no default: MKT_BOT_LOGIN (the
machine account the routines act as) once fell back to the design's placeholder name, which is
a real account owned by someone else, so a forgotten variable trusted a stranger.
require_login() returns the login or raises LoginError (a ValueError) when the variable is
unset, empty or not a GitHub user login; the scripts that read MKT_BOT_LOGIN (ledger_check.py,
trust_apply.py, sweep_scan.py, heartbeat.py) fail closed through it, and the workflows that pass
it run `switch.py require-var MKT_BOT_LOGIN` right after the switch step.

    switch.require_login("MKT_BOT_LOGIN")   # the login, or LoginError naming the variable
    switch.valid_login("anilalong-mkt-bot") # True

A GitHub user login: letters, digits and single hyphens, no hyphen at either end, at most 39
characters (docs.github.com, "Username considerations for external authentication", checked
2026-10-19, states it for managed users; that personal accounts follow it is unverified, and an
old login GitHub accepted before the rule is refused). Surrounding white space is ignored; an
App's `<slug>[bot]` login is not a user login.

CLI:

    switch.py require [--owner]   exit 0 when on; exit 1 with one ::error:: line when off, or
                                  (with --owner) when MKT_OWNER_LOGIN is empty while on
    switch.py require-var NAME    exit 0 when the variable NAME holds a GitHub user login; exit 1
                                  with one ::error:: line when it is unset, empty or not a login;
                                  exit 2 when NAME is not a variable name
    switch.py status              prints on or off, writes enabled=true|false to GITHUB_OUTPUT

The value itself is never printed: a variable could hold a workflow command.
"""

import os
import re
import sys

__all__ = ["VARIABLE", "ON", "OFF_NOTE", "BOT_VARIABLE", "LoginError", "enabled", "valid_login", "login_problem",
           "login_message", "require_login", "main"]

VARIABLE = "MKT_CONTROL_ENABLED"
ON = "true"
OFF_NOTE = "control plane not enabled yet"
RUNBOOK = "runbooks/phase1.md, week 2"
# The machine account's login (CONTRACTS.md 16.2): required, no default.
BOT_VARIABLE = "MKT_BOT_LOGIN"
LOGIN_RUNBOOK = "runbooks/day0.md step 2, runbooks/phase1.md week 2 step 2"
MISSING = "missing"
INVALID = "invalid"
# A GitHub user login: alphanumerics and single inner hyphens, 1 to 39 characters.
_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}\Z")
_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}\Z")


class LoginError(ValueError):
    """A required login variable is unset, empty or not a GitHub user login. The message names
    the variable, never its value."""

    def __init__(self, name, problem):
        self.name = name
        self.problem = problem
        ValueError.__init__(self, login_message(name, problem))


def enabled(environ=None):
    """True only when MKT_CONTROL_ENABLED is exactly 'true'."""
    env = os.environ if environ is None else environ
    return env.get(VARIABLE) == ON


def valid_login(value):
    """True when value is a GitHub user login (no white space around it)."""
    return isinstance(value, str) and bool(_LOGIN.match(value))


def login_problem(name, environ=None):
    """None when the variable holds a GitHub user login, else MISSING (unset, empty or white
    space) or INVALID."""
    env = os.environ if environ is None else environ
    value = (env.get(name) or "").strip()
    if not value:
        return MISSING
    if not valid_login(value):
        return INVALID
    return None


def login_message(name, problem):
    """One line naming the variable and the problem, never the value."""
    if problem == MISSING:
        return ("%s is not set; it has no default: set the repository variable to the GitHub login it names "
                "(%s)" % (name, LOGIN_RUNBOOK))
    return ("%s is not a GitHub login (letters, digits and single hyphens, no hyphen at either end, at most 39 "
            "characters; %s)" % (name, LOGIN_RUNBOOK))


def require_login(name, environ=None):
    """The login the variable holds, stripped. Raises LoginError when it is unset, empty or not a
    GitHub user login: the caller fails closed, it never falls back to a default."""
    problem = login_problem(name, environ)
    if problem:
        raise LoginError(name, problem)
    env = os.environ if environ is None else environ
    return (env.get(name) or "").strip()


def _set_output(key, value):
    path = os.environ.get("GITHUB_OUTPUT", "")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s=%s\n" % (key, value))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="switch.py", description="The control-plane switch MKT_CONTROL_ENABLED.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("require", help="exit 1 unless the control plane is on")
    p.add_argument("--owner", action="store_true", help="also require MKT_OWNER_LOGIN")
    p = sub.add_parser("require-var", help="exit 1 unless the variable NAME holds a GitHub user login")
    p.add_argument("name", metavar="NAME", help="the variable, such as %s" % BOT_VARIABLE)
    sub.add_parser("status", help="print on or off and set the step output enabled")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.print_help(sys.stderr)
        return 2
    if args.cmd == "require-var":
        return _require_var(args.name)
    on = enabled()
    if args.cmd == "status":
        print("control plane: %s" % ("on" if on else "off"))
        _set_output("enabled", "true" if on else "false")
        return 0
    if not on:
        print("::error title=control plane off::%s (%s is not exactly true; %s); nothing ran"
              % (OFF_NOTE, VARIABLE, RUNBOOK))
        return 1
    if args.owner and not os.environ.get("MKT_OWNER_LOGIN", "").strip():
        print("::error title=MKT_OWNER_LOGIN missing::%s is true but MKT_OWNER_LOGIN is not set (%s)"
              % (VARIABLE, RUNBOOK))
        return 1
    print("control plane: on")
    return 0


def _require_var(name):
    if not _NAME.match(name or ""):
        sys.stderr.write("switch.py: require-var takes a variable name such as %s\n" % BOT_VARIABLE)
        return 2
    problem = login_problem(name)
    if problem:
        print("::error title=%s %s::%s; nothing ran" % (name, problem, login_message(name, problem)))
        return 1
    print("%s: set (a GitHub login)" % name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
