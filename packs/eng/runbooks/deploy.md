# Deploy from a CI build

Use this for every deploy of `unplugpdf.com` (decision Y37). Only you deploy. A job with no secrets builds the merged commit and saves the built site with its sha256. You deploy that build from your Mac with `scripts/deploy-from-ci.sh` and a deploy-only Cloudflare token. Your Mac never builds agent-written page code beside your `wrangler login` and `gh` tokens.

The build is part of the CI run that you start by hand on `main` (build plan 6.5 steps 7 and 8): one run tests all five browsers and saves the build. The pack installs no separate deploy workflow.

Target: about 20 to 30 minutes a week, one deploy a week (decision Y2).

> **CAUTION:** For a change with the deploy class `api-then-site`, the API Worker goes first. If the site goes first, the API refuses the new events with HTTP 400. The script keeps this order when you give `--class api-then-site`.

## 1. One-time setup

Do these once, in E1 (build plan section 8.3, step 28).

1. **The deploy build in CI, and the deploy script.** Make one pull request of your own (build plan step 28; the pack never writes `ci.yml` or `scripts/`):
   - Add the job below to `.github/workflows/ci.yml`. It runs only in a run that you start by hand on `main` with all five browsers. It has no secrets and only `contents: read`. It runs `privacy-guard` again on the source and on the built site (build plan 6.6). The action pins are the ones in `eng/WORKFLOWS.md`.
   - Copy `eng/runbooks/deploy-from-ci.sh` to `scripts/deploy-from-ci.sh` (keep it executable: `chmod +x`). When a template sync changes `eng/runbooks/deploy-from-ci.sh`, copy it again by your own pull request.

   ```yaml
     # The deploy build (decision Y37): a run started by hand on main, all five browsers. No secrets.
     # scripts/deploy-from-ci.sh deploys its artifact and checks the sha256 that the notice prints.
     deploy-build:
       name: deploy-build
       needs: [changes, checks, budgets, e2e]
       if: github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' && github.event.inputs.projects == 'all' && github.event.inputs.grep == ''
       runs-on: ubuntu-latest
       permissions:
         contents: read
       steps:
         - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
           with: { persist-credentials: false }
         - uses: pnpm/action-setup@ea17c68df8912ef543352723c149a84f56e3d413 # v6.1.0
         - uses: actions/setup-node@820762786026740c76f36085b0efc47a31fe5020 # v7.0.0
           with: { node-version-file: .nvmrc }
         - run: pnpm install --frozen-lockfile
         - name: Run privacy-guard on the source
           env: { HEAD_SHA: "${{ github.sha }}" }
           run: node scripts/privacy-guard.mjs source
         - run: pnpm build
         - name: Run privacy-guard on the built site
           run: node scripts/privacy-guard.mjs dist
         - run: node scripts/check-deploy.mjs
         - name: Pack the build and record its sha256
           run: |
             tar -czf site.tar.gz -C apps/web dist
             sha="$(sha256sum site.tar.gz | cut -d' ' -f1)"
             printf '%s  site.tar.gz\n' "$sha" > site.tar.gz.sha256
             printf '{"commit": "%s", "run_id": "%s", "sha256": "%s"}\n' "$GITHUB_SHA" "$GITHUB_RUN_ID" "$sha" > build.json
             echo "::notice title=deploy-build sha256::$sha"
         - uses: actions/upload-artifact@043fb46d1a93c77aae656e7c1c64a875d1fc6a0a # v7.0.1
           with:
             name: deploy-build
             path: |
               site.tar.gz
               site.tar.gz.sha256
               build.json
             retention-days: 30
   ```

   The deploy build has no cache: a cache could carry files from another branch.
2. **The deploy-only token.** In the Cloudflare dashboard, make an API token with only the permissions that `wrangler deploy` needs for the site and the API Worker on your account (Workers Scripts edit, and Workers Routes edit on the `unplugpdf.com` zone). Whether a token can be limited to named Worker scripts is not verified (question Q23). Keep it in your Mac's keychain, never in a file, a session, an issue or the repository:

   ```bash
   security add-generic-password -a "$USER" -s unplugpdf-deploy -w
   ```

   D1 migrations, Worker secrets and model uploads keep their own steps and your own login.
3. **The deny rule.** Local Claude sessions must never deploy. Add these rules to the `permissions.deny` list of your user settings (`~/.claude/settings.json`), by hand:

   ```json
   "Bash(pnpm cf:*)",
   "Bash(pnpm --filter * exec wrangler *)",
   "Bash(pnpm exec wrangler *)",
   "Bash(wrangler *)",
   "Bash(npx wrangler *)",
   "Bash(scripts/deploy-from-ci.sh *)",
   "Bash(bash scripts/deploy-from-ci.sh *)",
   "Bash(./scripts/deploy-from-ci.sh *)"
   ```

   The script also refuses to run when `CLAUDECODE` is set, as it is inside a Claude Code session.

## 2. Each deploy

1. **Start the deploy build.** On github.com: `airalong/unplugpdf` > Actions > CI > Run workflow, branch `main`, projects `all`, grep empty. From W6, Owner Desk does this ("Prepare deploy"). Wait until the run is green (about 107 to 320 job-minutes). Note its run number (the number in the run's address).
2. **Pick the deploy class.** Read the cards of the pull requests merged since the last deploy. If any says `deploy: api-then-site` or carries the label `api-deploy-first`, the class is `api-then-site`. Else it is `site`.
3. **Deploy.** In a terminal on your Mac (not in a Claude session), in your clone of `airalong/unplugpdf`:

   ```bash
   git fetch origin
   git switch --detach origin/main
   export CLOUDFLARE_API_TOKEN="$(security find-generic-password -s unplugpdf-deploy -w)"
   scripts/deploy-from-ci.sh --run RUN_ID --class site
   unset CLOUDFLARE_API_TOKEN
   ```

   Use `--class api-then-site` when step 2 says so. Add `--sha256 HEX` when Owner Desk shows the build's sha256. Run once with `--dry-run` first when you are unsure; it checks everything and deploys nothing.
4. **Record.** Tap "Deployed" in Owner Desk. It records the time and starts `eng-verify` for the merged pull requests. Before the app has this button (W6), start `eng-verify` with its Run now button, or run the live check by hand: `E2E_BASE_URL=https://unplugpdf.com pnpm e2e --project=chromium e2e/domain.spec.ts`.

## What the script checks

It stops before any deploy (exit 1) when:

- it runs inside a Claude session or an agent environment, or `CLOUDFLARE_API_TOKEN` is not set;
- the working tree has changes;
- the run is not a CI run started by hand on `main`, or it is not completed with success, or one of the five browsers or the job `deploy-build` did not pass;
- the run's commit is not `origin/main` (with `--rollback`: not on `main`), or your checkout is not at that commit;
- the artifact's `site.tar.gz` does not match its `site.tar.gz.sha256`, `build.json`, the sha256 that the job printed, or your `--sha256`;
- the archive holds a link, a special file, or a path outside `dist/`;
- `scripts/check-deploy.mjs` refuses the build (a test build, a test licence key, a wrong search setting or stale dates).

It runs `pnpm install --frozen-lockfile --ignore-scripts` (no package scripts run) before `check-deploy.mjs`, then `wrangler deploy` from your checkout's `node_modules`, the API Worker first for `api-then-site`. It never runs `pnpm build`.

## Pass

- The script prints `deploy-from-ci: deployed: run ..., commit ..., class ..., sha256 ...`.
- `eng-verify` reports green, or your hand check is green.
- Keep the printed line in the deploy record in Owner Desk.

If something is wrong after the deploy: `eng/runbooks/rollback.md`.
