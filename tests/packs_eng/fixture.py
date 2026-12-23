"""A small code repository in the installed eng layout, for the tests of privacy-guard and eng-paths (steps C3, C4).

EngRepo(tmp) copies every install target of the eng pack (tests.packs.support.install_pack), adds product files shaped
like airalong/unplugpdf at bc1c94f, and commits them on main. A test branches, changes files, commits and runs a check
the way its workflow does: the base commit's script, with BASE_SHA, HEAD_SHA, HEAD_REF and PR_LABELS.

The checks run from the copy, never from the template. Standard library only.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.packs import support
from tests.skills.helpers import clean_env

OWNER = "anilalong"
BOT = "anilalong-mkt-bot"
NOW = "2026-11-03"
AGENT_BRANCH = "eng/make/2026-11-03/E-2026w45-01"
NODE = shutil.which("node")

EVENTS_TS = """// The usage events (shaped like apps/web/src/lib/events.ts at bc1c94f).
import { TOOL_IDS } from '@unplugpdf/tool-specs';

const COUNT_BUCKETS = ['1', '2', '3-5', '6+'] as const;
const PLANS = ['pass', 'pro'] as const;

const VALUES = {
  tool: TOOL_IDS,
  file_count: COUNT_BUCKETS,
  plan: PLANS,
} as const satisfies Record<string, readonly string[]>;

export const EVENTS = {
  tool_view: ['tool'],
  job_start: ['tool', 'file_count'],
  upsell_clicked: ['tool', 'plan'],
} as const satisfies Record<string, readonly (keyof typeof VALUES)[]>;

export function countBucket(count: number): (typeof COUNT_BUCKETS)[number] {
  return count <= 1 ? '1' : count === 2 ? '2' : count <= 5 ? '3-5' : '6+';
}
"""

I18N_EN = {
    "site.name": "UnplugPDF",
    "home.title": "PDF tools that run in your browser",
    "home.cta": "Choose a file",
    "pay.button": "Buy",
    "pro.title": "UnplugPDF Pro",
    "privacy.title": "Privacy",
    "how.page.send.p": "Only these events leave your device: tool_view, job_start.",
    "legal.company": "WeThank",
}

PRODUCT = {
    "CLAUDE.md": "# UnplugPDF\n\nRule 1: file bytes never go over the network.\n",
    "package.json": "{\"name\": \"unplugpdf\", \"private\": true}\n",
    "apps/web/src/lib/analytics.ts": "export const EVENTS_PATH = '/api/e';\n"
                                     "export function send(body: string): void {\n"
                                     "  navigator.sendBeacon(EVENTS_PATH, body);\n}\n",
    "apps/web/src/lib/licence.ts": "export async function call(path: string, body: unknown): Promise<Response> {\n"
                                   "  return await fetch(path, { method: 'POST', body: JSON.stringify(body) });\n}\n",
    "apps/web/src/lib/events.ts": EVENTS_TS,
    "apps/web/src/lib/csp.ts": "export const CSP = \"default-src 'self'; connect-src 'self' blob:\";\n",
    "apps/web/src/lib/urls.ts": "export const SITE_ORIGIN = 'https://unplugpdf.com';\n",
    "apps/web/src/lib/faq.ts": "export const FAQ = ['one', 'two'];\n",
    "apps/web/src/lib/faq.test.ts": "import { expect, test } from 'vitest';\nimport { FAQ } from './faq.ts';\n\n"
                                    "test('has two', () => {\n  expect(FAQ).toHaveLength(2);\n});\n\n"
                                    "test('first is one', () => {\n  expect(FAQ[0]).toBe('one');\n});\n",
    "apps/web/src/components/Hero.tsx": "import { t } from '../lib/t.ts';\n\nexport function Hero() {\n"
                                        "  return (\n    <section className=\"hero\">\n"
                                        "      <h1>{t('home.title')}</h1>\n      <p>Don't upload: it's all local.</p>\n"
                                        "    </section>\n  );\n}\n",
    "apps/web/src/lib/t.ts": "export const t = (key: string): string => key;\n",
    "apps/web/src/layouts/BaseLayout.astro": "---\nimport { CSP } from '../lib/csp.ts';\nconst { title } = Astro.props;\n---\n\n"
                                             "<!doctype html>\n<html lang=\"en\">\n  <head>\n    <meta charset=\"utf-8\" />\n"
                                             "    <meta http-equiv=\"content-security-policy\" content={CSP} />\n"
                                             "    <title>{title}</title>\n  </head>\n  <body><slot /></body>\n</html>\n",
    "apps/web/src/pages/[lang]/about.astro": "---\nimport BaseLayout from '../../layouts/BaseLayout.astro';\n"
                                             "const title = 'About';\n---\n\n<BaseLayout title={title}>\n"
                                             "  <h1>{title}</h1>\n  <p>We never see your files.</p>\n</BaseLayout>\n",
    "apps/web/api/index.ts": "export default { async fetch(): Promise<Response> { return new Response(null); } };\n",
    "packages/i18n/en.json": json.dumps(I18N_EN, indent=2) + "\n",
    "packages/i18n/ar.json": json.dumps(dict((k, "ar " + v) for k, v in I18N_EN.items()), indent=2) + "\n",
    "packages/tool-specs/src/ids.ts": "export const TOOL_IDS = ['merge', 'split'] as const;\n",
    "packages/tool-specs/src/slugs.ts": "export const SLUGS = { merge: 'merge', split: 'split' };\n",
    "e2e/home.spec.ts": "import { expect, test } from '@playwright/test';\n\n"
                        "test('home loads', async ({ page }) => {\n  await page.goto('/en/');\n});\n\n"
                        "test('nav works', async ({ page }) => {\n  await page.goto('/ar/');\n});\n",
    ".lighthouserc.json": json.dumps({"ci": {
        "collect": {"startServerCommand": "pnpm preview", "url": ["http://localhost:4321/en/", "http://localhost:4321/ar/"],
                    "numberOfRuns": 3},
        "assert": {"assertions": {"categories:performance": ["error", {"minScore": 0.9}],
                                  "categories:seo": ["error", {"minScore": 1}]}}}}, indent=2) + "\n",
    ".size-limit.mjs": "const dist = 'apps/web/dist/_astro';\n\nexport default [\n  {\n    name: 'Landing page JS (gzip)',\n"
                       "    path: [`${dist}/index*.js`],\n    gzip: true,\n    limit: '120 kB',\n  },\n  {\n"
                       "    name: 'Engine (gzip)',\n    path: [`${dist}/pdflib-*.js`],\n    gzip: true,\n    limit: '190 kB',\n  },\n];\n",
}


def page_html(csp="default-src 'self'; connect-src 'self' blob:", body="<p>Hi</p>", head_extra="", before=""):
    meta = "" if csp is None else '<meta http-equiv="content-security-policy" content="%s">' % csp.replace('"', "&quot;")
    return ("<!doctype html><html><head><meta charset=\"utf-8\">%s%s%s<title>x</title></head><body>%s</body></html>\n"
            % (before, meta, head_extra, body))


def git_env():
    return clean_env(GIT_AUTHOR_DATE="2026-11-02T08:00:00+00:00", GIT_COMMITTER_DATE="2026-11-02T08:00:00+00:00")


class EngRepo(object):
    def __init__(self, tmp):
        self.root = os.path.join(tmp, "repo")
        os.makedirs(self.root)
        support.install_pack(self.root, "eng")
        for rel, text in PRODUCT.items():
            self.write(rel, text)
        self.git("init", "-q", "-b", "main")
        self.base = self.commit("code and the eng pack")

    # -- files and git
    def path(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def write(self, rel, text):
        support.write(self.root, rel, text)

    def read(self, rel):
        return support.read(rel, self.root)

    def remove(self, rel):
        os.remove(self.path(rel))

    def git(self, *args):
        p = subprocess.run(["git", "-C", self.root] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, env=git_env(), timeout=60)
        if p.returncode != 0:
            raise AssertionError("git %s failed: %s" % (" ".join(args), p.stderr))
        return p.stdout.strip()

    def commit(self, msg="change"):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def branch(self, name=AGENT_BRANCH, start="main"):
        self.git("checkout", "-q", "-b", name, start)
        return name

    # -- the checks
    def run(self, argv, env):
        p = subprocess.run(argv, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                           env=env, timeout=120)
        return p.returncode, p.stdout + p.stderr

    def guard(self, mode="source", *args, **env):
        e = clean_env(**env)
        for k in ("GITHUB_STEP_SUMMARY", "OWNER_OK_SHA", "BASE_SHA", "HEAD_SHA"):
            if k not in env:
                e.pop(k, None)
        return self.run([NODE, os.path.join("scripts", "privacy-guard.mjs"), mode] + list(args), e)

    def pr_env(self, head, ref=AGENT_BRANCH, labels=(), **extra):
        env = {"BASE_SHA": self.base, "HEAD_SHA": head, "HEAD_REF": ref, "PR_LABELS": json.dumps(list(labels)),
               "ENG_OWNER_LOGIN": OWNER, "ENG_BOT_LOGIN": BOT, "NOW_DATE": NOW, "GITHUB_RUN_ATTEMPT": "1",
               "GITHUB_TRIGGERING_ACTOR": OWNER}
        env.update(extra)
        return env

    def paths(self, *args, **env):
        e = clean_env(**dict((k, v) for k, v in env.items() if v is not None))
        for k, v in env.items():
            if v is None:
                e.pop(k, None)
        for k in ("EVENT_ACTION", "EVENT_LABEL", "EVENT_SENDER", "PR_NUMBER", "GITHUB_STEP_SUMMARY"):
            if k not in env:
                e.pop(k, None)
        return self.run([sys.executable, os.path.join("eng", "core", "checks", "eng-paths.py")] + list(args), e)


@unittest.skipUnless(NODE, "node is not on PATH; privacy-guard needs Node 20 or later")
class NodeCase(unittest.TestCase):
    pass


class RepoCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="eng-checks-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = EngRepo(self.tmp)

    def change(self, files=None, removes=(), branch=AGENT_BRANCH):
        """Branch from main, apply the change, commit. Returns the head commit."""
        self.repo.branch(branch)
        for rel, text in (files or {}).items():
            self.repo.write(rel, text)
        for rel in removes:
            self.repo.remove(rel)
        return self.repo.commit("probe")

    def assertRule(self, out, rule, subject=None):
        lines = [ln for ln in out.splitlines() if ln.startswith("FAIL %s " % rule)]
        self.assertTrue(lines, "no FAIL %s in:\n%s" % (rule, out))
        if subject is not None:
            self.assertTrue(any(subject in ln for ln in lines), "FAIL %s does not name %s:\n%s" % (rule, subject, out))

    def assertNoRule(self, out, rule):
        self.assertNotIn("FAIL %s " % rule, out)
