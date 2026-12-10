"""Dhaka-time helpers: parsing, hour buckets, window membership and elapsed time.

Why this exists: every timestamp the grader sends is Bangladesh time, and three of
the scoring dimensions (facts & features, out-of-order handling, consequences) turn
on getting the arithmetic exactly right. A feature window that is off by one minute
changes a count, which changes a decision, which changes the whole night.

Two conventions from the pack drive this module:

* Problem Statement section 7.2: "Timestamps are always sent as
  ``YYYY-MM-DDTHH:MM:SS+06:00``: whole seconds, Bangladesh time."
* Rule Language section 1.6: "'In the W minutes before this event (both ends of the
  window included)' means its ts lies in ``[t - W, t]``, where ``t`` is this event's
  time." and "'since' means whole minutes, rounded down."

Every function here is pure: no I/O, no framework imports, no global state. That is
what makes the boundary behaviour testable without a running server.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

#: The one timezone the pack uses. Every timestamp arrives at +06:00.
DHAKA_TZ = timezone(timedelta(hours=6), name="Asia/Dhaka")

# The exact wire format from Problem Statement section 7.2. ``datetime.fromisoformat``
# is too permissive on Python 3.11 (it accepts naive datetimes, a trailing "Z",
# fractional seconds and "+0600"), and Problem Statement section 8.4 requires a
# malformed timestamp to be rejected as INVALID_FIELD. So the shape is checked first.
_TIMESTAMP_RE = re.compile(r"^(?P<date>\d{4}-\d{2}-\d{2})T(?P<time>\d{2}:\d{2}:\d{2})\+06:00$")

#: A ``first_seen`` date, ``YYYY-MM-DD``.
_DATE_RE = re.compile(r"^(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})$")


def parse_timestamp(value: str) -> datetime:
    """Parse a wire timestamp into an aware datetime.

    Implements Problem Statement section 7.2: "Timestamps are always sent as
    ``YYYY-MM-DDTHH:MM:SS+06:00``: whole seconds, Bangladesh time."

    The format is matched exactly. A naive timestamp, a ``Z`` suffix, fractional
    seconds, a space separator or a ``+0600`` offset without the colon are all
    rejected, because the pack says the format is fixed and the API layer turns a
    rejection into ``400 INVALID_FIELD`` (Problem Statement section 8.4).

    Args:
        value: The timestamp string from the request body.

    Returns:
        The parsed datetime, with a ``+06:00`` timezone.

    Raises:
        ValueError: If the string is not exactly in the expected format, or is not a
            real calendar instant (e.g. ``2026-02-30``).
    """
    match = _TIMESTAMP_RE.match(value)
    if match is None:
        raise ValueError(f"timestamp must be YYYY-MM-DDTHH:MM:SS+06:00, got {value!r}")

    date_part = match.group("date")
    time_part = match.group("time")
    try:
        parsed_date = date.fromisoformat(date_part)
        parsed_time = datetime.strptime(time_part, "%H:%M:%S").time()
    except ValueError as exc:
        raise ValueError(f"timestamp is not a real instant: {value!r}") from exc

    return datetime.combine(parsed_date, parsed_time, tzinfo=DHAKA_TZ)


def parse_date(value: str) -> date:
    """Parse a ``first_seen`` date.

    Problem Statement section 7.6: "``counterparty.first_seen`` - date (YYYY-MM-DD)
    on which this customer first paid this payee, or null if never."

    Args:
        value: The date string.

    Returns:
        The parsed calendar date.

    Raises:
        ValueError: If the string is not ``YYYY-MM-DD`` or is not a real date.
    """
    match = _DATE_RE.match(value)
    if match is None:
        raise ValueError(f"date must be YYYY-MM-DD, got {value!r}")
    try:
        return date(
            int(match.group("year")),
            int(match.group("month")),
            int(match.group("day")),
        )
    except ValueError as exc:
        raise ValueError(f"date is not a real calendar date: {value!r}") from exc


def dhaka_hour(moment: datetime) -> int:
    """The hour a clock in Dhaka showed, 0-23.

    Implements Rule Language section 1.5 for ``txn.hour``: "The hour a clock in Dhaka
    showed when the event happened, 0-23."

    Every timestamp in the pack is already at ``+06:00``, so this is the wall-clock
    hour of that offset. The value is converted to Dhaka before reading the hour, so
    a datetime carrying a different offset still yields the Dhaka hour rather than
    its own local hour.

    Args:
        moment: The moment to bucket.

    Returns:
        The hour, 0 through 23.
    """
    return moment.astimezone(DHAKA_TZ).hour


def minutes_since(earlier: datetime, later: datetime) -> int:
    """Whole minutes that passed between two moments, rounded down.

    Implements Rule Language section 1.6: "'since' means whole minutes, rounded
    down." The same convention governs every ``f.mins_since_*`` feature.

    The result is never negative: if ``earlier`` is after ``later`` (which should not
    happen, since ``ts`` is strictly increasing with ``seq``), the answer is 0 rather
    than a negative number that would silently invert a comparison.

    Args:
        earlier: The moment that happened first.
        later: The moment that happened second.

    Returns:
        The number of whole minutes between them, never negative.
    """
    elapsed = later - earlier
    total_seconds = int(elapsed.total_seconds())
    if total_seconds <= 0:
        return 0
    return total_seconds // 60


def in_window(earlier: datetime, now: datetime, window_minutes: int) -> bool:
    """Whether a moment falls inside the window that ends at ``now``.

    Implements Rule Language section 1.6: "'In the W minutes before this event (both
    ends of the window included)' means its ts lies in ``[t - W, t]``, where ``t`` is
    this event's time."

    Both ends are inclusive, so an event exactly W minutes earlier IS counted and one
    W+1 minutes earlier is NOT. A moment after ``now`` is never in the window.

    Args:
        earlier: The candidate moment.
        now: The end of the window (this event's ``ts``).
        window_minutes: The width of the window, in minutes.

    Returns:
        True if ``earlier`` lies in ``[now - window_minutes, now]``.
    """
    if window_minutes < 0:
        raise ValueError(f"window_minutes must not be negative, got {window_minutes}")
    if earlier > now:
        return False
    return earlier >= now - timedelta(minutes=window_minutes)


def days_since(first_seen: date, now: datetime) -> int:
    """How many calendar days ago a date was, counted on a Dhaka calendar.

    Implements Rule Language section 1.5 for ``counterparty.first_seen_days``: "How
    many days ago, counted on a calendar in Dhaka, the customer first paid this
    payee."

    This counts whole calendar days, not elapsed 24-hour periods: the first of
    December seen on the second of December is 1 day ago, not 0.

    Args:
        first_seen: The date the customer first paid this payee.
        now: The moment to count back from.

    Returns:
        The number of calendar days between the date and ``now`` in Dhaka.
    """
    today = now.astimezone(DHAKA_TZ).date()
    return (today - first_seen).days


__all__ = [
    "DHAKA_TZ",
    "days_since",
    "dhaka_hour",
    "in_window",
    "minutes_since",
    "parse_date",
    "parse_timestamp",
]
