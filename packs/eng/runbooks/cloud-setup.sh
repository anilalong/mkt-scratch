#!/bin/bash
# Setup script for the cloud environments eng-unplugpdf-doer and eng-unplugpdf-verify
# (eng/runbooks/environments.md). Paste this whole file into the environment's setup script
# field at claude.ai/code. The cloud computer runs it as root before Claude starts.
#
# It installs:
#   0. bubblewrap and socat, the tools of the Claude Code Bash sandbox. The repository's
#      .claude/settings.json turns the sandbox on with failIfUnavailable, so without them no
#      session starts ("Sandbox required but unavailable", seen on 2026-11-06);
#      it also makes the two folders that the sandbox lets a session write;
#   1. Node 24 (package.json needs Node 24 or newer; the cloud image has Node 20 to 22),
#      checked against a pinned sha256;
#   2. pnpm 12.9.1, the version that package.json "packageManager" names;
#   3. Chromium for Playwright 1.63.0 (package.json devDependencies), with its system libraries.
# It writes the versions to /opt/eng-setup/versions.txt for the probe session (step C8).
# It holds no secret and reads nothing from the repository.
#
# The Node sha256 values come from https://nodejs.org/dist/v24.21.0/SHASUMS256.txt, whose
# signature by a Node release key was checked on 2026-10-21. When package.json changes the
# pnpm or Playwright version, change the pins here in the same template pull request.
set -euo pipefail

NODE_VERSION="v24.21.0"
NODE_SHA256_X64="fd8e59d5a511510f6a298afb548f18c7d2b1be404d8b4a27d94fbe49f56cb2d6"
NODE_SHA256_ARM64="6ad1325edbdb5649c379b75a237147a666c95d4f9ae8d340fef2d1575d289ad2"
PNPM_VERSION="12.9.1"
PLAYWRIGHT_VERSION="1.63.0"
BROWSERS="/opt/ms-playwright"
NODE_HOME="/opt/node24"

die() { echo "cloud-setup: $*" >&2; exit 1; }

case "$(uname -m)" in
  x86_64) arch="x64"; want="$NODE_SHA256_X64" ;;
  aarch64|arm64) arch="arm64"; want="$NODE_SHA256_ARM64" ;;
  *) die "unknown machine type $(uname -m)" ;;
esac

# 0. The Bash sandbox tools (bwrap ran in the cloud machine, Ubuntu 24.04, on 2026-11-06).
apt-get update -qq
apt-get install -y -qq bubblewrap socat
command -v bwrap >/dev/null || die "bubblewrap did not install"
command -v socat >/dev/null || die "socat did not install"
# The folders that .claude/settings.json lets a sandboxed session write (sandbox.filesystem.
# allowWrite). The sandbox cannot create them itself, so pnpm stopped with "ENOENT ... mkdir
# '/root/.local/share/pnpm/.tools/...'" on 2026-11-07. Sessions run as root.
mkdir -p /root/.local/share/pnpm /root/.local/state /root/.cache
# pnpm's package store must sit in a folder the sandbox lets a session write. Without this,
# pnpm install stopped with "ERR_PNPM_STORE_DIR_OPEN_OPERATION_LOCK ... Read-only file system"
# (2026-11-07). pnpm 12 reads its global settings from ~/.config/pnpm/config.yaml (checked: it
# ignores store-dir in ~/.npmrc and in npm_config_store_dir).
mkdir -p /root/.config/pnpm /root/.cache/pnpm-store
printf 'storeDir: /root/.cache/pnpm-store\nupdateNotifier: false\n' > /root/.config/pnpm/config.yaml

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# 1. Node 24. The archive must match the pinned sha256, or nothing is installed.
tarball="node-${NODE_VERSION}-linux-${arch}.tar.xz"
curl -fsSL --retry 3 -o "$work/$tarball" "https://nodejs.org/dist/${NODE_VERSION}/${tarball}"
got="$(sha256sum "$work/$tarball" | cut -d' ' -f1)"
[ "$got" = "$want" ] || die "$tarball does not match the pinned sha256"
rm -rf "$NODE_HOME"
mkdir -p "$NODE_HOME"
tar -xJf "$work/$tarball" -C "$NODE_HOME" --strip-components=1
for name in node npm npx; do
  ln -sf "$NODE_HOME/bin/$name" "/usr/local/bin/$name"
done
# Login shells find Node 24 first too. Sessions are not login shells: see the links below.
printf 'export PATH="%s/bin:$PATH"\n' "$NODE_HOME" > /etc/profile.d/eng-node24.sh
export PATH="$NODE_HOME/bin:$PATH"

# 2. pnpm, the exact version of the repository. No install scripts run.
npm install --global --ignore-scripts "pnpm@${PNPM_VERSION}"
ln -sf "$NODE_HOME/bin/pnpm" /usr/local/bin/pnpm
# A session's PATH has /root/.local/bin before the image's /opt/node22/bin (Node 22.23.4 and
# pnpm 10.28.0, seen on 2026-11-07), and /usr/local/bin after it. So the session found the
# image's pnpm, which tried to fetch pnpm 12.9.1 and failed inside the sandbox. The links in
# /root/.local/bin come first. A sandboxed session cannot change them (allowWrite holds only
# ~/.local/share/pnpm and ~/.cache).
mkdir -p /root/.local/bin
for name in node npm npx pnpm; do
  ln -sf "$NODE_HOME/bin/$name" "/root/.local/bin/$name"
done

# 3. Chromium for Playwright, with the system libraries it needs (apt, as root).
mkdir -p "$BROWSERS"
PLAYWRIGHT_BROWSERS_PATH="$BROWSERS" npx --yes "playwright@${PLAYWRIGHT_VERSION}" install --with-deps chromium
chrome="$(find "$BROWSERS" -type f -name chrome -path '*chrome-linux*' | head -n 1)"
[ -n "$chrome" ] || die "Playwright installed no Chromium under $BROWSERS"
# pnpm lhci reads CHROME_PATH; the environment sets CHROME_PATH=/usr/local/bin/eng-chromium.
ln -sf "$chrome" /usr/local/bin/eng-chromium

# 4. The versions, for the probe session (it reads this file; a session may not run node).
mkdir -p /opt/eng-setup
{
  echo "node $(node --version)"
  echo "pnpm $(pnpm --version)"
  echo "playwright ${PLAYWRIGHT_VERSION}"
  echo "chromium ${chrome}"
  echo "$(bwrap --version)"
  echo "socat $(socat -V 2>/dev/null | sed -n 's/^socat version \([^ ]*\).*/\1/p')"
  echo "setup finished $(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > /opt/eng-setup/versions.txt
cat /opt/eng-setup/versions.txt
