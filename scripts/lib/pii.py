"""PII patterns for result cards, memory and prompts.

Prompts and memory hold pseudonymized ids only. A match here fails the card.
Findings never carry the matched text, only its kind and position, so that the
failure record itself holds no PII.
"""

import re

__all__ = ["scan", "is_clean", "is_id"]

# RFC 2606 reserved domains are allowed so documentation can show examples.
_ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "users.noreply.github.com")

_EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})(?![\w-])")
# +<country><number>, or a North American (xxx) xxx-xxxx / xxx-xxx-xxxx / xxx.xxx.xxxx number.
_PHONE_INTL = re.compile(r"(?<![\w+])\+\d{1,3}[\s.-]?\(?\d{1,4}\)?(?:[\s.-]?\d{2,4}){2,4}(?!\w)")
_PHONE_NA = re.compile(r"(?<![\w(])(?:\(\d{3}\)\s?|\d{3}[.-])\d{3}[.-]\d{4}(?!\w)")
_CARD = re.compile(r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])")
_SSN = re.compile(r"(?<![\w-])(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?![\w-])")
_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?(?![A-Za-z0-9])")
# A vendor id a control script validated before it writes it (lower.py's target: a campaign, ad set
# or card id): letters, digits, dot, dash, colon, underscore, at most 64 characters, no space.
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}\Z")
# Characters that would join an id to its neighbours (an id character, or the + and @ of a phone
# number or an email address).
_JOIN = "A-Za-z0-9._:@+-"


def _luhn(digits):
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _iban_ok(raw):
    s = raw.replace(" ", "")
    if not 15 <= len(s) <= 34:
        return False
    moved = s[4:] + s[:4]
    num = "".join(str(int(c, 36)) for c in moved)
    return int(num) % 97 == 1


def is_id(value):
    """True when value has the form of a vendor id that scan() may be told to skip."""
    return isinstance(value, str) and bool(_ID.match(value))


def _mask_ids(text, ids):
    """text with each whole occurrence of each id replaced by as many x's (same length, so the
    line and column of every other finding stay). Only an id that fails the scan on its own is
    masked (one that passes needs no exemption, and a short one such as 4111 could otherwise hide
    the card it is part of). Whole: the character before is not one that joins (id characters,
    + and @) and the character after is not either, except a trailing . or : that ends a sentence
    or a label. An id that is part of a longer token is never skipped."""
    for value in sorted(set(i for i in ids if is_id(i) and scan(i)), key=len, reverse=True):
        pattern = r"(?<![%s])%s(?=\Z|[^%s]|[.:](?:\Z|[^%s]))" % (_JOIN, re.escape(value), _JOIN, _JOIN)
        text = re.sub(pattern, lambda m: "x" * len(m.group(0)), text)
    return text


def scan(text, ids=()):
    """Return a list of findings: dicts with kind, line and column. No matched text.

    ids: vendor ids (is_id) the calling control script validated and must write verbatim, such
    as the campaign a guardrail pauses; a numeric campaign id is a card number to the Luhn check
    about one time in ten. Each whole occurrence is skipped; everything around it is scanned.
    Never pass text a person or a model wrote: only ids a control script checked itself."""
    findings = []
    if ids:
        text = _mask_ids(text, ids)

    def add(kind, m):
        line = text.count("\n", 0, m.start()) + 1
        col = m.start() - (text.rfind("\n", 0, m.start()) + 1) + 1
        findings.append({"kind": kind, "line": line, "column": col})

    for m in _EMAIL.finditer(text):
        domain = m.group(1).lower()
        if any(domain == d or domain.endswith("." + d) for d in _ALLOWED_EMAIL_DOMAINS):
            continue
        add("email", m)
    for m in _PHONE_INTL.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if 8 <= len(digits) <= 15:
            add("phone", m)
    for m in _PHONE_NA.finditer(text):
        add("phone", m)
    for m in _CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits) and len(set(digits)) > 1:
            add("card_number", m)
    for m in _SSN.finditer(text):
        add("ssn", m)
    for m in _IBAN.finditer(text):
        if _iban_ok(m.group(0)):
            add("iban", m)
    findings.sort(key=lambda f: (f["line"], f["column"]))
    return findings


def is_clean(text, ids=()):
    return not scan(text, ids)
