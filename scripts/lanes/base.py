"""The lane adapter interface and the action file (docs/CONTRACTS.md section 22).

An adapter performs one kind of live action on one vendor. It is plain code: it reads no
GitHub data, no git, no control-state and no environment. scripts/control/ship.py and
undo.py run every check first and then call it, once.

    class MyLane(base.Adapter):
        LANE = "reddit:wl"          # the lane id in policy/lanes.yaml
        UNDO = True                 # undo() is implemented
        def validate(self, call): ...   -> list of error strings, empty when valid
        def do(self, call): ...         -> {"status", "ref", "code", "record"}
        def undo(self, result): ...     -> {"status", "ref", "code", "record"}
    ADAPTER = MyLane

Rules every adapter keeps:

- The key. The framework reads the lane's key variable (named in policy/lanes.yaml) and
  passes its value to the constructor as `key`; the adapter never reads os.environ, so it
  can hold no other secret. ship.py removes the variable from its own environment first,
  so no child process (git, gh) inherits it.
- validate(call) and validate_undo(spec) return a list of errors. An error names a field and
  a rule, never a value from the call.
- do(call) performs the action once. undo(result) reverts it. Each returns a result:
    status  "done": it happened. "failed": the adapter is sure nothing changed at the vendor
            (for example the vendor refused the request before writing). "unknown": it cannot
            tell; the attempt stays open and a re-run refuses until you resolve it.
    ref     the vendor's id of what do() created, the input of undo(); "" when there is none
            (`REF_RE`; it goes into the undo column of control/ledger/actions.md)
    code    a short error code for failed and unknown (`CODE_RE`)
    record  a small JSON object saying what was done or would be done (ids, counts, field
            names; no secret, no personal data); it goes to the job's result file
  An exception from do() or undo() counts as "unknown".

The lower-only protocol (the Budget Controller's pause and reduce, scripts/control/lower.py; the
one interface, settled here). A spend lane's adapter, constructed with the lane's spend-scope
key (a vendor key limited to pause and reduce), implements three methods and declares
CONDITIONAL_LOWER = True:

        CONDITIONAL_LOWER = True
        def read_cap(self, target): ...           -> the current cap (number or numeric text) or None
        def pause(self, target): ...              -> {"performed": bool, "would": text}
        def lower(self, target, value, expected): ...
                                                  -> {"performed": bool, "would": text} or
                                                     {"performed": False, "conflict": True}

  lower() is a conditional write: it sets the cap to `value` only while the vendor's cap is
  still `expected` (the number read_cap returned), through an ETag or version precondition or
  a decrease-only endpoint; when the cap moved it changes nothing and returns conflict. A read
  followed by a plain absolute write could raise a cap that someone lowered in between, so
  lower.py refuses an adapter that does not declare CONDITIONAL_LOWER before it reads anything.
  lower.py calls nothing else on a lower adapter: never do(), undo(), a resume or a raise.
  LOWER_KEY_REQUIRED (default True) says the adapter needs the spend-scope key; the drill lane
  dryrun:noop needs none. check_lower_adapter(cls, lane) lists what a class lacks;
  check_lower_result(res) normalises what pause() and lower() return. The base raises
  Unsupported from all three methods, so a lane without the protocol never lowers.

The action file actions/<brief_id>.json is the framework's, not the adapter's:

    {"lane": "dryrun:noop", "brief_id": "B-2026w43-01", "agent": "positioning_messaging_specialist",
     "call": {...adapter-specific...}, "undo": {...adapter-specific, optional...}}

Its canonical bytes are the file's bytes: the card's action_hash is the sha256 of the file.
parse_action() checks the shape; the lane's adapter checks call and undo.
"""

import hashlib
import json
import re

from lib import cards

__all__ = [
    "Adapter", "LaneError", "Unsupported", "parse_action", "check_result", "sha256_hex", "canonical",
    "ACTION_KEYS", "ACTION_OPTIONAL", "MAX_ACTION_BYTES", "LANE_ID_RE", "AGENT_RE", "REF_RE", "CODE_RE",
    "STATUSES", "MAX_RECORD_BYTES", "LOWER_METHODS", "MAX_WOULD", "check_lower_adapter", "check_lower_result",
]

ACTION_KEYS = ("lane", "brief_id", "agent", "call")
ACTION_OPTIONAL = ("undo",)
MAX_ACTION_BYTES = 64 * 1024
MAX_RECORD_BYTES = 4096
STATUSES = ("done", "failed", "unknown")

# <tool slug>:<scope slug> (docs/CONTRACTS.md section 19). The slugs are lowercase words
# joined by single hyphens, so a lane id maps to one workflow slug (":" becomes "-").
LANE_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*:[a-z0-9]+(?:-[a-z0-9]+)*\Z")
AGENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z")
REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
CODE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}\Z")
# The lower-only protocol: the only methods lower.py ever calls on an adapter.
LOWER_METHODS = ("read_cap", "pause", "lower")
MAX_WOULD = 200


class LaneError(Exception):
    """An adapter or registry error."""


class Unsupported(LaneError):
    """The adapter does not implement this operation (undo on a lane with undo: no, lower)."""


class Adapter(object):
    """Base class of a lane adapter. See the module docstring for the contract."""

    LANE = ""
    UNDO = False
    # The lower-only protocol (module docstring): a spend lane's adapter sets CONDITIONAL_LOWER to
    # True and implements read_cap, pause and a conditional lower.
    CONDITIONAL_LOWER = False
    LOWER_KEY_REQUIRED = True

    def __init__(self, key=None):
        # The value of the lane's key variable, or None when the variable was unset or empty.
        self._key = key or None

    @property
    def has_key(self):
        return self._key is not None

    def validate(self, call):
        raise NotImplementedError

    def validate_undo(self, spec):
        """Errors in the action file's optional undo object. None is always valid."""
        if spec is None:
            return []
        if not isinstance(spec, dict):
            return ["undo must be a JSON object"]
        return []

    def do(self, call):
        raise NotImplementedError

    def undo(self, result):
        """result: {"action_id", "ref", "call", "undo"} rebuilt from the ledger row and the action file."""
        raise Unsupported("this lane has no undo")

    def read_cap(self, target):
        raise Unsupported("this lane has no lower-only operation")

    def pause(self, target):
        raise Unsupported("this lane has no lower-only operation")

    def lower(self, target, value=None, expected=None):
        """A conditional write: the cap becomes value only while it is still expected."""
        raise Unsupported("this lane has no lower-only operation")


def check_lower_adapter(cls, lane):
    """Errors when cls cannot serve lane through the lower-only protocol; empty when it can.

    A lower adapter is a class derived from Adapter whose LANE is the lane, that declares
    CONDITIONAL_LOWER = True (the class attribute itself, exactly True) and overrides read_cap,
    pause and lower."""
    if not (isinstance(cls, type) and issubclass(cls, Adapter)):
        return ["the lower adapter is not a class derived from lanes.base.Adapter"]
    errors = []
    if cls.LANE != lane:
        errors.append("the lower adapter serves another lane")
    if getattr(cls, "CONDITIONAL_LOWER", False) is not True:
        errors.append("the lower adapter does not declare CONDITIONAL_LOWER: a read and a plain write could raise "
                      "a cap that changed in between")
    for name in LOWER_METHODS:
        if getattr(cls, name, None) is getattr(Adapter, name):
            errors.append("the lower adapter does not implement %s()" % name)
    return errors


def check_lower_result(res):
    """{"performed": True | False | None, "conflict": bool, "would": text} from what pause() or
    lower() returned. performed is None (cannot tell) unless the adapter said exactly true or
    false, so a malformed result is read back like a performed one, never trusted as a no-op.
    `would` is cut to MAX_WOULD characters of one line; extra keys are dropped, so no vendor
    text reaches a record."""
    res = res if isinstance(res, dict) else {}
    performed = res.get("performed")
    would = " ".join(str(res.get("would") or "").split())[:MAX_WOULD]
    return {"performed": performed if isinstance(performed, bool) else None,
            "conflict": res.get("conflict") is True, "would": would}


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    """Sorted, compact JSON bytes of a value: what an adapter hashes to make a stable ref."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key")
        out[k] = v
    return out


def _no_constants(name):
    raise ValueError("NaN and Infinity are not JSON")


def parse_action(raw, path=None):
    """(action, errors) for the bytes of an action file. action is None when errors is not empty.

    path: the file's repository path (actions/<brief_id>.json); its name must be the brief id.
    Errors name fields and rules only, never a value from the file.
    """
    if not isinstance(raw, (bytes, bytearray)):
        return None, ["the action file is not bytes"]
    if len(raw) > MAX_ACTION_BYTES:
        return None, ["the action file is larger than %d bytes" % MAX_ACTION_BYTES]
    try:
        text = bytes(raw).decode("utf-8")
    except UnicodeDecodeError:
        return None, ["the action file is not UTF-8"]
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constants)
    except ValueError:
        return None, ["the action file is not one JSON object without duplicate keys"]
    if not isinstance(data, dict):
        return None, ["the action file is not a JSON object"]
    errors = []
    extra = sorted(k for k in data if k not in ACTION_KEYS + ACTION_OPTIONAL)
    if extra:
        errors.append("unknown keys (%d); allowed: %s" % (len(extra), ", ".join(ACTION_KEYS + ACTION_OPTIONAL)))
    for k in ACTION_KEYS:
        if k not in data:
            errors.append("%s is missing" % k)
    lane = data.get("lane")
    if "lane" in data and not (isinstance(lane, str) and LANE_ID_RE.match(lane)):
        errors.append("lane is not a lane id (<tool slug>:<scope slug>)")
    bid = data.get("brief_id")
    if "brief_id" in data and not (isinstance(bid, str) and cards.BRIEF_ID_RE.match(bid)):
        errors.append("brief_id is not a brief id (B-<year>w<week>-<nn>)")
    if path is not None and isinstance(bid, str) and path != "actions/%s.json" % bid:
        errors.append("the file name is not actions/<brief_id>.json for its brief_id")
    agent = data.get("agent")
    if "agent" in data and not (isinstance(agent, str) and AGENT_RE.match(agent)):
        errors.append("agent is not an agent id")
    if "call" in data and not isinstance(data.get("call"), dict):
        errors.append("call must be a JSON object")
    if "undo" in data and not isinstance(data.get("undo"), dict):
        errors.append("undo must be a JSON object when present")
    if errors:
        return None, errors
    return {"lane": lane, "brief_id": bid, "agent": agent, "call": data["call"], "undo": data.get("undo")}, []


def check_result(result, op="do"):
    """(normalized, errors) for what do() or undo() returned. A non-dict counts as unknown."""
    if not isinstance(result, dict):
        return {"status": "unknown", "ref": "", "code": "bad-result", "record": {}}, \
            ["%s() returned no result object" % op]
    errors = []
    status = result.get("status")
    if status not in STATUSES:
        errors.append("%s() returned an unknown status" % op)
        status = "unknown"
    ref = result.get("ref") or ""
    if not isinstance(ref, str) or (ref and not REF_RE.match(ref)):
        errors.append("%s() returned a ref that is not a short id" % op)
        ref = ""
    code = result.get("code") or ""
    if not isinstance(code, str) or (code and not CODE_RE.match(code)):
        errors.append("%s() returned a code that is not a short slug" % op)
        code = "bad-code"
    if status != "done" and not code:
        code = "no-code"
    record = result.get("record") or {}
    try:
        size = len(canonical(record))
    except (TypeError, ValueError):
        size = None
    if not isinstance(record, dict) or size is None or size > MAX_RECORD_BYTES:
        errors.append("%s() returned a record that is not a small JSON object" % op)
        record = {}
    if errors and status == "done":
        # A done result that breaks the format cannot be trusted for undo: keep it open.
        status = "unknown"
        code = code or "bad-result"
    return {"status": status, "ref": ref, "code": code, "record": record}, errors
