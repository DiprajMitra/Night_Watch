"""Text normalisation and the desk's numeric phrasing.

Why this exists: the compiler has to read natural English and turn it into an exact
condition tree, and Rule Language section 1.7 says the wording is free while "only
the meaning is fixed". These helpers are the primitives that make the meaning
extractable: how a number is recognised, how a boundary phrase becomes an operator,
and how a substring test is normalised.

Two rules from the pack drive the implementation:

* Rule Language section 1.7, Numbers: "In digits, exactly as in the rule: 50000, 60,
  -5. Never spelled out, rounded, abbreviated (50k, 'an hour') or separated ('Taka',
  'minutes' may follow)."
* Rule Language section 1.4, ``contains_any``: "After Unicode NFC normalization and
  lower-casing **both sides**, the fact contains at least one element as a substring.
  An empty array is false."

Standard library only. No NLP, no third-party text handling.
"""

from __future__ import annotations

import re
import unicodedata

#: A number as the desk writes it: digits with an optional sign, nothing else.
_NUMBER_RE = re.compile(r"^[+-]?\d+$")

# The desk's boundary phrasings, from Rule Language section 1.7:
#
#   gte: "X or more", "at least X"
#   lte: "X or less", "no more than X"
#   gt:  "more than X", "above X", "less than X" is lt; "under X", "below X" are lt
#   lt:  "less than X", "under X", "below X"
#   eq:  "exactly X"
#
# The key is the phrase AFTER the number ("or more", "at least", ...), because that
# is the part that carries the comparison direction. "more than X" reads as
# "more than", which would otherwise collide with "X or more" - the two phrases
# differ only in word order, so the table below keys on the whole phrase and the
# caller passes the trailing fragment.
BOUNDARY_PHRASES: dict[str, str] = {
    "or more": "gte",
    "at least": "gte",
    "no less than": "gte",
    "or less": "lte",
    "at most": "lte",
    "no more than": "lte",
    "more than": "gt",
    "greater than": "gt",
    "above": "gt",
    "over": "gt",
    "less than": "lt",
    "under": "lt",
    "below": "lt",
    "fewer than": "lt",
    "exactly": "eq",
    "equal to": "eq",
}


def normalise(value: str) -> str:
    """Normalise a string for comparison: Unicode NFC, then case-folding.

    Implements Rule Language section 1.4 for ``contains_any``: "After Unicode NFC
    normalization and lower-casing **both sides**, the fact contains at least one
    element as a substring."

    ``str.casefold`` is used rather than ``str.lower`` because case-folding is the
    Unicode-correct operation for case-insensitive matching - it maps "ß" to "ss",
    where ``lower`` leaves it alone. It also leaves Bengali text untouched, so the
    Bangla memos the pack uses still match each other exactly.

    Args:
        value: The string to normalise.

    Returns:
        The NFC-normalised, case-folded string.
    """
    return unicodedata.normalize("NFC", value).casefold()


def parse_number(text: str) -> int | None:
    """Parse a number the way the desk writes it.

    Implements Rule Language section 1.7, Numbers: "In digits, exactly as in the
    rule: 50000, 60, -5. Never spelled out, rounded, abbreviated (50k, 'an hour') or
    separated ('Taka', 'minutes' may follow)."

    Only a bare run of digits with an optional sign is accepted. "50000 Taka" and
    "50k" are rejected here rather than being silently cleaned up: the compiler
    strips trailing units before calling this, and anything left over is a phrase we
    could not resolve, which must become a compile failure rather than a guess.

    Args:
        text: The candidate number.

    Returns:
        The integer value, or None if the text is not a plain number.
    """
    stripped = text.strip()
    if _NUMBER_RE.match(stripped) is None:
        return None
    return int(stripped)


def parse_boundary(phrase: str, number: int) -> tuple[str, int]:
    """Map a boundary phrase to an operator and its value.

    Implements Rule Language section 1.7, Boundaries:

    * ``gte``: "X or more", "at least X"
    * ``lte``: "X or less", "no more than X"
    * ``gt``: "more than X", "above X"
    * ``lt``: "less than X", "under X", "below X"

    and section 1.7, Numbers, for the equality case "exactly X".

    The phrase is matched case-insensitively and with surrounding whitespace removed.
    Matching is on the WHOLE phrase, never on a prefix: "or more" must not match
    "or more or less", and "more" alone is not a boundary phrase at all.

    Args:
        phrase: The wording that carries the comparison direction, e.g. "or more".
        number: The number the comparison is against.

    Returns:
        The operator and the value, e.g. ``("gte", 60)``.

    Raises:
        ValueError: If the phrase is not one of the desk's boundary phrasings.
    """
    key = " ".join(phrase.strip().casefold().split())
    try:
        operator = BOUNDARY_PHRASES[key]
    except KeyError as exc:
        raise ValueError(f"not a boundary phrase: {phrase!r}") from exc
    return operator, number


def contains_any(substrings: list[str], haystack: str) -> bool:
    """Whether the haystack contains at least one of the substrings.

    Implements Rule Language section 1.4 for ``contains_any``: "After Unicode NFC
    normalization and lower-casing **both sides**, the fact contains at least one
    element as a substring. An empty array is false."

    Both sides are normalised with :func:`normalise`, so a memo written with a
    decomposed accent still matches the precomposed form, and case does not matter.

    An empty list is False, and an empty-string element matches any present string -
    both are stated in the pack (section 1.7, Lists: "An empty list or group is said
    as one, which is never true", and section 1.4: "An empty-string element matches
    any present string").

    Args:
        substrings: The needles.
        haystack: The text to search.

    Returns:
        True if any needle occurs in the haystack.
    """
    if not substrings:
        return False
    normalised_haystack = normalise(haystack)
    return any(normalise(needle) in normalised_haystack for needle in substrings)


__all__ = [
    "BOUNDARY_PHRASES",
    "contains_any",
    "normalise",
    "parse_boundary",
    "parse_number",
]
