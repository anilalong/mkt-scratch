# Plans

The CMO's plans live here. Only plan PRs (`claude/plan/<YYYY-MM-DD>`) and the Day 0 intake PR (`claude/intake/<YYYY-MM-DD>`) change this folder.

| File | Written by | When |
| --- | --- | --- |
| `foundation.md` | `/intake` on Day 0 (through `scripts/day0.sh`), from the Foundation row of the product type's rollout | The Day 0 intake PR. Its merge starts the marketing clock and the 8-week L0 clock. |
| One file per week | The cmo agent in your Monday session, `/plan` | Each Monday after the Sense PR. Merge means approved; close means returned. |

A plan is one page: the bottleneck with the number that proves it, 3 bets, hypotheses, budget split, kill dates, and the wake and pause list. The wake and pause list also changes `memory/enable-list.yaml` in the same PR, inside the `enable-list` check. `control-premortem` comments three failure modes on every PR labelled `plan`. The Chief of Staff writes the briefs in `briefs/` from the merged plan.

In Foundation the Make routine runs from `foundation.md`: on its first run the Chief of Staff writes the Foundation briefs from it.
