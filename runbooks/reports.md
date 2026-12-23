# Reports: the weekly and the monthly business review

Use when you switch on the Monday report in a product (release R2), or when the heartbeat opened a page titled `page: missing run review <date>`.

Target: one pull request labelled `report` every Monday before 10:00 local time, with `reports/wbr-<Monday>.md`. On the first Monday of a month the same pull request also carries `reports/mbr-<the month before>.md`.

The format, the number rule and the checks are in [docs/CONTRACTS.md](../docs/CONTRACTS.md) section 27.2, and the report check with its control note in section 27.3. Nothing in the template starts the report: the routine exists only once you create it, and the heartbeat row counts only once you set its variable.

## Switch on (15 minutes)

1. **The template sync is merged.** The product has the `review` mode in `.claude/skills/make/SKILL.md`, the routine `review` in `pack.json`, and the `review` row under `expected:` in `guardrails.yaml`. Check: `scripts/lock.sh` with no arguments lists `review` in its usage line.
2. **The label.** `report` needs no setup, like `T2` and `memory`: `scripts/open_pr.sh` adds it to the first report's pull request. If that pull request shows no label, create `report` by hand (Issues > Labels > New label) and add it; `protected-paths` stays red without it.
3. **The routine.** <https://claude.ai/code/routines> > New routine:

   | Name | Prompt | Schedule (local time) | Cron, if the form takes one |
   | --- | --- | --- | --- |
   | `mkt-<product> Review` | `Run /make review` | Monday 08:17 | `17 8 * * 1` |

   The other settings are those of the Sense routine ([day0.md](day0.md) step 5): model `sonnet`, this one repository, the environment `mkt-<product>-doer`, your local time zone, no connector.
4. **The first run.** Press Run now on a day of your choice, or wait for Monday. The run ends with one pull request titled `WBR <Monday>`. A review of a week with no payments source shows revenue as `not measured`; that is correct until the payments snapshot exists.
5. **The heartbeat.** After the first run, set the repository variable `MKT_REVIEW_ENABLED` to `true` (Settings > Secrets and variables > Actions > Variables). From then on the heartbeat opens a page when no pull request from `claude/review/<date>/` exists by 10:00 on a Monday. To change the time, edit `expected_by_local` of the `review` row by owner pull request. To switch the page off, delete the variable.
6. **Usage.** Add the Review runs to `## Routine runs` in `ledger/usage.md` on Fridays, with the routine `review`. `scripts/usage_report.sh` counts one run a week.

Pass: the pull request holds `reports/wbr-<Monday>.md`, the card `cards/review-<date>.md` and nothing else but fetched inputs and audit lines; `protected-paths` is green; the label `report` is on it.

## Reading and merging a report

1. Open the pull request. The body is the weekly review.
2. Every number names its source file on the same line. Open the file when a number surprises you. `not measured` means no file holds the number.
3. Read the control note before you merge. The last section, Control note, holds one line that points at `control/reports/<id>.md` on `control-state`. To open it on GitHub, switch the branch to `control-state` and open that file. The `report-note` job of `control-check` writes it a few minutes after the pull request opens, and again after every push. It has three tables:

   | Table | Means | What to do |
   | --- | --- | --- |
   | Disagreements | The file a line names holds another number | Do not act on that number. Open the file and decide which is right. Then merge and correct the line by owner pull request, or close the pull request |
   | Not verified | The named file does not hold the number, or could not be read | Open the file. Treat the number as unconfirmed until you have seen it there |
   | Verified | The number is in the file the line names | Nothing |

   A note that says "The controls could not check this review" means the report job left no valid verdict: no number is verified, and the `report-note` job is red. Open that `control-check` run under Actions and press Re-run all jobs once (re-running only the failed job reads the same missing verdict again). If it stays red, read the report as unchecked.
4. `control/check` is red with `report-invalid` when a number names no source, a source does not exist or the form is broken, and with `report-scope` when the pull request holds another file. Both are blocks before any model runs, and no note is written. The Review routine does not rework a pull request. Close it and press Run now on the next day: the run lock is per date, so a second run on the same day ends as a duplicate, and the next day's run writes the review of the same week again.
5. The control note never turns `control/check` red or green. A disagreement is yours to judge.
6. Merge the pull request to keep the report. An agent pull request never changes a report that `main` holds (`protected-paths` rule `report-rewrite`). To correct a merged report, change it yourself by owner pull request.

## A missing report

The page `page: missing run review <date>` means no pull request from a branch under `claude/review/<date>/` existed at 10:00.

1. **Did it fire?** At claude.ai/code, open the Review routine and its run history. No run: check the switch and the schedule (Monday 08:17 local).
2. **Did it stop early?** A session that ends at `BUILD ALERT E3` was started on your machine, not in the cloud environment. A duplicate run pushed `claude/review/<date>/duplicate-<time>` and opened no pull request: another run holds the lock.
3. **A kill row.** `control/kill.yaml` with scope `all` or `chief_of_staff` stops the run at its first tool call ([kill.md](kill.md)).
4. **Run it again.** Press Run now. The lock answers `resume` when the first run died more than 60 minutes ago.
5. Close the page issue when the pull request exists.

The other steps of [no-pr-today.md](no-pr-today.md) apply as they do for Sense and Retro.
