"""Resolving one clause of English into one leaf: a fact, an operator and a value.

Why this exists: a leaf is ``{"fact": f, "op": o, "value": v}`` (Rule Language
section 1.3), and the three parts come from three different kinds of English.
The NAME is a phrase naming a keyword of the closed table, the OPERATOR is a
comparison word, and the VALUE is a typed literal. Each has its own rules, so
each has its own function here.

The rules that matter, all from the pack:

* section 1.7, Names: "Everything is named by its meaning, with enough detail
  that exactly one keyword of the table fits." So a name phrase that fits zero
  keywords or more than one is a COMPILE FAILURE, never a guess.
* section 1.7, Numbers: "In digits, exactly as in the rule: 50000, 60, -5.
  Never spelled out, rounded, abbreviated (50k, 'an hour') or separated ('Taka',
  'minutes' may follow)."
* section 1.7, Types: "Booleans are true / false; null is null. When a value's
  type differs from what the fact holds, the type is named: 'the number 1',
  'the string \"7000\"'."
* section 1.7, Published enum values: rails, segments, age bands, entry modes
  and verdicts "may be said in plain words that fit exactly one value".
* section 1.4: "Types are strict. JSON has strings, numbers and booleans, and
  booleans are not numbers."

The type-strictness point is why the value parser is separate from the
operator: ``"the number 1"`` and ``true`` are different VALUES, and the
operator decides which one it accepts.
"""

from __future__ import annotations

import re
from typing import Any

from nightwatch.compile.keywords import (
    AGE_BAND_PHRASES,
    BOUNDARY_OPERATORS,
    ENUM_VALUES,
    KEYWORD_ALIASES,
    OPERATOR_PHRASES,
    UNIT_WORDS,
)
from nightwatch.core.errors import CompilationError
from nightwatch.core.text import parse_number
from nightwatch.core.types import Leaf
from nightwatch.features.registry import ALL_KEYWORDS

#: A number as the desk writes it, possibly negative.
_NUMBER_TOKEN = re.compile(r"[+-]?\d+")

#: A double-quoted string, with the quotes kept so the match is unambiguous.
_QUOTED = re.compile(r'"([^"]*)"')

#: The phrases that name a TYPE, from section 1.7, Types. The type is said
#: before the value it types: "the number 1", "the string \"7000\"".
_TYPE_PREFIXES: dict[str, str] = {
    "the number": "int",
    "the string": "str",
    "the boolean": "bool",
    "the true value": "bool",
    "the false value": "bool",
}

#: The words that carry the value "true" and "false".
_BOOLEAN_WORDS: dict[str, bool] = {
    "true": True,
    "yes": True,
    "false": False,
    "no": False,
}

#: The word for the value "null".
_NULL_WORD = "null"


def _normalise(phrase: str) -> str:
    """Case-fold and collapse whitespace, for phrase matching.

    Args:
        phrase: The phrase.

    Returns:
        The normalised phrase.
    """
    return " ".join(phrase.strip().casefold().split())


def _alias_index() -> dict[str, list[str]]:
    """The alias table, indexed by normalised phrase.

    A phrase may appear under more than one keyword - that is precisely the
    ambiguity the compiler must detect rather than resolve.

    Returns:
        A mapping from normalised phrase to the keywords that claim it.
    """
    index: dict[str, list[str]] = {}
    for keyword, aliases in KEYWORD_ALIASES.items():
        for alias in aliases:
            index.setdefault(_normalise(alias), []).append(keyword)
    return index


#: The alias index, built once at import time. The vocabulary is frozen, so
#: there is nothing to invalidate.
ALIAS_INDEX: dict[str, list[str]] = _alias_index()


def resolve_name(phrase: str) -> str | None:
    """Resolve a name phrase to the one keyword it names.

    Implements section 1.7, Names: "Everything is named by its meaning, with
    enough detail that exactly one keyword of the table fits."

    The phrase is matched against the alias table of
    :mod:`nightwatch.compile.keywords`. The match is EXACT on the whole
    normalised phrase - a prefix match would let "the amount" resolve to
    "the amount of the event" as well, and the ambiguity would be invisible.

    Args:
        phrase: The name phrase.

    Returns:
        The keyword, or None if the phrase names no keyword of the table.

    Raises:
        CompilationError: If the phrase names more than one keyword. That is
            not a judgement call the compiler may make: DESIGN.md section 7
            says "If a phrase maps to zero or to more than one keyword ->
            compile failure."
    """
    key = _normalise(phrase)
    matches = ALIAS_INDEX.get(key, [])
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise CompilationError(
            f"the phrase {phrase!r} names more than one keyword: {', '.join(sorted(matches))}"
        )
    return None


def resolve_operator(phrase: str) -> str | None:
    """Resolve an operator phrase to the operator it means.

    Implements section 1.7's operator phrasings: "is", "is not equal to", "is
    something other than", "is one of", "is none of", "contains any of", "is
    missing or null".

    Args:
        phrase: The operator phrase.

    Returns:
        The operator name, or None if the phrase is not an operator.
    """
    return OPERATOR_PHRASES.get(_normalise(phrase))


def resolve_value(op: str, phrase: str) -> Any:
    """Resolve a value phrase to the typed value it names.

    The type comes from the phrase itself, per section 1.7, Types: "Booleans
    are true / false; null is null. When a value's type differs from what the
    fact holds, the type is named: 'the number 1', 'the string \"7000\"'."

    The operator decides the shape:

    * ``in`` and ``not_in`` take a list, and the phrase holds the elements;
    * ``contains_any`` takes a list of strings;
    * ``is_missing`` takes no value at all;
    * everything else takes one scalar.

    Args:
        op: The operator the value belongs to.
        phrase: The value phrase.

    Returns:
        The typed value.

    Raises:
        CompilationError: If the phrase does not name a value of the kind the
            operator accepts.
    """
    key = _normalise(phrase)

    if op == "is_missing":
        raise CompilationError("is_missing takes no value")

    if op in ("in", "not_in", "contains_any"):
        return _resolve_list(op, phrase, key)

    # A named type: "the number 1", "the string \"7000\"".
    for prefix, type_name in _TYPE_PREFIXES.items():
        if key.startswith(prefix + " "):
            return _resolve_typed_scalar(type_name, phrase[len(prefix) :].strip())

    if key in _BOOLEAN_WORDS:
        return _BOOLEAN_WORDS[key]
    if key == _NULL_WORD:
        return None

    # A quoted string. The quotes are part of the value's spelling: section
    # 1.7 says open text values are "in double quotes, exactly, with case,
    # spacing and Bangla kept".
    quoted = _QUOTED.fullmatch(phrase.strip())
    if quoted is not None:
        return quoted.group(1)

    # A plain word: an enum value, or an open-text value said without quotes.
    enum_value = ENUM_VALUES.get(key)
    if enum_value is not None:
        return enum_value
    age_band = AGE_BAND_PHRASES.get(key)
    if age_band is not None:
        return age_band

    number = parse_number(key)
    if number is not None:
        return number

    # A number with its unit: "50000 Taka", "60 minutes". Section 1.7,
    # Numbers: "'Taka' or 'minutes' may follow."
    number = _number_with_unit(key)
    if number is not None:
        return number

    raise CompilationError(f"cannot resolve {phrase!r} to a value for operator {op!r}")


def _number_with_unit(key: str) -> int | None:
    """Parse a number that carries a trailing unit word.

    Section 1.7, Numbers: "In digits, exactly as in the rule: 50000, 60, -5.
    Never spelled out, rounded, abbreviated (50k, 'an hour') or separated.
    'Taka' or 'minutes' may follow."

    Only the unit words the desk uses are accepted, and only after the number.
    Anything else is not a number, and stays unresolvable on purpose.

    Args:
        key: The normalised value phrase.

    Returns:
        The integer value, or None if the phrase is not a number with a unit.
    """
    words = key.split()
    if len(words) < 2:
        return None
    number = parse_number(words[0])
    if number is None:
        return None
    if not set(words[1:]) <= UNIT_WORDS:
        return None
    return number


def _resolve_typed_scalar(type_name: str, rest: str) -> Any:
    """Resolve a value whose type the desk named explicitly.

    Args:
        type_name: The named type: "int", "str" or "bool".
        rest: The value after the type name.

    Returns:
        The typed value.

    Raises:
        CompilationError: If the rest does not fit the named type.
    """
    key = _normalise(rest)
    if type_name == "int":
        number = parse_number(key)
        if number is None:
            raise CompilationError(f"the number {rest!r} is not a number")
        return number
    if type_name == "bool":
        if key in _BOOLEAN_WORDS:
            return _BOOLEAN_WORDS[key]
        raise CompilationError(f"{rest!r} is not a boolean")
    # A string: either quoted, or a bare word said to be a string.
    quoted = _QUOTED.fullmatch(rest.strip())
    if quoted is not None:
        return quoted.group(1)
    if key:
        return rest.strip()
    raise CompilationError(f"{rest!r} is not a string")


def _resolve_list(op: str, phrase: str, key: str) -> list[Any]:
    """Resolve a list value.

    Section 1.7, Lists: "Every element, in order: 'is one of', 'is none of',
    also for a list of one element ('is none of these: \"BD\"')."

    The elements are separated by commas, and each is a quoted string, a
    number, a boolean, an enum value or a named-type value.

    Args:
        op: The list operator.
        phrase: The value phrase, without the "is one of" part.
        key: The normalised value phrase.

    Returns:
        The list of typed elements.

    Raises:
        CompilationError: If an element does not resolve.
    """
    # The list body is split on the ORIGINAL phrase, not on the normalised
    # one: a quoted string keeps its case, and section 1.7 says open text
    # values are kept "exactly, with case, spacing and Bangla kept".
    body = phrase.strip()
    if _normalise(body).startswith("these"):
        body = body[len("these") :].strip()
    body = body.lstrip(",").strip()
    # Section 1.7, Lists: 'contains_any: "contains any of these, ignoring
    # case: ..."'. The "ignoring case" is said once, over the whole list, and
    # it sits after the "these," - so it is stripped after that.
    body = re.sub(r"^ignoring\s+case\s*:?\s*", "", body, flags=re.IGNORECASE)
    if body.startswith(":"):
        body = body[1:].strip()
    body = re.sub(r"^ignoring\s+case\s*:?\s*", "", body, flags=re.IGNORECASE)
    if _normalise(body).startswith("an empty list of values"):
        return []
    if _normalise(body).startswith("an empty list"):
        return []

    elements = _split_list_elements(body)
    resolved: list[Any] = []
    for element in elements:
        resolved.append(_resolve_list_element(op, element))
    return resolved


def _split_list_elements(body: str) -> list[str]:
    """Split a list body into its elements, keeping quoted strings whole.

    A quoted string may contain a comma - "Cash, groceries" is one element -
    so the split has to respect the quotes.

    Args:
        body: The list body.

    Returns:
        The element phrases.
    """
    elements: list[str] = []
    current: list[str] = []
    in_quotes = False
    for char in body:
        if char == '"':
            in_quotes = not in_quotes
            current.append(char)
            continue
        if char == "," and not in_quotes:
            elements.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    tail = "".join(current).strip()
    if tail:
        elements.append(tail)
    return [element for element in elements if element]


def _resolve_list_element(op: str, element: str) -> Any:
    """Resolve one element of a list.

    Args:
        op: The list operator.
        element: The element phrase.

    Returns:
        The typed element.

    Raises:
        CompilationError: If the element does not resolve.
    """
    key = _normalise(element)
    if key in _BOOLEAN_WORDS:
        return _BOOLEAN_WORDS[key]
    if key == _NULL_WORD:
        return None
    quoted = _QUOTED.fullmatch(element.strip())
    if quoted is not None:
        return quoted.group(1)
    enum_value = ENUM_VALUES.get(key)
    if enum_value is not None:
        return enum_value
    age_band = AGE_BAND_PHRASES.get(key)
    if age_band is not None:
        return age_band
    number = parse_number(key)
    if number is not None:
        return number
    for prefix, type_name in _TYPE_PREFIXES.items():
        if key.startswith(prefix + " "):
            return _resolve_typed_scalar(type_name, element[len(prefix) :].strip())
    if op == "contains_any":
        # A contains_any element is a substring, and the desk says it in
        # quotes. An unquoted word is still a substring, but the pack says
        # the values are strings, so a bare word is accepted as one.
        return element.strip()
    raise CompilationError(f"cannot resolve the list element {element!r}")


#: The longest alias in the table, in characters. It bounds how far the name
#: phrase may reach when the clause is split.
_MAX_ALIAS_LENGTH: int = max(
    len(alias) for aliases in KEYWORD_ALIASES.values() for alias in aliases
)

#: The operator phrases, longest first, so that "is not equal to" is tried
#: before "is" and "is missing or null" before "is missing".
_OPERATOR_PHRASES_BY_LENGTH: tuple[str, ...] = tuple(
    sorted(OPERATOR_PHRASES, key=len, reverse=True)
)

#: The words that connect a name phrase to its value when the comparison is
#: carried by the VALUE rather than by an operator word.
#:
#: The desk says a boundary in a full sentence: "the customer's latest SIM
#: swap WAS 60 minutes ago or less". There is no operator word here at all -
#: the comparison is "60 minutes ago or less", a boundary, and the word "was"
#: only links the name to it.
_LINK_WORDS: tuple[str, ...] = (
    "was",
    "is",
    "were",
    "are",
    "has been",
    "have been",
    "has",
    "have",
    "had",
)

#: The words that introduce a value that the comparison applies to, for the
#: clauses that carry no comparison word at all - "it's a transfer to a payee
#: this customer has never paid before" is an equality with true.
#:
#: The key is the phrase, the value the keyword it names.
_TRUE_PHRASES: dict[str, str] = {
    "is a transfer to a payee this customer has never paid before": "counterparty.is_new",
    "is a transfer to a payee they have never paid before": "counterparty.is_new",
    "is a transfer to a payee the customer has never paid before": "counterparty.is_new",
    "is a transfer to a payee the customer never paid before": "counterparty.is_new",
    "'s a transfer to a payee this customer has never paid before": "counterparty.is_new",
    "'s a transfer to a payee they have never paid before": "counterparty.is_new",
    "'s a transfer to a payee the customer has never paid before": "counterparty.is_new",
    "a transfer to a payee this customer has never paid before": "counterparty.is_new",
    "a transfer to a payee they have never paid before": "counterparty.is_new",
    "a transfer to a payee the customer has never paid before": "counterparty.is_new",
}


def _split_name(text: str) -> tuple[str, str] | None:
    """Find the name phrase at the start of a clause.

    The name phrase is the LONGEST alias the clause starts with. Longest
    wins because the desk's phrases overlap: "the amount" is a prefix of
    "the amount of the event", and both name ``event.amount``, but a longer
    alias that names a DIFFERENT keyword must win over a shorter one that
    names another. Example: "the device" (event.device_id) versus "the
    device after the change" (event.new_device_id) - the clause "the device
    after the change is missing" must resolve to the latter.

    Args:
        text: The clause.

    Returns:
        The name phrase and the rest of the clause, or None if the clause
        starts with no alias.
    """
    lowered = text.strip().casefold()
    best: str | None = None
    for alias in ALIAS_INDEX:
        if not lowered.startswith(alias):
            continue
        # The alias must end at a word boundary, so "the device" does not
        # match the start of "the devices".
        end = len(alias)
        if end < len(lowered) and not lowered[end].isspace():
            continue
        if best is None or len(alias) > len(best):
            best = alias
    if best is None:
        return None
    stripped = text.strip()
    return stripped[: len(best)], stripped[len(best) :].strip()


def _strip_link_word(text: str) -> str:
    """Remove the word that links a name phrase to a boundary value.

    "the customer's latest SIM swap was 60 minutes ago or less" - the "was"
    carries no meaning; the boundary "60 minutes ago or less" does.

    Args:
        text: The text after the name phrase.

    Returns:
        The text without its leading link word.
    """
    key = text.strip()
    lowered = key.casefold()
    for link in _LINK_WORDS:
        if lowered == link:
            return ""
        if lowered.startswith(link + " "):
            return key[len(link) :].strip()
    return key


def _split_operator(text: str) -> tuple[str, str] | None:
    """Find the operator phrase in a clause and return it with the rest.

    The operator is the first operator phrase that appears in the clause,
    longest first so that "is not equal to" wins over "is".

    Args:
        text: The clause, after its name phrase.

    Returns:
        The operator phrase and the rest of the clause, or None if there is
        no operator phrase.
    """
    lowered = text.casefold()
    best_start: int | None = None
    best_phrase: str | None = None
    for phrase in _OPERATOR_PHRASES_BY_LENGTH:
        index = lowered.find(phrase)
        if index < 0:
            continue
        # The phrase must start at a word boundary.
        if index > 0 and not lowered[index - 1].isspace():
            continue
        end = index + len(phrase)
        if end < len(lowered) and not lowered[end].isspace():
            continue
        if best_start is None or index < best_start:
            best_start = index
            best_phrase = phrase
            break
    if best_start is None or best_phrase is None:
        return None
    return text[best_start : best_start + len(best_phrase)], text[
        best_start + len(best_phrase) :
    ].strip()


def parse_leaf(text: str) -> Leaf:
    """Parse one clause into a leaf: a fact, an operator and a value.

    The clause is "<name phrase> <operator phrase> <value phrase>". The desk
    says that in several shapes, and all of them are handled here:

    * a plain comparison - "the memo is not equal to \\"Cash\\"" - where the
      operator names the comparison and the value follows it;
    * a boundary - "the amount is 50000 Taka or more" - where the value
      carries its own comparison word, and the operator word before it is
      only a link;
    * a boundary in a sentence - "the customer's latest SIM swap was 60
      minutes ago or less" - where the link word is "was" and the whole
      remainder is the boundary;
    * a list - "the rail is one of these: NPSB, BEFTN" - where the value is
      the list;
    * an implicit truth - "it's a transfer to a payee this customer has never
      paid before" - where the whole clause says that the fact is true.

    Args:
        text: The clause.

    Returns:
        The leaf.

    Raises:
        CompilationError: If the clause names no keyword, names more than
            one, has no operator, or has a value that does not resolve.
    """
    clause = " ".join(text.strip().split())
    if not clause:
        raise CompilationError("an empty clause is not a condition")

    # An implicit truth: the whole clause says the fact holds. This is checked
    # FIRST, because such a clause has no operator word and no value - it is
    # a state, not a comparison.
    true_keyword = _true_clause_keyword(clause)
    if true_keyword is not None:
        return Leaf(fact=true_keyword, op="eq", value=True)

    split = _split_name(clause)
    if split is None:
        raise CompilationError(f"the clause {text!r} does not name a keyword")
    name_phrase, rest = split

    keyword = resolve_name(name_phrase)
    if keyword is None:
        raise CompilationError(f"the phrase {name_phrase!r} names no keyword of the table")

    operator_split = _split_operator(rest)
    if operator_split is None:
        # No operator word: the clause may still be a boundary, said in a
        # sentence - "the customer's latest SIM swap was 60 minutes ago or
        # less".
        boundary = _strip_link_word(rest)
        if boundary and _looks_like_boundary(boundary):
            boundary_operator, number = parse_boundary_value(boundary)
            return Leaf(fact=keyword, op=boundary_operator, value=number)
        raise CompilationError(f"the clause {text!r} has no operator")
    operator_phrase, value_phrase = operator_split

    operator = resolve_operator(operator_phrase)
    if operator is None:
        raise CompilationError(f"the phrase {operator_phrase!r} is not an operator")

    # ``is_missing`` takes no value at all - section 1.4 says its value is
    # "ignored", and the desk says it as "is missing or null".
    if operator == "is_missing":
        return Leaf(fact=keyword, op="is_missing", value=None)

    # A boundary: the value phrase carries its own comparison word.
    if operator == "eq" and _looks_like_boundary(value_phrase):
        boundary_operator, number = parse_boundary_value(value_phrase)
        return Leaf(fact=keyword, op=boundary_operator, value=number)

    value = resolve_value(operator, value_phrase)
    return Leaf(fact=keyword, op=operator, value=value)


def _true_clause_keyword(clause: str) -> str | None:
    """The keyword a clause asserts to be true, if it is such a clause.

    The desk says some facts as a state rather than a comparison: "it's a
    transfer to a payee this customer has never paid before" is
    ``counterparty.is_new equals true``.

    Args:
        clause: The clause.

    Returns:
        The keyword, or None if the clause is not a state.
    """
    lowered = clause.casefold().rstrip(".,;: ")
    for phrase, keyword in _TRUE_PHRASES.items():
        if lowered.endswith(phrase):
            return keyword
    return None


def _looks_like_boundary(value_phrase: str) -> bool:
    """Whether a value phrase is a number with a comparison word.

    "50000 Taka or more" is a boundary; "the string \"7000\"" is not. The
    test is that the phrase holds a number AND a comparison word.

    Args:
        value_phrase: The value phrase.

    Returns:
        True if the phrase is a boundary.
    """
    key = _normalise(value_phrase)
    if _NUMBER_TOKEN.fullmatch(key) is not None:
        return False
    if _NUMBER_TOKEN.search(key) is None:
        return False
    return any(word in key for word in BOUNDARY_OPERATORS)


def parse_boundary_value(phrase: str) -> tuple[str, int]:
    """Resolve a boundary phrase - a number with a comparison word.

    Implements section 1.7, Boundaries:

    * ``gte``: "X or more", "at least X"
    * ``lte``: "X or less", "no more than X"
    * ``gt``: "more than X", "above X"
    * ``lt``: "less than X", "under X", "below X"

    and section 1.7, Numbers, for "exactly X".

    The comparison word is found NEXT TO the number, not at the end of the
    phrase, because the desk says a boundary inside a sentence: "60 minutes
    ago or less", "2 or more times in the 45 minutes before this event". The
    words around the number - "ago", "times", "in the 45 minutes before this
    event" - carry no comparison and are ignored.

    Args:
        phrase: The phrase, e.g. "60 minutes ago or less".

    Returns:
        The operator and the number.

    Raises:
        CompilationError: If the phrase is not a boundary.
    """
    key = _normalise(phrase).strip(",;:. ")
    number_match = _NUMBER_TOKEN.search(key)
    if number_match is None:
        raise CompilationError(f"the phrase {phrase!r} contains no number")

    number = int(number_match.group())
    before = key[: number_match.start()].strip()
    after = key[number_match.end() :].strip()

    # "more than 50000" - the comparison word is BEFORE the number.
    if before in BOUNDARY_OPERATORS:
        return BOUNDARY_OPERATORS[before], number

    # "50000 or more" - the comparison word is AFTER the number. It may be
    # separated from the number by a unit ("50000 Taka or more") or by other
    # words ("2 or more times in the 45 minutes before this event"), so the
    # comparison word is searched for in the words that follow.
    words = after.split()
    for index in range(len(words)):
        candidate = " ".join(words[index:])
        if candidate in BOUNDARY_OPERATORS:
            return BOUNDARY_OPERATORS[candidate], number
        # A phrase may be followed by more words: "or more times".
        for length in range(len(words) - index, 0, -1):
            candidate = " ".join(words[index : index + length])
            if candidate in BOUNDARY_OPERATORS:
                return BOUNDARY_OPERATORS[candidate], number

    raise CompilationError(f"the phrase {phrase!r} is not a boundary")


def is_boundary_phrase(phrase: str) -> bool:
    """Whether a phrase is a boundary - a number with a comparison word.

    This is what lets the grammar tell "the amount is 50000 Taka or more" (a
    boundary) from "the amount is 50000 Taka or the account has sent..." (a
    disjunction). Section 1.7 is explicit that "X or more" is a boundary and
    not a disjunction, and DESIGN.md section 7 repeats it: "Only a
    disjunction between two complete clauses is an `any`."

    Args:
        phrase: The phrase.

    Returns:
        True if the phrase is a boundary.
    """
    try:
        parse_boundary_value(phrase)
    except CompilationError:
        return False
    return True


def keyword_is_known(keyword: str) -> bool:
    """Whether a keyword is in the registry table.

    Args:
        keyword: The keyword.

    Returns:
        True if the table defines it.
    """
    return keyword in ALL_KEYWORDS


__all__ = [
    "ALIAS_INDEX",
    "is_boundary_phrase",
    "keyword_is_known",
    "parse_boundary_value",
    "parse_leaf",
    "resolve_name",
    "resolve_operator",
    "resolve_value",
]
