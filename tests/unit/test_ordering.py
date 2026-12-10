"""The ordering: out-of-order arrival, the gap timeout, idempotency, conflicts.

Why this exists: Problem Statement section 11 scores "Out-of-order handling"
(12 marks) and "Idempotency" (9 marks) on this, and section 6.2 says the
out-of-order wave is staggered by at most 100 ms while the gap timeout is
1500 ms. The rules under test, quoted from sections 6 and 8.4:

    "The events of a night may not reach you in the order they happened. The
    same event may reach you more than once (same seq, same payload). Answer a
    duplicate with exactly the response you gave that seq the first time, even
    if the rules have changed since."

    "409 PAYLOAD_MISMATCH - A seq you already have arrives with a different
    payload."

    "409 STALE_SEQ - An event arrives after the night has already moved past
    its seq without it."

And from DESIGN.md section 9:

    "When the wait expires, the missing seq is skipped - the night continues
    with the next available seq. The skipped seq is never processed later
    (that would be a STALE_SEQ)."
"""

from __future__ import annotations

import asyncio

import pytest

from nightwatch.core.clock import parse_timestamp
from nightwatch.core.dispatch import NightDispatcher
from nightwatch.core.errors import ConflictError
from nightwatch.core.ordering import canonical_payload, classify, payload_hash
from nightwatch.core.types import Account, Customer, Event, SessionConfig
from nightwatch.state.store import SessionStore

# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

TS = parse_timestamp("2026-12-10T23:20:00+06:00")


def customer() -> Customer:
    return Customer(
        id="C-113",
        segment="SALARIED",
        age_band="26-35",
        account_age_days=1460,
        last_active_days=1,
        avg_monthly_out=30000,
        home_geo="Rajshahi",
    )


def make_event(
    seq: int,
    event_type: str = "LOGIN",
    session_id: str = "S-014",
    amount: int | None = None,
    received_at: str = "2026-12-10T23:20:03+06:00",
    ts: str = "2026-12-10T23:20:00+06:00",
) -> Event:
    return Event(
        session_id=session_id,
        seq=seq,
        type=event_type,
        ts=parse_timestamp(ts),
        received_at=parse_timestamp(received_at),
        customer=customer(),
        account_id="A-113",
        amount=amount,
    )


def make_config(gap_timeout_ms: int = 1500, hold_capacity_per_hour: int = 5) -> SessionConfig:
    return SessionConfig(
        night_start=parse_timestamp("2026-12-10T22:30:00+06:00"),
        night_end=parse_timestamp("2026-12-11T04:00:00+06:00"),
        hold_capacity_per_hour=hold_capacity_per_hour,
        gap_timeout_ms=gap_timeout_ms,
        accounts=(Account(account_id="A-113", customer_id="C-113", balance=80000),),
        rules={
            "version": "R-1",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [],
        },
    )


def start_event(session_id: str = "S-014", gap_timeout_ms: int = 1500) -> Event:
    return Event(
        session_id=session_id,
        seq=1,
        type="SESSION_START",
        ts=parse_timestamp("2026-12-10T22:30:00+06:00"),
        received_at=parse_timestamp("2026-12-10T22:30:00+06:00"),
        config=make_config(gap_timeout_ms=gap_timeout_ms),
    )


# ---------------------------------------------------------------------------
# The canonical hash
# ---------------------------------------------------------------------------


class TestCanonicalHash:
    """The hash that decides idempotency and PAYLOAD_MISMATCH."""

    def test_two_deliveries_of_the_same_event_hash_the_same(self):
        first = make_event(3)
        second = make_event(3)
        assert payload_hash(first) == payload_hash(second)

    def test_the_arrival_time_is_not_part_of_the_hash(self):
        # "received_at ... delayed by the network by different amounts, so it
        # has no order." A duplicate that arrives later is the same event.
        early = make_event(3, received_at="2026-12-10T23:20:03+06:00")
        late = make_event(3, received_at="2026-12-10T23:25:00+06:00")
        assert payload_hash(early) == payload_hash(late)

    def test_a_changed_amount_changes_the_hash(self):
        assert payload_hash(make_event(3, amount=100)) != payload_hash(make_event(3, amount=200))

    def test_a_changed_type_changes_the_hash(self):
        assert payload_hash(make_event(3)) != payload_hash(make_event(3, event_type="SIM_SWAP"))

    def test_the_canonical_payload_drops_the_arrival_time(self):
        payload = canonical_payload(make_event(3))
        assert "received_at" not in payload
        assert payload["seq"] == 3
        assert payload["type"] == "LOGIN"


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


class TestClassify:
    """The three outcomes of looking at an arriving event."""

    def test_the_next_event_is_to_be_processed(self):
        from nightwatch.state.session import new_session

        state = new_session("S-014")
        arrival = classify(state, make_event(1))
        assert arrival.kind == "process"

    def test_an_early_event_is_to_be_buffered(self):
        from nightwatch.state.session import new_session

        state = new_session("S-014")
        arrival = classify(state, make_event(4))
        assert arrival.kind == "buffer"

    def test_a_duplicate_of_a_processed_event_is_a_replay(self):
        from nightwatch.state.session import new_session

        state = new_session("S-014")
        state.payload_hashes[3] = payload_hash(make_event(3))
        state.responses[3] = {"decision": "ACK"}
        arrival = classify(state, make_event(3))
        assert arrival.kind == "replay"
        assert arrival.stored_response == {"decision": "ACK"}

    def test_a_changed_payload_is_a_mismatch(self):
        from nightwatch.state.session import new_session

        state = new_session("S-014")
        state.payload_hashes[3] = payload_hash(make_event(3, amount=100))
        with pytest.raises(ConflictError) as caught:
            classify(state, make_event(3, amount=999))
        assert caught.value.code == "PAYLOAD_MISMATCH"

    def test_a_seq_behind_the_night_is_stale(self):
        from nightwatch.state.session import new_session

        state = new_session("S-014")
        state.next_expected_seq = 5
        with pytest.raises(ConflictError) as caught:
            classify(state, make_event(3))
        assert caught.value.code == "STALE_SEQ"


# ---------------------------------------------------------------------------
# The dispatcher: idempotency, conflicts, the gap timeout
# ---------------------------------------------------------------------------


class TestIdempotency:
    """A duplicate gets the stored answer, and the money moves once."""

    async def test_a_duplicate_returns_the_stored_response(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event())
        first = await dispatcher.decide(make_event(2, event_type="MFS_CASHOUT", amount=1000))
        second = await dispatcher.decide(make_event(2, event_type="MFS_CASHOUT", amount=1000))
        assert first == second

    async def test_a_duplicate_does_not_move_the_money_again(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event())
        await dispatcher.decide(make_event(2, event_type="MFS_CASHOUT", amount=1000))
        await dispatcher.decide(make_event(2, event_type="MFS_CASHOUT", amount=1000))
        state = dispatcher.store.get("S-014")
        assert state is not None
        assert state.accounts["A-113"].balance == 79000
        assert state.accounts["A-113"].available == 79000

    async def test_the_stored_response_is_returned_verbatim(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event())
        first = await dispatcher.decide(make_event(2, event_type="MFS_CASHOUT", amount=1000))
        replay = await dispatcher.decide(make_event(2, event_type="MFS_CASHOUT", amount=1000))
        assert replay is first or replay == first
        assert replay["balance_after"] == 79000


class TestPayloadMismatch:
    """The same seq with a different payload is a conflict."""

    async def test_a_changed_amount_on_the_same_seq_is_a_mismatch(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event())
        await dispatcher.decide(make_event(2, event_type="MFS_CASHOUT", amount=1000))
        with pytest.raises(ConflictError) as caught:
            await dispatcher.decide(make_event(2, event_type="MFS_CASHOUT", amount=5000))
        assert caught.value.code == "PAYLOAD_MISMATCH"

    async def test_a_mismatch_changes_no_state(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event())
        await dispatcher.decide(make_event(2, event_type="MFS_CASHOUT", amount=1000))
        with pytest.raises(ConflictError):
            await dispatcher.decide(make_event(2, event_type="MFS_CASHOUT", amount=5000))
        state = dispatcher.store.get("S-014")
        assert state is not None
        assert state.accounts["A-113"].balance == 79000


class TestStaleSeq:
    """An event behind the night is stale."""

    async def test_an_event_behind_the_night_is_stale(self):
        # seq 2 never arrives, so the night gives up on it and moves past it;
        # a late copy of seq 2 is stale.
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(gap_timeout_ms=50))
        await dispatcher.decide(make_event(3))
        with pytest.raises(ConflictError) as caught:
            await dispatcher.decide(make_event(2))
        assert caught.value.code == "STALE_SEQ"

    async def test_a_duplicate_of_a_processed_seq_is_not_stale(self):
        # "A duplicate of a processed seq is *not* stale; it is idempotent."
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event())
        await dispatcher.decide(make_event(2))
        await dispatcher.decide(make_event(3))
        response = await dispatcher.decide(make_event(2))
        assert response["decision"] == "ACK"

    async def test_a_skipped_seq_is_stale_when_it_arrives_late(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event())
        # seq 2 never arrives; seq 3 waits for the gap to time out.
        await dispatcher.decide(make_event(3))
        with pytest.raises(ConflictError) as caught:
            await dispatcher.decide(make_event(2))
        assert caught.value.code == "STALE_SEQ"

    async def test_a_skipped_seq_never_enters_the_history(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event())
        await dispatcher.decide(make_event(3))
        state = dispatcher.store.get("S-014")
        assert state is not None
        assert [event.seq for event in state.history] == [1, 3]


class TestGapTimeout:
    """The gap timeout skips the missing seq and the night carries on."""

    async def test_the_night_continues_after_the_gap_expires(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(gap_timeout_ms=50))
        response = await dispatcher.decide(make_event(3))
        assert response["decision"] == "ACK"

    async def test_the_missing_seq_is_skipped(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(gap_timeout_ms=50))
        await dispatcher.decide(make_event(3))
        state = dispatcher.store.get("S-014")
        assert state is not None
        assert state.next_expected_seq == 4

    async def test_the_buffered_event_is_processed_after_the_skip(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(gap_timeout_ms=50))
        response = await dispatcher.decide(make_event(3, event_type="MFS_CASHOUT", amount=1000))
        assert response["decision"] == "APPROVE"
        assert response["balance_after"] == 79000

    async def test_the_wait_does_not_hold_the_session_lock(self):
        # If the lock were held across the wait, the late event could never
        # get in to fill the gap, and the night would deadlock.
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(gap_timeout_ms=2000))
        early = asyncio.create_task(dispatcher.decide(make_event(3)))
        await asyncio.sleep(0.05)
        # The late event arrives while the early one is still waiting.
        await dispatcher.decide(make_event(2))
        await asyncio.wait_for(early, timeout=2)
        state = dispatcher.store.get("S-014")
        assert state is not None
        assert [event.seq for event in state.history] == [1, 2, 3]

    async def test_several_events_behind_one_gap_are_all_answered(self):
        # Night 0's shape: three events arrive while the night is waiting for
        # a seq that never comes, and every one of them must still get an
        # answer. The gap timeout skips the missing seq and the drain then
        # processes the buffered run.
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(gap_timeout_ms=50))
        early = [asyncio.create_task(dispatcher.decide(make_event(seq))) for seq in (4, 5, 6)]
        for task in early:
            await asyncio.wait_for(task, timeout=2)

        state = dispatcher.store.get("S-014")
        assert state is not None
        assert state.next_expected_seq == 7
        assert [event.seq for event in state.history] == [1, 4, 5, 6]
        assert sorted(state.responses) == [1, 4, 5, 6]

    async def test_a_gap_is_given_up_once_and_not_once_per_waiter(self):
        # Every buffered request waits on the SAME gap, so the gap must be
        # given up exactly once - the night advances by ONE seq per gap
        # timeout, not by one seq per waiter.
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(gap_timeout_ms=50))
        early = [asyncio.create_task(dispatcher.decide(make_event(seq))) for seq in (4, 5, 6)]
        for task in early:
            await asyncio.wait_for(task, timeout=2)

        state = dispatcher.store.get("S-014")
        assert state is not None
        # seq 2 and seq 3 never arrived, so the night gave up on seq 2 at the
        # first gap timeout, gave up on seq 3 at the second one, and then
        # processed the run 4, 5, 6. Three waiters, two gaps, two skips.
        assert state.next_expected_seq == 7
        assert 2 not in state.responses
        assert 3 not in state.responses

    async def test_a_second_gap_is_waited_out_before_the_next_skip(self):
        # Two gaps in a row: seq 2, 3 and 4 all never arrive. Each gap gets
        # its own wait, and the night advances one seq per gap.
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(gap_timeout_ms=50))
        early = asyncio.create_task(dispatcher.decide(make_event(5)))
        await asyncio.wait_for(early, timeout=3)
        state = dispatcher.store.get("S-014")
        assert state is not None
        assert [event.seq for event in state.history] == [1, 5]
        assert state.next_expected_seq == 6


class TestOutOfOrder:
    """An out-of-order arrival gives the same answers as an in-order one."""

    async def test_the_answers_are_the_same_whatever_the_arrival_order(self):
        in_order = NightDispatcher(SessionStore())
        for seq in (1, 2, 3):
            await in_order.decide(
                start_event()
                if seq == 1
                else make_event(seq, event_type="MFS_CASHOUT", amount=1000)
            )

        out_of_order = NightDispatcher(SessionStore())
        await out_of_order.decide(start_event())
        early = asyncio.create_task(
            out_of_order.decide(make_event(3, event_type="MFS_CASHOUT", amount=1000))
        )
        await asyncio.sleep(0.02)
        await out_of_order.decide(make_event(2, event_type="MFS_CASHOUT", amount=1000))
        await asyncio.wait_for(early, timeout=2)

        first_state = in_order.store.get("S-014")
        second_state = out_of_order.store.get("S-014")
        assert first_state is not None
        assert second_state is not None
        assert first_state.responses[3] == second_state.responses[3]
        assert first_state.accounts["A-113"].balance == second_state.accounts["A-113"].balance

    async def test_the_history_is_always_in_seq_order(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event())
        early = asyncio.create_task(dispatcher.decide(make_event(3)))
        await asyncio.sleep(0.02)
        await dispatcher.decide(make_event(2))
        await asyncio.wait_for(early, timeout=2)
        state = dispatcher.store.get("S-014")
        assert state is not None
        assert [event.seq for event in state.history] == [1, 2, 3]


class TestIsolation:
    """Two sessions never see each other's state."""

    async def test_two_sessions_keep_their_own_balances(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(session_id="S-A"))
        await dispatcher.decide(start_event(session_id="S-B"))
        await dispatcher.decide(
            make_event(2, session_id="S-A", event_type="MFS_CASHOUT", amount=1000)
        )
        first = dispatcher.store.get("S-A")
        second = dispatcher.store.get("S-B")
        assert first is not None
        assert second is not None
        assert first.accounts["A-113"].balance == 79000
        assert second.accounts["A-113"].balance == 80000

    async def test_a_frozen_account_in_one_session_does_not_affect_another(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(session_id="S-A"))
        await dispatcher.decide(start_event(session_id="S-B"))
        state_a = dispatcher.store.get("S-A")
        assert state_a is not None
        state_a.accounts["A-113"].frozen = True
        state_b = dispatcher.store.get("S-B")
        assert state_b is not None
        assert state_b.accounts["A-113"].frozen is False


class TestSessionStore:
    """The registry itself."""

    def test_a_session_is_created_on_demand(self):
        store = SessionStore()
        assert store.get("S-1") is None
        state = store.get_or_create("S-1")
        assert state.session_id == "S-1"
        assert store.get("S-1") is state

    def test_the_same_session_always_gets_the_same_lock(self):
        store = SessionStore()
        first = store.lock_for("S-1")
        second = store.lock_for("S-1")
        assert first is second

    def test_different_sessions_get_different_locks(self):
        store = SessionStore()
        assert store.lock_for("S-1") is not store.lock_for("S-2")

    def test_a_removed_session_is_forgotten(self):
        store = SessionStore()
        store.get_or_create("S-1")
        store.remove("S-1")
        assert store.get("S-1") is None

    def test_the_janitor_evicts_an_idle_session(self):
        from datetime import timedelta

        store = SessionStore(idle_timeout=timedelta(seconds=1))
        store.get_or_create("S-1")
        evicted = store.sweep(now=parse_timestamp("2026-12-10T23:00:00+06:00"))
        assert "S-1" in evicted
        assert store.get("S-1") is None

    def test_the_janitor_keeps_a_session_with_a_buffered_event(self):
        from datetime import timedelta

        store = SessionStore(idle_timeout=timedelta(seconds=1))
        state = store.get_or_create("S-1")
        state.pending[5] = make_event(5)
        evicted = store.sweep(now=parse_timestamp("2026-12-10T23:00:00+06:00"))
        assert "S-1" not in evicted
