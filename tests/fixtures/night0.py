"""Ground-truth fixtures for the Night 0 practice night.

Everything in this module is transcribed from the official pack:

* problem_set/Night_Watch_Night_0.json  - the practice night and its expected answers.
* problem_set/Night_Watch_Rule_Language.pdf section 1.7 (page 8) - the COMPILED
  forms of the two rules of ruleset R-2.

The compiled forms are the canonical expected output of our compiler. If the compiler
produces anything else, the rule engine is wrong.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
NIGHT_0_PATH = REPO_ROOT / "problem_set" / "Night_Watch_Night_0.json"

# ---------------------------------------------------------------------------
# The compiled forms printed in Rule Language PDF section 1.7 (page 8).
# Transcribed by hand from the PDF; the JSON here is byte-equivalent to what the
# document prints.
# ---------------------------------------------------------------------------

COMPILED_R_ATO_02_R2: dict[str, Any] = {
    "id": "R-ATO-02",
    "when": {
        "all": [
            {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
            {"fact": "counterparty.is_new", "op": "eq", "value": True},
            {
                "any": [
                    {"fact": "event.amount", "op": "gte", "value": 50000},
                    {"fact": "f.out_count_10m", "op": "gte", "value": 1},
                ]
            },
        ]
    },
    "then": {
        "decision": "DECLINE",
        "reason": "ACCOUNT_TAKEOVER",
        "freeze": True,
    },
    "stop": True,
}

COMPILED_R_ATO_03_R2: dict[str, Any] = {
    "id": "R-ATO-03",
    "when": {
        "all": [
            {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
            {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
        ]
    },
    "then": {
        "decision": "HOLD",
        "reason": "ACCOUNT_TAKEOVER",
    },
    "stop": False,
}

# The facts map expected on Night 0 seq 6 (the TRANSFER).
EXPECTED_FACTS_SEQ6: dict[str, Any] = {
    "f.mins_since_sim_swap": 15,
    "counterparty.is_new": True,
    "f.out_count_10m": 0,
    "f.failed_logins_45m": 2,
}

# The English of each rule of each ruleset, keyed by (ruleset version, rule id).
ENGLISH_R_ATO_02_R1 = (
    "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a "
    "payee they have never paid before, and on top of both of those either the amount "
    "is 50000 Taka or more or the account has already sent 1 or more outgoing payments "
    "(transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes "
    "before this one, then decline it as an account takeover, freeze the account, and "
    "don't check any further rules."
)

ENGLISH_R_ATO_02_R2 = (
    "Decline it as an account takeover and freeze the account when three things come "
    "together: the customer's latest SIM swap was 60 minutes ago or less, it's a "
    "transfer to a payee this customer has never paid before, and either the amount is "
    "at least 50000 Taka or this account already made at least 1 outgoing payment (a "
    "transfer, MFS cash-out, card payment or bill payment) in the 10 minutes before "
    "this one. Once that matches, don't check any further rules."
)

ENGLISH_R_ATO_03_R2 = (
    "If the customer has failed to log in 2 or more times in the 45 minutes before "
    "this event, and their SIM was swapped 60 minutes ago or less, hold it for the "
    "analysts as an account takeover, and keep checking the rest."
)


@lru_cache(maxsize=1)
def night_0() -> dict[str, Any]:
    """The whole practice night, parsed."""
    return json.loads(NIGHT_0_PATH.read_text())


@lru_cache(maxsize=1)
def deliveries() -> list[dict[str, Any]]:
    return night_0()["deliveries"]


@lru_cache(maxsize=1)
def by_seq() -> dict[int, dict[str, Any]]:
    return {d["event"]["seq"]: d for d in deliveries()}


def expected_response(seq: int) -> dict[str, Any]:
    return by_seq()[seq]["body"]


def expected_status(seq: int) -> int:
    return by_seq()[seq]["status"]


def event(seq: int) -> dict[str, Any]:
    return by_seq()[seq]["event"]


def ruleset_R1() -> dict[str, Any]:
    """The ruleset carried by SESSION_START (seq 1)."""
    return event(1)["config"]["rules"]


def ruleset_R2() -> dict[str, Any]:
    """The ruleset carried by RULES_UPDATE (seq 5)."""
    return event(5)["rules"]


# Lower-case aliases, kept so existing callers keep working.
ruleset_r1 = ruleset_R1
ruleset_r2 = ruleset_R2


def english(rule_id: str, version: str) -> str:
    for rule in ruleset_R1()["rules"] if version == "R-1" else ruleset_R2()["rules"]:
        if rule["id"] == rule_id:
            return rule["text"]
    raise KeyError(f"{rule_id} not in ruleset {version}")


def compile_targets() -> list[tuple[str, dict[str, Any]]]:
    """[(english_text, expected_compiled_rule)] for the compiler's ground truth.

    The R-1 and R-2 wordings of R-ATO-02 must compile to the SAME tree: that
    equivalence is the single most important test in the project.
    """
    return [
        (ENGLISH_R_ATO_02_R1, COMPILED_R_ATO_02_R2),
        (ENGLISH_R_ATO_02_R2, COMPILED_R_ATO_02_R2),
        (ENGLISH_R_ATO_03_R2, COMPILED_R_ATO_03_R2),
    ]


def delivery_order() -> list[int]:
    """The seq order the grader sends the deliveries in, per the night's wave spec.

    Night 0 declares one out-of-order wave: {"kind":"ooo","order":[4,3]}. The
    `seq`-tagged deliveries are sent in seq order; the out-of-order wave's members are
    then delivered in the order the wave lists.
    """
    night = night_0()
    order: list[int] = []

    seq_wave = sorted(
        (d for d in deliveries() if d.get("wave") == "seq"),
        key=lambda d: d["event"]["seq"],
    )
    order.extend(d["event"]["seq"] for d in seq_wave)

    for wave in night.get("waves", []):
        if wave.get("kind") == "ooo":
            order.extend(wave.get("order", []))

    return order
