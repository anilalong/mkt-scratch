# Always human

The 15 actions the design reserves for the owner (`design/spec.json` `hitl.alwaysHuman`), and how release 1 enforces each one. The enforcement is mechanical, not a prompt: no agent holds a tool that can do any of them.

Mechanisms, in the order of the security boundary:

- **Ruleset**: the `main` ruleset (pull request, code-owner review, required checks, owner-only bypass) and the `control-state` ruleset (updates by the owner and `mkt-control` only).
- **No tool**: release 1 has no write-live tool. Doer agent files list `Read, Grep, Glob, Write, Edit` only; routines attach zero connectors; the doer environment's network allowlist holds the GitHub API and the analytics host only; the analytics key is read scope.
- **Deny rule**: `permissions.deny` in `.claude/settings.json` names the pricing, payment, store, legal and list-export servers. A deny holds in every permission mode.
- **Hook**: the `PreToolUse` tool allowlist (no MCP tool, no `Monitor`, no unnamed tool), the Bash allowlist (`git` to `claude/` branches, `gh api` reads and comments on this repository, the session scripts) and the `ConfigChange` block.
- **Check**: the required status checks `protected-paths`, `control/check` (claims and compliance), `intake-check`.

| # | Always-human item | Release 1 enforcement | Mechanism |
| --- | --- | --- | --- |
| 1 | Any payment, card or payment method change; issuing or raising any card limit or platform cap | No payment or spend tool exists; no payment host is on the network allowlist; payment servers are denied | No tool, deny rule |
| 2 | Any price, plan, trial or refund policy change, including guardrail reverts | No pricing or payment tool; pricing servers denied; the router makes it T3 | No tool, deny rule |
| 3 | Legal, privacy and terms text | Agents only draft in `drafts/`; no publishing tool; `policy/**` is owner-only and changes only by an owner PR | No tool, check, ruleset |
| 4 | Signing agreements with creators, partners or vendors | No e-signature or contract tool; T3 | No tool |
| 5 | Messages from the founder's own accounts to named people (2 time-sensitive per day; Friday batch caps; 20 B2B emails per week) | No email, social or messaging tool or connector; drafts only; you send by hand | No tool |
| 6 | Customer interviews (the owner runs at least 4 per month) | Agents draft the guide and consent text; you run every interview | No tool |
| 7 | App store submissions, appeals and credentials | No store console tool or credential in any environment; store servers denied | No tool, deny rule |
| 8 | Public crisis, outage, security or legal statements | Drafts only; no publishing tool; T3 | No tool |
| 9 | Quotes attributed to the founder | A quote is a claim: it must be on the Approved Claims Sheet, which only you approve; `control/check` blocks an unapproved one | Check, ruleset |
| 10 | Approving new claims onto the Approved Claims Sheet | Section 5 lives on `control-state`; only you and `mkt-control` can write it, and a claim enters only after your approving merge | Ruleset |
| 11 | Granting or widening tool access, scopes or API keys | Network secrets and Actions secrets are set by you in the claude.ai and GitHub settings; `.claude/**`, `.github/**` and `policy/**` are owner-only; `ConfigChange` blocks settings edits in a session; the registry records every grant | Ruleset, hook, check |
| 12 | Deleting user data, exporting lists, uploading custom audiences | No CRM, list or ad-audience tool; list-export servers denied; PII never enters prompts or memory | No tool, deny rule |
| 13 | Confirming autonomy promotions and agent retirements | A promotion takes effect only when you merge the scorecard PR labelled `promotion`; a retirement only by your merge or a plan PR you approve | Ruleset |
| 14 | Claims about health, finance or children | Compliance rules (section 11) and `control/check` block them; the claim still needs your approval onto the sheet | Check, ruleset |
| 15 | Shipping in-app changes, tracking changes and store assets (founder build time) | Agents write the tracking plan and assets as drafts; no tool reaches the product, the tag manager or the stores | No tool |

When a write-live lane opens in P4, it is a GitHub Actions job that runs on your merge, never an agent tool, and pricing, payments, store submission and legal text get no lane at all.
