# Memory revert

Stub. Written in full in P2, when memory PRs start landing every week.

Use when a merged memory PR put a wrong fact, an injected instruction, an unapproved claim or PII into a memory section.

## Steps (draft)

1. PII first: if the section holds PII, follow guardrail g26 (delete the entry, pause the lane, notify within 1 hour) before anything else.
2. Find the memory PR from the provenance block at the end of the section (`brief_id`, `agent`, `sources`).
3. Doer-owned section on `main`: open a revert PR of that merge commit from a branch outside `claude/` (an owner PR). Merge it with green checks.
4. Control-owned section on `control-state`: commit the correction to `control/memory/` on `control-state` yourself, with a commit message naming the bad commit.
5. PII in git history: a revert does not remove it. Rewrite history only by a separate, deliberate owner decision; record it in `COMPAT.md`.
6. Tell the section owner through the next brief; the result card of the bad PR's brief is re-reviewed.

## Pass (draft)

- The section no longer holds the bad lines on its branch; the revert PR or commit is linked in the incident issue.
- The sweep's next injection and PII scan of memory is clean.
