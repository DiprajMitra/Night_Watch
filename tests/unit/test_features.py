"""Tests for the keyword table and the feature/fact computer.

Why these tests exist: 18 of the 100 marks are "Facts & features", and a
wrong value here corrupts the whole night - wrong decisions, wrong balances,
wrong facts. So the tests are built around a HAND-MADE history whose every
member is placed deliberately, and every feature's expected value is written
out by hand rather than computed by the code under test.

The cases that matter most are the ones the pack is explicit about:

* the window is INCLUSIVE at both ends (``ts`` in ``[t - W, t]``);
* "the current event also counts" applies to six features and to no others
  (``f.payers_60m`` is the near-miss: its three siblings count the current
  event, it does not);
* a count with no matches is 0, but a max/last/since with no matches is
  MISSING;
* a feature whose current event carries no value for the shared key has NO
  value at all, not zero.

The current event deliberately carries EVERY shared key the table uses -
account_id, customer.id, device_id, card_id and counterparty.account_id - so
that every feature is computable from one event and each expectation below is
about the window and the key rules rather than about which key happens to be
absent.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from nightwatch.core.clock import parse_timestamp
from nightwatch.core.types import (
    All,
    Any_,
    Beneficiary,
    CompiledRule,
    CompiledRuleset,
    Counterparty,
    Customer,
    Decision,
    Event,
    Leaf,
    Merchant,
    Not,
    Outcome,
    ReasonCode,
)
from nightwatch.features.builtin import (
    account_balance,
    compute_builtins,
    counterparty_confirmed_fraud,
    counterparty_first_seen_days,
    counterparty_is_new,
    counterparty_mins_since_beneficiary_add,
    txn_amount_pct_of_monthly_avg,
    txn_geo_is_home,
    txn_hour,
)
from nightwatch.features.evaluate import compute_facts, compute_feature, facts_read_by
from nightwatch.features.registry import (
    ALL_KEYWORDS,
    BUILTIN_KEYWORDS,
    EVENT_FIELD_KEYWORDS,
    FEATURE_KEYWORDS,
    KEYWORD_TABLE,
    spec_for,
)
from nightwatch.features.windows import events_in_window, matching_key, value_of

# ---------------------------------------------------------------------------
# The hand-built night.
#
# NOW is 23:00. Every history event is placed at a whole number of minutes
# back, and the offsets are chosen so that each feature's window cuts the
# history at a different point.
# ---------------------------------------------------------------------------

NOW = parse_timestamp("2026-12-10T23:00:00+06:00")
BASE = parse_timestamp("2026-12-10T22:00:00+06:00")


def at(minutes: float) -> datetime:
    """A timestamp ``minutes`` before NOW.

    Args:
        minutes: The offset from NOW, in minutes.

    Returns:
        The timestamp.
    """
    return NOW - timedelta(minutes=minutes)


CUSTOMER = Customer(
    id="C-1",
    segment="SALARIED",
    age_band="26-35",
    account_age_days=1460,
    last_active_days=1,
    avg_monthly_out=30000,
    home_geo="Rajshahi",
)

OTHER_CUSTOMER = Customer(
    id="C-2",
    segment="STUDENT",
    age_band="18-25",
    account_age_days=30,
    last_active_days=0,
    avg_monthly_out=5000,
    home_geo="Dhaka",
)


class FakeSession:
    """A session view for the built-in facts.

    The features layer must not depend on the state layer, so it asks for the
    two things it needs through a protocol. This is the test's stand-in.
    """

    def __init__(
        self,
        available_balance: int = 80000,
        confirmed_fraud_payees: frozenset[str] = frozenset(),
    ) -> None:
        self._balance = available_balance
        self._fraud = confirmed_fraud_payees

    @property
    def available_balance(self) -> int:
        return self._balance

    @property
    def confirmed_fraud_payees(self) -> frozenset[str]:
        return self._fraud


SESSION = FakeSession()


def make_event(
    seq: int,
    event_type: str,
    ts: datetime,
    *,
    customer: Customer | None = CUSTOMER,
    account_id: str | None = "A-1",
    amount: int | None = None,
    memo: str | None = None,
    device_id: str | None = None,
    geo: str | None = None,
    card_id: str | None = None,
    agent_id: str | None = None,
    method: str | None = None,
    success: bool | None = None,
    counterparty: Counterparty | None = None,
    old_device_id: str | None = None,
    new_device_id: str | None = None,
    merchant_category: str | None = None,
    biller_category: str | None = None,
    beneficiary_account_id: str | None = None,
) -> Event:
    """Build an event for the hand-made night.

    Args:
        seq: The event's seq.
        event_type: The event's type.
        ts: The event's timestamp.
        customer: The customer block, or None.
        account_id: The account, or None.
        amount: The amount, or None.
        memo: The memo, or None.
        device_id: The device, or None.
        geo: The geo, or None.
        card_id: The card, or None.
        agent_id: The MFS agent, or None.
        method: The password-reset method, or None.
        success: The login's success flag, or None.
        counterparty: The payee block, or None.
        old_device_id: The device before a change, or None.
        new_device_id: The device after a change, or None.
        merchant_category: The merchant's category, or None.
        biller_category: The bill's category, or None.
        beneficiary_account_id: The saved payee's account, or None.

    Returns:
        The event.
    """
    return Event(
        session_id="S-1",
        seq=seq,
        type=event_type,
        ts=ts,
        received_at=ts,
        customer=customer,
        account_id=account_id,
        amount=amount,
        memo=memo,
        device_id=device_id,
        geo=geo,
        card_id=card_id,
        agent_id=agent_id,
        method=method,
        success=success,
        counterparty=counterparty,
        old_device_id=old_device_id,
        new_device_id=new_device_id,
        merchant=Merchant(id="M-1", category=merchant_category, country="BD")
        if merchant_category is not None
        else None,
        beneficiary=Beneficiary(account_id=beneficiary_account_id or "X-1", bank="B", name="N")
        if beneficiary_account_id is not None
        else None,
        biller_category=biller_category,
    )


def payee(account_id: str, first_seen: str | None = None) -> Counterparty:
    """Build a payee block.

    Args:
        account_id: The payee's account.
        first_seen: The date the customer first paid this payee, or None.

    Returns:
        The counterparty.
    """
    return Counterparty(account_id=account_id, bank="B", name="N", first_seen=first_seen)


#: The history, in seq order.
#:
#: seq  minutes  event
#: 1     60      LOGIN failed, device D-1
#: 2     50      LOGIN ok, device D-1
#: 3     40      LOGIN failed, device D-2        (a different device)
#: 4     40      TRANSFER 5000, device D-1, payee X-1
#: 5     35      TRANSFER 15000, device D-1, payee X-1
#: 6     25      TRANSFER 200, device D-3, payee X-2, memo "c"
#: 7     20      CARD_TXN 50, card K-1
#: 8     12      CARD_TXN 80, card K-1
#: 9     18      BILL_PAY 2000
#: 10    10      MFS_CASHOUT 30000, device D-1, agent AG-1
#: 11    8       MFS_CASHOUT 1000, device D-1, agent AG-2
#: 12    5       SIM_SWAP
#: 13    4       PASSWORD_RESET, method SMS_OTP
#: 14    3       DEVICE_CHANGE, new device D-9
HISTORY: tuple[Event, ...] = (
    make_event(1, "LOGIN", at(60), device_id="D-1", success=False),
    make_event(2, "LOGIN", at(50), device_id="D-1", success=True),
    make_event(3, "LOGIN", at(40), device_id="D-2", success=False),
    make_event(
        4,
        "TRANSFER",
        at(40),
        amount=5000,
        device_id="D-1",
        counterparty=payee("X-1"),
    ),
    make_event(
        5,
        "TRANSFER",
        at(35),
        amount=15000,
        device_id="D-1",
        counterparty=payee("X-1"),
    ),
    make_event(
        6,
        "TRANSFER",
        at(25),
        amount=200,
        device_id="D-3",
        memo="c",
        counterparty=payee("X-2", "2026-01-01"),
    ),
    make_event(7, "CARD_TXN", at(20), amount=50, card_id="K-1", merchant_category="GROCERY"),
    make_event(8, "CARD_TXN", at(12), amount=80, card_id="K-1", merchant_category="GROCERY"),
    make_event(9, "BILL_PAY", at(18), amount=2000, biller_category="ELECTRICITY"),
    make_event(10, "MFS_CASHOUT", at(10), amount=30000, device_id="D-1", agent_id="AG-1"),
    make_event(11, "MFS_CASHOUT", at(8), amount=1000, device_id="D-1", agent_id="AG-2"),
    make_event(12, "SIM_SWAP", at(5)),
    make_event(13, "PASSWORD_RESET", at(4), method="SMS_OTP"),
    make_event(14, "DEVICE_CHANGE", at(3), old_device_id="D-1", new_device_id="D-9"),
)

#: The current event: a TRANSFER at 23:00 from account A-1 to payee X-1.
#:
#: It carries every shared key the table uses, so every feature is computable.
CURRENT = make_event(
    15,
    "TRANSFER",
    NOW,
    amount=1000,
    memo="current",
    device_id="D-1",
    card_id="K-1",
    counterparty=payee("X-1"),
)


def feature(keyword: str, event: Event | None = None, history: tuple[Event, ...] = HISTORY) -> Any:
    """Compute one feature and return its value.

    Args:
        keyword: The feature's keyword.
        event: The current event; defaults to CURRENT.
        history: The history; defaults to HISTORY.

    Returns:
        The feature's value.
    """
    spec = spec_for(keyword)
    assert spec is not None, keyword
    return compute_feature(spec, event if event is not None else CURRENT, history)


#: The ``{N}`` families of the PDF's Features section, with the windows the
#: PDF lists for them. Each stands for one keyword per listed window.
PDF_N_FAMILIES: dict[str, tuple[int, ...]] = {
    "f.failed_logins_{N}m": (20, 30, 45, 60),
    "f.out_count_{N}m": (10, 15, 20, 25, 30),
    "f.out_sum_{N}m": (15, 30, 60, 90),
}

#: The PDF's Event fields section lists these prefixes; each row's keyword is
#: the path itself.
PDF_EVENT_FIELD_PREFIX = "event."

#: The PDF's Built-in facts section - eight fixed names.
PDF_BUILTIN_KEYWORDS = frozenset(
    {
        "account.balance",
        "txn.hour",
        "txn.geo_is_home",
        "txn.amount_pct_of_monthly_avg",
        "counterparty.is_new",
        "counterparty.first_seen_days",
        "counterparty.confirmed_fraud",
        "counterparty.mins_since_beneficiary_add",
    }
)


def _pdf_section_2_keywords() -> frozenset[str]:
    """Every keyword the PDF's section 2 defines, read from the PDF itself.

    The PDF is the source of truth for the keyword table, so the test that
    guards the registry against drift should read the PDF rather than a
    second hand-copy of it. ``pdftotext`` is used when it is available; when
    it is not, the test skips rather than pretending to have checked.

    Returns:
        The keyword set the PDF defines.
    """
    pdf = Path(__file__).resolve().parents[2] / "problem_set" / "Night_Watch_Rule_Language.pdf"
    if not pdf.exists():  # pragma: no cover - the pack ships with the repo
        pytest.skip(f"the rule language PDF is missing: {pdf}")
    if shutil.which("pdftotext") is None:  # pragma: no cover - CI has poppler
        pytest.skip("pdftotext is not installed")

    raw = subprocess.run(
        ["pdftotext", "-layout", "-f", "10", "-l", "15", str(pdf), "-"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout

    keywords: set[str] = set()
    for line in raw.splitlines():
        # The keyword column is the leftmost column; a row's keyword starts
        # the line and is followed by the start of its Meaning. The braces are
        # there because three rows are ``{N}`` families.
        match = re.match(r"^\s{0,4}([a-z][A-Za-z0-9_.{}=]*)\s{2,}\S", line)
        if match is None:
            continue
        candidate = match.group(1)
        is_event_field = candidate.startswith(PDF_EVENT_FIELD_PREFIX)
        is_feature = candidate.startswith("f.")
        if is_event_field or is_feature or candidate in PDF_BUILTIN_KEYWORDS:
            keywords.add(candidate)

    # Expand the {N} families into the keywords they stand for.
    for family, windows in PDF_N_FAMILIES.items():
        if family not in keywords:  # pragma: no cover - guards a broken parse
            pytest.fail(f"the PDF's keyword column did not yield {family}")
        keywords.discard(family)
        prefix, suffix = family.split("{N}")
        for window in windows:
            keywords.add(f"{prefix}{window}{suffix}")

    return frozenset(keywords)


# ---------------------------------------------------------------------------
# The registry.
# ---------------------------------------------------------------------------


class TestRegistryIntegrity:
    """The table must be exactly the PDF's section 2, with no drift."""

    def test_the_keyword_set_is_exactly_the_pdf_section_2(self) -> None:
        """Every keyword of section 2, and nothing else."""
        assert (
            frozenset(
                {
                    # Event fields (36).
                    "event.type",
                    "event.amount",
                    "event.account_id",
                    "event.customer.id",
                    "event.customer.segment",
                    "event.customer.age_band",
                    "event.customer.account_age_days",
                    "event.customer.last_active_days",
                    "event.customer.avg_monthly_out",
                    "event.customer.home_geo",
                    "event.geo",
                    "event.device_id",
                    "event.rail",
                    "event.memo",
                    "event.counterparty.account_id",
                    "event.counterparty.bank",
                    "event.counterparty.name",
                    "event.counterparty.first_seen",
                    "event.agent_id",
                    "event.card_id",
                    "event.merchant.id",
                    "event.merchant.category",
                    "event.merchant.country",
                    "event.entry_mode",
                    "event.biller_category",
                    "event.source",
                    "event.source_country",
                    "event.success",
                    "event.old_device_id",
                    "event.new_device_id",
                    "event.method",
                    "event.beneficiary.account_id",
                    "event.beneficiary.bank",
                    "event.beneficiary.name",
                    "event.ref_seq",
                    "event.verdict",
                    # Built-in facts (8).
                    "account.balance",
                    "txn.hour",
                    "txn.geo_is_home",
                    "txn.amount_pct_of_monthly_avg",
                    "counterparty.is_new",
                    "counterparty.first_seen_days",
                    "counterparty.confirmed_fraud",
                    "counterparty.mins_since_beneficiary_add",
                    # Features (49 = 36 plain rows + 13 from the three {N} families).
                    "f.agents_90m",
                    "f.bills_20m",
                    "f.card_30m",
                    "f.card_cnt_5m",
                    "f.card_count_10m",
                    "f.card_max_120m",
                    "f.card_max_30m",
                    "f.card_txn_15m",
                    "f.cash_count_60m",
                    "f.cash_max_45m",
                    "f.cashouts_10m",
                    "f.cp_senders_30m",
                    "f.cust_amt_60m",
                    "f.dev_big_60m",
                    "f.dev_fail_30m",
                    "f.dev_people_60m",
                    "f.devices_60m",
                    "f.failed_25m",
                    "f.failed_logins_20m",
                    "f.failed_logins_30m",
                    "f.failed_logins_45m",
                    "f.failed_logins_60m",
                    "f.last_memo",
                    "f.last_out_memo",
                    "f.last_reset_method",
                    "f.mins_since_device_change",
                    "f.mins_since_fail",
                    "f.mins_since_login",
                    "f.mins_since_out",
                    "f.mins_since_reset",
                    "f.mins_since_sim_swap",
                    "f.new_device",
                    "f.out_cnt_60m",
                    "f.out_count_10m",
                    "f.out_count_15m",
                    "f.out_count_20m",
                    "f.out_count_25m",
                    "f.out_count_30m",
                    "f.out_new_sum_90m",
                    "f.out_sum_30m_inc",
                    "f.out_sum_15m",
                    "f.out_sum_30m",
                    "f.out_sum_60m",
                    "f.out_sum_90m",
                    "f.payers_60m",
                    "f.senders_15m",
                    "f.senders_to_cp_60m",
                    "f.small_card_10m",
                    "f.tr_max_60m",
                }
            )
            == ALL_KEYWORDS
        )

    def test_there_are_no_duplicate_keywords(self) -> None:
        """A duplicate would silently shadow one row."""
        assert len(ALL_KEYWORDS) == len(KEYWORD_TABLE)

    def test_the_table_matches_the_pdf_section_2_headings(self) -> None:
        """The registry holds exactly the keywords the PDF defines.

        This reads the PDF's own keyword column, so a keyword added to the
        registry without the PDF defining it - or a PDF keyword left out of
        the registry - fails here rather than silently at grading time.
        """
        pdf_keywords = _pdf_section_2_keywords()
        assert pdf_keywords == ALL_KEYWORDS

    def test_every_keyword_has_a_meaning(self) -> None:
        for keyword, spec in KEYWORD_TABLE.items():
            assert spec.meaning.strip(), keyword

    def test_every_feature_has_a_family(self) -> None:
        for keyword in FEATURE_KEYWORDS:
            spec = spec_for(keyword)
            assert spec is not None
            assert spec.family is not None, keyword
            assert spec.family in {
                "count_events",
                "count_distinct",
                "sum_amount",
                "max_amount",
                "last_event",
                "mins_since",
            }

    def test_the_three_kinds_partition_the_table(self) -> None:
        assert len(EVENT_FIELD_KEYWORDS) + len(BUILTIN_KEYWORDS) + len(FEATURE_KEYWORDS) == len(
            ALL_KEYWORDS
        )

    def test_the_counts_match_the_pdf(self) -> None:
        """36 event fields, 8 built-ins, 49 features.

        The PDF's Features section has 39 keyword ROWS, but three of them are
        ``{N}`` families that stand for one keyword per listed window:

        * ``f.failed_logins_{N}m`` with N = 20, 30, 45, 60 (4 keywords);
        * ``f.out_count_{N}m`` with N = 10, 15, 20, 25, 30 (5 keywords);
        * ``f.out_sum_{N}m`` with N = 15, 30, 60, 90 (4 keywords).

        So 36 plain rows + 13 expanded ones = 49 keywords.
        """
        assert len(EVENT_FIELD_KEYWORDS) == 36
        assert len(BUILTIN_KEYWORDS) == 8
        assert len(FEATURE_KEYWORDS) == 49

    def test_an_event_field_knows_its_path(self) -> None:
        for keyword in EVENT_FIELD_KEYWORDS:
            spec = spec_for(keyword)
            assert spec is not None
            assert spec.path == keyword


class TestRegistryMetadata:
    """The metadata is derived from the PDF's Meaning column."""

    def test_the_current_event_counting_set(self) -> None:
        """Exactly these say "The current event also counts if it qualifies".

        Note that ``f.payers_60m`` is NOT among them: the PDF (page 14) gives
        it "The current event does not count", while its three siblings -
        ``f.senders_15m``, ``f.cp_senders_30m`` and ``f.senders_to_cp_60m`` -
        say "also counts". The three are otherwise identical.
        """
        current_counting = {
            keyword
            for keyword in FEATURE_KEYWORDS
            if spec_for(keyword).current_counts  # type: ignore[union-attr]
        }
        assert current_counting == {
            "f.agents_90m",
            "f.cp_senders_30m",
            "f.senders_15m",
            "f.senders_to_cp_60m",
            "f.card_max_120m",
            "f.out_sum_30m_inc",
        }

    def test_the_windows_match_the_keyword_suffix(self) -> None:
        """A feature called _45m has a 45-minute window.

        ``f.out_sum_30m_inc`` is the one keyword with a trailing ``_inc``; the
        window is still the 30 minutes in its name.
        """
        for keyword in FEATURE_KEYWORDS:
            spec = spec_for(keyword)
            assert spec is not None
            if spec.window_minutes is None:
                continue
            stem = keyword[: -len("_inc")] if keyword.endswith("_inc") else keyword
            assert stem.endswith(f"_{spec.window_minutes}m"), keyword

    def test_counts_and_sums_are_zero_when_empty(self) -> None:
        for keyword in FEATURE_KEYWORDS:
            spec = spec_for(keyword)
            assert spec is not None
            if spec.family in ("count_events", "count_distinct", "sum_amount"):
                assert spec.empty_value == 0, keyword
            else:
                assert spec.empty_value is None, keyword

    def test_the_shared_keys_match_the_pdf(self) -> None:
        expected = {
            "f.out_count_10m": "event.account_id",
            "f.failed_logins_45m": "event.customer.id",
            "f.card_count_10m": "event.card_id",
            "f.dev_fail_30m": "event.device_id",
            "f.senders_15m": "event.counterparty.account_id",
            "f.cash_count_60m": "event.customer.id",
            "f.cash_max_45m": "event.account_id",
        }
        for keyword, key_path in expected.items():
            spec = spec_for(keyword)
            assert spec is not None
            assert spec.key_path == key_path


# ---------------------------------------------------------------------------
# Window edges.
# ---------------------------------------------------------------------------


class TestWindowEdges:
    """Rule Language section 1.6, item 4: the window is [t - W, t]."""

    def test_an_event_exactly_W_minutes_earlier_is_counted(self) -> None:
        """The lower edge is INCLUSIVE."""
        edge = make_event(1, "TRANSFER", at(10), amount=100)
        assert feature("f.out_count_10m", history=(edge,)) == 1

    def test_an_event_W_plus_one_minutes_earlier_is_not_counted(self) -> None:
        """One minute past the edge is outside."""
        edge = make_event(1, "TRANSFER", at(11), amount=100)
        assert feature("f.out_count_10m", history=(edge,)) == 0

    def test_an_event_at_the_current_moment_is_counted(self) -> None:
        """The upper edge is INCLUSIVE too."""
        edge = make_event(1, "TRANSFER", NOW, amount=100)
        assert feature("f.out_count_10m", history=(edge,)) == 1

    def test_a_future_event_is_not_counted(self) -> None:
        future = make_event(1, "TRANSFER", NOW + timedelta(minutes=1), amount=100)
        assert feature("f.out_count_10m", history=(future,)) == 0

    def test_events_in_window_is_inclusive_at_both_ends(self) -> None:
        """The lower edge (10 minutes back) and the upper edge (now) are in."""
        history = (
            make_event(1, "TRANSFER", at(10), amount=1),
            make_event(2, "TRANSFER", NOW, amount=2),
            make_event(3, "TRANSFER", at(11), amount=3),
            make_event(4, "TRANSFER", at(20), amount=4),
            make_event(5, "TRANSFER", at(50), amount=5),
        )
        inside = events_in_window(history, NOW, 10)
        assert [event.seq for event in inside] == [1, 2]

    def test_the_window_edge_holds_for_a_sum(self) -> None:
        """A sum's window edge behaves the same as a count's."""
        edge = make_event(1, "TRANSFER", at(30), amount=700)
        assert feature("f.out_sum_30m", history=(edge,)) == 700
        outside = make_event(1, "TRANSFER", at(31), amount=700)
        assert feature("f.out_sum_30m", history=(outside,)) == 0


# ---------------------------------------------------------------------------
# Key sharing.
# ---------------------------------------------------------------------------


class TestKeySharing:
    """Rule Language section 1.6, item 3."""

    def test_a_feature_is_null_when_the_current_event_has_no_key(self) -> None:
        """No account_id on the current event means the feature has no value."""
        current = make_event(
            15, "TRANSFER", NOW, account_id=None, amount=1000, counterparty=payee("X-1")
        )
        assert feature("f.out_count_10m", event=current) is None

    def test_a_feature_is_null_when_the_current_event_has_no_card(self) -> None:
        """No card_id on the current event means the card features have no value."""
        current = make_event(
            15, "TRANSFER", NOW, amount=1000, card_id=None, counterparty=payee("X-1")
        )
        assert feature("f.card_count_10m", event=current) is None

    def test_a_past_event_with_no_key_never_counts(self) -> None:
        """A past event with no account_id does not count, even though the
        current event has one."""
        no_account = make_event(1, "TRANSFER", at(5), account_id=None, amount=100)
        assert feature("f.out_count_10m", history=(no_account,)) == 0

    def test_a_past_event_with_a_different_key_does_not_count(self) -> None:
        other = make_event(1, "TRANSFER", at(5), account_id="A-9", amount=100)
        assert feature("f.out_count_10m", history=(other,)) == 0

    def test_a_past_event_with_the_same_key_counts(self) -> None:
        same = make_event(1, "TRANSFER", at(5), account_id="A-1", amount=100)
        assert feature("f.out_count_10m", history=(same,)) == 1

    def test_matching_key_reads_the_dotted_path(self) -> None:
        assert matching_key(CURRENT, "event.account_id") == "A-1"
        assert matching_key(CURRENT, "event.customer.id") == "C-1"
        assert matching_key(CURRENT, "event.counterparty.account_id") == "X-1"


# ---------------------------------------------------------------------------
# The features, one by one.
# ---------------------------------------------------------------------------


class TestCountFeatures:
    """Counts, with the expected values written out by hand.

    The history's offsets, for reference:

    60  LOGIN failed D-1      40  LOGIN failed D-2      25  TRANSFER 200  D-3  X-2
    50  LOGIN ok D-1          40  TRANSFER 5000 D-1 X-1
    35  TRANSFER 15000 D-1 X-1
    20  CARD_TXN 50 K-1       12  CARD_TXN 80 K-1       18  BILL_PAY 2000
    10  MFS_CASHOUT 30000 D-1 AG-1
     8  MFS_CASHOUT 1000 D-1 AG-2
    """

    def test_out_count_10m(self) -> None:
        """Inside 10 minutes: the cash-outs at 10 and 8 minutes back."""
        assert feature("f.out_count_10m") == 2

    def test_out_count_15m(self) -> None:
        """The card payment at 12 minutes back joins the two cash-outs."""
        assert feature("f.out_count_15m") == 3

    def test_out_count_20m(self) -> None:
        """The card payment at 20 (on the edge) and the bill pay at 18."""
        assert feature("f.out_count_20m") == 5

    def test_out_count_25m(self) -> None:
        """The transfer at 25 minutes back is exactly on the edge."""
        assert feature("f.out_count_25m") == 6

    def test_out_count_30m(self) -> None:
        """Still six - nothing new between 25 and 30 minutes."""
        assert feature("f.out_count_30m") == 6

    def test_out_cnt_60m(self) -> None:
        """Everything outgoing in the last hour: transfers 4, 5, 6; cards 7, 8;
        the bill pay 9; the cash-outs 10, 11. Eight events."""
        assert feature("f.out_cnt_60m") == 8

    def test_the_60_minute_window_has_only_one_spelling(self) -> None:
        """The PDF spells it ``f.out_cnt_60m``; there is no ``f.out_count_60m``.

        The ``{N}`` family stops at N = 30, so the 60-minute window exists only
        under its own name.
        """
        assert spec_for("f.out_count_60m") is None
        assert spec_for("f.out_cnt_60m") is not None

    def test_bills_20m(self) -> None:
        """One bill pay, at 18 minutes back."""
        assert feature("f.bills_20m") == 1

    def test_failed_logins_45m(self) -> None:
        """The failed logins at 60 and 40 minutes back; the 40-minute one is
        inside 45, the 60-minute one is not."""
        assert feature("f.failed_logins_45m") == 1

    def test_failed_logins_20m(self) -> None:
        assert feature("f.failed_logins_20m") == 0

    def test_failed_logins_30m(self) -> None:
        assert feature("f.failed_logins_30m") == 0

    def test_failed_logins_60m(self) -> None:
        """Both failed logins are inside 60 minutes - and the edge is inclusive,
        so the one at exactly 60 counts."""
        assert feature("f.failed_logins_60m") == 2

    def test_failed_25m(self) -> None:
        assert feature("f.failed_25m") == 0

    def test_cashouts_10m(self) -> None:
        """Both cash-outs are inside 10 minutes."""
        assert feature("f.cashouts_10m") == 2

    def test_cash_count_60m(self) -> None:
        """Keyed on the customer rather than the account - same two events."""
        assert feature("f.cash_count_60m") == 2

    def test_card_cnt_5m(self) -> None:
        """The nearest card payment is 12 minutes back."""
        assert feature("f.card_cnt_5m") == 0

    def test_card_count_10m(self) -> None:
        assert feature("f.card_count_10m") == 0

    def test_card_30m(self) -> None:
        """Both card payments are inside 30 minutes."""
        assert feature("f.card_30m") == 2

    def test_card_txn_15m(self) -> None:
        """Only the card payment at 12 minutes back is inside 15; the one at
        20 minutes back is outside."""
        assert feature("f.card_txn_15m") == 1

    def test_small_card_10m(self) -> None:
        """Both card payments are at most 100, but neither is inside 10 minutes."""
        assert feature("f.small_card_10m") == 0

    def test_dev_fail_30m(self) -> None:
        """Failed logins of device D-1. The failed login of D-1 is at 60
        minutes back; the failed login at 40 minutes is device D-2. Neither is
        inside 30 minutes."""
        assert feature("f.dev_fail_30m") == 0

    def test_dev_big_60m(self) -> None:
        """Transfers and cash-outs of device D-1 with amount at least 10000:
        the transfer of 15000 and the cash-out of 30000. The transfer of 5000
        is too small and the cash-out of 1000 is too small."""
        assert feature("f.dev_big_60m") == 2

    def test_cust_amt_60m_is_a_sum(self) -> None:
        """Transfers and logins of the same customer, summed over their amounts.

        The logins carry no amount and are skipped. The transfers of customer
        C-1 are 5000, 15000 and 200. The transfer of 200 is also by C-1.
        """
        assert feature("f.cust_amt_60m") == 20200

    def test_out_new_sum_90m(self) -> None:
        """Transfers whose counterparty.first_seen is missing or null.

        The transfers to X-1 (5000 and 15000) have a null first_seen. The
        transfer to X-2 (200) has a first_seen date, so it is excluded.
        """
        assert feature("f.out_new_sum_90m") == 20000

    def test_out_sum_15m(self) -> None:
        """The cash-outs at 10 and 8 minutes back, plus the card payment at 12:
        30000 + 1000 + 80."""
        assert feature("f.out_sum_15m") == 31080

    def test_out_sum_30m(self) -> None:
        """The two cash-outs, the card payments at 20 and 12, the bill pay at
        18 and the transfer at 25:
        30000 + 1000 + 50 + 80 + 2000 + 200."""
        assert feature("f.out_sum_30m") == 33330

    def test_out_sum_60m(self) -> None:
        """Everything outgoing in the hour: 5000 + 15000 + 200 + 50 + 80 + 2000
        + 30000 + 1000."""
        assert feature("f.out_sum_60m") == 53330

    def test_out_sum_90m(self) -> None:
        assert feature("f.out_sum_90m") == 53330

    def test_out_sum_30m_inc_includes_the_current_event(self) -> None:
        """This feature says "The current event also counts if it qualifies"."""
        assert feature("f.out_sum_30m_inc") == 33330 + 1000


class TestDistinctFeatures:
    """Counts of DIFFERENT values."""

    def test_agents_90m(self) -> None:
        """Two distinct agent ids among the cash-outs."""
        assert feature("f.agents_90m") == 2

    def test_devices_60m(self) -> None:
        """One distinct device id among the logins of this customer: the
        logins of customer C-1 use D-1 twice and D-2 once."""
        assert feature("f.devices_60m") == 2

    def test_dev_people_60m(self) -> None:
        """Logins and transfers of the same device (D-1), distinct customer ids.

        The logins of D-1 are by C-1, and the transfers of D-1 are by C-1. So
        one distinct customer.
        """
        assert feature("f.dev_people_60m") == 1

    def test_payers_60m(self) -> None:
        """Distinct account ids among the transfers to the same payee (X-1).

        The current event is to X-1, and the transfers to X-1 came from account
        A-1 only. The transfer to X-2 is a different payee.
        """
        assert feature("f.payers_60m") == 1

    def test_senders_15m(self) -> None:
        """Same as payers_60m but 15 minutes, and the current event counts."""
        assert feature("f.senders_15m") == 1

    def test_senders_to_cp_60m(self) -> None:
        """The current event counts, so the answer is 1 (A-1)."""
        assert feature("f.senders_to_cp_60m") == 1

    def test_cp_senders_30m(self) -> None:
        """Distinct senders of transfers to the same payee, 30 minutes."""
        assert feature("f.cp_senders_30m") == 1


class TestMaxFeatures:
    """Maxes, which are MISSING when nothing matches."""

    def test_card_max_30m(self) -> None:
        """The largest card payment inside 30 minutes is 80."""
        assert feature("f.card_max_30m") == 80

    def test_card_max_120m_includes_the_current_event(self) -> None:
        """This feature says "The current event also counts if it qualifies".

        The current event is a TRANSFER, which is not a CARD_TXN, so it does
        not qualify - the answer is still the largest card payment.
        """
        assert feature("f.card_max_120m") == 80

    def test_card_max_120m_counts_a_current_card_payment(self) -> None:
        """When the current event IS a card payment of the same card, it counts."""
        current_card = make_event(15, "CARD_TXN", NOW, amount=900, card_id="K-1")
        assert feature("f.card_max_120m", event=current_card) == 900

    def test_cash_max_45m(self) -> None:
        """The largest cash-out is 30000."""
        assert feature("f.cash_max_45m") == 30000

    def test_tr_max_60m(self) -> None:
        """The largest transfer of the last hour is 15000."""
        assert feature("f.tr_max_60m") == 15000

    def test_a_max_with_no_matches_is_missing(self) -> None:
        """Not zero - missing."""
        empty = make_event(1, "CARD_TXN", at(1), amount=50, card_id="K-9")
        assert feature("f.card_max_30m", history=(empty,)) is None


class TestLastFeatures:
    """Lasts, which are MISSING when nothing matches."""

    def test_last_memo(self) -> None:
        """The latest transfer of the account is at 25 minutes back, memo "c"."""
        assert feature("f.last_memo") == "c"

    def test_last_out_memo(self) -> None:
        """The latest transfer or cash-out: the cash-out at 8 minutes back,
        which has no memo."""
        assert feature("f.last_out_memo") is None

    def test_last_reset_method(self) -> None:
        assert feature("f.last_reset_method") == "SMS_OTP"

    def test_new_device(self) -> None:
        assert feature("f.new_device") == "D-9"

    def test_a_last_with_no_matches_is_missing(self) -> None:
        empty = make_event(1, "TRANSFER", at(1), amount=5, account_id="A-9")
        assert feature("f.last_memo", history=(empty,)) is None

    def test_a_last_whose_event_lacks_the_field_is_missing(self) -> None:
        """The latest transfer has no memo, so the feature is missing."""
        no_memo = make_event(1, "TRANSFER", at(1), amount=5)
        assert feature("f.last_memo", history=(no_memo,)) is None


class TestSinceFeatures:
    """Whole minutes since the latest matching event."""

    def test_mins_since_sim_swap(self) -> None:
        """The SIM swap is 5 minutes back."""
        assert feature("f.mins_since_sim_swap") == 5

    def test_mins_since_login(self) -> None:
        """The successful login is 50 minutes back."""
        assert feature("f.mins_since_login") == 50

    def test_mins_since_fail(self) -> None:
        """The failed logins are 60 and 40 minutes back; the LATEST one wins.

        This feature is keyed on the customer, not the device, so the failed
        login of device D-2 counts too - and at 40 minutes back it is the more
        recent of the two.
        """
        assert feature("f.mins_since_fail") == 40

    def test_mins_since_out(self) -> None:
        """The latest outgoing event is the cash-out at 8 minutes back."""
        assert feature("f.mins_since_out") == 8

    def test_mins_since_reset(self) -> None:
        """The password reset is 4 minutes back."""
        assert feature("f.mins_since_reset") == 4

    def test_mins_since_device_change(self) -> None:
        """The device change is 3 minutes back."""
        assert feature("f.mins_since_device_change") == 3

    def test_a_since_with_no_matches_is_missing(self) -> None:
        assert feature("f.mins_since_sim_swap", history=()) is None

    def test_since_rounds_down(self) -> None:
        """Rule Language section 1.6: "Minutes 'since' are whole minutes,
        rounded down." 119 seconds is 1 minute, not 2."""
        recent = make_event(1, "SIM_SWAP", NOW - timedelta(seconds=119))
        assert feature("f.mins_since_sim_swap", history=(recent,)) == 1


class TestCurrentEventCounting:
    """Which features include the current event."""

    def test_a_counting_feature_counts_the_current_event(self) -> None:
        """f.senders_15m says "The current event also counts if it qualifies"."""
        assert feature("f.senders_15m") == 1

    def test_a_not_counting_feature_excludes_the_current_event(self) -> None:
        """f.out_count_10m says "The current event does not count"."""
        assert feature("f.out_count_10m") == 2

    def test_the_two_differ_on_the_same_history(self) -> None:
        """The clearest demonstration: same window, same key, same history."""
        assert feature("f.out_sum_30m_inc") != feature("f.out_sum_30m")

    def test_a_counting_feature_only_counts_the_current_event_when_it_qualifies(
        self,
    ) -> None:
        """The current event must be of a counted type and carry the key."""
        # A TRANSFER is not a CARD_TXN, so f.card_max_120m does not count it.
        assert feature("f.card_max_120m") == 80


# ---------------------------------------------------------------------------
# The built-in facts.
# ---------------------------------------------------------------------------


class TestBuiltins:
    """The eight built-in facts."""

    def test_account_balance(self) -> None:
        """The available balance, on money-out events only."""
        assert account_balance(CURRENT, SESSION) == 80000

    def test_account_balance_is_missing_on_a_non_money_event(self) -> None:
        login = make_event(15, "LOGIN", NOW, device_id="D-1", success=True)
        assert account_balance(login, SESSION) is None

    def test_txn_hour(self) -> None:
        """The Dhaka hour of the event."""
        assert txn_hour(CURRENT) == 23

    def test_txn_hour_is_missing_on_a_non_money_event(self) -> None:
        login = make_event(15, "LOGIN", NOW, device_id="D-1", success=True)
        assert txn_hour(login) is None

    def test_txn_geo_is_home(self) -> None:
        """geo equals home_geo exactly."""
        home = make_event(15, "TRANSFER", NOW, geo="Rajshahi", amount=1)
        assert txn_geo_is_home(home) is True
        away = make_event(15, "TRANSFER", NOW, geo="Dhaka", amount=1)
        assert txn_geo_is_home(away) is False

    def test_txn_geo_is_home_is_missing_without_a_geo(self) -> None:
        no_geo = make_event(15, "TRANSFER", NOW, amount=1)
        assert txn_geo_is_home(no_geo) is None

    def test_txn_geo_is_home_is_missing_on_a_non_money_event(self) -> None:
        login = make_event(15, "LOGIN", NOW, geo="Dhaka", device_id="D-1", success=True)
        assert txn_geo_is_home(login) is None

    def test_txn_amount_pct_of_monthly_avg(self) -> None:
        """floor(amount * 100 / max(1, avg_monthly_out))."""
        event = make_event(15, "TRANSFER", NOW, amount=15000)
        assert txn_amount_pct_of_monthly_avg(event) == 50

    def test_txn_amount_pct_rounds_down(self) -> None:
        event = make_event(15, "TRANSFER", NOW, amount=15001)
        assert txn_amount_pct_of_monthly_avg(event) == 50

    def test_txn_amount_pct_never_divides_by_zero(self) -> None:
        """max(1, avg_monthly_out) guards a zero average."""
        broke = Customer(
            id="C-3",
            segment="STUDENT",
            age_band="18-25",
            account_age_days=1,
            last_active_days=0,
            avg_monthly_out=0,
            home_geo="Dhaka",
        )
        event = make_event(15, "TRANSFER", NOW, amount=100, customer=broke)
        assert txn_amount_pct_of_monthly_avg(event) == 10000

    def test_counterparty_is_new(self) -> None:
        """first_seen is null."""
        assert counterparty_is_new(CURRENT) is True

    def test_counterparty_is_new_is_false_for_a_known_payee(self) -> None:
        known = make_event(15, "TRANSFER", NOW, counterparty=payee("X-1", "2026-01-01"))
        assert counterparty_is_new(known) is False

    def test_counterparty_is_new_is_missing_on_a_non_transfer(self) -> None:
        login = make_event(15, "LOGIN", NOW, device_id="D-1", success=True)
        assert counterparty_is_new(login) is None

    def test_counterparty_first_seen_days(self) -> None:
        """Calendar days in Dhaka, back from the event's date."""
        known = make_event(15, "TRANSFER", NOW, counterparty=payee("X-1", "2026-12-01"))
        assert counterparty_first_seen_days(known) == 9

    def test_counterparty_first_seen_days_is_missing_when_never(self) -> None:
        assert counterparty_first_seen_days(CURRENT) is None

    def test_counterparty_confirmed_fraud(self) -> None:
        """True when the payee is a confirmed fraudster."""
        session = FakeSession(confirmed_fraud_payees=frozenset({"X-1"}))
        assert counterparty_confirmed_fraud(CURRENT, session) is True

    def test_counterparty_confirmed_fraud_is_false_for_an_unknown_payee(self) -> None:
        assert counterparty_confirmed_fraud(CURRENT, SESSION) is False

    def test_counterparty_confirmed_fraud_is_missing_on_a_non_transfer(self) -> None:
        login = make_event(15, "LOGIN", NOW, device_id="D-1", success=True)
        assert counterparty_confirmed_fraud(login, SESSION) is None

    def test_counterparty_mins_since_beneficiary_add(self) -> None:
        """The beneficiary add's account must equal the payee's account."""
        add = make_event(1, "BENEFICIARY_ADD", at(30), beneficiary_account_id="X-1")
        assert counterparty_mins_since_beneficiary_add(CURRENT, (add,)) == 30

    def test_counterparty_mins_since_beneficiary_add_ignores_other_payees(self) -> None:
        """A beneficiary add for a DIFFERENT payee does not count."""
        add = make_event(1, "BENEFICIARY_ADD", at(30), beneficiary_account_id="X-9")
        assert counterparty_mins_since_beneficiary_add(CURRENT, (add,)) is None

    def test_counterparty_mins_since_beneficiary_add_is_missing_if_never(self) -> None:
        assert counterparty_mins_since_beneficiary_add(CURRENT, ()) is None

    def test_compute_builtins_returns_all_eight(self) -> None:
        builtins = compute_builtins(CURRENT, SESSION, HISTORY)
        assert set(builtins) == set(BUILTIN_KEYWORDS)


# ---------------------------------------------------------------------------
# The facts map.
# ---------------------------------------------------------------------------


def ruleset_with(*rules: CompiledRule) -> CompiledRuleset:
    """Build a compiled ruleset from rules.

    Args:
        rules: The rules.

    Returns:
        The ruleset.
    """
    return CompiledRuleset.from_rules(
        version="R-T",
        default_decision=Decision.APPROVE,
        default_reason=ReasonCode.NONE,
        rules=list(rules),
    )


def rule_reading(keyword: str, *, enabled: bool = True) -> CompiledRule:
    """Build a rule that reads exactly one fact.

    Args:
        keyword: The fact the rule reads.
        enabled: Whether the rule is enabled.

    Returns:
        The rule.
    """
    return CompiledRule(
        id="R-1",
        priority=10,
        enabled=enabled,
        condition=Leaf(fact=keyword, op="gte", value=0),
        outcome=Outcome(decision=Decision.APPROVE, reason=ReasonCode.NONE),
        stop=False,
    )


class TestFactsReadBy:
    """Which keywords the response's facts map must contain."""

    def test_an_enabled_rules_facts_are_read(self) -> None:
        ruleset = ruleset_with(rule_reading("f.out_count_10m"))
        assert facts_read_by(ruleset) == {"f.out_count_10m"}

    def test_a_disabled_rules_facts_are_not_read(self) -> None:
        """Rule Language section 1.2: "the rule is skipped completely"."""
        ruleset = ruleset_with(rule_reading("f.out_count_10m", enabled=False))
        assert facts_read_by(ruleset) == set()

    def test_event_fields_are_never_echoed(self) -> None:
        """Problem Statement section 8: "Do not echo event.* fields"."""
        ruleset = ruleset_with(rule_reading("event.amount"))
        assert facts_read_by(ruleset) == set()

    def test_a_nested_condition_is_walked(self) -> None:
        rule = CompiledRule(
            id="R-1",
            priority=10,
            enabled=True,
            condition=All(
                children=(
                    Leaf(fact="f.mins_since_sim_swap", op="lte", value=60),
                    Any_(
                        children=(
                            Leaf(fact="event.amount", op="gte", value=50000),
                            Leaf(fact="f.out_count_10m", op="gte", value=1),
                        )
                    ),
                )
            ),
            outcome=Outcome(decision=Decision.APPROVE, reason=ReasonCode.NONE),
            stop=False,
        )
        assert facts_read_by(ruleset_with(rule)) == {
            "f.mins_since_sim_swap",
            "f.out_count_10m",
        }

    def test_a_not_condition_is_walked(self) -> None:
        rule = CompiledRule(
            id="R-1",
            priority=10,
            enabled=True,
            condition=Not(child=Leaf(fact="f.last_memo", op="is_missing", value=None)),
            outcome=Outcome(decision=Decision.APPROVE, reason=ReasonCode.NONE),
            stop=False,
        )
        assert facts_read_by(ruleset_with(rule)) == {"f.last_memo"}

    def test_no_ruleset_reads_nothing(self) -> None:
        assert facts_read_by(None) == set()


class TestComputeFacts:
    """The facts map itself."""

    def test_the_map_holds_exactly_what_the_rules_read(self) -> None:
        ruleset = ruleset_with(
            rule_reading("f.out_count_10m"),
            CompiledRule(
                id="R-2",
                priority=20,
                enabled=True,
                condition=Leaf(fact="f.mins_since_sim_swap", op="lte", value=60),
                outcome=Outcome(decision=Decision.APPROVE, reason=ReasonCode.NONE),
                stop=False,
            ),
        )
        facts = compute_facts(CURRENT, HISTORY, SESSION, ruleset)
        assert set(facts) == {"f.out_count_10m", "f.mins_since_sim_swap"}

    def test_a_missing_value_is_null_in_the_map(self) -> None:
        """The map carries null for a missing value - it does not omit the key."""
        ruleset = ruleset_with(rule_reading("f.mins_since_sim_swap"))
        facts = compute_facts(CURRENT, (), SESSION, ruleset)
        assert facts == {"f.mins_since_sim_swap": None}

    def test_a_builtin_is_computed(self) -> None:
        ruleset = ruleset_with(rule_reading("txn.hour"))
        facts = compute_facts(CURRENT, HISTORY, SESSION, ruleset)
        assert facts == {"txn.hour": 23}

    def test_a_disabled_rule_contributes_nothing(self) -> None:
        ruleset = ruleset_with(rule_reading("f.out_count_10m", enabled=False))
        assert compute_facts(CURRENT, HISTORY, SESSION, ruleset) == {}

    def test_no_ruleset_gives_an_empty_map(self) -> None:
        assert compute_facts(CURRENT, HISTORY, SESSION, None) == {}


class TestNight0:
    """Night 0's expected facts map, reproduced from the pack."""

    def test_the_seq_6_facts_map(self) -> None:
        """The pack's own ground truth, computed by our own code.

        The history is in SEQ order: seqs 1-5. The grader delivers seqs 4 and
        3 AFTER seq 6, but the service buffers them and waits for the gap, so
        both are in the history when seq 6 is decided.
        """
        from tests.fixtures import night0

        events = {seq: _night0_event(seq) for seq in (1, 2, 3, 4, 5, 6)}
        history = tuple(events[seq] for seq in (1, 2, 3, 4, 5))
        current = events[6]

        ruleset = ruleset_with(
            CompiledRule(
                id="R-ATO-02",
                priority=10,
                enabled=True,
                condition=All(
                    children=(
                        Leaf(fact="f.mins_since_sim_swap", op="lte", value=60),
                        Leaf(fact="counterparty.is_new", op="eq", value=True),
                        Any_(
                            children=(
                                Leaf(fact="event.amount", op="gte", value=50000),
                                Leaf(fact="f.out_count_10m", op="gte", value=1),
                            )
                        ),
                    )
                ),
                outcome=Outcome(
                    decision=Decision.DECLINE,
                    reason=ReasonCode.ACCOUNT_TAKEOVER,
                    freeze=True,
                ),
                stop=True,
            ),
            CompiledRule(
                id="R-ATO-03",
                priority=20,
                enabled=True,
                condition=All(
                    children=(
                        Leaf(fact="f.failed_logins_45m", op="gte", value=2),
                        Leaf(fact="f.mins_since_sim_swap", op="lte", value=60),
                    )
                ),
                outcome=Outcome(
                    decision=Decision.HOLD, reason=ReasonCode.ACCOUNT_TAKEOVER, freeze=False
                ),
                stop=False,
            ),
        )

        facts = compute_facts(current, history, FakeSession(), ruleset)
        assert facts == {
            "f.mins_since_sim_swap": 15,
            "counterparty.is_new": True,
            "f.out_count_10m": 0,
            "f.failed_logins_45m": 2,
        }
        assert facts == night0.expected_response(6)["facts"]


def _night0_event(seq: int) -> Event:
    """Build the event of a Night 0 seq.

    Args:
        seq: The seq.

    Returns:
        The event.
    """
    from tests.fixtures import night0

    raw = night0.event(seq)
    customer_raw = raw.get("customer")
    counterparty_raw = raw.get("counterparty")
    return Event(
        session_id=raw["session_id"],
        seq=raw["seq"],
        type=raw["type"],
        ts=parse_timestamp(raw["ts"]),
        received_at=parse_timestamp(raw["received_at"]),
        customer=Customer(**customer_raw) if customer_raw else None,
        account_id=raw.get("account_id"),
        amount=raw.get("amount"),
        memo=raw.get("memo"),
        device_id=raw.get("device_id"),
        geo=raw.get("geo"),
        rail=raw.get("rail"),
        success=raw.get("success"),
        counterparty=Counterparty(**counterparty_raw) if counterparty_raw else None,
    )


class TestValueOf:
    """The dotted-path reader."""

    def test_reads_a_nested_path(self) -> None:
        assert value_of(CURRENT, "event.customer.segment") == "SALARIED"

    def test_an_absent_path_is_none(self) -> None:
        assert value_of(CURRENT, "event.rail") is None

    def test_an_empty_string_is_present(self) -> None:
        """Rule Language section 1.5: an empty string IS present."""
        event = make_event(1, "TRANSFER", NOW, memo="")
        assert value_of(event, "event.memo") == ""

    def test_a_null_nested_block_is_none(self) -> None:
        assert value_of(CURRENT, "event.merchant.category") is None

    def test_a_non_event_path_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            value_of(CURRENT, "customer.segment")
