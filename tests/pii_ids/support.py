"""Shared values for the tests of vendor ids and the PII scan."""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from lib import pii  # noqa: E402


def luhn_id(prefix):
    """prefix plus the one check digit that makes it pass the Luhn check."""
    for d in "0123456789":
        if pii._luhn(prefix + d):
            return prefix + d
    raise AssertionError("no check digit")


# An 18-digit numeric campaign id (the form of a Meta campaign id) and a 19-digit one (TikTok's form),
# each a card number to the PII scan.
CAMPAIGN = luhn_id("12021345678901234")
CAMPAIGN19 = luhn_id("170000000000000000")
assert pii.scan(CAMPAIGN) and pii.scan(CAMPAIGN19), "the fixtures must look like card numbers"
# The card number of the payment provider's documentation: real-looking PII that is never an id here.
CARD = "4111 1111 1111 1111"
