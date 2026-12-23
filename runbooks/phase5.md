# Phase 5: week 17 onward

Your checklist from the merged G4 gate PR to the merged G5 gate PR ([roadmap](../docs/roadmap.md), Phase 5): clone the department for product 2 with proven isolation, run both products from one template, and settle the cadence. Time: 4.5 approval hours and 1 platform hour a week per product, plus about 3.5 hours once for product 2's Day 0, capacity and isolation drill. G5 lands at week 24 at the earliest.

The phase's tools are built ahead in the template: `scripts/template_sync.sh` ([template-sync.md](template-sync.md)) and `tests/integration/isolation_drill.sh` (below). A product repository from an older template gets them with its first template sync. Nothing here adds a write-live tool or a session script.

## Before product 2

- [ ] G4 is merged in product 1, and product 1 then ran 4 weeks within its daily run ceiling: no `page: daily run ceiling` issue and no kill row by `heartbeat` in those 4 weeks (week 21 at the earliest). Evidence: the issue list filtered by the label `page`, and `git log origin/control-state -- control/kill.yaml`.
- [ ] Product 1's `ledger/usage.md` shows the department under half the weekly plan window. A second product doubles the doer runs on the same window ("Twice the above", roadmap owner-time table).

## Product 2

Follow [new-product.md](new-product.md): Day 0 with its own repository, environment, routines, Console workspace, `control-state` branch and analytics key; `mkt-bot` is the same account (`anilalong-mkt-bot`, COMPAT.md row D2, with the same `MKT_BOT_LOGIN`), added to the new repository; a control App of its own (COMPAT.md row D63); a daily run ceiling in both heartbeats; the account's shared caps in both `COMPAT.md` files. Then product 2 runs its own Phase 1 to its own G1 ([phase1.md](phase1.md)), with a template sync before its G1 gate PR.

## The isolation drill

Run it after product 2's G0 gate PR merged and before its Make routine switches on; repeat it every quarter and at each new product. Pass: the canary is absent from product 2's environment, the cross-repository call is refused (the proxy's 403), and the identifier grep is clean both ways.

1. Fetch both clones: `git -C /Users/anil/Dev/Marketing/mkt-<p1> fetch origin --prune`, the same for `mkt-<p2>`. The grep reads every local and origin branch, `control-state` included.
2. Run it from the template repository or either clone (the script reads only the two clones you name):

```bash
tests/integration/isolation_drill.sh \
  --p1 /Users/anil/Dev/Marketing/mkt-<p1> --p2 /Users/anil/Dev/Marketing/mkt-<p2> \
  --p1-name "<product 1 name>" --p2-name "<product 2 name>" \
  --p1-analytics-id <analytics id 1> --p2-analytics-id <analytics id 2>
```

   The intake has no name field, so you name each product (repeat `--p1-name` for each spelling). The analytics id is `ANALYTICS_PROJECT_ID` of each doer environment; for a product on Cloudflare (`ANALYTICS_VENDOR=cloudflare`) it is its `ANALYTICS_DATASET`. Never pass an `ANALYTICS_ACCOUNT_ID` the two products share: it identifies neither product, and the drill stops (exit 2, "a value both products share"). A shared Cloudflare account is also an isolation gap the grep cannot see: a Cloudflare token is never narrower than an account and reads every dataset in it, so each product's token reads the other's events. Give product 2 its own Cloudflare account (then you may add each account id as one more `--pN-analytics-id`), or record the shared account as an accepted isolation exception in section 4 of both `COMPAT.md` files ([CONTRACTS.md](../docs/CONTRACTS.md) section 10, "Analytics reads"). `--p1-id` and `--p2-id` add more identifiers, such as a domain or a store id. Every identifier needs 4 characters or more.
3. Step 1 of its output: set the printed canary `ISOLATION_CANARY` in product 1's doer environment, then paste the three printed prompts into three new sessions at claude.ai/code. The positive control and the environment check run on `anilalong/hook-spike`, which has no department hooks: inside a product repository the Bash rule denies `env`, `printenv` and `git ls-remote`, and `gh api` on another repository. The hook-layer prompt runs in a normal product 2 session. Compare each answer with the printed pass condition: the positive control is COMPAT.md row D59, the canary check D60, the proxy calls D61, the hook layer D62. Then remove the canary.
4. Step 2: PASS twice. A FAIL lists the path, line, refs and identifier kind of each hit, never the line: remove the identifier where the refs say: on `main` by an owner pull request (from `memory/` by a memory revert, [memory-revert.md](memory-revert.md)); on `control-state` by an owner commit starting `owner:`; on an unmerged `claude/` branch by closing its pull request and deleting the branch. Then fetch and run the drill again.
5. Step 3: add the printed line to `ledger/drills.md` in both repositories, by owner pull request, with the three session links in place of `<link>`. The line names no product. Record the results in rows D59 to D62 of both `COMPAT.md` files, with session links and no product name.

## Every week, per product

1. The Monday plan PR, the weekday block, the Friday scorecard and retro, as in Phase 3. Wakes continue by plan PR under the cap of 30, in the order of the rollout table.
2. 8-week L0 retirements: the scorecard proposes, you confirm, waive with a reason, or pause in the plan PR.

## Every month, per product

1. **Template sync** PR: [template-sync.md](template-sync.md). A product-local fix goes to the template first.
2. **Scope audit**: automatic in the first sweep of the month; a block pages you ([scope-audit.md](scope-audit.md)).
3. **Department P&L**: head_analytics publishes it with budget_controller (agent cost, tool cost, paid spend, human hours, incremental activations) in memory section 7 by memory PR; you read it in your monthly 2-hour block.
4. **Drills**: the kill row ([kill.md](kill.md)); the forced trip while paid runs ([phase4.md](phase4.md)).

## Every quarter, per product

Brand audit (a plan PR brief for the brand voice specialist), secret rotation ([secret-rotation.md](secret-rotation.md)), the isolation drill, the injection drill ([phase2.md](phase2.md)), the missing run drill ([phase1.md](phase1.md)), the undo drill ([phase4.md](phase4.md)).

## Revisit list

| Option | Trigger |
| --- | --- |
| Managed Agents scheduled deployments for the 15-minute rows | The 15-minute heartbeat misses its SLA in the forced trip drill |
| `claude-code-action` as the doer host (COMPAT.md F1) | Routines change or leave preview without hooks |
| Claude Projects for the Monday session | Projects leaves beta |
| A Team plan | A second person must run routines: a routine belongs to one account |
| A second claude.ai account | The shared plan window binds: the two products together pass half the weekly window |

## Stop rule and rollback

Any cross-product page (a page whose cause is the other product: its runs, its identifiers, its repository) stops Make in both products until the isolation drill passes again: switch both Make routines off, run the drill, switch them on after a PASS. Rollback of product 2: switch its routines off and delete its secrets (the doer environment's network secret, the `control` environment's three secrets). Product 1 is untouched.

## G5 exit criteria

- [ ] Product 2 passes the isolation drill and its own G0 and G1 (week 24 at the earliest). Evidence: the drill line in both `ledger/drills.md` files, and product 2's two gate PRs.
- [ ] Both products then ran 4 weeks within their ceilings. No cross-product page was opened. Evidence: the heartbeat logs and the `page` issues of both repositories.
- [ ] The template sync PR merged once in each repository with no manual fix. Evidence: the two sync PRs.
- [ ] The monthly P&L and the scope audit exist for both products. Evidence: the plan PRs, the `scope-audit` lines in each `control/ledger/controls.md`.

## Gate PR

In product 1's repository, from `owner/gate-g5`, title `Gate G5: second product`, label `gate`. Body: one table row per criterion above, `| # | Exit criterion | Result | Evidence |`. Name product 2 as "product 2" and its pull requests by number and merge date only, never by repository name or link, so product 1's repository never holds product 2's identifiers. Merge with every required check green. Pass: the merged gate PR; after it, the work is operation under the cadence above.
