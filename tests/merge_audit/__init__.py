"""The merge audit (docs/CONTRACTS.md sections 11, 16.1 and 16.2; COMPAT.md rows D70 and D71): after a
pull request merged into main, one `page` issue per rule that fires: a machine-account pull request
merged without your submitted approval on the merged head (rule 1, never for your own pull
requests), a merge by the machine account (rule 2) and a review by it that approves or requests
changes (rule 3), both on every pull request, yours included; the cannot-run page while
MKT_BOT_LOGIN is unset. Incidents of 2026-10-19: a machine-account pull request merged through the
bypass with no review (D70); your own pull request approved and merged by the machine account (D71)."""
