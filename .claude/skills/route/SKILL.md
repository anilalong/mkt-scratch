---
name: route
description: "Sets the approval tier (T0 to T3) of a brief from the 12 router signals with scripts/route.sh and writes it into the brief's hitl_tier front matter and section. Use for every new or changed brief."
argument-hint: "briefs/BRIEF_ID.md"
---

# /route

Brief to route: $ARGUMENTS

The router is `scripts/route.sh`, a port of the department page's router. It prints one JSON line with `tier`, `blocked`, `reasons`, `approver` and `sla`. Thresholds come from the page defaults (T2 spend band from 50 USD per day, T3 above 500 USD per day, T2 above a reach of 1,000) unless the `router:` map in `guardrails.yaml` sets them. Words in capitals inside commands are placeholders.

## Steps

1. Read the brief. Read `.mkt/control-memory/05-approved-claims.md`, `12-budget-guardrail-state.md` and `13-integrity-status.md` when they exist (`/make` fetches them; else run `scripts/fetch_control_memory.sh`).
2. Run `scripts/route.sh --list-actions` and pick the one action key that matches the deliverable. Internal research, drafts and reports are `research_draft`. A draft that will become a public change takes the key of that change.
3. Set the signals from the brief. Add a flag only when the brief supports it:

| Flag | Set it when |
| --- | --- |
| `--spend-per-day N` | budget_cap or constraints name money per day, in USD |
| `--reach N` | the output reaches more people or pages than zero; N is the audience size |
| `--level L0` | the owner's trust level; every doer is L0 in release 1, which is also the default |
| `--claim-not-on-sheet` | the deliverable needs a claim that is not on the Approved Claims Sheet |
| `--contact-named-person` | it drafts a message to a named person: press, creator, partner, customer |
| `--untrusted-inputs` | untrusted_inputs is not none |
| `--irreversible` | the action cannot be undone within 24 hours |
| `--first-run` | `git grep -l "agent: OWNER" -- cards` prints no earlier card by this owner for this kind of task |
| `--touches-sensitive` | price, legal, privacy, list export, custom audience, card or cap |
| `--over-20pct-cap` | a bid or budget change above 20 percent of the approved cap |
| `--freeze-active` | the guardrail state or integrity status lists an active freeze on this lane |
| `--confidence N` | only when routing from a result card; below 0.7 raises one tier |

4. Run `scripts/route.sh --action KEY FLAGS`, with each flag as its own word and no quotes around numbers.
5. Edit the brief:
   - front matter: `hitl_tier: TIER`;
   - section `## hitl_tier`: the tier, then the reasons joined with semicolons, then the approver and the SLA.
6. If `blocked` is true, do not hand the brief to its owner. Tell the caller: nothing runs on that lane until a control agent or the owner clears the freeze.
7. Run `scripts/card.sh brief-check` with the brief path. Fix with Edit until it prints ok.

## Rules

- Never lower a tier the router gives. Only the owner may, in the PR.
- The always-T3 actions (price, contract, payment, card, crisis, legal statement, list export, custom audience) stay T3 at every level.
- When unsure whether a signal applies, set it. A higher tier costs owner minutes; a lower one can cost a live mistake.
- After the work, the result card can raise the tier again: `scripts/route.sh --tier-floor TIER --card cards/BRIEF_ID.md` reads confidence and instruction_found from the card. It ignores the card's first_run, because the brief's tier already holds the first-run step and the router raises a tier for a first run once.
