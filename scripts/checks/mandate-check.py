#!/usr/bin/env python3
"""mandate-check: the mandate holds its form and its limits, and only the owner changes it
(docs/CONTRACTS.md section 29).

Applies when the pull request changes policy/mandate.yaml or one of the files its limits are read
from: memory/00-intake.md (the two caps and the product type), policy/lanes.yaml (the lanes) and
design/spec.json (the departments and their caps). Any other pull request: not applicable. All four
files are read from git objects at HEAD_SHA; the code is the base commit's.

Rules on the mandate at the head (lib/mandate.py):

- missing-file    the pull request deletes or moves policy/mandate.yaml.
- parse           the file is not in the subset of lib/miniyaml.py.
- schema          a key is missing or unknown, or a value does not have its form.
- mode            a mode is not one of A, B, C, D, or is above the highest mode of this release.
- ceiling         a ceiling is not on the ladder L0, L1, L2, or is above the highest ceiling of
                  this release.
- delegation      a row names an unknown class of work, or a level that is not on the ladder.
- department      the rows are not exactly the departments of design/spec.json, each one once.
- envelope-cap    the paid envelopes together, a lane's paid envelope or the agent envelopes together
                  are above the cap of memory/00-intake.md, or an envelope is set while the intake
                  holds no valid cap.
- headcount-cap   a headcount is above the cap of the spec for the department, or is set while the
                  intake holds no valid product type.
- lane            a lane row names no lane of policy/lanes.yaml.
- input           design/spec.json at the head cannot be read.

Two more rules apply only when the pull request changes the mandate itself:

- owner-branch    the head branch is an agent branch (claude/), or the head is in another repository.
- owner-commits   the pull request is not the owner's, or one of its commits is not: each commit's
                  author login and committer login is the owner (GitHub's web-flow passes as
                  committer). Read through the REST API with GH_TOKEN (pull-requests: read). The
                  rule fails closed: no pull request number, no answer, a list shorter than the
                  pull request's commit count or a head that moved all fail.

The owner is MKT_OWNER_LOGIN, else the owner of the repository (GITHUB_REPOSITORY).

Exit codes: 0 pass or not applicable, 1 a rule failed, 2 the check could not run.
Output names keys, ids, paths and rule ids, never a value of a file.
"""

import json
import os
import re
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from checks import common  # noqa: E402
from control import gh, switch  # noqa: E402
from lib import intake, mandate, spec  # noqa: E402

CHECK = "mandate-check"
MANDATE = mandate.PATH
INTAKE = intake.PATH
LANES = "policy/lanes.yaml"
SPEC = "design/spec.json"
INPUTS = (MANDATE, INTAKE, LANES, SPEC)
OWNER_VARIABLE = "MKT_OWNER_LOGIN"
WEB_FLOW = "web-flow"
_SHA = re.compile(r"^[0-9a-f]{40}\Z")


def _short(text, n=160):
    s = " ".join(str(text).split())
    return s if len(s) <= n else s[: n - 3] + "..."


def _head_tree(head):
    """A temporary folder with design/spec.json of the head, or None when it is missing or is not
    JSON. The caller removes it."""
    data = common.show_bytes(head, SPEC)
    if data is None:
        return None
    try:
        json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    tmp = tempfile.mkdtemp(prefix="mkt-mandate-check-")
    os.makedirs(os.path.join(tmp, "design"))
    with open(os.path.join(tmp, "design", "spec.json"), "wb") as f:
        f.write(data)
    return tmp


def check_mandate(head, report):
    """The rules on the mandate at the head. Returns True when the file was read and its form holds."""
    text = common.show(head, MANDATE)
    if text is None:
        report.fail("missing-file", MANDATE, "the pull request deletes or moves the mandate; without it every "
                                             "department is at mode A")
        return False
    tmp = _head_tree(head)
    if tmp is None:
        report.fail("input", SPEC, "cannot be read at the head, so the departments are unknown")
        return False
    try:
        departments = mandate.department_ids(tmp)
        if not departments:
            report.fail("input", SPEC, "names no department at the head")
            return False
        try:
            data = mandate.parse(text)
        except mandate.MandateError as e:
            for rule, where, detail in e.errors:
                report.fail(rule, where, detail)
            return False
        errors = mandate.validate(data, departments)
        for rule, where, detail in errors:
            report.fail(rule, where, detail)
        if errors:
            return False

        intake_text = common.show(head, INTAKE)
        fm = None
        if intake_text is not None:
            try:
                fm = intake.parse(intake_text)
            except intake.IntakeError:
                fm = None
        paid_cap, agent_cap = mandate.caps_of(fm)
        product_type = (fm or {}).get("product_type")
        product_type = product_type.strip() if isinstance(product_type, str) else ""
        if product_type not in spec.product_types(tmp):
            product_type = None
        registry = mandate.lane_ids(common.show(head, LANES))
        cross = mandate.cross_errors(data, paid_cap, agent_cap, product_type, registry, root=tmp)
        for rule, where, detail in cross:
            report.fail(rule, where, detail)
        modes = sorted(set(r["mode"] for r in data["departments"]))
        report.note("%d department(s), mode%s %s; %d delegated class(es); ceiling %s; %d lane row(s)"
                    % (len(data["departments"]), "" if len(modes) == 1 else "s", ", ".join(modes),
                       len(data["delegation"]), data["ceiling"], len(data["lanes"])))
        return not cross
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def owner_login():
    """(login, problem). MKT_OWNER_LOGIN, else the owner of the repository. problem is a sentence
    when no login can be told; it names the variable, never its value."""
    raw = (os.environ.get(OWNER_VARIABLE) or "").strip()
    if raw:
        if not switch.valid_login(raw):
            return None, "%s is set but is not a GitHub login" % OWNER_VARIABLE
        return raw, None
    try:
        owner = gh.repo().split("/")[0]
    except gh.GhError:
        return None, "the repository is not known (GITHUB_REPOSITORY), so its owner is not either"
    if not switch.valid_login(owner):
        return None, "the repository owner is not a GitHub user login; set %s" % OWNER_VARIABLE
    return owner, None


def _login(person):
    login = person.get("login") if isinstance(person, dict) else None
    return login if isinstance(login, str) else ""


def commit_problems(commits, owner, total):
    """The problems with the commits of a pull request (as GET pulls/<n>/commits lists them) for the
    owner login: a shorter list than the pull request's count, no commit, or a commit whose author
    login or committer login is not the owner (the committer web-flow passes)."""
    rows = [c for c in commits if isinstance(c, dict)]
    problems = []
    if not isinstance(total, int) or isinstance(total, bool) or len(rows) != total:
        problems.append("GitHub listed %d commit(s), not the pull request's count, so not every commit could be "
                        "checked" % len(rows))
    if not rows:
        problems.append("the pull request holds no commit that GitHub listed")
    for c in rows:
        sha = str(c.get("sha") or "")
        short = sha[:7] if _SHA.match(sha) else "unknown"
        author, committer = _login(c.get("author")), _login(c.get("committer"))
        if author.lower() != owner.lower():
            problems.append("commit %s is not authored by the owner%s"
                            % (short, "" if author else " (GitHub matched its author to no login)"))
        if committer.lower() not in (owner.lower(), WEB_FLOW):
            problems.append("commit %s is not committed by the owner or GitHub's web-flow%s"
                            % (short, "" if committer else " (GitHub matched its committer to no login)"))
    return problems


def check_owner(ref, head, report):
    """owner-branch and owner-commits, for a pull request that changes the mandate."""
    if not ref:
        report.fail("owner-branch", MANDATE, "HEAD_REF is not set, so the head branch is unknown; the rule fails "
                                             "closed")
    elif common.branch_kind(ref) != "owner":
        report.fail("owner-branch", MANDATE, "an agent branch (%s) never changes the mandate; it changes only by "
                                             "the owner's own pull request" % common.PACK.branch_prefix)
    owner, problem = owner_login()
    if problem:
        report.fail("owner-commits", MANDATE, problem)
        return
    number = (os.environ.get("PR_NUMBER") or "").strip()
    if not re.match(r"^[1-9]\d{0,9}\Z", number):
        report.fail("owner-commits", MANDATE, "PR_NUMBER is not set, so the commits cannot be read; the rule "
                                              "fails closed")
        return
    try:
        slug = gh.repo()
        pr = gh.get(gh.repo_path("pulls/%s" % number))
        commits = gh.get(gh.repo_path("pulls/%s/commits" % number), params={"per_page": 100}, paginate=True)
    except gh.GhError as e:
        report.fail("owner-commits", MANDATE, "cannot read the pull request through the API (%s); the rule fails "
                                              "closed" % _short(e))
        return
    if not isinstance(pr, dict) or not isinstance(commits, list):
        report.fail("owner-commits", MANDATE, "the API answer is not a pull request and its commits; the rule "
                                              "fails closed")
        return
    pr_head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
    if pr_head.get("sha") != head:
        report.fail("owner-commits", MANDATE, "the pull request's head is no longer HEAD_SHA; the run for the "
                                              "new head decides")
        return
    head_repo = pr_head.get("repo") if isinstance(pr_head.get("repo"), dict) else {}
    if str(head_repo.get("full_name") or "").lower() != slug.lower():
        report.fail("owner-branch", MANDATE, "the head is in another repository; the mandate changes only from a "
                                             "branch of this one")
    if _login(pr.get("user")).lower() != owner.lower():
        report.fail("owner-commits", MANDATE, "the pull request is not the owner's")
    for p in commit_problems(commits, owner, pr.get("commits")):
        report.fail("owner-commits", MANDATE, p)
    report.note("%d commit(s) read through the API for the owner rule" % len(commits))


def run():
    base, head = common.pr_context()
    changes = common.changed_files(base, head)
    touched = set()
    for c in changes:
        touched.update(c.paths())
    hit = [p for p in INPUTS if p in touched]
    if not hit:
        return common.not_applicable(CHECK, "the mandate and the files its limits are read from are not changed")

    report = common.Report(CHECK)
    check_mandate(head, report)
    if MANDATE in touched:
        check_owner(common.head_ref(), head, report)
    else:
        report.note("the mandate itself is not changed (%s is); the owner rules do not apply" % ", ".join(hit))
    return report.finish("the mandate holds its form and its limits")


if __name__ == "__main__":
    common.main(CHECK, run)
