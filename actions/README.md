# Prepared actions

One file per prepared live action: `actions/<brief_id>.json`, written by the doer that owns the brief, on its `claude/` branch, in the same pull request as its result card `cards/<brief_id>.md`. A doer never performs the action. From Phase 4, when the file names a lane in `policy/lanes.yaml`, the lane's `ship-<slug>` workflow performs it once after you merge the pull request. Rules: [CONTRACTS.md](../docs/CONTRACTS.md) section 22.

## The file

```json
{
  "lane": "dryrun:noop",
  "brief_id": "B-2026w43-01",
  "agent": "positioning_messaging_specialist",
  "call": {"op": "create", "target": "hero-banner", "payload": {"headline": "One click export"}},
  "undo": {"simulate": "ok"}
}
```

| Key | Required | Rule |
| --- | --- | --- |
| `lane` | yes | A lane id of `policy/lanes.yaml`: `<tool slug>:<scope slug>`, lowercase words joined by `-` |
| `brief_id` | yes | The brief id; the file name is `actions/<brief_id>.json` |
| `agent` | yes | The brief's owner, the card's `agent`, and one of the lane's `agents` |
| `call` | yes | A JSON object in the lane adapter's format (below) |
| `undo` | no | A JSON object in the lane adapter's undo format |

No other key. One JSON object, UTF-8, at most 64 KB, no duplicate key, no `NaN`. No name, email, phone number or card number anywhere: the ship job runs the PII scan and refuses a hit.

## The hash

The canonical bytes are the file's bytes, exactly as committed. The card's `action_hash` is the sha256 of those bytes:

```bash
scripts/card.sh hash B-2026w43-01
```

`scripts/card.sh validate` checks it on the branch, and `ship-<slug>` checks it again at the merge commit. Any change to the file after the card was written, by an agent or by you, makes the hash differ: the ship job refuses with `hash-mismatch`. Fix the card in the same pull request, then approve the final head.

## What ships

`ship-<slug>` acts only on a file the merge commit adds. Changing or removing a file on `main` ships nothing, and a revert ships nothing. An action id ships at most once: an undo does not make it shippable again; prepare a new brief instead. A T2 action ships only when your newest review before the merge approves the merged head at most 72 hours before the merge, the card says tier `T2` and status `done`, and no kill row, freeze or 72-hour pause covers it. A `T3` card's file never ships: you perform a T3 action by hand.

## Lane formats

### dryrun:noop

The drill lane. Its adapter, `scripts/lanes/dryrun_noop.py`, makes no network call: it returns what it would do, and the job records that in its result file.

| Key of `call` | Rule |
| --- | --- |
| `op` | `create`, `update` or `delete` |
| `target` | A lowercase slug, at most 64 characters |
| `payload` | Optional. At most 20 fields; a field name is a lowercase slug; a value is text of at most 500 characters, a number, or true or false |
| `simulate` | Optional. `ok` (default); `fail`: the call fails and nothing happened; `unknown`: the job cannot tell, the attempt stays open (drills) |

`undo`: optional, `{"simulate": "ok" | "fail"}`.

A real lane documents its own format here when `scripts/new_lane.sh` adds it.
