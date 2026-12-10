"""Running a compiled ruleset against one event's facts.

Why this exists: Rule Language section 1.1 says the job is to "run it exactly".
This module is that running. It walks the compiled rules in evaluation order,
tests each condition against the facts map, and reports what the matched rules
decide together.

Three rules from the pack shape the whole module:

* Rule Language section 1.2: "``priority`` - Lower is evaluated first. Ties
  are broken by id in ascending code-point order." and "``stop`` - If this rule
  **matches**, no later rule is evaluated. A stop rule that does not match has
  no effect."
* Rule Language section 1.4, the WANTED box: "For every operator except
  ``is_missing``, the leaf is false if the fact is missing, null, or of a type
  the operator or value does not accept. This includes ``neq`` and
  ``not_in``."
* The organizers' clarification on several matched rules: "The rule engine
  chooses the strictest decision among the matched rules: DECLINE > HOLD >
  APPROVE."

The wanted box is the part that is easy to get wrong and expensive to get
wrong. A rule that says "the memo is not equal to \\"Cash\\"" is false when the
memo is missing - NOT true. A rule that says "the payee is new equals the
number 1" never matches, even when the payee is new, because booleans are not
numbers. The box is applied ONCE, in :func:`_leaf_holds`, so that every
operator inherits it and no operator can forget it.

The STRICTEST WINS rule is the other part that is easy to get wrong. It is NOT
first-match-wins: a rule with ``stop: false`` that matches does not end the
evaluation, and a later rule may match with a stricter decision. Every matched
rule gets a vote, and the strictest decision among them decides. The
organizers' second clarification says the same thing about the reasons:
"reason_codes contains reasons only from matched rules whose decision is the
winning rule-engine decision, not from every matched rule."

The engine is a pure function: a compiled ruleset and a facts map in, a
:class:`MatchResult` out. No I/O, no framework imports, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from nightwatch.core.text import contains_any
from nightwatch.core.types import (
    All,
    Any_,
    CompiledRule,
    CompiledRuleset,
    Condition,
    Decision,
    Leaf,
    Not,
    ReasonCode,
)

#: The operators that compare a number with a number.
_NUMERIC_OPS: frozenset[str] = frozenset({"gt", "gte", "lt", "lte"})

#: The operators that compare for equality, with the value of the same JSON
#: type as the fact.
_EQUALITY_OPS: frozenset[str] = frozenset({"eq", "neq"})

#: The operators that take a list of values.
_LIST_OPS: frozenset[str] = frozenset({"in", "not_in"})


@dataclass(frozen=True, slots=True)
class MatchResult:
    """What the rule engine decided for one event.

    Rule Language section 1.2: the ``default`` of the ruleset "is used when no
    rule matches". So a result with no matched rule carries the default
    decision and the default reason, and ``matched_rule_id`` is None.

    ``decision`` is the STRICTEST decision among the matched rules - the
    organizers' clarification: "DECLINE > HOLD > APPROVE". When no rule
    matches, it is the ruleset's default decision.

    ``matched_rules`` is the list of EVERY rule that matched, in evaluation
    order. A rule with ``stop: false`` does not end the evaluation, so more
    than one rule may match.

    ``reason_codes`` holds the reasons of the matched rules whose decision is
    the winning decision - and only those. The organizers' clarification:
    "reason_codes contains reasons only from matched rules whose decision is
    the winning rule-engine decision, not from every matched rule." So if a
    HOLD rule and a DECLINE rule both matched, the DECLINE wins and only the
    DECLINE rule's reasons appear. The reasons are in evaluation order, and a
    rule that says ``NONE`` contributes its ``NONE``.

    ``freeze`` is true only when the winning decision is a DECLINE and one of
    the DECLINE rules asked to freeze. Rule Language section 1.2: "``freeze`` -
    Only on DECLINE rules. Not said means false."

    ``stopped`` says whether the evaluation ended early because a matched rule
    said to stop.
    """

    decision: Decision
    reason_codes: tuple[ReasonCode, ...]
    freeze: bool
    matched_rule_id: str | None
    matched_rules: tuple[str, ...]
    stopped: bool

    @property
    def reason(self) -> ReasonCode:
        """The single reason code, for the cases where there is only one.

        The response carries a LIST of reason codes, so this property is only
        a convenience for callers that know there is one - the default
        outcome, or a ruleset where only one rule matched.

        Returns:
            The first reason code, or ``NONE`` when there is none.
        """
        if not self.reason_codes:
            return ReasonCode.NONE
        return self.reason_codes[0]


def evaluate(ruleset: CompiledRuleset, facts: dict[str, Any]) -> MatchResult:
    """Evaluate a compiled ruleset against one event's facts.

    The rules are walked in evaluation order - ``(priority, id)`` ascending,
    which :meth:`CompiledRuleset.from_rules` has already arranged.

    Every rule whose condition is true MATCHES. A rule with ``stop: true``
    ends the evaluation there, so no later rule is even looked at. A rule with
    ``stop: false`` does not end the evaluation, and the later rules are
    matched too.

    The matched rules decide TOGETHER: the outcome is the STRICTEST decision
    among them, "DECLINE > HOLD > APPROVE" (the organizers' clarification).
    The reasons that come back are the reasons of the matched rules that
    carry the winning decision, and nothing else.

    A disabled rule is skipped completely: it is never evaluated, its facts are
    never read, and it can never appear in ``matched_rules``.

    Args:
        ruleset: The compiled ruleset in force for this event.
        facts: The facts map, keyed by keyword.

    Returns:
        The result of the evaluation.
    """
    matched: list[str] = []
    matched_rules: list[CompiledRule] = []
    stopped = False

    for rule in ruleset.enabled_rules():
        if not holds(rule.condition, facts):
            continue
        matched.append(rule.id)
        matched_rules.append(rule)
        if rule.stop:
            stopped = True
            break

    if not matched_rules:
        return MatchResult(
            decision=ruleset.default_decision,
            reason_codes=(ruleset.default_reason,),
            freeze=False,
            matched_rule_id=None,
            matched_rules=(),
            stopped=False,
        )

    decision = max(
        (rule.outcome.decision for rule in matched_rules),
        key=lambda candidate: candidate.severity,
    )

    # The reasons come from the matched rules that carry the WINNING decision
    # only - not from every matched rule. (Organizers' clarification.)
    reason_codes = tuple(
        rule.outcome.reason for rule in matched_rules if rule.outcome.decision is decision
    )

    # "freeze - Only on DECLINE rules." So a winning HOLD never freezes, and a
    # winning DECLINE freezes only if one of the DECLINE rules asked for it.
    freeze = False
    if decision is Decision.DECLINE:
        freeze = any(
            rule.outcome.freeze
            for rule in matched_rules
            if rule.outcome.decision is Decision.DECLINE
        )

    # The winning rule id is the FIRST matched rule that carries the winning
    # decision, so that a repeated strictest rule reports the one that
    # evaluated first.
    winner = next(rule for rule in matched_rules if rule.outcome.decision is decision)

    return MatchResult(
        decision=decision,
        reason_codes=reason_codes,
        freeze=freeze,
        matched_rule_id=winner.id,
        matched_rules=tuple(matched),
        stopped=stopped,
    )


def holds(condition: Condition, facts: dict[str, Any]) -> bool:
    """Whether a condition tree is true for a facts map.

    Rule Language section 1.3: "Every condition is exactly true or false.
    There is no third value and nothing ever raises an error."

    The four shapes are exactly what the section names:

    * ``{"all": [c1, c2, ...]}`` - "Every child is true. An empty all is true."
    * ``{"any": [c1, c2, ...]}`` - "At least one child is true. An empty any is
      false."
    * ``{"not": c}`` - "The child is false."
    * ``{"fact": f, "op": o, "value": v}`` - the comparison.

    Args:
        condition: The condition node.
        facts: The facts map, keyed by keyword.

    Returns:
        True if the condition holds.

    Raises:
        TypeError: If the condition is not one of the four shapes.
    """
    if isinstance(condition, All):
        return all(holds(child, facts) for child in condition.children)
    if isinstance(condition, Any_):
        return any(holds(child, facts) for child in condition.children)
    if isinstance(condition, Not):
        return not holds(condition.child, facts)
    if isinstance(condition, Leaf):
        return _leaf_holds(condition, facts)
    raise TypeError(f"not a condition: {condition!r}")


def _leaf_holds(leaf: Leaf, facts: dict[str, Any]) -> bool:
    """Whether one leaf is true, applying the wanted box.

    Rule Language section 1.4, the WANTED box: "For every operator except
    ``is_missing``, the leaf is false if the fact is missing, null, or of a
    type the operator or value does not accept. This includes ``neq`` and
    ``not_in``. A surrounding ``not`` then turns that false into true, and
    that is intended."

    The box is applied FIRST, before any operator logic, so that no operator
    can forget it and no operator can accidentally invert it.

    Args:
        leaf: The leaf.
        facts: The facts map, keyed by keyword.

    Returns:
        True if the leaf holds.
    """
    if leaf.op == "is_missing":
        return _is_missing(leaf, facts)

    present = facts.get(leaf.fact)
    if present is None:
        # Missing, null, or a keyword the table does not define - all of them
        # count as missing, and the box makes the leaf false.
        return False

    if leaf.op in _EQUALITY_OPS:
        return _equality_holds(leaf, present)
    if leaf.op in _NUMERIC_OPS:
        return _numeric_holds(leaf, present)
    if leaf.op in _LIST_OPS:
        return _list_holds(leaf, present)
    if leaf.op == "contains_any":
        return _contains_any_holds(leaf, present)
    raise ValueError(f"unknown operator: {leaf.op!r}")


def _is_missing(leaf: Leaf, facts: dict[str, Any]) -> bool:
    """Whether the fact is missing or null.

    Rule Language section 1.4: ``is_missing`` is "The fact is missing or
    null." It is the one operator the wanted box does not apply to, and it is
    the only one whose value is ignored.

    Args:
        leaf: The leaf.
        facts: The facts map, keyed by keyword.

    Returns:
        True if the fact is missing or null.
    """
    return facts.get(leaf.fact) is None


def _same_json_type(left: Any, right: Any) -> bool:
    """Whether two values have the same JSON type.

    Rule Language section 1.4: "Types are strict. JSON has strings, numbers
    and booleans, and booleans are not numbers."

    The subtlety is that in Python ``True == 1`` and ``isinstance(True, int)``
    is true, so a naive comparison would make a boolean fact equal to a
    numeric value. JSON has no such accident: ``true`` is not ``1``.

    Args:
        left: The fact's value.
        right: The leaf's value.

    Returns:
        True if the values have the same JSON type.
    """
    left_is_bool = isinstance(left, bool)
    right_is_bool = isinstance(right, bool)
    if left_is_bool != right_is_bool:
        return False
    if left_is_bool:
        return True
    if isinstance(left, str) != isinstance(right, str):
        return False
    if isinstance(left, str):
        return True
    if isinstance(left, int) and isinstance(right, int):
        return True
    # A list or a dict on either side: JSON equality of arrays and objects is
    # structural, and the leaf value may hold one.
    return type(left) is type(right)


def _equality_holds(leaf: Leaf, present: Any) -> bool:
    """Whether an ``eq`` or ``neq`` leaf holds.

    Rule Language section 1.4: "Equal / not equal. Strings are compared
    exactly: case-sensitive, no trimming."

    The comparison is case-sensitive and untrimmed, so it is a plain
    ``==`` on the raw values - never on their normalised forms.

    Args:
        leaf: The leaf.
        present: The fact's value, which is present and not null.

    Returns:
        True if the leaf holds.
    """
    if not _same_json_type(present, leaf.value):
        return False
    equal = present == leaf.value
    return equal if leaf.op == "eq" else not equal


def _numeric_holds(leaf: Leaf, present: Any) -> bool:
    """Whether a ``gt``, ``gte``, ``lt`` or ``lte`` leaf holds.

    Rule Language section 1.4: "Numeric comparison. The fact must be a
    number."

    A boolean is not a number, so a boolean fact is false here even though
    Python would let it be compared with an int.

    Args:
        leaf: The leaf.
        present: The fact's value, which is present and not null.

    Returns:
        True if the leaf holds.
    """
    if not isinstance(present, int) or isinstance(present, bool):
        return False
    if not isinstance(leaf.value, int) or isinstance(leaf.value, bool):
        return False
    if leaf.op == "gt":
        return present > leaf.value
    if leaf.op == "gte":
        return present >= leaf.value
    if leaf.op == "lt":
        return present < leaf.value
    return present <= leaf.value


def _list_holds(leaf: Leaf, present: Any) -> bool:
    """Whether an ``in`` or ``not_in`` leaf holds.

    Rule Language section 1.4: "The fact equals one / none of the elements.
    An empty array: ``in`` is false, ``not_in`` is true."

    and: "In ``in`` and ``not_in``, an element of a different type never
    equals the fact."

    The empty case is worth spelling out, because it is the one place where
    the result is true without the fact matching anything: an empty
    ``not_in`` is true because no element equals the fact.

    Args:
        leaf: The leaf.
        present: The fact's value, which is present and not null.

    Returns:
        True if the leaf holds.
    """
    elements = leaf.value
    if not isinstance(elements, list):
        raise ValueError(f"the operator {leaf.op!r} needs a list value")

    matched = any(_same_json_type(present, element) and present == element for element in elements)
    return matched if leaf.op == "in" else not matched


def _contains_any_holds(leaf: Leaf, present: Any) -> bool:
    """Whether a ``contains_any`` leaf holds.

    Rule Language section 1.4: "After Unicode NFC normalization and
    lower-casing of both sides, the fact contains at least one element as a
    substring. An empty array is false."

    and: "``contains_any`` on a fact that is not a string is false, and an
    empty-string element matches any present string."

    Args:
        leaf: The leaf.
        present: The fact's value, which is present and not null.

    Returns:
        True if the leaf holds.
    """
    elements = leaf.value
    if not isinstance(elements, list):
        raise ValueError("contains_any needs a list value")
    if not isinstance(present, str):
        return False
    needles = [element for element in elements if isinstance(element, str)]
    return contains_any(needles, present)


__all__ = [
    "MatchResult",
    "evaluate",
    "holds",
]
