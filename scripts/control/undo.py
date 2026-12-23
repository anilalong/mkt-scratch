#!/usr/bin/env python3
"""undo-<slug>, job undo: revert one shipped live action (roadmap Phase 4, "undo-<lane> workflow";
docs/CONTRACTS.md section 22).

No model. workflow_dispatch from main with the inputs action_id and reason; the job mints the
mkt-control App token (GH_TOKEN) and runs:

    python3 scripts/control/undo.py --lane dryrun:noop --action-id B-2026w43-01 [--reason takedown]

It is also the lane's compliance takedown path: scripts/control/takedown_dispatch.py dispatches it
(input action_id only) for each takedown row in control/state.json, within 2 hours of the row; the
row is the authority and the ledger records the reason takedown.

Inputs from the job's env (data): DISPATCH_ACTOR (github.triggering_actor), MKT_OWNER_LOGIN, the
lane switch and the lane key (names in policy/lanes.yaml). The action id and reason arrive as
arguments built from env in the run line (ACTION_ID, UNDO_REASON), never as expressions.

Checks, in order; the first that fails refuses (exit 1) and, unless you dispatched it, pages:

    invalid-id       the action id is not a brief id
    lane-off         the lane switch is not exactly true
    not-owner        DISPATCH_ACTOR is not MKT_OWNER_LOGIN (an empty login never is) and no
                     takedown row names the id on this lane. A dispatch by anyone else runs as a
                     takedown when such a row exists: takedown_dispatch.py dispatches with the
                     action id only, as the mkt-control App
    no-takedown      --reason takedown: control/state.json holds no takedown row for the id
    state-unreadable control/state.json cannot be read (a takedown)
    ledger-unreadable control/ledger/actions.md cannot be read
    not-shipped      no `shipped` line for the id on this lane
    in-doubt         an earlier undo started and has no outcome line
    action-file-missing, hash-mismatch, invalid-action   actions/<id>.json at the merge commit the
                     shipped line names is missing, is not the file whose sha256 the line recorded,
                     or does not parse
    ledger-unwritable the undo-started line could not be written: nothing is sent

An id with an `undone` line after its `shipped` line is skipped (exit 0). Kill rows, freezes and
pause_72h do not stop an undo: it reduces what is live.

Then one `undo-started: <reason>` line, the adapter's undo() with the lane key, and one outcome
line: `undone: <reason>`, `undo-failed: <code>` or `undo-in-doubt: <code>` (it cannot tell; the
attempt stays open and pages). The undo column holds the vendor ref.

Writes <out>/result.json and a step summary. Exit 0 undone or already undone; 1 refused, failed or
in doubt; 2 a setup error.
"""

import argparse
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT, gh  # noqa: E402
from control import github  # noqa: E402
from control import ship  # noqa: E402
from control import state_commit as sc  # noqa: E402
from lanes import base, registry  # noqa: E402
from lib import cards  # noqa: E402

__all__ = ["REASONS", "RULES", "Undo", "takedown_ids", "main"]

REASONS = ("owner", "takedown")
_SHA = re.compile(r"^[0-9a-f]{40}\Z")

RULES = {
    "invalid-id": "The action id is not a brief id such as B-2026w43-01.",
    "lane-off": "The lane switch is not exactly `true`, so the lane runs nothing, undo included. Open the "
                "lane, run the undo, then shut it again.",
    "not-owner": "Only the login in MKT_OWNER_LOGIN may dispatch an owner undo. Dispatch it yourself.",
    "no-takedown": "A takedown undo needs a takedown row for this id in control/state.json.",
    "state-unreadable": "control/state.json on control-state cannot be read (fail closed).",
    "ledger-unreadable": "control/ledger/actions.md on control-state cannot be read (fail closed).",
    "not-shipped": "control/ledger/actions.md has no shipped line for this id on this lane.",
    "in-doubt": "An earlier undo of this id started and has no outcome line: the revert may have happened. "
                "Check the vendor, then append `undone: owner` or `undo-failed: owner` for this id to "
                "control/ledger/actions.md on control-state.",
    "action-file-missing": "The action file is not at the merge commit the shipped line names.",
    "hash-mismatch": "The action file at the merge commit is not the one whose sha256 the shipped line "
                     "recorded.",
    "invalid-action": "The action file at the merge commit does not parse for this lane.",
    "ledger-unwritable": "The undo-started line could not be written; nothing was sent. Run the undo again.",
    "lane-adapter": "The lane's adapter cannot be loaded; nothing was sent.",
    "failed": "The vendor refused the revert and the adapter reports that nothing changed. Run the undo "
              "again, or revert by hand and append `undone: owner` for this id.",
    "unknown": "The adapter cannot tell whether the revert happened. Check the vendor, then append "
               "`undone: owner` or `undo-failed: owner` for this id to control/ledger/actions.md.",
}


def takedown_ids(state, lane=None):
    """Action ids named by takedown rows of control/state.json (key action_id, or id). With lane,
    only rows that name that lane or no lane (the row format of takedown_dispatch.py)."""
    out = set()
    for row in (state or {}).get("takedowns") or []:
        if isinstance(row, dict):
            if lane is not None and row.get("lane") not in (None, "", lane):
                continue
            for k in ("action_id", "id"):
                v = row.get(k)
                if isinstance(v, str) and cards.BRIEF_ID_RE.match(v):
                    out.add(v)
    return out


class Undo(object):
    def __init__(self, lane, action_id, reason, actor, owner, enabled, key, repo, now=None, run_url="",
                 slug=None):
        self.lane = lane
        self.action_id = action_id
        self.reason = reason
        self.actor = actor
        self.owner = owner
        self.enabled = enabled
        self.key = key
        self.repo = repo
        self.now = now
        self.run_url = run_url
        self.slug = slug
        self.workflow = lane.names["undo_name"]
        self.row = None
        self.out = {"workflow": self.workflow, "lane": lane.id, "action_id": action_id, "reason": reason,
                    "decision": None, "rule": "", "detail": "", "ref": "", "record": None, "page": None,
                    "errors": []}

    def check(self):
        if not cards.BRIEF_ID_RE.match(self.action_id or ""):
            raise ship.Refusal("invalid-id", "the action id is not a brief id")
        if self.enabled != "true":
            raise ship.Refusal("lane-off", "the lane switch is not exactly true")
        if self.reason == "takedown" or not self.by_owner():
            # The takedown dispatch sends the action id only, so a dispatch by anyone but you is
            # a takedown: a takedown row for the id on this lane is its authority.
            state = ship.read_state(self.slug)
            if self.action_id not in takedown_ids(state, self.lane.id):
                if self.reason == "takedown":
                    raise ship.Refusal("no-takedown", "no takedown row names the id")
                raise ship.Refusal("not-owner", "the dispatching login is not MKT_OWNER_LOGIN and no takedown "
                                                "row names the id")
            self.reason = "takedown"
        rows = ship.read_ledger(self.slug)
        if rows is None:
            raise ship.Refusal("ledger-unreadable", "control/ledger/actions.md cannot be read")
        st = ship.action_state([r for r in rows if r["lane"] == self.lane.id], self.action_id)
        if st["shipped"] is None:
            raise ship.Refusal("not-shipped", "no shipped line for the id on this lane")
        self.row = st["shipped"]
        if st["undone"]:
            return False
        if st["undo_open"]:
            raise ship.Refusal("in-doubt", "an earlier undo has a started line and no outcome line")
        merge = self.row["merge commit"]
        raw = ship.blob(self.repo, merge, "actions/%s.json" % self.action_id) if _SHA.match(merge) else None
        if raw is None:
            raise ship.Refusal("action-file-missing", "actions/%s.json is not at the merge commit" % self.action_id)
        if base.sha256_hex(raw) != self.row["action_hash"]:
            raise ship.Refusal("hash-mismatch", "the file's sha256 is not the shipped line's action_hash")
        action, errors = base.parse_action(raw, "actions/%s.json" % self.action_id)
        if action is None or action["lane"] != self.lane.id:
            raise ship.Refusal("invalid-action", "; ".join(errors) or "the file names another lane")
        self.action = action
        return True

    def by_owner(self):
        return bool(self.owner) and (self.actor or "").lower() == self.owner.lower()

    def adapter(self):
        try:
            return self.lane.adapter(self.key)
        except registry.RegistryError as e:
            raise ship.Refusal("lane-adapter", str(e))

    def write(self, outcome, event, undo=""):
        r = self.row
        cols = [ship.iso(self.now or ship.utc_now()), self.action_id, self.lane.id, r["agent"], r["PR"],
                r["merge commit"], r["action_hash"], outcome, undo]
        return ship.append_line(cols, self.workflow, event, self.action_id, self.slug)

    def page(self, rule, outcome):
        o = self.out
        lines = [
            "%s did not complete an undo.%s" % (self.workflow, " Nothing was sent to the vendor."
                                                if o["decision"] == "refused" else ""),
            "",
            "- action: `%s`" % (self.action_id if cards.BRIEF_ID_RE.match(self.action_id or "") else "?"),
            "- lane: `%s`" % self.lane.id,
            "- reason: `%s`" % self.reason,
            "- outcome: `%s`" % outcome,
        ]
        if o["ref"]:
            lines.append("- vendor ref: `%s`" % o["ref"])
        if self.run_url:
            lines.append("- run: %s" % self.run_url)
        lines += ["", "What to do: " + RULES.get(rule, "Read the job log.")]
        label = self.action_id if cards.BRIEF_ID_RE.match(self.action_id or "") else "?"
        marker = "<!-- %s %s %s -->" % (self.workflow, label, rule)
        try:
            o["page"] = ship.open_page(ship.page_title("undo", label, outcome), lines, self.owner, marker, self.slug)
        except (gh.GhError, github.Refused) as e:
            o["errors"].append("the page was not opened (%s)" % e.__class__.__name__)

    def run(self):
        o = self.out
        try:
            if not self.check():
                o["decision"], o["rule"], o["ref"] = "skipped", "already-undone", self.row["undo"]
                return 0
            adapter = self.adapter()
            try:
                self.write("undo-started: " + self.reason, "undo-started")
            except (sc.StateError, gh.GhError) as e:
                raise ship.Refusal("ledger-unwritable", "the undo-started line was not written (%s)"
                                   % e.__class__.__name__)
        except ship.Refusal as r:
            o["decision"], o["rule"], o["detail"] = "refused", r.rule, r.detail
            if self.row is not None:
                try:
                    self.write("undo-refused: " + r.rule, "undo-refused")
                except (sc.StateError, gh.GhError) as e:
                    o["errors"].append("the undo-refused line was not written (%s)" % e.__class__.__name__)
            if not self.by_owner():
                # You watch the run you dispatched; any other dispatch that is refused pages.
                self.page(r.rule, "refused (%s)" % r.rule)
            return 1
        ref = self.row["undo"] if self.row["undo"] not in ("", "none") else ""
        try:
            raw = adapter.undo({"action_id": self.action_id, "ref": ref, "call": self.action["call"],
                                "undo": self.action["undo"]})
        except Exception:  # noqa: BLE001 - the adapter cannot say what happened
            raw = {"status": "unknown", "code": "adapter-exception"}
        result, errs = base.check_result(raw, "undo")
        o["record"], o["ref"], o["rule"] = result["record"], result["ref"] or ref, result["code"]
        if errs:
            o["detail"] = "; ".join(errs)
        if result["status"] == "done":
            o["decision"], outcome = "undone", "undone: " + self.reason
        elif result["status"] == "failed":
            o["decision"], outcome = "undo-failed", "undo-failed: " + result["code"]
        else:
            o["decision"], outcome = "undo-in-doubt", "undo-in-doubt: " + result["code"]
        try:
            self.write(outcome, o["decision"], o["ref"])
        except (sc.StateError, gh.GhError) as e:
            o["errors"].append("the %s line was not written (%s); the undo-started line stands, so a re-run "
                               "refuses (in-doubt)" % (o["decision"], e.__class__.__name__))
        if o["decision"] == "undo-failed":
            self.page("failed", "undo failed")
        elif o["decision"] == "undo-in-doubt":
            self.page("unknown", "undo in doubt")
        if o["decision"] != "undone":
            return 1
        return 2 if o["errors"] else 0

    def report(self, code, out_dir):
        o = self.out
        o["reason"] = self.reason
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
                json.dump(o, f, indent=2, sort_keys=True)
                f.write("\n")
        lines = ["%s: %s %s (%s): %s%s%s" % (self.workflow, self.reason, o["action_id"] if
                                               cards.BRIEF_ID_RE.match(o["action_id"] or "") else "?",
                                               self.lane.id, o["decision"],
                                               (" (%s)" % o["rule"]) if o["rule"] else "",
                                               (", ref %s" % o["ref"]) if o["ref"] else "")]
        lines += ["  error: %s" % e for e in o["errors"]]
        print("\n".join(lines))
        ship._step_summary(lines)
        return code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="undo.py", description="Revert one shipped live action.")
    ap.add_argument("--lane", required=True, help="the lane id, as in policy/lanes.yaml")
    ap.add_argument("--action-id", required=True, help="the action id (a brief id) of a shipped line")
    ap.add_argument("--reason", default="owner", choices=REASONS)
    ap.add_argument("--actor", default=None, help="the dispatching login (default: DISPATCH_ACTOR)")
    ap.add_argument("--repo", default=REPO_ROOT, help="the checkout to read the action file from")
    ap.add_argument("--out", default=None, help="folder for result.json")
    ap.add_argument("--now", default=None, help="ISO time for the ledger lines (tests)")
    args = ap.parse_args(argv)
    try:
        lane = registry.get(args.lane)
    except registry.RegistryError as e:
        print("undo.py: %s" % e, file=sys.stderr)
        return 2
    if not lane.undo:
        print("undo.py: lane %s has undo: no in policy/lanes.yaml" % lane.id, file=sys.stderr)
        return 2
    key = ship.take_key(lane)
    now = ship.parse_time(args.now) if args.now else None
    if args.now and now is None:
        print("undo.py: --now is not an ISO time", file=sys.stderr)
        return 2
    job = Undo(lane, args.action_id.strip(), args.reason,
               (args.actor if args.actor is not None else os.environ.get("DISPATCH_ACTOR", "")).strip(),
               os.environ.get("MKT_OWNER_LOGIN", "").strip(), os.environ.get(lane.enabled_variable, ""), key,
               args.repo, now, ship._run_url())
    return job.report(job.run(), args.out)


if __name__ == "__main__":
    sys.exit(main())
