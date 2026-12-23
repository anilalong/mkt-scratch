# Rollback

Use this when a merged change is bad (build plan section 9.3). Only you roll back. Do not stop to find the cause first.

| Case | What you do | Minutes (estimate) |
| --- | --- | --- |
| Merged, not deployed | Open a revert pull request: GitHub's Revert button on the merged pull request, or Revert in Owner Desk (from W6). Let its checks run. Merge it with the normal guard. | 15 |
| Site deployed | Deploy the last good build again (section 1). | 15 |
| `api-then-site` deployed | Roll back the site first. Then roll back the API Worker (section 2). | 25 |

After a rollback, also revert the change on `main` (the first row). Otherwise the next deploy brings it back.

## 1. The site

1. Find the last good deploy build: the CI run that you deployed before the bad one (Owner Desk's deploy record, or Actions > CI, runs started by hand on `main`). Its artifact lives 30 days.
2. In a terminal on your Mac, in your clone of `airalong/unplugpdf`:

   ```bash
   git fetch origin
   git switch --detach GOOD_COMMIT
   export CLOUDFLARE_API_TOKEN="$(security find-generic-password -s unplugpdf-deploy -w)"
   scripts/deploy-from-ci.sh --run GOOD_RUN_ID --class site --rollback
   unset CLOUDFLARE_API_TOKEN
   ```

   GOOD_COMMIT is the commit that run built (the script names it when it differs). `--rollback` accepts a commit that is on `main` but older than `origin/main`.
3. When the good build is older than 30 days, use Cloudflare's own rollback instead: `pnpm --filter @unplugpdf/web exec wrangler rollback` from your clone, outside any Claude session, with the deploy-only token. Whether `wrangler rollback` also restores the static files is not verified (question Q24); the drill below records it.

## 2. The site and the API Worker (`api-then-site`)

The site goes back first: the old site sends only the old events, which the new API still accepts. Then the API Worker goes back.

1. Do section 1 steps 1 and 2, but run `scripts/deploy-from-ci.sh --run GOOD_RUN_ID --class api-then-site --rollback`. With `--rollback`, the script deploys the site first and the API Worker second, both from GOOD_COMMIT.
2. Without a good build: `pnpm --filter @unplugpdf/web exec wrangler rollback` for the site, then `pnpm --filter @unplugpdf/web exec wrangler rollback --config api/wrangler.jsonc` for the API Worker.

A D1 migration is never rolled back by these steps. A change that needs a migration is owner work (`docs/paddle-setup.md`).

## The rollback drill (E1, build plan step 36)

Do it once, after the first agent change is live. About 10 minutes. Claude may follow along in a local session, but you run every deploy command in your own terminal: the script and your deny rule refuse a Claude session.

1. Deploy the build before the first agent change with `--rollback`, as in section 1.
2. Check the live site: the changed page shows the old version. Run `E2E_BASE_URL=https://unplugpdf.com pnpm e2e --project=chromium e2e/domain.spec.ts`.
3. Deploy the current build again without `--rollback`.
4. Optional, for question Q24: run `wrangler rollback` once, and check whether the static files went back too.
5. Record the times and the result in `eng/COMPAT.md` row ED14.

## Pass

- The live site serves the good version within 15 minutes of the start.
- `main` holds the revert, so the next deploy keeps the good version.
