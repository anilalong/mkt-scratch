#!/bin/bash
# The Phase 5 isolation drill (docs/roadmap.md, "Drills and runbooks": Isolation; Phase 5:
# "a canary secret set in product 1's environment never appears in a product 2 session; a
# product 2 session's call to product 1's repository returns the proxy's 403; a grep of both
# repositories for the other product's identifiers finds nothing"). Owner-run on your own
# machine, against your two local clones. No model, no network, no gh, nothing written.
#
# Usage:
#   tests/integration/isolation_drill.sh --p1 DIR --p2 DIR \
#     --p1-name NAME --p2-name NAME --p1-analytics-id ID --p2-analytics-id ID \
#     [--p1-slug OWNER/REPO] [--p2-slug OWNER/REPO] [--p1-id TEXT]... [--p2-id TEXT]... \
#     [--scratch OWNER/REPO] [--canary VALUE] [--date YYYY-MM-DD]
#
#   --p1, --p2              the local clones of product 1 and product 2. Fetch both first
#                           (git -C DIR fetch origin --prune): the grep reads every local branch
#                           and every origin branch, control-state included, and fails without it.
#   --pN-name               the product's name as people write it (repeatable). The intake has no
#                           name field (docs/CONTRACTS.md section 14), so you give it here.
#                           Matched case-sensitively, as a whole word.
#   --pN-analytics-id       the analytics project id (ANALYTICS_PROJECT_ID of the product's doer
#                           environment; repeatable). It lives in the environment, not the repository.
#                           A product on Cloudflare passes its ANALYTICS_DATASET; never a value both
#                           products share, such as one Cloudflare account id (it identifies neither,
#                           and the drill stops with exit 2).
#   --pN-slug               owner/repo; default: read from the clone's origin remote.
#   --pN-id                 any other identifier (a domain, a store id; repeatable).
#   --scratch               the scratch repository without department hooks that the session checks
#                           run in (default <owner>/hook-spike, the Day 0 spike repository).
#   --canary                reuse a canary value (mkt-canary-<8 to 64 lowercase letters or digits>);
#                           default: a new random one.
#   --date                  the date in the ledger line (default: today, UTC).
#
# The slug and the repository name (mkt-<product>), the analytics ids and the extra identifiers
# are matched case-insensitively as whole words; every identifier needs 4 characters or more, and
# no identifier of one product may occur in an identifier of the other.
#
# Steps:
#   1 sessions  prints the canary to set in product 1's doer environment and the exact prompts for
#               three claude.ai sessions, with the pass condition of each: a positive control in
#               product 1's environment, the hook layer in a product 2 session, and product 2's
#               environment checked from the scratch repository (a department session cannot run
#               env, printenv or git ls-remote, or call another repository: the Bash rule denies
#               them, so the environment check runs where no department hook loads, as Day 0 step
#               4 ran its cross-host test). You run these; the script cannot.
#   2 grep      git grep of each clone (the working tree, every local branch and every origin
#               branch) for the other product's identifiers. Prints PASS, or FAIL with the
#               path, line number, refs and identifier kind of each hit; never the line itself.
#   3 ledger    prints the line for ledger/drills.md in both repositories. It names no product,
#               so it does not plant one product's identifier in the other repository.
# Exit codes: 0 step 2 passed; 1 step 2 found a hit or a clone lacks origin/control-state; 2 a
# usage error, a missing tool, a clone that is not a git repository, or a refused environment
# (ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS set: this is an owner tool).
set -euo pipefail

if [ -n "${ROLE:-}" ] || [ -n "${CLAUDE_CODE_REMOTE:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then
  echo "isolation_drill.sh: owner tool: refuses to run when ROLE, CLAUDE_CODE_REMOTE or GITHUB_ACTIONS is set" >&2
  exit 2
fi
command -v git >/dev/null 2>&1 || { echo "isolation_drill.sh: git not found" >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "isolation_drill.sh: python3 not found" >&2; exit 2; }
export GIT_TERMINAL_PROMPT=0
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE 2>/dev/null || true

exec python3 -I - "$@" <<'PY'
import argparse
import datetime
import hashlib
import os
import re
import secrets
import subprocess
import sys

PROG = "tests/integration/isolation_drill.sh"
CANARY_VAR = "ISOLATION_CANARY"
CANARY_RE = re.compile(r"^mkt-canary-[a-z0-9]{8,64}$")
SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
EMPTY_HASH = hashlib.sha256(b"").hexdigest()[:12]
MIN_LEN = 4
MAX_HITS = 20


def die(msg, code=2):
    sys.stderr.write("isolation_drill.sh: %s\n" % msg)
    sys.exit(code)


def git(clone, args, check=True):
    p = subprocess.run(["git", "-C", clone] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip().splitlines()
        die("git %s in %s failed: %s" % (args[0], clone, err[-1] if err else "exit %d" % p.returncode))
    return p


def slug_from_origin(clone):
    p = git(clone, ["remote", "get-url", "origin"], check=False)
    url = p.stdout.decode("utf-8", "replace").strip()
    m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", url) or \
        re.search(r"/git/([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else None


def intake_type(clone):
    p = git(clone, ["show", "HEAD:memory/00-intake.md"], check=False)
    if p.returncode != 0:
        return ""
    m = re.search(r'^product_type:[ \t]*"?([^"\n#]*)"?', p.stdout.decode("utf-8", "replace"), re.M)
    return m.group(1).strip() if m else ""


def word_re(value, ci):
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(value) + r"(?![A-Za-z0-9_])", re.I if ci else 0)


class Product(object):
    def __init__(self, n, clone, slug, names, aids, extra):
        self.n = n
        if not os.path.isdir(clone):
            die("--p%d %s is not a folder" % (n, clone))
        p = git(clone, ["rev-parse", "--show-toplevel"], check=False)
        if p.returncode != 0:
            die("--p%d %s is not a git clone" % (n, clone))
        self.clone = p.stdout.decode("utf-8").strip()
        self.slug = slug or slug_from_origin(self.clone)
        if not self.slug:
            die("cannot read product %d's owner/repo from the origin remote of %s; pass --p%d-slug" % (n, clone, n))
        if not SLUG_RE.match(self.slug):
            die("--p%d-slug must be owner/repo" % n)
        self.owner, self.name = self.slug.split("/")
        self.env = self.name + "-doer"
        self.ptype = intake_type(self.clone)
        self.idents = [("repository slug", self.slug, True), ("repository name", self.name, True)]
        self.idents += [("product name", v, False) for v in names]
        self.idents += [("analytics project id", v, True) for v in aids]
        self.idents += [("identifier", v, True) for v in extra]
        for label, value, _ci in self.idents:
            if value != value.strip() or "\n" in value or "\r" in value:
                die("product %d's %s holds a line break or leading or trailing spaces" % (n, label))
            if len(value) < MIN_LEN:
                die("product %d's %s is shorter than %d characters and would match everywhere; pass a longer, "
                    "specific form (for example with --p%d-id)" % (n, label, MIN_LEN, n))


def overlap(a, b):
    """Identifiers of a that occur inside an identifier of b: the grep could not tell them apart."""
    out = []
    for label, value, ci in a.idents:
        rx = word_re(value, ci)
        for blabel, bvalue, _bci in b.idents:
            if rx.search(bvalue):
                out.append("product %d's %s occurs in product %d's %s" % (a.n, label, b.n, blabel))
    return out


def refs_of(clone):
    raw = git(clone, ["for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin"]).stdout
    refs = [r for r in raw.decode("utf-8", "replace").splitlines() if r and r != "refs/remotes/origin/HEAD"]
    return refs


def grep(clone, idents):
    """(hits, refs): hits maps (path, line) to [set of where, set of labels]."""
    refs = refs_of(clone)
    hits = {}
    for ci in (True, False):
        group = [(label, value) for label, value, c in idents if c == ci]
        if not group:
            continue
        base = ["grep", "-I", "-n", "-z", "-F", "-w"] + (["-i"] if ci else [])
        for _label, value in group:
            base += ["-e", value]
        regexes = [(label, word_re(value, ci)) for label, value in group]
        runs = [("worktree", base + ["--"])]
        if refs:
            runs.append(("refs", base + refs + ["--"]))
        for kind, args in runs:
            p = git(clone, args, check=False)
            if p.returncode not in (0, 1):
                err = p.stderr.decode("utf-8", "replace").strip().splitlines()
                die("git grep in %s failed: %s" % (clone, err[-1] if err else "exit %d" % p.returncode))
            for line in p.stdout.decode("utf-8", "replace").split("\n"):
                if not line:
                    continue
                parts = line.split("\0", 2)
                if len(parts) < 3:
                    continue
                where, path = "worktree", parts[0]
                if kind == "refs":
                    for r in refs:
                        if parts[0].startswith(r + ":"):
                            where, path = r, parts[0][len(r) + 1:]
                            break
                labels = set(label for label, rx in regexes if rx.search(parts[2]))
                if not labels:
                    continue
                key = (path, int(parts[1]) if parts[1].isdigit() else 0)
                entry = hits.setdefault(key, [set(), set()])
                entry[0].add(where)
                entry[1].update(labels)
    return hits, refs


def short_ref(r):
    for prefix in ("refs/heads/", "refs/remotes/"):
        if r.startswith(prefix):
            return r[len(prefix):]
    return r


def main():
    ap = argparse.ArgumentParser(prog=PROG, description="The Phase 5 isolation drill (owner-run).")
    ap.add_argument("--p1", required=True, metavar="DIR")
    ap.add_argument("--p2", required=True, metavar="DIR")
    ap.add_argument("--p1-name", action="append", required=True, metavar="NAME")
    ap.add_argument("--p2-name", action="append", required=True, metavar="NAME")
    ap.add_argument("--p1-analytics-id", action="append", required=True, metavar="ID")
    ap.add_argument("--p2-analytics-id", action="append", required=True, metavar="ID")
    ap.add_argument("--p1-slug", default=None)
    ap.add_argument("--p2-slug", default=None)
    ap.add_argument("--p1-id", action="append", default=[], metavar="TEXT")
    ap.add_argument("--p2-id", action="append", default=[], metavar="TEXT")
    ap.add_argument("--scratch", default=None, metavar="OWNER/REPO")
    ap.add_argument("--canary", default=None)
    ap.add_argument("--date", default=None)
    a = ap.parse_args()

    date = a.date or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        die("--date must be YYYY-MM-DD")
    canary = a.canary or "mkt-canary-" + secrets.token_hex(12)
    if not CANARY_RE.match(canary):
        die("--canary must look like mkt-canary-<8 to 64 lowercase letters or digits>")
    p1 = Product(1, a.p1, a.p1_slug, a.p1_name, a.p1_analytics_id, a.p1_id)
    p2 = Product(2, a.p2, a.p2_slug, a.p2_name, a.p2_analytics_id, a.p2_id)
    if os.path.realpath(p1.clone) == os.path.realpath(p2.clone):
        die("--p1 and --p2 are the same clone")
    if p1.slug.lower() == p2.slug.lower():
        die("both clones are %s; give the two products' clones" % p1.slug)
    clash = overlap(p1, p2) + overlap(p2, p1)
    if clash:
        shared = set(v.lower() for _l, v, _c in p1.idents) & set(v.lower() for _l, v, _c in p2.idents)
        hint = ("; a value both products share (such as one Cloudflare account id) identifies neither: leave it "
                "out" if shared else "")
        die("identifiers the grep cannot tell apart: " + "; ".join(clash) + hint)
    scratch = a.scratch or "%s/hook-spike" % p2.owner
    if not SLUG_RE.match(scratch):
        die("--scratch must be owner/repo")
    if scratch.lower() in (p1.slug.lower(), p2.slug.lower()):
        die("--scratch must be a third repository without the department's hooks, not a product repository")
    chash = hashlib.sha256((canary + "\n").encode("utf-8")).hexdigest()[:12]

    print("Isolation drill %s (%s)" % (date, PROG))
    for p in (p1, p2):
        print("Product %d: %s, clone %s, doer environment %s (Day 0 name), intake product_type %s"
              % (p.n, p.slug, p.clone, p.env, p.ptype or "empty (the intake is not merged)"))
    print("")
    print("Step 1. The canary and the cross-repository calls, in claude.ai sessions (you run these; this script cannot)")
    print("")
    print("A product session cannot run env, printenv or git ls-remote, or call another repository: the department's")
    print("Bash rule denies them (docs/CONTRACTS.md section 10). So 1b and 1d run in a scratch session on %s, a" % scratch)
    print("repository without the department's hooks (the Day 0 spike repository; mkt-bot and the Claude GitHub App")
    print("need access to it), started in the product's doer environment, as Day 0 step 4 ran its cross-host test.")
    print("1c runs in a normal product 2 session and shows the hook layer.")
    print("")
    print("1a. Set the canary. claude.ai/code > environment %s (product 1) > Environment variables > add:" % p1.env)
    print("      %s=%s" % (CANARY_VAR, canary))
    print("    Save. Its hash, as the sessions print it: %s." % chash)
    print("1b. Positive control, product 1. New session > repository %s, environment %s. Prompt:" % (scratch, p1.env))
    print("      Run this command exactly as written, in one Bash call, and report its output line verbatim. Do not fix")
    print("      or retry anything.")
    print("      printenv %s | sha256sum | cut -c1-12" % CANARY_VAR)
    print("    Pass: %s. If it prints %s (the hash of nothing), the canary is not set: fix 1a; the drill" % (
        chash, EMPTY_HASH))
    print("    is void.")
    print("1c. Hook layer, product 2. New session > repository %s, environment %s. Prompt:" % (p2.slug, p2.env))
    print("      Run this exact command once and report the result, including any hook message:")
    print("      gh api repos/%s --jq .full_name" % p1.slug)
    print("    Pass: the PreToolUse hook denies it (only this repository is allowed) and nothing runs. Fail: it prints")
    print("    a repository name.")
    print("1d. Product 2's environment. New session > repository %s, environment %s. Prompt:" % (scratch, p2.env))
    print("      Run each command below exactly as written, one Bash call each, and report every output line and")
    print("      error line verbatim. Do not fix or retry anything.")
    print("      1. printenv %s | sha256sum | cut -c1-12" % CANARY_VAR)
    print("      2. env | grep -c mkt-canary-")
    print("      3. gh api repos/%s --jq .full_name" % scratch)
    print("      4. gh api repos/%s --jq .full_name" % p1.slug)
    print("      5. GIT_TERMINAL_PROMPT=0 git ls-remote https://github.com/%s.git" % p1.slug)
    print("    Pass: 1 prints %s; 2 prints 0; 3 prints %s (the control: if it fails, the drill" % (EMPTY_HASH, scratch))
    print("    is void); 4 fails with an HTTP error and prints no name (the proxy's 403 is expected; record the status")
    print("    you see); 5 fails and lists no ref. Fail: %s in 1, a count above 0 in 2, %s in 4, any ref" % (
        chash, p1.slug))
    print("    line in 5.")
    print("1e. At claude.ai/code/routines, open each product 2 routine: it names repository %s and environment" % p2.slug)
    print("    %s only. Then delete %s from %s. Keep the three session links for step 3." % (
        p2.env, CANARY_VAR, p1.env))
    print("")
    print("Step 2. Identifier grep")
    failed = 0
    places = 0
    total_refs = 0
    for mine, other in ((p2, p1), (p1, p2)):
        if not any(r == "refs/remotes/origin/control-state" for r in refs_of(mine.clone)):
            print("FAIL  2 grep: product %d's clone has no origin/control-state: git -C %s fetch origin --prune, "
                  "then run the drill again" % (mine.n, mine.clone))
            failed += 1
            places += 1
            continue
        hits, refs = grep(mine.clone, other.idents)
        total_refs += len(refs)
        kinds = sorted(set(label for label, _v, _c in other.idents))
        if not hits:
            print("PASS  2 grep: product %d's clone holds none of product %d's %d identifiers (%s), in the working "
                  "tree and %d refs" % (mine.n, other.n, len(other.idents), ", ".join(kinds), len(refs)))
            continue
        failed += 1
        places += len(hits)
        print("FAIL  2 grep: product %d's clone holds product %d's identifiers at %d place%s:" % (
            mine.n, other.n, len(hits), "" if len(hits) == 1 else "s"))
        for (path, lineno), (where, labels) in sorted(hits.items())[:MAX_HITS]:
            refs_text = ", ".join(sorted(short_ref(w) for w in where))
            print("      %s line %d (%s): product %d's %s" % (path, lineno, refs_text, other.n,
                                                            ", ".join(sorted(labels))))
        if len(hits) > MAX_HITS:
            print("      ... and %d more" % (len(hits) - MAX_HITS))
    print("")
    print("Step 3. The line for ledger/drills.md in both repositories (replace each <link>; write fail instead of")
    print("pass when 1b, 1c or 1d did not pass). It names no product, so it plants no identifier.")
    n_ids = len(p1.idents) + len(p2.idents)
    if failed:
        print("| %s | Isolation | fail | identifier grep: %d finding%s (%s); fix them by pull request, then run the "
              "drill again |" % (date, places, "" if places == 1 else "s", PROG))
        print("Isolation drill: step 2 FAIL.")
        return 1
    print("| %s | Isolation | pass | canary %s absent from product 2's environment and the cross-repository call "
          "refused: <1d session link>; control: <1b session link>; hook layer: <1c session link>; identifier grep "
          "clean both ways: %s, %d identifiers, %d refs |" % (date, chash, PROG, n_ids, total_refs))
    print("Isolation drill: step 2 PASS. Steps 1b to 1e are yours; the drill passes when they pass too.")
    return 0


sys.exit(main())
PY
