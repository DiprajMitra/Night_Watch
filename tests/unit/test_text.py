"""Tests for text normalisation and the desk's numeric phrasing.

Rule Language section 1.7 is the source of truth for the phrasings, and section 1.4
for the normalisation rules.
"""

from __future__ import annotations

import pytest

from nightwatch.core.text import (
    BOUNDARY_PHRASES,
    contains_any,
    normalise,
    parse_boundary,
    parse_number,
)


class TestNormalise:
    """Rule Language section 1.4 for ``contains_any``: "After Unicode NFC
    normalization and lower-casing **both sides**." """

    # "e" + COMBINING ACUTE ACCENT (U+0301) is the decomposed form of "e-acute"
    # (U+00E9). The decomposed spelling is written as an escape so that no editor
    # or tooling can silently recompose it before the test runs.
    DECOMPOSED_E_ACUTE = "e\u0301"
    COMPOSED_E_ACUTE = "\u00e9"

    def test_nfc_composes_a_decomposed_accent(self) -> None:
        """A decomposed "e" + combining acute must equal the precomposed form."""
        decomposed = self.DECOMPOSED_E_ACUTE
        assert decomposed != self.COMPOSED_E_ACUTE
        assert normalise(decomposed) == normalise(self.COMPOSED_E_ACUTE)

    def test_nfc_leaves_an_already_composed_string_alone(self) -> None:
        assert normalise(self.COMPOSED_E_ACUTE) == self.COMPOSED_E_ACUTE

    def test_nfc_is_idempotent(self) -> None:
        once = normalise(self.DECOMPOSED_E_ACUTE)
        assert normalise(once) == once

    def test_case_folds_to_lower_case(self) -> None:
        assert normalise("INVEST Bonus") == "invest bonus"

    def test_case_fold_is_stronger_than_lower(self) -> None:
        """Case-folding maps the German sharp s to "ss"; lower() does not."""
        # U+00DF is the sharp s; casefold expands it to "ss", lower() does not.
        sharp_s = "\u00df"
        assert normalise(f"STRA{sharp_s}E") == "strasse"
        assert f"STRA{sharp_s}E".lower() != "strasse"

    def test_bengali_is_preserved(self) -> None:
        """Bangla memos must survive normalisation unchanged."""
        bangla = "রূপা"
        assert normalise(bangla) == bangla

    def test_decomposed_bengali_is_composed(self) -> None:
        """A nukta sequence normalises to its precomposed letter."""
        # BENGALI LETTER YA WITH NUKTA is U+09AF U+09BC in its decomposed form.
        decomposed = "\u09af\u09bc"
        composed = "\u09df"
        assert decomposed != composed
        assert normalise(decomposed) == normalise(composed)


class TestParseNumber:
    """Rule Language section 1.7, Numbers: "In digits, exactly as in the rule:
    50000, 60, -5. Never spelled out, rounded, abbreviated (50k, 'an hour') or
    separated ('Taka', 'minutes' may follow)." """

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("50000", 50000),
            ("60", 60),
            ("-5", -5),
            ("0", 0),
            ("+7", 7),
            (" 42 ", 42),
        ],
    )
    def test_parses_plain_numbers(self, text: str, expected: int) -> None:
        assert parse_number(text) == expected

    @pytest.mark.parametrize(
        "text",
        [
            "50k",
            "50000 Taka",
            "an hour",
            "60 minutes",
            "1,000",
            "1_000",
            "sixty",
            "1.5",
            "",
            " ",
            "1e3",
            "0x10",
            "--5",
        ],
    )
    def test_rejects_everything_else(self, text: str) -> None:
        """Abbreviated, separated and spelled-out numbers must not be guessed at."""
        assert parse_number(text) is None

    def test_a_number_may_exceed_32_bits(self) -> None:
        """Rule Language section 1.4: "every numeric fact is a whole number and may
        exceed 32 bits." """
        big = 9_007_199_254_740_993
        assert parse_number(str(big)) == big


class TestParseBoundary:
    """Rule Language section 1.7, Boundaries."""

    @pytest.mark.parametrize(
        ("phrase", "expected"),
        [
            ("or more", "gte"),
            ("at least", "gte"),
            ("or less", "lte"),
            ("at most", "lte"),
            ("no more than", "lte"),
            ("more than", "gt"),
            ("above", "gt"),
            ("less than", "lt"),
            ("under", "lt"),
            ("below", "lt"),
            ("exactly", "eq"),
        ],
    )
    def test_maps_the_desks_phrases(self, phrase: str, expected: str) -> None:
        assert parse_boundary(phrase, 60) == (expected, 60)

    def test_ignores_case_and_surrounding_space(self) -> None:
        assert parse_boundary("  Or More ", 60) == ("gte", 60)

    def test_rejects_an_unknown_phrase(self) -> None:
        with pytest.raises(ValueError):
            parse_boundary("roughly", 60)

    def test_matches_the_whole_phrase_only(self) -> None:
        """A longer phrase must not match a prefix of a boundary phrase."""
        with pytest.raises(ValueError):
            parse_boundary("or more or less", 60)
        with pytest.raises(ValueError):
            parse_boundary("more", 60)

    def test_the_table_covers_every_phrase_the_pack_names(self) -> None:
        """Section 1.7 names exactly these boundary phrasings."""
        named = {
            "gte": {"or more", "at least"},
            "lte": {"or less", "no more than"},
            "gt": {"more than", "above"},
            "lt": {"less than", "under", "below"},
            "eq": {"exactly"},
        }
        for operator, phrases in named.items():
            for phrase in phrases:
                assert BOUNDARY_PHRASES[phrase] == operator


class TestContainsAny:
    """Rule Language section 1.4 for ``contains_any``: "After Unicode NFC
    normalization and lower-casing **both sides**, the fact contains at least one
    element as a substring. An empty array is false." """

    def test_finds_a_substring(self) -> None:
        assert contains_any(["invest"], "INVEST bonus") is True

    def test_is_case_insensitive_on_both_sides(self) -> None:
        assert contains_any(["INVEST"], "invest bonus") is True
        assert contains_any(["invest"], "INVEST bonus") is True

    def test_returns_false_when_nothing_matches(self) -> None:
        assert contains_any(["salary"], "invest bonus") is False

    def test_an_empty_list_is_false(self) -> None:
        """Section 1.4: "An empty array is false." """
        assert contains_any([], "invest bonus") is False
        assert contains_any([], "") is False

    def test_an_empty_string_element_matches_any_present_string(self) -> None:
        """Section 1.4: "An empty-string element matches any present string." """
        assert contains_any([""], "invest bonus") is True

    def test_matches_across_normalisation(self) -> None:
        """A decomposed needle still matches a composed haystack."""
        decomposed = "e\u0301"
        composed = "\u00e9"
        assert contains_any([decomposed], f"the caf{composed} receipt") is True
        assert contains_any([composed], f"the caf{composed} receipt") is True

    def test_matches_bangla_memos(self) -> None:
        memo = "বিকাশ দিয়ে পেমেন্ট"
        assert contains_any(["বিকাশ"], memo) is True

    def test_substring_not_just_prefix(self) -> None:
        assert contains_any(["vest"], "the invest bonus") is True

    def test_does_not_match_across_a_non_substring(self) -> None:
        assert contains_any(["vest bonus x"], "the invest bonus") is False
