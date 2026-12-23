# Named analytics queries

Read-only queries for `scripts/analytics.sh query <name> [--days N] [--table]` (`docs/CONTRACTS.md` section 10, "Analytics reads"). A session names a query; it never types SQL, because the doer Bash rule denies `$`, `<`, `>` and the other shell metacharacters in a command. Each file is reviewed by you: this folder is owner-only, and `protected-paths` fails any agent PR that touches it.

This folder belongs to the product. The template seeds it when a repository is created from the template, and the monthly template sync adds a query file only when the product lacks it and never had it (a product created before the template had the folder gets it that way). The sync never changes or restores a file the product has or deleted (`policy/analytics-queries/` is seeded, `docs/CONTRACTS.md` section 25.1). The queries below are written against the first product's event schema, so a product with another schema, or a change to its own (a new reason, a reordered property), edits them here by owner pull request. A later fix to a shipped query in the template reaches an existing product only by hand.

## Rules for a query file

- Path: `<vendor>/<name>.sql`, where `<vendor>` is the value of `ANALYTICS_VENDOR` (`posthog` or `cloudflare`) and `<name>` is lowercase letters, digits, `-` or `_`, starting with a letter.
- One `SELECT` statement. No `;`, no comment (`--`, `/*`, `#`), no write or admin keyword (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`, `GRANT`, `REVOKE`, `ATTACH`, `DETACH`, `RENAME`, `OPTIMIZE`, `KILL`, `SYSTEM`). The script refuses such a file (exit 2) before any network call. A keyword inside a single-quoted string is a value, not a keyword (`blob2 = 'rename-pdf-files'` is fine), unless the file holds a backslash; `;` and the comment marks are refused even inside a string.
- Two placeholders, nothing else in double braces: `{{days}}`, the `--days` value (a whole number from 1 to 90, default 7), and `{{dataset}}`, the value of `ANALYTICS_DATASET` (letters, digits and `_`, not starting with a digit).
- Aggregates only: no row-level data and no user-level column (memory section 7).
- The script joins the lines with single spaces before sending, so a query works the same whatever its line breaks.

## `cloudflare/`: Workers Analytics Engine

Written against the anonymous usage events of a product that stores them with `writeDataPoint({ indexes: [name], blobs: [name, ...property values in schema order], doubles: [1] })`: `index1` and `blob1` are the event name, `blob2` onwards the properties in the order the product's event schema lists them, `double1` is 1. No user, session or device id is stored, so every number here is a count of events, not of people.

| Event | `blob2` | `blob3` | `blob4` | `blob5` |
| --- | --- | --- | --- | --- |
| `tool_view` | `tool` | `lang` | | |
| `job_start` | `tool` | `file_count` | `size_bucket` | `page_bucket` |
| `job_done` | `tool` | `duration_ms_bucket` | `output_size_bucket` | |
| `job_error` | `tool` | `error_code` | | |
| `limit_hit` | `tool` | `limit_type` | | |
| `pro_click` | `source` | | | |
| `upsell_shown` | `tool` | `reason` | | |
| `upsell_clicked` | `tool` | `reason` | `plan` | |
| `pwa_install` | `platform` | | | |

Sampling. Analytics Engine samples by index (here the event name) and records the sample interval of each row in `_sample_interval`. A count is therefore `SUM(_sample_interval)` (or `sumIf(_sample_interval, <condition>)`), never `count()`: the interval varies from row to row, so no constant factor can correct a plain count (Cloudflare's sampling page, checked 2026-10-20).

Window. `timestamp > now() - INTERVAL '<days>' DAY`: a rolling window ending now, so the oldest day of `funnel` is partial. Days are UTC (`toStartOfDay(timestamp)`). Analytics Engine keeps data for three months, so `--days` stops at 90.

| Name | Events | Columns |
| --- | --- | --- |
| `funnel` | `tool_view`, `job_start`, `job_done`, `upsell_shown`, `upsell_clicked`, `pro_click` | `day_utc` and one count per event, one row per UTC day |
| `by-tool` | `job_done`, `job_error` | `tool`, `job_done`, `job_error` |
| `by-language` | `tool_view` | `lang`, `tool_view` |
| `limits` | `limit_hit` | `tool`, `limit_type`, `limit_hit` |
| `installs` | `pwa_install` | `platform`, `pwa_install` |
| `upsell` | `upsell_shown`, `upsell_clicked` | `reason`, `upsell_shown`, `upsell_clicked`, `clicked_pass`, `clicked_pro` (`upsell_shown` carries no plan, so the plan splits the clicks only; a plan other than `pass` or `pro` counts in `upsell_clicked` alone) |

Each file ends with `FORMAT JSON`, the SQL API's default made explicit: the response is one JSON object with `meta` (column names and types), `data` (one object per row) and `rows`. `--table` prints `data` as a Markdown table in `meta` order.

Sending one by hand, from a machine with a token (never in a session): `scripts/analytics.sh query funnel --days 7` with `ANALYTICS_VENDOR=cloudflare`, `ANALYTICS_ACCOUNT_ID`, `ANALYTICS_DATASET` and `ANALYTICS_API_KEY` set in your shell. On an error the script prints `HTTP <status>` and each Cloudflare error's code and message: code 9106 with HTTP 400 means the token is missing or not valid; another code names what the API refused, such as a SQL construct.

An empty result is not a zero for `funnel`, `by-tool` and `by-language`: a live product has views and jobs every week, so no rows there means a wrong `ANALYTICS_DATASET` (the staging dataset, for example) or events stored in another layout than the table above. `limits`, `installs` and `upsell` count rare events and can be empty.

## `posthog/`

None shipped. `scripts/analytics.sh query <name>` reads `posthog/<name>.sql` when `ANALYTICS_VENDOR` is `posthog` (or unset) and sends it as a HogQL query; the inline form `scripts/analytics.sh hogql "<query>"` keeps working for PostHog. A PostHog file may write `$` as is (`event = '$pageview'`): the Bash rule applies to commands, not to these files.
