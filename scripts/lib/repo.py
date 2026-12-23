"""Repository identity: owner/repo for REST API calls. See docs/CONTRACTS.md section 13."""

import os
import re
import subprocess

__all__ = ["repo_slug"]

_SLUG = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _from_remote(root):
    try:
        url = subprocess.run(
            ["git", "-C", root, "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", url)
    if m:
        return m.group(1)
    # Cloud sessions clone through a local proxy: http://.../git/<owner>/<repo>
    m = re.search(r"/git/([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else None


def repo_slug(root=None, allow_test_override=False):
    """Return 'owner/repo' or None."""
    env = os.environ.get("GITHUB_REPOSITORY", "")
    if _SLUG.match(env):
        return env
    if allow_test_override:
        t = os.environ.get("MKT_REPO_SLUG", "")
        if _SLUG.match(t):
            return t
    slug = _from_remote(root or os.getcwd())
    return slug if slug and _SLUG.match(slug) else None
