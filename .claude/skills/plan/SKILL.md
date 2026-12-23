---
name: plan
description: "The weekly plan, in two forms. Routine form: use only when the prompt is the routine prompt Run /plan routine (Monday, one hour after Sense); it asks the owner nothing. Owner form: the owner types /plan in a cloud session and edits the plan. The cmo agent writes the week's one-page plan from the Sense dashboard, memory, the decision log and the open directives; wakes and pauses run through scripts/wake.sh; chief_of_staff writes one brief per task; every brief is routed; the run ends with a result card and one PR with the plan label."
argument-hint: "routine | optional notes for the cmo"
---

# /plan

Form: $ARGUMENTS

- **Routine form.** The text above is the one word `routine`. The Plan routine started this session with the prompt `Run /plan routine`. No owner is in the session: you ask nothing and you wait for no answer. The open directives are the owner's wishes for this plan.
- **Owner form.** Any other text, or no text at all. The owner started this session and typed `/plan`; the text above is the owner's notes for this week. About 30 minutes.

Never start this skill on your own in any other session, such as a Make run or a talk.

Main-session role: CMO. Read `.claude/agents/cmo.md` first and act in that role. The run ends with a result card, `cards/plan-DATE.md`, and one PR labelled `plan` from BRANCH: `claude/plan/DATE/plan` in the routine form, `claude/plan/DATE/owner` in the owner form. The control pre-mortem comments on it. Merge means approved; close means returned.

Words in capitals inside commands are placeholders: DATE, TIME, MONDAY, WEEK (like 2026-w43), PLAN (like plan/2026-w43.md), BRANCH, BRIEF_ID, ID, KEY, FLAGS, PHASE. Run each command as written, one per Bash call. Never work around a denied or failed command. In the owner form, stop and show the owner. In the routine form, write it under risks in the card, Edit the card's status to failed, and go on with step 14 with what the branch holds: a run of the routine always ends with a PR, even on failure (with no plan file, use `--body-file cards/plan-DATE.md`). A subagent can run in the background: when an Agent result says so (for example "Async agent launched"), do nothing else until its hand-back arrives as a task notification. No edit of its files, no git, no PR. Wait by ending your turn. Until it hands back, no Stop message applies, neither the card check nor the cloud runtime's reminder to commit untracked files: change nothing and end your turn again. Never pass `run_in_background` and never call ReadNotifications (both are denied). If it has not handed back 30 minutes after the launch: in the owner form tell the owner and stop; in the routine form finish with a failed card that says so under risks. To find files run `git ls-files` with a folder, or `git grep -l` with a pattern, then Read them; there may be no Glob or Grep tool.

## Steps

1. Run `scripts/card.sh today`. Note `date=` (DATE), `time=` (TIME), `monday=` (MONDAY), `iso_week=` (WEEK), `plan=` (PLAN) and `next_brief=` (the first brief id of the week). If it prints `role=owner-local`, this session is on the owner's machine, where no skill of the department runs: stop here. Say `BUILD ALERT E3: a product routine or skill was started on the owner's machine. Fix: start it in the product's cloud environment.` and do nothing else: no lock, no branch, no card and no pull request.
2. Routine form only. Run `scripts/lock.sh plan DATE`.
   - acquired or resume: go on.
   - duplicate: do the duplicate end below with the lock answer.
   - an error: run it once more. If it fails again, go on and write "lock unavailable" under risks in the card.

   Then run `git fetch origin` and `scripts/card.sh prs --since MONDAY --label plan`. A line with `state=open` or `merged=yes` is a plan pull request of this week: the week has its plan, from an earlier run or from the owner's own session. Do the duplicate end below with that line's number. A plan pull request the owner closed unmerged does not count.

   The duplicate end: run `git switch -c claude/plan/DATE/duplicate-TIME origin/main`, then `scripts/card.sh new plan-DATE --agent cmo --tier T0 --status duplicate`. Write the reason under `## status`. Run `git add cards`, `git commit -m "Duplicate plan DATE"`, `git push origin claude/plan/DATE/duplicate-TIME`. Stop. Say that this week's plan has its owner already and no PR was opened.
3. Run `git fetch origin`, then `git switch -c BRANCH origin/main`, then `scripts/card.sh new plan-DATE --agent cmo --tier T2`.
4. Run `scripts/card.sh close-briefs`. It marks each open brief done when its PR merged, or cancelled when its PRs were closed unmerged; those status changes ride in this plan PR. A `held` line names an open brief that depends on a cancelled brief: Make never runs it.
   - Owner form: show the owner the lines. For a held brief ask the owner, then either Edit that brief's status to cancelled with the reason in its `## constraints` (re-brief the work as a task of this plan when it is still needed), or Edit its `## dependencies` to drop the cancelled id when the work no longer needs it.
   - Routine form: change no held brief. Name each one under `## Risks` of the plan and under risks in the card, so the owner decides.
5. Run `scripts/fetch_control_memory.sh`. A warning means that control section is unknown this week; the plan names it under Risks.
6. Read the inputs:
   - The Sense dashboard. Run `scripts/card.sh prs --since MONDAY`; find the `Sense` PR and its branch. If `drafts/sense/MONDAY.md` is not on main, run `scripts/card.sh show claude/sense/MONDAY/report drafts/sense/MONDAY.md`. No Sense PR: plan from the last dashboard and say so under Risks (in the owner form, tell the owner too).
   - `memory/INDEX.md`, `memory/15-decision-log.md`, `memory/07-metrics-dictionary.md`, `memory/enable-list.yaml`, `memory/00-intake.md`.
   - Last week's plan: run `git ls-files plan` and Read the newest weekly plan, or `plan/foundation.md` before the first weekly plan.
   - Last Friday's retro: run `git ls-files drafts/retro` and Read the newest, or `scripts/card.sh show` on its branch from the PR list.
   - The PR outcomes of last week: `scripts/card.sh prs --since` with last week's Monday.
   - The open directives. Run `scripts/card.sh directives`. Each `directive` line is a wish the owner gave in a talk that no plan has answered; Read the file its `path=` names. This plan must answer every one of them.
7. Call the Agent tool with subagent_type `cmo`. Give it the input paths, the owner notes (routine form: there are none), and this task: write PLAN, one page, with these sections in this order:
   - `## Bottleneck`: one constraint, with its number, its source and the target.
   - `## Bets`: exactly three, `### Bet 1.` to `### Bet 3.`, each with a hypothesis, the metric with baseline and target, the owner agent and a kill date.
   - `## Budget split`: money, agent budget and owner hours, inside the intake caps.
   - `## Kill dates`: one line per bet.
   - `## Phase`: the rollout phase for this week (`phase:` in `memory/enable-list.yaml`), or the next phase of the rollout in `design/spec.json` when the plan records that the current phase's exit criteria passed, with the evidence for each.
   - `## Canvas gate`: yes once canvas v1 is approved (its PR merged) and the 5-second test passed, with links; else no. A channel agent (pods organic, paid, lifecycle) wakes only in a later plan PR, after the gate PR merged.
   - `## Wake` and `## Pause`: one agent id per line, or none. Only agents of the current or next rollout phase, within the phase cap, never before the agent they report to. Never a control agent in Pause.
   - `## Tasks`: one line per brief to write: bet number, owner agent, deliverable, deadline (YYYY-MM-DD this week), friday_batch yes or no.
   - `## Directives`: one line for each open directive, or `None.` when `scripts/card.sh directives` printed `count=0`. The line is `- ID: planned, the task that does it`, or `- ID: declined, the reason`, or `- ID: queued, what waits for the owner` (a decision only the owner takes: money, a price, a tool, an action of `policy/always-human.md`). A planned directive has its own line under `## Tasks`. A directive that does not fit the one bottleneck is declined or queued with that reason, never left out.
   - `## Risks`: missing data, unknown control sections, owner time.
   When the call runs in the background, wait for its hand-back before step 8.
8. Read PLAN. Check that every task links to a bet and every bet to the bottleneck.
   - Owner form: show the plan to the owner and ask for edits. Apply them with Edit. Repeat until the owner says it is ready.
   - Routine form: fix what the check finds with Edit, and go on. The owner edits by returning the PR.
9. For the ids under Wake, run `scripts/wake.sh wake ID ID`. For the ids under Pause, run `scripts/wake.sh pause ID ID`. When `## Phase` names the next phase, run `scripts/wake.sh phase "PHASE"`. When `## Canvas gate` says yes and `memory/enable-list.yaml` still says no, run `scripts/wake.sh gate yes`, and wake no channel agent in this plan. If the script refuses: in the owner form tell the owner and fix the plan; in the routine form Edit PLAN so that it no longer asks for what the script refused, and give the script's reason under `## Risks`. The enable-list check enforces the phase step, the caps and the gate on the PR.
10. Call the Agent tool with subagent_type `chief_of_staff`. Task: write one brief per line of `## Tasks` in PLAN, as `briefs/BRIEF_ID.md`, ids counting up from the `next_brief=` id. Format: `docs/CONTRACTS.md` section 5, the 9 front matter keys and the 17 sections in order, every section filled. week is WEEK, status open, hitl_tier T2 for now, reviewers a comma list of control ids, owner an awake agent (a file in `.claude/agents/`). The success metric comes before the task description; every brief has a hypothesis and a kill rule. Under `## dependencies` a brief id means "waits until that brief's PR merges" (`scripts/card.sh due` holds it): name a brief id there only when the work needs that merge, and name a draft or other context by its path, never by a brief id. Write `metric_target_mde` as the metric with `baseline N%, target N%, forecast N%, MDE N points, sample N` and `A/B` or `observational` (the forecast is the CMO's pre-registered prediction of the result; the Friday scorecard scores Forecast accuracy against it, never against a forecast on the card), and `budget_cap` in the units of a card's cost (`N USD`, `N approval minutes`, `N build minutes`): the Friday scorecard reads these labels. When the call runs in the background, wait for its hand-back before step 11.
11. Route every new brief as the /route skill says: pick the action key, set the signals from the brief, run `scripts/route.sh --action KEY FLAGS`, and write the tier into the `hitl_tier` front matter and the `## hitl_tier` section. Never lower a tier the router gives. A blocked brief: set its status to cancelled and give the reason in `## constraints` (in the owner form, tell the owner).
12. In `## Directives` of PLAN, Edit each `planned` line so that it names the brief id of its task: `- ID: planned, BRIEF_ID`. Then run `scripts/card.sh brief-check briefs/BRIEF_ID.md` for each new brief, listing them all in one command. It also checks PLAN against the open directives: a line that starts with the plan's path names a directive with no answer, an answer in another form, or a planned directive whose brief is missing. Fix with Edit until every line says ok and no plan line is left.
13. Fill every section of `cards/plan-DATE.md`: what_shipped names PLAN, the new briefs and each wake and pause; sources lists the files the plan was written from; risks holds what the steps above told you to write there. Run `scripts/card.sh validate cards/plan-DATE.md` until ok. Run `scripts/route.sh --action research_draft --card cards/plan-DATE.md` and Edit the tier if it is higher. Never lower it under T2: a plan is approved by its merge.
14. Run `git add PLAN briefs cards memory/enable-list.yaml .claude/agents agents-dormant ledger/audit`, with the real plan path. Then run `git status --short`. Expect only the plan, briefs (new ones and the ones step 4 closed), the card, the enable list, agent renames and audit lines.
15. Run `git commit -m "Plan WEEK"`, then `git push origin BRANCH`.
16. Run `scripts/open_pr.sh --branch BRANCH --title "Plan WEEK" --body-file PLAN --label plan`.
17. Report. Give the PR URL and say: the pre-mortem comment arrives from the control workflow; merge to approve, close to return; Make works the briefs from the first weekday run after the merge. In the routine form add the lock answer, each directive with its answer, and every line you wrote under Risks; say that a returned plan is planned again in the owner's own session with `/plan` and notes, not by a second run of the routine on the same day. When step 9 woke an agent for the first time, also say that the owner runs the owner tool set_first_wake.sh from the scripts folder on their own machine after the merge, with the merge date and the woken ids, and pushes `control-state`. You never run it: the 8-week L0 clock starts from that date (until then the Friday scorecard uses the merge commit's date and flags it).

## Rules

- One bottleneck. Other work waits.
- No brief without a hypothesis, a metric target and a kill rule.
- Waking is a git mv by `scripts/wake.sh`, never an edit of an agent file.
- Every open directive gets an answer in this plan: planned, declined or queued. The owner's wish is never dropped in silence.
- The routine form decides nothing that is the owner's. It plans inside the intake caps and the mandate; what needs the owner is a `queued` line or a line under Risks, never a question and never a guess.
- The plan, the briefs and the card hold pseudonymized ids only.
