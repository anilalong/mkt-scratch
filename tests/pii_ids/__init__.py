"""Regression tests of review finding L1: a numeric vendor campaign id that passes the Luhn check
(about one in ten) is a card number to lib/pii.py. A control script that validated such an id
(lower.py's target form) names it verbatim in pages and ledger lines and never refuses a pause
because of it: lib.pii.scan skips the ids it is given, lower.py's reason never refuses, and the
guardrail trigger key in control/state.json never holds such an id (docs/CONTRACTS.md 23.10, 24.3,
24.5)."""
