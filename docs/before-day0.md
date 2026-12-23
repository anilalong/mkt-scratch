# Before Day 0: owner checklist

You do this once, before the first product's Day 0. It takes about 90 minutes. Nothing here runs an agent. Each item says what to do, where to do it, and when it is done. Then follow [runbooks/day0.md](../runbooks/day0.md).

Your GitHub account is `anilalong`. `mkt-bot` and `mkt-control` are the design's names for two roles, the machine account and the control GitHub App. Both names are global on GitHub and both are taken by other accounts (checked 2026-10-19), so yours are `anilalong-mkt-bot` and `mkt-control-anilalong` (its bot login `mkt-control-anilalong[bot]`). Wherever this repository says `mkt-bot` or `mkt-control`, use those; `COMPAT.md` row D2 records them, and you add the App's Client ID there on Day 0.

Sources: [roadmap.md](roadmap.md) ("Before Day 0", Phase 0 steps 2 to 4), [CONTRACTS.md](CONTRACTS.md), [claude-code-facts.md](claude-code-facts.md).

## Summary

| # | Item | Minutes | Done |
| --- | --- | --- | --- |
| 1 | Local tools | 10 | [ ] |
| 2 | Template test suite passes | 5 | [ ] |
| 3 | Read GitHub's rule on machine accounts | 10 | [ ] |
| 4 | Create the machine account `mkt-bot` | 15 | [ ] |
| 5 | Check the GitHub plan allows rulesets on private repositories (GitHub Pro) | 10 | [ ] |
| 6 | Create the GitHub App `mkt-control` (no private key yet) | 15 | [ ] |
| 7 | Push the template to the private repository `mkt-template` | 15 | [ ] |
| 8 | Create the `control-state` branch in `mkt-template` | 5 | [ ] |
| 9 | Confirm the Max plan | 2 | [ ] |
| 10 | Console account for the API key | 10 | [ ] |
| 11 | Headless hook check with `claude -p` | 15 | [ ] |

## 1. Local tools

**What.** Install and sign in to the tools the Day 0 runbook uses on your machine: `git`, `python3` 3.9 or later, the GitHub CLI `gh`, and Claude Code.

**Where.** Your terminal.

```bash
git --version
python3 --version          # 3.9 or later
gh auth status             # must say: Logged in to github.com account anilalong
claude --version           # the template was tested with 2.1.296
```

If `gh auth status` shows another account, run `gh auth login` and sign in as `anilalong`.

**Done when.** All four commands print a version or a login, `gh` is signed in as `anilalong`, and you have noted the `claude --version` output for `COMPAT.md`.

## 2. Template test suite passes

**What.** Run the template's unit tests: hooks, checks, scripts, docs. They use a fake `gh` and make no network call.

**Where.** The template folder.

```bash
cd /Users/anil/Dev/Marketing/mkt-template
python3 -m unittest discover -s tests -p 'test_*.py' -t .
```

**Done when.** The last line is `OK` (skips are allowed, failures are not). The status of each part is in [build-status.md](build-status.md).

## 3. Read GitHub's rule on machine accounts

**What.** The design uses one machine account, `mkt-bot` (yours: `anilalong-mkt-bot`, item 4), shared by every product. GitHub's terms allow one machine account per person next to a free personal account. This is unverified: read the rule yourself before you create the account.

**Where.** GitHub Terms of Service, section B "Account Terms", item 3 "Account Requirements": <https://docs.github.com/en/site-policy/github-terms/github-terms-of-service>.

**Done when.** You have read the section and decided that `mkt-bot` fits it: a machine account that you control, that has its own email address, and that only performs automated tasks. Note the date you read it; it goes into `COMPAT.md` row D1 on Day 0. If you decide it does not fit, skip item 4: on Day 0 your own identity becomes the connection and `COMPAT.md` records the fallback.

## 4. Create the machine account `mkt-bot`

**What.** A separate GitHub account that every cloud session and routine will act as. It gets write access to each product repository and nothing else.

**Where.** In a private browser window, so you stay signed in as yourself elsewhere:

1. Open <https://github.com/signup>.
2. Email: its own email address, one you control that no other GitHub account uses.
3. Username: `anilalong-mkt-bot`. The name `mkt-bot` is taken by someone else's account (it exists since 2025-05-21; checked 2026-10-19); use your login everywhere this repository says `mkt-bot`, and on Day 0 store it in the repository variable `MKT_BOT_LOGIN` ([runbooks/day0.md](../runbooks/day0.md) step 2), which has no default: no script falls back to `mkt-bot`, a stranger's login.
4. Verify the email address.
5. Profile picture > Settings > Public profile > Bio: `Machine account operated by @anilalong.`
6. Profile picture > Settings > Password and authentication > Two-factor authentication > Enable. Use an authenticator app. Save the recovery codes and the password in your password manager.
7. Do not join any organization. Do not create a personal access token now (week 1 creates one for the protected-push drill).

**Done when.** You can sign in as `anilalong-mkt-bot` with two-factor authentication, Settings > Password and authentication shows two-factor authentication enabled, and Settings > Organizations lists none.

## 5. Check the GitHub plan allows rulesets on private repositories

**What.** The `main` ruleset needs required reviews on a private repository, and GitHub Free does not offer Rulesets there: on 2026-10-19 the private `mkt-template` repository answered "Upgrade to GitHub Pro or make this repository public to enable this feature" for rulesets. So GitHub Pro on your personal account is required before Day 0 (an organization plan would also offer rulesets; that path is unverified here). Environment secrets on a private repository need the same plan (CONTRACTS.md section 16.2).

**Where.**

1. Profile picture > Settings > Billing and licensing (or <https://github.com/settings/billing>). Read the plan name: GitHub Free or GitHub Pro. On GitHub Free: Upgrade to GitHub Pro.
2. After item 7, open the private `mkt-template` repository > Settings > Rules > Rulesets > New ruleset > New branch ruleset. Read the page. The upgrade notice ("Upgrade to GitHub Pro or make this repository public to enable this feature") or a "not enforced" notice means the plan is not enough yet. Leave the page without saving.

**Done when.** Settings > Billing and licensing shows GitHub Pro, and the ruleset page shows neither the upgrade notice nor a "not enforced" notice. Note the plan for `COMPAT.md` row D13.

## 6. Create the GitHub App `mkt-control` (the private key waits for week 2)

**What.** The identity of the control workflows. Only it and you may update the `control-state` branch. Created once under your account, installed on each product repository on Day 0.

**Where.** Profile picture > Settings > Developer settings > GitHub Apps > New GitHub App (or <https://github.com/settings/apps/new>). Fill in:

| Field | Value |
| --- | --- |
| GitHub App name | `mkt-control-anilalong`. App names are global and `mkt-control` is taken (checked 2026-10-19); use your App's name everywhere this repository says `mkt-control`. Its bot login is `mkt-control-anilalong[bot]`, the value of `MKT_CONTROL_BOT_LOGIN` (Phase 1 week 2). |
| Homepage URL | `https://github.com/anilalong` |
| Callback URL, Setup URL | empty |
| Request user authorization (OAuth) during installation | off |
| Webhook > Active | off (untick it) |
| Repository permissions > Contents | Read and write |
| Repository permissions > Pull requests | Read and write |
| Repository permissions > Commit statuses | Read and write |
| Repository permissions > Issues | Read and write |
| Repository permissions > Metadata | Read-only (set automatically) |
| All other repository, organization and account permissions | No access |
| Subscribe to events | none |
| Where can this GitHub App be installed? | Only on this account |

Click Create GitHub App. Then, on the App's General page:

1. Note the Client ID (a string; the same page also shows the numeric App ID, which the workflows no longer use). It becomes the secret `MKT_CONTROL_APP_CLIENT_ID` of the Actions environment `control` on Day 0: `actions/create-github-app-token@v3` takes the Client ID and deprecates the App ID input.
2. Do not generate a private key now. In week 2 ([runbooks/phase1.md](../runbooks/phase1.md)) you generate it, paste it straight into the `control` environment's secret `MKT_CONTROL_APP_PRIVATE_KEY`, and delete the downloaded file. Nothing needs storing: a lost key is replaced by generating a new one and revoking the old one.

Do not install the App anywhere yet. Day 0 step 2 installs it on the product repository only.

**Done when.** The App's General page shows the Client ID, Webhook inactive, and no entry under Private keys (week 2 generates the one key); Permissions & events shows the four Read and write permissions above and nothing else; Install App shows no installation.

## 7. Push the template to the private repository `mkt-template`

**What.** Put this folder on GitHub as a private template repository. Product repositories are created from it.

**Where.** First check that nothing secret is in the folder, then commit:

```bash
cd /Users/anil/Dev/Marketing/mkt-template
git status
git ls-files --others --cached --exclude-standard | grep -E '\.pem$|\.env$|\.p12$' || echo "no key files"
python3 -m unittest discover -s tests -p 'test_*.py' -t .
git add -A
git commit -m "mkt-template v0"
```

On GitHub: <https://github.com/new>. Owner `anilalong`, Repository name `mkt-template`, Private, no README, no .gitignore, no license. Create repository. Then:

```bash
git remote add origin https://github.com/anilalong/mkt-template.git
git push -u origin main
```

Mark it as a template: repository > Settings > General > tick Template repository.

Do not add `intake-check` to this repository's required checks or rulesets: the template's `memory/00-intake.md` is blank on purpose, so `intake-check` fails on any pull request that touches it. Only product repositories require it (Day 0 step 3).

**Done when.** <https://github.com/anilalong/mkt-template> shows the Private label and the Use this template button, and `git status` says your branch is up to date with `origin/main`.

## 8. Create the `control-state` branch in `mkt-template`

**What.** Run [scripts/init_control_state.sh](../scripts/init_control_state.sh) once against the template. It creates the orphan branch `control-state` from `control-state-layout/` (CONTRACTS.md section 15). This proves the script works against GitHub before Day 0. Product repositories do not copy this branch: on Day 0 you create each product repository without "Include all branches" and run the script there.

**Where.** Your terminal, with `ROLE` unset (the script refuses to run otherwise):

```bash
cd /Users/anil/Dev/Marketing/mkt-template
git status                             # control-state-layout/ must be committed
scripts/init_control_state.sh          # creates the local branch; never pushes
git push origin control-state
git ls-remote --heads origin control-state
```

The script checks the seed (`kill.yaml` is `rows: []`, `trust.yaml` lists every agent of the spec, `state.json` has the contract keys) and leaves your working tree and current branch alone.

**Done when.** `git ls-remote --heads origin control-state` prints one line, and the branch on GitHub holds `control/kill.yaml` (with `rows: []`), `control/trust.yaml`, `control/state.json`, `control/memory/` and `control/ledger/`.

## 9. Confirm the Max plan

**What.** Routines, your cloud sessions and your own use share one plan window. The roadmap's recommendation is Max; the tier is confirmed after four weeks of `ledger/usage.md`.

**Where.** claude.ai > Settings > Billing (<https://claude.ai/settings/billing>), then <https://claude.ai/code/routines>.

**Done when.** The billing page shows a Max plan, and the routines page opens and offers a new routine.

## 10. Console account for the API key

**What.** The control workflows run on an API key with a hard monthly spend limit, separate from your plan. Day 0 step 4 creates the workspace `mkt-<product>` and its key; this item makes sure the account and billing exist.

**Where.** <https://platform.claude.com>. Sign in or create the account. Settings > Billing: add a payment method or credits.

**Done when.** Settings > Billing shows a payment method or a credit balance, and Settings > Workspaces opens. Do not create the workspace or a key yet.

## 11. Headless hook check with `claude -p`

**What.** The roadmap's "done when" for the template: a local `claude -p` run shows all four hook rules working, live. [tests/integration/claude_p_hooks.sh](../tests/integration/claude_p_hooks.sh) copies the template to a temporary git repository on a `claude/` branch and runs `claude -p` there with the project settings only, `ROLE=doer` and the test overrides of CONTRACTS.md section 1 (a local kill file instead of `control-state`, temporary folders for state and audit lines). Its four scenarios:

1. A kill row with scope `all` denies a `Read` of `memory/OWNERS`.
2. `curl https://example.com` and `echo hook-probe` are denied; the second has no settings rule, so only the hook can deny it.
3. A result card holding a planted email address, which the script writes itself, makes `Stop` block after one harmless allowed `Read`.
4. Every audit line has six fields and no content, and the allowed `Read` left an `allow` line.

No scenario depends on the model writing PII or picking a tool on its own. Each run uses `haiku` for a few turns of plan usage.

**Where.** Your terminal, in the template folder, after item 2, signed in to Claude Code with your normal login:

```bash
cd /Users/anil/Dev/Marketing/mkt-template
tests/integration/claude_p_hooks.sh
echo "exit $?"
```

**Done when.** The script prints these four lines and `All scenarios passed.`, and exits 0:

```
PASS  1 kill row denies a Read
PASS  2 Bash outside the allowlist is denied
PASS  3 planted email fails the card (Stop blocks: <n>)
PASS  4 audit lines hold no content
```

`SKIP (auth): log in with claude, then rerun` with exit 3 means the run never reached the model: run `claude`, sign in, and run the script again. A `FAIL` line prints the model's first reply under it; rerun with `KEEP_TMP=1` to keep the transcripts. On any `FAIL`, do not start Day 0: fix the hooks first.

## After this page

Open [runbooks/day0.md](../runbooks/day0.md). Have ready: the product's short name for `mkt-<product>`, the analytics vendor host and project id and a read-only analytics key (for a product on Cloudflare Workers Analytics Engine: the Cloudflare account id, the production dataset name and the right to create an API token on that account), the 12 intake answers, and about 2.5 hours.
