# 05 Approved Claims Sheet

Owner: claims_fact_checker. Branch: control-state. Written only by the control workflows (`mkt-control`) and the owner. Doer sessions read the copy in `.mkt/control-memory/05-approved-claims.md` and propose claims in `memory/proposals/05-<brief_id>.md`.

Holds: every approved claim with its evidence link, date, expiry and consent record.

Status: empty until canvas v1 and its 10 sourced claims (Foundation). claims_fact_checker verifies each source; the owner approves each claim (always human). A claim enters this sheet only after both.

Every public number, quote or comparison maps to a row here. An unapproved claim found live comes down within 2 hours (guardrail g17). Claims about health, finance or children are owner actions.

Format that `control-check` reads (`parse_claims_sheet` and `claim_status` in `scripts/control/precheck.py`):

- Sections are `## ` headings (a `### ` heading does not start one). Names compare without case.
- Approved claims: the first markdown table under `## Claims` whose header row has a `claim id` column (header names compare without case; the column order is free). A table is a header row, a separator row of `---` cells, then every following line that starts with `|`.
- `claim id`: `C-` and 1 to 9 digits, optionally in backticks. Leading zeros do not count (`C-007` is `C-7`). A row with any other id is ignored.
- `expiry`: `YYYY-MM-DD`, optionally in backticks. The claim may be used up to and including that day (UTC) and blocks from the next day. An empty cell, `none` or any other text means no expiry, so a mistyped date never expires: write dates as `YYYY-MM-DD`. Without an `expiry` column no claim expires.
- Withdrawn claims: every table in a `## ` section whose name starts with `Expired` or contains `withdrawn` (this sheet: `## Expired and withdrawn`). The id is read from its `claim id` column, or the first column when there is none. A withdrawn id blocks even when it is still in the Claims table.
- A claim id in a draft or prepared action (`C-` and digits, not inside a longer word such as `ABC-12` or `C-2x`) blocks unless it is in the Claims table, not withdrawn and not past its expiry.
- A sheet without a `## Claims` table that has a `claim id` column (the placeholder written when the fetch fails) approves nothing: every cited claim blocks.

Drafts and prepared actions cite a claim by its id. The other columns are for people; `control-check` does not read them.

## Claims

| claim id | claim text | evidence link | verified by | approved by PR | date | expiry | consent record |
| --- | --- | --- | --- | --- | --- | --- | --- |

## Expired and withdrawn

| claim id | date | reason |
| --- | --- | --- |
