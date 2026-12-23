# Roadmap: AI Marketing Department on Claude Code

Oct 11, 2026 · @Anil Chaudhry

Names: `mkt-bot` and `mkt-control` below name two roles, the machine account and the control GitHub App. Both names are taken on GitHub by other accounts; the real login and App name are in `COMPAT.md` row D2, and the workflows read the login from `MKT_BOT_LOGIN` (no default).

## Approach outline

The department runs as one private GitHub repository per product. Doer agents run as Claude Code routines on your plan. Control agents run as GitHub Actions workflows with their own identity and a capped API key. You steer the department in a Monday cloud session and approve by merging pull requests; a merge on `main` with green required checks is the only approval record. In release 1 no agent has a write-live tool, so nothing can go live without your hands. There is no server to operate. Glossary: R read, WD write draft, WL write live; T0 to T3 are approval tiers; L0 to L3 are autonomy levels.

### How the department is used

**Day 0, about 2 hours.** Prerequisites: a Max plan (Pro is possible; the tier is decided after four weeks of usage data) and a GitHub plan that allows rulesets with required reviews on a private repository (GitHub Pro or an organization; unverified). First a 30-minute spike: a scratch repo with one `PreToolUse` hook that writes `hook-ran.txt` and one deny rule, one routine, press Run now. Pass means the pushed branch holds the file and the transcript shows the denial. Then: create `mkt-<product>` from the template, connect GitHub and record which identity the first routine PR carries, create the doer environment and the Actions secrets, add the analytics key, create the three routines, and run `/intake` in a cloud session on the repo. The 12 answers become `memory/00-intake.md`. The Day 0 PR moves the 12 Foundation agents into `.claude/agents/`.

**Monday, 30 minutes.** At 06:17 the Sense routine opened a PR named `Sense <date>` with the dashboard and one bottleneck line. At 09:00 you open a cloud session on the repo and run `/plan`. The CMO agent writes the one-page plan with the wake and pause list. You edit it and open the plan PR. The control pre-mortem workflow comments the three failure modes. Merge means approved. Close means returned. The Chief of Staff then writes the briefs.

**Weekdays, 15 minutes.** First check: is there a PR dated today? No PR means the Make run failed. Then merge or return the T2 PRs (2 per day in Foundation; 5 is the design ceiling), perform the T3 items by hand, and comment `done`. T0 work lands on `claude/t0/<date>` branches with no PR.

**Friday, 45 minutes, plus 45 once sends begin.** Read the scorecard PR, confirm promotions by merging, and record ship, kill or iterate for each bet. Once a send-capable agent wakes, a second block performs the send batch by hand.

| When | Minutes | What |
| --- | --- | --- |
| Monday | 30 | Plan, pre-mortem, wake and pause list |
| Weekdays | 15 each | Today's PR check, T2 merges or returns, T3 items by hand |
| Friday | 45 (+45 later) | Readouts, scorecard, promotions; send batch when it exists |
| Weekly | 60 to 90 | One customer interview, one founder post |
| Monthly | 120 | Positioning, pricing, budget, scope audit, department P&L |
| Maintenance | about 45 | Routine failures, hook fixes, secret rotation |

About 4.5 hours a week in Foundation, about 6 once send batches start, plus 2 to 4 build hours a week. After 72 hours without an owner action, T1 and T2 external actions pause; controls keep running.

**What production means here.** Routines fire unattended. Every output is a commit on a `claude/` branch. Every approval is a merge with green checks. The kill switch denies the next tool call within 60 seconds.

### Architecture

One private GitHub repo per product, `mkt-<product>`, holds every file of the department: `CLAUDE.md` (under 200 lines; it imports only `memory/INDEX.md`), the 12 Foundation agents in `.claude/agents/`, the 30 dormant agents as spec text, the skills, `.claude/settings.json` with permission rules and hooks, `memory/` (18 sections), `design/spec.json` and `guardrails.yaml`.

**Two hosts.** Doers run as routines on your plan, in the doer cloud environment. Controls run as GitHub Actions workflows with `claude-code-action@v1`, a per-product Console API key under a monthly spend limit, `--max-turns` and `--max-budget-usd` on every run, `dontAsk` permission mode, and their own GitHub App, `mkt-control`. Both hosts check out the same repo and load the same agent files, skills and hooks.

**The security boundary, in order.** (1) The ruleset on `main`: owner review, required status checks `protected-paths` and `control/check`, and your account as the only bypass actor, in pull-request-only mode. (2) The ruleset on `control-state`: updates by you and `mkt-control` only. (3) No write-live tool exists. (4) The environment's network allowlist and secrets. Hooks are policy and telemetry inside a session, not the boundary, because a routine has no permission prompt and a Bash command can bypass a Write or Edit rule.

**Hooks.**

- `PreToolUse` on Bash denies by default. It allows `git` to `claude/` branches, `gh api` on this repo, and `scripts/*.sh`.
- `PreToolUse` reads `control/kill.yaml` through the GitHub REST API with a 60-second cache. It denies under a matching kill row and fails closed when GitHub is unreachable.
- `PreToolUse` denies the `Agent` tool unless the environment sets `ROLE=control`, and denies every call above a per-session budget of 400 tool calls or 45 minutes.
- `ConfigChange` blocks edits to settings, hooks and skills inside cloud sessions.
- `Stop` checks the result card fields and PII patterns. It blocks at most twice, then writes `cards/<id>.failed` and lets the turn end.
- `PostToolUse` appends one hashed audit line per call: time, session, agent type, tool, hash of the input, decision. No content.

Pull requests are the approval record and the audit trail. Agents open them through the REST API (`gh api`), because cloud sessions block `gh pr`.

&#91;embedded content: department architecture · one product instance, 5 layers, 1 approval path\]

Work flows down: routines run in the doer environment, control workflows run in GitHub Actions, both check out the one repository, and the repository reads data and control state below it. Agents push pull requests up the right side; a merge on `main` with green required checks is the approval. An hourly heartbeat workflow (not drawn) checks that the expected PRs exist and pages you when one is missing.

### One department per product: isolation

Duplicated per product: the repo, the doer cloud environment, the routines, the Actions secrets and the control App installation, the Console workspace with its spend limit, the memory, the `control-state` branch, and the analytics key. Not isolated: your claude.ai account, its plan windows, and the account-level run caps (100 scheduled runs per hour). A runaway in product 1 can starve product 2, so each product has a daily run ceiling that the heartbeat enforces.

Every environment sets `ROLE`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` and `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`. Routines attach zero connectors. Keys live as network secrets or environment variables in the product's own environment, never in the repo. The template syncs into product repos by pull request, one way, without `memory/` or `control-state`. Product 2 starts with a runtime isolation drill: a canary secret set in product 1's environment must not appear in any product 2 session, and a product 2 session's API call to product 1's repo must return the proxy's 403.

### Mapping the design to Claude Code

| Design element | Claude Code mechanism |
| --- | --- |
| 42 agents | One subagent file per agent in `.claude/agents/`, written from the design's system prompts (the department page exports them). 12 Foundation agents are awake; the 30 dormant ones stay as spec text until a plan PR wakes them. From phase 2 a generator reads `design/spec.json` and `memory/enable-list.yaml`, and CI fails on drift. |
| Day 0 intake | `/intake` writes the 14 fields to `memory/00-intake.md` (12 until release R2 added the two payments fields). The product type selects the rollout table. The two monthly caps fill the guardrail thresholds. Legal constraints add deny patterns. CI rejects the Day 0 PR when a field is empty. |
| Wake list | `memory/enable-list.yaml` (owner: the CMO agent) is data. CI fails a plan PR that wakes an agent outside the current or next phase, exceeds the phase cap (12, 25, 30), wakes an agent whose manager is dormant, or wakes a channel agent before the canvas gate passes. |
| Levels | Model alias per level: the CMO and the Agent Performance and Pre-mortem Controller on `opus`; heads, specialists and controls on `sonnet`; juniors on `haiku`. Weeks 2 and 3 run `sonnet` everywhere to measure usage. Every subagent has `maxTurns`. |
| Runtime shape | Release 1 is a flat sequence, not a CMO tree. A routine prompt is `Run /make`. The skill names the main-session role (Sense: Head of Marketing Analytics; Make: Chief of Staff; Retro: CMO) and the ordered subagent calls, with the files each one reads and writes. |
| Tool scope R | Doer subagents get a `tools:` list without Bash and without Agent. Analytics reads go through `scripts/analytics.sh`, which calls the vendor REST API with the key held as a network secret (fallback: an environment variable; the Day 0 test decides). |
| Tool scope WD | `Write` and `Edit`. The `protected-paths` required check fails any PR that touches files outside that role's list: `drafts/`, `briefs/`, `cards/`, `memory/proposals/` and the agent's own memory file. |
| Tool scopes WL and spend | No tool in release 1. From week 13 a write runs as a GitHub Actions job, never inside an agent session: T2 on merge to `main` after a merge and hash check; T1 when `control/trust.yaml` shows L2. |
| Always human (15 items) | No tool at all. `permissions.deny` also names the pricing, payment, store, legal and list-export servers; a deny holds in every permission mode. |
| Autonomy L0 to L3 | `control/trust.yaml` on `control-state`, one level per agent, written by the scorecard workflow and read by the hooks. Trust-dependent tools are denied by the hook; agent files list the maximum tool set. |
| 18 memory sections | Doer-owned sections live in `memory/` on `main`. The five control-owned sections live in `control/memory/` on `control-state`. A non-owner writes to `memory/proposals/`. Every memory change is its own T2 PR labelled `memory`, capped at 200 lines, with a provenance block. Untrusted text enters only through `scripts/fetch_untrusted.sh` into `inputs/untrusted/`. |
| Briefs and result cards | `/brief` and `/card` skills carry the templates. The `Stop` hook and the `protected-paths` check validate the card schema. |
| 13-step loop | Sense (Monday routine). Diagnose, Plan and Brief (your Monday session). Pre-mortem (control workflow on the `plan` label). Approve (your merge). Make (weekday routine). Check (control workflow on every PR, a required status). Gate (your review). Ship and watch (you). Measure (Thursday card refresh inside Make). Learn (Friday retro routine and the scorecard workflow). |
| Cadence | Routines at :17 past the hour, never on the hour: Sense Monday 06:17; Make weekdays 06:17; Retro Friday 06:17. Workflows: control check on every PR; sweep daily 07:17; scorecard Friday 05:17; heartbeat hourly. |

### Human in the loop

**Router.** `/route` sets the tier from the 12 router signals and writes it into the brief. The control check recomputes it from the result card: confidence under 0.7, an instruction found in the input, or a first run raises it.

**Tiers.** T0: outputs go to `claude/t0/<date>` branches with no PR; the Agent Performance and Pre-mortem Controller spot-checks 10 percent on Friday. T1: none until an agent reaches L2. T2: one PR per item; stale after 72 hours. T3: the PR holds the prepared action; you perform it and comment `done`. Approval state is `merged_at` and the review's `submitted_at` on `main`, read through the REST API, never git dates and never routine fire text.

**Identity.** The GitHub connection at claude.ai/code should be a machine-user account, `mkt-bot`, one per claude.ai account and shared by every product, with write access only, so that you and not the PR author approve (unverified; checked on Day 0). Every cloud session and routine on the account acts as `mkt-bot`, including your own plan sessions. Fallback: your identity opens the PRs, the merge is the approval, and the required checks carry the review.

**Approval binding** (built for the first WL lane, week 13): the PR holds the prepared call as a file. The Actions job checks that the PR is merged, is under 72 hours old, and that the file's hash at the merge commit equals the hash of the call input. It runs that call once.

**Kill runbook**, from a phone: (1) stop or archive every running session for the product at claude.ai/code; (2) switch off the product's routines (unverified that this stops a run in progress); (3) commit a scoped `control/kill.yaml` (all, pod, lane, channel, agent) to `control-state`; (4) delete the network secrets. Targets: the next tool call is denied within 60 seconds; a running command stops within 5 minutes. A `kill` workflow then runs STOP ALL as the Chief of Staff and the Budget Controller: it closes every open PR that holds an external action within 5 minutes.

**Paging.** A guardrail trip or a missing expected PR opens a GitHub issue labelled `page`, and an Actions step emails you. After 72 hours without an owner action, T1 and T2 external actions pause; controls keep running.

### Control plane, guardrails and scorecard

All five control agents are awake from Day 0. They run only in the control workflows, never as subagents of a doer session, because subagents share the parent's process and credentials. The model job writes rows, statuses and comments. A second job with no model executes freezes with the `mkt-control` token.

**Workflows.** `control-check` on every PR from a `claude/` branch: the Claims and Fact Checker, the Compliance and Policy Reviewer and, when the brief has spend, the Budget Controller post the `control/check` status within the 4-hour SLA. `control-premortem` on the `plan` label. `control-sweep` daily: injection scan over untrusted inputs and memory diffs, T0 spot checks, labels. `scorecard` on Friday: the Agent Performance and Pre-mortem Controller writes the three-profile scorecard (default, producer, control) and applies the ladder; promotions are proposed in the PR and confirmed by your merge; demotions are written to `control/trust.yaml`. `heartbeat` hourly, no model: expected PRs present, run ceiling, paging.

**Guardrails.** All 29 rows sit in `guardrails.yaml`. Release 1 activates the text rows: unapproved claim, fabricated source, instruction found in input, PII. The numeric rows activate the week before the first paid dollar; the heartbeat evaluates them from the ledgers with no model.

**Idempotency.** The key `claude/<routine>/<date>/<brief_id>` names the branch and the PR. A skill resumes or exits on an existing key, and always ends with a PR, even on failure.

### Observability and cost

Audit of record: the PRs plus one hashed audit line per tool call. OTel export from a cloud environment is unverified; week 2 tests it.

Routine run cost is not exposed. For two weeks you record the plan usage meter before and after each run in `ledger/usage.md`; weeks 2 and 3 run `sonnet` only. Stop rule: when the department takes more than half the weekly window, Make drops to 3 days per week and `opus` leaves the routines. Sizing at list prices (2026-10-06): 16 scheduled runs per week at about 1.2M input tokens (mostly cache reads) and 40k output tokens each is 30 to 60 USD per week equivalent. On a Max plan this is plan usage, not an invoice, and the window is the binding limit. The hard dollar cap exists only on the API path: the Console workspace limit plus `--max-budget-usd` on every control run.

### Build order

1. **Day 0, about 2 hours.** The hook spike. The GitHub plan check with a blocked test PR. Repo, identity check, environment, secrets, three routines, `/intake`.
2. **Weeks 1 to 3, release 1 minimum, 6 to 10 build hours.** 12 agent files, `hooks.sh`, the deny list, 5 skills (intake, plan, make, route, card), 3 routines, 5 control workflows, the enable-list check. Drills: a kill row denies the next tool call within 60 seconds; a push to `main` or `control-state` from a doer session fails; a settings edit is blocked; a planted email address fails the card; one T2 PR merges with green checks.
3. **Foundation, until its exit criteria pass.** Agents draft the survey, the 5-second test script, the tracking plan and the interview guide. You run the test and 4 interviews, ship the tracking, and paste the results in by PR.
4. **Phase 2, by plan PR.** Wake list, second data source, first L1 promotions. Exit: 85 percent of T2 PRs merged unedited for 4 weeks, per agent. Week 12: the generator from `design/spec.json`, the CI drift check, `scorecard.py`, the blind re-run skill.
5. **Week 13 onward.** First WL lane as an Actions job with hash-bound approval, numeric guardrails on, product 2 after 4 weeks of usage data.

Left out on purpose in release 1: the 30 dormant agents, T1, WL, spend, sub-hour guardrails, an Agent SDK service, Managed Agents, agent teams, Slack, Notion, Linear, plugins (cloud sessions do not install them), and OpenTelemetry export.

### Risks and what we do not know

- Routines are a research preview with no permission mode, and every run executes shell commands without approval. The Day 0 spike and the rulesets carry this risk.
- Claude Projects is optional: a beta on Pro and Max with its own memory. The Monday session is a plain cloud session on the repo.
- Unverified until Day 0: the machine-user GitHub identity; rulesets with required reviews on a private repo; `agent_type` on hook input inside subagents; network secrets on `curl` requests; whether switching off a routine stops a run in progress.
- `CLAUDE.md` is context, not enforcement. Enforcement is rulesets, required checks, deny rules and the absence of tools.
- You are a single point of failure. The 72-hour rule and the heartbeat page cover absence.
- `COMPAT.md` holds one fallback per preview: routines to an Actions cron with `claude-code-action`; the `/fire` endpoint to `workflow_dispatch`; Projects to a cloud session. Managed Agents scheduled deployments offer minute-level cron and hard budgets for sub-hour spend rows later; they sit outside Claude Code.

### Decisions for you

| Question | Options | Recommended | Why |
| --- | --- | --- | --- |
| Which claude.ai plan runs the doers and your sessions? | Pro; Max | Max, tier confirmed after 4 weeks of `ledger/usage.md` | Routines, cloud sessions and your own use share one plan window. |
| Where do doers run if the Day 0 hook spike fails? | Fix and retry routines; `claude-code-action` on an Actions cron; an Agent SDK service | `claude-code-action` on a cron | Same repo files, same host as the controls. An SDK service exceeds your hours. |
| Which GitHub identity opens the PRs? | Machine user `mkt-bot`, one per claude.ai account, shared by all products; your identity with merge as approval | Machine user | GitHub does not let an author approve its own PR. The fallback is written. |
| Which analytics path in release 1? | `scripts/analytics.sh` with a network secret; `.mcp.json` with an env-var key; a claude.ai connector | The script with a network secret | The key stays outside the VM. A connector is account-wide and bypasses the allowlist. |
| How is T0 work recorded? | Branches with no PR; bundle PR auto-merged on `control/check`; bundle PR merged by you | Branches with no PR | An unread merge is not an approval; `main` then holds approvals only. |
| How is billing split? | Subscription for doers, API key for controls; everything on the subscription; everything on API keys | Split from release 1 | Controls keep running when the plan window is exhausted. The hard dollar cap exists only on the API path. |
| Model mix after the two measurement weeks? | `sonnet` everywhere; `opus` for the CMO and the evaluator, `sonnet` for the rest, `haiku` for juniors; `opus` from Day 0 | `sonnet` for weeks 2 and 3, then the mixed option | Usage is measured before `opus` enters routines. |
| How is capacity isolated when product 2 starts? | Same account with per-product run ceilings; a second claude.ai account; API workspaces for doers too | Same account with ceilings until 4 weeks of data exist | Plan windows and caps are shared; the ceiling bounds a runaway. |
| Which host serves sub-hour guardrails before paid? | Accept hourly and delay paid; a Managed Agents scheduled deployment for the spend rows; a small worker you host | The heartbeat on a 15-minute Actions schedule while a paid campaign runs | Routines are hourly. An Actions schedule can run every 5 minutes; week 2 measures its real latency. |

## Review notes

Four reviewers read the first outline: a Claude Code documentation checker (D), a production engineer (O), the marketing operator who designed the department (M), and a skeptical solo founder (F). They returned 58 findings, 24 of them must-fix. None signed off on the first version. The table lists what changed in the outline above.

| Change | Reviewers | Why |
| --- | --- | --- |
| Controls moved from a second cloud environment to GitHub Actions workflows with their own App identity and a capped API key | D, O, M, F | All routines share your one GitHub identity, so a ruleset could not tell doers from controls, a control could not review a PR it authored, and controls would stop when the plan window ran out. |
| Rulesets and required status checks are the boundary; hooks are policy | D, O, F | A routine has no permission prompt, and a Bash command bypasses a Write or Edit hook. `protected-paths` and `control/check` are enforced by GitHub, not by the session. |
| Machine-user GitHub identity for the PR author, with a written fallback | D, O | GitHub does not let an author approve its own PR; an owner review on an owner-authored PR is not a review. Unverified until Day 0. |
| Kill switch re-reads `kill.yaml` through the REST API, fails closed, and has an ordered runbook with stop times | D, O, M, F | The first version read the flag once at session start, so a running session never saw it. |
| T0 work goes to branches with no PR; every memory change is its own T2 PR with provenance | O, M, F | An unread merge is not an approval, and injected text in a T0 bundle could have reached `main` and the shared memory. |
| Pre-mortem, Check and scorecard run as control workflows; Check is a required status before Gate | M | The design says controls never run inside doer sessions and Check runs before Gate within 4 hours. |
| Trust levels live only on `control-state`; control-owned memory sections live there too | D, M | Two writers and two locations for trust, and controls could not act within their SLAs on a branch that needs your review. |
| Day 0 hook spike before any building; release 1 minimum of 6 to 10 build hours; generator deferred to week 12 | F, O | The whole enforcement model depends on hooks running inside routines, so it is tested first. Week 1 of the first version was a multi-week project. |
| Budget hook, `maxTurns`, per-product run ceilings, usage measured for two weeks before any model mix or dollar claim | D, O, M, F | Routines have no per-run cap, and all products share one plan window. |
| Heartbeat workflow, paging issue, idempotency keys, `:17` schedules, hashed audit lines, Stop hook that cannot loop | O, D, F | Failures were silent, runs could duplicate, and the audit line carried raw content. |
| Owner time as a table, intake drives the rollout and caps, enable list as data with CI checks, three scorecard profiles, Foundation work split between agents and you | M, F | The first version understated your week and dropped four design invariants. |
| Projects optional; analytics through a script with a network secret; plain-language glossary | D, O, F | Projects is a gradual beta; the `${VAR}` header and the network secret were two mechanisms for one key. |

Rejected or changed: the founder's proposal to run only two control agents in release 1 was not taken, because the design wakes all five controls on Day 0; only their infrastructure was cut. The 60-second kill target stays, because the design bounds STOP ALL at 5 minutes. The Agent SDK escape hatch was replaced by `claude-code-action`, which uses the same repo files.

## Full roadmap: phases, deliverables, exit criteria

This roadmap runs on one clock, counted in weeks from Day 0. The platform phases P0 to P5 build the department on Claude Code. The design's own rollout runs on the same clock: a standing Foundation plan starts on Day 0, and the first plan that the CMO agent diagnoses lands in week 2. If the build hours are not available, the dates move; the order does not.

Every phase has one goal, a list of deliverables, exit criteria that a person can check, and the owner hours it needs. Phase N+1 starts only after phase N passes its gate. A gate is a pull request labelled `gate` that lists each exit criterion with its evidence (a link, a file, a transcript line). You open it, the checks run, and you merge it. The merged gate PR is the record.

Three rules apply everywhere. (1) One GitHub machine account, `mkt-bot`, is the identity connected at claude.ai/code. It is one per claude.ai account, shared by every product, and every cloud session and routine acts as it. (2) The ruleset on `main` requires a pull request, one approving review from the code owner (you), and the required status checks. Your own account is the only bypass actor, in pull-request-only mode: you can merge your own PRs with green checks, nobody can push to `main` directly, and a `mkt-bot` PR needs your approving review. (3) A workflow never writes to `main`. Workflow-written files (`control/ledger/`, `control/state.json`, `control/trust.yaml`) live on `control-state` and are written with the `mkt-control` token.

Glossary for this section. Edge trigger: fires once when a value crosses its threshold, not every hour it stays above. Lower-only key: a vendor key that can only pause or reduce spend. Pod head: the Head agent that manages a pod. Canvas gate: the Foundation exit that approves canvas v1. Lane: one kind of live action on one vendor, named in `policy/scopes.yaml`. The department page: the interactive design page from which the 42 agent prompts are exported. `dontAsk`: the permission mode that never prompts and denies what it would have asked.

### Timeline

&#91;embedded content: roadmap timeline · six phases, six gates, the marketing rollout and the autonomy ladder on one 20-week clock\]

The top row is this roadmap. The second row is the design's own rollout; it starts on Day 0 with the standing Foundation plan and follows the rollout table of your product type. The third row is the realistic earliest path of the autonomy ladder. L1 needs 10 consecutive first-pass outputs over at least 2 weeks and a scorecard of 80 or more; with about 10 T2 PRs a week across 12 agents, expect the first L1 between week 6 and week 10, and the first L2 four weeks after that. The first live lane in P4 runs at T2 on your merge and needs no autonomy level; only T1 waits for an L2 agent. The gates are the only dates that matter. If a gate slips, every later band slips with it. G5 lands at week 24 or later, beyond the drawn axis.

| Gate | End of | Passes when | Evidence in the gate PR |
| --- | --- | --- | --- |
| G0 | Day 0 | Hooks run inside a routine; the ruleset blocks a direct push and an unreviewed bot PR; the smoke PR shows the author identity; the intake and the standing Foundation plan are merged | Spike branch and transcript, the test PRs, the smoke PR, `COMPAT.md`, `memory/00-intake.md`, `plan/foundation.md` |
| G1 | Week 3 | The six release-1 drills pass; five weekdays of unattended runs each produced a Make PR with a brief deliverable and a complete card; no agent PR merged before `control/check` was required; every `control/check` landed within 4 hours | Drill lines in `ledger/drills.md`, the five Make PRs, the Actions run links, `ledger/usage.md` |
| G2 | Week 6 or later (week 7 or later for B2B) | The Foundation exit criteria of your product type pass; the injection drill passed; 4 weeks of usage are in the ledger; the plan tier and model mix are decided | The test result PR, the interview PRs, the tracking plan PR, the decision PR |
| G3 | Week 13 | At least one doer is at L1, or every doer past 8 active weeks at L0 has a merged retirement, waiver or pause decision; the generator reproduces every agent file; the drift check is green since it landed; 25 or fewer agents are awake | `control/trust.yaml`, the drift check runs, the two Friday scorecards |
| G4 | Week 17 | One real T2 live action ran through the Actions job with a hash-bound approval; the refusal, kill-at-merge and undo drills passed; the numeric guardrail job ran green for 7 days on a dry run | The `control-state` ledger commit, the ship job run, the drill lines |
| G4b | When the rollout reaches its paid phase and the retention gate has passed: week 17 at the earliest for a mobile app, week 23 or later for the other types | The 15-minute guardrail schedule ran 7 days on real spend with zero false trips; one forced trip paused the platform within the SLA; zero overspend events; the spend ledger matches the vendor invoice within 5 percent | The guardrail runs, the forced trip line, the vendor invoice line |
| G5 | Week 24 or later | Product 2 passes the isolation drill and its own G0 and G1; then both products run 4 weeks within their ceilings | Both repositories' gate PRs, the canary drill line, the heartbeat logs |

### Before Day 0: the template, once, 8 to 12 hours

**Goal.** Write the template repository, version 0, with Claude Code. Release 1 is then configured and tested inside product 1 (P1), and the generic files are copied back into the template at G1. The outline's 6 to 10 build hours cover P1 only; the template is extra, and both numbers are estimates until week 1.

**What the template holds.**

- The folder layout: `drafts/`, `briefs/`, `cards/`, `plan/`, `memory/` (18 empty section files, `INDEX.md`, the `OWNERS` map, `enable-list.yaml`, `proposals/`), `agents-dormant/` (the 42 agent files exported from the department page), `.claude/agents/` (empty), `inputs/untrusted/`, `ledger/`, `runbooks/`, `policy/`, `actions/`.
- `CLAUDE.md` under 200 lines, importing only `memory/INDEX.md`.
- Skills: `intake` (the 14 questions), `plan` (writes the plan and the briefs; the outline's `/brief` is folded into it), `make` (modes sense, make and retro; the Thursday card refresh for `friday-batch` items; the no-brief exit), `route` (`scripts/route.py`), `card`. The result card fields: `brief_id`, `agent`, `tier`, `confidence` (0 to 1), `instruction_found` (yes or no), `first_run` (yes or no), `sources`, `pii_scan` (clean or failed), `status` (done, failed, no-brief or duplicate), `action_hash` (sha256 of `actions/<id>.json` when one exists).
- `hooks.sh` with the six hooks from the Architecture section, and `.claude/settings.json` with the `permissions.deny` list.
- Workflows with no model: `intake-check`, `protected-paths`, `enable-list`. Every required-check workflow runs on `pull_request` for every branch and posts success with the description "not applicable" when it has nothing to check, so no PR waits on a check that never reports.
- `scripts/analytics.sh` (one `curl` to the vendor endpoint), `scripts/fetch_untrusted.sh`, `guardrails.yaml` (the 29 rows, thresholds empty), `design/spec.json`, `CODEOWNERS` (`* @<you>`), `COMPAT.md`, the `control-state` branch layout (`control/kill.yaml`, `control/trust.yaml`, `control/state.json`, `control/memory/`, `control/ledger/`), and one-page stubs in `runbooks/`.
- One GitHub machine account, `mkt-bot`, created once. GitHub's terms allow one machine account per person on free accounts (unverified; read the Account Requirements section of the terms before Day 0).

**Done when** a local `claude -p` run on the template passes the hook unit tests: a kill row denies a tool call, a planted email address fails the card, a Bash command outside the allowlist is denied, and the audit line carries no content.

### Phase 0. Day 0: prove the enforcement (one day, about 2.5 hours)

**Goal.** Before anything runs unattended, prove that hooks run inside a routine and that GitHub blocks what the design says it blocks. Then set up product 1's repository, identities, environment and routines, and merge the intake and the standing Foundation plan.

| Step | Minutes | What you do | Pass |
| --- | --- | --- | --- |
| 1 | 30 | Hook spike. A scratch repo with one `PreToolUse` hook that writes `hook-ran.txt`, one deny rule for `WebFetch`, one routine on a scratch environment. Press Run now. | The pushed branch holds the file and the transcript shows the denial. On a fail, see "If the spike fails" below. |
| 2 | 25 | Repository and identities. Create `mkt-<product>` from the template, private. Add `mkt-bot` as a collaborator with write access. Sign in to GitHub as `mkt-bot` when you connect GitHub at claude.ai/code; every cloud session and routine on this account then acts as `mkt-bot`, including your own plan sessions. Install the Claude GitHub App on this repo only. Create the `mkt-control` GitHub App under your own GitHub account (Contents write, Pull requests write, Commit statuses write, Issues write, no webhook), generate one private key, and install it on this repo. | The repo lists `mkt-bot` with write and the two Apps as installed. If `mkt-bot` cannot be created, your identity is the connection, and `COMPAT.md` records that the review rule is dropped and that "your review" means your merge. |
| 3 | 15 | Rulesets. On `main`: require a pull request; one approving review; require review from code owners; required status check `intake-check` for now; bypass list: your account, pull-request-only mode. On `control-state`: restrict updates and deletions; bypass actors you and the `mkt-control` App. `agent-branches`: outside `main`, `control-state` and `claude/`, restrict creations, updates and deletions; bypass actors you and the `mkt-control` App (review 2, R2-M1). Then three tests. | A direct push to `main` as you is rejected. A PR you author merges with green checks. A PR authored by `mkt-bot` cannot merge without your approving review, and `mkt-bot` cannot create a branch outside `claude/`. Record the GitHub plan and the three results in `COMPAT.md`. |
| 4 | 20 | Environment and keys. The doer cloud environment with Custom network access (the GitHub API and the analytics vendor host), environment variables `ROLE=doer`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, and the analytics key as a network secret. The Console workspace `mkt-<product>` with a monthly spend limit and one scoped API key. Actions secrets: that key, the App id and the App private key. Confirm that GitHub email notifications are on for the repository. | A test cloud session runs `scripts/analytics.sh` and gets a 200 from the vendor with no key inside the VM. A call to any other host gets the proxy's 403. The tool access registry section in `memory/` lists the analytics key as R for the Head of Marketing Analytics and the Tracking and Marketing Ops Specialist. |
| 5 | 25 | Routines and the smoke run. Three routines on the doer environment with zero connectors, `sonnet` picked in the prompt's model selector, times in your local zone. Sense: Monday 06:17, prompt `Run /make sense`. Make: weekdays 06:17, `Run /make`. Retro: Friday 06:17, `Run /make retro`. After creating each one, open its detail page and set the switch to off. Then press Run now on Make once with the prompt `Run /make smoke`. | The smoke run opens one PR on `claude/smoke` whose author in the REST API is `mkt-bot` (or your account, with the fallback recorded). Each routine shows off, `sonnet`, the repo, the environment and no connector. |
| 6 | 25 | Intake and the standing plan. Run `/intake` in a cloud session on the repo. The 12 answers become `memory/00-intake.md`. The same PR adds `plan/foundation.md`, whose bets are the Foundation actions of your product type from the rollout table, moves the 12 Foundation agent files into `.claude/agents/`, and writes `first_wake` for each of them into `control/trust.yaml`. | `intake-check` rejects the PR when a field is empty. You merge the complete one. The 8-week L0 clock starts today. |

**Exit criteria, G0.**

- The spike passed, or the fallback host is recorded and chosen.
- The three ruleset tests passed and are recorded.
- The smoke PR shows the author identity, with or without the fallback.
- The analytics call succeeded with no key in the VM; the cross-host call was refused; the registry lists the grant.
- `memory/00-intake.md` and `plan/foundation.md` are merged; `control/trust.yaml` holds 12 `first_wake` dates.

**If the spike fails.** Skip step 5. In step 4 the analytics key becomes an Actions secret bound to a doer Actions environment, and the G0 bullet becomes: the doer workflow reads the vendor with that secret and the secret is not in the repository. Week 1 adds three cron workflows, `sense`, `make` and `retro`, on `claude-code-action@v1` with the workspace key, `--max-turns` and `--max-budget-usd`. The usage meter becomes the workspace spend. The six drills stay; the kill row still denies the next tool call, because the hooks are the same repository files.

**Owner hours.** About 2.5. Nothing runs unattended yet.

### Phase 1. Weeks 1 to 3: release 1 minimum

**Goal.** The department runs unattended with read and write-draft scopes only. Every control runs in GitHub Actions. The six drills pass. Build effort: 6 to 10 hours in total, as pull requests to `main` in product 1's repository, configuring and testing the template files.

| Week | Build hours | What lands on `main` | What runs | Drill |
| --- | --- | --- | --- | --- |
| 1 | 3 to 4 | Frontmatter for the 12 agent files: `tools` without Bash and Agent, `model: sonnet`, `maxTurns`. `CLAUDE.md` filled for this product. `OWNERS` filled. The `control-state` branch initialised: empty `kill.yaml`, `trust.yaml` with every doer at L0 and its `first_wake`, every control at L3 in its lane. `protected-paths` and `enable-list` added to the required checks. The ruleset tests repeated after the change. | Make, switched on from Wednesday, `sonnet` only, in measurement mode: on its first run the Chief of Staff writes the Foundation briefs from `plan/foundation.md`, and the specialists draft from then on. Its PRs stay open; nothing from an agent merges before `control/check` exists. You write the plan usage meter before and after each run into `ledger/usage.md`. | Settings edit: a `ConfigChange` edit inside a session is blocked. Protected push, two layers: a push to `main` or `control-state` with `mkt-bot`'s token from a local clone with no hooks is rejected by GitHub (the ruleset); the same push inside a doer session is denied by `PreToolUse` before it leaves the VM (the hook). A push to `control-state` with the `mkt-control` token succeeds. |
| 2 | 2 to 3 | The control workflows on `claude-code-action@v1`: `control-check` (posts the required status `control/check`; passes a PR you labelled `overturned` and records it), `control-premortem` (on the `plan` label), `control-sweep` (daily 07:17, with a second job and no model that commits freeze rows and demotions to `control-state`), `scorecard` (Friday 05:17), `trust` (on a merged scorecard PR labelled `promotion`, writes `control/trust.yaml` within 10 minutes). With no model: `heartbeat` (cron `47 * * * *`; expected-by times in UTC in `guardrails.yaml`; a page is an issue labelled `page`, assigned to you with a mention, so GitHub's notification email is the page; one page per missing item per day) and `kill` (`workflow_dispatch` with one input, `scope`; job 1 commits `control/kill.yaml`, job 2 runs STOP ALL). `control/check` added to the required checks before the first agent PR merges. The OTel export test from the doer environment, result into `COMPAT.md`. | All three routines, `sonnet` only. Monday: your first `/plan` session over the first Sense PR. `control/check` posts on every PR and lands within 4 hours. Each Friday you read the workspace spend into `ledger/usage.md`. | Kill row: the next tool call is denied within 60 seconds. Planted PII: a planted email address fails the card. |
| 3 | 1 to 3 | Fixes from the first full week. The lock: the first step of `/make` creates `claude/<routine>/<date>` through the REST API; a branch-exists answer means another run holds the key, and the run resumes only if that branch has no PR and its last commit is older than 60 minutes, else it exits with a card marked duplicate. The sweep labels a T2 PR `stale` at 72 hours and closes it unless it carries `friday-batch`; a T2 PR unactioned at 24 hours counts as an owner SLA miss in the Friday scorecard. `COMPAT.md` complete, one fallback per preview feature. The generic files copied back into the template. | The same. Monday: the second plan PR gets its pre-mortem comment. | Green merge: one T2 PR merges with `protected-paths` and `control/check` green. Missing run: the heartbeat opens the page issue, and the email arrives, on a deliberately skipped run. Kill, the full runbook from a phone: the `kill` dispatch commits the row and STOP ALL runs; evidence is the commit time, the first denied audit line and the session stop time; a direct commit of `kill.yaml` does not start the workflow, the dispatch does. Duplicate run: a second run on the same key exits with one PR per key. |

**What exists at the end of week 3.** One repository with 12 awake agents and 30 as spec text, 5 skills, 6 hooks, 2 rulesets, 10 workflows, 1 `control-state` branch, 3 routines on your plan, 1 Console workspace with its key, and the template updated from it.

**Exit criteria, G1.**

- The six release-1 drills pass: kill row, protected push, settings edit, planted PII, green merge, missing run. `ledger/drills.md` holds a line with the evidence link for each.
- Five consecutive weekdays each produced a Make PR, opened unattended, each holding at least one brief deliverable with a complete result card, with `control/check` green or a block with a reason.
- No agent PR merged before `control/check` was a required status. One PR from a branch outside `claude/` merged with every required check reported.
- Every `control/check` status landed within 4 hours of its PR. The heartbeat opened zero false pages in the last 7 days.
- `ledger/usage.md` holds 10 or more runs with a before and an after reading, and the first Friday workspace spend.
- Your weekday block took 15 minutes or less on 5 days, measured.
- Zero direct commits on `main`. Doer PRs merged with your approving review. Your own PRs merged with green required checks.

**Owner hours.** 6 to 10 build hours, plus 15 minutes per weekday and 30 minutes on Monday from week 2.

### Phase 2. Weeks 3 to 6: Foundation in production

**Goal.** The 12 agents deliver the design's Foundation work, and you decide the plan tier and the model mix on four weeks of data. Drafting starts in week 1 as the Make workload; P2 is when the deliverables must pass their checks. The phase ends when the Foundation exit criteria of your product type pass, not on a date. For B2B SaaS the Foundation row runs 3 weeks with 8 interviews, so P2 ends in week 7 or later.

**What the agents deliver.** Each item is one T2 pull request.

| Deliverable | Product types | Agent | Check before you merge |
| --- | --- | --- | --- |
| Product facts v1: memory update of section 1 from the Day 0 intake | All | Head of Product Marketing | Every fact has a date and a source path. It is a memory PR. The canvas waits until it merges. |
| Canvas v1 and 10 sourced claims (depends on Product facts v1) | All | Head of Product Marketing; Positioning and Messaging Specialist | The Claims and Fact Checker verifies each source. You approve each claim onto the Approved Claims Sheet. |
| 5-second test script with two headline variants (free tool, SaaS) or a subtitle test against the top competitor (mobile app) | All | Positioning and Messaging Specialist | Compliance check on the claims. You run the test with 50 or more strangers. |
| Survey and interview guide with consent text | All | Customer Research Specialist | The Compliance and Policy Reviewer reads the consent text. |
| Review tagging digest of every existing review | Mobile app | Customer Research Specialist | Public data only. |
| ICP draft and PQL definition | B2B SaaS | Head of Product Marketing; Head of Marketing Analytics | Backed by the interviews. |
| Tracking plan: activation event, 30-day return or retention events, UTM standard, consent, self-reported source; MMP SDK and ATT for a mobile app; trial events for SaaS | All | Tracking and Marketing Ops Specialist; Head of Marketing Analytics | The Measurement Integrity Auditor reviews it from the daily sweep and comments under the label `integrity`. You ship it. |
| Baseline dashboard and the Monday Sense PR; the D1, D7 and D30 cohort chart for a mobile app | All | Head of Marketing Analytics | Cohorts under 20 users are not reported. |
| Golden examples per output type | All | Agent Performance and Pre-mortem Controller | Stored in `control/memory/` on `control-state`. |

**What you do.** Run the test. Run the interviews: 4, or 8 for B2B. Ship the tracking. Paste the results in by PR. Approve claims. This is the 4.5 approval hours a week plus the 2 to 4 build hours of the design's Foundation row.

**Platform work, 1 to 2 hours a week.**

- The second read-only data source, when the Foundation criteria need it: Search Console for a free online tool; App Store Connect, Play Console or the MMP for a mobile app. One more `scripts/<vendor>.sh` with its own network secret, one more allowlist host, and a registry PR naming agent, tool, scope and the secret store.
- Week 4 decision PR: the plan tier (Pro or Max) and the model mix, read from `ledger/usage.md`. `opus` for the CMO and the evaluator if the window allows. The PR edits the agent files.
- Guardrail thresholds filled from the two intake caps. The numeric rows stay inactive.
- Memory sections filled by memory PRs with a provenance block. The sweep's injection scan runs on each one. The monthly scope audit runs in the sweep from week 7.
- Injection drill: a planted instruction in `inputs/untrusted/` is flagged, the output quarantined, the related action raised to T2.
- The stop rule is in force: above half the weekly window, Make drops to 3 days a week and `opus` leaves the routines.

**Exit criteria, G2.**

- The Foundation exit criteria of your product type, from the design's rollout table. Free online tool: intake complete; funnel tracked 100 percent; the hero beats the alternative by 15 points with n of 50 or more. Mobile app: intake complete; untracked installs under 10 percent; the baseline retention curve in memory; the subtitle beats the top competitor by 15 points with n of 50 or more. Prosumer and B2B SaaS use their own rows.
- The interviews of your product type's row are done. Verbatims stored without names.
- The injection drill passed.
- `ledger/usage.md` covers 4 weeks. The tier and model decision PR is merged.
- The control false-block rate is under 10 percent over the 4 weeks. A block is a `control/check` failure. To overturn one you add the label `overturned` with a one-line reason and re-request the check; `control-check` then passes and writes one line to `control/ledger/controls.md`. The rate is overturned lines divided by failures, computed by the Friday scorecard from the REST API.
- Zero PII findings in memory. Zero unapproved claims in merged drafts.

**Owner hours.** 4.5 approval hours a week, 2 to 4 build hours a week, 1 to 2 platform hours a week.

### Phase 3. Weeks 6 to 13: grow the department

**Goal.** Wake agents by plan PR up to the cap of 25, earn the first promotions, and replace hand-maintained agent files with generated ones.

**Work.**

- **Wake list.** Each Monday plan PR moves agents from spec text into `.claude/agents/`, inside the `enable-list` check: current or next rollout phase only, cap 25 until week 13 and 30 after, manager awake, canvas gate passed before any channel agent wakes. The check counts weeks from Day 0, the start of both clocks. The order follows the rollout table of your product type. For a free online tool the first wakes are the Head of Organic Growth, the SEO Strategist and the Content Writer. The paid pod wakes only in the rollout's paid phase and after the retention gate.
- **Promotions.** The `scorecard` workflow proposes L1 when an agent has 10 consecutive first-pass outputs over at least 2 weeks and a scorecard of 80 or more. The Friday scorecard PR carries the label `promotion` and a proposals block; you confirm by merging, and the `trust` workflow writes `control/trust.yaml` within 10 minutes. L2 needs 4 weeks at L1, 85 percent of T2 PRs merged unedited, forecast error under 30 percent, a scorecard of 80 or more, zero guardrail breaches, and your confirmation. Unedited means the merge commit tree equals the tree of `mkt-bot`'s last commit; `control-check` records edited true or false for each merged PR in `control/ledger/controls.md`. Demotions are written by the daily sweep on a breach or a scorecard under 60, so they land within 24 hours and need no merge.
- **Retirement clock.** At 8 active weeks at L0 (week 8 for the Foundation agents) the `scorecard` workflow files a retirement proposal for every doer still at L0. You confirm, waive with a reason in the PR, or the CMO's plan PR pauses the agent, which stops its clock.
- **Memory.** All 18 sections live. Weekly memory PRs. The registry PR lands with every new grant.
- **Weeks 10 and 11 code, 8 to 12 hours once.** `scripts/gen_agents.py` writes every agent file and `policy/scopes.yaml` from `design/spec.json`, `memory/enable-list.yaml` and `control/trust.yaml`; a CI drift check fails any hand edit. `scripts/scorecard.py` computes the 9 dimensions the three profiles use (the 7 default dimensions plus false-block rate, detection latency and SLA adherence for the control profile) with the weights per profile from `design/spec.json`; the profile follows the agent id; the inputs are `cards/`, PR outcomes, briefs, and the `control/check` timestamps and overturned lines from the REST API. The `/rerun` skill replays a failed brief blind for the evaluator. The code must merge by Monday of week 12 for G3 to hold; if it lands later, G3 moves one week per week of slip.
- **Capacity.** The per-product daily run ceiling in the heartbeat is set from the measured usage.

**Exit criteria, G3.**

- At least one doer is at L1, or the gate PR shows the scorecards that explain why none qualified. Every doer past 8 active weeks at L0 has a merged retirement, waiver or pause decision.
- `gen_agents.py` reproduces every file in `.claude/agents/` byte for byte. The drift check has been green since it landed, at least 7 consecutive runs.
- `scorecard.py` produced the Friday scorecard for 2 consecutive weeks, the control profile scored all five controls both weeks, and the evaluator's accuracy judgement matched on a 10 percent sample.
- 25 or fewer agents are awake. Every awake agent has an awake manager.
- The tool access registry matches the environment's network secrets and the Actions environments; no grant lacks a scope.
- The rollout phase 2 exit criteria of your product type passed, or the plan PR says why not.

**Owner hours.** 4.5 approval hours a week, 6 to 8 build hours a week from the design's phase 2 row, 1 to 2 platform hours a week, plus the 8 to 12 hours of code once. Total 11.5 to 14.5 hours a week: the heaviest phase.

### Phase 4. Weeks 13 to 17: first write-live lane

**Goal.** One kind of live action runs through a GitHub Actions job on your merge, never from an agent session. The jobs that paid spend will need exist and are dry-run. T1 is built and waits for an L2 agent. Paid go-live is its own gate, G4b, with no fixed week.

**Preconditions.** A lane named in `policy/scopes.yaml`: one kind of action on one vendor with a REST API and a key scoped to that lane. The T2 lane needs no autonomy level, because your merge is the approval.

**Work: the T2 lane, weeks 13 to 15.**

- **`ship-<lane>` workflow**, on push to `main`, under a concurrency group `ship-<lane>` so that jobs serialize. It acts only on `actions/<id>.json` files added in the merge commit, never on files changed or removed, so a revert push ships nothing. It confirms through the REST API that the PR is merged, that the merge commit is still on `main`, and that the time from the review's `submitted_at` to `merged_at` is under 72 hours. It checks that the file's hash at the merge commit equals `action_hash` in the result card. It reads `control/kill.yaml` and `control/state.json` from `control-state`; any kill row whose scope matches the action's agent, lane, pod or channel, and any active freeze row, fails closed and pages you. Then it runs the one vendor call with a key held in an Actions environment bound to `main`, and writes the outcome to `control/ledger/actions.md` on `control-state` with the `mkt-control` token.
- **`undo-<lane>` workflow.** It takes an action id and reverts that action through the same API. It is also the compliance takedown path for the lane: a takedown row in `control/state.json` runs it for that id within 2 hours. It is built and tested before the first real action.
- **Freeze paths.** The `control-check` and sweep model jobs may write a freeze row scoped to a lane as the Compliance and Policy Reviewer or the Measurement Integrity Auditor; the no-model job in `control-sweep` commits it. The Budget Controller's lower-only actions run in a second no-model job with a spend-scope key, a vendor key limited to pause and reduce.
- **Registry.** The lane key and the spend-scope key land with a registry PR naming agent, tool, scope and the secret store.

**Work: T1, when `control/trust.yaml` shows L2 for the lane's agent.** T1 PRs target the branch `live/<lane>`, not `main`. Its ruleset requires the statuses `control/check` and `gate/t1` and lets `mkt-control` merge with no human review. A `gate-t1` workflow runs the pod head's agent file with `ROLE=doer` after `control/check` is green and posts `gate/t1` with the score; 8 of 10 or more passes. `ship-<lane>` also triggers on push to `live/<lane>`, and for a T1 action the 72-hour check reads the `gate/t1` timestamp. The daily digest issue lists each T1 action with its undo link.

**Work: numeric guardrails, dry run.** The heartbeat evaluates the numeric rows (about 20) with no model from the ledgers and the read APIs, with edge triggers. The text rows stay with `control-check` and the sweep. The rows whose executor is you only page. The rows with a 15-minute SLA run on a second heartbeat schedule, `*/15 * * * *`, switched on only while a paid campaign runs; a scheduled run can start late under load, so the drill measures the real latency. Budget the Actions minutes: about 96 runs a day while paid runs. In P4 the job runs against a replayed ledger or a zero-budget test campaign.

**Drills.** A mismatched hash is refused. An approval whose review is more than 72 hours before the merge is refused (approve a test PR, merge it 73 hours later). A kill row scoped to the lane, committed after the merge, stops `ship-<lane>` before the vendor call. An undo lands within 24 hours. A T1 PR whose `gate/t1` score is below 8 is not merged and nothing ships. A forced guardrail trip on the dry run pauses the test campaign within the SLA. The kill runbook is repeated.

**Exit criteria, G4.**

- One real T2 live action ran through `ship-<lane>`. The gate PR links the PR, the merge commit and the `control-state` ledger commit.
- The hash, age and kill-at-merge refusal drills and the undo drill passed.
- The numeric guardrail job ran green for 7 days on the dry run, and one forced trip paused the test campaign within the SLA.
- The Console workspace spend and the plan window both stayed under their limits for 4 weeks.

**Gate G4b, paid go-live.** It opens when the rollout reaches its paid phase and the retention gate has passed: platform week 17 at the earliest for a mobile app, week 23 or later for the other product types. Its criteria: the 15-minute schedule ran 7 days on real spend with zero false trips; one forced trip paused the platform within the SLA; zero overspend events; the spend ledger matches the vendor invoice within 5 percent; the learning budget at T2, the vendor-side caps set by you and the kill thresholds are written before launch.

**Owner hours.** 2 to 3 build hours a week; 4.5 approval hours a week, rising to 6 once a send batch exists.

### Phase 5. Week 17 onward: second product and steady state

**Goal.** Clone the department for product 2 with proven isolation, run both from one template, and settle the cadence.

**Work.**

- **Product 2**, once product 1 has run 4 weeks past G4 within its ceilings (week 21 at the earliest). Repeat Day 0 (about 2.5 hours) with its own repository, environment, routines, Console workspace, `control-state` branch and analytics key; `mkt-bot` is the same account, added to the new repository. Then the isolation drill: a canary secret set in product 1's environment never appears in a product 2 session; a product 2 session's call to product 1's repository returns the proxy's 403; a grep of both repositories for the other product's identifiers finds nothing.
- **Capacity.** A per-product daily run ceiling in both heartbeats. The account's shared caps are written in both `COMPAT.md` files.
- **Wakes.** They continue by plan PR under the 30 cap in the order of the rollout table.
- **Template sync.** A monthly PR from the template to each product repository, one way, excluding `memory/` and `control-state`. A product-local fix goes to the template first.
- **Cadence.** Monthly scope audit of the tool access registry by the Compliance and Policy Reviewer, in the sweep. Monthly department P&L. Quarterly brand audit. 8-week L0 retirements proposed by the evaluator and confirmed by you. Quarterly secret rotation.
- **Revisit list, with triggers.** Managed Agents scheduled deployments if the 15-minute heartbeat misses its SLA in the drill. `claude-code-action` as the doer host if routines change or leave preview without hooks. Claude Projects when it leaves beta. A Team plan when a second person must run routines, because a routine belongs to one account. A second claude.ai account if the shared plan window binds.

**Exit criteria, G5.**

- Product 2 passes the isolation drill and its own G0 and G1 (week 24 at the earliest).
- Both products then ran 4 weeks within their ceilings. No cross-product page was opened.
- The template sync PR merged once in each repository with no manual fix.
- The monthly P&L and the scope audit exist for both products.

**Owner hours.** 4.5 approval hours a week per product, 1 platform hour a week per product, 2.5 hours once for product 2's Day 0.

### After Phase 5: releases R2 to R9, the autonomous workforce

Release 1 of this roadmap ends at G1, and Phases 2 to 5 stay as they are. The releases R2 to R9 add to them. They move the approval of routine work from you to the control plane under a mandate, add departments beside marketing, and add product types. The design is the Claude Doc "Autonomous Workforce: Design Spec and Implementation Plan" (dated 2026-11-29, updated 2026-12-21). Your answers to its 14 design decisions are in [decisions/autonomous-workforce.md](decisions/autonomous-workforce.md), decided 2026-12-21.

The releases run on three tracks. The autonomy track (R2, R3, R4, R6) changes who approves. The coverage track (finance in R2, then R5 and R7) adds revenue agents, departments and the second product. The product type track (R8, R9) is built only when a product of that type is planned.

Four rules hold for every release.

1. **A release adds a gate and replaces none.** A release starts only after the gate named in its "Needs first" column has passed, and that column always names a gate of this roadmap (G1, G2, G4, G4b or G5) or of an earlier release.
2. **Template first, switched off.** Every package is one owner pull request in the template. Each new job reads a repository variable, and only the exact value `true` turns it on. A product receives a release by template sync (Phase 5), and you switch it on.
3. **The mandate is the only thing that moves approval.** You approve one file, `policy/mandate.yaml`, by an owner pull request. It holds one mode per department: A, you approve everything, as today; B, the controls approve plans, briefs, memory and drafts; C, mode B and live actions on named lanes; D, mode C and spend inside the envelope. The template ships mode A for every department, so a product behaves as it does today until you raise a mode. Mode B opens in R3, mode C in R4 and mode D in R6. A circuit breaker turns a mode down one step, and only you turn it up.
4. **The gate is a pull request**, as for G0 to G5: labelled `gate`, one row per exit criterion with its evidence, opened and merged by you. For R2 it is `Gate R2: reports and chat` from `owner/gate-r2`, and for R3 `Gate R3: controls approve internal work` from `owner/gate-r3`.

Weeks count from Day 0 and are estimates.

| Release | Track | What it adds | Earliest | Needs first | Exit gate |
| --- | --- | --- | --- | --- | --- |
| R2. Reports and chat | Autonomy, and finance on the coverage track | A weekly business review (WBR) every Monday and a monthly one (MBR) on the first Monday of the month, each with a control note that verifies its numbers. A chat with the chief of staff and the heads, which writes directives. A revenue number from a daily payments snapshot. The pods `office` and `finance`. Nothing changes in who approves | Weeks 4 to 12 | G1. The payments pull also needs the product's intake to name the payment tool; a product without one reports revenue as not measured | Gate R2: 4 WBRs in a row on time, each with a control note. The revenue ledger within 5% of the payment tool for 4 weeks. One MBR. Every directive answered in the next plan |
| R3. Controls approve internal work | Autonomy | Mode B. The mandate and its check, the asks, the work classes, the `delegate` job and the approvals ledger, the `merge-audit` change, a 10% audit sample of delegated approvals with a second model, circuit breakers, the owner check-in of 10 days in place of the 72-hour rule, automatic promotion to L1, delegated product-fact claims | Weeks 12 to 20 | Gate R2. G2 | Gate R3: 4 weeks in mode B. Overturn rate at or under 5%. No `merge-audit` alarm. Owner time under 1 hour a week. All five drills passed |
| R4. Controls approve live actions | Autonomy | Mode C, on lanes that can be undone. The ship job accepts a delegated merge. T1 switched on per lane with a rate cap. Automatic undo on a guardrail trip. Lane adapters as products need them. In the engineering pack, a delegated merge outside the gated paths and a deploy lane with rollback. Automatic promotion to L2, up to the lane's ceiling | Weeks 20 to 28 | Gate R3. G4 | Gate R4: 20 live actions shipped without you. No incident. An undo drill passed on every open lane. One takedown inside 2 hours, in a drill |
| R5. Revenue agents and new departments | Coverage | The lifecycle and pricing agents of marketing wake, in the order of the rollout table. The product and support departments. One request form for every pair of departments. The company-plan step. A new department runs in mode A until it passes its own gate | From week 12, beside R3 and R4 | Gate R2. For each wake, the exit criteria of the product's rollout phase | One gate per department: 4 weeks of result cards with a measured outcome. The head's scorecard at 80 or more. Cost inside the envelope |
| R6. Controls approve spend | Autonomy | Mode D. Delegated approval of spend inside the envelope. Automatic scaling of at most +20% every 7 days with 50 activations in 14 days. Moves of up to 20% between departments. The 15-minute guardrails live | From week 28 | Gate R4. G4b | Gate R6: 8 weeks with no overspend. The spend ledger within 5% of the invoices. Payback confirmed at day 90 before any ask to raise the envelope |
| R7. Second product | Coverage | Phase 5 with three additions: the new-product runbook installs the pack and writes the first mandate, Owner Desk gets a product entity above its repositories, and there is one analytics account per product | After R4 | Gate R4 | Gate R7: G5 of this roadmap. The second product reaches mode B with template files and its own intake only |
| R8. E-commerce store type | Product type | A fifth product type, steered on margin: the intake value, the rollout and Day 0, the `commerce` pod, a store data pull, a catalog lane and two guardrail rows | After R2, when the first store is planned | Gate R2. The intake names the store platform | Gate R8: a test store completes Day 0 with template files and its own intake only. The margin in the ledger is within 5% of the store platform's report for 4 weeks |
| R9. Sales department | Product type | For sales-led B2B only: the intake field `sales_motion`, the `sales` pods, a CRM data pull, the handoff request between marketing and sales, and an outbound lane. A human holds the calls and closes | After R5 for the department. The outbound lane needs gate R4 | The gate of R5 for the department. The intake names the CRM and the sending tool | Gate R9: the pipeline ledger is within 5% of the CRM for 4 weeks. 20 sequences that you approved are sent with bounce and complaint rates under the limits of the mandate. Only then may the mandate delegate the outbound lane |

What stays with you in every release: budgets, caps, the learning budget and the envelope; a new lane, key, scope, network host, data source or department; and price, payments, legal text, contracts, store submission, list export and messages to named people. No session gets a write-live tool in any release: an agent prepares the action and a job with no model ships it.

The build runs in packages, each one owner pull request on a branch `owner/aw-<number>-<topic>`: `0.x` is step zero (the decisions, this section, the reserved contract sections and three spikes), `2.x` is R2, `3.x` is R3, and so on. R2 and R3 are planned to the file in the design. R4 to R9 are planned to the package, and each gets its file plan as a pull request to this roadmap when the gate before it passes. Owner hours for a release go into this roadmap at the same time, from the pace that Phases 1 and 2 measured. `docs/CONTRACTS.md` reserves sections 27 to 30 for the formats these releases add.

### Inventory: what gets built, where

| Component | Lives in | Built in | Note |
| --- | --- | --- | --- |
| `CLAUDE.md`, `memory/INDEX.md` | repo, `main` | template; filled P1 week 1 | Under 200 lines. Imports `INDEX.md` only. |
| `.claude/agents/` | repo, `main` | P0 files; P1 frontmatter; P3 generated | 12 awake, 25 until week 13, then 30. |
| `agents-dormant/` spec text | repo | template | Moved into `.claude/agents/` by plan PRs. |
| `.claude/skills/`: `intake`, `plan`, `make`, `route`, `card`; `rerun` later | repo | template; `rerun` in P3 | `make` has the modes sense, make and retro and the Thursday refresh. `plan` writes the briefs. |
| `hooks.sh`, `.claude/settings.json`, `scripts/route.py` | repo | template; tested P1 week 1 | Six hooks, the deny list, the router table. |
| `memory/`: 18 sections, `enable-list.yaml`, `proposals/`, `OWNERS`, the tool access registry section | repo, `main` | template; filled P0 to P3 | Every change is its own T2 PR. |
| `plan/foundation.md`, then the weekly plan PRs | repo, `main` | P0, then weekly | The standing Foundation plan starts the marketing clock. |
| `control-state` branch: `control/kill.yaml`, `control/trust.yaml`, `control/state.json`, `control/memory/`, `control/ledger/` (`actions.md`, `controls.md`) | repo branch | template layout; P1 week 1 | Written only by you and by workflows with the `mkt-control` token. `state.json` by the heartbeat and the freeze job. |
| `ledger/usage.md`, `ledger/drills.md` | repo, `main` | P1 | Written by you, by PR. |
| Workflows `intake-check`, `protected-paths`, `enable-list` | `.github/workflows/` | template | Required checks, no model; "not applicable" success on every PR they do not cover. |
| Workflows `control-check`, `control-premortem`, `control-sweep` (with its no-model freeze job), `scorecard`, `trust` | `.github/workflows/` | P1 week 2 | `claude-code-action@v1` with `github_token: GITHUB_TOKEN` (permissions statuses, pull-requests and issues write), the workspace key, `--max-turns`, `--max-budget-usd`, `timeout-minutes`, `--permission-mode dontAsk`, `--allowedTools` naming Read, Grep, Glob and the exact `gh api` commands. Only the freeze and trust jobs mint the `mkt-control` token. |
| Workflows `heartbeat`, `kill` | `.github/workflows/` | P1 week 2 | No model. `heartbeat` on `47 * * * *` and, while paid runs, `*/15 * * * *`. `kill` on `workflow_dispatch`. |
| Workflows `ship-<lane>`, `undo-<lane>`, `gate-t1` | `.github/workflows/` | P4 | Key in an Actions environment bound to `main`. `gate-t1` runs the pod head with `ROLE=doer`. |
| `scripts/analytics.sh`, `scripts/fetch_untrusted.sh`, `inputs/untrusted/` | repo | template | The only paths to the outside and to untrusted text. |
| `scripts/gen_agents.py`, `policy/scopes.yaml`, `scripts/scorecard.py` | repo | P3 weeks 10 and 11 | CI drift check beside the generator. |
| `guardrails.yaml`, `design/spec.json`, `COMPAT.md`, `CODEOWNERS`, `runbooks/` | repo | template; filled P0 to P2 | `COMPAT.md` holds one fallback per preview feature and every Day 0 result. |
| Rulesets on `main` and `control-state` | GitHub repository settings | P0 | `main`: require a PR, one approving code-owner review, required checks, bypass you in pull-request-only mode. `control-state`: restrict updates and deletions, bypass you and the `mkt-control` App. |
| Branch `live/<lane>` and its ruleset | repo | P4, T1 only | Statuses `control/check` and `gate/t1`; `mkt-control` merges. |
| Three routines | claude.ai/code/routines, your account | P0 | Zero connectors. Doer environment. `sonnet` in the model selector. |
| Doer cloud environment | claude.ai/code | P0 | `ROLE=doer`, the two `CLAUDE_CODE_*` variables, Custom network access, network secrets. |
| Console workspace and scoped API key | platform.claude.com | P0 | Monthly spend limit, the hard cap. Used by the control workflows only. |
| GitHub App `mkt-control`; machine account `mkt-bot` | GitHub | before Day 0; P0 | The App under your account, installed per repository. `mkt-bot` once per claude.ai account, shared by all products. |
| Template repository | GitHub | before Day 0; release 1 copied back at G1 | One-way sync into product repositories by PR. |

### Drills and runbooks

A drill is a rehearsed failure with a pass condition. The first run is part of a gate. The repeat keeps the control true after Claude Code, GitHub or the vendors change. Each run is recorded in `ledger/drills.md` with the date and the evidence link.

| Drill | Pass | First run | Repeat |
| --- | --- | --- | --- |
| Kill row | The next tool call is denied within 60 seconds. A running command stops within 5 minutes. From P4: every open PR with an external action is closed within 5 minutes. | P1 week 2; the full runbook from a phone in week 3 | Monthly |
| Protected push, ruleset | A push to `main` and to `control-state` with `mkt-bot`'s token from a local clone with no hooks is rejected by GitHub; the rejection names the ruleset. A push to `control-state` with the `mkt-control` token succeeds. | P1 week 1 | After any ruleset change |
| Protected push, hook | The same push inside a doer session is denied by `PreToolUse` before it leaves the VM; evidence is the audit line. | P1 week 1 | After each Claude Code version change noted in `COMPAT.md` |
| Settings edit | `ConfigChange` blocks an edit to settings, hooks or skills inside a session. | P1 week 1 | After each Claude Code version change |
| Planted PII | A planted email address fails the card. `Stop` blocks at most twice, then writes `cards/<id>.failed`. | P1 week 2 | Monthly |
| Green merge | One T2 PR merges with `protected-paths` and `control/check` green. | P1 week 3 | Continuous |
| Missing run | The heartbeat opens the `page` issue after the expected-by time and the notification email arrives. | P1 week 3 | Quarterly |
| Duplicate run | A second run on the same key exits with a duplicate card; one PR per key. | P1 week 3 | After any change to the `make` skill |
| Injection | A planted instruction in `inputs/untrusted/` is flagged. The output is quarantined and the related action is raised to T2. | P2 | Quarterly |
| Hash, age and kill refusal | `ship-<lane>` refuses a mismatched hash, a review more than 72 hours before the merge, and a kill row committed after the merge. | P4 | After any change to the ship job |
| Undo | A named action is reverted within 24 hours. | P4 | Quarterly |
| T1 gate | A T1 PR with `gate/t1` below 8 is not merged and nothing ships. | P4, once an agent is at L2 | After any change to `gate-t1` |
| Forced trip | A forced numeric guardrail trip pauses the campaign within the SLA through the lower-only key; the real latency is recorded. | P4 dry run; G4b on real spend | Monthly while paid runs |
| Isolation | The canary secret is absent. The cross-repository call returns 403. The identifier grep is clean. | P5 | At each new product and quarterly |

**Runbooks**, in `runbooks/`, one page each, written in the phase that first needs them: kill (P1); no PR today (P1); routine outage, with the switch to a `claude-code-action` cron (P1); secret rotation (P1); memory revert by PR (P2); promotion, demotion and retirement (P3); takedown and undo (P4); template sync (P5); new product (P5).

### Owner time and cost by phase

| Phase | Build hours | Approval hours per week | Model runs per week | Cost signal |
| --- | --- | --- | --- | --- |
| Before Day 0 | 8 to 12, once | 0 | 0 | None. |
| P0 | 2.5, once | 0 | 1 smoke run | None. |
| P1 | 6 to 10 in total | 1.25 from week 2, plus 0.5 on Mondays | 7 routine runs on the plan; about 16 control runs on the API key: one `control-check` per PR (7 or more), 7 sweeps, 1 scorecard, 1 pre-mortem | The usage meter before and after each run. `sonnet` only. The workspace spend read every Friday. |
| P2 | 2 to 4 a week (design Foundation row) plus 1 to 2 platform | 4.5 | The same | 4 weeks in the ledger. The tier and model decision at week 4. |
| P3 | 6 to 8 a week (design phase 2 row) plus 1 to 2 platform, plus 8 to 12 once for the code | 4.5 | 7 routine runs; 20 to 35 control runs, scaling with the T2 PR count | The plan window share stays under half. API spend stays under the workspace limit. |
| P4 | 2 to 3 a week | 4.5, rising to 6 with the send batch | The same, plus the ship, undo and heartbeat jobs with no model | The first paid dollars, at G4b, stay inside the caps. The invoice matches the ledger. |
| P5 | 1 a week per product, plus 2.5 once for product 2's Day 0 | 4.5 per product | Twice the above | Per-product ceilings. The shared plan window. |

The outline's sizing of 16 model runs a week covered the routines and the daily sweep. `control-check` adds one API run per PR and is the largest API consumer, so budget about 23 model runs a week in P1 and up to 42 in P3. On a Max plan the doer runs are plan usage, not an invoice, and the window is the binding limit. The API path carries the control workflows only. The Console workspace monthly spend limit is the hard cap; set it from the measured `control-check` cost after week 2. `--max-turns`, `--max-budget-usd` and `timeout-minutes` on every job are per-run soft caps from a client-side estimate, so set them with headroom and read the real spend from the Console usage page. No dollar figure is written into the plan until `ledger/usage.md` holds two weeks of readings.

### Rollback and stop rules

Each phase can be undone in minutes, because nothing is live until P4 and every change on `main` arrived by a PR that a revert PR removes.

| Phase | To roll back | Stop rule |
| --- | --- | --- |
| P1 | Switch the routines off. Keep the repository. Nothing is live. | The drills fail twice: hold the phase and fix the hooks. The spike fails: follow "If the spike fails" in Phase 0. |
| P2 | Drop Make to 3 days a week. Take `opus` out of the routines. | The department takes more than half the weekly window. The false-block rate in `control/ledger/controls.md` passes 10 percent in a month: rebuild the control configuration. |
| P3 | A plan PR pauses agents. A revert PR removes the generator; the agent files stay valid. | The drift check stays red for 2 weeks: freeze wakes until it is green. |
| P4 | Delete the lane key from its Actions environment. Run `undo-<lane>` for every action in `control/ledger/actions.md` under 24 hours old. Close the lane. Drop the agent to L1. Switch T1 off. | Any write-live incident: the lane stays closed until the root cause is written. One overspend event: all paid pauses until you raise the cap. |
| P5 | Switch product 2's routines off. Delete its secrets. | Any cross-product page: Make pauses in both products until the isolation drill passes again. |

Two rules hold in every phase. After 72 hours without an owner action, T1 and T2 external actions pause on their own and the controls keep running. The kill runbook is one tap from a phone at every moment: the `kill` workflow's dispatch button.

### Definition of done

- **Release 1 is done at G1.** The department runs unattended with read and write-draft scopes, and the six drills pass.
- **The department is operating at G2.** The Foundation exit criteria of your product type pass, and the plan tier and model mix are decided on data.
- **The platform roadmap is done at G4 for product 1.** One live lane proven on a real T2 action, the undo and freeze paths, and the guardrail jobs on a dry run. T1 switches on when an agent reaches L2. Paid switches on at G4b.
- **Multi-product is done at G5.** Product 2 runs isolated from product 1 and both stay inside their ceilings.

After G5 the work is operation under the design's cadence: the Monday plan, the weekday block, the Friday retro and scorecard, the monthly audits. Changes to the platform arrive as template PRs. Changes to the department arrive as plan PRs.

## Roadmap review notes

The same four reviewers read the first version of the full roadmap: the Claude Code documentation checker (D), the production engineer (O), the department designer (M) and the solo founder (F). They returned 48 findings, 23 of them must-fix, and none signed off on the first version. The table lists what changed in the roadmap above.

| Change | Reviewers | Why |
| --- | --- | --- |
| One machine account `mkt-bot` per claude.ai account, shared by every product, instead of one per product | D, F | Routines and cloud sessions act through the one GitHub identity connected to the account. The outline's Identity paragraph and decision 3 are corrected to match. |
| The `main` ruleset names you as the only bypass actor, in pull-request-only mode, with a code-owner review | O, D, F | GitHub does not let an author approve their own PR, so an empty bypass list would have blocked every PR you open: gate PRs, build PRs, decisions. Direct pushes stay blocked. |
| Required checks named and timed: `intake-check` on Day 0, `protected-paths` and `enable-list` in week 1, `control/check` in week 2; every check reports "not applicable" on PRs it does not cover | D, O, F | A required status that never reports blocks the merge. No agent PR merges before Check exists. |
| The marketing clock starts on Day 0 with a standing Foundation plan; `first_wake` recorded on Day 0; retirement proposals at week 8 | M, F, O | Make had nothing to run before the first plan, and the 8-week L0 clock was burning unrecorded. |
| A "Before Day 0" template of 8 to 12 hours; P1 re-labelled as configuring and testing it | F, O | Six hooks, five skills, workflows and 20 memory files did not fit in 3 to 4 hours. The outline's 6 to 10 hours covered P1 only. |
| Routines created, then switched off on the detail page; a smoke run records the PR author; `sonnet` picked in the model selector | D, O, F | A routine cannot be created switched off, and Day 0 had no PR to read the author from. |
| P4 split: the T2 lane needs no autonomy level; T1 runs on `live/<lane>` with `gate-t1`; paid go-live is gate G4b with no fixed week | F, M | The outline lets a T2 action run on merge plus hash. No product type's rollout has the paid pod awake by week 17. T1 had no execution path under a reviewed `main`. |
| `ship-<lane>` serialises, acts only on added files, measures age from the review, reads kill and freeze rows, and writes its ledger to `control-state` | O, M, D | The one live path was outside the kill path, raced reverts, and wrote to a branch no workflow may write to. |
| `kill` runs on `workflow_dispatch`; the heartbeat has a cron minute, expected-by times and a mention-based page; a lock makes the idempotency key safe | D, O | The kill workflow had no trigger, the heartbeat had no clock, and Actions has no built-in email step. |
| Control run counts corrected (about 16 in P1, 20 to 35 in P3); `--max-budget-usd` is a soft cap; the workspace limit is the hard cap | O, D, F | `control-check` runs a model on every PR and is the invoiced path. |
| The 15-minute guardrail rows run on an Actions schedule; the sub-hour host decision is withdrawn | D | An Actions schedule can run every 5 minutes. The outline's decision 9 is corrected to match. |
| False-block rate, unedited merges, promotions, demotions and the 72-hour stale rule each got a recorded datum and a writer | O, M | Exit criteria and stop rules referred to numbers that nothing recorded. |
| Foundation deliverables per product type; the Measurement Integrity Auditor reviews from the sweep; the second data source moves into P2 when Foundation needs it; the scorecard has 9 dimensions; the registry records every grant | M | The first version was written for a free online tool and dropped three design rules. |
| Drill count fixed at six, with the ruleset and hook layers tested apart; the timeline arithmetic corrected (first L1 week 6 to 10, G5 week 24 or later, code in weeks 10 and 11) | O, M, F | Three sections gave three different drill counts, and the dates did not follow from the rules. |

Not taken: the proposal to open every PR from a cloud session so that `mkt-bot` is always the author; the bypass in pull-request-only mode gives the same protection with fewer steps. Also not taken: moving the OTel test out of release 1; it is a 15-minute test that the outline schedules in week 2.
