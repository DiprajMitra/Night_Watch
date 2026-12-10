"""The money: balances, reservations, freezes.

Why this exists: Problem Statement section 11 scores two dimensions out of the
money - "Consequences (Taka)" and "Ledger" - and section 10.1 defines the
arithmetic in one sentence:

"Each A- account starts the night with the balance in config.accounts. The
available balance is what is left after every approved debit, every reserved
hold and every credit so far. APPROVE on a money-out event debits the amount.
HOLD reserves it, which lowers the available balance until an analyst decides.
DECLINE changes nothing."

So the ledger has three numbers per account and six operations:

* :func:`apply_debit` - an APPROVE takes the money out for good.
* :func:`apply_reserve` - a HOLD takes the money out for now, but remembers
  that it can be given back.
* :func:`release_reservation` - an analyst says FRAUD: the money goes back.
* :func:`capture_reservation` - an analyst says LEGIT: the reservation becomes
  a final debit.
* :func:`apply_credit` - money comes in. It is credited "even into a frozen
  account" (section 10.1).
* :func:`freeze` - the account is frozen for the rest of the night.

The reservation is the subtle one. A hold lowers the AVAILABLE balance without
lowering the account's own balance, because the money has not gone anywhere
yet - it is waiting for an analyst. If the analyst says LEGIT, the reservation
becomes a debit (the balance falls, the reservation goes); if the analyst says
FRAUD, the reservation is simply released and the available balance comes back.

Each reservation belongs to the HOLD event that created it, so the ledger keeps
one :class:`~nightwatch.state.session.Hold` per holding seq. That is what lets
an ``ANALYST_VERDICT`` naming that seq find the reservation to release or
capture, and what makes a second verdict on the same seq a no-op.

Every function here is a pure mutation of the account state. There is no I/O,
no clock and no framework import.
"""

from __future__ import annotations

from nightwatch.core.errors import StateError
from nightwatch.state.session import AccountState, Hold


def apply_debit(account: AccountState, amount: int) -> None:
    """Take money out of an account for good.

    Problem Statement section 10.1: "APPROVE on a money-out event debits the
    amount."

    The debit is only ever applied when the pipeline has already checked that
    the available balance covers the amount (step 3), so the balance cannot go
    negative here.

    Args:
        account: The account to debit.
        amount: The amount to take out, in whole Taka.

    Raises:
        StateError: If the amount would take the account below zero.
    """
    if amount < 0:
        raise StateError(f"cannot debit a negative amount: {amount}")
    if account.balance - amount < 0:
        raise StateError(
            f"account {account.account_id} cannot be debited {amount}: balance is {account.balance}"
        )
    account.balance -= amount


def apply_credit(account: AccountState, amount: int) -> None:
    """Put money into an account.

    Problem Statement section 10.1: "Money coming in is always credited, even
    into a frozen account." A freeze stops money OUT, not money IN.

    Args:
        account: The account to credit.
        amount: The amount to put in, in whole Taka.

    Raises:
        StateError: If the amount is negative.
    """
    if amount < 0:
        raise StateError(f"cannot credit a negative amount: {amount}")
    account.balance += amount


def apply_reserve(account: AccountState, hold: Hold) -> None:
    """Reserve an amount for a hold.

    Problem Statement section 10.1: "HOLD reserves it, which lowers the
    available balance until an analyst decides." The account's own balance is
    untouched - the money has not gone anywhere yet.

    The hold is recorded on the account, keyed by its seq, so that a later
    analyst verdict can find it.

    Args:
        account: The account the money is held from.
        hold: The hold to open.

    Raises:
        StateError: If the account already holds this seq, or if the amount
            exceeds the available balance.
    """
    if hold.seq in account.holds:
        raise StateError(f"account {account.account_id} already holds seq {hold.seq}")
    if account.available < hold.amount:
        raise StateError(
            f"account {account.account_id} cannot reserve {hold.amount}: "
            f"available is {account.available}"
        )
    account.reserved += hold.amount
    account.holds[hold.seq] = hold


def release_reservation(account: AccountState, seq: int) -> Hold | None:
    """Give a reserved amount back to the available balance.

    Problem Statement section 10.4: "FRAUD returns the reserved amount to the
    sender (released)."

    The account's own balance does not change - the money never left it. Only
    the reservation goes, so the available balance comes back.

    Args:
        account: The account the money was held from.
        seq: The seq of the HOLD event.

    Returns:
        The hold that was released, or None if there is no open hold for that
        seq.
    """
    hold = account.holds.get(seq)
    if hold is None or hold.resolved:
        return None
    account.reserved -= hold.amount
    hold.resolved = True
    return hold


def capture_reservation(account: AccountState, seq: int) -> Hold | None:
    """Turn a reservation into a final debit.

    Problem Statement section 10.4: "LEGIT turns the reservation into a final
    debit (captured)."

    The available balance does not change - the money was already unavailable
    while it was held. The account's own balance falls, because the money has
    now really gone.

    Args:
        account: The account the money was held from.
        seq: The seq of the HOLD event.

    Returns:
        The hold that was captured, or None if there is no open hold for that
        seq.

    Raises:
        StateError: If the captured amount would take the account below zero.
    """
    hold = account.holds.get(seq)
    if hold is None or hold.resolved:
        return None
    if account.balance - hold.amount < 0:
        raise StateError(
            f"account {account.account_id} cannot capture {hold.amount}: "
            f"balance is {account.balance}"
        )
    account.balance -= hold.amount
    account.reserved -= hold.amount
    hold.resolved = True
    return hold


def freeze(account: AccountState) -> None:
    """Freeze an account for the rest of the night.

    Problem Statement section 10.5: "Every later money-out event from a frozen
    account is declined at step 2. Money coming in is not affected. A freeze
    lasts for the rest of the night and cannot be undone."

    Args:
        account: The account to freeze.
    """
    account.frozen = True


def is_frozen(account: AccountState) -> bool:
    """Whether an account is frozen.

    Args:
        account: The account.

    Returns:
        True if the account is frozen.
    """
    return account.frozen


def has_open_hold(account: AccountState, seq: int) -> bool:
    """Whether a seq still has an open hold on an account.

    Problem Statement section 10.4: a verdict has a money effect only "if the
    stored decision for that event was HOLD and the hold is still open".

    Args:
        account: The account.
        seq: The seq of the HOLD event.

    Returns:
        True if there is an open hold for that seq.
    """
    hold = account.holds.get(seq)
    return hold is not None and not hold.resolved


__all__ = [
    "apply_credit",
    "apply_debit",
    "apply_reserve",
    "capture_reservation",
    "freeze",
    "has_open_hold",
    "is_frozen",
    "release_reservation",
]
