# The plan routine: the weekly plan without your Monday session

Use when you switch the Plan routine on in a product (release R3), when the heartbeat opened a page titled `page: missing run plan <date>`, or when a plan pull request of the routine is not what you want.

Target: one pull request labelled `plan` every Monday before 09:00 local time, from `claude/plan/<date>/plan`, with the week's plan, its briefs and the card `cards/plan-<date>.md`. You read it and merge it, or close it. You no longer start a session to get it.

The two forms of the skill, the branch names and the rules are in [docs/CONTRACTS.md](../docs/CONTRACTS.md) section 29.5. Nothing in the template starts the routine: it exists only once you create it, and the heartbeat row counts only once you set its variable. Until the delegated approval of release R3 is on, the plan still waits for your merge.

## Switch on (20 minutes)

1. **The template sync is merged.** The product has both forms in `.claude/skills/plan/SKILL.md`, the routine `plan` in `pack.json`, and the `plan` row under `expected:` in `guardrails.yaml`. Check: `scripts/lock.sh` with no arguments lists `plan` in its usage line.
2. **The routine.** <https://claude.ai/code/routines> > New routine:

   | Name | Prompt | Schedule (local time) | Cron, if the form takes one |
   | --- | --- | --- | --- |
   | `mkt-<product> Plan` | `Run /plan routine` | Monday 07:17 | `17 7 * * 1` |

   The other settings are those of the Sense routine ([day0.md](day0.md) step 5): model `sonnet`, this one repository, the environment `mkt-<product>-doer`, your local time zone, no connector. The CMO and the chief of staff run as subagents with the model of their own agent file.
3. **The first run.** Press Run now on a Monday after the Sense run, in a week that has no plan pull request yet. On another day the run plans the current week from the last Sense dashboard, which is fine for a test: close the pull request afterwards.
4. **Record row D91** in `COMPAT.md` from that run: the session link, the pull request, the run time and the number of tool calls (the session budget is 45 minutes and 400 calls).
5. **The heartbeat.** After the first run, set the repository variable `MKT_PLAN_ENABLED` to `true` (Settings > Secrets and variables > Actions > Variables). From then on the heartbeat opens a page when no pull request from `claude/plan/<date>/` exists by 09:00 on a Monday. A plan from your own session that morning counts. To change the time, edit `expected_by_local` of the `plan` row by owner pull request. To switch the page off, delete the variable.
6. **Usage.** Add the Plan runs to `## Routine runs` in `ledger/usage.md` on Fridays, with the routine `plan`, as you did for your Monday session.

Pass: the pull request holds `plan/<week>.md`, the new briefs, `cards/plan-<date>.md`, and nothing else but the enable list, wakes and pauses, brief status changes and audit lines. `protected-paths`, `enable-list` and `control/check` are green, the label `plan` is on it, and the pre-mortem comment arrives.

## Reading a plan of the routine

1. Open the pull request. The body is the plan.
2. Read `## Risks` first. The routine asks you nothing, so everything it would have asked is there: a brief that is held because another one was cancelled, a wake the script refused, a control section it could not read, a missing Sense run.
3. Read `## Directives`. Each wish you gave in a talk has one line: planned with a brief, declined with a reason, or queued for a decision that is yours.
4. Read the pre-mortem comment.
5. Merge to approve. Make works the briefs from the first weekday run after the merge.

To change the plan, do not edit it on GitHub: close the pull request and start your own session.

## Your own session still works

Open a cloud session on the repository and type `/plan` with your notes. It is the session you ran every Monday before, with three changes: its branch is `claude/plan/<date>/owner`, it writes a card, and it answers the open directives.

| When | What to do |
| --- | --- |
| You closed the routine's plan and want another one today | `/plan` with your notes. A second run of the routine on the same day ends as a duplicate |
| You want to plan before 07:17 on a Monday | `/plan`. The routine finds your pull request and ends as a duplicate |
| You want a new plan in the middle of a week | `/plan`. The routine never replaces a merged plan |
| The routine is not created yet | `/plan`, as before |

## When something is red

| What you see | Cause | Fix |
| --- | --- | --- |
| `page: missing run plan <date>` | No plan pull request by 09:00 on a Monday | Open the routine's last session at claude.ai. A session that never started: check that the routine is on and its schedule is Monday 07:17. Then run `/plan` yourself, or press Run now |
| A card `plan-<date>` with the status `duplicate` on `claude/plan/<date>/duplicate-<time>` and no pull request | The week has a plan pull request already, or a run of the same date holds the lock | Nothing. Read the reason under `## status` of the card |
| The pull request holds a card with the status `failed` | A command was denied or failed; the reason is under risks in the card | Fix the cause it names, close the pull request, then run `/plan` yourself |
| `plan-branch` or `agent-branch` (`protected-paths`) | The plan or a wake rode on a branch outside `claude/plan/` | Close the pull request; this is a fault of the run, not of the plan |
| `enable-list` is red | A wake breaks the phase, a cap or the canvas gate | Close the pull request. The routine drops a wake the script refuses; a red check here means the check and the script disagree, which is a fault to fix in the template |
| The plan left a directive out | The plan was written by hand, without `scripts/card.sh brief-check` | Close it and run `/plan`; `scripts/card.sh directives` must print `count=0` after the merge |
