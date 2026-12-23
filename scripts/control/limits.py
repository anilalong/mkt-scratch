#!/usr/bin/env python3
"""Model limits of the four control model jobs, from repository variables (docs/CONTRACTS.md 16.2).

Each model job has three variables, read here and nowhere else:

    MKT_<JOB>_MAX_TURNS          whole number                  claude --max-turns
    MKT_<JOB>_MAX_BUDGET_USD     amount, at most 2 decimals    claude --max-budget-usd
    MKT_<JOB>_TIMEOUT_MINUTES    whole number of minutes       run_model.sh stops the run

<JOB> is CHECK (control-check review), PREMORTEM (control-premortem review), SWEEP
(control-sweep review) or SCORECARD (scorecard score). Unset or empty means the default
below (the values before the variables existed). A value that is not a plain positive number
of the right kind falls back to the default; a value above the hard ceiling is clamped to it.
Each fallback and each clamp prints one ::warning:: line that names the variable, never its
value (a variable could hold a workflow command).

Hard ceilings: 60 turns, 5.00 USD, 45 minutes. scripts/control/run_model.sh refuses anything
above them as well, so a workflow edit that skips this script still cannot raise them. The
model jobs' timeout-minutes is 55: the 45-minute ceiling plus 10 minutes for setup and the
artifact upload.

The no-model job before each model job runs `limits.py <job>` and passes the step outputs on
as job outputs; the model job hands them to .github/actions/control-model as inputs. No value
is ever interpolated into a run line.

    from control import limits
    values, warnings = limits.resolve("check", os.environ)
    # {"max_turns": 40, "max_budget_usd": "2.00", "timeout_minutes": 20, "timeout_seconds": 1200}

CLI:

    limits.py <check|premortem|sweep|scorecard>
        prints one line with the resolved values and writes max_turns, max_budget_usd,
        timeout_minutes and timeout_seconds to GITHUB_OUTPUT. Exit 0; 2 for an unknown job.
"""

import decimal
import os
import re
import sys

__all__ = ["JOBS", "DEFAULTS", "CEILINGS", "variable_names", "resolve", "main"]

JOBS = ("check", "premortem", "sweep", "scorecard")

# Today's values, the defaults when a variable is unset (turns, budget USD, timeout minutes).
DEFAULTS = {
    "check": {"max_turns": 40, "max_budget_usd": "2.00", "timeout_minutes": 20},
    "premortem": {"max_turns": 20, "max_budget_usd": "1.00", "timeout_minutes": 15},
    "sweep": {"max_turns": 40, "max_budget_usd": "3.00", "timeout_minutes": 30},
    "scorecard": {"max_turns": 40, "max_budget_usd": "3.00", "timeout_minutes": 30},
}
CEILINGS = {"max_turns": 60, "max_budget_usd": "5.00", "timeout_minutes": 45}
# The model jobs' timeout-minutes: the timeout ceiling plus setup and upload.
JOB_TIMEOUT_MINUTES = 55

_SUFFIX = {"max_turns": "MAX_TURNS", "max_budget_usd": "MAX_BUDGET_USD", "timeout_minutes": "TIMEOUT_MINUTES"}
_WHOLE = re.compile(r"^[0-9]{1,6}\Z")
_AMOUNT = re.compile(r"^[0-9]{1,6}(?:\.[0-9]{1,2})?\Z")
_CENT = decimal.Decimal("0.01")


def variable_names(job):
    """{"max_turns": "MKT_CHECK_MAX_TURNS", ...} for a job."""
    if job not in JOBS:
        raise ValueError("unknown job %r" % job)
    return {k: "MKT_%s_%s" % (job.upper(), s) for k, s in _SUFFIX.items()}


def _whole(raw, name, default, ceiling, warnings):
    if raw == "":
        return default
    if not _WHOLE.match(raw) or int(raw) < 1:
        warnings.append("%s is not a whole number of at least 1; using the default %d" % (name, default))
        return default
    if int(raw) > ceiling:
        warnings.append("%s is above the ceiling; using %d" % (name, ceiling))
        return ceiling
    return int(raw)


def _amount(raw, name, default, ceiling, warnings):
    if raw == "":
        return default
    if not _AMOUNT.match(raw) or decimal.Decimal(raw) < _CENT:
        warnings.append("%s is not an amount of at least 0.01 USD with at most 2 decimals; using the "
                        "default %s" % (name, default))
        return default
    value = decimal.Decimal(raw).quantize(_CENT)
    if value > decimal.Decimal(ceiling):
        warnings.append("%s is above the ceiling; using %s" % (name, ceiling))
        return ceiling
    return str(value)


def resolve(job, environ=None):
    """(values, warnings) for a job. values: max_turns (int), max_budget_usd (str, 2 decimals),
    timeout_minutes (int), timeout_seconds (int). Never raises on a bad value."""
    env = os.environ if environ is None else environ
    names = variable_names(job)
    d = DEFAULTS[job]
    warnings = []

    def raw(key):
        return (env.get(names[key]) or "").strip()

    turns = _whole(raw("max_turns"), names["max_turns"], d["max_turns"], CEILINGS["max_turns"], warnings)
    budget = _amount(raw("max_budget_usd"), names["max_budget_usd"], d["max_budget_usd"],
                     CEILINGS["max_budget_usd"], warnings)
    minutes = _whole(raw("timeout_minutes"), names["timeout_minutes"], d["timeout_minutes"],
                     CEILINGS["timeout_minutes"], warnings)
    return {"max_turns": turns, "max_budget_usd": budget, "timeout_minutes": minutes,
            "timeout_seconds": minutes * 60}, warnings


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="limits.py", description="Resolve a control model job's limits.")
    ap.add_argument("job", help="check, premortem, sweep or scorecard")
    args = ap.parse_args(argv)
    if args.job not in JOBS:
        sys.stderr.write("limits.py: unknown job; use one of %s\n" % ", ".join(JOBS))
        return 2
    values, warnings = resolve(args.job)
    for w in warnings:
        print("::warning title=model limits::%s" % w)
    print("limits %s: max_turns=%d max_budget_usd=%s timeout_minutes=%d" % (
        args.job, values["max_turns"], values["max_budget_usd"], values["timeout_minutes"]))
    path = os.environ.get("GITHUB_OUTPUT", "")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            for key in ("max_turns", "max_budget_usd", "timeout_minutes", "timeout_seconds"):
                f.write("%s=%s\n" % (key, values[key]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
