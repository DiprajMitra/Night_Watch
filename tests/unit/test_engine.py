"""The rule engine's combination semantics: several matched rules, one outcome.

Why this file exists: the organizers' clarification says two things that the
Rule Language PDF does not say in so many words.

* "The rule engine chooses the strictest decision among the matched rules:
  DECLINE > HOLD > APPROVE." So the engine is NOT first-match-wins. Every
  matched rule votes, and the strictest decision among them decides.
* "reason_codes contains reasons only from matched rules whose decision is
  the winning rule-engine decision, not from every matched rule." So the
  reasons are filtered by the winning decision.

These two rules are easy to get wrong, and getting either one wrong changes
the decision on every event where two rules match. This file pins them down.

Every rule here has ``stop: false`` ("and keep checking the rest"), so the
evaluation runs to the end and more than one rule can match.
"""

from __future__ import annotations

import pytest

from nightwatch.compile.compiler import compile_ruleset
from nightwatch.core.engine import evaluate
from nightwatch.core.types import CompiledRuleset, Decision, ReasonCode

# A rule that matches on every amount of at least 100 Taka. The amount is the
# only fact these tests use, so the conditions are trivially true.
_ANY_AMOUNT = "the amount is at least 100 Taka"


def _ruleset_of(*rules: tuple[str, str]) -> CompiledRuleset:
    """Compile a ruleset from ``(id, text)`` pairs.

    Every rule gets the same priority, so the ties are broken by id in
    ascending code-point order - the evaluation order the pack specifies.

    Args:
        rules: The ``(id, text)`` pairs.

    Returns:
        The compiled ruleset.
    """
    return compile_ruleset(
        {
            "version": "V",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {"id": rule_id, "priority": 10, "enabled": True, "text": text}
                for rule_id, text in rules
            ],
        }
    )


# ---------------------------------------------------------------------------
# 1. The strictest decision wins.
# ---------------------------------------------------------------------------


def test_a_decline_beats_a_hold() -> None:
    """DECLINE > HOLD, so a matched HOLD does not soften a matched DECLINE."""
    ruleset = _ruleset_of(
        (
            "R-HOLD",
            f"{_ANY_AMOUNT}, then hold it for the analysts as mule activity, "
            "and keep checking the rest.",
        ),
        (
            "R-DECLINE",
            f"{_ANY_AMOUNT}, then decline it as an account takeover, and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.decision is Decision.DECLINE
    # Ties on priority are broken by id in ascending code-point order, so
    # R-DECLINE is evaluated first even though it was listed second.
    assert result.matched_rules == ("R-DECLINE", "R-HOLD")


def test_a_hold_beats_an_approve() -> None:
    """HOLD > APPROVE, so a matched APPROVE does not soften a matched HOLD."""
    ruleset = _ruleset_of(
        (
            "R-APPROVE",
            f"{_ANY_AMOUNT}, then approve it with no reason, and keep checking the rest.",
        ),
        (
            "R-HOLD",
            f"{_ANY_AMOUNT}, then hold it for the analysts as mule activity, "
            "and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.decision is Decision.HOLD


def test_the_order_of_the_rules_does_not_change_the_outcome() -> None:
    """The strictest wins whichever way round the priorities fall.

    A HOLD rule with priority 10 and a DECLINE rule with priority 20 give the
    same answer as the other way round. The order decides which rule is
    REPORTED first, not which decision wins.
    """
    hold_text = (
        f"{_ANY_AMOUNT}, then hold it for the analysts as mule activity, "
        "and keep checking the rest."
    )
    decline_text = (
        f"{_ANY_AMOUNT}, then decline it as an account takeover, and keep checking the rest."
    )

    hold_first = compile_ruleset(
        {
            "version": "V",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {"id": "R-HOLD", "priority": 10, "enabled": True, "text": hold_text},
                {"id": "R-DECLINE", "priority": 20, "enabled": True, "text": decline_text},
            ],
        }
    )
    decline_first = compile_ruleset(
        {
            "version": "V",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {"id": "R-DECLINE", "priority": 10, "enabled": True, "text": decline_text},
                {"id": "R-HOLD", "priority": 20, "enabled": True, "text": hold_text},
            ],
        }
    )

    facts = {"event.amount": 90000}
    first = evaluate(hold_first, facts)
    second = evaluate(decline_first, facts)

    assert first.decision is Decision.DECLINE
    assert second.decision is Decision.DECLINE
    assert first.reason_codes == second.reason_codes


# ---------------------------------------------------------------------------
# 2. The reasons come from the winning decision only.
# ---------------------------------------------------------------------------


def test_only_the_winning_decision_contributes_reasons() -> None:
    """A HOLD reason is NOT reported when a DECLINE wins."""
    ruleset = _ruleset_of(
        (
            "R-DECLINE",
            f"{_ANY_AMOUNT}, then decline it as an account takeover, and keep checking the rest.",
        ),
        (
            "R-HOLD",
            f"{_ANY_AMOUNT}, then hold it for the analysts as mule activity, "
            "and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.reason_codes == (ReasonCode.ACCOUNT_TAKEOVER,)
    assert ReasonCode.MULE_ACTIVITY not in result.reason_codes


def test_every_matched_rule_with_the_winning_decision_contributes_a_reason() -> None:
    """Two DECLINE rules that match contribute BOTH reasons."""
    ruleset = _ruleset_of(
        (
            "R-DECLINE-A",
            f"{_ANY_AMOUNT}, then decline it as an account takeover, and keep checking the rest.",
        ),
        (
            "R-DECLINE-B",
            f"{_ANY_AMOUNT}, then decline it as card testing, and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.decision is Decision.DECLINE
    assert result.reason_codes == (
        ReasonCode.ACCOUNT_TAKEOVER,
        ReasonCode.CARD_TESTING,
    )


def test_the_reasons_are_in_evaluation_order() -> None:
    """The reasons come out in the order the rules were evaluated."""
    ruleset = _ruleset_of(
        (
            "R-DECLINE-B",
            f"{_ANY_AMOUNT}, then decline it as card testing, and keep checking the rest.",
        ),
        (
            "R-DECLINE-A",
            f"{_ANY_AMOUNT}, then decline it as an account takeover, and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    # Ids ascending: R-DECLINE-A before R-DECLINE-B.
    assert result.reason_codes == (
        ReasonCode.ACCOUNT_TAKEOVER,
        ReasonCode.CARD_TESTING,
    )


def test_the_matched_rules_still_list_every_match() -> None:
    """``matched_rules`` keeps EVERY matched rule, whatever its decision.

    The filtering applies to the reasons only. A matched HOLD rule still
    appears in ``matched_rules`` when a DECLINE wins.
    """
    ruleset = _ruleset_of(
        (
            "R-HOLD",
            f"{_ANY_AMOUNT}, then hold it for the analysts as mule activity, "
            "and keep checking the rest.",
        ),
        (
            "R-DECLINE",
            f"{_ANY_AMOUNT}, then decline it as an account takeover, and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.matched_rules == ("R-DECLINE", "R-HOLD")
    assert result.reason_codes == (ReasonCode.ACCOUNT_TAKEOVER,)


def test_the_winning_rule_id_is_the_first_rule_with_the_winning_decision() -> None:
    """The reported rule id is the first one that carries the winning decision."""
    ruleset = _ruleset_of(
        (
            "R-HOLD",
            f"{_ANY_AMOUNT}, then hold it for the analysts as mule activity, "
            "and keep checking the rest.",
        ),
        (
            "R-DECLINE-A",
            f"{_ANY_AMOUNT}, then decline it as an account takeover, and keep checking the rest.",
        ),
        (
            "R-DECLINE-B",
            f"{_ANY_AMOUNT}, then decline it as card testing, and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.matched_rule_id == "R-DECLINE-A"


# ---------------------------------------------------------------------------
# 3. A stop rule ends the evaluation, so a later rule cannot vote.
# ---------------------------------------------------------------------------


def test_a_stop_rule_ends_the_evaluation_before_a_stricter_rule() -> None:
    """A stop rule's decision stands, because no later rule is evaluated.

    This is the interaction the clarification does not spell out: a
    ``stop: true`` rule that matches ends the evaluation, so a later rule
    never gets a vote and cannot make the outcome stricter. ``stop`` is
    "Always said" (section 1.2), so the pack's rules do carry it.

    The priorities are set explicitly here, because the whole point is the
    ORDER: the stop rule has to be evaluated first.
    """
    ruleset = compile_ruleset(
        {
            "version": "V",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-HOLD-STOP",
                    "priority": 10,
                    "enabled": True,
                    "text": f"{_ANY_AMOUNT}, then hold it for the analysts as "
                    "mule activity, and don't check any further rules.",
                },
                {
                    "id": "R-DECLINE",
                    "priority": 20,
                    "enabled": True,
                    "text": f"{_ANY_AMOUNT}, then decline it as an account takeover, "
                    "and keep checking the rest.",
                },
            ],
        }
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.decision is Decision.HOLD
    assert result.matched_rules == ("R-HOLD-STOP",)
    assert result.stopped is True


def test_a_stop_rule_can_still_win_with_a_stricter_decision() -> None:
    """A stop rule that declines is the whole answer."""
    ruleset = _ruleset_of(
        (
            "R-DECLINE-STOP",
            f"{_ANY_AMOUNT}, then decline it as an account takeover, "
            "and don't check any further rules.",
        ),
        (
            "R-HOLD",
            f"{_ANY_AMOUNT}, then hold it for the analysts as mule activity, "
            "and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.decision is Decision.DECLINE
    assert result.reason_codes == (ReasonCode.ACCOUNT_TAKEOVER,)
    assert result.stopped is True


# ---------------------------------------------------------------------------
# 4. Freeze only ever comes from a DECLINE.
# ---------------------------------------------------------------------------


def test_a_matched_decline_freezes_the_account() -> None:
    """A DECLINE rule that asks for the freeze gets it."""
    ruleset = _ruleset_of(
        (
            "R-DECLINE",
            f"{_ANY_AMOUNT}, then decline it as an account takeover, "
            "freeze the account, and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.decision is Decision.DECLINE
    assert result.freeze is True


def test_a_hold_that_asks_for_the_freeze_does_not_freeze() -> None:
    """``freeze`` is "Only on DECLINE rules" (section 1.2)."""
    ruleset = _ruleset_of(
        (
            "R-HOLD",
            f"{_ANY_AMOUNT}, then hold it for the analysts as mule activity, "
            "freeze the account, and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.decision is Decision.HOLD
    assert result.freeze is False


def test_a_freeze_from_any_matched_decline_applies() -> None:
    """Two DECLINE rules match; the one that asked for the freeze gets it.

    Both carry DECLINE, so the winning decision is DECLINE, and a freeze asked
    for by either of them applies. The reasons are both reported, because both
    carry the winning decision.
    """
    ruleset = _ruleset_of(
        (
            "R-DECLINE-FREEZE",
            f"{_ANY_AMOUNT}, then decline it as an account takeover, "
            "freeze the account, and keep checking the rest.",
        ),
        (
            "R-DECLINE-PLAIN",
            f"{_ANY_AMOUNT}, then decline it as card testing, and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.decision is Decision.DECLINE
    assert result.freeze is True


def test_a_decline_always_beats_a_hold() -> None:
    """DECLINE is strictly stricter than HOLD, so a DECLINE always wins.

    The test pins the invariant that makes the freeze guard above sound: no
    HOLD can ever beat a DECLINE, so a matched DECLINE's freeze request can
    never be out-voted.
    """
    ruleset = _ruleset_of(
        (
            "R-DECLINE-FREEZE",
            f"{_ANY_AMOUNT}, then decline it as an account takeover, "
            "freeze the account, and keep checking the rest.",
        ),
        (
            "R-HOLD",
            f"{_ANY_AMOUNT}, then hold it for the analysts as mule activity, "
            "and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.decision is Decision.DECLINE
    assert result.freeze is True


# ---------------------------------------------------------------------------
# 5. The severity order itself.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("left", "right"),
    [
        (Decision.DECLINE, Decision.HOLD),
        (Decision.DECLINE, Decision.APPROVE),
        (Decision.HOLD, Decision.APPROVE),
    ],
)
def test_the_severity_order_is_decline_hold_approve(left: Decision, right: Decision) -> None:
    """DECLINE > HOLD > APPROVE, in that order."""
    assert left.severity > right.severity


def test_the_severity_order_does_not_depend_on_the_enum_order() -> None:
    """The order comes from the severity table, not from the enum's order."""
    assert Decision.DECLINE.severity == 3
    assert Decision.HOLD.severity == 2
    assert Decision.APPROVE.severity == 1


# ---------------------------------------------------------------------------
# 6. The default outcome.
# ---------------------------------------------------------------------------


def test_no_match_uses_the_default_decision_and_its_reason() -> None:
    """A night where nothing matches falls back to the ruleset's default."""
    ruleset = compile_ruleset(
        {
            "version": "V",
            "default": {"decision": "HOLD", "reason": "MULE_ACTIVITY"},
            "rules": [
                {
                    "id": "R",
                    "priority": 10,
                    "enabled": True,
                    "text": "the amount is at least 50000 Taka, then decline it as an "
                    "account takeover, and don't check any further rules.",
                }
            ],
        }
    )
    result = evaluate(ruleset, {"event.amount": 10})
    assert result.decision is Decision.HOLD
    assert result.reason_codes == (ReasonCode.MULE_ACTIVITY,)
    assert result.matched_rules == ()
    assert result.matched_rule_id is None
    assert result.freeze is False


def test_a_disabled_rule_never_votes() -> None:
    """A disabled rule is skipped completely, so it cannot make the outcome stricter."""
    ruleset = compile_ruleset(
        {
            "version": "V",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-OFF",
                    "priority": 10,
                    "enabled": False,
                    "text": f"{_ANY_AMOUNT}, then decline it as an account takeover, "
                    "and keep checking the rest.",
                },
                {
                    "id": "R-ON",
                    "priority": 20,
                    "enabled": True,
                    "text": f"{_ANY_AMOUNT}, then hold it for the analysts as "
                    "mule activity, and keep checking the rest.",
                },
            ],
        }
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.decision is Decision.HOLD
    assert result.matched_rules == ("R-ON",)
