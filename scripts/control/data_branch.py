#!/usr/bin/env python3
"""The one writer of the branch `data` (docs/CONTRACTS.md sections 21 and 28). No model.

The commit jobs of the data-pull workflows share it: data_pull_google.py (Search Console, vendor
gsc) and data_pull_payments.py (payments, vendor pay). Each job checks its snapshot first; this
module only reads the artifact and writes the checked text.

    read_out(directory, name)        the text of the artifact's one file. Refused when the folder
                                     holds anything else, or the file is a link, too large or not UTF-8.
    check_date(got, date=None)       Refused when the snapshot's date is not the given one, or (with
                                     no date given) not today, yesterday or tomorrow in UTC.
    write(vendor, date, text, prefix)
        One commit `<prefix><vendor> <date>` on the branch data (created as a branch with no history
        on the first run): data/<vendor>/<date>.json, and data/<vendor>/<date>.json.flag in the .flag
        format of scripts/fetch_untrusted.sh when lib.injection finds an instruction-like pattern (an
        old flag of that date is removed when the new text has none). Git data API only: blobs, a
        tree on the old one, a commit, a fast-forward ref update; on a 409 or 422 it reads the branch
        again, up to MAX_WRITE_TRIES times. The same content again is "unchanged" and writes nothing.
        Needs the mkt-control App token in GH_TOKEN.

    data_branch.py flag-scan FILE    prints the pattern ids and line numbers lib.snapshot.scan finds
                                     in a snapshot file (what would be flagged), never the text. Exit 0.

Output names paths, counts and commit ids, never a snapshot value.
"""

import datetime
import os
import sys
import urllib.parse

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import gh  # noqa: E402
from lib import snapshot  # noqa: E402

__all__ = ["MAX_WRITE_TRIES", "Refused", "Failed", "read_out", "check_date", "write", "main"]

MAX_WRITE_TRIES = 3


class Refused(Exception):
    """A check failed; nothing is written. The callers exit 1."""


class Failed(Exception):
    """GitHub answered without what the write needs. The callers exit 2."""


def read_out(directory, name):
    path = os.path.join(directory, name)
    names = sorted(os.listdir(directory)) if os.path.isdir(directory) else []
    if names != [name]:
        raise Refused("the artifact must hold %s and nothing else" % name)
    if os.path.islink(path) or not os.path.isfile(path):
        raise Refused("%s is not a plain file" % name)
    if os.path.getsize(path) > snapshot.MAX_BYTES:
        raise Refused("%s is larger than %d bytes" % (name, snapshot.MAX_BYTES))
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("%s is not UTF-8" % name)


def check_date(got, date=None, today=None):
    if date is not None and got != date:
        raise Refused("the snapshot is not of %s" % date)
    if not (isinstance(got, str) and snapshot.DATE.match(got)):
        raise Refused("the snapshot has no date")
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    if date is None and abs((datetime.date.fromisoformat(got) - today).days) > 1:
        raise Refused("the snapshot date is not today")
    return got


def _get_or_none(path, **kw):
    try:
        return gh.get(path, **kw)
    except gh.GhError as e:
        if e.status == 404:
            return None
        raise


def _contents_sha(rel):
    got = _get_or_none(gh.repo_path("contents/%s" % urllib.parse.quote(rel)), params={"ref": snapshot.BRANCH})
    if isinstance(got, dict) and isinstance(got.get("sha"), str):
        return got["sha"]
    return None


def _blob(text):
    got = gh.post(gh.repo_path("git/blobs"), body={"content": text, "encoding": "utf-8"})
    sha = got.get("sha") if isinstance(got, dict) else None
    if not isinstance(sha, str):
        raise Failed("POST git/blobs: no sha in the answer")
    return sha


def write(vendor, date, text, prefix):
    """One commit on the branch data with the snapshot and its flag. Returns a result dict."""
    rel = snapshot.snapshot_path(vendor, date)
    flag_rel = rel + ".flag"
    hits = snapshot.scan(text)
    flag = snapshot.flag_text(rel, hits) if hits else None
    want_blob = snapshot.git_blob_sha(text.encode("utf-8"))
    want_flag = snapshot.git_blob_sha(flag.encode("utf-8")) if flag else None
    message = "%s%s %s" % (prefix, vendor, date)
    for attempt in range(1, MAX_WRITE_TRIES + 1):
        ref = _get_or_none(gh.repo_path("git/ref/heads/%s" % snapshot.BRANCH))
        base = ref.get("object", {}).get("sha") if isinstance(ref, dict) else None
        old_flag = None
        tree = None
        if base:
            c = gh.get(gh.repo_path("git/commits/%s" % base))
            tree = (c.get("tree") or {}).get("sha") if isinstance(c, dict) else None
            if not isinstance(tree, str):
                raise Failed("GET git/commits: no tree in the answer")
            old_blob = _contents_sha(rel)
            old_flag = _contents_sha(flag_rel)
            if old_blob == want_blob and old_flag == want_flag:
                result = {"path": rel, "branch": snapshot.BRANCH, "changed": False, "commit": base,
                          "flag": bool(flag), "attempts": attempt}
                print("unchanged: %s on %s (flag: %s)" % (rel, snapshot.BRANCH, "yes" if flag else "no"))
                return result
        entries = [{"path": rel, "mode": "100644", "type": "blob", "sha": _blob(text)}]
        if flag:
            entries.append({"path": flag_rel, "mode": "100644", "type": "blob", "sha": _blob(flag)})
        elif old_flag:
            entries.append({"path": flag_rel, "mode": "100644", "type": "blob", "sha": None})
        body = {"tree": entries}
        if tree:
            body["base_tree"] = tree
        new_tree = gh.post(gh.repo_path("git/trees"), body=body)
        new_tree = new_tree.get("sha") if isinstance(new_tree, dict) else None
        if not isinstance(new_tree, str):
            raise Failed("POST git/trees: no sha in the answer")
        made = gh.post(gh.repo_path("git/commits"),
                       body={"message": message, "tree": new_tree, "parents": [base] if base else []})
        sha = made.get("sha") if isinstance(made, dict) else None
        if not isinstance(sha, str):
            raise Failed("POST git/commits: no sha in the answer")
        try:
            if base:
                gh.patch(gh.repo_path("git/refs/heads/%s" % snapshot.BRANCH), body={"sha": sha, "force": False})
            else:
                gh.post(gh.repo_path("git/refs"), body={"ref": "refs/heads/%s" % snapshot.BRANCH, "sha": sha})
        except gh.GhError as e:
            if e.conflict and attempt < MAX_WRITE_TRIES:
                continue   # another writer moved or made the branch: read it again
            raise
        print("committed %s to %s at %s (flag: %s)" % (rel, snapshot.BRANCH, sha, "yes" if flag else "no"))
        return {"path": rel, "branch": snapshot.BRANCH, "changed": True, "commit": sha, "flag": bool(flag),
                "attempts": attempt}
    raise Failed("the branch %s kept moving; nothing was written" % snapshot.BRANCH)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] != "flag-scan":
        sys.stderr.write("usage: data_branch.py flag-scan FILE\n")
        return 2
    try:
        with open(argv[1], encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        sys.stderr.write("data_branch.py: the file cannot be read as UTF-8 text\n")
        return 2
    hits = snapshot.scan(text)
    for pid, line in hits:
        print("%s\t%d" % (pid, line))
    print("flag: %s (%d hit%s)" % ("yes" if hits else "no", len(hits), "" if len(hits) == 1 else "s"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
