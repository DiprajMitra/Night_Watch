"""The Night 0 practice night, replayed end to end through the dispatcher.

Why this exists: the pack ships a practice night with its own expected answers
(``problem_set/Night_Watch_Night_0.json``). Every unit test checks one rule;
this one checks the whole NIGHT - the ordering, the rules, the facts, the
explanation, the money and the final balances - against the pack's own answers,
field by field.

The delivery order is the interesting part. Night 0 declares one out-of-order
wave, so the grader sends the seqs in the order ``1, 2, 5, 6, 7, 4, 3``: the
seqs 5, 6 and 7 arrive while the night is still waiting for seq 3, and the seqs
4 and 3 arrive last, inside the wave. So seqs 5, 6 and 7 have to be BUFFERED
and answered later, and seq 6's answer has to see the late SIM_SWAP (seq 4) and
the late failed LOGIN (seq 3) in the history - the pack's expected facts prove
it: ``f.mins_since_sim_swap`` is 15 and ``f.failed_logins_45m`` is 2.

The answers are compared field by field, because that is how the grader reads
them ("every field of each response is one check").
"""

from __future__ import annotations

import asyncio
from typing import Any

from nightwatch.core.clock import parse_timestamp
from nightwatch.core.dispatch import NightDispatcher
from nightwatch.core.types import (
    Account,
    Beneficiary,
    Counterparty,
    Customer,
    Event,
    Merchant,
    SessionConfig,
)
from nightwatch.state.store import SessionStore
from tests.fixtures import night0

#: The stagger inside Night 0's out-of-order wave.
#:
#: Problem Statement section 6.2: "Stagger inside an out-of-order wave at most
#: 100 ms". The wave is sent as two requests a short while apart, so the
#: requests really do arrive one after the other.
WAVE_STAGGER_SECONDS = 0.02


def build_event(raw: dict[str, Any]) -> Event:
    """Turn one raw event from the pack into an :class:`Event`.

    Args:
        raw: The event as it appears in the pack's JSON.

    Returns:
        The event.
    """
    fields: dict[str, Any] = {
        "session_id": raw["session_id"],
        "seq": raw["seq"],
        "type": raw["type"],
        "ts": parse_timestamp(raw["ts"]),
        "received_at": parse_timestamp(raw["received_at"]),
    }

    if "customer" in raw:
        block = raw["customer"]
        fields["customer"] = Customer(
            id=block["id"],
            segment=block["segment"],
            age_band=block["age_band"],
            account_age_days=block["account_age_days"],
            last_active_days=block["last_active_days"],
            avg_monthly_out=block["avg_monthly_out"],
            home_geo=block["home_geo"],
        )

    for name in (
        "account_id",
        "amount",
        "memo",
        "device_id",
        "old_device_id",
        "new_device_id",
        "geo",
        "rail",
        "card_id",
        "agent_id",
        "entry_mode",
        "biller_category",
        "source",
        "source_country",
        "success",
        "method",
        "ref_seq",
        "verdict",
    ):
        if name in raw:
            fields[name] = raw[name]

    if "counterparty" in raw:
        block = raw["counterparty"]
        fields["counterparty"] = Counterparty(
            account_id=block["account_id"],
            bank=block["bank"],
            name=block["name"],
            first_seen=block.get("first_seen"),
        )

    if "merchant" in raw:
        block = raw["merchant"]
        fields["merchant"] = Merchant(
            id=block["id"], category=block["category"], country=block["country"]
        )

    if "beneficiary" in raw:
        block = raw["beneficiary"]
        fields["beneficiary"] = Beneficiary(
            account_id=block["account_id"], bank=block["bank"], name=block["name"]
        )

    if "config" in raw:
        block = raw["config"]
        fields["config"] = SessionConfig(
            night_start=parse_timestamp(block["night_start"]),
            night_end=parse_timestamp(block["night_end"]),
            hold_capacity_per_hour=block["hold_capacity_per_hour"],
            gap_timeout_ms=block["gap_timeout_ms"],
            accounts=tuple(
                Account(a["account_id"], a["customer_id"], a["balance"]) for a in block["accounts"]
            ),
            rules=block["rules"],
        )

    if "rules" in raw:
        fields["rules"] = raw["rules"]

    return Event(**fields)


async def replay_night_0() -> tuple[dict[int, dict[str, Any]], NightDispatcher]:
    """Run the whole practice night through a dispatcher.

    The requests are fired CONCURRENTLY, in the pack's delivery order, with
    the out-of-order wave staggered. That is how the grader sends them, and it
    is the only way to exercise the buffering, the gap wait and the drain.

    Returns:
        The responses, by seq, and the dispatcher that produced them.
    """
    dispatcher = NightDispatcher(SessionStore())
    wave = {seq for seq in night0.delivery_order() if seq in (3, 4)}

    tasks: dict[int, asyncio.Task[dict[str, Any]]] = {}
    for seq in night0.delivery_order():
        tasks[seq] = asyncio.create_task(dispatcher.decide(build_event(night0.event(seq))))
        if seq in wave:
            await asyncio.sleep(WAVE_STAGGER_SECONDS)

    responses: dict[int, dict[str, Any]] = {}
    for seq, task in tasks.items():
        responses[seq] = await task
    return responses, dispatcher


class TestNight0Replay:
    """The practice night, answered exactly as the pack answers it."""

    async def test_every_response_matches_the_pack(self):
        responses, _ = await replay_night_0()
        for seq in sorted(night0.by_seq()):
            assert responses[seq] == night0.expected_response(seq), f"seq {seq}"

    async def test_the_history_is_in_seq_order(self):
        _, dispatcher = await replay_night_0()
        state = dispatcher.store.get("S-014")
        assert state is not None
        assert [event.seq for event in state.history] == [1, 2, 3, 4, 5, 6, 7]

    async def test_the_late_events_are_in_the_history_when_seq_6_is_decided(self):
        # The pack's expected facts for seq 6 read the late SIM_SWAP (seq 4)
        # and the late failed LOGIN (seq 3), which is only possible if the
        # night waited for the gap and then drained in seq order.
        responses, _ = await replay_night_0()
        assert responses[6]["facts"] == {
            "f.mins_since_sim_swap": 15,
            "counterparty.is_new": True,
            "f.out_count_10m": 0,
            "f.failed_logins_45m": 2,
        }

    async def test_the_money_is_right_at_the_end_of_the_night(self):
        _, dispatcher = await replay_night_0()
        state = dispatcher.store.get("S-014")
        assert state is not None
        account = state.accounts["A-113"]
        # The TRANSFER at seq 6 was held, so the amount is reserved and the
        # balance is untouched.
        assert account.balance == 80000
        assert account.reserved == 15000
        assert account.available == 65000
        assert account.frozen is False

    async def test_the_ruleset_update_took_effect(self):
        responses, dispatcher = await replay_night_0()
        state = dispatcher.store.get("S-014")
        assert state is not None
        assert state.ruleset_version == "R-2"
        assert responses[6]["matched_rules"] == ["R-ATO-03"]
