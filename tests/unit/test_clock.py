"""Tests for the Dhaka-time helpers.

The pack is precise about time arithmetic, so these tests pin the exact wording:
windows are inclusive at both ends, "since" rounds down, and the timestamp format
is fixed rather than merely parseable.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from nightwatch.core.clock import (
    DHAKA_TZ,
    days_since,
    dhaka_hour,
    in_window,
    minutes_since,
    parse_date,
    parse_timestamp,
)


class TestParseTimestamp:
    """Problem Statement section 7.2: "Timestamps are always sent as
    YYYY-MM-DDTHH:MM:SS+06:00: whole seconds, Bangladesh time." """

    def test_parses_the_pack_format(self) -> None:
        parsed = parse_timestamp("2026-12-10T22:40:00+06:00")
        assert parsed.year == 2026
        assert parsed.month == 12
        assert parsed.day == 10
        assert parsed.hour == 22
        assert parsed.minute == 40
        assert parsed.second == 0
        assert parsed.utcoffset() == timedelta(hours=6)

    def test_midnight_and_end_of_day(self) -> None:
        assert parse_timestamp("2026-12-11T00:00:00+06:00").hour == 0
        assert parse_timestamp("2026-12-11T23:59:59+06:00").hour == 23

    @pytest.mark.parametrize(
        "value",
        [
            "2026-12-10T22:40:00",  # no offset
            "2026-12-10T22:40:00Z",  # UTC instead of +06:00
            "2026-12-10T22:40:00.123+06:00",  # fractional seconds
            "2026-12-10 22:40:00+06:00",  # space instead of T
            "2026-12-10T22:40:00+0600",  # offset without a colon
            "2026-12-10T22:40+06:00",  # no seconds
            "2026-12-10T22:40:00+05:00",  # a different offset
            "2026-12-10",  # date only
            "not a timestamp",
            "",
        ],
    )
    def test_rejects_anything_else(self, value: str) -> None:
        with pytest.raises(ValueError):
            parse_timestamp(value)

    @pytest.mark.parametrize(
        "value",
        ["2026-02-30T00:00:00+06:00", "2026-13-01T00:00:00+06:00", "2026-00-10T00:00:00+06:00"],
    )
    def test_rejects_impossible_calendars(self, value: str) -> None:
        with pytest.raises(ValueError):
            parse_timestamp(value)

    def test_result_is_aware_and_in_dhaka(self) -> None:
        parsed = parse_timestamp("2026-12-10T22:40:00+06:00")
        assert parsed.tzinfo is not None
        assert parsed.utcoffset() == timedelta(hours=6)
        assert parsed.tzinfo == DHAKA_TZ


class TestDhakaHour:
    """Rule Language section 1.5 for ``txn.hour``: "The hour a clock in Dhaka
    showed when the event happened, 0-23." """

    @pytest.mark.parametrize(
        ("timestamp", "expected"),
        [
            ("2026-12-10T00:00:00+06:00", 0),
            ("2026-12-10T09:30:00+06:00", 9),
            ("2026-12-10T13:05:00+06:00", 13),
            ("2026-12-10T23:59:59+06:00", 23),
        ],
    )
    def test_returns_the_dhaka_hour(self, timestamp: str, expected: int) -> None:
        assert dhaka_hour(parse_timestamp(timestamp)) == expected

    def test_converts_a_non_dhaka_offset_to_dhaka_first(self) -> None:
        """22:40 at +06:00 is 10:40 at -08:00 - the Dhaka hour is what counts."""
        elsewhere = datetime(2026, 12, 10, 10, 40, tzinfo=timezone(timedelta(hours=-8)))
        assert dhaka_hour(elsewhere) == 0  # 10:40 -08:00 is 00:40 +06:00 next day

    def test_every_hour_of_the_day_is_in_range(self) -> None:
        hours = [
            dhaka_hour(parse_timestamp(f"2026-12-10T{hour:02d}:00:00+06:00")) for hour in range(24)
        ]
        assert hours == list(range(24))


class TestMinutesSince:
    """Rule Language section 1.6: "'since' means whole minutes, rounded down." """

    def test_rounds_down(self) -> None:
        base = parse_timestamp("2026-12-10T22:00:00+06:00")
        assert minutes_since(base, base + timedelta(seconds=90)) == 1
        assert minutes_since(base, base + timedelta(seconds=119)) == 1
        assert minutes_since(base, base + timedelta(seconds=120)) == 2

    def test_zero_for_no_elapsed_time(self) -> None:
        base = parse_timestamp("2026-12-10T22:00:00+06:00")
        assert minutes_since(base, base) == 0

    def test_never_negative(self) -> None:
        """A later "earlier" must not produce a negative count."""
        base = parse_timestamp("2026-12-10T22:00:00+06:00")
        assert minutes_since(base + timedelta(minutes=5), base) == 0

    def test_sub_minute_elapsed_is_zero(self) -> None:
        base = parse_timestamp("2026-12-10T22:00:00+06:00")
        assert minutes_since(base, base + timedelta(seconds=59)) == 0

    def test_exact_hour(self) -> None:
        base = parse_timestamp("2026-12-10T22:00:00+06:00")
        assert minutes_since(base, base + timedelta(hours=1)) == 60


class TestInWindow:
    """Rule Language section 1.6: "'In the W minutes before this event (both ends of
    the window included)' means its ts lies in [t - W, t]." """

    def test_the_exact_edge_is_inside(self) -> None:
        """An event exactly W minutes earlier IS counted."""
        now = parse_timestamp("2026-12-10T23:00:00+06:00")
        exactly_ten = parse_timestamp("2026-12-10T22:50:00+06:00")
        assert in_window(exactly_ten, now, 10) is True

    def test_one_second_past_the_edge_is_outside(self) -> None:
        """An event W minutes and one second earlier is NOT counted."""
        now = parse_timestamp("2026-12-10T23:00:00+06:00")
        just_outside = parse_timestamp("2026-12-10T22:49:59+06:00")
        assert in_window(just_outside, now, 10) is False

    def test_the_current_moment_is_inside(self) -> None:
        now = parse_timestamp("2026-12-10T23:00:00+06:00")
        assert in_window(now, now, 10) is True

    def test_a_future_moment_is_outside(self) -> None:
        now = parse_timestamp("2026-12-10T23:00:00+06:00")
        later = parse_timestamp("2026-12-10T23:00:01+06:00")
        assert in_window(later, now, 10) is False

    def test_the_window_end_is_inclusive_for_a_zero_width_window(self) -> None:
        now = parse_timestamp("2026-12-10T23:00:00+06:00")
        assert in_window(now, now, 0) is True
        assert in_window(now - timedelta(seconds=1), now, 0) is False

    def test_rejects_a_negative_window(self) -> None:
        now = parse_timestamp("2026-12-10T23:00:00+06:00")
        with pytest.raises(ValueError):
            in_window(now, now, -1)


class TestParseDate:
    """Problem Statement section 7.6: "counterparty.first_seen - date (YYYY-MM-DD)
    on which this customer first paid this payee, or null if never." """

    def test_parses_a_date(self) -> None:
        assert parse_date("2026-12-01") == date(2026, 12, 1)

    @pytest.mark.parametrize(
        "value", ["2026-12-01T00:00:00+06:00", "2026/12/01", "01-12-2026", "", "nope"]
    )
    def test_rejects_anything_else(self, value: str) -> None:
        with pytest.raises(ValueError):
            parse_date(value)

    def test_rejects_an_impossible_date(self) -> None:
        with pytest.raises(ValueError):
            parse_date("2026-02-30")


class TestDaysSince:
    """Rule Language section 1.5 for ``counterparty.first_seen_days``: "How many
    days ago, counted on a calendar in Dhaka, the customer first paid this payee." """

    def test_counts_whole_calendar_days(self) -> None:
        now = parse_timestamp("2026-12-10T22:00:00+06:00")
        assert days_since(date(2026, 12, 10), now) == 0
        assert days_since(date(2026, 12, 9), now) == 1
        assert days_since(date(2026, 12, 1), now) == 9
        assert days_since(date(2026, 11, 10), now) == 30

    def test_a_later_first_seen_is_negative(self) -> None:
        """The pack does not say this cannot happen; the arithmetic is honest."""
        now = parse_timestamp("2026-12-10T22:00:00+06:00")
        assert days_since(date(2026, 12, 11), now) == -1

    def test_counts_on_the_dhaka_calendar(self) -> None:
        """22:00 at +06:00 is 16:00 UTC the same day; the date must not shift."""
        now = parse_timestamp("2026-12-10T22:00:00+06:00")
        assert days_since(date(2026, 12, 10), now) == 0
