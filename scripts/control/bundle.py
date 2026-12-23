#!/usr/bin/env python3
"""The review bundle a control model job reads (docs/CONTRACTS.md section 16.3).

From a base and a head commit in a local git repository (the pull request head is fetched,
never checked out), for each changed file:

    <out>/<n>.txt        the head version's text, for a file the pull request adds, modifies,
                         renames or copies, when it is UTF-8 text of at most 200 KB
    <out>/manifest.json  {"version": 1, "base_sha", "head_sha", "pr": {...}, "counts": {...},
                          "files": {"<n>": {"path", "status", "old_path", "size", "copied",
                                            "reason", "bundle"}}}

status is git's letter (A added, M modified, R renamed, C copied, T type change, D deleted).
A file that is not copied names the reason: deleted, binary, too-large, symlink, submodule,
file-limit or bundle-limit. Files named CLAUDE.md and anything under .claude/ are copied as
plain numbered text like everything else, so no project configuration from the pull
request is ever loaded. Nothing from the pull request is executed; the files are read with
`git cat-file` from git objects.

The changed files come from scripts/checks/common.changed_files (merge base of base and
head, pure renames as R100), the same list the required checks use.

"pr" holds metadata given by flags or environment: number (PR_NUMBER), head_ref (HEAD_REF),
base_ref (BASE_REF), labels (PR_LABELS, a JSON list of names). No title or body.

CLI:

    bundle.py --base <sha> --head <sha> [--out .mkt/control/bundle] [--repo .]
              [--pr N] [--head-ref REF] [--base-ref REF] [--labels-json '["T2"]']

It prints one summary line (counts only, never file content). Exit 0 on success, 2 when
the bundle cannot be built (bad commit, output directory holds other files).
"""

import json
import os
import shutil
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402,F401
from checks import common  # noqa: E402

__all__ = ["BundleError", "MAX_FILE_BYTES", "MAX_FILES", "MAX_TOTAL_BYTES", "build", "pr_metadata"]

MAX_FILE_BYTES = 200 * 1024
MAX_FILES = 300
MAX_TOTAL_BYTES = 8 * 1024 * 1024
_SNIFF = 8000


class BundleError(Exception):
    """The bundle cannot be built."""


class _cwd(object):
    def __init__(self, path):
        self.path = path
        self.old = None

    def __enter__(self):
        self.old = os.getcwd()
        os.chdir(self.path)
        return self

    def __exit__(self, *exc):
        os.chdir(self.old)
        return False


def _resolve(sha, name):
    if not sha or not isinstance(sha, str):
        raise BundleError("%s is not set" % name)
    p = common.git(["rev-parse", "--verify", "--quiet", sha + "^{commit}"], check=False)
    if p.returncode != 0:
        raise BundleError("%s does not name a commit in this repository" % name)
    return p.stdout.decode("utf-8").strip()


def _size(sha, path):
    p = common.git(["cat-file", "-s", "%s:%s" % (sha, path)], check=False)
    if p.returncode != 0:
        return None
    try:
        return int(p.stdout.decode("utf-8").strip())
    except ValueError:
        return None


def _is_text(data):
    if b"\x00" in data[:_SNIFF]:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _prepare(out_dir):
    """Create out_dir, or empty it when it holds only an earlier bundle."""
    if os.path.islink(out_dir):
        raise BundleError("the output directory is a symlink")
    if os.path.isdir(out_dir):
        names = os.listdir(out_dir)
        for name in names:
            full = os.path.join(out_dir, name)
            stem = name[:-4] if name.endswith(".txt") else ""
            ok = os.path.isfile(full) and not os.path.islink(full) and \
                (name == "manifest.json" or stem.isdigit())
            if not ok:
                raise BundleError("the output directory holds files that are not a bundle")
        for name in names:
            os.unlink(os.path.join(out_dir, name))
    elif os.path.exists(out_dir):
        raise BundleError("the output path is not a directory")
    else:
        os.makedirs(out_dir)


def pr_metadata(number=None, head_ref=None, base_ref=None, labels_json=None, env=None):
    """PR metadata from arguments, falling back to PR_NUMBER, HEAD_REF, BASE_REF, PR_LABELS."""
    env = os.environ if env is None else env
    raw_number = number if number is not None else env.get("PR_NUMBER", "")
    try:
        n = int(str(raw_number).strip()) if str(raw_number).strip() else None
    except ValueError:
        raise BundleError("the pull request number is not an integer")
    head = head_ref if head_ref is not None else env.get("HEAD_REF", "")
    base = base_ref if base_ref is not None else env.get("BASE_REF", "")
    raw_labels = labels_json if labels_json is not None else env.get("PR_LABELS", "")
    labels = []
    if str(raw_labels).strip():
        try:
            data = json.loads(raw_labels)
        except ValueError:
            raise BundleError("the labels are not a JSON list")
        if isinstance(data, str):
            data = [data]
        if not isinstance(data, list):
            raise BundleError("the labels are not a JSON list")
        for item in data:
            name = item.get("name") if isinstance(item, dict) else item
            if isinstance(name, str) and name.strip():
                labels.append(name.strip())
    head = head.strip()
    if head.startswith("refs/heads/"):
        head = head[len("refs/heads/"):]
    return {"number": n, "head_ref": head, "base_ref": base.strip(), "labels": labels}


def build(base, head, out_dir, repo=".", pr=None, max_file_bytes=MAX_FILE_BYTES, max_files=MAX_FILES,
          max_total_bytes=MAX_TOTAL_BYTES):
    """Write the bundle into out_dir and return the manifest. Raises BundleError."""
    out_dir = os.path.abspath(out_dir)
    try:
        with _cwd(repo):
            base_sha = _resolve(base, "the base commit")
            head_sha = _resolve(head, "the head commit")
            changes = common.changed_files(base_sha, head_sha)
            modes = common.new_modes(base_sha, head_sha)
            _prepare(out_dir)
            files = {}
            counts = {"listed": 0, "copied": 0, "skipped": 0}
            total = 0
            copied = 0
            for n, ch in enumerate(changes, 1):
                entry = {"path": ch.path, "status": ch.status, "old_path": ch.old_path,
                         "size": None, "copied": False, "reason": None, "bundle": None}
                files[str(n)] = entry
                counts["listed"] += 1
                if ch.status == "D":
                    entry["reason"] = "deleted"
                    counts["skipped"] += 1
                    continue
                mode = modes.get(ch.path, "")
                if mode == "120000":
                    entry["reason"] = "symlink"
                elif mode == "160000":
                    entry["reason"] = "submodule"
                if entry["reason"]:
                    counts["skipped"] += 1
                    continue
                size = _size(head_sha, ch.path)
                entry["size"] = size
                if size is None:
                    entry["reason"] = "unreadable"
                elif size > max_file_bytes:
                    entry["reason"] = "too-large"
                elif copied >= max_files:
                    entry["reason"] = "file-limit"
                elif total + size > max_total_bytes:
                    entry["reason"] = "bundle-limit"
                if entry["reason"]:
                    counts["skipped"] += 1
                    continue
                data = common.show_bytes(head_sha, ch.path)
                if data is None:
                    entry["reason"] = "unreadable"
                    counts["skipped"] += 1
                    continue
                if not _is_text(data):
                    entry["reason"] = "binary"
                    counts["skipped"] += 1
                    continue
                name = "%d.txt" % n
                with open(os.path.join(out_dir, name), "wb") as f:
                    f.write(data)
                entry["copied"] = True
                entry["bundle"] = name
                total += len(data)
                copied += 1
                counts["copied"] += 1
    except common.CheckError as e:
        raise BundleError(str(e))
    except OSError as e:
        raise BundleError("cannot write the bundle (%s)" % e.__class__.__name__)
    manifest = {"version": 1, "base_sha": base_sha, "head_sha": head_sha, "pr": pr or pr_metadata(env={}),
                "counts": counts, "limits": {"max_file_bytes": max_file_bytes, "max_files": max_files,
                                             "max_total_bytes": max_total_bytes},
                "files": files}
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return manifest


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="bundle.py", description="Write the control review bundle.")
    ap.add_argument("--base", default=os.environ.get("BASE_SHA", ""))
    ap.add_argument("--head", default=os.environ.get("HEAD_SHA", ""))
    ap.add_argument("--out", default=os.path.join(".mkt", "control", "bundle"))
    ap.add_argument("--repo", default=".")
    ap.add_argument("--pr", default=None)
    ap.add_argument("--head-ref", default=None)
    ap.add_argument("--base-ref", default=None)
    ap.add_argument("--labels-json", default=None)
    args = ap.parse_args(argv)
    try:
        meta = pr_metadata(args.pr, args.head_ref, args.base_ref, args.labels_json)
        m = build(args.base, args.head, args.out, args.repo, meta)
    except BundleError as e:
        sys.stderr.write("bundle.py: %s\n" % e)
        return 2
    c = m["counts"]
    print("bundle: %d files listed, %d copied, %d not copied, into %s"
          % (c["listed"], c["copied"], c["skipped"], args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
