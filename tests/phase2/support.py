"""Helpers for the Phase 2 tests: a clean environment for the owner tools, usage ledgers built on
the template's seed of ledger/usage.md, and intake texts with real caps."""

import datetime
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from tests.repo_state import seed_read  # noqa: E402

# Names an owner tool refuses under, and names the scripts under test read; cleared so the
# developer's shell (or GITHUB_ACTIONS=true in the tests workflow) cannot leak into a test.
_CLEAR = ("ROLE", "CLAUDE_CODE_REMOTE", "GITHUB_ACTIONS", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY",
          "GITHUB_REPOSITORY", "GH_TOKEN", "GITHUB_TOKEN", "GH_BIN", "MKT_REPO_SLUG", "MKT_CONTROL_ENABLED",
          "MKT_OWNER_LOGIN", "MKT_BOT_LOGIN", "MKT_TZ", "NOW_DATE", "MKT_HOOK_TEST", "GIT_DIR", "GIT_WORK_TREE")

RUNS_SEPARATOR = "| date | routine | model | meter before | meter after | notes |\n| --- | --- | --- | --- | --- | --- |"
SPEND_HEADER = ("| week ending | workspace spend USD this week | month to date USD | monthly limit USD | "
                "control runs this week | notes |")
SPEND_SEPARATOR = SPEND_HEADER + "\n| --- | --- | --- | --- | --- | --- |"


def clean_env(**extra):
    env = dict(os.environ)
    for k in _CLEAR:
        env.pop(k, None)
    env.update(extra)
    return env


def run(argv, env=None, cwd=None, timeout=120):
    p = subprocess.run(argv, env=env if env is not None else clean_env(), cwd=cwd, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=timeout)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def template_ledger():
    """The template's empty ledger/usage.md (its seed): a product's own ledger has readings."""
    return seed_read("ledger/usage.md")


def ledger(runs=(), spend=(), spend_header=None):
    """The template ledger with rows. runs: (date, routine, model, before, after) with the
    readings as text or numbers; spend: tuples of cells for the spend table."""
    text = template_ledger()
    assert RUNS_SEPARATOR in text and SPEND_SEPARATOR in text, "ledger/usage.md changed its tables"
    run_lines = ["| %s | %s | %s | %s | %s | |" % tuple(str(c) for c in r) for r in runs]
    text = text.replace(RUNS_SEPARATOR, "\n".join([RUNS_SEPARATOR] + run_lines))
    if spend_header:
        cols = spend_header.count("|") - 1
        sep = "| " + " | ".join(["---"] * cols) + " |"
        text = text.replace(SPEND_SEPARATOR, spend_header + "\n" + sep)
        new_sep = spend_header + "\n" + sep
    else:
        new_sep = SPEND_SEPARATOR
    spend_lines = ["| " + " | ".join(str(c) for c in row) + " |" for row in spend]
    return text.replace(new_sep, "\n".join([new_sep] + spend_lines))


def schedule(start, days, make=4.0, sense=2.0, retro=3.0, retro_model="sonnet", make_days=(0, 1, 2, 3, 4),
             week_start=5.0):
    """Routine rows for `days` days from `start` (a date): Sense on Monday, Make on make_days,
    Retro on Friday; the meter goes back to week_start every Monday."""
    rows = []
    meter = week_start
    d = start
    for _ in range(days):
        wd = d.weekday()
        if wd == 0:
            meter = week_start
        if wd == 0 and sense is not None:
            rows.append((d.isoformat(), "sense", "sonnet", "%.1f%%" % meter, "%.1f%%" % (meter + sense)))
            meter += sense
        if wd in make_days and make is not None:
            rows.append((d.isoformat(), "make", "sonnet", "%.1f%%" % meter, "%.1f%%" % (meter + make)))
            meter += make
        if wd == 4 and retro is not None:
            rows.append((d.isoformat(), "retro", retro_model, "%.1f%%" % meter, "%.1f%%" % (meter + retro)))
            meter += retro
        d += datetime.timedelta(days=1)
    return rows


def intake(paid="1500", agent="400", **over):
    from tests.checks.gitrepo import GOOD_INTAKE, intake_text
    values = dict(GOOD_INTAKE)
    values["monthly_paid_budget_cap"] = paid
    values["monthly_agent_budget_cap"] = agent
    values.update(over)
    return intake_text(values)
