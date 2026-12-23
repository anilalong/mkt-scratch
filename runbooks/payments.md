# Payments snapshot

Use when a product takes payments and you want revenue in the reports (release R2). The steps set up the daily job `data-pull-payments` ([docs/CONTRACTS.md](../docs/CONTRACTS.md) section 28). Claude does none of the GitHub steps for you: you make the key, you make the environment, and you set the values. No key goes into a file, a session, a prompt, an issue or a pull request.

**What the job does.** Every day at 02:53 UTC it asks the payment tool for the last 35 days and keeps totals only: one row per day, plan, country and currency, with the amount paid, the amount refunded and the two counts. No customer id, email or order id is stored: the snapshot has no key for one, and the check refuses any other key. A country with fewer than 3 payments in the 35 days is stored as `(other)`. The snapshot goes to the branch `data` as `data/pay/<date>.json`. An agent reads it only as a copy under `inputs/untrusted/`.

**Where the build stands.** The template holds the job and a fake adapter for the tests. It holds no adapter for a real payment tool yet. The adapter for your tool is written once, in a template session, after steps 1 and 2. Steps 3 to 9 wait for it. Until then leave the job off: a report shows revenue as `not measured`, and that is correct.

**Time.** Steps 1 and 2: about 40 minutes (estimate). Steps 3 to 9, once the adapter is merged and synced: about 45 minutes (estimate).

## Before you start

- The environment `control` holds the `mkt-control` App secrets ([phase1.md](phase1.md), week 2). The job commits with that App.
- You can create an API key in the payment tool.

## Steps

1. **Name the tool in the intake (5 minutes).** A new product answers the two questions in `/intake`: `payments_tool` (the tool as one word in small letters, such as `stripe`, or `none`) and `payments_pull` (`yes` or `no`). A product past Day 0 has an intake without them. Add the two lines yourself, by owner pull request, at the end of the front matter of `memory/00-intake.md`:

   ```text
   payments_tool: "stripe"
   payments_pull: "yes"
   ```

   **Pass.** `intake-check` is green on that pull request. The two fields start nothing: they tell the build which adapter the product needs.
2. **Run the spike of the tool's API (30 minutes).** This is build package 0.5, on your machine. With a read-only key, call the tool's API for daily totals per plan and country. Record three things in a decision note under `docs/decisions/`: the endpoints, the narrowest scope the key can have, and whether refunds come as separate entries. Revoke that key when you are done. Then start a template session with the package that builds the adapter: one module in `scripts/control/payments/`, named after the tool, and its slug added to `ADAPTERS`. Merge it and sync the product ([template-sync.md](template-sync.md)).

   **Pass.** `python3 scripts/control/data_pull_payments.py fetch --out /tmp/pay` on your machine, with `PAYMENTS_TOOL` set to your tool and no key, answers `set the secret PAYMENTS_API_KEY`, not `no adapter for the payment tool`.
3. **Create the key (10 minutes).** In the payment tool, create a restricted, read-only API key with the scope the decision note names and nothing more. It must not be able to refund, charge, change a price or read a card. Keep it in your password manager only until step 4.
4. **Make the environment `data-payments` (10 minutes).** On GitHub: the repository > Settings > Environments > New environment, name `data-payments`. Deployment branches and tags: "Selected branches and tags", add the rule `main` only. No required reviewer. No wait timer. Under Environment secrets add `PAYMENTS_API_KEY` with the key. Under Environment variables add `PAYMENTS_TOOL` with the tool's slug, the name of the adapter module. Do not add the key under Settings > Secrets and variables > Actions: a repository secret is readable by every workflow.

   **Pass.** The environment lists one secret, `PAYMENTS_API_KEY`, and one variable. The repository's own secret list does not hold `PAYMENTS_API_KEY`. Record row D83.
5. **Protect the branch `data` (10 minutes, once per repository).** When the Search Console snapshot is set up, the ruleset `data` exists and you skip this step. Else do step 6 of [search-console.md](search-console.md): it restricts creations, updates and deletions of `data` to you and the `mkt-control` App.
6. **Add the registry row (5 minutes).** By owner pull request, add one row to the tool access registry in `memory/17-tracking-plan-registry.md`, in the form that [docs/CONTRACTS.md](../docs/CONTRACTS.md) section 28 shows: finance_lead, the workflow, scope `R`, the environment and its secret.
7. **Turn the job on and run it (5 minutes).** Settings > Secrets and variables > Actions > Variables > New repository variable: `MKT_DATA_PAYMENTS_ENABLED`, value `true`. Then Actions > `data-pull-payments` > Run workflow, Use workflow from: `main`.

   **Pass.** Both jobs are green. The branch `data` holds `data/pay/<today>.json`, in a commit `data-pull-payments: pay <today>` whose author is the `mkt-control` App. The log of `fetch` shows counts only: no amount, no plan, no key. In a cloud session on the repository, `scripts/read_snapshot.sh pay latest` prints an `inputs/untrusted/` path. Record row D84.
8. **Check the branch rule (5 minutes).** Run the workflow once more with Use workflow from: any branch other than `main`. **Pass.** The job `fetch` does not start: GitHub says that the branch may not use the environment `data-payments`, so the key is never read. Record row D85.
9. **Compare one day by hand (10 minutes).** Open `data/pay/<today>.json` on the branch `data`. Pick one day that is at least three days old. Add the `gross` and the `refunds` of its line under `daily` for your main currency, and compare them with the tool's own report for that day. Amounts in the snapshot are in the smallest unit of the currency: `2400` in USD is 24.00 dollars. **Pass.** Both numbers match. When they do not, switch the job off (below) and say so in the session that built the adapter: the decision note of step 2 names what the tool's amounts include.

## Reading a snapshot

| Key | Means |
| --- | --- |
| `rows` | One line per day, plan, country and currency |
| `daily` | One line per day and currency: the total of that day's rows |
| `gross` | The amount of that day's payments, before refunds, in the smallest unit of the currency |
| `refunds` | The amount refunded that day. A refund counts on the day of the refund, not on the day of the payment |
| `payments`, `refund_count` | How many payments and how many refunds |
| `(other)` as a country | Countries with fewer than 3 payments in the 35 days, summed |
| `(other)` as a plan | A plan whose id is not a plain id of letters, digits, `.`, `_`, `:` and `-` |
| `counts.records_invalid` | Entries of the tool the job left out: another currency form, a date outside the window, a number that is not whole. Above 0 for several days, tell the session that built the adapter |

Currencies are never added together. Net revenue, and the conversion to one currency, are the Finance Lead's work in memory section 18, with the snapshot copy as the source.

## When the job is red

| The `fetch` log says | Do |
| --- | --- |
| `MKT_DATA_PAYMENTS_ENABLED is not exactly true` | The value has another letter case or a space. Set it to `true` |
| `run data-pull-payments from main` | Run it with Use workflow from: `main` |
| `set the variable PAYMENTS_TOOL` or `set the secret PAYMENTS_API_KEY` | Step 4: the value is missing in the environment `data-payments` |
| `no adapter for the payment tool that PAYMENTS_TOOL names` | The adapter of step 2 is not in this repository yet. Sync the template, or fix the slug |
| `the fake adapter reads no payment tool` | `PAYMENTS_TOOL` is `fake`. Set your tool's slug |
| `HTTP 401` or `HTTP 403` | The key is revoked or lacks the scope. Create a new one (step 3) and update the secret |
| `HTTP 429` or `HTTP 5xx`, or `no answer` | The tool refused or was down. The next daily run reads the whole 35 days again, so nothing is lost |
| `the snapshot would hold the key` | The adapter put the key into a field. Switch the job off, revoke the key, and report it to the session that built the adapter |
| `more than 100000 rows` | The product has too many plan and country pairs for one snapshot. Nothing was written. Report it; the format needs a decision |

A red `commit` job with `the snapshot fails its check` wrote nothing to `data`. Its log names the rule, never a value.

## Rotate the key

Quarterly with the other secrets ([secret-rotation.md](secret-rotation.md)), and at once after a suspected leak. Create a new key with the same scope (step 3), update `PAYMENTS_API_KEY` in the environment `data-payments`, run the workflow from `main`, and revoke the old key when both jobs are green. Update the date of the registry row.

## To turn it off

Delete the repository variable `MKT_DATA_PAYMENTS_ENABLED`, or set it to anything but `true`: both jobs are skipped from the next run. To remove the access as well, delete the secret `PAYMENTS_API_KEY` from the environment `data-payments` and revoke the key in the payment tool. The snapshots already on `data` stay.
