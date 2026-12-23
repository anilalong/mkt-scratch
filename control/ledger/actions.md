# Actions ledger

Append-only, written with the `mkt-control` token (docs/CONTRACTS.md section 22.6). From Phase 4 the `ship-<slug>` and `undo-<slug>` jobs write the lines of each live action: `started`, then `shipped`, `failed: <code>` or `in-doubt: <code>`; `refused: <rule>`; `undo-started: <reason>`, then `undone: <reason>`, `undo-failed: <code>` or `undo-in-doubt: <code>`; `undo-refused: <rule>`. `lower.py --ledger` adds budget_controller's lower-only lines (action id `lower-<hex>`). An attempt left open (`started` or `in-doubt` with no outcome after it) is closed only by you, after checking the vendor: append `shipped` with the vendor id in the undo column, or `failed: owner`. Empty until the first lane opens.

| time (UTC) | action id | lane | agent | PR | merge commit | action_hash | outcome | undo |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
