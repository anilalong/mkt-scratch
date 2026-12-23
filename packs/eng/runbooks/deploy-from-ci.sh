#!/bin/bash
# scripts/deploy-from-ci.sh --run RUN_ID [--class site|api-then-site] [--sha256 HEX] [--rollback] [--dry-run]
#
# The owner's deploy (decision Y37, eng/runbooks/deploy.md). The pack installs this file as
# eng/runbooks/deploy-from-ci.sh; you copy it to scripts/ in your own pull request, with the
# deploy-build job of ci.yml (build plan step 28). It deploys the site that a CI run
# built and recorded with its sha256. It never builds on this Mac, so no agent-written page code
# runs beside your Cloudflare and GitHub tokens. Owner tool: it refuses to run inside a Claude
# Code session or an agent environment.
#
# Checks, in order (any failure stops it before a deploy, exit 1):
#   1. not in a Claude session (CLAUDECODE, ROLE, CLAUDE_CODE_REMOTE, GITHUB_ACTIONS unset);
#      CLOUDFLARE_API_TOKEN is set (the deploy-only token; not needed with --dry-run);
#   2. the working tree is clean;
#   3. the run is a CI run (.github/workflows/ci.yml) started by hand on main, completed, success;
#      every one of the five browsers ran and passed; the job deploy-build passed;
#   4. the run's commit is origin/main (with --rollback: an earlier commit of main), and this
#      checkout is at that commit (git switch --detach <commit> first);
#   5. the artifact deploy-build holds site.tar.gz; its sha256 equals site.tar.gz.sha256,
#      build.json, the job's notice "deploy-build sha256" and --sha256 when given;
#      build.json names the run's commit; the archive holds only dist/ files, no links;
#   6. scripts/check-deploy.mjs passes on the unpacked build.
# Then it deploys: site, or api-then-site (the API Worker first; with --rollback the site first).
# The API Worker is bundled from this checkout, which step 4 pinned to the run's commit.
#
# Exit codes: 0 deployed (or dry run passed), 1 a check failed or a deploy failed, 2 usage.
# It runs on the bash 3.2 of macOS.
set -euo pipefail

die() { echo "deploy-from-ci: $*" >&2; exit 1; }
usage() {
  echo "usage: scripts/deploy-from-ci.sh --run RUN_ID [--class site|api-then-site] [--sha256 HEX] [--rollback] [--dry-run]" >&2
  exit 2
}

run_id=""
class="site"
want_sha=""
rollback="no"
dry="no"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --run) [ "$#" -ge 2 ] || usage; run_id="$2"; shift 2 ;;
    --class) [ "$#" -ge 2 ] || usage; class="$2"; shift 2 ;;
    --sha256) [ "$#" -ge 2 ] || usage; want_sha="$2"; shift 2 ;;
    --rollback) rollback="yes"; shift ;;
    --dry-run) dry="yes"; shift ;;
    -h|--help) usage ;;
    *) echo "deploy-from-ci: unknown argument: $1" >&2; usage ;;
  esac
done
[[ "$run_id" =~ ^[0-9]{1,20}$ ]] || usage
case "$class" in site|api-then-site) ;; *) usage ;; esac
[ -z "$want_sha" ] || [[ "$want_sha" =~ ^[0-9a-f]{64}$ ]] || usage

# 1. Owner only.
for v in CLAUDECODE ROLE CLAUDE_CODE_REMOTE GITHUB_ACTIONS; do
  if printenv "$v" >/dev/null 2>&1; then
    echo "deploy-from-ci: owner tool: it does not run when $v is set (a Claude session or an agent environment)" >&2
    exit 2
  fi
done
if [ "$dry" = "no" ] && [ -z "${CLOUDFLARE_API_TOKEN:-}" ]; then
  die "set CLOUDFLARE_API_TOKEN to the deploy-only token first (eng/runbooks/deploy.md, step 1)"
fi
for tool in git gh pnpm node tar python3; do
  command -v "$tool" >/dev/null 2>&1 || die "$tool is not installed"
done
if command -v sha256sum >/dev/null 2>&1; then
  sha_of() { sha256sum "$1" | cut -d' ' -f1; }
elif command -v shasum >/dev/null 2>&1; then
  sha_of() { shasum -a 256 "$1" | cut -d' ' -f1; }
else
  die "neither sha256sum nor shasum is installed"
fi

root="$(git rev-parse --show-toplevel 2>/dev/null)" || die "run it inside the code repository"
cd "$root"
url="$(git remote get-url origin)"
repo="$(printf '%s\n' "$url" | sed -nE 's#^.*github\.com[:/]+([^/]+/[^/]+)$#\1#p' | sed -E 's#\.git$##')"
[[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "origin is not a GitHub repository"

# 2. A clean tree: what is deployed is exactly the run's commit and the run's build.
[ -z "$(git status --porcelain)" ] || die "the working tree has changes; commit, stash or remove them first"

# 3. The run.
git fetch --quiet origin main
facts="$(gh api "repos/$repo/actions/runs/$run_id" \
  --jq '[.path, .event, .head_branch, .head_sha, .status, .conclusion] | @tsv')" || die "cannot read run $run_id"
IFS=$'\t' read -r path event branch head_sha status conclusion <<< "$facts"
[ "$path" = ".github/workflows/ci.yml" ] || die "run $run_id is not a CI run (workflow $path)"
[ "$event" = "workflow_dispatch" ] || die "run $run_id was not started by hand (event $event)"
[ "$branch" = "main" ] || die "run $run_id did not run on main (branch $branch)"
[ "$status" = "completed" ] && [ "$conclusion" = "success" ] || die "run $run_id is $status/$conclusion, not completed/success"
[[ "$head_sha" =~ ^[0-9a-f]{40}$ ]] || die "run $run_id names no commit"

jobs="$(gh api "repos/$repo/actions/runs/$run_id/jobs?per_page=100" \
  --jq '.jobs[] | [.name, .conclusion, (.check_run_url | split("/") | last)] | @tsv')" || die "cannot read the jobs of run $run_id"
job_ok() { printf '%s\n' "$jobs" | awk -F'\t' -v n="$1" '$1 == n && $2 == "success" { found = 1 } END { exit !found }'; }
for project in chromium webkit firefox mobile-safari mobile-chrome; do
  job_ok "e2e ($project)" || die "run $run_id has no passed job e2e ($project): start CI by hand with projects all"
done
job_ok "deploy-build" || die "run $run_id has no passed job deploy-build"
build_job="$(printf '%s\n' "$jobs" | awk -F'\t' '$1 == "deploy-build" { print $3; exit }')"

# 4. The commit.
main_sha="$(git rev-parse origin/main)"
if [ "$rollback" = "yes" ]; then
  git merge-base --is-ancestor "$head_sha" "$main_sha" || die "commit $head_sha is not on main"
else
  [ "$head_sha" = "$main_sha" ] || die "run $run_id built $head_sha, but main is $main_sha (use --rollback for an earlier build)"
fi
[ "$(git rev-parse HEAD)" = "$head_sha" ] || die "this checkout is not at $head_sha: run git switch --detach $head_sha"

# 5. The artifact and its sha256.
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
gh run download "$run_id" --repo "$repo" --name deploy-build --dir "$work" >/dev/null || die "cannot download the artifact deploy-build"
for f in site.tar.gz site.tar.gz.sha256 build.json; do
  [ -f "$work/$f" ] || die "the artifact deploy-build has no $f"
done
got="$(sha_of "$work/site.tar.gz")"
listed="$(cut -d' ' -f1 < "$work/site.tar.gz.sha256")"
noted="$(gh api "repos/$repo/check-runs/$build_job/annotations" \
  --jq '.[] | select(.title == "deploy-build sha256") | .message')" || die "cannot read the notice of job deploy-build"
read -r b_commit b_run b_sha <<< "$(python3 -I -c '
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
print(str(d.get("commit", "-")), str(d.get("run_id", "-")), str(d.get("sha256", "-")))
' "$work/build.json")" || die "build.json is not valid"
[ "$listed" = "$got" ] || die "site.tar.gz does not match site.tar.gz.sha256"
[ "$b_sha" = "$got" ] || die "site.tar.gz does not match build.json"
[ "$noted" = "$got" ] || die "site.tar.gz does not match the sha256 that job deploy-build printed"
[ -z "$want_sha" ] || [ "$want_sha" = "$got" ] || die "site.tar.gz does not match --sha256"
[ "$b_commit" = "$head_sha" ] || die "build.json names commit $b_commit, not $head_sha"
[ "$b_run" = "$run_id" ] || die "build.json names run $b_run, not $run_id"
while IFS= read -r line; do
  case "$line" in
    -*|d*) ;;
    *) die "the archive holds a link or a special file" ;;
  esac
done < <(tar -tvzf "$work/site.tar.gz")
while IFS= read -r entry; do
  case "$entry" in
    dist/*) ;;
    dist) ;;
    *) die "the archive holds a path outside dist/" ;;
  esac
  case "/$entry/" in
    */../*) die "the archive holds a .. path" ;;
  esac
done < <(tar -tzf "$work/site.tar.gz")

# 6. Unpack and check, with the owner's check of this commit. The install runs no package scripts.
pnpm install --frozen-lockfile --ignore-scripts >/dev/null || die "pnpm install failed"
rm -rf apps/web/dist
tar -xzf "$work/site.tar.gz" -C apps/web
node scripts/check-deploy.mjs || die "scripts/check-deploy.mjs refused the build"

extra=()
[ "$dry" = "yes" ] && extra=(--dry-run)
deploy_api() {
  echo "deploy-from-ci: API Worker (apps/web/api) from commit $head_sha"
  pnpm --filter @unplugpdf/web exec wrangler deploy --config api/wrangler.jsonc ${extra[@]+"${extra[@]}"} || die "the API Worker deploy failed"
}
deploy_site() {
  echo "deploy-from-ci: site (apps/web/dist) from run $run_id"
  pnpm --filter @unplugpdf/web exec wrangler deploy ${extra[@]+"${extra[@]}"} || die "the site deploy failed"
}
if [ "$class" = "api-then-site" ] && [ "$rollback" = "no" ]; then
  deploy_api
  deploy_site
elif [ "$class" = "api-then-site" ]; then
  deploy_site
  deploy_api
else
  deploy_site
fi

word="deployed"
[ "$dry" = "yes" ] && word="checked (dry run, nothing deployed)"
echo "deploy-from-ci: $word: run $run_id, commit $head_sha, class $class, sha256 $got, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
[ "$dry" = "yes" ] || echo "deploy-from-ci: next: tap Deployed in Owner Desk (it starts eng-verify), or run the live check by hand."
