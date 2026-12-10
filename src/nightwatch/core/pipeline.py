"""The decision pipeline: one money event in, one response out.

Why this exists: Problem Statement section 10.2 gives the pipeline exactly, and
the seven steps are quoted here because every one of them is a rule:

    "Every valid, new money event goes through these steps in this order. The
    first step that produces a response ends the pipeline, except that steps
    5-7 always follow step 4."

    1. Money coming in. Credit the amount; respond APPROVE with ["NONE"]. No
       rules.
    2. Frozen account. account_id is frozen: DECLINE with ["ACCOUNT_FROZEN"].
    3. Funds. Available balance lower than amount: DECLINE with
       ["INSUFFICIENT_FUNDS"].
    4. Rule engine. Evaluate the live ruleset (Rule Language section 1).
    5. Hold capacity. The decision is HOLD and this hour's capacity is used
       up: the decision becomes APPROVE and reason_codes becomes
       ["HOLD_CAPACITY_EXCEEDED"]. matched_rules does not change.
    6. Freeze. The final decision is DECLINE and any matched DECLINE rule has
       "freeze": true: actions = [{"type":"FREEZE", "account_id":<account_id>}]
       and the account is frozen. Otherwise actions = [].
    7. Apply and store. Apply the money effect, set balance_after, and store
       the response under its seq.

Two details in that text are easy to miss and are worth naming:

* "**The first step that produces a response ends the pipeline, except that
  steps 5-7 always follow step 4.**" So step 1, 2 and 3 end the pipeline
  early, but steps 5, 6 and 7 run after EVERY step-4 outcome - including a
  step-1 outcome? No: step 1 "produces a response" and ends the pipeline. The
  exception exists for step 4, whose outcome may be a HOLD that needs the
  capacity check, a DECLINE that needs the freeze action, and always needs the
  money effect. This module follows the text literally: steps 1-3 return
  immediately, and steps 5-7 always follow step 4.
* "**Responses from steps 2 and 3 have matched_rules: [] and actions: [] and
  are stored like any other response.**" They are stored, so a duplicate of
  the declined event replays the same DECLINE.

And the money itself (section 10.1):

    "APPROVE on a money-out event debits the amount. HOLD reserves it, which
    lowers the available balance until an analyst decides. DECLINE changes
    nothing. Money coming in is always credited, even into a frozen account.
    An approved INTERNAL transfer credits the receiving A- account immediately.
    A held one credits it only if an analyst later says LEGIT."

Non-money events skip all seven steps: "For every non-money event, the correct
response is {"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],
"actions":[]}" (section 8.2).

The module is a pure function of the session state and the event: it reads
the state, mutates it, and returns the response body. No I/O, no clock, no
framework import.
"""

from __future__ import annotations

import logging
from typing import Any

from nightwatch.core.clock import dhaka_hour
from nightwatch.core.engine import MatchResult, evaluate
from nightwatch.core.errors import CompilationError
from nightwatch.core.types import Decision, Event, ReasonCode, is_money_in, is_money_out
from nightwatch.features.evaluate import compute_evaluation_facts, compute_facts
from nightwatch.state import ledger
from nightwatch.state.session import Hold, Response, SessionState

logger = logging.getLogger(__name__)

#: The response for an event that is not a money event.
#:
#: Problem Statement section 8.2: "For every non-money event, the correct
#: response is {"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],
#: "actions":[]}" - exactly this, with no ``balance_after`` and no ``facts``.
ACK_RESPONSE: Response = {
    "decision": "ACK",
    "reason_codes": ["NONE"],
    "matched_rules": [],
    "actions": [],
}


def _ack() -> Response:
    """A fresh copy of the plain ACK response.

    The response is stored per seq and returned verbatim on a replay, so each
    call hands back its own dictionary rather than sharing one mutable object.

    Returns:
        The ACK response.
    """
    return {
        "decision": "ACK",
        "reason_codes": ["NONE"],
        "matched_rules": [],
        "actions": [],
    }


def _render_fact_value(value: Any) -> str:
    """One fact value as the explanation prints it.

    The pack prints the facts the way JSON writes them: a boolean is
    ``true``/``false`` (not Python's ``True``/``False``), a missing value is
    ``null``, a number is bare, and a string is bare too.

    Args:
        value: The fact value.

    Returns:
        The rendered value.
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    return str(value)


def _explanation(
    decision: str,
    reason_codes: list[str],
    matched_rules: list[str],
    facts: dict[str, Any],
) -> str:
    """A human-readable explanation of one decision.

    Problem Statement section 8.2: "explanation (string, required on every
    money event): a human-readable explanation of why this decision was made,
    faithful to the rules and facts that produced it. It is not scored."

    The shape is the one Night 0 uses, so that the practice night's answers
    look like the pack's own:
    ``"HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15,
    counterparty.is_new=true, ..."``

    Args:
        decision: The decision that was made.
        reason_codes: The reason codes.
        matched_rules: The rules that matched.
        facts: The facts the rules read.

    Returns:
        The explanation.
    """
    parts: list[str] = []
    if matched_rules:
        by = ", ".join(matched_rules)
        parts.append(f"{decision} by {by}")
    else:
        parts.append(decision)
    if reason_codes:
        parts.append(f"({', '.join(reason_codes)})")

    text = " ".join(parts)
    if facts:
        rendered = ", ".join(
            f"{name}={_render_fact_value(value)}" for name, value in facts.items()
        )
        text = f"{text}; facts: {rendered}."
    return text


def _render_facts(facts: dict[str, Any]) -> dict[str, Any]:
    """The facts map as it goes on the wire.

    The values are already JSON scalars - a boolean stays a boolean, a missing
    value stays ``None`` (which the JSON encoder writes as ``null``) - so this
    only has to make sure the map is a fresh dictionary of its own.

    Args:
        facts: The computed facts.

    Returns:
        The wire map.
    """
    return dict(facts)


def process_event(state: SessionState, event: Event) -> Response:
    """Run one event through the pipeline and apply its money effect.

    The session state is mutated: the money moves, the event joins the
    night's history, and the response is returned. The caller stores the
    response under the event's seq, so that the store and the mutation happen
    together.

    The event joins the history at the END, after the facts have been
    computed. Rule Language section 1.6 says the history is "every valid,
    non-duplicate event already processed in this night" - and the current
    event is not yet processed while it is being decided. The features that
    explicitly count the current event do so by their own rule ("The current
    event also counts if it qualifies"), not by the history.

    Args:
        state: The session's state.
        event: The event to process. It must be the session's next event in
            seq order.

    Returns:
        The response body.
    """
    response = _run_pipeline(state, event)
    state.history.append(event)
    return response


def _run_pipeline(state: SessionState, event: Event) -> Response:
    """The seven steps, without the bookkeeping around them.

    Args:
        state: The session's state.
        event: The event to process.

    Returns:
        The response body.
    """
    if event.type == "SESSION_START":
        return _process_session_start(state, event)

    if event.type == "RULES_UPDATE":
        return _process_rules_update(state, event)

    if event.type == "ANALYST_VERDICT":
        from nightwatch.core.verdicts import apply_verdict

        apply_verdict(state, event)
        return _ack()

    if not (is_money_in(event.type) or is_money_out(event.type)):
        return _ack()

    if is_money_in(event.type):
        return _process_money_in(state, event)

    return _process_money_out(state, event)


def _process_session_start(state: SessionState, event: Event) -> Response:
    """Open the night.

    Problem Statement section 8.4: "422 COMPILATION_FAILED - You could not turn
    the English of a valid SESSION_START or RULES_UPDATE into rules." A
    compilation failure is raised by the caller, not swallowed here, because
    the 422 must be answered by the API layer.

    Args:
        state: The session's state.
        event: The ``SESSION_START`` event.

    Returns:
        The plain ACK.

    Raises:
        CompilationError: If the rules do not compile.
    """
    from nightwatch.compile.compiler import compile_ruleset

    if event.config is None:
        raise CompilationError("SESSION_START carries no config")

    state.apply_config(event.config)

    ruleset_json = event.config.rules
    compiled = compile_ruleset(ruleset_json)
    state.ruleset = compiled
    state.ruleset_version = compiled.version

    for account in state.accounts.values():
        logger.debug(
            "account opened",
            extra={
                "session_id": state.session_id,
                "account_id": account.account_id,
                "balance": account.balance,
            },
        )
    return _ack()


def _process_rules_update(state: SessionState, event: Event) -> Response:
    """Replace the live ruleset.

    Problem Statement section 9: "RULES_UPDATE - a complete new ruleset, in
    English, for the events that follow it." The ruleset in force for an event
    is the one in force when the event is PROCESSED, not when it arrived.

    Args:
        state: The session's state.
        event: The ``RULES_UPDATE`` event.

    Returns:
        The plain ACK.

    Raises:
        CompilationError: If the rules do not compile.
    """
    from nightwatch.compile.compiler import compile_ruleset

    if event.rules is None:
        raise CompilationError("RULES_UPDATE carries no rules")

    compiled = compile_ruleset(event.rules)
    state.ruleset = compiled
    state.ruleset_version = compiled.version
    logger.info(
        "ruleset updated",
        extra={"session_id": state.session_id, "ruleset_version": compiled.version},
    )
    return _ack()


def _process_money_in(state: SessionState, event: Event) -> Response:
    """Step 1: money coming in.

    "Money coming in. Credit the amount; respond APPROVE with ["NONE"]. No
    rules." (section 10.2) and "Money coming in is always credited, even into
    a frozen account." (section 10.1)

    The money goes straight in - the pipeline ends at step 1, because the
    account may be frozen and the amount may be anything. There are no rules
    to evaluate, so there are no facts.

    Args:
        state: The session's state.
        event: The money-in event.

    Returns:
        The response body.
    """
    account_id = event.account_id
    amount = event.amount or 0
    account = state.accounts.get(account_id) if account_id is not None else None

    if account is not None:
        ledger.apply_credit(account, amount)

    response: Response = {
        "decision": str(Decision.APPROVE),
        "reason_codes": [str(ReasonCode.NONE)],
        "matched_rules": [],
        "actions": [],
    }
    if account is not None:
        response["balance_after"] = account.available
    response["explanation"] = _explanation(str(Decision.APPROVE), [str(ReasonCode.NONE)], [], {})
    return response


def _process_money_out(state: SessionState, event: Event) -> Response:
    """Steps 2 to 7: money going out.

    Args:
        state: The session's state.
        event: The money-out event.

    Returns:
        The response body.
    """
    account_id = event.account_id
    amount = event.amount or 0
    account = state.accounts.get(account_id) if account_id is not None else None

    # Step 2: the account is frozen.
    if account is not None and account.frozen:
        return _decline(state, event, account, ReasonCode.ACCOUNT_FROZEN)

    # Step 3: not enough money.
    if account is None or account.available < amount:
        return _decline(state, event, account, ReasonCode.INSUFFICIENT_FUNDS)

    # Step 4: the rule engine.
    #
    # The engine sees the event's own fields as well as the table's facts,
    # because a rule may read "event.amount". The RESPONSE carries only the
    # table's facts - Problem Statement section 8 says "Do not echo event.*
    # fields".
    state.bind_account(account_id)
    facts = compute_facts(event, state.history_tuple(), state, state.ruleset)
    evaluation = compute_evaluation_facts(event, state.history_tuple(), state, state.ruleset)
    match = evaluate(state.ruleset, evaluation) if state.ruleset is not None else _no_match()

    decision = match.decision
    reason_codes = [str(code) for code in match.reason_codes]
    matched_rules = list(match.matched_rules)
    freeze_needed = match.freeze

    # Step 5: the analyst capacity of this hour.
    if decision == Decision.HOLD:
        hour = dhaka_hour(event.ts)
        if not state.use_hold_capacity(hour):
            decision = Decision.APPROVE
            reason_codes = [str(ReasonCode.HOLD_CAPACITY_EXCEEDED)]

    # Step 6: the freeze action.
    actions: list[dict[str, Any]] = []
    if decision == Decision.DECLINE and freeze_needed and account is not None:
        actions.append({"type": "FREEZE", "account_id": account.account_id})
        ledger.freeze(account)

    # Step 7: apply the money effect.
    if decision == Decision.APPROVE:
        ledger.apply_debit(account, amount)
        receiver = _internal_receiver(state, event)
        if receiver is not None:
            # "An approved INTERNAL transfer credits the receiving A- account
            # immediately." (section 10.1)
            target = state.accounts.get(receiver)
            if target is not None:
                ledger.apply_credit(target, amount)
    elif decision == Decision.HOLD:
        hold = Hold(
            seq=event.seq,
            amount=amount,
            account_id=account.account_id,
            rail=event.rail,
            receiving_account_id=_internal_receiver(state, event),
            counterparty_account_id=event.counterparty_account_id,
        )
        ledger.apply_reserve(account, hold)
        # A held INTERNAL transfer is NOT credited yet: "A held one credits it
        # only if an analyst later says LEGIT." (section 10.1)

    response: Response = {
        "decision": str(decision),
        "reason_codes": reason_codes,
        "matched_rules": matched_rules,
        "actions": actions,
    }
    response["balance_after"] = account.available
    response["facts"] = _render_facts(facts)
    response["explanation"] = _explanation(
        str(decision), reason_codes, matched_rules, response["facts"]
    )
    return response


def _no_match() -> MatchResult:
    """The result of a night with no ruleset in force.

    A ``SESSION_START`` always carries a ruleset, so this is only reachable
    if a session somehow has no ruleset - in which case the default outcome
    applies.

    Returns:
        A match result carrying the default outcome.
    """
    return MatchResult(
        decision=Decision.APPROVE,
        reason_codes=(ReasonCode.NONE,),
        freeze=False,
        matched_rule_id=None,
        matched_rules=(),
        stopped=False,
    )


def _internal_receiver(state: SessionState, event: Event) -> str | None:
    """The A- account an INTERNAL transfer pays, if it is one.

    Problem Statement section 7.4: "rail - enum NPSB, BEFTN, RTGS, INTERNAL.
    On INTERNAL, counterparty.account_id is another A- account of the night."

    Args:
        state: The session's state.
        event: The event.

    Returns:
        The receiving account id, or None if this is not an internal transfer.
    """
    if event.rail != "INTERNAL":
        return None
    receiver = event.counterparty_account_id
    if receiver is None:
        return None
    if receiver not in state.accounts:
        return None
    return receiver


def _decline(
    state: SessionState,
    event: Event,
    account: Any,
    reason: ReasonCode,
) -> Response:
    """Steps 2 and 3: a decline before the rules are ever run.

    "Responses from steps 2 and 3 have matched_rules: [] and actions: [] and
    are stored like any other response." (section 10.2)

    Args:
        state: The session's state.
        event: The money-out event.
        account: The account, or None if the night has no such account.
        reason: The system reason code.

    Returns:
        The response body.
    """
    response: Response = {
        "decision": str(Decision.DECLINE),
        "reason_codes": [str(reason)],
        "matched_rules": [],
        "actions": [],
    }
    if account is not None:
        response["balance_after"] = account.available
    response["explanation"] = _explanation(str(Decision.DECLINE), [str(reason)], [], {})
    return response


__all__ = [
    "ACK_RESPONSE",
    "process_event",
]
