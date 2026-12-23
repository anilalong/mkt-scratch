# Decisions: the autonomous workforce (releases R2 to R9)

Status: decided 2026-12-21: the recommendation of all 14 design decisions is accepted. This note builds nothing and switches nothing on. Each decision takes effect in the release named in its row, behind the gate of that release. Until then the rules of today hold.

## The problem

Today you approve and merge every agent pull request, and the department is marketing only. The design "Autonomous Workforce: Design Spec and Implementation Plan" (a Claude Doc, dated 2026-11-29, updated 2026-12-21) changes both:

- You approve one document, the mandate (`policy/mandate.yaml`). Inside it, the control plane approves the work that you approve today. Outside it, the ask comes to your queue.
- The department becomes a workforce: an office of the owner, marketing, engineering, finance, product and support, with one objective, one ledger and one budget.
- You read a weekly and a monthly business review and talk to the chief of staff and the heads.

Several of these changes reverse a decision that is on record (see "Decisions on record that these change"). The design therefore asks for your answer to each one before the build starts. The doc is not in this repository, so this note is the repository's record of the answers.

## The 14 design decisions

The numbers are the row numbers of the design's table "Owner decisions before the build starts". Rows 7, 13 and 14 of that table are product questions and are listed in the next section. "Needed by" is the release that first depends on the answer.

| # | Decision | Your answer | Decided | Needed by |
| --- | --- | --- | --- | --- |
| 1 | Replace "an unread merge is not an approval" with the mandate: you approve the limits, and the controls approve work inside them | Yes, in the three steps R3, R4 and R6, each behind its gate | 2026-12-21 | R2 |
| 2 | The objective: net revenue or gross revenue | Net revenue, with limits on the counter-metrics | 2026-12-21 | R2 |
| 3 | One top agent or two: the chief of staff plans the company week and writes the reports, or a separate general manager sets strategy | One. The control note balances it. Look again at the first MBR | 2026-12-21 | R2 |
| 4 | Claims: may the controls approve a product fact that has checkable evidence | Yes. Comparisons, customer numbers, quotes and regulated classes stay with you | 2026-12-21 | R3 |
| 5 | Promotions: automatic up to a ceiling per lane | Yes. Ceiling L1 in R3, L2 per lane in R4 | 2026-12-21 | R3 |
| 6 | Engineering: may the controls merge site changes outside the gated paths, and may a deploy lane with rollback ship them | Yes in R4. Gated paths and the privacy check stay with you | 2026-12-21 | R4 |
| 8 | Chat form: a Claude session that Base opens, or a chat built into Base | The Claude session. A built-in chat needs an API key in Base, stored transcripts, and an end to the rule on free text | 2026-12-21 | R2 |
| 9 | Report delivery: Base only, or also an email | Base only at first. An email, if added, carries a link and no numbers | 2026-12-21 | R2 |
| 10 | Owner check-in window in place of the 72-hour rule | 10 days | 2026-12-21 | R3 |
| 11 | A second model for the controls that approve | Yes. It raises the API cost of each control run | 2026-12-21 | R3 |
| 12 | Departments and their order | Finance in R2. Marketing's lifecycle and pricing agents next. Product and support in R5. Sales in R9, for sales-led B2B only | 2026-12-21 | R2 |
| 15 | Sales-led B2B: who sends outbound sequences | You approve each sequence until the R9 gate passes, then a capped outbound lane. Messages from the founder's own accounts stay with you | 2026-12-21 | R9 |
| 16 | When to build the e-commerce type and the sales department | When the first product of that type is planned. Neither changes the pilot product | 2026-12-21 | R8, R9 |
| 17 | Architecture: a swarm of peer agents, or a hierarchy with a control plane | A hierarchy between tasks, a swarm only inside a task. For one brief, the owner agent may fan out to parallel workers. Three limits apply: a cap on workers and cost for each brief, no worker ships or approves, and the owner agent answers for the combined result. Look again when the work is high-volume and reversible and the overturn rate has stayed low for months | 2026-12-21 | R5 |

Decision 1 is the design itself. No design decision is open, so none blocks the build.

## Product questions, not design decisions

The intake of each product asks these three. The template builds each data pull behind an adapter interface with a fake adapter for tests, and names no payment tool, store platform or CRM. The first product that names a tool causes its adapter to be built.

| # | Question | How it is answered | Needed by |
| --- | --- | --- | --- |
| 7 | Which tool holds the payments, and may a daily read-only pull of totals run | By the intake. A product with no payments source reports revenue as not measured | Product setup |
| 13 | The product type | By an intake pull request of the product. The type picks the north star, the rollout and the departments | Product setup |
| 14 | The store platform or the CRM | By the intake. Each adapter serves one tool and is built for the first product that names it | Product setup |

## Decisions on record that these change

Each row is a decision that stays in force, in the file named, until the release in the last column is built and its gate has passed.

| Decision on record | Where | Change | By decision | In force from |
| --- | --- | --- | --- | --- |
| "An unread merge is not an approval": automatic merge on `control/check` was rejected | `docs/roadmap.md`, "Decisions for you" and "Review notes" | You approve a mandate once. The control App merges routine work under it | 1 | R3 for internal work, R4 for live actions, R6 for spend |
| You approve every claim, confirm every promotion and ship every tracking and in-app change | `policy/always-human.md`, items 10, 13 and 15 | Partly delegated: product facts with checkable evidence, promotions up to the lane ceiling, site changes outside the gated paths | 4, 5 and 6 | R3 for claims and L1, R4 for L2 and site changes |
| No owner action for 72 hours pauses T1 and T2 | `guardrails.yaml`, row g28 | Replaced by an owner check-in with a window of 10 days | 10 | R3 |
| Base never sends free text to a routine | Owner Desk, `docs/SECURITY.md` section 6a, decision B45 | Kept. Chat opens a Claude session in the agent's role, and Base sends no text | 8 | No change |

## What these decisions do not change

- No session gets a write-live tool. Autonomy changes who opens the gate. It does not hand a tool to an agent.
- Control agents stay outside the departments and report to you. No agent approves its own work, and no doer can pause, freeze or demote.
- Budgets, caps, the learning budget and the envelope are never delegated. Nor are a new lane, key, scope, network host, data source or department.
- Price, payments, legal text, contracts, store submission, list export, messages to named people, crisis statements and interviews stay your actions.
- The budget needs no decision now: the caps of 300 USD a month for agents and 100 USD a month for paid spend stay until the first MBR shows the cost and the return per department.

## What is needed from you

Nothing for this note beyond the merge. Before the build goes on:

1. Confirm that G1 has passed in the pilot product's repository, or name the date. R2 is built before G1 and switched on after it.
2. Create one scratch repository for the spikes 0.4 (the talk session) and 3.1 (how a delegated merge reaches `main`).

Then the roadmap gets the releases R2 to R9 and `docs/CONTRACTS.md` gets the reserved sections 27 to 30 (package 0.2). `policy/always-human.md` stays as it is until package 3.9.
