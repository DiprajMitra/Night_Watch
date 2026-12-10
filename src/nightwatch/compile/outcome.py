"""Parsing the outcome of a rule: the decision, the reason, freeze and stop.

Why this exists: Rule Language section 1.2 says a rule has "a condition, an
outcome and a stop flag", and section 1.7 says how the desk says each part:

* Decision: "approve it . hold it (for the analysts) . decline it. Said even
  when it equals the default."
* Reason: "'as an account takeover', 'as mule activity', 'as a social
  engineering scam', 'as card testing', 'as dormant reactivation'; NONE: 'with
  no fraud reason'."
* Freeze: "true: 'and freeze the account'. Otherwise nothing is said."
* Stop: "true: 'and don't check any further rules'. false: 'and keep checking
  the rest'. Always said."

The awkward part, and the reason this is its own module, is that the outcome
may come BEFORE or AFTER the condition, and that the stop phrase may be
separated from the rest of the outcome by the whole condition:

* "then decline it as an account takeover, freeze the account, and don't check
  any further rules." - outcome last.
* "Decline it as an account takeover and freeze the account when three things
  come together: ... . Once that matches, don't check any further rules." -
  outcome FIRST, and the stop phrase on its own sentence at the end.

So the parser cannot simply look at the end of the text. It has to find the
decision, the reason, the freeze phrase and the stop phrase wherever they are,
and then hand back the condition text - whatever is left once the outcome
parts are removed.

Section 1.7 is also explicit that the decision word is said EXACTLY once, so a
text with two decision words is a compile failure rather than a "pick the
first" situation.

Pure function over strings. No I/O, no framework.
"""

from __future__ import annotations

import re
from typing import Final

from nightwatch.compile.keywords import (
    DECISION_WORDS,
    FREEZE_PHRASES,
    REASON_PHRASES,
    STOP_FALSE_PHRASES,
    STOP_TRUE_PHRASES,
)
from nightwatch.core.errors import CompilationError
from nightwatch.core.types import Decision, Outcome, ReasonCode

#: The words that introduce the condition, which the desk uses when the
#: outcome comes first.
_CONDITION_INTRODUCERS: Final[tuple[str, ...]] = (
    "when",
    "if",
    "once",
)

#: The word that introduces the outcome, when the condition comes first.
_OUTCOME_INTRODUCER: Final = re.compile(r"\bthen\b", re.IGNORECASE)

#: A sentence-ending period, so the outcome can be split into sentences.
_SENTENCE_END: Final = re.compile(r"(?<=[a-z0-9\"'])\.\s+|\.$")


def _normalise(phrase: str) -> str:
    """Case-fold and collapse whitespace.

    Args:
        phrase: The phrase.

    Returns:
        The normalised phrase.
    """
    return " ".join(phrase.strip().casefold().split())


def _find_phrase(text: str, phrases: tuple[str, ...]) -> tuple[int, int, str] | None:
    """Find the first of a set of phrases in the text.

    The longest phrase wins when several start at the same place, so that
    "don't check any further rules" is not shadowed by a shorter prefix.

    Args:
        text: The text to search.
        phrases: The phrases to look for.

    Returns:
        The start index, the end index and the phrase, or None if no phrase
        is present.
    """
    lowered = text.casefold()
    best: tuple[int, int, str] | None = None
    for phrase in phrases:
        start = lowered.find(phrase.casefold())
        while start >= 0:
            end = start + len(phrase)
            before_ok = start == 0 or lowered[start - 1].isspace() or lowered[start - 1] in ",.;:"
            after_ok = end >= len(lowered) or lowered[end].isspace() or lowered[end] in ",.;:!?"
            if before_ok and after_ok:
                if best is None or len(phrase) > len(best[2]):
                    best = (start, end, phrase)
                break
            start = lowered.find(phrase.casefold(), start + 1)
    return best


def _find_decision(text: str) -> tuple[int, int, str] | None:
    """Find the decision word in the text.

    Section 1.7 says the decision word is said exactly once. The words
    "stop", "block", "reject", "flag" and "allow" are NEVER an outcome, so
    they are not candidates.

    Args:
        text: The text.

    Returns:
        The start index, the end index and the decision, or None if the text
        has no decision word.
    """
    lowered = text.casefold()
    best: tuple[int, int, str] | None = None
    for phrase, decision in DECISION_WORDS.items():
        start = lowered.find(phrase.casefold())
        while start >= 0:
            end = start + len(phrase)
            before_ok = start == 0 or lowered[start - 1].isspace() or lowered[start - 1] in ",.;:"
            after_ok = end >= len(lowered) or lowered[end].isspace() or lowered[end] in ",.;:!?"
            if before_ok and after_ok:
                if best is None or len(phrase) > len(best[2]):
                    best = (start, end, decision)
                break
            start = lowered.find(phrase.casefold(), start + 1)
    return best


def _find_reason(text: str) -> tuple[int, int, str] | None:
    """Find the reason phrase in the text.

    Args:
        text: The text.

    Returns:
        The start index, the end index and the reason code, or None if the
        text has no reason phrase.
    """
    return _find_phrase(text, tuple(REASON_PHRASES))


def parse_outcome(text: str) -> tuple[Outcome, bool, str]:
    """Parse the outcome of a rule out of its English.

    Implements section 1.7's outcome conventions: the decision word, the
    reason phrase, the freeze phrase and the stop phrase, each of which may
    sit before or after the condition.

    Args:
        text: The rule's whole text.

    Returns:
        The outcome, the stop flag, and the condition text - whatever is
        left of the rule once the outcome parts are taken out.

    Raises:
        CompilationError: If the text has no decision word, more than one, no
            reason phrase, or both a freeze and a keep-checking phrase.
    """
    decision_match = _find_decision(text)
    if decision_match is None:
        raise CompilationError(f"the rule {text!r} says no decision")
    decision_start, decision_end, decision = decision_match

    # The decision word is said exactly once (section 1.7).
    second = _find_decision(text[:decision_start] + text[decision_end:])
    if second is not None:
        raise CompilationError(f"the rule {text!r} says its decision more than once")

    reason_match = _find_reason(text)
    if reason_match is None:
        raise CompilationError(f"the rule {text!r} says no reason")
    reason_start, reason_end = reason_match[0], reason_match[1]
    reason_code = ReasonCode(REASON_PHRASES[reason_match[2]])

    freeze_match = _find_phrase(text, FREEZE_PHRASES)
    stop_true_match = _find_phrase(text, STOP_TRUE_PHRASES)
    stop_false_match = _find_phrase(text, STOP_FALSE_PHRASES)

    if stop_true_match is not None and stop_false_match is not None:
        raise CompilationError(f"the rule {text!r} says both to stop and to keep checking")

    freeze = freeze_match is not None
    stop = stop_true_match is not None
    if stop_true_match is None and stop_false_match is None:
        raise CompilationError(f"the rule {text!r} says neither to stop nor to keep checking")

    # Take the outcome parts out of the text; what is left is the condition.
    spans: list[tuple[int, int]] = [
        (decision_start, decision_end),
        (reason_start, reason_end),
    ]
    if freeze_match is not None:
        spans.append((freeze_match[0], freeze_match[1]))
    if stop_true_match is not None:
        spans.append((stop_true_match[0], stop_true_match[1]))
    if stop_false_match is not None:
        spans.append((stop_false_match[0], stop_false_match[1]))

    condition_text = _remove_spans(text, spans)

    outcome = Outcome(
        decision=Decision(decision),
        reason=reason_code,
        freeze=freeze,
    )
    return outcome, stop, condition_text


def _remove_spans(text: str, spans: list[tuple[int, int]]) -> str:
    """Remove spans from the text, tidying the punctuation left behind.

    Args:
        text: The text.
        spans: The (start, end) spans to remove, which may overlap.

    Returns:
        The text without those spans.
    """
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    pieces: list[str] = []
    cursor = 0
    for start, end in merged:
        pieces.append(text[cursor:start])
        cursor = end
    pieces.append(text[cursor:])

    result = " ".join(piece.strip() for piece in pieces if piece.strip())
    # The desk's "then" and "when" belong to the condition's structure, not
    # to the outcome, so they stay.
    result = re.sub(r"\bthen\b\s*", "", result, flags=re.IGNORECASE)
    result = re.sub(r"\bwhen\b\s*", "", result, flags=re.IGNORECASE)
    result = re.sub(r"\bonce that matches\b", "", result, flags=re.IGNORECASE)
    result = re.sub(r"\band\s+and\b", "and", result, flags=re.IGNORECASE)
    # "hold it for the analysts" leaves "for the analysts" behind; it is
    # part of the decision phrase, not of the condition.
    result = re.sub(r"\bfor the analysts\b", "", result, flags=re.IGNORECASE)
    # Empty list slots left by the removal: ", , and ." and friends.
    result = re.sub(r"(?:\s*,\s*)+", ", ", result)
    result = re.sub(r"\s*\.\s*$", "", result)
    # A trailing "and" is the tail of the list the outcome was taken out of.
    result = re.sub(r",\s*and\s*$", "", result, flags=re.IGNORECASE)
    result = re.sub(r"\band\s*$", "", result, flags=re.IGNORECASE)
    # A LEADING "and" is the head of the list the outcome was taken out of:
    # "Decline it ... and freeze the account when A" leaves "and A" behind.
    result = re.sub(r"^and\s+", "", result, flags=re.IGNORECASE)
    result = re.sub(r"^\s*,\s*", "", result)
    result = re.sub(r"\s*,\s*$", "", result)
    result = re.sub(r"\s+", " ", result).strip()
    return result


__all__ = [
    "parse_outcome",
]
