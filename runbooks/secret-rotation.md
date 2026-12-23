# Secret rotation

Quarterly, and at once after any suspected leak or after kill step 4 deleted a secret. Never paste a key into a session, a prompt, an issue, a PR or the repository. Each new key gets the same scope as the old one, never wider.

Target: each secret replaced, the old one revoked, and the path tested, in about 30 minutes.

## 1. Analytics key (doer environment network secret)

1. In the analytics vendor, create a new personal API key with read scope on this product's project only (PostHog: query read). Cloudflare (`ANALYTICS_VENDOR=cloudflare`): a new custom API token with the one permission Account, Account Analytics, Read on the product's account only, as in [day0.md](day0.md) step 4.
2. At claude.ai/code, open the doer environment and replace the network secret value for the analytics host (Cloudflare: the secret for `api.cloudflare.com`, `Authorization: Bearer <token>`).
3. In a test cloud session on the repository: `scripts/analytics.sh hogql 'SELECT 1'` (Cloudflare: `scripts/analytics.sh query funnel --days 1`). Pass: a JSON response and HTTP 200. On Cloudflare, `HTTP 400` with `Cloudflare error 9106` means the new token did not arrive or is not valid: check the secret's host and its header form.
4. Revoke the old key in the vendor (Cloudflare: My Profile > API Tokens > the old token > Delete).
5. Update the date in the tool access registry (section 17) with a registry PR.

## 2. Console API key (secret of the Actions environment `control`)

1. In the Console workspace `mkt-<product>`, create a new key. Confirm the workspace monthly spend limit is unchanged.
2. Settings > Environments > `control` > Environment secrets: update `ANTHROPIC_API_KEY` with the new key. Never add it as a repository secret.
3. Re-run `control-check` on an open PR. Pass: the run succeeds and posts `control/check`.
4. Revoke the old key in the Console.

## 3. mkt-control App private key (secret of the Actions environment `control`)

1. In the `mkt-control` GitHub App settings (the App named in COMPAT.md row D2, `mkt-control-anilalong`), generate a new private key. The App keeps both keys until you delete one.
2. Settings > Environments > `control` > Environment secrets: update `MKT_CONTROL_APP_PRIVATE_KEY` with the new key's content. `MKT_CONTROL_APP_CLIENT_ID` does not change.
3. Run a workflow whose job mints the App token: `control-sweep` with Run workflow. Never use `kill` for this. Pass: the token step succeeds and any commit to `control-state` lands.
4. Delete the old key in the App settings.

## A product with the payments snapshot

It has a fourth secret, `PAYMENTS_API_KEY` in the Actions environment `data-payments`. Rotate it in the same sitting: [payments.md](payments.md), "Rotate the key".

## Pass and record

- All three paths tested after the swap, all three old keys revoked.
- One line in `ledger/drills.md`: date, `secret rotation`, pass or fail, links to the two workflow runs.
