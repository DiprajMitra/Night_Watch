"""The eight built-in facts, implemented one by one.

Why this exists: Rule Language section 2 gives eight rows under "Built-in
facts". Unlike the features, they are not computed from the night's history:
each one is a small computation over the current event plus a little session
state, and each one has a SCOPE - "Money-out events only", "Transfers only" -
that decides when it is missing.

They are implemented one by one rather than derived from a table, because their
scope rules differ from each other and because there are only eight of them.
The registry still records their verbatim Meaning, so the spec and the code
stay in one place.

Scope, quoted:

* ``account.balance`` - "Money-out events only."
* ``txn.hour`` - "Money-out events only."
* ``txn.geo_is_home`` - "Money-out events that carry a geo; missing on the others."
* ``txn.amount_pct_of_monthly_avg`` - "Money-out events only."
* ``counterparty.is_new`` - "Transfers only; missing on every other event."
* ``counterparty.first_seen_days`` - "Missing if first_seen is null. Transfers only."
* ``counterparty.confirmed_fraud`` - "Transfers only."
* ``counterparty.mins_since_beneficiary_add`` - "Missing if never. Transfers only."

"Missing" here means the fact has no value on this event - it is null in the
facts map, and a rule that reads it sees a missing fact, which Rule Language
section 1.4 makes FALSE.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from nightwatch.core.clock import days_since, dhaka_hour, minutes_since, parse_date
from nightwatch.core.types import Event, is_money_out


@runtime_checkable
class SessionView(Protocol):
    """The little bit of session state the built-in facts need.

    The features module is a pure layer: it must not import the state layer,
    or the dependency runs the wrong way and the features stop being testable
    without a live session. So the built-ins ask for exactly what they need
    through this protocol, and the state layer satisfies it.

    Attributes:
        available_balance: What the customer could still spend from the account
            right now. The state layer owns balances; this is a read-only view.
        confirmed_fraud_payees: The payee accounts the analysts have confirmed as
            fraudsters. Problem Statement section 10.4: "A FRAUD verdict on a
            TRANSFER also tells you that its payee is a fraudster... From then on,
            counterparty.confirmed_fraud is true for every transfer to that payee."
    """

    @property
    def available_balance(self) -> int: ...

    @property
    def confirmed_fraud_payees(self) -> frozenset[str]: ...


def account_balance(event: Event, session: SessionView) -> int | None:
    """What the customer could still spend from ``account_id`` just before this event.

    Rule Language section 2: "What the customer could still spend from
    account_id just before this event. Money-out events only."

    The balance is the AVAILABLE one - after every approved debit, every
    reserved hold and every credit so far (Problem Statement section 10.1).

    Args:
        event: The current event.
        session: The session view.

    Returns:
        The available balance, or None if the event is not a money-out event.
    """
    if not is_money_out(event.type):
        return None
    return session.available_balance


def txn_hour(event: Event) -> int | None:
    """The hour a clock in Dhaka showed when the event happened.

    Rule Language section 2: "The hour a clock in Dhaka showed when the event
    happened, 0-23. Money-out events only."

    Args:
        event: The current event.

    Returns:
        The Dhaka hour, 0-23, or None if the event is not a money-out event.
    """
    if not is_money_out(event.type):
        return None
    return dhaka_hour(event.ts)


def txn_geo_is_home(event: Event) -> bool | None:
    """Whether the event's ``geo`` is exactly the customer's ``home_geo``.

    Rule Language section 2: "Whether geo is exactly customer.home_geo.
    Money-out events that carry a geo; missing on the others."

    "exactly" is exact: the comparison is case-sensitive and untrimmed, because
    the pack says "exactly" and adds no normalisation rule for it.

    Args:
        event: The current event.

    Returns:
        True if the geo matches the home geo, False if it does not, or None if
        the event is not a money-out event or carries no geo.
    """
    if not is_money_out(event.type):
        return None
    geo = event.geo
    if geo is None:
        return None
    if event.customer is None:
        return None
    return geo == event.customer.home_geo


def txn_amount_pct_of_monthly_avg(event: Event) -> int | None:
    """The amount as a percentage of the customer's average monthly outgoing.

    Rule Language section 2: "floor(amount x 100 / max(1, avg_monthly_out)).
    Money-out events only."

    Args:
        event: The current event.

    Returns:
        The percentage, or None if the event is not a money-out event or carries
        no amount.
    """
    if not is_money_out(event.type):
        return None
    if event.amount is None:
        return None
    average = event.customer.avg_monthly_out if event.customer is not None else 0
    return event.amount * 100 // max(1, average)


def counterparty_is_new(event: Event) -> bool | None:
    """Whether this is a transfer to a payee this customer has never paid before.

    Rule Language section 2: "Whether this is a transfer to a payee this
    customer has never paid before: first_seen is null. Transfers only; missing
    on every other event."

    The KEY must be present for this to be false rather than missing: a
    counterparty block with a null ``first_seen`` means "never paid", and a
    counterparty block with a date means "paid before". A transfer with no
    counterparty block at all is missing.

    Args:
        event: The current event.

    Returns:
        True if the payee is new, False if not, or None if the event is not a
        transfer.
    """
    if event.type != "TRANSFER":
        return None
    counterparty = event.counterparty
    if counterparty is None:
        return None
    return counterparty.first_seen is None


def counterparty_first_seen_days(event: Event) -> int | None:
    """How many days ago the customer first paid this payee.

    Rule Language section 2: "How many days ago, counted on a calendar in
    Dhaka, the customer first paid this payee. Missing if first_seen is null.
    Transfers only."

    Args:
        event: The current event.

    Returns:
        The number of days, or None if the event is not a transfer or the
        customer has never paid this payee.
    """
    if event.type != "TRANSFER":
        return None
    counterparty = event.counterparty
    if counterparty is None or counterparty.first_seen is None:
        return None
    return days_since(parse_date(counterparty.first_seen), event.ts)


def counterparty_confirmed_fraud(event: Event, session: SessionView) -> bool | None:
    """Whether the analysts have confirmed this payee as a fraudster.

    Rule Language section 2: "Whether the bank's analysts have confirmed this
    payee as a fraudster (a FRAUD verdict on an earlier transfer to it).
    Transfers only."

    Problem Statement section 10.4: "A FRAUD verdict on a TRANSFER also tells
    you that its payee (counterparty.account_id) is a fraudster, whatever you
    decided about that transfer. From then on, counterparty.confirmed_fraud is
    true for every transfer to that payee."

    Args:
        event: The current event.
        session: The session view.

    Returns:
        True if the payee is a confirmed fraudster, False if not, or None if the
        event is not a transfer or carries no payee account.
    """
    if event.type != "TRANSFER":
        return None
    counterparty = event.counterparty
    if counterparty is None or counterparty.account_id is None:
        return None
    return counterparty.account_id in session.confirmed_fraud_payees


def counterparty_mins_since_beneficiary_add(
    event: Event, history: tuple[Event, ...] | list[Event]
) -> int | None:
    """Whole minutes since the customer last added this payee as a beneficiary.

    Rule Language section 2: "Full minutes that had passed, when this event
    happened, since this customer last added this payee as a beneficiary
    (beneficiary.account_id equal to counterparty.account_id). Missing if never.
    Transfers only."

    Note the matching rule: the beneficiary's ACCOUNT ID must equal the
    transfer's COUNTERPARTY ACCOUNT ID. A beneficiary add for the same customer
    but a different payee does not count.

    Args:
        event: The current event.
        history: The processed events of the night, in seq order.

    Returns:
        The whole minutes since the matching beneficiary add, or None if the
        event is not a transfer or the customer never added this payee.
    """
    if event.type != "TRANSFER":
        return None
    counterparty = event.counterparty
    if counterparty is None or counterparty.account_id is None:
        return None

    customer_id = event.customer_id
    if customer_id is None:
        return None

    latest: datetime | None = None
    for past in history:
        if past.type != "BENEFICIARY_ADD":
            continue
        if past.customer_id != customer_id:
            continue
        beneficiary = past.beneficiary
        if beneficiary is None:
            continue
        if beneficiary.account_id != counterparty.account_id:
            continue
        if latest is None or past.ts > latest:
            latest = past.ts

    if latest is None:
        return None
    return minutes_since(latest, event.ts)


def compute_builtins(
    event: Event, session: SessionView, history: tuple[Event, ...]
) -> dict[str, Any]:
    """Compute every built-in fact for an event.

    Returns:
        A mapping from keyword to value. A fact that is missing on this event
        maps to None.
    """
    return {
        "account.balance": account_balance(event, session),
        "txn.hour": txn_hour(event),
        "txn.geo_is_home": txn_geo_is_home(event),
        "txn.amount_pct_of_monthly_avg": txn_amount_pct_of_monthly_avg(event),
        "counterparty.is_new": counterparty_is_new(event),
        "counterparty.first_seen_days": counterparty_first_seen_days(event),
        "counterparty.confirmed_fraud": counterparty_confirmed_fraud(event, session),
        "counterparty.mins_since_beneficiary_add": counterparty_mins_since_beneficiary_add(
            event, history
        ),
    }


__all__ = [
    "SessionView",
    "account_balance",
    "compute_builtins",
    "counterparty_confirmed_fraud",
    "counterparty_first_seen_days",
    "counterparty_is_new",
    "counterparty_mins_since_beneficiary_add",
    "txn_amount_pct_of_monthly_avg",
    "txn_geo_is_home",
    "txn_hour",
]
