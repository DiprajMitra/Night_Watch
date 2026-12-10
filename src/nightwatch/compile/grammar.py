"""The connective layer: turning a run of English clauses into a condition tree.

Why this exists: Rule Language section 1.3 defines exactly four condition
shapes - a leaf, ``all``, ``any`` and ``not`` - and section 1.7 says how the
desk says each of them:

* "both ... and ...", "all of these: ...", "all three: ..." -> ``all``
* "either ... or ...", "any one of these: ...", "at least one of ..." -> ``any``
* "it is not the case that ...", "not ..." -> ``not``
* a spoken list ("three things: ...") -> ``all`` of that many leaves

This module finds those boundaries in the text and hands each clause to
:mod:`nightwatch.compile.leaf`, which resolves it to a leaf.

The hard part, and the one this module exists to get right, is telling a
DISJUNCTION from a BOUNDARY. "the amount is 50000 Taka **or more**" is a
comparison; "the amount is 50000 Taka **or** the account has already sent 1 or
more outgoing payments" is a disjunction. The two differ only in whether the
"or" is followed by a complete clause or by a comparison word, and section 1.7
is explicit that "X or more" is a boundary and never a disjunction.

The other hard part is that "or more" also contains an "or", so a naive split
on "or" shreds every boundary phrase in the language. The split therefore
happens at DEPTH ZERO of the clause structure, and the two phrasings that hold
a connective - "or more" and "or less" - are masked out before the split.
Only those two are masked: "at least", "at most", "more than" and the rest
hold none of the desk's connectives, and masking them would hide words the
leaf parser needs ("at least one of these:" is an opener, not a comparison).

Everything here is a pure function over strings. No I/O, no framework.
"""

from __future__ import annotations

import re
from typing import Final

from nightwatch.compile.keywords import (
    SPOKEN_LIST_CONNECTIVES,
)
from nightwatch.core.errors import CompilationError
from nightwatch.core.types import All, Any_, Condition, Not

#: The word "and", as the desk's conjunction.
_AND: Final = re.compile(r"\band\b", re.IGNORECASE)

#: The word "or", as the desk's disjunction.
_OR: Final = re.compile(r"\bor\b", re.IGNORECASE)

#: The word "both", which opens an ALL group.
_BOTH: Final = re.compile(r"\bboth\b", re.IGNORECASE)

#: The word "either", which opens an ANY group.
_EITHER: Final = re.compile(r"\beither\b", re.IGNORECASE)

#: The words that open a NOT group.
_NOT_PATTERN: Final = re.compile(r"\b(?:it\s+is\s+not\s+the\s+case\s+that|not)\b", re.IGNORECASE)

#: A spoken list opener: "three things come together:", "three conditions:",
#: "two of the following:". The number word is what tells us how many.
_SPOKEN_LIST: Final = re.compile(
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten)\s+"
    r"(?:things|conditions|checks|points|items)\b",
    re.IGNORECASE,
)

#: A group opener with a colon: "all of these:", "any one of these:".
#:
#: The "one" in "any one of these" is part of the opener, not a count, so it
#: is matched here rather than by the spoken-list pattern.
_GROUP_OPENER: Final = re.compile(
    r"\b(?:all|any|every)(?:\s+one)?\s+of\s+(?:these|the\s+following|them)\b\s*:?",
    re.IGNORECASE,
)

#: A group opener that counts its elements: "all three:", "any two:".
#:
#: The count says how many elements the group holds, which is a check on the
#: shape of the group - but the connective comes from the word in front of
#: the count, not from the count itself.
_COUNTED_GROUP_OPENER: Final = re.compile(
    r"\b(all|any|every)\s+"
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten)\b\s*:?",
    re.IGNORECASE,
)

#: The opener "at least one of these:" - an ANY, said with the words the
#: comparison uses.
#:
#: The phrase is found BEFORE the boundary words are masked, because "at
#: least" is one of the words the mask hides.
_AT_LEAST_ONE_OPENER: Final = re.compile(
    r"\bat\s+least\s+one\s+of\s+(?:these|the\s+following|them)\b\s*:?",
    re.IGNORECASE,
)

#: The filler the desk puts in front of a clause, and the "both of those"
#: that points back at the conjuncts already stated. Neither carries any
#: connective of its own.
#:
#: "on top of both of those either A or B" - the "both of those" refers to
#: the conjuncts before it; it is NOT an ALL opener, because the "and" that
#: would close it is not there.
_FILLER_PREFIX: Final = re.compile(
    r"^(?:on\s+top\s+of\s+(?:both\s+of\s+those|those|all\s+of\s+those)\s+|"
    r"in\s+addition\s+to\s+(?:both\s+of\s+those|those)\s+|"
    r"as\s+well\s+as\s+)",
    re.IGNORECASE,
)

#: The trailing "and" of a list, before the last element.
_LIST_TAIL_AND: Final = re.compile(r",\s*and\s+", re.IGNORECASE)

#: The leading "and" of a list, after a colon.
_LIST_LEAD_AND: Final = re.compile(r"^\s*and\s+", re.IGNORECASE)

#: How deep a condition may nest before the compile fails.
#:
#: DESIGN.md section 18: "Recursion depth limit in the compiler. The parser
#: recurses on nested ``all``/``any``/``not``. Untrusted text could blow the
#: stack. Cap depth at ~20 and fail the compile (-> 422) if exceeded."
#:
#: The rule text comes from the grader, but the service is public, so the
#: text is untrusted input: "hold it if any of these: all of these: any of
#: these: ..." would otherwise recurse until the stack ran out. Failing the
#: compile is the right answer - it is a 422, and a 422 costs one night.
#:
#: Twenty is far deeper than any rule the desk would write: the deepest
#: condition in Night 0 nests three levels.
MAX_CONDITION_DEPTH: Final = 20


def _depth_limit() -> int:
    """The configured depth limit.

    The limit is read from the settings at PARSE time, not at import time, so
    the setting is the one actually enforced and a test can change it.

    Returns:
        The maximum nesting depth.
    """
    from nightwatch.config import settings

    return max(1, settings.max_rule_depth)


def _clean(text: str) -> str:
    """Collapse whitespace and tidy the punctuation the desk uses.

    Args:
        text: The text.

    Returns:
        The tidied text.
    """
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([,.;:])", r"\1", text)
    return text


def _strip_parens(text: str) -> str:
    """Remove a parenthesised aside, keeping the words outside it.

    The desk writes "outgoing payments (transfers, MFS cash-outs, card payments
    or bill payments)". The aside names the event types and is already part of
    the alias, so it is removed before the clause is split - otherwise the
    "or" inside the parentheses would look like a disjunction.

    Args:
        text: The text.

    Returns:
        The text without its parenthesised asides.
    """
    previous = None
    while previous != text:
        previous = text
        text = re.sub(r"\([^()]*\)", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _mask_boundaries(text: str) -> tuple[str, list[str]]:
    """Hide the comparison words that contain a connective.

    "50000 Taka or more" contains an "or" that is NOT a disjunction. The
    comparison word is replaced by a placeholder that cannot be a connective, so
    the clause splitter never sees it. The placeholders are restored afterwards.

    Only the phrasings that actually hold a connective are masked. "or more"
    and "or less" hold an "or"; "at least", "at most", "no more than",
    "more than", "less than", "greater than", "fewer than", "exactly" and
    "equal to" hold none of the desk's connectives, so masking them would
    only hide words the leaf parser needs - "at least one of these:" is an
    opener, not a comparison.

    Args:
        text: The text.

    Returns:
        The masked text and the list of masked phrases, in order.
    """
    masked: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        masked.append(match.group(0))
        return f" \x00{len(masked) - 1}\x00 "

    text = re.sub(
        r"\b(?:or\s+more|or\s+less)\b",
        _replace,
        text,
        flags=re.IGNORECASE,
    )
    return text, masked


def _unmask(text: str, masked: list[str]) -> str:
    """Restore the phrases hidden by :func:`_mask_boundaries`.

    Args:
        text: The masked text.
        masked: The masked phrases, in order.

    Returns:
        The restored text.
    """
    for index, phrase in enumerate(masked):
        text = text.replace(f"\x00{index}\x00", phrase)
    return text


def _split_top_level(text: str, separator: re.Pattern[str]) -> list[str]:
    """Split a clause run on a separator that is at depth zero.

    The depth is the parenthesis nesting, because the desk's asides carry
    "or" and "and" of their own.

    Args:
        text: The clause run.
        separator: The separator pattern.

    Returns:
        The clauses, in order, with empty clauses dropped.
    """
    clauses: list[str] = []
    depth = 0
    start = 0
    for match in separator.finditer(text):
        if depth != 0:
            continue
        piece = text[start : match.start()]
        if piece.strip():
            clauses.append(piece.strip())
        start = match.end()
    tail = text[start:]
    if tail.strip():
        clauses.append(tail.strip())
    return clauses


def _strip_opener(text: str) -> tuple[str, str | None]:
    """Remove a group's opener word, returning what is left.

    "all of these:", "any one of these:", "all three:" and a spoken list all
    open a group whose elements are separated by commas. The opener's own
    colon and any trailing filler go with it.

    "either" and "both" are NOT handled here: in "either A or B" the "or" is
    the disjunction itself and in "both A and B" the "and" is the conjunction
    itself, so both words must survive for the clause splitter to find. They
    are handled by their own branches in :func:`_parse_clause_run`.

    Args:
        text: The text.

    Returns:
        The remaining text and the connective the opener meant, or None if
        there was no opener.
    """
    key = _clean(text)

    # "at least one of these:" - an ANY. It is matched first, because "at
    # least" is one of the words the boundary mask hides.
    at_least = _AT_LEAST_ONE_OPENER.search(key)
    if at_least is not None:
        rest = key[at_least.end() :].lstrip(" ,:-")
        return rest, "any"

    # A spoken list: "three things come together:", "two conditions:".
    spoken = _SPOKEN_LIST.search(key)
    if spoken is not None:
        connective = SPOKEN_LIST_CONNECTIVES.get(spoken.group(0).lower(), "all")
        rest = key[spoken.end() :].lstrip(" ,:-")
        rest = re.sub(r"^\s*(?:come\s+together|are\s+met|hold|apply|are\s+true)\b", "", rest)
        rest = rest.lstrip(" ,:-")
        return rest, connective

    # A group opener with a colon: "all of these:", "any one of these:".
    group = _GROUP_OPENER.search(key)
    if group is not None:
        opener = group.group(0).strip().lower()
        connective = "any" if opener.startswith(("any", "one")) else "all"
        rest = key[group.end() :].lstrip(" ,:-")
        return rest, connective

    # A group opener that counts its elements: "all three:", "any two:".
    counted = _COUNTED_GROUP_OPENER.search(key)
    if counted is not None:
        connective = "any" if counted.group(1).lower() == "any" else "all"
        rest = key[counted.end() :].lstrip(" ,:-")
        return rest, connective

    return key, None


def _split_list_elements(text: str) -> list[str]:
    """Split a spoken list into its elements.

    "A, B, and either C or D" -> ["A", "B", "either C or D"].

    The elements are separated by commas at depth zero, except that the comma
    before the final "and" is the list's own tail and does not start a new
    element.

    Args:
        text: The list body.

    Returns:
        The elements, in order.
    """
    pieces = _split_top_level(text, re.compile(r","))
    if len(pieces) >= 2:
        last = pieces[-1]
        last_stripped = _LIST_LEAD_AND.sub("", last).strip()
        # A trailing ", and X" is the list's tail: the element is "and X".
        if _LIST_LEAD_AND.match(last.strip()) is not None:
            pieces[-1] = last_stripped
            return pieces
        # "A, B, and C" - the last piece keeps its "and", which the clause
        # parser strips.
    return pieces


def _strip_leading_conjunction(text: str) -> str:
    """Remove a leading "and" or "or" from a clause.

    A list element may be introduced by "and": "A, B, and either C or D".

    Args:
        text: The clause.

    Returns:
        The clause without its leading conjunction.
    """
    return re.sub(r"^\s*(?:and|or)\s+", "", text.strip(), flags=re.IGNORECASE)


def parse_condition(text: str) -> Condition:
    """Parse a condition: a run of English clauses into a condition tree.

    Implements section 1.3's four condition shapes and section 1.7's grouping
    conventions.

    Args:
        text: The condition text.

    Returns:
        The condition tree.

    Raises:
        CompilationError: If the text does not parse into a condition.
    """
    body = _clean(text)
    body = _strip_leading_introducer(body)
    body = _strip_parens(body)

    # The boundary words are masked ONCE, at the top, so that the recursive
    # descent never sees the "or" of "X or more" as a disjunction. Masking
    # inside the recursion would nest the placeholders and lose them.
    masked_text, masked = _mask_boundaries(body)

    condition = _parse_clause_run(masked_text, masked, depth=0)
    if condition is None:
        raise CompilationError(f"could not parse the condition: {text!r}")
    return condition


def _strip_leading_introducer(text: str) -> str:
    """Remove the word that introduces a condition.

    "If the customer's SIM was swapped ..." - the "If" is how the desk opens
    a condition, not part of any clause.

    Args:
        text: The text.

    Returns:
        The text without its leading introducer.
    """
    stripped = text.strip()
    for introducer in ("if", "when", "once", "whenever"):
        if stripped.casefold().startswith(introducer + " "):
            return stripped[len(introducer) :].strip()
    return stripped


def _parse_clause_run(text: str, masked: list[str], depth: int) -> Condition | None:
    """Parse a run of clauses into a condition.

    The text reaching this function is already masked: the comparison words
    that hold a connective are placeholders, so a split on "or" or "and"
    cannot be fooled by "X or more".

    Args:
        text: The clause run, already masked.
        masked: The masked boundary phrases, in order.
        depth: How many levels of nesting this run is already inside.

    Returns:
        The condition, or None if the text holds no clause at all.

    Raises:
        CompilationError: If the condition nests deeper than
            :data:`MAX_CONDITION_DEPTH`.
    """
    if depth > _depth_limit():
        raise CompilationError(f"the condition nests deeper than {_depth_limit()} levels")

    body = _clean(text)
    if not body:
        return None

    # The desk's filler - "on top of both of those ..." - carries no
    # connective, so it goes before anything is looked for.
    body = _FILLER_PREFIX.sub("", body).strip()

    # A NOT group wraps everything that follows it.
    not_match = _NOT_PATTERN.search(body)
    if not_match is not None:
        inner = body[not_match.end() :].strip()
        child = _parse_clause_run(inner, masked, depth + 1)
        if child is None:
            raise CompilationError(f"the negation in {text!r} has no clause")
        return Not(child)

    # An opener may introduce a group: "all of these: A, B and C".
    rest, connective = _strip_opener(body)
    if connective is not None:
        children = _parse_pieces(_split_list_elements(rest), masked, depth + 1)
        if not children:
            raise CompilationError(f"the group in {text!r} has no elements")
        return All(tuple(children)) if connective == "all" else Any_(tuple(children))

    # "either A or B" - an ANY of the two sides. The "either" opener is
    # dropped and the "or" that closes it is the disjunction.
    either = _EITHER.search(body)
    if either is not None and either.start() == 0:
        pieces = _split_top_level(body[either.end() :], _OR)
        children = _parse_pieces(pieces, masked, depth + 1)
        if len(children) >= 2:
            return Any_(tuple(children))

    # "both A and B" - an ALL of the two sides. The "both" opener is dropped
    # and the "and" that closes it is the conjunction.
    both = _BOTH.search(body)
    if both is not None and both.start() == 0:
        pieces = _split_top_level(body[both.end() :], _AND)
        children = _parse_pieces(pieces, masked, depth + 1)
        if len(children) >= 2:
            return All(tuple(children))

    # "A and B" - an ALL of the parts. The conjunction binds tighter than
    # the disjunction, so this is tried FIRST: "A, B, and either C or D" is
    # an ALL of three, the last of which is an ANY of two - exactly the
    # shape Night 0's R-ATO-02 prints.
    pieces = _split_top_level(body, _AND)
    if len(pieces) >= 2:
        children = _parse_pieces(pieces, masked, depth + 1)
        if len(children) >= 2:
            return All(tuple(children))

    # A bare disjunction: "A or B". Only a disjunction between two COMPLETE
    # clauses is an "any" (DESIGN.md section 7); a boundary phrase never
    # reaches here, because its comparison word is masked.
    pieces = _split_top_level(body, _OR)
    if len(pieces) >= 2:
        children = _parse_pieces(pieces, masked, depth + 1)
        if len(children) >= 2:
            return Any_(tuple(children))

    # A single clause: a leaf. The clause is unmasked first, because the
    # leaf parser needs the boundary words back - "at least 50000 Taka" is
    # an operator the leaf resolves, and the placeholder would hide it.
    return _parse_leaf(_unmask(body, masked))


def _parse_pieces(pieces: list[str], masked: list[str], depth: int) -> list[Condition]:
    """Parse the sides of a disjunction or a conjunction.

    Args:
        pieces: The clause texts, already split.
        masked: The masked boundary phrases, in order.
        depth: How many levels of nesting the sides are already inside.

    Returns:
        The conditions of the sides that parsed.
    """
    children: list[Condition] = []
    for piece in pieces:
        child = _parse_clause_run(_strip_leading_conjunction(piece), masked, depth)
        if child is not None:
            children.append(child)
    return children


def _parse_leaf(text: str) -> Condition | None:
    """Parse a single clause into a leaf.

    The clause is "<name phrase> <operator phrase> <value phrase>". The name
    is found by matching the longest alias that the clause starts with, and
    the rest of the clause is the operator and the value.

    Args:
        text: The clause.

    Returns:
        The leaf, or None if the clause does not parse.

    Raises:
        CompilationError: If the clause names no keyword, or names more than
            one.
    """
    from nightwatch.compile.leaf import parse_leaf as _parse_leaf_text

    return _parse_leaf_text(text)


__all__ = [
    "MAX_CONDITION_DEPTH",
    "parse_condition",
]
