# 17 Tracking plan and tool access registry

Owner: tracking_ops_specialist. Branch: main. Every other agent proposes changes in `memory/proposals/`.

Holds: the event taxonomy, QA results, and which agent holds which tool at which scope (R, WD, WL, spend).

Status: the tracking plan is empty until the Foundation tracking plan PR. The registry holds the two release-1 analytics grants and the third-party fetch, pending Day 0.

## Tracking plan

### Event taxonomy

| event | trigger | properties | owner | added |
| --- | --- | --- | --- | --- |

### Activation and return events

None yet. From `core_value_event` in the intake.

### UTM standard

None yet.

### Consent

None yet.

### Self-reported source

None yet.

### QA results

| date | event | check | result | evidence |
| --- | --- | --- | --- | --- |

## Tool access registry

Every grant carries a scope: R read, WD write-draft, WL write-live, spend (lower-only). A grant without a scope is revoked. compliance_policy_reviewer audits this table monthly. Granting or widening access is an owner action; the registry PR lands with every new grant.

| agent | tool | scope | secret store | granted by PR | date |
| --- | --- | --- | --- | --- | --- |
| head_analytics | `scripts/analytics.sh` (product analytics read API) | R | doer environment network secret | pending Day 0 | pending Day 0 |
| tracking_ops_specialist | `scripts/analytics.sh` (product analytics read API) | R | doer environment network secret | pending Day 0 | pending Day 0 |
| chief_of_staff | `scripts/fetch_untrusted.sh` (third-party pages, read; the main session runs it in `/make`) | R | none (no key) | pending Day 0 | pending Day 0 |

Row form for a product whose events are on Cloudflare Workers Analytics Engine (`ANALYTICS_VENDOR=cloudflare` in the doer environment; `docs/CONTRACTS.md` section 10, "Analytics reads"). The Day 0 registry PR writes the two analytics rows above this way, with the PR number and the date; the token itself is never written anywhere but the network secret:

```markdown
| head_analytics | `scripts/analytics.sh` (Cloudflare Analytics Engine SQL API, read; named queries in `policy/analytics-queries/cloudflare/`) | R | network secret, environment mkt-<product>-doer, host api.cloudflare.com: Cloudflare API token with one permission, Account Analytics Read, on the product's account only | #<pr> | <day0> |
| tracking_ops_specialist | `scripts/analytics.sh` (Cloudflare Analytics Engine SQL API, read; named queries in `policy/analytics-queries/cloudflare/`) | R | network secret, environment mkt-<product>-doer, host api.cloudflare.com: Cloudflare API token with one permission, Account Analytics Read, on the product's account only | #<pr> | <day0> |
```
