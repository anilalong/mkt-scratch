"""Commits with file names that a file system cannot hold or that a shell cannot type, for the path-name tests.

commit_files() builds a commit with git plumbing (hash-object, mktree, commit-tree): no file is written, so any bytes
can be a name (a line feed, a carriage return, U+2028, a byte that is not UTF-8, a .. or . part, an empty part), the way
a crafted push could carry them. git add and git update-index would refuse some of them (.. and .); git mktree does not.

    sha = commit_files(root, env, "main", {"docs/a\\nb.md": b"x\\n", "old.txt": None}, branch="eng/make/x")

The parent's files stay; a value of None removes a path. A key is str (UTF-8 with surrogateescape, so "\\udcff" is the
byte 0xff) or bytes.
"""

import subprocess


def run(root, env, *args, **kw):
    """git -C root args, stdout as bytes; raises on a non-zero exit."""
    p = subprocess.run(["git", "-C", root] + list(args), input=kw.get("input"), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, env=env, timeout=60)
    if p.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(str(a) for a in args), p.stderr.decode("utf-8", "replace")))
    return p.stdout


def as_bytes(path):
    return path if isinstance(path, bytes) else path.encode("utf-8", "surrogateescape")


def _tree_files(root, env, ref):
    """{path bytes: (mode bytes, sha bytes)} for every blob of a commit (symlinks and submodules included)."""
    out = run(root, env, "ls-tree", "-r", "-z", "--full-tree", ref)
    files = {}
    for rec in out.split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        mode, _kind, sha = meta.split(b" ")
        files[path] = (mode, sha)
    return files


def _build(root, env, node):
    lines = []
    for name, value in node.items():
        if isinstance(value, dict):
            lines.append(b"040000 tree " + _build(root, env, value) + b"\t" + name + b"\0")
        else:
            lines.append(value[0] + b" " + (b"commit" if value[0] == b"160000" else b"blob") + b" " + value[1] + b"\t" +
                         name + b"\0")
    return run(root, env, "mktree", "-z", input=b"".join(lines)).strip()


def commit_files(root, env, parent, files, branch=None, message="odd names", modes=None):
    """A commit on top of parent (a ref or sha) that adds, changes (bytes) or removes (None) files. modes maps a path to
    a git mode other than 100644 (120000 for a symbolic link). With branch, refs/heads/<branch> points at it. Returns
    the commit sha as str."""
    modes = dict((as_bytes(k), v.encode() if isinstance(v, str) else v) for k, v in (modes or {}).items())
    tree = _tree_files(root, env, parent)
    for path, data in files.items():
        key = as_bytes(path)
        if data is None:
            tree.pop(key, None)
            continue
        if isinstance(data, str):
            data = data.encode("utf-8")
        blob = run(root, env, "hash-object", "-w", "--stdin", input=data).strip()
        tree[key] = (modes.get(key, b"100644"), blob)
    top = {}
    for path, entry in tree.items():
        node = top
        parts = path.split(b"/")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = entry
    tree_sha = _build(root, env, top).decode()
    sha = run(root, env, "commit-tree", tree_sha, "-p", parent, "-m", message).decode().strip()
    if branch:
        run(root, env, "update-ref", "refs/heads/" + branch, sha)
    return sha
