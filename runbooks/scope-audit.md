# Scope audit

The Compliance and Policy Reviewer's monthly audit of the tool access registry, `memory/17-tracking-plan-registry.md` (CONTRACTS.md 16.9). It runs without a model in the daily `control-sweep`: from week 7 after day0, on the first sweep of each month. It writes one `scope-audit` line per finding to `control/ledger/controls.md` on `control-state`, and opens an issue labelled `page`, titled `page: scope audit <YYYY-MM>`, when a finding is a block. About 20 minutes of the monthly 120.

## When the page arrives

1. **Read the findings.** The page lists the block findings by id (`SA-01`). The full list, warnings included, is in the sweep run: Actions > `control-sweep` > the run > the `scan` job's summary, or the artifact `sweep-scan`, files `scope-audit.md` and `scope-audit.json`.
2. **Decide each block.** Granting or widening access is yours alone.
   - `unregistered`: a session can reach a tool or host with no registry row. Either the grant is wanted: add the row (agent, tool, scope, secret store, the PR, the date). Or it is not: remove the reach by an owner PR (the agent file's `tools:` line, `.claude/settings.json` `permissions.deny`, `DOER_SCRIPTS` in `scripts/lib/bash_policy.py`, `MCP_ALLOWED` in `.claude/hooks/hooks.py`), and delete the key from the environment.
   - `no-scope`: give the row one scope, `R`, `WD`, `WL internal`, `WL <lane>` or `spend`. The design says a grant without a scope is revoked: until the row has one, delete or disable the key.
   - `scope-too-wide`: narrow the row and the key to what the rule allows. `level-wl`: WL needs a lane the agent holds at L2 or L3 in `control/trust.yaml`. `spend-lower-only`: spend is only for budget_controller, lower-only. `always-human`: no write-live on pricing, payments, store submission or legal text. `denied-in-settings`: the deny list removes that tool; drop the row. `design`: the design never gives the agent that scope.
3. **Warnings.** `sleeping-agent`: the agent is asleep or paused; revoke its key and remove the row, or keep it with a reason if the agent wakes again soon. `no-pr`: write the pull request number into "granted by PR".
4. **Fix the registry.** Memory section 17 belongs to tracking_ops_specialist: put the fix in a brief for it (a memory PR, labelled `memory`, with a provenance block), or open the registry PR yourself as an owner PR from a branch outside `claude/`. Wait for green checks, then merge.
5. **Close the page.** Comment the cause and the fixing PR, then close the issue.

## Run it now

Actions > `control-sweep` > Run workflow, branch `main`, tick "Run the monthly scope audit even before week 7 or if it already ran this month". Findings already in the ledger this month are not written again, and an existing page for the month is reused.

On your machine, read-only, with a copy of `control/trust.yaml`:

```bash
mkdir -p .mkt && git fetch origin control-state
git show origin/control-state:control/trust.yaml > .mkt/trust.yaml
python3 scripts/control/scope_audit.py run --trust .mkt/trust.yaml --md .mkt/scope-audit.md
```

Exit 0: no block. Exit 1: a block, or an input could not be read.

## Pass

- Every block finding of the month has a merged fix or a deleted key, and the page is closed with the cause.
- The next month's audit lists none of them again.
- For G3: the gate PR links the month's `scope-audit` lines; a `<month> clean` line is the evidence that no grant lacks a scope.
