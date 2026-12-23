"""Shared helpers for the no-model required checks (docs/CONTRACTS.md section 11).

The checks read the pull request from git objects, never from the working tree:

- BASE_SHA, HEAD_SHA: the pull request's base and head commits.
- HEAD_REF: the head branch name.
- PR_LABELS: a JSON list of label names (toJSON of the labels' names).
- NOW_DATE: YYYY-MM-DD, honoured only outside GitHub Actions (unit tests).

The repository under test is the current working directory. The design spec
comes from the repository that holds this script (in CI, the base commit), so
a pull request cannot change the rules it is checked against.

The pack (lib.pack) gives the agent branch prefix (claude/ or eng/) and the folder of the
design spec; CODE_ROOT is the repository root of this core (scripts/ or eng/core/).

Exit codes: 0 pass or not applicable, 1 a rule failed, 2 the check could not run.
Output names paths, field names and rule ids, never file content.
"""

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile

CHECKS_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_DIR = os.path.dirname(CHECKS_DIR)
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from lib import pack as _pack  # noqa: E402

PACK = _pack.active()
CODE_ROOT = _pack.repo_root()

__all__ = [
    "CODE_ROOT", "PACK", "CheckError", "Change", "Report", "git", "pr_context", "changed_files",
    "show", "exists", "list_dir", "new_modes", "numstat", "commit_date", "today_utc", "now_date",
    "labels", "head_ref", "branch_kind", "write_summary", "not_applicable", "main",
    "data_root", "safe_text", "fail_bad_names",
]


class CheckError(Exception):
    """The check could not run (bad environment, missing commit). Exit 2."""


class Change(object):
    """One line of `git diff --name-status -M100%`."""

    def __init__(self, status, path, old_path=None):
        self.raw_status = status
        self.status = status[:1]
        self.score = int(status[1:]) if status[1:].isdigit() else None
        self.path = path
        self.old_path = old_path

    @property
    def is_pure_rename(self):
        return self.status == "R" and self.score == 100

    def paths(self):
        return [p for p in (self.old_path, self.path) if p]

    def __repr__(self):
        if self.old_path:
            return "%s %s -> %s" % (self.raw_status, self.old_path, self.path)
        return "%s %s" % (self.raw_status, self.path)


safe_text = _pack.safe_text


def fail_bad_names(changes, report):
    """Fail the rule bad-path-name for every changed path (the old path of a rename too) whose name
    lib.pack.bad_path_name refuses: a line break, a control, invisible or blank character, a private-use character, a
    backslash, a look-alike of a slash, an invalid byte, a very long name, or a part that is empty, ., .., .git or
    git~1 or ends in a dot or a space. Returns the set of those
    paths, so the caller can leave them out of its other rules. The caller never runs this for an owner pull
    request (those are not applicable)."""
    bad = set()
    for c in changes:
        for p in c.paths():
            reason = _pack.bad_path_name(p)
            if reason:
                bad.add(p)
                report.fail(_pack.BAD_PATH_RULE, p, "the name %s; %s" % (reason, _pack.BAD_PATH_TEXT))
    return bad


def git(args, check=True):
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    # A path of the pull request is a name, never a pattern: [a-z].md or *.md must not pick other files.
    env["GIT_LITERAL_PATHSPECS"] = "1"
    env.pop("GIT_EXTERNAL_DIFF", None)
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=off", "-c", "diff.noprefix=false"] + list(args),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
    )
    if check and proc.returncode != 0:
        raise CheckError("git %s failed with exit code %d" % (args[0], proc.returncode))
    return proc


def _resolve(name, sha):
    if not sha:
        raise CheckError("%s is not set" % name)
    proc = git(["rev-parse", "--verify", "--quiet", sha + "^{commit}"], check=False)
    if proc.returncode != 0:
        raise CheckError("%s does not name a commit in this repository" % name)
    return proc.stdout.decode("utf-8").strip()


def pr_context():
    """Return (base_sha, head_sha) as full commit ids, or raise CheckError."""
    base = _resolve("BASE_SHA", os.environ.get("BASE_SHA", "").strip())
    head = _resolve("HEAD_SHA", os.environ.get("HEAD_SHA", "").strip())
    return base, head


def changed_files(base, head):
    """Changed files between the merge base of base and head, and head.

    Pure renames (content unchanged) show as R100; a rename with any edit
    shows as a delete plus an add.
    """
    out = git(["diff", "--no-ext-diff", "--no-textconv", "--name-status", "-z", "-M100%",
               "%s...%s" % (base, head)]).stdout.decode("utf-8", "surrogateescape")
    parts = out.split("\0")
    if parts and parts[-1] == "":
        parts.pop()
    changes = []
    i = 0
    while i < len(parts):
        status = parts[i]
        if status[:1] in ("R", "C"):
            if i + 2 >= len(parts):
                raise CheckError("unexpected git diff output")
            changes.append(Change(status, parts[i + 2], parts[i + 1]))
            i += 3
        else:
            if i + 1 >= len(parts):
                raise CheckError("unexpected git diff output")
            changes.append(Change(status, parts[i + 1]))
            i += 2
    return changes


def new_modes(base, head):
    """Map each added or changed path to its git file mode at head (e.g. 100644, 120000)."""
    out = git(["diff", "--no-ext-diff", "--raw", "-z", "-M100%",
               "%s...%s" % (base, head)]).stdout.decode("utf-8", "surrogateescape")
    parts = out.split("\0")
    modes = {}
    i = 0
    while i < len(parts):
        meta = parts[i]
        if not meta.startswith(":"):
            i += 1
            continue
        fields = meta[1:].split(" ")
        dst_mode, status = fields[1], fields[4]
        if status[:1] in ("R", "C"):
            path = parts[i + 2] if i + 2 < len(parts) else ""
            i += 3
        else:
            path = parts[i + 1] if i + 1 < len(parts) else ""
            i += 2
        if path and status[:1] != "D":
            modes[path] = dst_mode
    return modes


def exists(sha, path):
    return git(["cat-file", "-e", "%s:%s" % (sha, path)], check=False).returncode == 0


def show(sha, path):
    """File content at a commit as text, or None when the file does not exist there."""
    if not exists(sha, path):
        return None
    data = git(["cat-file", "blob", "%s:%s" % (sha, path)]).stdout
    return data.decode("utf-8", "replace")


def show_bytes(sha, path):
    if not exists(sha, path):
        return None
    return git(["cat-file", "blob", "%s:%s" % (sha, path)]).stdout


def list_dir(sha, dirpath):
    """Names of the files directly inside dirpath at a commit (no subdirectories)."""
    proc = git(["ls-tree", "-z", sha, "--", dirpath.rstrip("/") + "/"], check=False)
    if proc.returncode != 0:
        return []
    names = []
    for entry in proc.stdout.decode("utf-8", "surrogateescape").split("\0"):
        if not entry or "\t" not in entry:
            continue
        meta, path = entry.split("\t", 1)
        if meta.split(" ")[1] != "blob":
            continue
        names.append(path.rsplit("/", 1)[-1])
    return sorted(names)


def numstat(base, head, path):
    """(added, deleted) lines for one path, or None for a binary file."""
    out = git(["diff", "--no-ext-diff", "--no-textconv", "--numstat", "-M100%",
               "%s...%s" % (base, head), "--", path]).stdout.decode("utf-8", "replace")
    added = deleted = 0
    for line in out.splitlines():
        cols = line.split("\t")
        if len(cols) < 3:
            continue
        if cols[0] == "-" or cols[1] == "-":
            return None
        added += int(cols[0])
        deleted += int(cols[1])
    return added, deleted


def commit_date(sha):
    """Committer date of a commit as a UTC date."""
    out = git(["show", "-s", "--format=%ct", sha]).stdout.decode("utf-8").strip()
    try:
        ts = int(out)
    except ValueError:
        raise CheckError("cannot read the commit date of HEAD_SHA")
    return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).date()


def today_utc():
    return datetime.datetime.now(tz=datetime.timezone.utc).date()


def parse_date(value):
    try:
        return datetime.datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def now_date(head_sha=None):
    """The date the checks count weeks to.

    NOW_DATE (YYYY-MM-DD) wins outside GitHub Actions, for tests. Otherwise the
    head commit's date, capped at today UTC, because a commit date is written
    by the committer and a future date must not raise a cap.
    """
    override = os.environ.get("NOW_DATE", "").strip()
    if override and not os.environ.get("GITHUB_ACTIONS"):
        d = parse_date(override)
        if d is None:
            raise CheckError("NOW_DATE must be YYYY-MM-DD")
        return d
    today = today_utc()
    if head_sha:
        try:
            return min(commit_date(head_sha), today)
        except CheckError:
            return today
    return today


def labels():
    """Label names from PR_LABELS (a JSON list). Anything unreadable counts as no labels."""
    raw = os.environ.get("PR_LABELS", "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    if isinstance(data, str):
        data = [data]
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        if isinstance(item, str):
            out.append(item.strip())
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            out.append(item["name"].strip())
    return out


def head_ref():
    ref = os.environ.get("HEAD_REF", "").strip()
    if ref.startswith("refs/heads/"):
        ref = ref[len("refs/heads/"):]
    return ref


def branch_kind(ref, pack=None):
    """'intake', 'plan', 'claude' (an agent branch) or 'owner' (a branch outside the pack's
    agent prefix: claude/ for marketing, eng/ for eng)."""
    prefix = (pack or PACK).branch_prefix
    if ref.startswith(prefix + "intake/"):
        return "intake"
    if ref.startswith(prefix + "plan/"):
        return "plan"
    if ref.startswith(prefix):
        return "claude"
    return "owner"


def write_summary(lines):
    path = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass


def not_applicable(check, reason):
    line = "%s: not applicable (%s)" % (check, reason)
    print(line)
    write_summary(["### %s" % check, "", "Not applicable: %s." % reason])
    return 0


class Report(object):
    """Collects rule failures and prints them as `<rule> <subject>: <detail>`."""

    def __init__(self, check):
        self.check = check
        self.failures = []
        self.notes = []

    def fail(self, rule, subject, detail=""):
        item = (rule, subject, detail)
        if item not in self.failures:
            self.failures.append(item)

    def note(self, text):
        self.notes.append(text)

    @property
    def ok(self):
        return not self.failures

    def finish(self, ok_message):
        # Every subject, detail and note is printed through safe_text: it may hold a file name.
        notes = [safe_text(n) for n in self.notes]
        if self.ok:
            print("%s: pass (%s)" % (self.check, safe_text(ok_message)))
            for n in notes:
                print("  " + n)
            write_summary(["### %s" % self.check, "", "Pass: %s." % safe_text(ok_message)]
                          + ["- " + n for n in notes])
            return 0
        print("%s: fail (%d)" % (self.check, len(self.failures)))
        lines = ["### %s" % self.check, "", "Fail: %d rule(s)." % len(self.failures), "",
                 "| Rule | Path or field | Detail |", "| --- | --- | --- |"]
        for rule, subject, detail in self.failures:
            subject, detail = safe_text(subject), safe_text(detail)
            print("FAIL %s %s%s" % (rule, subject, (": " + detail) if detail else ""))
            lines.append("| `%s` | `%s` | %s |" % (rule, subject.replace("`", "\\x60").replace("|", "\\x7c"),
                                                   detail.replace("|", "/")))
        write_summary(lines)
        return 1


class data_root(object):
    """A temporary directory laid out like the repository, for lib functions that read files.

    design/spec.json comes from CODE_ROOT (trusted); other files come from a commit.
    """

    def __init__(self, sha):
        self.sha = sha
        self.path = None

    def __enter__(self):
        self.path = tempfile.mkdtemp(prefix="mkt-check-")
        spec_copy = PACK.local(self.path, "design/spec.json")
        os.makedirs(os.path.dirname(spec_copy))
        shutil.copyfile(PACK.local(CODE_ROOT, "design/spec.json"), spec_copy)
        return self

    def put(self, path):
        """Copy one file from the commit into the temporary tree. Returns its local path or None."""
        if _pack.bad_path_name(path):
            return None         # a name like this never becomes a file name here (.. would leave the folder)
        data = show_bytes(self.sha, path)
        if data is None:
            return None
        local = os.path.join(self.path, *path.split("/"))
        d = os.path.dirname(local)
        if not os.path.isdir(d):
            os.makedirs(d)
        with open(local, "wb") as f:
            f.write(data)
        return local

    def __exit__(self, *exc):
        shutil.rmtree(self.path, ignore_errors=True)
        return False


def main(check, fn):
    """Run fn() and exit with its code. Errors exit 2 without printing file content."""
    try:
        code = fn()
    except CheckError as e:
        print("%s: error: %s" % (check, e))
        write_summary(["### %s" % check, "", "Error: %s." % e])
        code = 2
    except Exception as e:  # noqa: BLE001 - report the type only, never content
        tb = sys.exc_info()[2]
        while tb is not None and tb.tb_next is not None:
            tb = tb.tb_next
        where = ""
        if tb is not None:
            where = " at %s:%d" % (os.path.basename(tb.tb_frame.f_code.co_filename), tb.tb_lineno)
        print("%s: error: %s%s" % (check, type(e).__name__, where))
        write_summary(["### %s" % check, "", "Error: %s%s." % (type(e).__name__, where)])
        code = 2
    sys.exit(code)
