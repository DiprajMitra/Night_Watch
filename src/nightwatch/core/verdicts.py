"""What an analyst's verdict does to the money.

Why this exists: Problem Statement section 10.4 gives the whole rule, and it
is worth reading closely because most of it is about what does NOT happen:

    "An ANALYST_VERDICT names an earlier event by ref_seq.

    If your stored decision for that event was HOLD and the hold is still
    open: FRAUD returns the reserved amount to the sender (released); LEGIT
    turns the reservation into a final debit (captured), and on an INTERNAL
    transfer credits the receiving account.

    In every other case the verdict has no money effect: the event was not a
    HOLD, was already resolved, was never processed, was given up, is still in
    the future, or is not a money event.

    A FRAUD verdict on a TRANSFER also tells you that its payee
    (counterparty.account_id) is a fraudster, whatever you decided about that
    transfer. From then on, counterparty.confirmed_fraud is true for every
    transfer to that payee. A repeated verdict changes nothing more."

So there are exactly two money effects - a release and a capture - and six
cases in which nothing happens. The "every other case" list is what this
module implements carefully, because a verdict that frees money it should not
free is a wrong answer that costs the night's Taka.

The payee effect is separate from the money effect and applies MORE often: "A
FRAUD verdict on a TRANSFER also tells you that its payee is a fraudster,
**whatever you decided about that transfer**." So a FRAUD verdict on a
transfer that was APPROVED or DECLINED still marks the payee - and a FRAUD
verdict on a transfer whose hold was already resolved still marks it too.

The verdict's own response is the plain ACK: it is a non-money event
(section 8.2), and "the money effect is invisible in the response".
"""

from __future__ import annotations

import logging

from nightwatch.core.types import Event
from nightwatch.state import ledger
from nightwatch.state.session import AccountState, SessionState

logger = logging.getLogger(__name__)

#: The two verdicts the pack defines (section 7.4).
VERDICT_FRAUD = "FRAUD"
VERDICT_LEGIT = "LEGIT"


def apply_verdict(state: SessionState, event: Event) -> None:
    """Apply an analyst verdict to the session.

    Args:
        state: The session's state.
        event: The ``ANALYST_VERDICT`` event.
    """
    ref_seq = event.ref_seq
    verdict = event.verdict
    if ref_seq is None or verdict is None:
        return

    # The event the verdict is about. It may never have been processed, may
    # have been given up, or may still be in the future - in which case there
    # is nothing to mark and nothing to release.
    referenced = _find_event(state, ref_seq)

    if verdict == VERDICT_FRAUD:
        # "A FRAUD verdict on a TRANSFER also tells you that its payee is a
        # fraudster, whatever you decided about that transfer." (section
        # 10.4) The marking is therefore independent of the money effect.
        if referenced is not None:
            _mark_payee_as_fraudster(state, referenced)

        account = _find_holding_account(state, ref_seq)
        if account is not None:
            ledger.release_reservation(account, ref_seq)
            logger.info(
                "hold released",
                extra={"session_id": state.session_id, "ref_seq": ref_seq},
            )
        else:
            logger.debug(
                "verdict has no money effect",
                extra={
                    "session_id": state.session_id,
                    "ref_seq": ref_seq,
                    "verdict": verdict,
                },
            )
        return

    if verdict == VERDICT_LEGIT:
        account = _find_holding_account(state, ref_seq)
        if account is None:
            logger.debug(
                "verdict has no money effect",
                extra={
                    "session_id": state.session_id,
                    "ref_seq": ref_seq,
                    "verdict": verdict,
                },
            )
            return
        captured = ledger.capture_reservation(account, ref_seq)
        if captured is None:
            return
        if captured.receiving_account_id is not None:
            receiver = state.accounts.get(captured.receiving_account_id)
            if receiver is not None:
                # "LEGIT ... on an INTERNAL transfer credits the receiving
                # account." (section 10.4)
                ledger.apply_credit(receiver, captured.amount)
        logger.info(
            "hold captured",
            extra={"session_id": state.session_id, "ref_seq": ref_seq},
        )
        return

    # An unknown verdict is not one the pack defines; it changes nothing.


def _find_event(state: SessionState, ref_seq: int) -> Event | None:
    """The processed event with a seq, if the night processed one.

    Args:
        state: The session's state.
        ref_seq: The seq.

    Returns:
        The event, or None.
    """
    for event in state.history:
        if event.seq == ref_seq:
            return event
    return None


def _find_holding_account(state: SessionState, ref_seq: int) -> AccountState | None:
    """The account that still holds a reservation for a seq.

    Args:
        state: The session's state.
        ref_seq: The seq of the HOLD event.

    Returns:
        The account, or None if no account holds that seq any more.
    """
    for account in state.accounts.values():
        if ledger.has_open_hold(account, ref_seq):
            return account
    return None


def _mark_payee_as_fraudster(state: SessionState, held_event: Event) -> None:
    """Remember that a transfer's payee is a confirmed fraudster.

    Problem Statement section 10.4: "A FRAUD verdict on a TRANSFER also tells
    you that its payee (counterparty.account_id) is a fraudster, whatever you
    decided about that transfer. From then on, counterparty.confirmed_fraud is
    true for every transfer to that payee. A repeated verdict changes nothing
    more."

    The marking is therefore NOT tied to the money effect: it happens
    whenever a FRAUD verdict names a transfer, whether or not that transfer
    had an open hold.

    Args:
        state: The session's state.
        held_event: The event the verdict is about.
    """
    if held_event.type != "TRANSFER":
        return
    payee = held_event.counterparty_account_id
    if payee is None:
        return
    state.confirmed_fraud_payees.add(payee)


__all__ = [
    "VERDICT_FRAUD",
    "VERDICT_LEGIT",
    "apply_verdict",
]
