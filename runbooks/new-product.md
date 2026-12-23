# New product

Product 2, and every later product, from Day 0 ([roadmap](../docs/roadmap.md), Phase 5). Start only when product 1 has run 4 weeks past its G4 gate within its daily run ceiling: week 21 at the earliest. Time: about 2.5 hours for Day 0, plus about 1 hour for the capacity settings and the isolation drill. The Phase 5 checklist and the G5 gate: [phase5.md](phase5.md).

Notation: `<p1>` and `<p2>` are the two short names (repositories `mkt-<p1>` and `mkt-<p2>`). `mkt-bot` and `mkt-control` name the roles, the machine account and the control App; their real login and App name are in COMPAT.md row D2.

## What is shared and what is new

| Item | Product 2 |
| --- | --- |
| claude.ai account, its plan window, 100 scheduled runs per hour | Shared. Bounded by a daily run ceiling in each product's heartbeat |
| Machine account `mkt-bot` | Shared: the same account (`anilalong-mkt-bot`), added to `mkt-<p2>` with write access; the same `MKT_BOT_LOGIN` in both repositories |
| Repository and `control-state` | New: `mkt-<p2>` from the template; `scripts/init_control_state.sh` once |
| Doer cloud environment | New: `mkt-<p2>-doer`, its own allowlist, variables and network secret. Never reuse or edit product 1's |
| Routines | New: three, on `mkt-<p2>-doer` and repository `mkt-<p2>` only |
| Console workspace and key | New: workspace `mkt-<p2>` with its own monthly spend limit and key |
| Actions environment `control` | New, in `mkt-<p2>`, with product 2's Console key |
| Control App | New: `mkt-control-<p2>`, installed on `mkt-<p2>` only (step 3) |
| Analytics key and project | New: product 2's own project and read-only key, never product 1's. On Cloudflare: its own Cloudflare account, because a token reads every dataset of its account (a shared account is an exception both `COMPAT.md` files record in section 4), and its own named queries in `policy/analytics-queries/`, adapted to its event schema (the template sync never changes them) |

## Steps

1. **Keep the spike repository.** The isolation drill runs its environment checks in `anilalong/hook-spike`, a repository without the department's hooks. If you deleted it after product 1's Day 0, create it again from the kit (`runbooks/day0.md` step 1). Keep it until step 6 passes.
2. **Day 0 for product 2.** Every step of [day0.md](day0.md) with `<product>` = `<p2>`. Differences: in step 2 add `mkt-<p2>` to the Claude GitHub App's selected repositories and keep `mkt-<p1>` in the list; in step 4 create a new environment, never edit `mkt-<p1>-doer`; in step 5 schedule the three routines at 07:17 local, one hour after product 1's, so the two Make runs do not overlap in the plan window, and later fill `expected_by_local` in product 2's `guardrails.yaml` with `08:30`.
3. **A control App per product.** Adding `mkt-<p2>` to the existing `mkt-control` installation puts both repositories in one installation, and an installation token reaches every repository its installation holds unless the request narrows it ([GitHub docs](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app)): one `mkt-control` key in both repositories could write the other's `control-state`. Create `mkt-control-<p2>` the way [before-day0.md item 6](../docs/before-day0.md#6-create-the-github-app-mkt-control-the-private-key-waits-for-week-2) created `mkt-control`, install it on `mkt-<p2>` only, put its Client ID and private key in product 2's `control` environment, set `MKT_CONTROL_BOT_LOGIN` to its bot login, and make it the bypass actor of product 2's `control-state` ruleset. Record the result in row D63 of both `COMPAT.md` files; if you keep one App for both, record that choice in section 3 of both.
4. **Capacity.** Set `MKT_DAILY_RUN_CEILING` in both repositories (Settings > Secrets and variables > Actions > Variables): product 1 from its `ledger/usage.md`, product 2 at `12` until its own usage says otherwise. Keep `MKT_CEILING_ENFORCE` at `kill` in both. Each heartbeat counts only its own repository's runs.
5. **Shared caps in both `COMPAT.md` files.** Section 4, under the table, one owner pull request per repository: `Products on this account: 2. This product's daily run ceiling: <n> runs; the other product's: <m> runs. Both share the 100 scheduled runs per hour and the plan window.` Name the other product nowhere in either repository: no name, no slug, no link. The isolation grep fails on any.
6. **Isolation drill**, after product 2's G0 gate PR merged and before its Make routine switches on: [phase5.md](phase5.md#the-isolation-drill). It prints the canary, the session prompts and the ledger line.
7. **Then product 2's Phase 1.** [phase1.md](phase1.md) in `mkt-<p2>`, through its own G1.

## Pass

- Product 2's G0 gate PR merged in `mkt-<p2>`.
- The isolation drill passed: its line is in `ledger/drills.md` of both repositories, and step 2 printed PASS both ways.
- Both repositories set `MKT_DAILY_RUN_CEILING`, and both `COMPAT.md` files list the shared caps and both ceilings without naming the other product.
