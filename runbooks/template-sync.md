# Template sync

Once a month, one way: the template's `main` into each product repository, by one owner pull request ([roadmap](../docs/roadmap.md), Phase 5). About 30 minutes a product. The tool is `scripts/template_sync.sh` (its rules: `scripts/template_sync.py`). It never pushes, never calls `gh` and never touches `control-state`.

## The rule

A fix found in a product goes to the template first, as an owner pull request in `mkt-template`; the next sync brings it to every product. Never fix a template-owned file in a product by hand: the next sync puts the template's copy back. The named analytics queries are the exception: `policy/analytics-queries/` encodes the product's own event schema, so each product edits its copy. The sync only seeds a query file the product lacks and never had; a fix to a query the product already has is copied into the product by hand. The sync refuses to run from a product into the template (the source's intake must be blank).

Switches are repository variables, never edits. `.github/workflows/heartbeat.yml` is template-owned: its 15-minute guardrail schedule is always declared and runs only while the variable `MKT_GUARDRAILS_15MIN` is `true`, and the G4b `lower` job is built in the template behind its own variable (CONTRACTS.md sections 24.1 and 24.5). If an older product uncommented the schedule or added a job in `heartbeat.yml`, set the variable instead before you merge a sync: the sync puts the template's file back.

| Class | Paths | What the sync does |
| --- | --- | --- |
| Product-owned | `memory/`, `plan/`, `briefs/`, `cards/`, `drafts/`, `actions/`, `inputs/`, `ledger/`, `reports/`, `asks/`, `directives/`, `design/agent-models.json`, `policy/lanes.yaml`, and the `control-state` branch | Never touched. The summary counts the files that differ. |
| Seeded | `policy/analytics-queries/`, `policy/search-console/`, `memory/18-revenue-ledger.md`, `memory/19-company-plan.md` | Product-owned, with one addition: a file the template has and this product lacks, and never had in its history, is copied once and listed as seeded. A product created before the template had a query gets it this way. A file the product has, or deleted, is never touched again. When a memory section is seeded, the sync asks you to copy its row from the template's `memory/INDEX.md` and `memory/OWNERS` into this product's two files, which it never changes. |
| Regenerated | `.claude/agents/`, `agents-dormant/`, `policy/scopes.yaml` | Never copied. `scripts/gen_agents.sh` writes them from this product's enable list, model map and trust levels. |
| Merged | `guardrails.yaml`, `CLAUDE.md`, `COMPAT.md`, `policy/mandate.yaml` | The template's file with this product's values: the `router:` thresholds, each row's `threshold` and `active` and its `# fill_guardrails` lines, each `expected:` row's `days` and expected-by time; the first paragraph of `CLAUDE.md`, which names the product. New template rows come in as the template has them. `COMPAT.md` the other way round: this product's file stays line for line (its Day 0 results), and the template's rows (D69, F11), numbered items, tables and sections it lacks are added by id; a row this product has keeps this product's text even when the template's wording differs (a note counts them). A table row without an id (section 4's shared items) is never copied: a note names its line in the template's file, and you add it by hand if it applies. `policy/mandate.yaml` (the mandate, `docs/CONTRACTS.md` section 29) keeps every value of this product, because each one is your approval; a department that only the template names gets a row at mode A, and the sync never raises a mode, delegates a class or opens a lane. |
| Pack sources | `packs/` | The other departments' packs, synced as template-owned files: the template's tests read them, so the product's copy is the template's. A product without `packs/` gets it. |
| Template-owned | Everything else | The product's copy becomes the template's, byte for byte and mode for mode. A file the template deleted is deleted. A file the template never had (a lane's `ship-<slug>.yml`, for example) stays and is listed as product-only. |

When the sync changes the generator's code and `design/spec.json` together, it holds `design/spec.json` back: `agents-drift` checks the pull request with `main`'s generator, so the new design comes in a second sync after the merge.

## Once per product clone

```bash
cd /Users/anil/Dev/Marketing/mkt-<product>
git remote add template https://github.com/anilalong/mkt-template.git
```

## Steps

1. **Prepare.** `git switch main`, `git pull --ff-only`, `git fetch template`, `git fetch origin control-state`. `git status` must be clean: the tool refuses uncommitted or untracked files, a branch other than `main`, and a `main` that differs from `origin/main`.
2. **Dry run.** `scripts/template_sync.sh --dry-run`. Once per product, if its `scripts/template_sync.py` still skips `packs/` (`grep -c 'never part of the marketing sync' scripts/template_sync.py` prints 1; COMPAT.md item 231): run the template's copy instead, here and in step 3, from this clone: `bash /Users/anil/Dev/Marketing/mkt-template/scripts/template_sync.sh --dry-run` (that clone's `main` pulled first). The sync brings the new tool, so later syncs use this product's copy. Read the lists: added, updated, deleted, merged, held back, product-only, and the notes. A product-only file under a template-owned path is a product-local fix: move it to the template first, or keep it as product data (a lane workflow written by `scripts/new_lane.sh`).
3. **Sync.** `scripts/template_sync.sh`. It writes one commit on `template-sync/<date>` (date in `MKT_TZ`, else UTC; `--date` to change it) and switches to it. A local clone of the template works too: `--template /Users/anil/Dev/Marketing/mkt-template` reads its `main`.
4. **Regenerate**, unless the output says the generator's code changed: `scripts/gen_agents.sh --trust-ref origin/control-state`. If it wrote files: `git add .claude/agents agents-dormant policy/scopes.yaml` and commit. When the generator's code changed, regenerate in its own owner pull request after the merge (CONTRACTS.md section 19).
5. **Test.** `python3 -m unittest discover -s tests -p 'test_*.py' -t .`
6. **Push and open the pull request by hand.** `git push origin template-sync/<date>`, then open the compare URL the tool printed: base `main`, title `Template sync <date>`. It is an owner pull request: `protected-paths` and `control/check` report "not applicable", so you are its only reviewer. Read the diff of `.claude/`, `.github/`, `guardrails.yaml`, `CLAUDE.md`, `COMPAT.md` and `policy/mandate.yaml` line by line. A change to the mandate makes `mandate-check` read the pull request: it passes only when every commit of the pull request is yours. A change to `.github/workflows/heartbeat.yml` that removes a schedule or a job the product relied on means a switch was set by an edit: set its variable (above) before the merge.
7. **Merge** with every required check green: `scripts/owner_merge.sh <n>` (it refuses unless every check on the head is green; [day0.md](day0.md) step 3, test B).
8. **After the merge.** If the output named `control-state-layout/` files, apply the same change to `control-state` by hand (an owner commit starting `owner:`); the branch is never re-initialised. If it held `design/spec.json` back, or said that the template's mandate has a form this copy of the code does not read, run steps 1 to 7 again. If new guardrail rows name a cap, run `scripts/fill_guardrails.sh` in an owner pull request. New `COMPAT.md` rows come as the template has them: fill or re-test each for this product when the runbook step its row names runs. A new `expected:` row needs its `expected_by_local` before the heartbeat runs. If the sync changed a routine's saved prompt (the `prompt` of a routine in `pack.json`; milestone M1 changed the Make prompt), open that routine at claude.ai/code and set its prompt to the new text exactly; the template cannot change a routine. A sync changes hook paths and owner paths (`scripts/lib/`, `.claude/hooks/`, `.claude/settings.json`): until you press Update branch on an open agent pull request, the hooks refuse a switch to its branch (`git-behind-main`), `card.sh rework` skips it and Make skips its refresh. Press Update branch on each one you still want worked (or close it), then ask for changes again on the new head (COMPAT.md items 219 and 220). That merge commit is authored by you, so the pull request's `merged` line records `edited=true`. A product that passed Day 0 before items 216 to 218 (2026-10-31): create the `agent-branches` ruleset as [day0.md](day0.md) step 3 action 3 says, run test C step 2 and record row D73, then record row D74 from the `merge-audit` run of the first merged pull request that wakes or pauses an agent (a plan pull request), with whether it opened a page.

| The tool says | Do |
| --- | --- |
| uncommitted or untracked changes | Commit them on an owner branch, stash them, or remove them |
| not `main`, or `main` is not `origin/main` | `git switch main`, `git pull --ff-only` |
| the branch exists | Finish or delete the earlier sync branch, or pass `--date` |
| the source is a product repository | `--template` names a product; name the template |
| cannot merge `guardrails.yaml` | The file does not parse in one of the two repositories; fix it there by owner pull request |
| `policy/mandate.yaml` in this product does not hold its form | The message names the rule and the key. Repair the file by owner pull request (`scripts/fill_mandate.sh --dry-run` prints the same rules), then sync again |
| cannot merge `COMPAT.md` | The message names the line: a repeated row id or item number, a table line outside a table, or a template table or section whose rows this product holds under another header. Fix this product's file by owner pull request (give it the template's header), then sync again |

## Pass

- The sync pull request merged with every required check green and no hand edit beyond the tool's commit and the regeneration commit (G5: "merged once in each repository with no manual fix").
- On `main` after the merge (after the second sync when `design/spec.json` was held back), `scripts/gen_agents.sh --check --trust-ref origin/control-state` exits 0, and `scripts/template_sync.sh --dry-run` against the same template commit prints "no change".
