"""Run dates: the date and time a run names its branches, cards and plan week by.

The zone is the IANA name in the environment variable MKT_TZ (for example
Europe/Berlin), so a 06:17 local routine sees its own local date. Unset or empty
means UTC. Audit lines (ledger/audit/<date>/) and inputs/untrusted/<date>/ folders
stay UTC. See docs/CONTRACTS.md section 1.
"""

import datetime
import os
import re

__all__ = ["ZoneError", "zone", "zone_name", "now", "today"]

_NAME = re.compile(r"^[A-Za-z0-9_+./-]{1,64}$")


class ZoneError(ValueError):
    """MKT_TZ names no known time zone."""


def zone_name(env=None):
    env = os.environ if env is None else env
    return (env.get("MKT_TZ") or "").strip() or "UTC"


def zone(env=None):
    """The tzinfo for MKT_TZ (UTC when unset). Raises ZoneError for an unknown name."""
    name = zone_name(env)
    if name.upper() in ("UTC", "ETC/UTC", "Z"):
        return datetime.timezone.utc
    if not _NAME.match(name) or ".." in name or name.startswith("/"):
        raise ZoneError("MKT_TZ is not an IANA time zone name such as Europe/Berlin")
    try:
        from zoneinfo import ZoneInfo
    except ImportError:  # Python older than 3.9
        raise ZoneError("MKT_TZ needs Python 3.9 or later (zoneinfo)")
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - ZoneInfoNotFoundError, ValueError, OSError
        raise ZoneError("MKT_TZ=%s is not a known IANA time zone" % name)


def now(env=None):
    """The current time in the run zone (aware datetime)."""
    return datetime.datetime.now(zone(env))


def today(env=None):
    """Today's date in the run zone."""
    return now(env).date()
