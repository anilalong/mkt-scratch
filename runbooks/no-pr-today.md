# No PR today

Use when your weekday check finds no Make PR dated today, or the heartbeat opened a page titled `page: missing run make <date>` (or `sense`, `retro`; for `review` see [reports.md](reports.md)). No PR means the run failed: every run ends with a PR, even a failed one, so silence is the signal.

Target: cause known and the run recovered or skipped within your 15-minute block.

How the page is raised: the `heartbeat` workflow runs at minute 47 of every hour (UTC). On an expected day it looks for a pull request, in any state, from a branch under `claude/<routine>/<date>/`, with the date in `MKT_TZ`. Once the row's `expected_by_local` in `guardrails.yaml` (on the `MKT_TZ` clock) has passed and none exists, it opens one issue labelled `page`, assigned to you with an @mention, so GitHub emails you. One page per item per day. A lock branch alone does not count: a run that took the lock and died left no PR.

## Steps

1. **Open the page.** It names the expected branch prefix, the expected-by time and the heartbeat run. No page but no PR either: check that the `heartbeat` workflow ran this hour (Actions tab) and that `expected_by_local` is filled; a red heartbeat run lists its errors.
2. **Did it fire?** At claude.ai/code, open the Make routine and its run history. No run: check that the switch is on and the schedule is right (weekdays 06:17 local). Switch on or fix, then go to step 6.
3. **Did it stop early?** Open the run's transcript. Look for the last tool call and any `deny` reason.
   - A kill row matched, or `control/kill.yaml` could not be read: every call is denied (fail closed). Check `control/kill.yaml` on `control-state`. A row with reason `daily run ceiling` and `by: heartbeat` means the run ceiling tripped: see the `page: daily run ceiling` issue.
   - The plan usage window was exhausted: wait for the window, and note it in `ledger/usage.md`.
   - The per-session budget (400 tool calls or 45 minutes) ran out: note the brief; it is too big for one run.
   - GitHub auth or network errors: check the GitHub connection at claude.ai/code and the environment's network access.
4. **Is a lock held?** Look for the branch `claude/make/<YYYY-MM-DD>/lock`. A lock with no PR under `claude/make/<YYYY-MM-DD>/` and a last commit older than 60 minutes lets the next run resume. A newer lock means a run may still be going: wait. A `duplicate-<time>` branch beside it is a second run that found the lock and stopped.
5. **Did it open a PR on another branch?** Search the PR list for today's date. A `no-brief` or failed card still comes with a PR.
6. **Run it once.** Press Run now on the Make routine. Never start a second run while a fresh lock exists. Each run counts toward the daily run ceiling (`MKT_DAILY_RUN_CEILING`, default 12).
7. **Record.** Write the cause in the page issue and close it. Note the missed run in `ledger/usage.md`.

## Pass

- A Make PR dated today exists, or the page issue names the cause and today's run is knowingly skipped.
- Two missed weekdays in a row: follow `runbooks/routine-outage.md`.
- A page with no real cause (the PR existed) is a false page: write it in the issue and fix `expected_by_local` or the heartbeat; G1 needs zero false pages in its last 7 days.
