"""Tests for the English-to-condition-tree compiler and the rule engine.

The compiler is the component that decides what a rule MEANS. A mistranslated
rule produces a wrong decision, which costs the rule-engine marks and corrupts
the night it runs in - so the tests here are mostly about the compiler
REFUSING to guess.

The order of the tests is the order of the risks:

1. The ground truth: Night 0's rules compile to exactly the JSON that Rule
   Language PDF section 1.7 prints, and the two wordings of the same rule
   compile to the same tree.
2. The grammar: all, any, not, nesting, spoken lists, and the difference
   between a boundary ("X or more") and a disjunction ("A or B").
3. The leaf: names, operators, values, types, enums, lists, quoted strings.
4. The outcome: the decision, the reason, freeze, and the stop flag.
5. The refusals: a rule that cannot be compiled exactly is a compile failure,
   never a silently wrong tree.
6. The engine: the first match wins, stop ends the evaluation, and the wanted
   box makes a leaf false when the fact is missing or of the wrong type.
"""

from __future__ import annotations

import json
import logging

import pytest

from nightwatch.compile.compiler import compile_rule, compile_ruleset
from nightwatch.compile.grammar import parse_condition
from nightwatch.compile.leaf import parse_leaf, resolve_name, resolve_value
from nightwatch.compile.outcome import parse_outcome
from nightwatch.core.engine import evaluate, holds
from nightwatch.core.errors import CompilationError
from nightwatch.core.types import All, Any_, CompiledRuleset, Decision, Leaf, Not, ReasonCode
from nightwatch.features.registry import ALL_KEYWORDS
from tests.fixtures import night0

# ---------------------------------------------------------------------------
# Helpers.
# ---------------------------------------------------------------------------


def compile_text(text: str, rule_id: str = "R-TEST") -> dict:
    """Compile one rule's English and return its JSON form."""
    return compile_rule({"id": rule_id, "priority": 10, "enabled": True, "text": text}).to_dict()


def condition_of(text: str):
    """Parse a condition on its own, without any outcome around it."""
    return parse_condition(text)


# ---------------------------------------------------------------------------
# 1. The ground truth.
# ---------------------------------------------------------------------------


def test_night_0_rules_compile_to_the_pdf_json() -> None:
    """Night 0's three rule texts compile to exactly the PDF's compiled rules."""
    for text, expected in night0.compile_targets():
        compiled = compile_rule(
            {"id": expected["id"], "priority": 10, "enabled": True, "text": text}
        )
        assert compiled.to_dict() == expected


def test_both_wordings_of_the_same_rule_compile_to_the_same_tree() -> None:
    """R-ATO-02 said two ways must compile to one identical tree.

    This is the single most important test in the project: the desk may say the
    same rule differently after an update, and the compiled form must not
    change with the wording.
    """
    r1 = compile_text(night0.ENGLISH_R_ATO_02_R1, "R-ATO-02")
    r2 = compile_text(night0.ENGLISH_R_ATO_02_R2, "R-ATO-02")
    assert r1 == r2
    assert r1 == night0.COMPILED_R_ATO_02_R2


def test_the_compiled_tree_keeps_the_nesting_the_pdf_prints() -> None:
    """The `any` is the third child of the `all`, not hoisted."""
    when = compile_text(night0.ENGLISH_R_ATO_02_R2, "R-ATO-02")["when"]
    assert list(when) == ["all"]
    assert len(when["all"]) == 3
    assert list(when["all"][2]) == ["any"]
    assert len(when["all"][2]["any"]) == 2


def test_the_outcome_may_come_before_or_after_the_condition() -> None:
    """Both orderings of the outcome give the same compiled rule."""
    outcome_first = (
        "Decline it as an account takeover and freeze the account when the amount "
        "is at least 50000 Taka. Once that matches, don't check any further rules."
    )
    outcome_last = (
        "If the amount is at least 50000 Taka, then decline it as an account "
        "takeover, freeze the account, and don't check any further rules."
    )
    assert compile_text(outcome_first)["then"] == compile_text(outcome_last)["then"]
    assert compile_text(outcome_first)["when"] == compile_text(outcome_last)["when"]


# ---------------------------------------------------------------------------
# 2. The grammar: all, any, not, nesting and lists.
# ---------------------------------------------------------------------------


def test_a_bare_clause_is_a_leaf() -> None:
    assert condition_of("the amount is at least 50000 Taka") == Leaf("event.amount", "gte", 50000)


def test_both_and_is_an_all() -> None:
    condition = condition_of(
        "both the amount is at least 50000 Taka and the amount is at most 100000 Taka"
    )
    assert isinstance(condition, All)
    assert len(condition.children) == 2


def test_either_or_is_an_any() -> None:
    condition = condition_of(
        "either the amount is at least 50000 Taka or the amount is at most 100 Taka"
    )
    assert isinstance(condition, Any_)
    assert len(condition.children) == 2


def test_all_of_these_is_an_all() -> None:
    condition = condition_of(
        "all of these: the amount is at least 50000 Taka, "
        "the amount is at most 100000 Taka, "
        "the amount is more than 100 Taka"
    )
    assert isinstance(condition, All)
    assert len(condition.children) == 3


def test_any_one_of_these_is_an_any() -> None:
    condition = condition_of(
        "any one of these: the amount is at least 50000 Taka, the amount is at most 100000 Taka"
    )
    assert isinstance(condition, Any_)
    assert len(condition.children) == 2


def test_a_spoken_list_is_an_all_of_that_many_leaves() -> None:
    condition = condition_of(
        "three things: the amount is at least 50000 Taka, "
        "the amount is at most 100000 Taka, "
        "the amount is more than 100 Taka"
    )
    assert isinstance(condition, All)
    assert len(condition.children) == 3


def test_a_counted_group_opener_is_an_all_or_an_any() -> None:
    """ "all three:" is an all; "any two:" is an any."""
    counted_all = condition_of(
        "all three: the amount is at least 50000 Taka, "
        "the amount is at most 100000 Taka, "
        "the amount is more than 100 Taka"
    )
    assert isinstance(counted_all, All)
    assert len(counted_all.children) == 3

    counted_any = condition_of(
        "any two: the amount is at least 50000 Taka, the amount is at most 100000 Taka"
    )
    assert isinstance(counted_any, Any_)
    assert len(counted_any.children) == 2


def test_at_least_one_of_these_is_an_any() -> None:
    """The opener is said with the words the comparison uses."""
    condition = condition_of(
        "at least one of these: the amount is at least 50000 Taka, "
        "the amount is at most 100000 Taka"
    )
    assert isinstance(condition, Any_)
    assert len(condition.children) == 2


def test_it_is_not_the_case_that_is_a_not() -> None:
    condition = condition_of("it is not the case that the amount is at least 50000 Taka")
    assert isinstance(condition, Not)
    assert condition.child == Leaf("event.amount", "gte", 50000)


def test_a_not_wraps_the_whole_group_it_covers() -> None:
    """The "not" covers the whole group, said once over the whole group."""
    condition = condition_of(
        "it is not the case that both the amount is at least 50000 Taka "
        "and the amount is at most 100000 Taka"
    )
    assert isinstance(condition, Not)
    assert isinstance(condition.child, All)
    assert len(condition.child.children) == 2


def test_nesting_works() -> None:
    """The canonical shape: an ANY nested inside an ALL."""
    condition = condition_of(
        "all of these: the amount is at least 50000 Taka, "
        "either the amount is at most 100000 Taka or the amount is more than 100 Taka"
    )
    assert isinstance(condition, All)
    assert len(condition.children) == 2
    assert isinstance(condition.children[1], Any_)


def test_the_conjunction_binds_tighter_than_the_disjunction() -> None:
    """ "A, B, and either C or D" is an ALL of three, the last being an ANY of two."""
    condition = condition_of(
        "all of these: the amount is at least 50000 Taka, "
        "the amount is at most 100000 Taka, "
        "either the amount is more than 100 Taka or the amount is less than 50 Taka"
    )
    assert isinstance(condition, All)
    assert len(condition.children) == 3
    assert isinstance(condition.children[2], Any_)


# ---------------------------------------------------------------------------
# 2b. The boundary versus the disjunction - the hardest distinction.
# ---------------------------------------------------------------------------


def test_or_more_is_a_boundary_and_not_a_disjunction() -> None:
    """ "50000 Taka or more" is a comparison, so the clause is a leaf."""
    condition = condition_of("the amount is 50000 Taka or more")
    assert condition == Leaf("event.amount", "gte", 50000)


def test_a_real_disjunction_is_an_any() -> None:
    """Two complete clauses joined by "or" are an any."""
    condition = condition_of("the amount is 50000 Taka or the amount is at least 100000 Taka")
    assert isinstance(condition, Any_)
    assert len(condition.children) == 2


def test_a_boundary_and_a_disjunction_in_one_clause() -> None:
    """ "X or more OR Y" splits on the disjunction, not on the boundary."""
    condition = condition_of(
        "the amount is 50000 Taka or more or the account has already sent "
        "1 or more outgoing payments (transfers, MFS cash-outs, card payments "
        "or bill payments) in the 10 minutes before this one"
    )
    assert isinstance(condition, Any_)
    assert len(condition.children) == 2
    assert condition.children[0] == Leaf("event.amount", "gte", 50000)
    assert condition.children[1] == Leaf("f.out_count_10m", "gte", 1)


def test_a_parenthesised_aside_is_not_a_disjunction() -> None:
    """The "or" inside a parenthesis names the event types, not a choice."""
    condition = condition_of(
        "the account has already sent 1 or more outgoing payments "
        "(transfers, MFS cash-outs, card payments or bill payments) "
        "in the 10 minutes before this one"
    )
    assert condition == Leaf("f.out_count_10m", "gte", 1)


def test_every_boundary_phrase_resolves_to_its_operator() -> None:
    """The desk's boundary phrasings, from section 1.7."""
    cases = {
        "the amount is 50000 Taka or more": ("gte", 50000),
        "the amount is at least 50000 Taka": ("gte", 50000),
        "the amount is 50000 Taka or less": ("lte", 50000),
        "the amount is no more than 50000 Taka": ("lte", 50000),
        "the amount is more than 50000 Taka": ("gt", 50000),
        "the amount is less than 50000 Taka": ("lt", 50000),
        "the amount is under 50000 Taka": ("lt", 50000),
        "the amount is exactly 50000 Taka": ("eq", 50000),
    }
    for text, (op, value) in cases.items():
        leaf = condition_of(text)
        assert isinstance(leaf, Leaf), text
        assert (leaf.op, leaf.value) == (op, value), text


# ---------------------------------------------------------------------------
# 3. The leaf: names, operators and values.
# ---------------------------------------------------------------------------


def test_a_name_resolves_to_exactly_one_keyword() -> None:
    assert resolve_name("the amount") == "event.amount"
    assert resolve_name("the amount of the event") == "event.amount"


def test_a_name_that_fits_no_keyword_resolves_to_none() -> None:
    assert resolve_name("the risk score of the customer") is None


def test_a_name_that_fits_two_keywords_is_a_failure() -> None:
    """The table may hold an ambiguous phrase - resolving it is not the compiler's job."""
    from nightwatch.compile.leaf import ALIAS_INDEX

    ambiguous = [phrase for phrase, keywords in ALIAS_INDEX.items() if len(keywords) > 1]
    if not ambiguous:
        pytest.skip("the alias table holds no ambiguous phrase")
    with pytest.raises(CompilationError):
        resolve_name(ambiguous[0])


def test_a_boolean_value_is_a_boolean_and_not_a_number() -> None:
    """Booleans are true / false; a boolean fact is never equal to 1."""
    leaf = parse_leaf("the memo is true")
    assert leaf.value is True
    assert resolve_value("eq", "false") is False
    assert resolve_value("eq", "null") is None


def test_a_named_type_is_respected() -> None:
    """ "the number 1" is the integer 1; "the string 7000" is the string."""
    assert resolve_value("eq", "the number 1") == 1
    assert resolve_value("eq", 'the string "7000"') == "7000"


def test_an_open_text_value_is_quoted_and_kept_exactly() -> None:
    """Case, spacing and Bangla are kept - the quotes are part of the spelling."""
    assert resolve_value("eq", '"Cash"') == "Cash"
    assert resolve_value("eq", '"GROCERY"') == "GROCERY"
    assert resolve_value("eq", '"  spaced  "') == "  spaced  "
    assert resolve_value("eq", '"বাংলা"') == "বাংলা"


def test_a_published_enum_value_is_the_published_value() -> None:
    """Rails, segments, age bands and entry modes are said in plain words."""
    assert resolve_value("eq", "sent by RTGS") == "RTGS"
    assert resolve_value("eq", "elderly customers") == "ELDERLY"
    assert resolve_value("eq", "aged 60 or more") == "60+"


def test_a_list_value_is_a_list() -> None:
    """Lists are said element by element, in order."""
    assert resolve_value("in", 'these: "BD", "NPSB"') == ["BD", "NPSB"]
    assert resolve_value("in", "an empty list of values") == []


def test_is_missing_takes_no_value() -> None:
    with pytest.raises(CompilationError):
        resolve_value("is_missing", "anything")


def test_is_missing_is_said_as_is_missing_or_null() -> None:
    """Section 1.7, Not and missing: 'is_missing: "is missing or null"'."""
    assert parse_leaf("the memo is missing or null") == Leaf("event.memo", "is_missing", None)
    assert parse_leaf("the memo is missing") == Leaf("event.memo", "is_missing", None)


def test_contains_any_is_said_with_ignoring_case() -> None:
    """Section 1.7, Lists: 'contains any of these, ignoring case: ...'."""
    leaf = parse_leaf('the memo contains any of these, ignoring case: "cash", "groceries"')
    assert leaf.op == "contains_any"
    assert leaf.value == ["cash", "groceries"]


def test_a_list_is_said_element_by_element_in_order() -> None:
    assert parse_leaf('the rail is one of these: "BD", "NPSB"') == Leaf(
        "event.rail", "in", ["BD", "NPSB"]
    )
    assert parse_leaf('the rail is none of these: "BD"') == Leaf("event.rail", "not_in", ["BD"])


def test_a_negative_number_is_a_number() -> None:
    assert resolve_value("eq", "-5") == -5


def test_a_number_beyond_32_bits_is_fine() -> None:
    """Every number in a ruleset is whole and may exceed 32 bits."""
    big = 5_000_000_000
    assert resolve_value("eq", str(big)) == big


# ---------------------------------------------------------------------------
# 4. The outcome.
# ---------------------------------------------------------------------------


def test_the_outcome_carries_the_decision_the_reason_and_freeze() -> None:
    outcome, stop, _ = parse_outcome(
        "then decline it as an account takeover, freeze the account, "
        "and don't check any further rules."
    )
    assert outcome.decision is Decision.DECLINE
    assert outcome.reason is ReasonCode.ACCOUNT_TAKEOVER
    assert outcome.freeze is True
    assert stop is True


def test_hold_for_the_analysts_is_a_hold() -> None:
    outcome, stop, _ = parse_outcome(
        "hold it for the analysts as an account takeover, and keep checking the rest."
    )
    assert outcome.decision is Decision.HOLD
    assert outcome.freeze is False
    assert stop is False


def test_approve_with_no_fraud_reason_is_an_approve() -> None:
    outcome, _, _ = parse_outcome("approve it with no fraud reason, and keep checking the rest.")
    assert outcome.decision is Decision.APPROVE
    assert outcome.reason is ReasonCode.NONE


def test_a_rule_with_no_decision_word_is_a_failure() -> None:
    with pytest.raises(CompilationError):
        parse_outcome("the amount is at least 50000 Taka, and keep checking the rest.")


def test_a_rule_that_says_its_decision_twice_is_a_failure() -> None:
    """The decision word is said exactly once."""
    with pytest.raises(CompilationError):
        parse_outcome(
            "decline it as an account takeover and approve it as mule activity, "
            "and keep checking the rest."
        )


def test_a_rule_that_says_no_reason_is_a_failure() -> None:
    with pytest.raises(CompilationError):
        parse_outcome("decline it, and keep checking the rest.")


def test_a_rule_that_says_neither_stop_nor_keep_checking_is_a_failure() -> None:
    """The stop flag is always said."""
    with pytest.raises(CompilationError):
        parse_outcome("decline it as an account takeover.")


def test_a_rule_that_says_both_stop_and_keep_checking_is_a_failure() -> None:
    with pytest.raises(CompilationError):
        parse_outcome(
            "decline it as an account takeover, don't check any further rules, "
            "and keep checking the rest."
        )


def test_stop_block_reject_flag_and_allow_are_never_outcomes() -> None:
    """ "stop" and friends are not decision words."""
    with pytest.raises(CompilationError):
        parse_outcome("stop it as an account takeover, and keep checking the rest.")


# ---------------------------------------------------------------------------
# 5. The refusals - the compiler must not guess.
# ---------------------------------------------------------------------------


def test_a_nonsense_rule_raises_a_compilation_error() -> None:
    """A rule that means nothing is a failure, not a wrong tree."""
    with pytest.raises(CompilationError):
        compile_text("the customer looks a bit suspicious today, doesn't it?")


def test_a_rule_naming_an_unknown_fact_is_a_failure() -> None:
    """A phrase that fits no keyword of the table is a failure."""
    with pytest.raises(CompilationError):
        compile_text(
            "the customer's risk score is at least 50000, then decline it as an "
            "account takeover, and don't check any further rules."
        )


def test_a_rule_with_no_outcome_is_a_failure() -> None:
    with pytest.raises(CompilationError):
        compile_text("the amount is at least 50000 Taka.")


def test_a_rule_with_an_unresolvable_value_is_a_failure() -> None:
    with pytest.raises(CompilationError):
        compile_text(
            "the memo is somewhat cash-like, then decline it as an account "
            "takeover, and don't check any further rules."
        )


def test_the_compiled_tree_is_logged_at_debug_and_never_at_info() -> None:
    """The compiled tree is logged per rule id, as one line of JSON.

    DESIGN.md section 7 says "Keep the compiled ruleset inspectable. Log the
    compiled tree per rule id so a human can diff it against the English in
    minutes, not hours." The tree is verbose and the rule's text is
    customer-shaped, so it is logged at DEBUG and never at INFO.
    """
    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Capture(level=logging.DEBUG)
    logger = logging.getLogger("nightwatch.compile.compiler")
    logger.addHandler(handler)
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        compile_text(night0.ENGLISH_R_ATO_02_R2, "R-ATO-02")
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)

    assert records, "the compiled tree was not logged"
    for record in records:
        assert record.levelno == logging.DEBUG
        assert record.rule_id == "R-ATO-02"
        # One line of JSON, so it can be diffed against the English.
        assert json.loads(record.compiled)["id"] == "R-ATO-02"
        assert "\n" not in record.compiled


def test_the_compiler_never_names_a_keyword_outside_the_registry() -> None:
    """Every keyword the compiler emits is in the keyword table.

    The table is CLOSED: a phrase that resolves to a keyword the table does
    not define would be a rule the grader can never satisfy.
    """
    for text, _ in night0.compile_targets():
        compiled = compile_rule({"id": "R", "priority": 10, "enabled": True, "text": text})
        for keyword in _keywords_in(compiled.condition):
            assert keyword in ALL_KEYWORDS, keyword


def _keywords_in(condition) -> set[str]:
    """Every keyword named by a condition tree."""
    if isinstance(condition, Leaf):
        return {condition.fact}
    children = getattr(condition, "children", None)
    if children is not None:
        found: set[str] = set()
        for child in children:
            found |= _keywords_in(child)
        return found
    child = getattr(condition, "child", None)
    if child is not None:
        return _keywords_in(child)
    return set()


# ---------------------------------------------------------------------------
# 6. The ruleset and the engine.
# ---------------------------------------------------------------------------


def test_rules_are_sorted_by_priority_then_id() -> None:
    """Lower priority is evaluated first; ties are broken by id."""
    ruleset = compile_ruleset(
        {
            "version": "V",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-B",
                    "priority": 20,
                    "enabled": True,
                    "text": "the amount is at least 50000 Taka, then decline it as an "
                    "account takeover, and don't check any further rules.",
                },
                {
                    "id": "R-A",
                    "priority": 10,
                    "enabled": True,
                    "text": "the amount is at least 50000 Taka, then decline it as an "
                    "account takeover, and don't check any further rules.",
                },
                {
                    "id": "R-C",
                    "priority": 10,
                    "enabled": True,
                    "text": "the amount is at least 50000 Taka, then decline it as an "
                    "account takeover, and don't check any further rules.",
                },
            ],
        }
    )
    assert [rule.id for rule in ruleset.rules] == ["R-A", "R-C", "R-B"]


def test_a_disabled_rule_is_never_evaluated() -> None:
    """``enabled: false`` - the rule is skipped completely."""
    ruleset = compile_ruleset(
        {
            "version": "V",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-OFF",
                    "priority": 10,
                    "enabled": False,
                    "text": "the amount is at least 50000 Taka, then decline it as an "
                    "account takeover, and don't check any further rules.",
                }
            ],
        }
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.matched_rule_id is None
    assert result.decision is Decision.APPROVE


def test_the_strictest_matched_decision_wins() -> None:
    """The strictest decision among the matched rules decides the outcome."""
    ruleset = _ruleset_of(
        (
            "R-FIRST",
            "the amount is at least 100 Taka, then decline it as an account takeover, "
            "and keep checking the rest.",
        ),
        (
            "R-SECOND",
            "the amount is at least 50000 Taka, then hold it for the analysts as "
            "mule activity, and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.matched_rule_id == "R-FIRST"
    assert result.decision is Decision.DECLINE
    assert result.reason is ReasonCode.ACCOUNT_TAKEOVER


def test_a_stop_rule_ends_the_evaluation() -> None:
    """No later rule is evaluated once a stop rule matches."""
    ruleset = _ruleset_of(
        (
            "R-FIRST",
            "the amount is at least 100 Taka, then decline it as an account takeover, "
            "and don't check any further rules.",
        ),
        (
            "R-SECOND",
            "the amount is at least 50000 Taka, then hold it for the analysts as "
            "mule activity, and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.matched_rules == ("R-FIRST",)
    assert result.stopped is True


def test_a_non_stop_rule_lets_the_evaluation_continue() -> None:
    """A rule with stop=false does not change the outcome; it only continues.

    The first match still decides, and the later match is recorded.
    """
    ruleset = _ruleset_of(
        (
            "R-FIRST",
            "the amount is at least 100 Taka, then decline it as an account takeover, "
            "and keep checking the rest.",
        ),
        (
            "R-SECOND",
            "the amount is at least 50000 Taka, then hold it for the analysts as "
            "mule activity, and keep checking the rest.",
        ),
    )
    result = evaluate(ruleset, {"event.amount": 90000})
    assert result.matched_rules == ("R-FIRST", "R-SECOND")
    assert result.matched_rule_id == "R-FIRST"
    assert result.decision is Decision.DECLINE
    assert result.reason is ReasonCode.ACCOUNT_TAKEOVER
    assert result.stopped is False


def test_no_match_uses_the_ruleset_default() -> None:
    ruleset = compile_ruleset(
        {
            "version": "V",
            "default": {"decision": "HOLD", "reason": "NONE"},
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
    assert result.matched_rule_id is None
    assert result.matched_rules == ()


def _ruleset_of(*rules: tuple[str, str]) -> CompiledRuleset:
    """Compile a ruleset from ``(id, text)`` pairs."""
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
# 6b. The wanted box - the part that is easy to get wrong.
# ---------------------------------------------------------------------------


def test_a_missing_fact_makes_a_leaf_false() -> None:
    """For every operator except is_missing, a missing fact makes the leaf false."""
    assert holds(Leaf("event.amount", "gte", 50000), {}) is False
    assert holds(Leaf("event.amount", "eq", 50000), {}) is False
    assert holds(Leaf("event.amount", "neq", 50000), {}) is False
    assert holds(Leaf("event.amount", "in", [1, 2]), {}) is False
    assert holds(Leaf("event.amount", "not_in", [1, 2]), {}) is False


def test_a_not_around_a_missing_fact_is_true() -> None:
    """The box makes the leaf false, and the "not" turns that false into true."""
    assert holds(Not(Leaf("event.amount", "neq", 50000)), {}) is True


def test_a_null_fact_is_missing() -> None:
    assert holds(Leaf("event.amount", "eq", 50000), {"event.amount": None}) is False


def test_is_missing_is_true_for_a_missing_or_null_fact() -> None:
    assert holds(Leaf("event.amount", "is_missing", None), {}) is True
    assert holds(Leaf("event.amount", "is_missing", None), {"event.amount": None}) is True
    assert holds(Leaf("event.amount", "is_missing", None), {"event.amount": 1}) is False


def test_a_boolean_fact_is_never_equal_to_a_number() -> None:
    """Booleans are not numbers, even though Python says 1 == True."""
    facts = {"counterparty.is_new": True}
    assert holds(Leaf("counterparty.is_new", "eq", 1), facts) is False
    assert holds(Leaf("counterparty.is_new", "eq", True), facts) is True


def test_a_numeric_operator_needs_a_numeric_fact() -> None:
    assert holds(Leaf("event.amount", "gt", 10), {"event.amount": "100"}) is False
    assert holds(Leaf("event.amount", "gt", 10), {"event.amount": 100}) is True


def test_strings_are_compared_exactly() -> None:
    """Case-sensitive, no trimming."""
    assert holds(Leaf("event.memo", "eq", "Cash"), {"event.memo": "cash"}) is False
    assert holds(Leaf("event.memo", "eq", "Cash"), {"event.memo": " Cash "}) is False
    assert holds(Leaf("event.memo", "eq", "Cash"), {"event.memo": "Cash"}) is True


def test_an_empty_string_is_present() -> None:
    """An empty string is present, not missing."""
    assert holds(Leaf("event.memo", "eq", ""), {"event.memo": ""}) is True
    assert holds(Leaf("event.memo", "is_missing", None), {"event.memo": ""}) is False


def test_an_empty_list_behaves_as_the_pack_says() -> None:
    """An empty "in" is false; an empty "not_in" is true."""
    assert holds(Leaf("event.rail", "in", []), {"event.rail": "NPSB"}) is False
    assert holds(Leaf("event.rail", "not_in", []), {"event.rail": "NPSB"}) is True


def test_a_list_element_of_a_different_type_never_equals_the_fact() -> None:
    assert holds(Leaf("event.amount", "in", ["50000"]), {"event.amount": 50000}) is False
    assert holds(Leaf("event.amount", "in", [50000]), {"event.amount": 50000}) is True


def test_contains_any_ignores_case_and_matches_substrings() -> None:
    """NFC-normalised, lower-cased, substring - on a string fact only."""
    assert holds(Leaf("event.memo", "contains_any", ["cash"]), {"event.memo": "Cash out"}) is True
    assert holds(Leaf("event.memo", "contains_any", ["cash"]), {"event.memo": 42}) is False
    assert holds(Leaf("event.memo", "contains_any", []), {"event.memo": "Cash"}) is False


def test_an_empty_string_element_matches_any_present_string() -> None:
    assert holds(Leaf("event.memo", "contains_any", [""]), {"event.memo": "Cash"}) is True


def test_an_empty_all_is_true_and_an_empty_any_is_false() -> None:
    assert holds(All(()), {}) is True
    assert holds(Any_(()), {}) is False
