"""Turning a rule's English into an exact condition tree.

Why this exists: Rule Language section 1.1 says the desk speaks its rules, and
that our job is to "link each phrase of the text to its keyword; rebuild the
exact rule (condition, outcome and stop) in the language of this section; run
it exactly."

This module is that rebuild. It is a PURE function of the text: no I/O, no
network, no model, no framework import. That is not a stylistic preference -
DESIGN.md section 17 draws "the one real architectural line" at exactly this
place, and Rule Language section 1.8 gives the compiler a hard budget (it
counts towards the 8-second limit of the SESSION_START / RULES_UPDATE request).

The one thing this module will not do is guess. If a phrase names no keyword,
or names more than one, or an operator cannot be resolved, or the structure
does not parse, the compile FAILS with a :class:`CompilationError`, and the
API layer answers 422. DESIGN.md section 7 says why: "A 422 costs one night;
a wrong guess costs the night."

The compiled tree is logged per rule id at DEBUG, one line of JSON, so a human
can diff it against the English in seconds. Never at INFO - the text is
verbose and it is customer-shaped.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from nightwatch.compile.grammar import parse_condition
from nightwatch.compile.outcome import parse_outcome
from nightwatch.core.errors import CompilationError
from nightwatch.core.types import (
    All,
    CompiledRule,
    CompiledRuleset,
    Condition,
    Decision,
    Outcome,
    ReasonCode,
    RuleSet,
)

logger = logging.getLogger(__name__)

#: The condition a disabled rule carries. It is never evaluated, because a
#: disabled rule is skipped completely (Rule Language section 1.2).
_EMPTY_CONDITION: Condition = All(())

#: The outcome a disabled rule carries, for the same reason.
_OUTCOME_PLACEHOLDER = Outcome(decision=Decision.APPROVE, reason=ReasonCode.NONE)


def compile_rule(rule_json: dict[str, Any]) -> CompiledRule:
    """Compile one rule's English into a compiled rule.

    Implements Rule Language section 1.1's job: "link each phrase of the text
    to its keyword; rebuild the exact rule (condition, outcome and stop)".

    The rule's JSON carries only its id, priority, enabled flag and text -
    "Only ``version``, ``default``, and each rule's ``id``, ``priority`` and
    ``enabled`` are JSON. The condition, outcome and stop flag live inside
    ``text``." (section 1.2)

    Args:
        rule_json: The rule as it arrives from the grader.

    Returns:
        The compiled rule.

    Raises:
        CompilationError: If the text cannot be compiled exactly.
    """
    rule_id = rule_json.get("id", "")
    try:
        text = rule_json["text"]
    except KeyError as exc:
        raise CompilationError(f"the rule {rule_id!r} has no text") from exc

    try:
        outcome, stop, condition_text = parse_outcome(text)
        condition = parse_condition(condition_text)
    except CompilationError as exc:
        raise CompilationError(f"the rule {rule_id!r} does not compile: {exc}") from exc

    compiled = CompiledRule(
        id=rule_id,
        priority=rule_json.get("priority", 0),
        enabled=rule_json.get("enabled", True),
        condition=condition,
        outcome=outcome,
        stop=stop,
    )

    _log_compiled(compiled)
    return compiled


def compile_ruleset(ruleset_json: dict[str, Any]) -> CompiledRuleset:
    """Compile a whole ruleset.

    Rule Language section 1.2: "Lower is evaluated first. Ties are broken by
    id in ascending code-point order." The compiled rules are sorted that way,
    so the engine can simply walk the list.

    A disabled rule is still compiled and kept in the list - "``enabled:
    false`` - the rule is skipped completely" (section 1.2) means it is never
    EVALUATED, and a disabled rule that does not compile would be a ruleset
    the grader expects to work. Hmm - but the pack says "Rulesets from the
    grader are always well-formed", so this is a judgement call: a disabled
    rule's facts are never read, so its text never matters. Compiling it
    anyway would turn a harmless disabled rule into a 422.

    Args:
        ruleset_json: The ruleset as it arrives from the grader.

    Returns:
        The compiled ruleset, with its rules in evaluation order.

    Raises:
        CompilationError: If any ENABLED rule cannot be compiled.
    """
    ruleset = RuleSet.from_json(ruleset_json)

    compiled_rules: list[CompiledRule] = []
    for rule in ruleset.rules:
        if not rule.enabled:
            # A disabled rule is skipped completely, so its text is never
            # read and never needs to compile.
            compiled_rules.append(
                CompiledRule(
                    id=rule.id,
                    priority=rule.priority,
                    enabled=False,
                    condition=_EMPTY_CONDITION,
                    outcome=_OUTCOME_PLACEHOLDER,
                    stop=False,
                )
            )
            continue
        compiled_rules.append(
            compile_rule(
                {
                    "id": rule.id,
                    "priority": rule.priority,
                    "enabled": rule.enabled,
                    "text": rule.text,
                }
            )
        )

    return CompiledRuleset.from_rules(
        version=ruleset.version,
        default_decision=ruleset.default_decision,
        default_reason=ruleset.default_reason,
        rules=compiled_rules,
    )


def _log_compiled(rule: CompiledRule) -> None:
    """Log the compiled tree of one rule, at DEBUG.

    Rule Language section 1.7's compiled form is what the pack prints, so the
    log line is directly diffable against the PDF - which is what makes a
    mistranslation findable in seconds rather than hours.

    The log is at DEBUG, never INFO: the compiled tree is verbose, and the
    rule's text is customer-shaped.

    Args:
        rule: The compiled rule.
    """
    logger.debug(
        "compiled rule",
        extra={
            "rule_id": rule.id,
            "compiled": json.dumps(rule.to_dict(), sort_keys=True),
        },
    )


__all__ = [
    "compile_rule",
    "compile_ruleset",
]
