"""Regression tests of review finding L2: when the heartbeat's check job planned a pause and the
`lower` job did not end in success (for example the App token could not be minted in an empty
lane-<slug> before lower.py ran), the no-model job `lower-failed` opens one page that lists the
planned pauses to pause by hand (docs/CONTRACTS.md 16.1, 23.10, 24.5)."""
