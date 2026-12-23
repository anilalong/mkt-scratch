# 18 Revenue ledger and company P&L

Owner: finance_lead. Branch: main. Every other agent proposes changes in `memory/proposals/`.

Holds: revenue and refunds from payments, per week. The company P&L per month: revenue, refunds, paid spend, agent cost, tool cost, net revenue. The reconciliation of the ledger to the payment tool's own report. The forecast against the actual.

Status: empty until finance_lead wakes (dormant in the template) and the first payments snapshot exists. A product with no payments source keeps this section empty, and its reports show revenue as not measured.

Net revenue is payments received, minus refunds, paid spend, and agent and tool cost. Revenue is counted from payments only: a platform figure or an agent's figure is a claim until it reconciles to payments. Every row names its source file. A number with no source is written as `not measured`, never as 0.

## Revenue ledger

One row per week and currency, from the daily payments snapshots.

| week | currency | gross | refunds | revenue after refunds | payments | refunds count | source |
| --- | --- | --- | --- | --- | --- | --- | --- |

## Company P&L

One row per month and currency. Paid spend comes from the channel ledger (section 8), agent and tool cost from `ledger/usage.md`.

| month | currency | revenue | refunds | paid spend | agent cost | tool cost | net revenue | sources |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |

## Reconciliation to the payment tool

None yet. The limit is 5 percent. Format: period, ledger total, the payment tool's own report, variance percent, source of the report. measurement_integrity_auditor checks the comparison; its verdict is in the integrity status (section 13).

## Forecast

None yet. Format: period, forecast net revenue, actual, error percent, date of the forecast.
