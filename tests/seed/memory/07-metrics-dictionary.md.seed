# 07 Metrics dictionary and dashboard

Owner: head_analytics. Branch: main. Every other agent proposes changes in `memory/proposals/`.

Holds: north star, activation, retention windows, CAC, payback proxy, PQL definition, one owner per metric, forecast, Department P&L.

Status: empty until the Foundation tracking plan and the baseline dashboard (head_analytics with tracking_ops_specialist). The first Monday Sense PR reads from here.

Rules: aggregates only, no row-level PII. Cohorts of fewer than 20 users are not reported. Every metric has one owner.

## North star

None yet. Pick the north star of the product type in `memory/00-intake.md`:

| Product type | North star (design default) |
| --- | --- |
| Free online tool | Weekly returning users who complete a task |
| Mobile app | D30 retained users; paying subscribers once monetized |
| Prosumer SaaS | Paying subscribers retained at month 2 |
| B2B SaaS | Weekly active paying accounts that completed the core value event |

## Activation event

None yet. Starts from `core_value_event` in the intake. Format: event name, definition, window, owner.

Event-based definition, for a product whose usage events are anonymous counts on Cloudflare Workers Analytics Engine (`ANALYTICS_VENDOR=cloudflare`; the queries in `policy/analytics-queries/cloudflare/`). Such events carry no user, session or device id, so this source measures events, never people:

| item | definition |
| --- | --- |
| Activation event | `job_done`: a tool finished a job on the user's files (the core value event of a free online tool), unless the intake's `core_value_event` names another event of the schema |
| Activation rate | `job_done` / `tool_view` over the same window, from the named query `funnel` (all tools) and `by-tool` with `funnel` (per tool); also `job_done` / `job_start` (completion) and `job_error` / (`job_done` + `job_error`) per tool (failure) |
| Window | The query's `--days` window, rolling and in UTC: 7 days for the Monday Sense run |
| Unit | Events. One person who runs three jobs counts three times. Label every number from this source "events", never "users". A product that sends nothing for browsers with Do Not Track, Global Privacy Control or automation on has no count for them, so every number is a floor |
| Not measurable here | Unique users, returning users, D1, D7, D30 or week-1 retention, cohorts. The 20-user cohort rule has no cohort to apply to; report no number from this source as a user count or a retention number, and write "not measurable from anonymous events" where the north star or a retention window needs one |
| Owner | head_analytics |

## Retention windows

None yet. Mobile app: D1, D7, D30. Free online tool: 30-day return. SaaS: week 1, week 4, month 2.

## CAC

None yet. Format: definition, channels included, learning spend tagged separately.

## Payback proxy

None yet. Cost per activation cap = activation-to-paid rate x ARPU per paying user per month x gross margin x min(payback-cap months, expected months retained). Payback is confirmed at day 90 and day 180.

## PQL definition

None yet. B2B SaaS only.

## Metric owners

| metric | definition | source | owner |
| --- | --- | --- | --- |

## Forecast

None yet.

## Department P&L

None yet. Monthly: agent spend, paid spend, attributed activations, cost per incremental activation.

## Dashboard

None yet. Format: query names run through `scripts/analytics.sh`, last refreshed date.

Named queries (owner-reviewed files in `policy/analytics-queries/<vendor>/`; a session names one and never types SQL). `--days` takes a whole number from 1 to 90 (default 7); `--table` prints a Markdown table for the draft. For a Cloudflare product:

| query | command | gives | feeds |
| --- | --- | --- | --- |
| `funnel` | `scripts/analytics.sh query funnel --days 7 --table` | per UTC day: `tool_view`, `job_start`, `job_done`, `upsell_shown`, `upsell_clicked`, `pro_click` | activation rate, completion, upsell click rate |
| `by-tool` | `scripts/analytics.sh query by-tool --days 7 --table` | per tool: `job_done`, `job_error` | activation and failure per tool |
| `by-language` | `scripts/analytics.sh query by-language --days 7 --table` | per language: `tool_view` | demand per market |
| `limits` | `scripts/analytics.sh query limits --days 7 --table` | per tool and limit type: `limit_hit` | free-limit pressure |
| `installs` | `scripts/analytics.sh query installs --days 7 --table` | per platform: `pwa_install` | installs |
| `upsell` | `scripts/analytics.sh query upsell --days 7 --table` | per reason: `upsell_shown`, `upsell_clicked`, clicks per plan (`clicked_pass`, `clicked_pro`) | upsell click rate per reason and plan |

An empty `funnel`, `by-tool` or `by-language` over 7 days, or a `funnel` whose `tool_view` is 0 every day, is not a zero: the product is live, so it means a wrong `ANALYTICS_DATASET` or events stored in another layout. Report it as a tracking break (department rule 13), never as 0 views or 0 activations. `limits`, `installs` and `upsell` count rare events and can be empty. Every count is sampled-weighted (`SUM(_sample_interval)`). Last week's number: run the query with `--days 14` and subtract the 7-day number (the window is rolling, so the oldest day row of `funnel` is partial). Clicks are not purchases: payments reconcile in the payment tool (department rule 13).

PostHog product: inline HogQL keeps working. Query text rules (the doer Bash rule denies a dollar sign, `<` and `>`): write `{dollar}` where PostHog needs a dollar sign, for example `event = '{dollar}pageview'`, and use `greater()`, `less()`, `greaterOrEquals()` and `lessOrEquals()` for comparisons. Example: `scripts/analytics.sh hogql "SELECT count() FROM events WHERE event = '{dollar}pageview' AND greater(timestamp, now() - INTERVAL 7 DAY)"`. A PostHog query the owner saved as `policy/analytics-queries/posthog/<name>.sql` runs the same way as a Cloudflare one, by its name with `query`.
