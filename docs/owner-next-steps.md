# What needs you next

Updated 2026-10-20. Everything below needs your accounts, your money or your decision. Steps I could do on this Mac are done and listed at the end.

## 1. Decisions (my recommendation first)

| # | Decision | Recommended | Why | Where it is written up |
| --- | --- | --- | --- | --- |
| 1 | Push the template to a private GitHub repository | Done 2026-10-19: https://github.com/anilalong/mkt-template, private, marked as a template, `control-state` pushed; the first Actions run passed | Day 0 creates each product repository from it | `docs/before-day0.md` items 7 and 8 |
| 2 | The second data source (Phase 2) | Decided 2026-11-06 (plan decision M1): Option A. Search Console is built and off until you do `runbooks/search-console.md`; GA4 and Google Ads come later | Their signing keys cannot be a static network secret; option A keeps every key out of the agent VM | `docs/decisions/second-data-source.md` |
| 3 | Third-party pages for research | Keep the doer network allowlist to GitHub and the analytics host in Foundation; add named hosts by PR when a brief needs them | The design reads untrusted text only through `scripts/fetch_untrusted.sh`; an open allowlist widens exposure | `COMPAT.md` (fetch_untrusted rows) |
| 4 | Scorecard coverage floor: a merged card with no measured result scores 0 on Outcome | Keep it for Foundation; revisit at the week-4 decision | It stops an agent from raising its total by leaving numbers out | `COMPAT.md` item 92 |
| 5 | Guardrail g03 (daily ad spend) while a learning budget runs | Decide before the first paid dollar (G4b) | A 2-week learning budget spends faster than monthly cap / 30.4 | `COMPAT.md` item 66 |
| 6 | The first write-live lane (Phase 4, week 13) | Pick one action on one vendor with a REST API and a key scoped to that action | The framework is built and drilled on a no-op lane; a real lane needs its adapter, key and environment | `runbooks/phase4.md` |
| 7 | One `mkt-control` App per product, or one shared App | One per product | An installation token reaches every repository of its installation | `COMPAT.md` item 167 |
| 8 | How a T2 lane key appears in the tool access registry | The ship workflow as the tool, scope `WD` for the agent | A T2 lane gives the agent no tool; your merge runs the workflow | `COMPAT.md` item 130 |
| 9 | How the agents read UnplugPDF's numbers (decide before Day 0 step 4) | Built 2026-10-20, needs your token: `scripts/analytics.sh` reads Cloudflare's Analytics Engine SQL API when `ANALYTICS_VENDOR=cloudflare` (PostHog stays the default), through six named read-only queries (`funnel`, `by-tool`, `by-language`, `limits`, `installs`, `upsell`). You create one Cloudflare API token with the single permission Account Analytics Read on the UnplugPDF account and paste it as the doer environment's network secret for `api.cloudflare.com`; set `ANALYTICS_VENDOR=cloudflare`, `ANALYTICS_ACCOUNT_ID=<account id>` and `ANALYTICS_DATASET=unplugpdf_events` (the production dataset in the Worker's `apps/web/api/wrangler.jsonc`; never `unplugpdf_events_staging`) in that environment, and the repository variable `ANALYTICS_VENDOR=cloudflare`. Pass: `scripts/analytics.sh query funnel --days 7` returns 200 with no token in the VM, and `funnel --table` shows at least one day with `tool_view` above 0 (row D72). An `HTTP 400` with `Cloudflare error 9106` means the secret's host or header form is wrong, not the SQL. A second product on Cloudflare gets its own Cloudflare account: a token reads every dataset of its account | UnplugPDF counts its events (`tool_view`, `job_done`, `upsell_clicked` and others) on Cloudflare, not PostHog, so the template's script could not read them; found by the white paper's accuracy review, 2026-10-20 | [runbooks/day0.md](../runbooks/day0.md) step 4; `docs/CONTRACTS.md` section 10, "Analytics reads"; `COMPAT.md` item 195 and row D72; `docs/build-status.md`; white paper chapter 10 |

## 2. Before Day 0 (about 1 hour, once)

From `docs/before-day0.md`:

1. Done 2026-10-19: GitHub Pro. Before the upgrade the private repository refused rulesets ("Upgrade to GitHub Pro or make this repository public"); after it, the rulesets and environments API answer. Record "GitHub Pro" in `COMPAT.md` row D13 on Day 0.
2. Done 2026-10-19 (account created 16:23 UTC, bio set; 2FA confirmed by you): the machine account `anilalong-mkt-bot` (its own email, 2FA). The login `mkt-bot` belongs to another account (created 2025-05-21). Set the repository variable `MKT_BOT_LOGIN` to `anilalong-mkt-bot` on Day 0. Account creation is yours; I do not create accounts.
3. Done 2026-10-19 (https://github.com/settings/apps/mkt-control-anilalong): the GitHub App `mkt-control-anilalong` under your account (`mkt-control` is taken). Its status login is `mkt-control-anilalong[bot]` (variable `MKT_CONTROL_BOT_LOGIN`). Do not generate the private key yet: in week 2, generate it, paste it straight into the `control` environment's secret `MKT_CONTROL_APP_PRIVATE_KEY`, and delete the file. Nothing needs storing; a lost key is replaced by generating a new one and revoking the old. The Client ID is not a secret and stays on the App's page.
4. The bot's 2FA recovery codes are the one thing to keep safe (Apple Passwords, 1Password or a locked note). A passkey on the bot account is fine for signing in.
5. Confirm the Max plan, and create the Console account for the control workflows' API key (Phase 1 week 2).

## 3. Day 0 (about 2.5 hours)

Step 1 passed. Results (hook spike, 2026-10-19, routine on claude.ai, branch `claude/focused-rubin-zn4hdl` in `anilalong/hook-spike`); they go into `COMPAT.md` rows D3 to D10:

| Row | Question | Result |
| --- | --- | --- |
| D3 | Claude Code on your machine | 2.1.296 |
| D4 | Hooks run inside a routine | Yes: `hook-ran.txt` pushed with 11 lines, one per tool call |
| D5 | The `WebFetch(domain:example.com)` deny holds in a routine | Yes: the routine reported "WebFetch denied access to domain:example.com"; the hook fired before the deny (18:06:53 UTC) |
| D6 | `agent_type` in hook input inside a subagent | Yes (with `agent_id`); absent in the main session |
| D7 | `ROLE` visible to hooks | Yes, `doer` |
| D8 | `CLAUDE_CODE_REMOTE` | `true` |
| D9 | `python3`, `gh`, `jq` in the image | All three |
| D10 | Identity that pushed | `anilalong` (your account; step 2 switches it to `anilalong-mkt-bot`); commit author "Claude" (the noreply address of Anthropic) |

Found by the spike and fixed: a cloud subagent hands its answer back through the tool `SubagentHandback`, which the hook's tool allowlist denied. It is now allowed (with a kill row still stopping it), with tests in `tests/hooks/test_hooks_cloud_tools.py`.

Follow `runbooks/day0.md` steps 1 to 6:

1. Hook spike, with the kit in `/Users/anil/Dev/Marketing/hook-spike/README.md` (30 minutes).
2. Repository from the template, `control-state`, `mkt-bot` access, the Claude GitHub App and the `mkt-control` App.
3. Rulesets on `main` and `control-state`, and the three ruleset tests.
4. The doer cloud environment: Custom network access, `ROLE=doer`, `MKT_TZ=Asia/Dubai` (or your zone), the analytics key as a network secret (for UnplugPDF: the Cloudflare token for `api.cloudflare.com` and the three `ANALYTICS_` variables of decision 9).
5. The three routines (Sense, Make, Retro), switched off, then the smoke run.
6. `/intake`: you answer 14 questions about the product (type, platforms, core value event, the alternative users use today, price and trial, markets, the two monthly caps, your hours, existing tools, launch status, legal constraints, the payment tool and whether a daily job may read its totals). Only you know these.

## 4. Weeks 1 to 3 (Phase 1)

`runbooks/phase1.md`: the secrets in the Actions environment `control`, the variables, the switch `MKT_CONTROL_ENABLED`, `control/check` as a required check, the six drills, the G1 gate.

## What is already done on this Mac

- The template repository at `/Users/anil/Dev/Marketing/mkt-template`, pushed to https://github.com/anilalong/mkt-template (private, template).
- Drills run locally: injection (5 of 5), forced trip on the dry-run lane (5 of 5, 600 s against a 900 s SLA). The isolation drill needs two product clones (Phase 5).
- `docs/before-day0.md` items 1, 2 and 11: local tools present, the test suite passes, and the headless `claude -p` hook check passes all four scenarios.
- Live checks with the real model: the hooks (4 of 4), and `control-check` on simulated pull requests (it blocks unsourced claims and a planted instruction; about 0.25 USD per review).
- The injection drill (5 of 5 steps, no model).
- The Cloudflare analytics reader of decision 9 (`scripts/analytics.sh` with `ANALYTICS_VENDOR=cloudflare`, the six named queries): built and tested locally with a stubbed `curl`; nothing has called Cloudflare yet, so the queries' dialect is checked on Day 0 (COMPAT.md row D72).
- Phase 1 to Phase 5 code built ahead of its gates and tested locally. Nothing has run on GitHub; `docs/build-status.md` lists what only GitHub can confirm.
