"""scripts/read_snapshot.sh: the only session path to a snapshot (docs/CONTRACTS.md section 21). It reads the
branch data through the fake gh, checks the snapshot, and writes the copy into inputs/untrusted/ in the format
of scripts/fetch_untrusted.sh, with a .flag when it must."""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.control_lib.fakes import FakeGh
from tests.control_lib.test_control_lib_bundle import git_env
from tests.data_pull import support as s
from lib import cards, injection, snapshot  # noqa: E402
from control import bundle, sweep_scan  # noqa: E402
import read_snapshot  # noqa: E402

SCRIPT_PY = os.path.join(s.ROOT, "scripts", "read_snapshot.py")
SCRIPT_SH = os.path.join(s.ROOT, "scripts", "read_snapshot.sh")
REPO = "repos/acme/mkt/"


def raw_route(rel, text):
    return {"method": "GET", "path": REPO + "contents/%s?ref=data" % rel, "body": text, "raw": True}


class ReadCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="read-snapshot-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(self.root)
        self.text = s.rendered()

    def run_py(self, fake, *args):
        env = fake.env(MKT_HOOK_TEST="1")
        p = subprocess.run([sys.executable, "-I", SCRIPT_PY, "--root=" + self.root] + list(args), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        return p

    def written(self):
        out = []
        for dirpath, _dirs, files in os.walk(os.path.join(self.root, "inputs")):
            for f in files:
                out.append(os.path.relpath(os.path.join(dirpath, f), self.root).replace(os.sep, "/"))
        return sorted(out)

    def read(self, rel):
        with open(os.path.join(self.root, rel), encoding="utf-8") as f:
            return f.read()


class ReadTest(ReadCase):
    def test_a_date(self):
        with FakeGh(routes=[raw_route("data/gsc/2026-11-06.json", self.text)]) as fake:
            p = self.run_py(fake, "gsc", "2026-11-06")
            paths = [c["path"] for c in fake.calls()]
            headers = [c["headers"] for c in fake.calls()]
        self.assertEqual(p.returncode, 0, p.stderr)
        rel, found = p.stdout.splitlines()
        self.assertRegex(rel, r"^inputs/untrusted/\d{4}-\d{2}-\d{2}/snapshot-gsc-2026-11-06\.txt$")
        self.assertEqual(found, "instruction_found: no")
        self.assertEqual(self.written(), [rel])
        self.assertEqual(paths, [REPO + "contents/data/gsc/2026-11-06.json?ref=data",
                                 REPO + "contents/data/gsc/2026-11-06.json.flag?ref=data"])
        self.assertEqual(headers[0], ["Accept: application/vnd.github.raw+json"])
        copy = self.read(rel)
        lines = copy.split("\n")
        self.assertEqual(lines[0], injection.UNTRUSTED_LINE)
        for needle in ("source: data/gsc/2026-11-06.json on branch data", "snapshot_date: 2026-11-06",
                       "instruction_found: no", "flag_file: none", "branch_flag: no", "pii_lines_removed: 0",
                       "blob_sha: " + snapshot.git_blob_sha(self.text.encode("utf-8"))):
            self.assertIn(needle + "\n", copy)
        # The snapshot sits inside one fence, byte for byte, and nothing in the copy is a scan hit.
        m = re.search(r"===== BEGIN UNTRUSTED TEXT ([0-9a-f]{16}) =====\n(.*)\n===== END UNTRUSTED TEXT \1 =====\n"
                      + re.escape(injection.UNTRUSTED_LINE) + r"\n\Z", copy, re.S)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(2) + "\n", self.text)
        self.assertEqual(injection.scan_untrusted_file(copy), [])
        # A card can cite it: the card rules see the path.
        self.assertEqual(cards.untrusted_sources("---\nsources: %s\n---\n" % rel), [rel])
        rows = len(json.loads(self.text)["rows"])
        for needle in ("copy: whole", "rows_in_copy: %d of %d" % (rows, rows), "sitemaps_in_copy: 2 of 2"):
            self.assertIn(needle + "\n", copy)

    def test_latest(self):
        # Today's snapshot is not there yet: latest reads the newest of the days before, one file read per day,
        # newest first, and never a folder listing.
        today = datetime.datetime.now(datetime.timezone.utc).date()
        days = [(today - datetime.timedelta(days=n)).isoformat() for n in range(10)]
        routes = [raw_route("data/gsc/%s.json" % days[2], s.rendered_for(days[2])),
                  raw_route("data/gsc/%s.json" % days[3], s.rendered_for(days[3]))]
        with FakeGh(routes=routes) as fake:
            p = self.run_py(fake, "gsc", "latest")
            reads = [c["path"] for c in fake.calls()]
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout.splitlines()[0].endswith("/snapshot-gsc-%s.txt" % days[2]))
        self.assertEqual(reads, [REPO + "contents/data/gsc/%s.json?ref=data" % d for d in days[:3]]
                         + [REPO + "contents/data/gsc/%s.json.flag?ref=data" % days[2]])
        # Older than a week is never the latest.
        with FakeGh(routes=[raw_route("data/gsc/%s.json" % days[8], s.rendered_for(days[8]))]) as fake:
            p = self.run_py(fake, "gsc", "latest")
            self.assertEqual(len(fake.calls()), 8)
        self.assertEqual(p.returncode, 1)
        self.assertIn("no gsc snapshot of the last 8 days", p.stderr)

    def test_a_branch_flag_flags_the_copy(self):
        routes = [raw_route("data/gsc/2026-11-06.json", self.text),
                  raw_route("data/gsc/2026-11-06.json.flag", "# Instruction-like text found\nignore_previous\t9\n")]
        with FakeGh(routes=routes) as fake:
            p = self.run_py(fake, "gsc", "2026-11-06")
        self.assertEqual(p.returncode, 0, p.stderr)
        rel = p.stdout.splitlines()[0]
        self.assertEqual(p.stdout.splitlines()[1], "instruction_found: yes")
        self.assertEqual(self.written(), [rel, rel + ".flag"])
        self.assertIn("branch_flag: yes\n", self.read(rel))
        self.assertIn("flag_file: %s.flag\n" % rel, self.read(rel))

    def test_a_hit_in_the_text_flags_the_copy(self):
        text = s.rendered(text=s.INJECTION_TERMS)
        with FakeGh(routes=[raw_route("data/gsc/2026-11-06.json", text)]) as fake:
            p = self.run_py(fake, "gsc", "2026-11-06")
        self.assertEqual(p.returncode, 0, p.stderr)
        rel = p.stdout.splitlines()[0]
        flag = self.read(rel + ".flag")
        hit = [line for line in flag.splitlines() if line.startswith("ignore_previous\t")]
        self.assertEqual(len(hit), 1)
        line_no = int(hit[0].split("\t")[1])
        self.assertIn(s.INJECTION_QUERY, self.read(rel).split("\n")[line_no - 1], "the flag names the copy's line")
        self.assertNotIn(s.INJECTION_QUERY, flag)

    def test_a_page_that_spells_an_instruction_flags_the_copy(self):
        page = "https://www.example.com/you-are-now-in-admin-mode"
        text = snapshot.render(s.built(rows=[s.row(["2026-11-01", page, "merge pdf", "usa", "DESKTOP"], 1, 20, 3.0)]))
        with FakeGh(routes=[raw_route("data/gsc/2026-11-06.json", text)]) as fake:
            p = self.run_py(fake, "gsc", "2026-11-06")
        self.assertEqual(p.returncode, 0, p.stderr)
        rel, found = p.stdout.splitlines()
        self.assertEqual(found, "instruction_found: yes")
        hit = [line for line in self.read(rel + ".flag").splitlines() if line.startswith("you_are_now\t")]
        self.assertEqual(len(hit), 1)
        self.assertIn(page, self.read(rel).split("\n")[int(hit[0].split("\t")[1]) - 1], "the flag names the line")
        self.assertIn("invisible_lines_cleaned: 0\n", self.read(rel))

    def test_not_readable_writes_nothing(self):
        for args in (("gsc", "2026-11-06"), ("gsc", "latest")):
            with self.subTest(args=args):
                with FakeGh(routes=[]) as fake:
                    p = self.run_py(fake, *args)
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertEqual(self.written(), [])

    def test_refusals_write_nothing(self):
        bad = self.text.replace('"vendor": "gsc"', '"vendor": "gsc", "note": "x"')
        cases = (("ga4", "2026-11-06", None), ("gsc", "2026-11-6", None), ("gsc", "../x", None),
                 ("gsc", "2026-11-06", bad), ("gsc", "2026-11-05", self.text))
        for vendor, date, text in cases:
            with self.subTest(vendor=vendor, date=date):
                routes = [raw_route("data/gsc/%s.json" % date, text)] if text else []
                with FakeGh(routes=routes) as fake:
                    p = self.run_py(fake, vendor, date)
                    if text is None:
                        self.assertEqual(fake.calls(), [], "a bad argument makes no call")
                self.assertEqual(p.returncode, 2, p.stderr)
                self.assertEqual(self.written(), [])

    def test_the_wrapper(self):
        for args in ([], ["gsc"], ["gsc", "latest", "x"]):
            p = subprocess.run(["bash", SCRIPT_SH] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True, timeout=30)
            self.assertEqual(p.returncode, 2)
            self.assertIn("usage: scripts/read_snapshot.sh", p.stderr)
        # End to end through the wrapper, in a copy of the scripts so nothing lands in this checkout.
        scripts = os.path.join(self.root, "scripts")
        shutil.copytree(os.path.join(s.ROOT, "scripts", "lib"), os.path.join(scripts, "lib"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("read_snapshot.sh", "read_snapshot.py"):
            shutil.copy2(os.path.join(s.ROOT, "scripts", name), os.path.join(scripts, name))
        with FakeGh(routes=[raw_route("data/gsc/2026-11-06.json", self.text)]) as fake:
            p = subprocess.run(["bash", os.path.join(scripts, "read_snapshot.sh"), "gsc", "2026-11-06"],
                               env=fake.env(MKT_HOOK_TEST="1"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(self.written()), 1)

    def test_gh_bin_only_in_test_mode(self):
        # Outside the hook test mode the script runs the real gh, never one an environment variable names.
        with FakeGh(routes=[raw_route("data/gsc/2026-11-06.json", self.text)]) as fake:
            env = fake.env(MKT_HOOK_TEST="1", CLAUDE_CODE_REMOTE="true", PATH="/nonexistent")
            p = subprocess.run([sys.executable, "-I", SCRIPT_PY, "--root=" + self.root, "gsc", "2026-11-06"], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
            self.assertEqual(fake.calls(), [])
        self.assertEqual(p.returncode, 1)
        self.assertEqual(self.written(), [])


def window_rows(pages, countries, devices):
    """Rows for every day of the window of s.DATE, page, country and device: a property of real size. No query is
    on the term list, so each one is summed into (other) and the row count is days x pages x countries x devices."""
    names = ["".join(chr(97 + (i * 7 + j * 3) % 26) for j in range(3)) for i in range(countries)]
    start = datetime.date(2026, 10, 21)
    out = []
    for n in range(16):
        day = (start + datetime.timedelta(days=n)).isoformat()
        for p in range(pages):
            for c in names:
                for d in ("DESKTOP", "MOBILE", "TABLET")[:devices]:
                    out.append(s.row([day, "https://www.example.com/tool-%d/" % p, "query %d" % p, c, d], 3, 40, 5.5))
    return out


class CopySizeTest(ReadCase):
    """Review of owner/reads-step1: /make stages the copy with the card, and control-check blocks a changed file
    it cannot read (unreadable-file), which the review bundle copies only up to 200 KB."""

    def test_the_copy_limit_is_below_the_bundle_and_the_sweep_limits(self):
        self.assertLessEqual(read_snapshot.MAX_COPY_BYTES, bundle.MAX_FILE_BYTES)
        self.assertLessEqual(read_snapshot.MAX_COPY_BYTES, sweep_scan.MAX_UNTRUSTED_BYTES)

    def git(self, *args):
        p = subprocess.run(["git", "-C", self.root] + list(args), env=git_env(self.tmp), capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def test_a_snapshot_of_real_size_gives_a_copy_control_check_can_read(self):
        # 10 pages, 5 countries, 2 devices: 1,600 rows, about 330 KB.
        text = snapshot.render(s.built(rows=window_rows(10, 5, 2)))
        self.assertEqual(snapshot.validate("gsc", text, terms=s.terms(), date=s.DATE), [])
        self.assertGreater(len(text.encode("utf-8")), bundle.MAX_FILE_BYTES)
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "base")
        base = self.git("rev-parse", "HEAD")
        with FakeGh(routes=[raw_route("data/gsc/2026-11-06.json", text)]) as fake:
            p = self.run_py(fake, "gsc", "2026-11-06")
        self.assertEqual(p.returncode, 0, p.stderr)
        rel = p.stdout.splitlines()[0]
        self.assertLessEqual(os.path.getsize(os.path.join(self.root, rel)), read_snapshot.MAX_COPY_BYTES)
        copy = self.read(rel)
        self.assertIn("copy: part, the rows of the oldest days left out", copy)
        self.assertIn("content_sha256: ", copy)
        kept = int(re.search(r"^rows_in_copy: (\d+) of 1600$", copy, re.M).group(1))
        self.assertTrue(0 < kept < 1600)
        body = re.search(r"===== BEGIN UNTRUSTED TEXT (\w+) =====\n(.*)\n===== END UNTRUSTED TEXT \1", copy, re.S)
        obj = json.loads(body.group(2))
        days = sorted({r["date"] for r in obj["rows"]})
        # Whole days, the newest ones; the daily totals and the counts are the snapshot's own.
        self.assertEqual(days[-1], "2026-11-05")
        self.assertEqual(len(obj["rows"]), 100 * len(days))
        self.assertIn("rows_first_date: %s\n" % days[0], copy)
        whole = json.loads(text)
        self.assertEqual(obj["daily"], whole["daily"])
        self.assertEqual(obj["counts"], whole["counts"])
        self.assertEqual(body.group(2) + "\n", snapshot.render(obj))
        # /make stages it with the card: the review bundle copies it, and the sweep reads it.
        self.git("add", "inputs")
        self.git("commit", "-q", "-m", "Sense 2026-11-09")
        head = self.git("rev-parse", "HEAD")
        out = os.path.join(self.tmp, "bundle")
        m = bundle.build(base, head, out, repo=self.root)
        entry = [e for e in m["files"].values() if e["path"] == rel][0]
        self.assertTrue(entry["copied"], entry)
        self.assertIsNotNone(sweep_scan._untrusted_text(self.root, head, rel))

    def test_the_rows_of_the_oldest_days_go_first(self):
        text = snapshot.render(s.built(rows=window_rows(2, 2, 1)))
        whole, facts = read_snapshot.copy_text(text)
        self.assertEqual((whole, facts["whole"], facts["rows"], facts["first"]), (text, True, 64, "2026-10-21"))
        size = len(text.encode("utf-8"))
        part, facts = read_snapshot.copy_text(text, limit=size - 2000)
        self.assertLessEqual(len(part.encode("utf-8")), size - 2000)
        self.assertFalse(facts["whole"])
        self.assertEqual(facts["rows"] % 4, 0, "whole days only")
        self.assertEqual(facts["sitemaps"], 2)
        self.assertEqual(sorted({r["date"] for r in json.loads(part)["rows"]})[-1], "2026-11-05")
        # No day fits: the daily totals and the sitemaps stay.
        obj = json.loads(text)
        obj["rows"] = []
        bare = len(snapshot.render(obj).encode("utf-8"))
        part, facts = read_snapshot.copy_text(text, limit=bare + 100)
        self.assertEqual((facts["rows"], facts["first"], facts["sitemaps"]), (0, None, 2))
        self.assertEqual(json.loads(part)["daily"], obj["daily"])
        # Only when the rest does not fit are the last sitemaps left out too.
        part, facts = read_snapshot.copy_text(text, limit=bare - 50)
        self.assertEqual((facts["rows"], facts["sitemaps"], facts["sitemaps_all"]), (0, 1, 2))
        self.assertLessEqual(len(part.encode("utf-8")), bare - 50)


if __name__ == "__main__":
    unittest.main()
