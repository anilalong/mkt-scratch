#!/usr/bin/env python3
"""The control note of a business review (docs/CONTRACTS.md section 27.3). No model.

control-check's report-note job runs this after the report job, in which
measurement_integrity_auditor compared each number line of a review with the file it names
and wrote .mkt/control/report.json. This script validates that verdict and turns it into one
note per review, control/reports/<id>.md on control-state: which numbers the controls
verified, which they could not, and where they disagree. A doer session cannot write that
branch, so no doer can edit the note.

    report_note.py build --precheck .mkt/precheck/precheck.json --verdict .mkt/control/report.json
                         [--bundle .mkt/precheck/report] [--out-dir .mkt/report-note]
        Reads the reviews and their number lines from the precheck result (the job's own copy,
        never the model's), validates report.json with scripts/control/verdict.py against the
        pull request, the head commit and exactly those lines, and writes <out>/notes.json:
        {"pr", "head_sha", "no_verdict", "notes": [{"report", "path", "text"}]}. A missing or
        invalid verdict gives a note that says no number was verified. Sets the step output
        notes=true once notes.json is written. Exit 0 when a note was built for every review, 1
        when the verdict was missing or invalid (the notes say so and the run shows red), 2 on a
        file error or when the precheck result holds no review.

    report_note.py write .mkt/report-note/notes.json
        Writes each note to control/reports/<id>.md on control-state with
        scripts/control/state_commit.py (commit message "control-check: report note <id> PR <n>").
        A note for a later head of the same review replaces the earlier one. Needs the
        mkt-control App token in GH_TOKEN. Exit 0 written or unchanged, 2 on a GitHub error.

The note holds counts, line numbers, the numbers and file names the precheck read from the
review (digits and repository paths only) and the auditor's notes as inert code spans. It
never changes control/check: a number the auditor could not verify is the owner's to read.
"""

import datetime
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import verdict as verdict_mod  # noqa: E402

__all__ = ["FOLDER", "KIND", "WORKFLOW", "STATUS_TITLES", "note_path", "corpus", "render", "build", "write", "main"]

FOLDER = "control/reports"
KIND = "report"
WORKFLOW = "control-check"
AGENT = "measurement_integrity_auditor"
# Section title and the sentence under it, in the order of the note.
STATUS_TITLES = (
    ("disagree", "Disagreements", "The file a line names holds another number."),
    ("not_verified", "Not verified", "The file a line names does not hold the number, or could not be read."),
    ("verified", "Verified", "Each number on the line is in the file the line names."),
)
_REPORT_ID = re.compile(r"^(?:wbr-\d{4}-\d{2}-\d{2}|mbr-\d{4}-\d{2})\Z")
_SOURCE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}\Z")
_NUMBER = re.compile(r"^[0-9A-Za-z+\-\u2212\u2013~=\u2264\u2265$\u20ac\u00a3\u00a5.,/%]{1,40}\Z")
_HEX40 = re.compile(r"^[0-9a-f]{40}\Z")


class NoteError(Exception):
    """The note cannot be built or written. CLI exit 2."""


def note_path(report_id):
    if not isinstance(report_id, str) or not _REPORT_ID.match(report_id):
        raise NoteError("not a report id")
    return "%s/%s.md" % (FOLDER, report_id)


def _cell(text):
    return str(text).replace("|", "/").replace("\n", " ")


def _code(values, rx):
    """Values the precheck read from the review, as code spans; anything unexpected is left out."""
    return ", ".join("`%s`" % v for v in values if isinstance(v, str) and rx.match(v)) or "-"


def corpus(bundle_dir):
    """Normalized bodies of the fetched third-party files in the report bundle: the auditor's notes
    may not quote them (verdict.py)."""
    if not bundle_dir:
        return []
    try:
        with open(os.path.join(bundle_dir, "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for path, entry in sorted((manifest.get("sources") or {}).items()):
        if not isinstance(entry, dict) or not entry.get("copied") or not str(path).startswith("inputs/untrusted/"):
            continue
        name = os.path.basename(str(entry.get("bundle") or ""))
        if not re.match(r"^s\d+\.txt\Z", name):
            continue
        try:
            with open(os.path.join(bundle_dir, name), encoding="utf-8", errors="replace") as f:
                out.append(verdict_mod._norm(verdict_mod._body(f.read())))
        except OSError:
            continue
    return out


def render(report, judged, pr, head_sha, checked_at, no_verdict=""):
    """The note of one review. report: the precheck's row {"id", "path", "lines"}. judged: the
    verdict's lines for this review. no_verdict: why there is no verdict, or ""."""
    lines = report.get("lines") or []
    by_line = dict((row["line"], row) for row in lines)
    out = ["# Control note: %s" % report["id"], "",
           "Review: `%s`, pull request #%d, head commit `%s`." % (report["path"], pr, head_sha[:12]),
           "Checked by %s on %s (UTC). Written by the `control-check` workflow; no doer session can write this "
           "branch." % (AGENT, checked_at), ""]
    if no_verdict:
        out += ["The controls could not check this review: %s. No number in it is verified." % no_verdict, "",
                "Number lines: %d. Verified: 0. Not verified: %d. Disagreements: 0." % (len(lines), len(lines)), ""]
        return "\n".join(out)
    groups = dict((status, []) for status, _t, _s in STATUS_TITLES)
    for item in judged:
        groups[item["status"]].append(item)
    out += ["Number lines: %d. Verified: %d. Not verified: %d. Disagreements: %d."
            % (len(lines), len(groups["verified"]), len(groups["not_verified"]), len(groups["disagree"])), ""]
    if not lines:
        out += ["The review holds no number, so there was nothing to compare.", ""]
    for status, title, sentence in STATUS_TITLES:
        items = sorted(groups[status], key=lambda it: it["line"])
        out += ["## %s" % title, ""]
        if not items:
            out += ["None.", ""]
            continue
        out += [sentence, "", "| line | numbers | source | note |", "| --- | --- | --- | --- |"]
        for it in items:
            row = by_line.get(it["line"], {})
            note = verdict_mod.inert(it["note"]) if it.get("note") else "-"
            out.append("| %d | %s | %s | %s |" % (it["line"], _cell(_code(row.get("numbers") or [], _NUMBER)),
                                                 _cell(_code(row.get("sources") or [], _SOURCE)), _cell(note)))
        out.append("")
    return "\n".join(out)


def _reports(precheck):
    rows = precheck.get("reports")
    if not isinstance(rows, list) or not rows:
        raise NoteError("the precheck result holds no business review")
    out = []
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not _REPORT_ID.match(r["id"]) \
                or r.get("path") != "reports/%s.md" % r["id"] or not isinstance(r.get("lines"), list):
            raise NoteError("the precheck result holds a malformed review row")
        lines = []
        for row in r["lines"]:
            if not isinstance(row, dict) or isinstance(row.get("line"), bool) or not isinstance(row.get("line"), int):
                raise NoteError("the precheck result holds a malformed number line")
            lines.append({"line": row["line"], "numbers": list(row.get("numbers") or []),
                          "sources": list(row.get("sources") or [])})
        out.append({"id": r["id"], "path": r["path"], "lines": lines})
    return out


def build(precheck_path, verdict_path, bundle_dir=None, now=None):
    """(ok, errors, result) with result {"pr", "head_sha", "no_verdict", "notes": [{"report", "path", "text"}]}."""
    try:
        with open(precheck_path, encoding="utf-8") as f:
            precheck = json.load(f)
    except (OSError, ValueError):
        raise NoteError("the precheck result cannot be read")
    if not isinstance(precheck, dict):
        raise NoteError("the precheck result is not an object")
    pr, head = precheck.get("pr"), precheck.get("head_sha")
    if isinstance(pr, bool) or not isinstance(pr, int) or pr < 1 or not isinstance(head, str) or not _HEX40.match(head):
        raise NoteError("the precheck result names no pull request and head commit")
    reports = _reports(precheck)
    pinned = [(r["id"], row["line"]) for r in reports for row in r["lines"]]
    ok, errors, normalized = verdict_mod.validate_file(
        KIND, verdict_path, expect={"pr": pr, "head_sha": head, "lines": pinned}, untrusted=corpus(bundle_dir))
    when = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%d %H:%M")
    reason = ""
    if not ok:
        reason = "the verdict file is missing" if errors == ["file: missing"] else \
            "the verdict file did not pass validation (%d error%s)" % (len(errors), "" if len(errors) == 1 else "s")
    notes = []
    for r in reports:
        judged = [it for it in normalized["lines"] if it["report"] == r["id"]]
        notes.append({"report": r["id"], "path": note_path(r["id"]),
                      "text": render(r, judged, pr, head, when, reason)})
    return ok, errors, {"pr": pr, "head_sha": head, "no_verdict": not ok, "notes": notes}


def write(result):
    """Commit each note on control-state. Returns the state_commit results."""
    from control import state_commit
    out = []
    for note in result.get("notes") or []:
        path, text = note_path(note.get("report")), note.get("text")
        if note.get("path") != path or not isinstance(text, str) or not text.strip():
            raise NoteError("a note is malformed")
        message = "%s: report note %s PR %d" % (WORKFLOW, note["report"], int(result.get("pr") or 0))
        out.append(state_commit.update(path, lambda _old, new=text: new, message, allow_create=True))
    return out


def _set_output(key, value):
    """A step output (GITHUB_OUTPUT), so the workflow mints the App token only when there is a note."""
    path = os.environ.get("GITHUB_OUTPUT", "")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s=%s\n" % (key, value))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="report_note.py", description="The control note of a business review.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("build")
    p.add_argument("--precheck", required=True)
    p.add_argument("--verdict", required=True)
    p.add_argument("--bundle", default=None)
    p.add_argument("--out-dir", default=os.path.join(".mkt", "report-note"))
    p = sub.add_parser("write")
    p.add_argument("notes")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "build":
            ok, errors, result = build(args.precheck, args.verdict, args.bundle)
            os.makedirs(args.out_dir, exist_ok=True)
            with open(os.path.join(args.out_dir, "notes.json"), "w", encoding="utf-8") as f:
                json.dump(result, f, indent=2, ensure_ascii=False)
                f.write("\n")
            _set_output("notes", "true")
            for e in errors[:50]:
                sys.stderr.write("report_note.py: %s\n" % e)
            print("report_note.py: %d note(s) built%s" % (len(result["notes"]), "" if ok else
                                                           "; NO VERDICT: the notes say that nothing was verified"))
            return 0 if ok else 1
        if args.cmd == "write":
            try:
                with open(args.notes, encoding="utf-8") as f:
                    result = json.load(f)
            except (OSError, ValueError):
                raise NoteError("the notes file cannot be read")
            if not isinstance(result, dict):
                raise NoteError("the notes file is not an object")
            done = write(result)
            for d in done:
                print("report_note.py: %s %s" % (d["path"], "written" if d["changed"] else "unchanged"))
            return 0
    except NoteError as e:
        sys.stderr.write("report_note.py: %s\n" % e)
        return 2
    except Exception as e:  # noqa: BLE001 - a GitHub or state error: name the type, never content
        sys.stderr.write("report_note.py: error: %s\n" % e.__class__.__name__)
        return 2
    ap.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
