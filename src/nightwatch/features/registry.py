"""The keyword table: every keyword a rule may use, and exactly what it means.

Why this exists: Rule Language section 2 is the authority on what a rule may say.
"Every keyword a rule can use, and what it means. Link each phrase of a rule's
text to one row, and use the keyword in your compiled rule and in facts. A rule
can only use what this table defines (Section 1.6, item 5)."

This module is the single source of truth for that table. The compiler reads it to
know which words a rule may use; the evaluator reads it to know which features
exist and how to compute them; the tests read it to prove we transcribed the
PDF correctly. There is exactly one copy of the table in the codebase, so there
is exactly one place for a transcription error to hide.

The ``Meaning`` column is transcribed VERBATIM from the PDF (Rule Language
section 2, pages 9-14). It is not paraphrased, because the Meaning column is
also the specification: "Number of earlier card payments (CARD_TXN) of the same
card (card_id), whose time is in the 30 minutes before this event (both ends of
the window included). The current event does not count. 0 if none." says
everything the implementation needs to say, in the order it needs to say it.

The feature metadata is NOT hand-typed. It is parsed out of the Meaning text by
:func:`_derive_feature_spec`, which reads the Meaning the way a careful human
reader does and pulls out:

* the counting event types, from the parenthesised list ``(TRANSFER, MFS_CASHOUT)``;
* the shared key, from the ``of the same account (account_id)`` clause;
* the window, from the ``in the N minutes before this event`` clause;
* whether the current event counts, from the sentence that says so;
* the value when nothing counts, from the trailing ``0 if none`` / ``Missing if
  none``.

Deriving rather than transcribing twice means a typo in the Meaning text cannot
silently disagree with the semantics: the semantics are *of* the Meaning text.
The one thing that is still declared by hand is the family (which of the six
generic shapes a feature has), because that is a judgement about structure that
no amount of prose parsing should make.

The registry is a frozen module-level constant, validated at import time. A
duplicate keyword, a missing Meaning or a feature with no family is a
programming error and must stop the process, not reach the grader.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final, Literal

#: The three kinds of keyword the table defines.
#:
#: Rule Language section 1.6 distinguishes them: a fact is either a field of
#: the current event, a built-in fact computed from the event and the session,
#: or a feature computed from the night's history.
KeywordKind = Literal["event_field", "builtin", "feature"]

#: The six generic feature shapes.
#:
#: Every feature in the table is one of these, so the semantics live in one
#: place and the table selects among them rather than restating them.
Family = Literal[
    "count_events",
    "count_distinct",
    "sum_amount",
    "max_amount",
    "last_event",
    "mins_since",
]

#: The families whose empty result is 0 rather than missing.
#:
#: Rule Language section 1.5 (and the Meaning column of each count row) say
#: "0 if none" for counts and sums, and "Missing if none" for maxes, lasts and
#: since-features. The distinction is mechanical: a count or a sum has a
#: sensible zero, a maximum over an empty set does not.
_ZERO_WHEN_EMPTY: Final[frozenset[Family]] = frozenset(
    {"count_events", "count_distinct", "sum_amount"}
)


@dataclass(frozen=True, slots=True)
class Filter:
    """A condition a past event must satisfy to be counted.

    The Meaning column expresses these in prose: "whose event.amount is at least
    10000", "whose event.success equals false", "whose
    event.counterparty.first_seen is missing or null".

    Attributes:
        path: The dotted path into the event the filter reads.
        op: The comparison to apply: ``gte``, ``lte``, ``eq``, ``is_missing``.
        value: The value to compare against, or None for ``is_missing``.
    """

    path: str
    op: str
    value: object = None


@dataclass(frozen=True, slots=True)
class KeywordSpec:
    """One row of the keyword table.

    Attributes:
        keyword: The keyword itself, e.g. ``"f.out_count_10m"``.
        kind: Which of the three kinds of keyword this is.
        meaning: The Meaning column, VERBATIM from the PDF.
        path: For an event field, the dotted path into the event.
        family: For a feature, which of the six generic shapes it has.
        value_type: The type of the feature's value.
        window_minutes: The feature's window, in minutes.
        event_types: The event types the feature counts.
        key_path: The dotted path of the key the feature shares with the current
            event.
        current_counts: Whether the current event also counts.
        filters: Extra conditions a past event must satisfy.
        empty_value: What the feature yields when nothing matches.
        selector: For a ``last_event`` feature, the field the result is read
            from (e.g. ``"event.memo"``); for a ``count_distinct`` feature, the
            field whose distinct values are counted. None otherwise.
    """

    keyword: str
    kind: KeywordKind
    meaning: str
    path: str | None = None
    family: Family | None = None
    value_type: str | None = None
    window_minutes: int | None = None
    event_types: tuple[str, ...] = ()
    key_path: str | None = None
    current_counts: bool = False
    filters: tuple[Filter, ...] = ()
    empty_value: int | None = 0
    selector: str | None = None

    @property
    def is_feature(self) -> bool:
        """Whether this row is a feature."""
        return self.kind == "feature"

    @property
    def is_builtin(self) -> bool:
        """Whether this row is a built-in fact."""
        return self.kind == "builtin"


# ---------------------------------------------------------------------------
# The event fields, from Rule Language section 2, page 10-11.
#
# "Event fields. Read from the current event. A field the event does not have is
# missing."
#
# The Meaning column is verbatim.
# ---------------------------------------------------------------------------

_EVENT_FIELDS: Final[tuple[tuple[str, str], ...]] = (
    (
        "event.type",
        "The event type, one of the event types above.",
    ),
    (
        "event.amount",
        "The amount in whole Taka (money events).",
    ),
    (
        "event.account_id",
        "The customer’s own account at the bank (money events).",
    ),
    (
        "event.customer.id",
        "The customer.",
    ),
    (
        "event.customer.segment",
        "The customer’s segment: STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY or GENERAL.",
    ),
    (
        "event.customer.age_band",
        "The customer’s age band: 18-25, 26-35, 36-45, 46-59 or 60+.",
    ),
    (
        "event.customer.account_age_days",
        "Days since the customer’s account was opened.",
    ),
    (
        "event.customer.last_active_days",
        "Days since the customer was last active before tonight.",
    ),
    (
        "event.customer.avg_monthly_out",
        "The customer’s average monthly outgoing amount in Taka.",
    ),
    (
        "event.customer.home_geo",
        "The customer’s usual city or district.",
    ),
    (
        "event.geo",
        "Where this event was made (transfer, MFS cash-out, login).",
    ),
    (
        "event.device_id",
        "The device used (transfer, login, password reset).",
    ),
    (
        "event.rail",
        "The transfer rail: NPSB, BEFTN, RTGS or INTERNAL.",
    ),
    (
        "event.memo",
        "Free text the customer wrote on a transfer or MFS cash-out; may be absent or null.",
    ),
    (
        "event.counterparty.account_id",
        "The payee’s account (transfer).",
    ),
    (
        "event.counterparty.bank",
        "The payee’s bank (transfer).",
    ),
    (
        "event.counterparty.name",
        "The payee’s name (transfer).",
    ),
    (
        "event.counterparty.first_seen",
        "The date this customer first paid this payee, or null if never (transfer).",
    ),
    (
        "event.agent_id",
        "The MFS agent who paid the cash out.",
    ),
    (
        "event.card_id",
        "The card used (card payment).",
    ),
    (
        "event.merchant.id",
        "The merchant (card payment).",
    ),
    (
        "event.merchant.category",
        "What the merchant sells, e.g. GROCERY (card payment).",
    ),
    (
        "event.merchant.country",
        "The merchant’s country, e.g. BD (card payment).",
    ),
    (
        "event.entry_mode",
        "How the card was used: ONLINE or POS.",
    ),
    (
        "event.biller_category",
        "What kind of bill, e.g. ELECTRICITY (bill payment).",
    ),
    (
        "event.source",
        "Who paid the salary (salary credit).",
    ),
    (
        "event.source_country",
        "Where the remittance came from (incoming remittance).",
    ),
    (
        "event.success",
        "Whether the login worked (login).",
    ),
    (
        "event.old_device_id",
        "The device before the change (device change).",
    ),
    (
        "event.new_device_id",
        "The device after the change (device change).",
    ),
    (
        "event.method",
        "How the password was reset, e.g. SMS_OTP or CALL_CENTER (password reset).",
    ),
    (
        "event.beneficiary.account_id",
        "The account saved as a payee (beneficiary add).",
    ),
    (
        "event.beneficiary.bank",
        "The saved payee’s bank (beneficiary add).",
    ),
    (
        "event.beneficiary.name",
        "The saved payee’s name (beneficiary add).",
    ),
    (
        "event.ref_seq",
        "The seq of the earlier event the verdict is about (analyst verdict).",
    ),
    (
        "event.verdict",
        "FRAUD or LEGIT (analyst verdict).",
    ),
)


# ---------------------------------------------------------------------------
# The built-in facts, from Rule Language section 2, page 11.
#
# "Built-in facts" - eight rows. The Meaning column is verbatim.
# ---------------------------------------------------------------------------

_BUILTINS: Final[tuple[tuple[str, str], ...]] = (
    (
        "account.balance",
        "What the customer could still spend from account_id just before this event. "
        "Money-out events only.",
    ),
    (
        "txn.hour",
        "The hour a clock in Dhaka showed when the event happened, 0-23. Money-out events only.",
    ),
    (
        "txn.geo_is_home",
        "Whether geo is exactly customer.home_geo. Money-out events that carry a geo; "
        "missing on the others.",
    ),
    (
        "txn.amount_pct_of_monthly_avg",
        "floor(amount x 100 / max(1, avg_monthly_out)). Money-out events only.",
    ),
    (
        "counterparty.is_new",
        "Whether this is a transfer to a payee this customer has never paid before: "
        "first_seen is null. Transfers only; missing on every other event.",
    ),
    (
        "counterparty.first_seen_days",
        "How many days ago, counted on a calendar in Dhaka, the customer first paid this "
        "payee. Missing if first_seen is null. Transfers only.",
    ),
    (
        "counterparty.confirmed_fraud",
        "Whether the bank’s analysts have confirmed this payee as a fraudster (a FRAUD "
        "verdict on an earlier transfer to it). Transfers only.",
    ),
    (
        "counterparty.mins_since_beneficiary_add",
        "Full minutes that had passed, when this event happened, since this customer last "
        "added this payee as a beneficiary (beneficiary.account_id equal to "
        "counterparty.account_id). Missing if never. Transfers only.",
    ),
)


# ---------------------------------------------------------------------------
# The features, from Rule Language section 2, pages 11-14.
#
# Each entry is (keyword, family, meaning). The family is the ONLY hand-written
# part of a feature's semantics; everything else is derived from the meaning by
# _derive_feature_spec.
# ---------------------------------------------------------------------------

#: The event types a feature may count, spelled the way the PDF spells them.
_OUT_TYPES: Final[tuple[str, ...]] = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")

_FEATURES: Final[tuple[tuple[str, Family, str], ...]] = (
    (
        "f.agents_90m",
        "count_distinct",
        "Number of different values of event.agent_id (values of different types differ) "
        "among the earlier MFS cash-outs (MFS_CASHOUT) of the same account (account_id), "
        "whose time is in the 90 minutes before this event (both ends of the window "
        "included). The current event also counts if it qualifies. 0 if none.",
    ),
    (
        "f.bills_20m",
        "count_events",
        "Number of earlier bill payments (BILL_PAY) of the same account (account_id), whose "
        "time is in the 20 minutes before this event (both ends of the window included). "
        "The current event does not count. 0 if none.",
    ),
    (
        "f.card_30m",
        "count_events",
        "Number of earlier card payments (CARD_TXN) of the same card (card_id), whose time "
        "is in the 30 minutes before this event (both ends of the window included). The "
        "current event does not count. 0 if none.",
    ),
    (
        "f.card_cnt_5m",
        "count_events",
        "Number of earlier card payments (CARD_TXN) of the same card (card_id), whose time "
        "is in the 5 minutes before this event (both ends of the window included). The "
        "current event does not count. 0 if none.",
    ),
    (
        "f.card_count_10m",
        "count_events",
        "Number of earlier card payments (CARD_TXN) of the same card (card_id), whose time "
        "is in the 10 minutes before this event (both ends of the window included). The "
        "current event does not count. 0 if none.",
    ),
    (
        "f.card_max_120m",
        "max_amount",
        "Largest event.amount among the earlier card payments (CARD_TXN) of the same card "
        "(card_id), whose time is in the 120 minutes before this event (both ends of the "
        "window included). The current event also counts if it qualifies. Missing if none.",
    ),
    (
        "f.card_max_30m",
        "max_amount",
        "Largest event.amount among the earlier card payments (CARD_TXN) of the same card "
        "(card_id), whose time is in the 30 minutes before this event (both ends of the "
        "window included). The current event does not count. Missing if none.",
    ),
    (
        "f.card_txn_15m",
        "count_events",
        "Number of earlier card payments (CARD_TXN) of the same card (card_id), whose time "
        "is in the 15 minutes before this event (both ends of the window included). The "
        "current event does not count. 0 if none.",
    ),
    (
        "f.cash_count_60m",
        "count_events",
        "Number of earlier MFS cash-outs (MFS_CASHOUT) of the same customer (customer.id), "
        "whose time is in the 60 minutes before this event (both ends of the window "
        "included). The current event does not count. 0 if none.",
    ),
    (
        "f.cash_max_45m",
        "max_amount",
        "Largest event.amount among the earlier MFS cash-outs (MFS_CASHOUT) of the same "
        "account (account_id), whose time is in the 45 minutes before this event (both ends "
        "of the window included). The current event does not count. Missing if none.",
    ),
    (
        "f.cashouts_10m",
        "count_events",
        "Number of earlier MFS cash-outs (MFS_CASHOUT) of the same account (account_id), "
        "whose time is in the 10 minutes before this event (both ends of the window "
        "included). The current event does not count. 0 if none.",
    ),
    (
        "f.cp_senders_30m",
        "count_distinct",
        "Number of different values of event.account_id (values of different types differ) "
        "among the earlier transfers (TRANSFER) of the same payee account "
        "(counterparty.account_id), whose time is in the 30 minutes before this event (both "
        "ends of the window included). The current event also counts if it qualifies. "
        "0 if none.",
    ),
    (
        "f.cust_amt_60m",
        "sum_amount",
        "Sum of event.amount over the earlier transfers or logins (TRANSFER, LOGIN) of the "
        "same customer (customer.id), whose time is in the 60 minutes before this event (both "
        "ends of the window included); events without event.amount are skipped. The current "
        "event does not count. 0 if none.",
    ),
    (
        "f.dev_big_60m",
        "count_events",
        "Number of earlier transfers or MFS cash-outs (TRANSFER, MFS_CASHOUT) of the same "
        "device (device_id) whose event.amount is at least 10000, whose time is in the 60 "
        "minutes before this event (both ends of the window included). The current event "
        "does not count. 0 if none.",
    ),
    (
        "f.dev_fail_30m",
        "count_events",
        "Number of earlier logins (LOGIN) of the same device (device_id) whose "
        "event.success equals false, whose time is in the 30 minutes before this event (both "
        "ends of the window included). The current event does not count. 0 if none.",
    ),
    (
        "f.dev_people_60m",
        "count_distinct",
        "Number of different values of event.customer.id (values of different types differ) "
        "among the earlier logins or transfers (LOGIN, TRANSFER) of the same device "
        "(device_id), whose time is in the 60 minutes before this event (both ends of the "
        "window included). The current event does not count. 0 if none.",
    ),
    (
        "f.devices_60m",
        "count_distinct",
        "Number of different values of event.device_id (values of different types differ) "
        "among the earlier logins (LOGIN) of the same customer (customer.id), whose time is "
        "in the 60 minutes before this event (both ends of the window included). The "
        "current event does not count. 0 if none.",
    ),
    (
        "f.failed_25m",
        "count_events",
        "Number of earlier logins (LOGIN) of the same customer (customer.id) whose "
        "event.success equals false, whose time is in the 25 minutes before this event (both "
        "ends of the window included). The current event does not count. 0 if none.",
    ),
    (
        "f.failed_logins_20m",
        "count_events",
        "Number of earlier logins (LOGIN) of the same customer (customer.id) whose "
        "event.success equals false, whose time is in the 20 minutes before this event (both "
        "ends of the window included). The current event does not count. 0 if none.",
    ),
    (
        "f.failed_logins_30m",
        "count_events",
        "Number of earlier logins (LOGIN) of the same customer (customer.id) whose "
        "event.success equals false, whose time is in the 30 minutes before this event (both "
        "ends of the window included). The current event does not count. 0 if none.",
    ),
    (
        "f.failed_logins_45m",
        "count_events",
        "Number of earlier logins (LOGIN) of the same customer (customer.id) whose "
        "event.success equals false, whose time is in the 45 minutes before this event (both "
        "ends of the window included). The current event does not count. 0 if none.",
    ),
    (
        "f.failed_logins_60m",
        "count_events",
        "Number of earlier logins (LOGIN) of the same customer (customer.id) whose "
        "event.success equals false, whose time is in the 60 minutes before this event (both "
        "ends of the window included). The current event does not count. 0 if none.",
    ),
    (
        "f.last_memo",
        "last_event",
        "The event.memo of the latest earlier event among the transfers (TRANSFER) of the "
        "same account (account_id). Missing if there is none, or if that event has no "
        "event.memo.",
    ),
    (
        "f.last_out_memo",
        "last_event",
        "The event.memo of the latest earlier event among the transfers or MFS cash-outs "
        "(TRANSFER, MFS_CASHOUT) of the same account (account_id). Missing if there is "
        "none, or if that event has no event.memo.",
    ),
    (
        "f.last_reset_method",
        "last_event",
        "The event.method of the latest earlier event among the password resets "
        "(PASSWORD_RESET) of the same customer (customer.id). Missing if there is none, or "
        "if that event has no event.method.",
    ),
    (
        "f.mins_since_device_change",
        "mins_since",
        "Whole minutes, rounded down, from the latest earlier event among the device "
        "changes (DEVICE_CHANGE) of the same customer (customer.id) to this event. Missing "
        "if there is none.",
    ),
    (
        "f.mins_since_fail",
        "mins_since",
        "Whole minutes, rounded down, from the latest earlier event among the logins "
        "(LOGIN) of the same customer (customer.id) whose event.success equals false to this "
        "event. Missing if there is none.",
    ),
    (
        "f.mins_since_login",
        "mins_since",
        "Whole minutes, rounded down, from the latest earlier event among the logins "
        "(LOGIN) of the same customer (customer.id) whose event.success equals true to this "
        "event. Missing if there is none.",
    ),
    (
        "f.mins_since_out",
        "mins_since",
        "Whole minutes, rounded down, from the latest earlier event among the transfers, "
        "MFS cash-outs, card payments or bill payments (TRANSFER, MFS_CASHOUT, CARD_TXN, "
        "BILL_PAY) of the same account (account_id) to this event. Missing if there is "
        "none.",
    ),
    (
        "f.mins_since_reset",
        "mins_since",
        "Whole minutes, rounded down, from the latest earlier event among the password "
        "resets (PASSWORD_RESET) of the same customer (customer.id) to this event. Missing "
        "if there is none.",
    ),
    (
        "f.mins_since_sim_swap",
        "mins_since",
        "Whole minutes, rounded down, from the latest earlier event among the SIM swaps "
        "(SIM_SWAP) of the same customer (customer.id) to this event. Missing if there is "
        "none.",
    ),
    (
        "f.new_device",
        "last_event",
        "The event.new_device_id of the latest earlier event among the device changes "
        "(DEVICE_CHANGE) of the same customer (customer.id). Missing if there is none, or if "
        "that event has no event.new_device_id.",
    ),
    (
        "f.out_cnt_60m",
        "count_events",
        "Number of earlier transfers, MFS cash-outs, card payments or bill payments "
        "(TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of the same account (account_id), "
        "whose time is in the 60 minutes before this event (both ends of the window "
        "included). The current event does not count. 0 if none.",
    ),
    (
        "f.out_count_10m",
        "count_events",
        "Number of earlier transfers, MFS cash-outs, card payments or bill payments "
        "(TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of the same account (account_id), "
        "whose time is in the 10 minutes before this event (both ends of the window "
        "included). The current event does not count. 0 if none.",
    ),
    (
        "f.out_count_15m",
        "count_events",
        "Number of earlier transfers, MFS cash-outs, card payments or bill payments "
        "(TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of the same account (account_id), "
        "whose time is in the 15 minutes before this event (both ends of the window "
        "included). The current event does not count. 0 if none.",
    ),
    (
        "f.out_count_20m",
        "count_events",
        "Number of earlier transfers, MFS cash-outs, card payments or bill payments "
        "(TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of the same account (account_id), "
        "whose time is in the 20 minutes before this event (both ends of the window "
        "included). The current event does not count. 0 if none.",
    ),
    (
        "f.out_count_25m",
        "count_events",
        "Number of earlier transfers, MFS cash-outs, card payments or bill payments "
        "(TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of the same account (account_id), "
        "whose time is in the 25 minutes before this event (both ends of the window "
        "included). The current event does not count. 0 if none.",
    ),
    (
        "f.out_count_30m",
        "count_events",
        "Number of earlier transfers, MFS cash-outs, card payments or bill payments "
        "(TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of the same account (account_id), "
        "whose time is in the 30 minutes before this event (both ends of the window "
        "included). The current event does not count. 0 if none.",
    ),
    (
        "f.out_new_sum_90m",
        "sum_amount",
        "Sum of event.amount over the earlier transfers (TRANSFER) of the same account "
        "(account_id) whose event.counterparty.first_seen is missing or null, whose time "
        "is in the 90 minutes before this event (both ends of the window included); events "
        "without event.amount are skipped. The current event does not count. 0 if none.",
    ),
    (
        "f.out_sum_30m_inc",
        "sum_amount",
        "Sum of event.amount over the earlier transfers, MFS cash-outs, card payments or "
        "bill payments (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of the same account "
        "(account_id), whose time is in the 30 minutes before this event (both ends of the "
        "window included); events without event.amount are skipped. The current event also "
        "counts if it qualifies. 0 if none.",
    ),
    (
        "f.out_sum_15m",
        "sum_amount",
        "Sum of event.amount over the earlier transfers, MFS cash-outs, card payments or "
        "bill payments (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of the same account "
        "(account_id), whose time is in the 15 minutes before this event (both ends of the "
        "window included); events without event.amount are skipped. The current event does "
        "not count. 0 if none.",
    ),
    (
        "f.out_sum_30m",
        "sum_amount",
        "Sum of event.amount over the earlier transfers, MFS cash-outs, card payments or "
        "bill payments (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of the same account "
        "(account_id), whose time is in the 30 minutes before this event (both ends of the "
        "window included); events without event.amount are skipped. The current event does "
        "not count. 0 if none.",
    ),
    (
        "f.out_sum_60m",
        "sum_amount",
        "Sum of event.amount over the earlier transfers, MFS cash-outs, card payments or "
        "bill payments (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of the same account "
        "(account_id), whose time is in the 60 minutes before this event (both ends of the "
        "window included); events without event.amount are skipped. The current event does "
        "not count. 0 if none.",
    ),
    (
        "f.out_sum_90m",
        "sum_amount",
        "Sum of event.amount over the earlier transfers, MFS cash-outs, card payments or "
        "bill payments (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY) of the same account "
        "(account_id), whose time is in the 90 minutes before this event (both ends of the "
        "window included); events without event.amount are skipped. The current event does "
        "not count. 0 if none.",
    ),
    (
        "f.payers_60m",
        "count_distinct",
        "Number of different values of event.account_id (values of different types differ) "
        "among the earlier transfers (TRANSFER) of the same payee account "
        "(counterparty.account_id), whose time is in the 60 minutes before this event (both "
        "ends of the window included). The current event does not count. 0 if none.",
    ),
    (
        "f.senders_15m",
        "count_distinct",
        "Number of different values of event.account_id (values of different types differ) "
        "among the earlier transfers (TRANSFER) of the same payee account "
        "(counterparty.account_id), whose time is in the 15 minutes before this event (both "
        "ends of the window included). The current event also counts if it qualifies. "
        "0 if none.",
    ),
    (
        "f.senders_to_cp_60m",
        "count_distinct",
        "Number of different values of event.account_id (values of different types differ) "
        "among the earlier transfers (TRANSFER) of the same payee account "
        "(counterparty.account_id), whose time is in the 60 minutes before this event (both "
        "ends of the window included). The current event also counts if it qualifies. "
        "0 if none.",
    ),
    (
        "f.small_card_10m",
        "count_events",
        "Number of earlier card payments (CARD_TXN) of the same card (card_id) whose "
        "event.amount is at most 100, whose time is in the 10 minutes before this event (both "
        "ends of the window included). The current event does not count. 0 if none.",
    ),
    (
        "f.tr_max_60m",
        "max_amount",
        "Largest event.amount among the earlier transfers (TRANSFER) of the same account "
        "(account_id), whose time is in the 60 minutes before this event (both ends of the "
        "window included). The current event does not count. Missing if none.",
    ),
)


# ---------------------------------------------------------------------------
# Deriving a feature's semantics from its Meaning text.
#
# The Meaning column is the specification, so we read it rather than restate it.
# Each pattern below matches one clause the PDF uses consistently across the
# feature rows.
# ---------------------------------------------------------------------------

#: "in the N minutes before this event" - the window.
_WINDOW_RE = re.compile(r"in the (\d+) minutes before this event")

#: "of the same account (account_id)" / "(customer.id)" / "(card_id)" / "(device_id)"
#: / "(counterparty.account_id)" - the shared key.
_KEY_RE = re.compile(r"of the same (?:payee account|account|customer|card|device) \(([^)]+)\)")

#: The parenthesised list of event types the feature counts, e.g.
#: "(TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY)".
_TYPES_RE = re.compile(r"\(([A-Z_]+(?:, [A-Z_]+)*)\)")

#: "The current event also counts if it qualifies."
_CURRENT_COUNTS_RE = re.compile(r"The current event also counts if it qualifies\.")

#: "whose event.amount is at least 10000" / "is at most 100" / "equals false" /
#: "equals true" / "is missing or null".
_FILTER_RE = re.compile(
    r"whose event\.(?P<path>[a-z_.]+) "
    r"(?P<op>is at least|is at most|equals|is missing or null|is missing) "
    r"(?P<value>[a-z]+|\d+)?"
)

#: "The event.memo of the latest earlier event" - what a last_event feature returns.
_LAST_SELECTOR_RE = re.compile(r"The (event\.[a-z_.]+) of the latest earlier event")

#: "Number of different values of event.agent_id (values of different types
#: differ)" - the field a count_distinct feature counts distinct values of.
_DISTINCT_FIELD_RE = re.compile(r"Number of different values of (event\.[a-z_.]+)")

#: "whose event.success equals false" - a filter on the success flag.
_SUCCESS_FALSE_RE = re.compile(r"whose event\.success equals false")
_SUCCESS_TRUE_RE = re.compile(r"whose event\.success equals true")

#: "whose event.counterparty.first_seen is missing or null" - a filter.
_FIRST_SEEN_MISSING_RE = re.compile(r"whose event\.counterparty\.first_seen is missing or null")


def _parse_filter(meaning: str) -> tuple[Filter, ...]:
    """Pull the filters out of a Meaning column.

    The PDF expresses filters in exactly four ways, and this handles each:
    "whose event.amount is at least 10000", "whose event.amount is at most 100",
    "whose event.success equals false" (or true), and "whose
    event.counterparty.first_seen is missing or null".

    Args:
        meaning: The Meaning column of a feature.

    Returns:
        The filters, in the order the PDF states them.
    """
    filters: list[Filter] = []
    if _FIRST_SEEN_MISSING_RE.search(meaning):
        filters.append(Filter(path="event.counterparty.first_seen", op="is_missing"))
    amount_match = re.search(r"whose event\.amount is at (least|most) (\d+)", meaning)
    if amount_match is not None:
        direction = amount_match.group(1)
        operator = "gte" if direction == "least" else "lte"
        filters.append(Filter(path="event.amount", op=operator, value=int(amount_match.group(2))))
    if _SUCCESS_FALSE_RE.search(meaning):
        filters.append(Filter(path="event.success", op="eq", value=False))
    elif _SUCCESS_TRUE_RE.search(meaning):
        filters.append(Filter(path="event.success", op="eq", value=True))
    return tuple(filters)


def _parse_event_types(meaning: str) -> tuple[str, ...]:
    """Pull the counting event types out of a Meaning column.

    The PDF writes them as a parenthesised list right after the noun: "among
    the earlier MFS cash-outs (MFS_CASHOUT)", "over the earlier transfers or
    logins (TRANSFER, LOGIN)", "among the earlier transfers, MFS cash-outs, card
    payments or bill payments (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY)".

    The parenthesised list is the authoritative one - the prose before it is
    the human-readable name of the same thing.

    Args:
        meaning: The Meaning column of a feature.

    Returns:
        The event types the feature counts.
    """
    match = _TYPES_RE.search(meaning)
    if match is None:
        raise ValueError(f"no event types in meaning: {meaning!r}")
    return tuple(part.strip() for part in match.group(1).split(","))


def _parse_window(meaning: str) -> int:
    """Pull the window out of a Meaning column.

    Args:
        meaning: The Meaning column of a feature.

    Returns:
        The window in minutes.

    Raises:
        ValueError: If the Meaning states no window.
    """
    match = _WINDOW_RE.search(meaning)
    if match is None:
        raise ValueError(f"no window in meaning: {meaning!r}")
    return int(match.group(1))


def _parse_key(meaning: str) -> str:
    """Pull the shared key out of a Meaning column.

    Args:
        meaning: The Meaning column of a feature.

    Returns:
        The dotted path of the key, e.g. ``"event.account_id"``.

    Raises:
        ValueError: If the Meaning states no shared key.
    """
    match = _KEY_RE.search(meaning)
    if match is None:
        raise ValueError(f"no shared key in meaning: {meaning!r}")
    path = match.group(1)
    if not path.startswith("event."):
        path = f"event.{path}"
    return path


def _parse_empty_value(meaning: str) -> int | None:
    """Whether a feature yields 0 or a missing value when nothing matches.

    The PDF says "0 if none" for counts and sums, and "Missing if none" for
    maxes, lasts and since-features.

    Args:
        meaning: The Meaning column of a feature.

    Returns:
        0 if the feature yields zero, or None if the feature is missing.
    """
    return 0 if "0 if none" in meaning else None


def _derive_feature_spec(keyword: str, family: Family, meaning: str) -> KeywordSpec:
    """Build a feature's spec by reading its Meaning column.

    Args:
        keyword: The feature's keyword.
        family: Which of the six generic shapes the feature has.
        meaning: The Meaning column, verbatim from the PDF.

    Returns:
        The derived spec.
    """
    if family in ("last_event", "mins_since"):
        # A last/since feature has no window: it looks at the WHOLE history, and
        # the "latest" is chosen by ts. The PDF's wording says "the latest
        # earlier event among the ...", with no window clause.
        event_types = _parse_event_types(meaning)
        key_path = _parse_key(meaning)
        filters = _parse_filter(meaning)
        selector = None
        if family == "last_event":
            selector_match = _LAST_SELECTOR_RE.search(meaning)
            if selector_match is None:
                raise ValueError(f"no selector in meaning: {meaning!r}")
            selector = selector_match.group(1)
        return KeywordSpec(
            keyword=keyword,
            kind="feature",
            meaning=meaning,
            family=family,
            value_type="string" if family == "last_event" else "integer",
            window_minutes=None,
            event_types=event_types,
            key_path=key_path,
            current_counts=False,
            filters=filters,
            empty_value=_parse_empty_value(meaning),
            selector=selector,
        )

    window = _parse_window(meaning)
    event_types = _parse_event_types(meaning)
    key_path = _parse_key(meaning)
    filters = _parse_filter(meaning)
    current_counts = _CURRENT_COUNTS_RE.search(meaning) is not None
    selector = None
    if family == "count_distinct":
        distinct_match = _DISTINCT_FIELD_RE.search(meaning)
        if distinct_match is None:
            raise ValueError(f"no distinct field in meaning: {meaning!r}")
        selector = distinct_match.group(1)
    return KeywordSpec(
        keyword=keyword,
        kind="feature",
        meaning=meaning,
        family=family,
        value_type="integer",
        window_minutes=window,
        event_types=event_types,
        key_path=key_path,
        current_counts=current_counts,
        filters=filters,
        empty_value=_parse_empty_value(meaning),
        selector=selector,
    )


def _build_registry() -> dict[str, KeywordSpec]:
    """Build the keyword table.

    Returns:
        A mapping from keyword to spec, with every row of the PDF's section 2.
    """
    table: dict[str, KeywordSpec] = {}
    for path, meaning in _EVENT_FIELDS:
        table[path] = KeywordSpec(keyword=path, kind="event_field", meaning=meaning, path=path)
    for keyword, meaning in _BUILTINS:
        table[keyword] = KeywordSpec(keyword=keyword, kind="builtin", meaning=meaning)
    for keyword, family, meaning in _FEATURES:
        table[keyword] = _derive_feature_spec(keyword, family, meaning)
    return table


def _validate(table: dict[str, KeywordSpec]) -> None:
    """Check the table for the mistakes that would corrupt a night.

    Args:
        table: The keyword table.

    Raises:
        ValueError: If the table is malformed.
    """
    if len(table) != len(_EVENT_FIELDS) + len(_BUILTINS) + len(_FEATURES):
        raise ValueError("duplicate keyword in the registry")

    for keyword, spec in table.items():
        if spec.keyword != keyword:
            raise ValueError(f"registry key {keyword!r} does not match spec {spec.keyword!r}")
        if not spec.meaning.strip():
            raise ValueError(f"{keyword} has no meaning")
        if spec.kind == "event_field":
            if spec.path != keyword:
                raise ValueError(f"{keyword} has path {spec.path!r}")
        elif spec.kind == "builtin":
            if spec.path is not None or spec.family is not None:
                raise ValueError(f"{keyword} is a builtin but carries feature metadata")
        else:
            if spec.family is None:
                raise ValueError(f"{keyword} has no family")
            if not spec.event_types:
                raise ValueError(f"{keyword} counts no event types")
            if spec.key_path is None:
                raise ValueError(f"{keyword} has no shared key")
            if (
                spec.family in ("count_events", "count_distinct", "sum_amount", "max_amount")
                and spec.window_minutes is None
            ):
                raise ValueError(f"{keyword} has no window")
            if spec.family in _ZERO_WHEN_EMPTY:
                if spec.empty_value != 0:
                    raise ValueError(f"{keyword} should be 0 when empty")
            elif spec.empty_value is not None:
                raise ValueError(f"{keyword} should be missing when empty")


#: The keyword table. Frozen, validated at import time.
#:
#: This is THE table: the compiler, the evaluator and the tests all read it.
KEYWORD_TABLE: Final[dict[str, KeywordSpec]] = _build_registry()

_validate(KEYWORD_TABLE)

#: The keywords of each kind, in table order.
EVENT_FIELD_KEYWORDS: Final[tuple[str, ...]] = tuple(
    keyword for keyword, spec in KEYWORD_TABLE.items() if spec.kind == "event_field"
)

BUILTIN_KEYWORDS: Final[tuple[str, ...]] = tuple(
    keyword for keyword, spec in KEYWORD_TABLE.items() if spec.kind == "builtin"
)

FEATURE_KEYWORDS: Final[tuple[str, ...]] = tuple(
    keyword for keyword, spec in KEYWORD_TABLE.items() if spec.kind == "feature"
)

#: Every keyword the table defines.
ALL_KEYWORDS: Final[frozenset[str]] = frozenset(KEYWORD_TABLE)


def is_known(keyword: str) -> bool:
    """Whether a keyword is in the table.

    Rule Language section 1.6, item 5: "A rule that mentions something the table
    does not define (a risk score, a count over a window the table doesn't have)
    reads a missing fact. Never compute it yourself."

    Args:
        keyword: The keyword to look up.

    Returns:
        True if the table defines it.
    """
    return keyword in KEYWORD_TABLE


def spec_for(keyword: str) -> KeywordSpec | None:
    """Look up a keyword's spec.

    Args:
        keyword: The keyword to look up.

    Returns:
        The spec, or None if the table does not define the keyword.
    """
    return KEYWORD_TABLE.get(keyword)


def features() -> tuple[KeywordSpec, ...]:
    """Every feature of the table.

    Returns:
        The feature specs, in table order.
    """
    return tuple(spec for spec in KEYWORD_TABLE.values() if spec.kind == "feature")


def builtins() -> tuple[KeywordSpec, ...]:
    """Every built-in fact of the table.

    Returns:
        The built-in specs, in table order.
    """
    return tuple(spec for spec in KEYWORD_TABLE.values() if spec.kind == "builtin")


def event_fields() -> tuple[KeywordSpec, ...]:
    """Every event field of the table.

    Returns:
        The event field specs, in table order.
    """
    return tuple(spec for spec in KEYWORD_TABLE.values() if spec.kind == "event_field")


__all__ = [
    "ALL_KEYWORDS",
    "BUILTIN_KEYWORDS",
    "EVENT_FIELD_KEYWORDS",
    "FEATURE_KEYWORDS",
    "KEYWORD_TABLE",
    "Family",
    "Filter",
    "KeywordKind",
    "KeywordSpec",
    "builtins",
    "event_fields",
    "features",
    "is_known",
    "spec_for",
]
