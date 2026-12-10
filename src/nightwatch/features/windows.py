"""The history model and the primitives every feature is built from.

Why this exists: Rule Language section 1.6 fixes four things about how a
feature looks at the night's history, and they are the four rules this module
implements.

1. *What the history is.* "History is every valid, non-duplicate event already
   processed in this night, in seq order, whatever decision it got. Events you
   never processed (lost, invalid, duplicates) are not in it." So the history is
   a list of events, and the state layer owns it - this module only reads it.
2. *The window.* "In the W minutes before this event (both ends of the window
   included) means its ts lies in [t - W, t], where t is this event's ts."
   Inclusive at BOTH ends, and never a future moment.
3. *Key sharing.* "A past event counts only if it has the same value as the
   current event at the feature's key... If the current event has no value
   there, the feature is missing. A past event with no value there never
   counts."
4. *Missing vs zero.* "A path absent from this event, or whose value is null,
   is missing. An empty string "" is present." (section 1.5)

The dotted-path reader is deliberately generic. The keyword table says "the same
account (account_id)", which means the same path as the event field
``event.account_id``; the table and the reader agree by construction because
both speak in the same dotted paths.

Pure functions over plain data, no I/O, no framework imports.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Final

from nightwatch.core.types import Event

#: The root of every event field path.
_EVENT_ROOT: Final[str] = "event"


def value_of(event: Event, path: str) -> Any:
    """Read a dotted path out of an event.

    Rule Language section 1.5: "A path absent from this event, or whose value
    is null, **is missing**. An empty string "" **is present**." So this returns
    ``None`` for an absent field, a ``None`` field, or a null nested block -
    and returns ``""`` unchanged.

    Args:
        event: The event to read.
        path: The dotted path, e.g. ``"event.customer.segment"`` or
            ``"event.counterparty.first_seen"``.

    Returns:
        The value, or None if the path is missing.
    """
    if not path.startswith(f"{_EVENT_ROOT}."):
        raise ValueError(f"not an event path: {path!r}")

    current: Any = event
    for part in path[len(_EVENT_ROOT) + 1 :].split("."):
        if current is None:
            return None
        if not hasattr(current, part):
            return None
        current = getattr(current, part)
    return current


def matching_key(event: Event, key_path: str) -> Any:
    """The value an event carries at a feature's shared key.

    Rule Language section 1.6, item 3: "A past event counts only if it has the
    same value as the current event at the feature's key (the same account,
    customer, card, device or payee account). If the current event has no value
    there, the feature is missing. A past event with no value there never
    counts."

    Args:
        event: The event to read the key from.
        key_path: The dotted path of the key, e.g. ``"event.account_id"``.

    Returns:
        The key value, or None if the event has none.
    """
    return value_of(event, key_path)


def events_in_window(
    history: tuple[Event, ...] | list[Event], now_ts: datetime, window_minutes: int
) -> tuple[Event, ...]:
    """The history events whose ``ts`` lies in the window before ``now_ts``.

    Rule Language section 1.6, item 4: "In the W minutes before this event
    (both ends of the window included) means its ts lies in [t - W, t], where t
    is this event's ts."

    Both ends are inclusive: an event exactly W minutes earlier IS in the
    window, and an event exactly at ``now_ts`` is too. A moment after
    ``now_ts`` is never in the window - the window is "before this event", not
    "around this event".

    Args:
        history: The processed events of the night, in seq order.
        now_ts: The ``ts`` of the current event.
        window_minutes: The window's width in minutes.

    Returns:
        The events inside the window, in history order.

    Raises:
        ValueError: If the window is negative.
    """
    if window_minutes < 0:
        raise ValueError(f"negative window: {window_minutes}")
    earliest = now_ts - timedelta(minutes=window_minutes)
    return tuple(event for event in history if earliest <= event.ts <= now_ts)


def is_in_window(event_ts: datetime, now_ts: datetime, window_minutes: int) -> bool:
    """Whether a timestamp lies in the window before ``now_ts``.

    Rule Language section 1.6, item 4: the window is ``[t - W, t]``, inclusive
    at both ends.

    Args:
        event_ts: The timestamp to test.
        now_ts: The ``ts`` of the current event.
        window_minutes: The window's width in minutes.

    Returns:
        True if the timestamp is inside the window.
    """
    if window_minutes < 0:
        raise ValueError(f"negative window: {window_minutes}")
    return now_ts - timedelta(minutes=window_minutes) <= event_ts <= now_ts


def shares_key(event: Event, current: Event, key_path: str) -> bool:
    """Whether two events share the same value at a feature's key.

    Rule Language section 1.6, item 3: a past event counts only if it has the
    same value as the current event at the feature's key. A past event with no
    value there never counts.

    Args:
        event: The past event.
        current: The current event.
        key_path: The dotted path of the key.

    Returns:
        True if the past event carries the same key value as the current one.
    """
    current_value = matching_key(current, key_path)
    if current_value is None:
        return False
    past_value = matching_key(event, key_path)
    if past_value is None:
        return False
    return bool(current_value == past_value)


__all__ = [
    "events_in_window",
    "is_in_window",
    "matching_key",
    "shares_key",
    "value_of",
]
