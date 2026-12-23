# Phase 2: weeks 3 to 6

Your checklist for Foundation in production, from the merged G1 gate PR to the merged G2 gate PR ([roadmap](../docs/roadmap.md), Phase 2). The 12 Foundation agents deliver the design's Foundation work; you run the test and the interviews, ship the tracking, approve the claims, and decide the plan tier and the model mix on four weeks of data.

The phase ends when the Foundation exit criteria of your product type pass, not on a date: week 6 at the earliest, week 7 or later for B2B SaaS (its Foundation row runs 3 weeks with 8 interviews). Time: 4.5 approval hours a week, 2 to 4 build hours a week (the design's Foundation row) and 1 to 2 platform hours a week.

Nothing in this phase adds a write-live tool. Every change you make to `main` is an owner PR from a branch outside `claude/` (for example `owner/week4-decision`): wait for every required check to be green, then merge it with `scripts/owner_merge.sh <n>`, which refuses unless the PR is yours and every check on its head is green ([day0.md](day0.md) step 3, test B). Owner PRs get `control/check` "not applicable (owner PR)", so no control reads them: you are their only reviewer.

## What the agents deliver

Your product type is `product_type` in `memory/00-intake.md`. Each item is one T2 pull request from a `claude/` branch.

| Deliverable | Product types | Agent | Check before you merge |
| --- | --- | --- | --- |
| Product facts v1: memory update of section 1 from the Day 0 intake | All | head_pmm | Every fact has a date and a source path. It is a memory PR (label `memory`). The canvas brief names it under `## dependencies`, and Make holds the canvas brief until it merges. Version 1 comes from the intake alone; your dated notes go into Product facts v2 through your first /plan. A product made before this row (COMPAT.md item 233) gets it as a task of a weekly plan. |
| Canvas v1 and 10 sourced claims (depends on Product facts v1) | All | head_pmm; positioning_messaging_specialist | `claims_fact_checker` verifies each source in `control/check`. You approve each claim onto the Approved Claims Sheet (step 2 below). |
| 5-second test script with two headline variants (free tool, SaaS) or a subtitle test against the top competitor (mobile app) | All | positioning_messaging_specialist | Compliance check on the claims. You run the test with 50 or more strangers. |
| Survey and interview guide with consent text | All | customer_research_specialist | `compliance_policy_reviewer` reads the consent text. |
| Review tagging digest of every existing review | Mobile app | customer_research_specialist | Public data only, fetched with `scripts/fetch_untrusted.sh`. |
| ICP draft and PQL definition | B2B SaaS | head_pmm; head_analytics | Backed by the interviews. |
| Tracking plan: activation event, 30-day return or retention events, UTM standard, consent, self-reported source; MMP SDK and ATT for a mobile app; trial events for SaaS | All | tracking_ops_specialist; head_analytics | Add the label `integrity`: `measurement_integrity_auditor` reviews it from the daily sweep and comments. You ship it. |
| Baseline dashboard and the Monday Sense PR; the D1, D7 and D30 cohort chart for a mobile app | All | head_analytics | Cohorts under 20 users are not reported. |
| Golden examples per output type | All | agent_evaluator | Kept under `## Golden examples` in `control/memory/14-scorecards-trust-golden.md` on `control-state`. No workflow writes that file in release 1: when a merged output is the model for its type, add its path and the reason there yourself (an owner commit, as in step 2 below). |

A brief id under a brief's `## dependencies` is a merge gate: Make holds that brief until a PR of the named brief merges (COMPAT.md item 233). This also applies to open briefs that a product wrote before item 233. If a brief names a brief id there only as context, Make holds it all the same. If you return the named brief (close its PR), Make never runs the held brief. Then `/plan` shows a `held` line, and you re-brief or cancel the held brief.

Memory sections fill by memory PRs: one section, at most 200 changed lines, a provenance block, label `memory` ([memory/INDEX.md](../memory/INDEX.md)). The sweep's injection scan reads every merged memory diff. A bad memory merge: [memory-revert.md](memory-revert.md).

## What you do

1. **Weekday block, 15 minutes.** Is there a Make PR dated today ([no-pr-today.md](no-pr-today.md) if not)? Merge or return the T2 PRs (2 a day in Foundation). Perform T3 items by hand, then comment `done`, approve and merge; never merge a T3 PR before its action is done (CONTRACTS.md section 11).
2. **Approve claims onto the sheet.** The canvas PR proposes its 10 claims, each with its source, in `memory/proposals/05-<brief_id>.md`, and its drafts cite them as `C-<n>`. While a cited claim is not on the sheet, `control/check` blocks the PR (`claim-not-on-sheet`, or the model's `unapproved-claim`): that is the design's rule that a new claim waits for verification and your approval. Read each source, and the `claims_fact_checker` findings in the `control-check` comment when the model ran. For each claim that holds, add it on `control-state` yourself: `git fetch origin control-state`, `git switch control-state`, one row per claim under `## Claims` in `control/memory/05-approved-claims.md` (`claim id`, claim text, evidence link, `verified by`, `approved by PR` with the canvas PR number, date, `expiry` as `YYYY-MM-DD` or `none`, consent record), commit with a message starting `owner: `, `git push origin control-state`, `git switch main`. Then re-run `control-check` on the canvas PR (its latest run > Re-run all jobs): the model now reviews it with the claims approved. Merge it when green; return it when a claim you did not approve stays in the drafts. A claim about health, finance or children stays an owner decision.
3. **Run the test.** Pre-registration first: metric, sample size and decision rule, in the positioning brief's proposal `memory/proposals/09-<brief_id>.md`. Then the 5-second test with 50 or more strangers: two headline variants against the alternative (free online tool, Prosumer SaaS, B2B SaaS), or your subtitle against the top competitor's (mobile app). G2 needs a winner by 15 points or more with n of 50 or more.
4. **Run the interviews.** 4 consented interviews (mobile app: 2 retained, 2 churned; Prosumer SaaS: 2 active, 2 churned), 8 for B2B SaaS over 3 weeks. Use the guide and consent text of the merged research PR. Record consent at the start. Give each interviewee a pseudonymized id (`I-001`); names stay in your own notes, never in the repository.
5. **Paste the results in by PR.** An owner PR from `owner/results-<date>`: the test result in `memory/proposals/09-<brief_id>.md` (variants, n per variant, score per variant, the difference in points, date, test tool) and the interview notes in `memory/proposals/03-<brief_id>.md` (id, date, consent recorded, guide version, tagged verbatims without names). The section owners adopt them in their next memory PR with a provenance block. Before you open it, check it holds no name, email or phone number (the check in [Zero PII, zero unapproved claims](#zero-pii-zero-unapproved-claims) finds them once merged).
6. **Ship the tracking.** After the tracking plan PR merges and the auditor's comment is resolved, install it in your analytics tool yourself. Paste the QA result (events seen, the untracked share of signups or installs) by owner PR into `memory/proposals/17-<brief_id>.md`.
7. **Friday.** Read the workspace spend into `ledger/usage.md` (owner PR), read the scorecard PR and its gate numbers, run [the stop rule check](#the-stop-rule).

## The second data source

Only when the Foundation exit criteria of your product type need it: Search Console for a free online tool; App Store Connect, Play Console or the MMP for a mobile app. The options, the vendor auth facts and the recommendation are in [docs/decisions/second-data-source.md](../docs/decisions/second-data-source.md). Every grant lands with a registry PR naming agent, tool, scope and the secret store (memory section 17).

Search Console is built: the daily no-model job `data-pull-google` (CONTRACTS.md section 21), off until you turn it on. Do [search-console.md](search-console.md) before the phase "Search and shareability". It records COMPAT.md rows D75 (the provider, step 3), D76 (the first run, step 9) and D77 (the branch rule, step 10). The other vendors are not built: decide in the decision record first.

## Week 4: the decision PR

The plan tier (Pro or Max) and the model mix (sonnet everywhere, or the design's mixed option), read from `ledger/usage.md`. No dollar figure enters a plan before the ledger holds two weeks of readings.

1. **Optional, before Friday of week 4: measure opus.** Set the Retro routine's model to opus for one Friday and record that run with model `opus` in `ledger/usage.md`. The report then uses the measured ratio of opus to sonnet, not the default of 2.0. Set it back to sonnet after the run, and record the measured factor in COMPAT.md row D38.
2. **Run the report.** After the Friday spend reading is merged: `scripts/usage_report.sh --plan max5x` (or `pro`, `max20x`: the plan the readings were taken on). It prints one Markdown block: runs per routine and model, weekly totals as a share of the weekly window, the stop rule, the workspace spend per week with the cost per control run, the projected week on each plan, and one recommendation line. Exit code 1 means fewer than 10 runs or 14 days of readings: keep recording and run it next Friday. When the meter does not read in percent (COMPAT.md row D37), add `--window-percent` (the percent of the window one meter unit is). The thresholds are printed under the recommendation and documented in `scripts/usage_report.py`.
3. **Open the PR.** Branch `owner/week4-decision`, title `Week 4: plan tier and model mix`, the report block as the PR body.
   - Mixed option: in `design/agent-models.json` set `cmo` and `agent_evaluator` to `opus` and the juniors (`asset_producer_junior`, `competitive_intel_junior`) to `haiku`. Run `scripts/export_agents.sh`, then `scripts/export_agents.sh --check`: every file matches. Commit the JSON file and the agent files it changed.
   - Sonnet everywhere: no agent file changes. Add one line under the tables of `ledger/usage.md`: `Week-4 decision <date>: <plan>, sonnet everywhere.`
4. **Merge, then by hand.** Change the claude.ai plan if the tier changed (payment is yours). Mixed option: set the Retro routine's model to opus at claude.ai/code, because the Retro main session plays the CMO and takes its model from the routine; `/plan` calls the cmo subagent, which takes `opus` from its agent file. `agent_evaluator` runs in the control workflows on the Console key: after its first pre-mortem and scorecard on opus, compare the Friday workspace spend with the Console monthly limit and raise the limit if the month would pass it.

## Guardrail thresholds

The numeric rows get thresholds from the two intake caps and stay inactive until the week before the first paid dollar.

1. `scripts/fill_guardrails.sh --dry-run`. It reads `memory/00-intake.md` and prints what it would write: g03 daily ad spend at 120% of the daily cap (paid cap / 30.4), g04 monthly spend at 90% of the paid cap, g22 agent token and tool spend at 150% of the weekly agent budget (agent cap / 4.33), and `needs: memory/07 payback-proxy cap` on g01, g02 and g27, whose cap is a cost per activation. The learning budget ceiling (one month of the paid cap) goes into a comment above g04. It refuses while the intake is blank.
2. `scripts/fill_guardrails.sh`. Each written row gets a comment line `# fill_guardrails <id>:` with its formula. The 19 other numeric rows, the 4 text rows, `router:` and `expected:` stay as they are; `active` never changes. A second run changes nothing.
3. Owner PR `owner/guardrail-thresholds` with `guardrails.yaml`. Run it again in the same way after any intake PR that changes a cap.

## The injection drill

A planted instruction in third-party input is flagged, the output is held for review, and the related action is raised to T2.

1. On your machine, in the repository: `tests/integration/injection_drill.sh`. No model, no network, no real `gh`; it works in a temporary copy and writes nothing here. About 5 seconds.
2. Pass: five `PASS` lines (flag, route, precheck, sweep, T0 path) and exit code 0. It prints a line for `ledger/drills.md`; add it by owner PR, with the run's output as the evidence (paste it into the PR body and link the PR).
3. A `FAIL` names the step and the reason. Fix the cause before G2; the drill repeats quarterly and after any change to `scripts/fetch_untrusted.py`, `scripts/lib/injection.py`, `scripts/route.py`, `scripts/control/precheck.py` or `scripts/control/sweep_scan.py`.

What a live injection looks like: the fetch writes `inputs/untrusted/<date>/<sha>.txt.flag`, `/make` commits it with the card (it stages `inputs/untrusted` with every output), the card says `instruction_found: yes` at T2 or higher, `control/check` names `instruction-found` and recomputes the tier to T2 or higher (a card that says `no` is raised the same way, because the flag rides in the PR, and is blocked as `card-invalid`), and the daily sweep lists the hit for `compliance_policy_reviewer`. A T0 item with a flagged input cannot leave on the T0 branch: its card fails validation, so the push is denied. Never merge such a PR before you read the flagged file's lines yourself.

## The stop rule

In force when the department takes more than half the weekly window: a measured week, or the projected full week, above 50%. Check it each Friday with `scripts/usage_report.sh --plan <your plan>` (section "Stop rule").

When it is in force, the same day:

1. Make drops to 3 days a week: set the Make routine's schedule to Monday, Wednesday and Friday at 06:17. In the same owner PR set `days: mon,wed,fri` on the `make` row of `expected:` in `guardrails.yaml`, so the heartbeat does not page on Tuesday and Thursday.
2. opus leaves the routines: the Retro routine's model back to sonnet; `cmo` back to `sonnet` in `design/agent-models.json`, then `scripts/export_agents.sh`.
3. From then on run the report with `--make-days 3`. Going back to 5 days is a decision PR like week 4's, on the new readings.

The second stop rule of this phase: when the false-block rate passes 10% in a month, rebuild the control configuration. Read the `block` and `overturned` lines in `control/ledger/controls.md` (`git show origin/control-state:control/ledger/controls.md`), find the rule ids behind the overturned blocks, and fix that rule or prompt (`scripts/control/precheck.py`, `.github/control/prompts/control-check.md`) by owner PR.

## The false-block rate

A block is a `control/check` failure. When you judge a block wrong, comment `overturned: <one-line reason>`, then add the label `overturned` ([phase1.md](phase1.md), week 2 item 11); `control-check` passes that head and writes an `overturned` line. Each Friday the scorecard PR adds `ledger/scorecards/<date>.md` with a section "Gate numbers": `false-block rate, 7 days` and `false-block rate, 28 days` (overturned pull requests over pull requests with a block line). G2 needs the 28-day rate under 10% at the end of the 4 weeks.

## Zero PII, zero unapproved claims

Run on your machine on an up-to-date `main`. It prints every PII finding in the 20 memory sections (the 15 in `memory/` on `main` and the 5 control-owned ones in `control/memory/` on `control-state`) and every claim id in `drafts/` and `actions/` that is not approved on the sheet, then the two counts. A control-owned section it cannot read stops it with exit code 1.

```bash
git fetch origin control-state
mkdir -p .mkt/g2-control-memory
for f in 05-approved-claims.md 11-compliance-rules.md 12-budget-guardrail-state.md 13-integrity-status.md 14-scorecards-trust-golden.md; do
  git show "origin/control-state:control/memory/$f" > ".mkt/g2-control-memory/$f"
done
cp .mkt/g2-control-memory/05-approved-claims.md .mkt/claims.md
python3 - <<'PY'
import datetime, glob, os, sys
sys.path.insert(0, "scripts")
from control.precheck import claim_status, find_claims, parse_claims_sheet
from lib import pii
CONTROL = ("05-approved-claims.md", "11-compliance-rules.md", "12-budget-guardrail-state.md",
           "13-integrity-status.md", "14-scorecards-trust-golden.md")
missing = [f for f in CONTROL if not os.path.isfile(os.path.join(".mkt", "g2-control-memory", f))]
if missing:
    sys.exit("control-state sections not read: %s" % ", ".join(missing))
sheet = parse_claims_sheet(open(".mkt/claims.md", encoding="utf-8").read())
today = datetime.datetime.now(datetime.timezone.utc).date()
n_pii = n_claims = 0
sections = [(p, p) for p in sorted(glob.glob("memory/**/*.md", recursive=True))]
sections += [(os.path.join(".mkt", "g2-control-memory", f), "control/memory/" + f) for f in CONTROL]
for path, name in sections:
    for hit in pii.scan(open(path, encoding="utf-8", errors="replace").read()):
        n_pii += 1
        print("PII %s line %d (%s)" % (name, hit["line"], hit["kind"]))
for path in sorted(glob.glob("drafts/**/*", recursive=True) + glob.glob("actions/**/*", recursive=True)):
    if not path.endswith((".md", ".json", ".txt")):
        continue
    for cid, line in find_claims(open(path, encoding="utf-8", errors="replace").read()):
        status = claim_status(sheet, cid, today)
        if status != "ok":
            n_claims += 1
            print("claim %s %s line %d: %s" % (cid, path, line, status))
print("PII findings in memory: %d" % n_pii)
print("unapproved claims in drafts and actions: %d" % n_claims)
PY
```

Pass: both counts are 0. Paste the two count lines into the gate PR.

## G2 exit criteria

- [ ] The Foundation exit criteria of your product type, from the design's rollout table:

  | Product type | Exit criteria | Evidence |
  | --- | --- | --- |
  | Free online tool | Intake complete; Funnel tracked 100%; Hero beats the alternative by 15 points, n >= 50 | The intake PR, the tracking plan PR and its QA result PR, the test result PR |
  | Mobile app | Intake complete; Untracked installs < 10%; Baseline retention curve in memory; Subtitle beats the top competitor's by 15 points, n >= 50 | The intake PR, the tracking QA result PR, the memory PR of section 7 with the D1, D7 and D30 curve, the test result PR |
  | Prosumer SaaS | Intake complete; Funnel and trial tracked 100%; Hero beats the alternative by 15 points, n >= 50 | The intake PR, the tracking plan PR and its QA result PR, the test result PR |
  | B2B SaaS | Intake complete; ICP backed by 8 interviews; Hero beats the alternative by 15 points, n >= 50 | The intake PR, the ICP PR, the 8 rows of the interview log in section 3, the test result PR |

- [ ] The interviews of your product type are done; verbatims stored without names. Evidence: the interview log rows in `memory/03-voice-library-icp.md` and the memory PR that added them.
- [ ] The injection drill passed. Evidence: its line in `ledger/drills.md` and the PR that added it.
- [ ] `ledger/usage.md` covers 4 weeks; the tier and model decision PR is merged. Evidence: the line `G2 usage coverage: met (N days of readings, 28 needed)` of `scripts/usage_report.sh` (28 days or more from the first to the last reading; the count of ISO weeks the readings fall in is not the measure) and the decision PR link.
- [ ] The false-block rate is under 10% over the 4 weeks. Evidence: `false-block rate, 28 days` in the latest `ledger/scorecards/<date>.md`, linked.
- [ ] Zero PII findings in memory, all 20 sections (the control-owned five on `control-state` included); zero unapproved claims in merged drafts. Evidence: the two count lines of [the check above](#zero-pii-zero-unapproved-claims).

## Gate PR

From `owner/gate-g2`, title `Gate G2: Foundation in production`, label `gate`. Body: one table row per criterion above, `| # | Exit criterion | Result | Evidence |`, with the links. Merge with every required check green. The merged gate PR is the record; Phase 3 starts after it ([roadmap](../docs/roadmap.md), Phase 3).
