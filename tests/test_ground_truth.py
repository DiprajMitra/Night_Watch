"""Ground-truth tests: the fixtures must match the official pack, exactly.

Three things are asserted here, and each one is a place where a silent mismatch
would corrupt the whole project:

1. The compiled rule JSON in ``compile_targets()`` equals the JSON printed in
   Rule Language PDF section 1.7 (page 8). This is the canonical expected output
   of the compiler, and the compiler is checked against it directly.
2. The facts map for Night 0 seq 6 has exactly four keys with exactly these values.
3. The delivery order derived from the night's wave spec is ``[1, 2, 5, 6, 7, 4, 3]``.
"""

from __future__ import annotations

import json
from typing import Any

from nightwatch.compile.compiler import compile_ruleset
from nightwatch.core.engine import evaluate
from nightwatch.core.types import Decision
from tests.fixtures import night0
from tests.fixtures.expected_facts_seq6 import EXPECTED_FACTS_SEQ6

# The compiled forms exactly as printed in Rule Language PDF section 1.7 (page 8).
# Transcribed here as literal JSON text so the test compares against the document,
# not against another Python dict that might drift in the same way.
PDF_SECTION_1_7_COMPILED_RULES: str = """
[
  {
    "id": "R-ATO-02",
    "when": {
      "all": [
        { "fact": "f.mins_since_sim_swap", "op": "lte", "value": 60 },
        { "fact": "counterparty.is_new", "op": "eq", "value": true },
        {
          "any": [
            { "fact": "event.amount", "op": "gte", "value": 50000 },
            { "fact": "f.out_count_10m", "op": "gte", "value": 1 }
          ]
        }
      ]
    },
    "then": {
      "decision": "DECLINE",
      "reason": "ACCOUNT_TAKEOVER",
      "freeze": true
    },
    "stop": true
  },
  {
    "id": "R-ATO-03",
    "when": {
      "all": [
        { "fact": "f.failed_logins_45m", "op": "gte", "value": 2 },
        { "fact": "f.mins_since_sim_swap", "op": "lte", "value": 60 }
      ]
    },
    "then": {
      "decision": "HOLD",
      "reason": "ACCOUNT_TAKEOVER"
    },
    "stop": false
  }
]
"""


def _pdf_compiled_rules() -> list[dict[str, Any]]:
    return json.loads(PDF_SECTION_1_7_COMPILED_RULES)


# ---------------------------------------------------------------------------
# 1. The compiled rules of Rule Language PDF section 1.7.
# ---------------------------------------------------------------------------


def test_compiled_r_ato_02_matches_pdf_section_1_7() -> None:
    """The fixture's compiled R-ATO-02 is byte-for-byte what the PDF prints."""
    expected = _pdf_compiled_rules()[0]
    actual = night0.COMPILED_R_ATO_02_R2
    assert actual == expected


def test_compiled_r_ato_03_matches_pdf_section_1_7() -> None:
    """The fixture's compiled R-ATO-03 is byte-for-byte what the PDF prints."""
    expected = _pdf_compiled_rules()[1]
    actual = night0.COMPILED_R_ATO_03_R2
    assert actual == expected


def test_compiled_rules_keep_the_nesting_order_of_the_pdf() -> None:
    """The `any` is the third child of the `all`, not hoisted or re-associated.

    A tree that is logically equivalent but differently nested is still a different
    compiled rule, and the PDF prints one exact shape.
    """
    when = night0.COMPILED_R_ATO_02_R2["when"]
    assert list(when) == ["all"]
    children = when["all"]
    assert len(children) == 3
    assert list(children[2]) == ["any"]
    assert len(children[2]["any"]) == 2


def test_compile_targets_cover_both_wordings_and_r_ato_03() -> None:
    """compile_targets() has the R-1 and R-2 wordings of R-ATO-02 plus R-ATO-03."""
    targets = night0.compile_targets()
    assert len(targets) == 3

    by_id = [expected["id"] for _, expected in targets]
    assert by_id == ["R-ATO-02", "R-ATO-02", "R-ATO-03"]

    # Both wordings of R-ATO-02 must land on the same tree. That equivalence is the
    # single most important test in the project.
    r1_text, r1_expected = targets[0]
    r2_text, r2_expected = targets[1]
    assert r1_text != r2_text, "the two wordings must actually differ"
    assert r1_expected == r2_expected


def test_english_of_each_target_is_the_ruleset_text_verbatim() -> None:
    """The English in compile_targets() is the exact text the grader sends."""
    r1_text = night0.english("R-ATO-02", "R-1")
    r2_text = night0.english("R-ATO-02", "R-2")
    r3_text = night0.english("R-ATO-03", "R-2")

    texts = [text for text, _ in night0.compile_targets()]
    assert texts == [r1_text, r2_text, r3_text]

    # And they are the strings the pack carries.
    assert r1_text == night0.ENGLISH_R_ATO_02_R1
    assert r2_text == night0.ENGLISH_R_ATO_02_R2
    assert r3_text == night0.ENGLISH_R_ATO_03_R2


def test_compiler_produces_the_pdf_compiled_rules() -> None:
    """The compiler must reproduce Rule Language PDF section 1.7 exactly.

    Both wordings of R-ATO-02 and the single wording of R-ATO-03 are compiled
    and compared against the JSON the PDF prints, key by key.
    """
    from nightwatch.compile.compiler import compile_rule

    for text, expected in night0.compile_targets():
        compiled = compile_rule(
            {
                "id": expected["id"],
                "priority": 10,
                "enabled": True,
                "text": text,
            }
        )
        assert compiled.to_dict() == expected


# ---------------------------------------------------------------------------
# 2. The facts map for seq 6.
# ---------------------------------------------------------------------------


def test_expected_facts_seq6_has_exactly_four_keys() -> None:
    """The facts map is exact - extra keys and missing keys both cost checks."""
    assert EXPECTED_FACTS_SEQ6 == {
        "f.mins_since_sim_swap": 15,
        "counterparty.is_new": True,
        "f.out_count_10m": 0,
        "f.failed_logins_45m": 2,
    }
    assert len(EXPECTED_FACTS_SEQ6) == 4


def test_expected_facts_seq6_matches_the_night_json() -> None:
    """The fixture agrees with the pack's own expected body for seq 6."""
    body = night0.expected_response(6)
    assert body["facts"] == EXPECTED_FACTS_SEQ6


def test_expected_facts_seq6_omits_everything_no_rule_reads() -> None:
    """No event.* echo, no unread built-in fact, no unread feature."""
    facts = EXPECTED_FACTS_SEQ6
    assert not any(key.startswith("event.") for key in facts)
    for unread in (
        "counterparty.first_seen_days",
        "txn.hour",
        "txn.geo_is_home",
        "txn.amount_pct_of_monthly_avg",
        "account.balance",
    ):
        assert unread not in facts


def test_expected_facts_seq6_distinguishes_zero_from_missing() -> None:
    """`f.out_count_10m` is 0 (a count that found nothing), not None."""
    facts = EXPECTED_FACTS_SEQ6
    assert facts["f.out_count_10m"] == 0
    assert facts["f.out_count_10m"] is not None
    assert facts["counterparty.is_new"] is True


# ---------------------------------------------------------------------------
# 3. The delivery order derived from the wave spec.
# ---------------------------------------------------------------------------


def test_delivery_order_is_derived_from_the_wave_spec() -> None:
    """Night 0's wave spec yields [1, 2, 5, 6, 7, 4, 3]."""
    assert night0.delivery_order() == [1, 2, 5, 6, 7, 4, 3]


def test_delivery_order_delivers_the_out_of_order_wave_last_and_reversed() -> None:
    """The ooo wave is delivered after the seq wave, and seq 3 comes after seq 4.

    seq 3 (a failed LOGIN) arrives after seq 4 (the SIM_SWAP), so the service must
    buffer it and process by seq order regardless of arrival order.
    """
    order = night0.delivery_order()
    assert order.index(4) < order.index(3)
    assert order.index(3) == len(order) - 1


def test_delivery_order_covers_every_delivery_exactly_once() -> None:
    """No delivery is dropped or duplicated by the derivation."""
    order = night0.delivery_order()
    assert sorted(order) == sorted(d["event"]["seq"] for d in night0.deliveries())


def test_the_ooo_wave_is_declared_as_4_then_3() -> None:
    """The pack's wave spec is what the derivation reads."""
    waves = night0.night_0()["waves"]
    ooo = [w for w in waves if w["kind"] == "ooo"]
    assert len(ooo) == 1
    assert ooo[0]["order"] == [4, 3]


# ---------------------------------------------------------------------------
# The pack's own expectations, which the service must reproduce.
# ---------------------------------------------------------------------------


def test_night_0_has_the_seven_deliveries_we_expect() -> None:
    """Sanity check on the pack's shape: 7 deliveries, all HTTP 200."""
    deliveries = night0.deliveries()
    assert len(deliveries) == 7
    assert sorted(d["event"]["seq"] for d in deliveries) == [1, 2, 3, 4, 5, 6, 7]
    assert all(d["status"] == 200 for d in deliveries)


def test_seq_6_is_the_hold_the_pack_expects() -> None:
    """seq 6: HOLD by R-ATO-03, balance 65000 (80000 - 15000 held)."""
    body = night0.expected_response(6)
    assert body["decision"] == "HOLD"
    assert body["reason_codes"] == ["ACCOUNT_TAKEOVER"]
    assert body["matched_rules"] == ["R-ATO-03"]
    assert body["actions"] == []
    assert body["balance_after"] == 65000


def test_non_money_events_get_the_plain_ack() -> None:
    """Every non-money delivery's body is exactly the plain ACK of Problem Statement 8.2."""
    plain_ack = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
    for seq in (1, 2, 3, 4, 5, 7):
        assert night0.expected_response(seq) == plain_ack


def test_the_engine_reproduces_the_packs_own_seq_6_answer() -> None:
    """The real engine, on the pack's ruleset and the pack's facts, gives the pack's answer.

    This is the one test that ties the strictest-wins engine to the
    authoritative source. Night 0 seq 6 is a TRANSFER of 15000 Taka:

    * R-ATO-02 (priority 10, DECLINE, stop) needs ``event.amount >= 50000`` OR
      ``f.out_count_10m >= 1``. The amount is 15000 and the count is 0, so the
      ``any`` is false and **R-ATO-02 does not match**.
    * R-ATO-03 (priority 20, HOLD) needs ``f.failed_logins_45m >= 2`` AND
      ``f.mins_since_sim_swap <= 60``. The facts are 2 and 15, so **R-ATO-03
      matches**.

    So exactly one rule matches, and the pack expects ``HOLD`` with
    ``["ACCOUNT_TAKEOVER"]`` and ``["R-ATO-03"]``. Both first-match-wins and
    strictest-wins give that answer here, which is exactly why this test is
    NOT enough on its own - it proves the engine reproduces the pack, and
    ``tests/unit/test_engine.py`` proves the engine combines rules the way
    the organizers clarified.
    """
    ruleset = compile_ruleset(night0.ruleset_R2())
    facts = {
        "f.mins_since_sim_swap": 15,
        "counterparty.is_new": True,
        "f.out_count_10m": 0,
        "f.failed_logins_45m": 2,
        "event.amount": 15000,
    }

    result = evaluate(ruleset, facts)

    assert result.decision is Decision.HOLD
    assert [str(code) for code in result.reason_codes] == ["ACCOUNT_TAKEOVER"]
    assert list(result.matched_rules) == ["R-ATO-03"]
    assert result.freeze is False


def test_r_ato_02_does_not_match_seq_6() -> None:
    """The pack's own rules show why seq 6 is a HOLD and not a DECLINE.

    R-ATO-02 is a DECLINE with ``stop: true``. If it matched, the evaluation
    would end there and R-ATO-03 would never be evaluated - so the answer
    would be a DECLINE and a freeze. The amount (15000) is below the 50000
    threshold and the outgoing count (0) is below 1, so the ``any`` is false
    and R-ATO-02 is correctly skipped.

    This test is here because the failure mode is silent: a compiler that
    mis-reads the ``any`` as an ``all`` would flip this event from HOLD to
    DECLINE, and the pack's expected answer would no longer match.
    """
    ruleset = compile_ruleset(night0.ruleset_R2())
    facts = {
        "f.mins_since_sim_swap": 15,
        "counterparty.is_new": True,
        "f.out_count_10m": 0,
        "f.failed_logins_45m": 2,
        "event.amount": 15000,
    }

    result = evaluate(ruleset, facts)

    assert "R-ATO-02" not in result.matched_rules
    assert result.stopped is False


def test_the_two_rulesets_are_the_ones_the_pack_sends() -> None:
    """R-1 carries one rule; R-2 carries that rule reworded plus a new one."""
    r1 = night0.ruleset_R1()
    r2 = night0.ruleset_R2()

    assert r1["version"] == "R-1"
    assert [r["id"] for r in r1["rules"]] == ["R-ATO-02"]

    assert r2["version"] == "R-2"
    assert [r["id"] for r in r2["rules"]] == ["R-ATO-02", "R-ATO-03"]
    assert r1["default"] == {"decision": "APPROVE", "reason": "NONE"}
    assert r2["default"] == {"decision": "APPROVE", "reason": "NONE"}


def test_rule_priorities_and_enabled_flags_come_from_the_pack() -> None:
    """Lower priority is evaluated first; both Night 0 rules are enabled."""
    r2 = night0.ruleset_R2()
    assert [(r["id"], r["priority"], r["enabled"]) for r in r2["rules"]] == [
        ("R-ATO-02", 10, True),
        ("R-ATO-03", 20, True),
    ]
