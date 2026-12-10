"""The per-session state of one simulated night.

Why this exists: Problem Statement section 6 says "Every night has its own new
session_id, and nights are fully isolated", and section 7.2 says "One
micro-night. Keep all state separately for every session." So everything one
night knows - its accounts, its balances, its ruleset, its history, its stored
answers - lives in ONE object, and no two nights ever touch each other's.

The shape of the object is DESIGN.md section 9's ``SessionState``, field for
field. Every field there earns its place:

``config``
    The night's configuration, as it arrived on ``SESSION_START``.
``accounts``
    The A- accounts, each with its balance, whether it is frozen, how much of
    it is reserved by open holds, and which holds are still open.
``customers``
    The customer profiles, which "never change within a night" (section 7.5).
``ruleset`` / ``ruleset_version``
    The LIVE ruleset. ``RULES_UPDATE`` replaces it wholesale, and the rules in
    force for an event are the ones in force when that event is PROCESSED -
    not when it arrived, because a late event is processed late.
``history``
    The processed events, in seq order. Rule Language section 1.6: "History is
    every valid, non-duplicate event already processed in this night, in seq
    order."
``responses`` / ``payloads``
    The stored answers, keyed by seq, and the canonical hash of each event's
    payload. Together they make a duplicate an IDEMPOTENT REPLAY and a changed
    payload a ``PAYLOAD_MISMATCH``.
``failed_seqs``
    The seqs that were answered with a 422 because their ruleset did not
    compile. Rule Language section 1.8: "The event still takes its seq's
    turn, and a duplicate of it also gets 422." So the seq is remembered
    without a response, and a duplicate is answered with the same 422.
``pending``
    The events that arrived early and are waiting for their gap to fill.
``next_expected_seq``
    The seq the night is waiting for.
``session_end_seen``
    Whether ``SESSION_END`` has been processed.
``holds_used_by_hour``
    The analyst capacity used in each Dhaka hour. Section 10.3: "Only final
    HOLDs use capacity" and "Capacity never comes back during that hour".
``confirmed_fraud_payees``
    The payees the analysts have confirmed as fraudsters (section 10.4).

This module is plain data plus a few small mutators. The ledger arithmetic
lives in :mod:`nightwatch.state.ledger`, and the ordering arithmetic lives in
:mod:`nightwatch.core.ordering`; this module is the state they both act on.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from nightwatch.core.types import (
    CompiledRuleset,
    Customer,
    Event,
    SessionConfig,
)

#: A stored answer, as the API layer will send it.
#:
#: It is a plain dictionary rather than a dataclass because the response body
#: is graded field by field and must be byte-identical on a replay
#: (Problem Statement section 6: "Answer a duplicate with exactly the response
#: you gave that seq the first time").
Response = dict[str, Any]


@dataclass(slots=True)
class Hold:
    """One open hold, created by a HOLD decision on a money-out event.

    A hold reserves the amount, which lowers the available balance until an
    analyst decides (Problem Statement section 10.1). The hold belongs to the
    HOLD event that created it, so a later ``ANALYST_VERDICT`` naming that
    event's seq can release or capture it (section 10.4).

    Attributes:
        seq: The seq of the HOLD event.
        amount: The reserved amount.
        account_id: The account the money was taken from.
        rail: The rail of the held event, or None. An ``INTERNAL`` transfer is
            the one that credits the receiving account when the analyst says
            LEGIT.
        receiving_account_id: For an ``INTERNAL`` transfer, the A- account the
            money would be credited to. None for every other event.
        counterparty_account_id: For a transfer, the payee's account. A FRAUD
            verdict marks it as a fraudster (section 10.4).
        resolved: Whether an analyst has already decided this hold. A second
            verdict on a resolved hold has no effect.
    """

    seq: int
    amount: int
    account_id: str
    rail: str | None = None
    receiving_account_id: str | None = None
    counterparty_account_id: str | None = None
    resolved: bool = False


@dataclass(slots=True)
class AccountState:
    """One A- account of the night, with everything the ledger needs.

    Problem Statement section 10.1: "Each A- account starts the night with the
    balance in config.accounts. The available balance is what is left after
    every approved debit, every reserved hold and every credit so far."

    So there are three numbers, not one:

    ``balance``
        The account's own balance. A credit raises it; a debit lowers it.
    ``reserved``
        The sum of the amounts held by OPEN holds on this account. The
        available balance is ``balance - reserved``.
    ``frozen``
        Whether the account is frozen. A freeze "lasts for the rest of the
        night and cannot be undone" (section 10.5).

    ``holds`` maps a HOLD event's seq to the hold it created, so that a later
    ``ANALYST_VERDICT`` on that seq can release or capture it.
    """

    account_id: str
    customer_id: str
    balance: int
    reserved: int = 0
    frozen: bool = False
    holds: dict[int, Hold] = field(default_factory=dict)

    @property
    def available(self) -> int:
        """What the customer could still spend from this account right now.

        Rule Language section 2 for ``account.balance``: "What the customer
        could still spend from account_id just before this event." The money
        out is what is left after every approved debit, every reserved hold
        and every credit so far (Problem Statement section 10.1).
        """
        return self.balance - self.reserved

    resolved: bool = False


@dataclass(slots=True)
class CustomerState:
    """One customer of the night.

    Problem Statement section 7.5: "A customer's profile never changes within a
    night, even though it is repeated on every event." The profile is kept so
    that a later event that omits it can still be read against it, and so that
    the session can answer "which account does this customer own".
    """

    customer_id: str
    profile: Customer
    account_id: str | None = None


@dataclass(slots=True)
class SessionState:
    """Everything one night knows.

    DESIGN.md section 9 gives this list field for field, and the fields are
    reproduced here with the same names so that the design document and the
    code can be read side by side.

    Attributes:
        session_id: The night's identifier.
        config: The configuration from ``SESSION_START``.
        accounts: The A- accounts, by id.
        customers: The customer profiles, by id.
        ruleset: The live compiled ruleset, or None before the first
            ``SESSION_START`` has been compiled.
        ruleset_version: The version of the live ruleset.
        history: The processed events, in seq order.
        responses: The stored answers, by seq.
        payload_hashes: The canonical hash of each processed event's payload,
            by seq.
        pending: The buffered events that arrived before their turn, by seq.
        next_expected_seq: The seq the night is waiting for.
        session_end_seen: Whether ``SESSION_END`` has been processed.
        holds_used_by_hour: The analyst capacity used in each Dhaka hour.
        confirmed_fraud_payees: The payees confirmed as fraudsters.
        last_seen_at: When the session was last touched, for the janitor.
    """

    session_id: str
    config: SessionConfig | None = None
    accounts: dict[str, AccountState] = field(default_factory=dict)
    customers: dict[str, CustomerState] = field(default_factory=dict)
    ruleset: CompiledRuleset | None = None
    ruleset_version: str = ""
    history: list[Event] = field(default_factory=list)
    responses: dict[int, Response] = field(default_factory=dict)
    payload_hashes: dict[int, str] = field(default_factory=dict)
    failed_seqs: set[int] = field(default_factory=set)
    pending: dict[int, Event] = field(default_factory=dict)
    next_expected_seq: int = 1
    session_end_seen: bool = False
    holds_used_by_hour: dict[int, int] = field(default_factory=dict)
    confirmed_fraud_payees: set[str] = field(default_factory=set)
    last_seen_at: datetime | None = None

    # ------------------------------------------------------------------
    # The read-only view the built-in facts ask for.
    # ------------------------------------------------------------------

    @property
    def available_balance(self) -> int:
        """The available balance of the night.

        This satisfies :class:`nightwatch.features.builtin.SessionView`. The
        built-in fact ``account.balance`` is "Money-out events only" and
        "what the customer could still spend from account_id", and the
        pipeline computes it against the account the event acts on, so this
        property reports the balance of the account the session is currently
        acting on.
        """
        account = self._current_account
        return account.available if account is not None else 0

    @property
    def confirmed_fraud(self) -> frozenset[str]:
        """The payee accounts confirmed as fraudsters.

        Satisfies :class:`nightwatch.features.builtin.SessionView`.
        """
        return frozenset(self.confirmed_fraud_payees)

    # The account the session is currently acting on. It is set by the
    # pipeline just before it computes the facts, because the built-in fact
    # ``account.balance`` is about the event's own account.
    _current_account: AccountState | None = field(default=None, repr=False)

    def bind_account(self, account_id: str | None) -> None:
        """Point the session's balance view at one account.

        The built-in fact ``account.balance`` is "What the customer could still
        spend from account_id just before this event" (Rule Language section
        2). The facts are computed per event, and an event acts on exactly
        one account, so the session view is pointed at that account before the
        facts are computed.

        Args:
            account_id: The account the event acts on, or None.
        """
        if account_id is None:
            self._current_account = None
            return
        self._current_account = self.accounts.get(account_id)

    # ------------------------------------------------------------------
    # Construction and mutation.
    # ------------------------------------------------------------------

    def apply_config(self, config: SessionConfig) -> None:
        """Adopt the night's configuration and open its accounts.

        Problem Statement section 10.1: "Each A- account starts the night with
        the balance in config.accounts."

        Args:
            config: The configuration from ``SESSION_START``.
        """
        self.config = config
        self.accounts = {
            account.account_id: AccountState(
                account_id=account.account_id,
                customer_id=account.customer_id,
                balance=account.balance,
            )
            for account in config.accounts
        }

    def remember_customer(self, customer: Customer) -> None:
        """Record a customer's profile, if it is new.

        The profile is repeated on every event and never changes within a
        night (section 7.5), so the first copy is kept and later copies are
        ignored.

        Args:
            customer: The customer block of an event.
        """
        if customer.id in self.customers:
            return
        state = CustomerState(customer_id=customer.id, profile=customer)
        for account in self.accounts.values():
            if account.customer_id == customer.id:
                state.account_id = account.account_id
                break
        self.customers[customer.id] = state

    def account_of(self, account_id: str) -> AccountState | None:
        """The state of one account, or None if the night has no such account.

        Args:
            account_id: The account id.

        Returns:
            The account state, or None.
        """
        return self.accounts.get(account_id)

    def history_tuple(self) -> tuple[Event, ...]:
        """The processed events, as the immutable tuple the features expect.

        Returns:
            The history in seq order.
        """
        return tuple(self.history)

    def use_hold_capacity(self, hour: int) -> bool:
        """Take one unit of analyst capacity in a Dhaka hour.

        Problem Statement section 10.3: "The analysts can take at most
        hold_capacity_per_hour holds in each hour, by the Dhaka clock, in which
        the held events happened."

        The capacity is consumed by the CALL and never given back: "Capacity
        never comes back during that hour, not even when an analyst resolves a
        hold."

        Args:
            hour: The Dhaka hour of the held event, 0-23.

        Returns:
            True if there was capacity and it has now been taken. False if the
            hour's capacity was already used up, in which case nothing was
            taken.
        """
        capacity = self.config.hold_capacity_per_hour if self.config is not None else 0
        used = self.holds_used_by_hour.get(hour, 0)
        if used >= capacity:
            return False
        self.holds_used_by_hour[hour] = used + 1
        return True

    def hold_capacity_left(self, hour: int) -> int:
        """How much analyst capacity is left in a Dhaka hour.

        Args:
            hour: The Dhaka hour, 0-23.

        Returns:
            The number of holds the analysts can still take in that hour.
        """
        capacity = self.config.hold_capacity_per_hour if self.config is not None else 0
        return max(0, capacity - self.holds_used_by_hour.get(hour, 0))


def new_session(session_id: str) -> SessionState:
    """Build an empty session state.

    Args:
        session_id: The night's identifier.

    Returns:
        A fresh session, waiting for its first event.
    """
    return SessionState(session_id=session_id)


def account_states(config: SessionConfig) -> dict[str, AccountState]:
    """Build the account states of a night's configuration.

    Args:
        config: The night's configuration.

    Returns:
        The accounts, by id.
    """
    return {
        account.account_id: AccountState(
            account_id=account.account_id,
            customer_id=account.customer_id,
            balance=account.balance,
        )
        for account in config.accounts
    }


__all__ = [
    "AccountState",
    "CustomerState",
    "Hold",
    "Response",
    "SessionState",
    "account_states",
    "new_session",
]
