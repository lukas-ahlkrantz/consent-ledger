"""Timezone-aware timestamp parsing and comparison."""

import re
from datetime import datetime, timedelta, timezone

from consent_ledger.errors import FormatError

_TS_RE = re.compile(
    r"^(?P<year>[0-9]{4})-(?P<month>[0-9]{2})-(?P<day>[0-9]{2})"
    r"T(?P<hour>[0-9]{2}):(?P<minute>[0-9]{2}):(?P<second>[0-9]{2})"
    r"(?P<frac>\.[0-9]{1,6})?"
    r"(?P<tz>Z|[+-][0-9]{2}:[0-9]{2})\Z",
    re.ASCII,
)

_UTC_MIN = datetime(1, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
_UTC_MAX = datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)


def _as_utc(instant, field_name):
    try:
        utc_instant = instant.astimezone(timezone.utc)
    except (OverflowError, OSError, ValueError):
        raise FormatError("%s is outside the supported UTC range" % field_name)
    if utc_instant < _UTC_MIN or utc_instant > _UTC_MAX:
        raise FormatError("%s is outside the supported UTC range" % field_name)
    return utc_instant


def parse_timestamp(value, field_name="timestamp"):
    """Parse a strict timestamp that must include a timezone.

    Accepted forms:
    - YYYY-MM-DDTHH:MM:SSZ
    - YYYY-MM-DDTHH:MM:SS±HH:MM
    - the same with 1 to 6 fractional-second digits

    Only ASCII digits are accepted, and the whole string must match.
    The UTC equivalent must fall inside the supported datetime range.
    """
    if not isinstance(value, str):
        raise FormatError("%s must be a string" % field_name)
    match = _TS_RE.fullmatch(value)
    if match is None:
        raise FormatError(
            "%s must include a timezone and use YYYY-MM-DDTHH:MM:SSZ or "
            "YYYY-MM-DDTHH:MM:SS±HH:MM" % field_name
        )

    year = int(match.group("year"))
    month = int(match.group("month"))
    day = int(match.group("day"))
    hour = int(match.group("hour"))
    minute = int(match.group("minute"))
    second = int(match.group("second"))
    frac = match.group("frac")
    tz_text = match.group("tz")

    micro = 0
    if frac is not None:
        digits = frac[1:]
        micro = int(digits.ljust(6, "0"))

    if tz_text == "Z":
        tzinfo = timezone.utc
    else:
        sign = 1 if tz_text[0] == "+" else -1
        off_hour = int(tz_text[1:3])
        off_minute = int(tz_text[4:6])
        if off_hour > 14 or off_minute > 59 or (off_hour == 14 and off_minute != 0):
            raise FormatError("%s has an invalid timezone offset" % field_name)
        tzinfo = timezone(sign * timedelta(hours=off_hour, minutes=off_minute))

    try:
        instant = datetime(year, month, day, hour, minute, second, micro, tzinfo=tzinfo)
    except ValueError:
        raise FormatError("%s is not a valid calendar time" % field_name)

    if instant.tzinfo is None or instant.utcoffset() is None:
        raise FormatError("%s must include a timezone" % field_name)
    _as_utc(instant, field_name)
    return instant


def compare_instants(left, right):
    """Compare two aware datetimes as real instants."""
    if left.tzinfo is None or left.utcoffset() is None:
        raise FormatError("timestamp must include a timezone")
    if right.tzinfo is None or right.utcoffset() is None:
        raise FormatError("timestamp must include a timezone")
    left_utc = _as_utc(left, "timestamp")
    right_utc = _as_utc(right, "timestamp")
    if left_utc < right_utc:
        return -1
    if left_utc > right_utc:
        return 1
    return 0
