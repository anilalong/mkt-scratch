---
name: intake
description: "Day 0 intake. Asks the owner the 12 intake questions one at a time, writes memory/00-intake.md, runs scripts/day0.sh to write the standing Foundation plan and wake the 12 Foundation agents, and opens the Day 0 PR. Run once, on Day 0."
disable-model-invocation: true
---

# /intake

Run once, on Day 0, in a cloud session on this repository, with the owner answering. The result is one PR from `claude/intake/DATE`, titled "Day 0 intake and Foundation plan". `intake-check` fails it while any field is empty or invalid.

Words in capitals inside commands are placeholders: DATE is today as YYYY-MM-DD in the run zone (`date=` of `scripts/card.sh today`: the zone MKT_TZ, else UTC). Run each command as written, one command per Bash call. Bash may run only git on claude/ branches, gh api reads and comments on this repository, and the scripts these steps name. If a command is denied or fails, stop and show the owner the error; never work around a denial.

## Steps

1. Run `scripts/card.sh today`. DATE is its `date=` value.
2. Run `git switch -c claude/intake/DATE`. If that branch already exists, run `git switch claude/intake/DATE`. If that switch is denied with `git-behind-main`, stop: the branch was cut from an older main and holds older hook files. Tell the owner to press Update branch on the intake PR, or to delete the branch when it has none, then to run /intake again.
3. Read `memory/00-intake.md`. If some values are already filled, show them and ask the owner whether to keep each one.
4. Ask the 14 questions in the table below, in order, one question per message. Put each field's description as a plain question, show its example, then wait for the answer. Do not suggest answers.
5. After each answer, write the value into the front matter of `memory/00-intake.md` with Edit:
   - Replace only the `""` after the field name. Keep every comment line, the order and the body below the front matter.
   - payments_tool and payments_pull have no line in the file. Add each as a new line below the `legal_constraints` line and above the closing `---`, payments_tool first: `payments_tool: "stripe"`, then `payments_pull: "yes"`.
   - One line, wrapped in double quotes. Turn any double quote inside the answer into a single quote.
   - product_type: exactly one of Free online tool, Mobile app, Prosumer SaaS, B2B SaaS. Ask again for anything else.
   - monthly_paid_budget_cap and monthly_agent_budget_cap: whole USD, digits only, so 1500 and not "1,500 dollars". The paid cap may be 0. The agent cap must be above 0.
   - founder_hours_per_week: must contain a number of hours above 0.
   - legal_constraints: none is a valid answer.
   - payments_tool: none, or the tool's name as one word of small letters, digits and _ (stripe, paddle, revenuecat, app_store). Never a key, an account id or a link.
   - payments_pull: yes or no. With payments_tool none, write no and do not ask.
   - No names, email addresses or phone numbers in any value. Ask for a description instead.
6. Read all 14 values back to the owner in one list. Apply corrections with Edit until the owner confirms.
7. Run `scripts/day0.sh --dry-run`. If it reports errors, ask the owner again for the named fields, fix them with Edit, and repeat this step.
8. Run `scripts/day0.sh`. It writes `plan/foundation.md`, moves the 12 Foundation agents from `agents-dormant/` into `.claude/agents/` with git mv, updates `memory/enable-list.yaml`, and writes `.mkt/first-wake.txt` and `.mkt/intake-pr.md` (both git-ignored).
9. Run `git add memory/00-intake.md memory/enable-list.yaml plan/foundation.md .claude/agents agents-dormant ledger/audit`.
10. Run `git status --short`. Expect the intake, the enable list, the plan and 12 renames, plus audit lines. Anything else: stop and ask the owner.
11. Show the owner a short summary: the 14 values, the bottleneck line and the three bets from `plan/foundation.md`, and the 12 agents that wake.
12. Run `git commit -m "Day 0 intake and Foundation plan"`.
13. Run `git push origin claude/intake/DATE`.
14. Run `scripts/open_pr.sh --branch claude/intake/DATE --title "Day 0 intake and Foundation plan" --body-file .mkt/intake-pr.md`. Give the owner the URL it prints.
15. Read `.mkt/first-wake.txt` and tell the owner:
   - Merge the PR once `intake-check` is green. The 8-week L0 clock starts on DATE.
   - After the merge, on your own machine, run the two first_wake commands in the PR body. They write first_wake for the 12 agents into control/trust.yaml on the control-state branch, which no session can write. Then paste the list from `.mkt/first-wake.txt` so the owner has it.

## The 14 questions

From `design/spec.json`, orchestration.intake, in the design's order.

| # | Field | Description | Example |
| --- | --- | --- | --- |
| 1 | product_type | One of: Free online tool, Mobile app, Prosumer SaaS, B2B SaaS. Picks the rollout. | Mobile app |
| 2 | platforms | Where the product runs. | iOS, Android |
| 3 | core_value_event | The action that proves the user got value. Becomes the activation event. | User exports a finished file |
| 4 | alternative_today | What target users use now instead. | A spreadsheet and screenshots |
| 5 | price_and_trial | Current plans, prices, trial type. Pricing v1 for Foundation. | Free tier; Pro 8 dollars per month; 7-day trial |
| 6 | target_markets | Countries and languages, in priority order. | US, UK, DE |
| 7 | monthly_paid_budget_cap | Hard ceiling for all paid spend, including creator fees. Also sets the learning budget cap. | 1,500 dollars |
| 8 | monthly_agent_budget_cap | Hard ceiling for agent tokens and tools. | 400 dollars |
| 9 | founder_hours_per_week | Approval hours and build hours the founder can give. | 5 approval hours; 6 build hours |
| 10 | existing_accounts_and_tools | Accounts, consoles, analytics, email, payment tools already live. | App Store Connect, Play Console, RevenueCat, PostHog |
| 11 | launch_status | Pre-launch, launched with no users, or launched with a baseline. | Launched 3 weeks ago, 400 installs |
| 12 | legal_constraints | Privacy regime, regulated claims, age limits, regions to avoid. | GDPR; no health claims; no users under 16 |
| 13 | payments_tool | The tool that holds the product's payments, as one word in small letters, or none. | stripe |
| 14 | payments_pull | Whether a daily job may read payment totals from that tool with a read-only key: yes or no. | yes |

For questions 7 and 8, write the example as digits: 1500 and 400.

## What this skill never does

- It never edits a file by hand other than `memory/00-intake.md`. `scripts/day0.sh` writes the plan, the enable list and the moves.
- It never writes `control/trust.yaml`. The owner does that on the control-state branch after the merge.
- It never merges. Merge is the owner's approval.
