"""The lane dryrun:noop: an adapter that makes no network call (docs/CONTRACTS.md section 22).

It exists for the Phase 4 drills (hash, age and kill refusals; undo; the ship and undo jobs end
to end) before any real vendor lane is opened. do() and undo() return what they would do; they
send nothing anywhere, read no file and hold no key. It imports nothing that can reach a host.

Call (the "call" object of actions/<brief_id>.json):

    {"op": "create", "target": "hero-banner", "payload": {"headline": "One click export"},
     "simulate": "ok"}

    op        create, update or delete
    target    a lowercase slug, at most 64 characters: the thing the action would change
    payload   at most 20 fields; a field name is a lowercase slug, a value is text (at most 500
              characters), a number or true/false; optional, default {}
    simulate  ok (default), fail (do() returns failed: nothing happened) or unknown (do()
              cannot tell; the attempt stays open): for the failure drills

Undo object (optional "undo" of the action file): {"simulate": "ok" | "fail"}.

do() returns ref "noop-<16 hex>", the first 16 hex characters of the sha256 of the canonical
call, and a record {"would": op, "target": target, "fields": [field names], "key_present": bool}.
key_present says whether the lane's key variable reached the job; the value is never read
into the record.

The lower-only protocol (lanes.base; scripts/control/lower.py): the drill lane of the Budget
Controller's pause and reduce, and of the heartbeat's lower job. It declares CONDITIONAL_LOWER,
needs no key (LOWER_KEY_REQUIRED False) and performs nothing: pause() and lower() return what
they would do with performed false, so lower.py never reads the cap back. read_cap() returns
the drill's stand-in for the vendor's cap, `cap` (lower.py --current); None means no readable
cap, and lower.py refuses a lower it cannot prove.
"""

import re

from lanes import base

__all__ = ["DryrunNoop", "ADAPTER", "OPS", "SIMULATE"]

OPS = ("create", "update", "delete")
SIMULATE = ("ok", "fail", "unknown")
UNDO_SIMULATE = ("ok", "fail")
CALL_KEYS = ("op", "target", "payload", "simulate")
MAX_FIELDS = 20
MAX_TEXT = 500
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\Z")
_FIELD = re.compile(r"^[a-z][a-z0-9_]{0,39}\Z")
_REF = re.compile(r"^noop-[0-9a-f]{16}\Z")


class DryrunNoop(base.Adapter):
    LANE = "dryrun:noop"
    UNDO = True
    CONDITIONAL_LOWER = True
    LOWER_KEY_REQUIRED = False

    def __init__(self, key=None, cap=None):
        base.Adapter.__init__(self, key)
        # The drill's stand-in for the vendor's current cap (lower.py --current); None: unreadable.
        self._cap = cap

    def validate(self, call):
        if not isinstance(call, dict):
            return ["call must be a JSON object"]
        errors = []
        extra = [k for k in call if k not in CALL_KEYS]
        if extra:
            errors.append("call has unknown keys (%d); allowed: %s" % (len(extra), ", ".join(CALL_KEYS)))
        if call.get("op") not in OPS:
            errors.append("call.op must be one of %s" % ", ".join(OPS))
        target = call.get("target")
        if not (isinstance(target, str) and _SLUG.match(target)):
            errors.append("call.target must be a lowercase slug of at most 64 characters")
        payload = call.get("payload", {})
        if not isinstance(payload, dict):
            errors.append("call.payload must be a JSON object")
        else:
            if len(payload) > MAX_FIELDS:
                errors.append("call.payload has more than %d fields" % MAX_FIELDS)
            for k, v in payload.items():
                if not _FIELD.match(k):
                    errors.append("a call.payload field name is not a lowercase slug")
                    break
            for v in payload.values():
                if isinstance(v, bool) or isinstance(v, (int, float)):
                    continue
                if not isinstance(v, str) or len(v) > MAX_TEXT:
                    errors.append("a call.payload value is not text of at most %d characters, "
                                  "a number or true/false" % MAX_TEXT)
                    break
        if call.get("simulate", "ok") not in SIMULATE:
            errors.append("call.simulate must be one of %s" % ", ".join(SIMULATE))
        return errors

    def validate_undo(self, spec):
        if spec is None:
            return []
        if not isinstance(spec, dict):
            return ["undo must be a JSON object"]
        errors = []
        if [k for k in spec if k != "simulate"]:
            errors.append("undo has unknown keys; allowed: simulate")
        if spec.get("simulate", "ok") not in UNDO_SIMULATE:
            errors.append("undo.simulate must be one of %s" % ", ".join(UNDO_SIMULATE))
        return errors

    def do(self, call):
        mode = call.get("simulate", "ok")
        record = {"would": call.get("op"), "target": call.get("target"),
                  "fields": sorted((call.get("payload") or {}).keys()), "key_present": self.has_key,
                  "network": False}
        if mode == "fail":
            return {"status": "failed", "ref": "", "code": "simulated-failure", "record": record}
        if mode == "unknown":
            return {"status": "unknown", "ref": "", "code": "simulated-unknown", "record": record}
        ref = "noop-" + base.sha256_hex(base.canonical(call))[:16]
        return {"status": "done", "ref": ref, "code": "", "record": record}

    def undo(self, result):
        ref = (result or {}).get("ref") or ""
        spec = (result or {}).get("undo") or {}
        record = {"would": "revert", "ref": ref, "key_present": self.has_key, "network": False}
        if not _REF.match(ref):
            return {"status": "failed", "ref": ref if base.REF_RE.match(ref) else "", "code": "unknown-ref",
                    "record": record}
        if spec.get("simulate") == "fail":
            return {"status": "failed", "ref": ref, "code": "simulated-failure", "record": record}
        return {"status": "done", "ref": ref, "code": "", "record": record}


    # -- the lower-only protocol: records only, nothing performed

    def read_cap(self, target):
        return self._cap

    def pause(self, target):
        return {"performed": False, "would": "pause %s" % target}

    def lower(self, target, value=None, expected=None):
        return {"performed": False, "would": "lower %s from %s to %s" % (target, expected, value)}


ADAPTER = DryrunNoop
