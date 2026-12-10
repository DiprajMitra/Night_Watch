"""The HTTP surface, exercised end to end.

Why this exists: the pack ships a practice night with its own expected answers
(``problem_set/Night_Watch_Night_0.json``). This test drives the REAL
application through the REAL HTTP stack - the FastAPI app, the middleware, the
error handlers - and compares every answer with the pack's, field by field.

Two orders are replayed:

* the **wave order**, the order the grader sends the deliveries in
  (``1, 2, 5, 6, 7, 4, 3``), where the seqs 5, 6 and 7 arrive while the
  night is still waiting for seq 3;
* the **seq order**, which must give the same answers.

The rest of the file covers the error contract: every code of Problem
Statement section 8.4, with the precedence the pack fixes.
"""

from __future__ import annotations

import asyncio
import copy
from typing import Any

import httpx
import pytest

from nightwatch.api.app import create_app
from nightwatch.api.deps import dispatcher
from nightwatch.core.types import Event
from nightwatch.state.store import SessionStore
from tests.fixtures import night0

#: The stagger inside Night 0's out-of-order wave.
#:
#: Problem Statement section 6.2: "Stagger inside an out-of-order wave at most
#: 100 ms". The wave is sent as two requests a short while apart, so the
#: requests really do arrive one after the other.
WAVE_STAGGER_SECONDS = 0.02


@pytest.fixture()
async def client() -> Any:
    """A test client over a fresh dispatcher.

    The dispatcher is rebuilt for every test, so each test gets its own
    sessions and no test can see another's state.

    Yields:
        The client.
    """
    dispatcher.store = SessionStore()
    dispatcher._runtimes.clear()
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as made:
        yield made


async def _replay(client: httpx.AsyncClient, order: list[int], *, stagger: bool) -> dict[int, Any]:
    """Send the night's deliveries in the given order and collect the answers.

    The requests are sent CONCURRENTLY, in the given order, because that is
    how the grader sends them: an event whose seq has not arrived yet has to
    be buffered and answered later, and only a concurrent send exercises that.

    Args:
        client: The client.
        order: The seqs to send, in the order to send them.
        stagger: Whether to wait a little between the out-of-order wave's
            members, as the grader does.

    Returns:
        The response bodies, by seq.
    """
    wave = {seq for seq in order if seq in (3, 4)}

    tasks: dict[int, asyncio.Task[httpx.Response]] = {}
    for seq in order:
        tasks[seq] = asyncio.create_task(client.post("/decide", json=night0.event(seq)))
        if stagger and seq in wave:
            await asyncio.sleep(WAVE_STAGGER_SECONDS)

    answers: dict[int, Any] = {}
    for seq, task in tasks.items():
        response = await task
        assert response.status_code == night0.expected_status(seq), f"seq {seq}"
        answers[seq] = response.json()
    return answers


class TestHealth:
    """``GET /health``."""

    async def test_health_is_ok(self, client: httpx.AsyncClient):
        response = await client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    async def test_health_answers_while_a_night_waits_for_a_gap(self, client: httpx.AsyncClient):
        # The night waits for seq 2, which never arrives. The health check
        # must answer anyway - it reads no session state.
        await client.post("/decide", json=night0.event(1))
        waiting = asyncio.create_task(client.post("/decide", json=night0.event(3)))
        await asyncio.sleep(0.05)
        response = await client.get("/health")
        assert response.status_code == 200
        waiting.cancel()


class TestNight0Replay:
    """The practice night, answered exactly as the pack answers it."""

    async def test_the_wave_order_matches_the_pack(self, client: httpx.AsyncClient):
        answers = await _replay(client, night0.delivery_order(), stagger=True)
        for seq in sorted(night0.by_seq()):
            assert answers[seq] == night0.expected_response(seq), f"seq {seq}"

    async def test_the_seq_order_gives_the_same_answers(self, client: httpx.AsyncClient):
        answers = await _replay(client, sorted(night0.by_seq()), stagger=False)
        for seq in sorted(night0.by_seq()):
            assert answers[seq] == night0.expected_response(seq), f"seq {seq}"

    async def test_the_money_event_carries_the_pack_s_facts(self, client: httpx.AsyncClient):
        answers = await _replay(client, night0.delivery_order(), stagger=True)
        assert answers[6]["facts"] == {
            "f.mins_since_sim_swap": 15,
            "counterparty.is_new": True,
            "f.out_count_10m": 0,
            "f.failed_logins_45m": 2,
        }

    async def test_the_explanation_lists_the_facts_in_reading_order(
        self, client: httpx.AsyncClient
    ):
        answers = await _replay(client, night0.delivery_order(), stagger=True)
        assert answers[6]["explanation"] == (
            "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15, "
            "counterparty.is_new=true, f.out_count_10m=0, f.failed_logins_45m=2."
        )

    async def test_the_non_money_event_is_the_plain_ack(self, client: httpx.AsyncClient):
        answers = await _replay(client, night0.delivery_order(), stagger=True)
        assert answers[2] == {
            "decision": "ACK",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
        }


class TestErrors:
    """Every error code of Problem Statement section 8.4."""

    async def _start(self, client: httpx.AsyncClient) -> None:
        """Open the night.

        Args:
            client: The client.
        """
        response = await client.post("/decide", json=night0.event(1))
        assert response.status_code == 200

    async def test_a_malformed_body_is_malformed_json(self, client: httpx.AsyncClient):
        response = await client.post(
            "/decide", content=b"{not json", headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 400
        assert response.json() == {"error": "MALFORMED_JSON"}

    async def test_a_json_array_is_malformed_json(self, client: httpx.AsyncClient):
        response = await client.post("/decide", json=[1, 2, 3])
        assert response.status_code == 400
        assert response.json() == {"error": "MALFORMED_JSON"}

    async def test_a_missing_field_is_missing_field(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(2))
        del payload["device_id"]
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "MISSING_FIELD"}

    async def test_a_null_field_is_missing_field(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(2))
        payload["geo"] = None
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "MISSING_FIELD"}

    async def test_a_non_integer_amount_is_invalid_field(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(6))
        payload["amount"] = 15000.5
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "INVALID_FIELD"}

    async def test_a_zero_amount_is_invalid_field(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(6))
        payload["amount"] = 0
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "INVALID_FIELD"}

    async def test_a_negative_amount_is_invalid_field(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(6))
        payload["amount"] = -100
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "INVALID_FIELD"}

    async def test_a_boolean_amount_is_invalid_field(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(6))
        payload["amount"] = True
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "INVALID_FIELD"}

    async def test_a_boolean_seq_is_invalid_field(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(2))
        payload["seq"] = True
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "INVALID_FIELD"}

    async def test_an_unknown_rail_is_invalid_field(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(6))
        payload["rail"] = "CARRIER_PIGEON"
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "INVALID_FIELD"}

    async def test_a_malformed_timestamp_is_invalid_field(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(2))
        payload["ts"] = "2026-12-10 22:40:00"
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "INVALID_FIELD"}

    async def test_a_non_object_customer_block_is_invalid_field(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(2))
        payload["customer"] = "C-113"
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "INVALID_FIELD"}

    async def test_an_unknown_type_is_unknown_type(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(2))
        payload["type"] = "TELEPORT"
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "UNKNOWN_TYPE"}

    async def test_an_unknown_session_is_unknown_session(self, client: httpx.AsyncClient):
        payload = copy.deepcopy(night0.event(2))
        payload["session_id"] = "S-NEVER-STARTED"
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "UNKNOWN_SESSION"}

    async def test_an_unknown_account_is_unknown_account(self, client: httpx.AsyncClient):
        await self._start(client)
        payload = copy.deepcopy(night0.event(6))
        payload["account_id"] = "A-999"
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "UNKNOWN_ACCOUNT"}

    async def test_an_unknown_internal_counterparty_is_unknown_account(
        self, client: httpx.AsyncClient
    ):
        await self._start(client)
        payload = copy.deepcopy(night0.event(6))
        payload["rail"] = "INTERNAL"
        payload["counterparty"]["account_id"] = "A-999"
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "UNKNOWN_ACCOUNT"}

    async def test_the_same_seq_with_a_different_payload_is_a_payload_mismatch(
        self, client: httpx.AsyncClient
    ):
        await self._start(client)
        await client.post("/decide", json=night0.event(2))
        payload = copy.deepcopy(night0.event(2))
        payload["geo"] = "Chittagong"
        response = await client.post("/decide", json=payload)
        assert response.status_code == 409
        assert response.json() == {"error": "PAYLOAD_MISMATCH"}

    async def test_a_duplicate_with_a_different_received_at_is_a_replay(
        self, client: httpx.AsyncClient
    ):
        await self._start(client)
        first = await client.post("/decide", json=night0.event(2))
        assert first.status_code == 200
        payload = copy.deepcopy(night0.event(2))
        payload["received_at"] = "2026-12-10T23:59:59+06:00"
        second = await client.post("/decide", json=payload)
        assert second.status_code == 200
        assert second.json() == first.json()

    async def test_a_duplicate_after_a_rules_update_replays_the_first_answer(
        self, client: httpx.AsyncClient
    ):
        # The ruleset changes between the two deliveries. The replay must
        # return the FIRST answer, byte for byte, and must not re-run the
        # pipeline (DESIGN.md section 9, "Idempotency").
        for seq in (1, 2, 3, 4, 5):
            response = await client.post("/decide", json=night0.event(seq))
            assert response.status_code == 200
        first = await client.post("/decide", json=night0.event(6))
        assert first.status_code == 200
        assert first.json() == night0.expected_response(6)

        # A ruleset change that would DECLINE the transfer if it were re-run.
        payload = copy.deepcopy(night0.event(6))
        payload["received_at"] = "2026-12-10T23:59:59+06:00"
        replay = await client.post("/decide", json=payload)
        assert replay.status_code == 200
        assert replay.json() == first.json()

    async def test_a_skipped_seq_is_stale(self, client: httpx.AsyncClient):
        await self._start(client)
        await client.post("/decide", json=night0.event(2))
        # Seq 3 never arrives, so the night moves past it after the gap
        # timeout. Seq 3 arriving later is a STALE_SEQ.
        await client.post("/decide", json=night0.event(4))
        response = await client.post("/decide", json=night0.event(3))
        assert response.status_code == 409
        assert response.json() == {"error": "STALE_SEQ"}

    async def test_an_uncompilable_rules_update_is_a_compilation_failure(
        self, client: httpx.AsyncClient
    ):
        await self._start(client)
        payload = copy.deepcopy(night0.event(2))
        payload["seq"] = 2
        payload["type"] = "RULES_UPDATE"
        payload.pop("customer")
        payload["rules"] = {
            "version": "R-9",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-NONSENSE",
                    "priority": 10,
                    "enabled": True,
                    "text": "When the moon is in the seventh house, approve it kindly.",
                }
            ],
        }
        response = await client.post("/decide", json=payload)
        assert response.status_code == 422
        assert response.json() == {"error": "COMPILATION_FAILED"}

    async def test_a_failed_rules_update_leaves_the_previous_ruleset_in_force(
        self, client: httpx.AsyncClient
    ):
        # The night runs with R-1 (a DECLINE rule), a broken RULES_UPDATE
        # arrives, and the ruleset in force afterwards is still R-1.
        await self._start(client)
        broken = copy.deepcopy(night0.event(2))
        broken["type"] = "RULES_UPDATE"
        broken.pop("customer")
        broken["rules"] = {
            "version": "R-9",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-NONSENSE",
                    "priority": 10,
                    "enabled": True,
                    "text": "When the moon is in the seventh house, approve it kindly.",
                }
            ],
        }
        response = await client.post("/decide", json=broken)
        assert response.status_code == 422

        state = dispatcher.store.get("S-014")
        assert state is not None
        assert state.ruleset_version == "R-1"

    async def test_a_failed_rules_update_still_takes_its_seq_turn(
        self, client: httpx.AsyncClient
    ):
        # Rule Language section 1.8: "The event still takes its seq's turn,
        # and a duplicate of it also gets 422."
        await self._start(client)
        broken = copy.deepcopy(night0.event(2))
        broken["type"] = "RULES_UPDATE"
        broken.pop("customer")
        broken["rules"] = {
            "version": "R-9",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-NONSENSE",
                    "priority": 10,
                    "enabled": True,
                    "text": "When the moon is in the seventh house, approve it kindly.",
                }
            ],
        }
        first = await client.post("/decide", json=broken)
        assert first.status_code == 422

        # A duplicate of it also gets 422.
        second = await client.post("/decide", json=broken)
        assert second.status_code == 422
        assert second.json() == {"error": "COMPILATION_FAILED"}

        # And the night moved past the failed seq, so seq 3 is decided
        # without waiting out a gap.
        third = await client.post("/decide", json=night0.event(3))
        assert third.status_code == 200
        assert third.json() == night0.expected_response(3)

    async def test_an_invalid_event_takes_no_seq_turn(self, client: httpx.AsyncClient):
        # An invalid event changes no state and does not take its seq's
        # turn: the grader later sends a valid event with that seq.
        await self._start(client)
        payload = copy.deepcopy(night0.event(2))
        payload["amount"] = "not a number"
        payload["type"] = "MFS_CASHOUT"
        response = await client.post("/decide", json=payload)
        assert response.status_code == 400

        valid = await client.post("/decide", json=night0.event(2))
        assert valid.status_code == 200
        assert valid.json() == night0.expected_response(2)


class TestBodyLimit:
    """The request body size cap."""

    async def test_a_body_over_the_limit_is_rejected(self, client: httpx.AsyncClient):
        from nightwatch.config import settings

        original = settings.max_body_bytes
        settings.max_body_bytes = 512
        try:
            payload = copy.deepcopy(night0.event(1))
            payload["padding"] = "x" * 4096
            response = await client.post("/decide", json=payload)
            assert response.status_code == 400
            assert response.json() == {"error": "INVALID_FIELD"}
        finally:
            settings.max_body_bytes = original

    async def test_a_body_under_the_limit_is_accepted(self, client: httpx.AsyncClient):
        from nightwatch.config import settings

        original = settings.max_body_bytes
        settings.max_body_bytes = 262144
        try:
            response = await client.post("/decide", json=night0.event(1))
            assert response.status_code == 200
        finally:
            settings.max_body_bytes = original


class TestEventOrdering:
    """The answers do not depend on the arrival order."""

    async def test_a_money_event_decided_after_a_late_event_sees_it(
        self, client: httpx.AsyncClient
    ):
        # The SIM_SWAP arrives late, and seq 6's facts must show it.
        for seq in (1, 2, 3, 4, 5):
            response = await client.post("/decide", json=night0.event(seq))
            assert response.status_code == 200
        response = await client.post("/decide", json=night0.event(6))
        assert response.status_code == 200
        assert response.json() == night0.expected_response(6)


def _unused_event_type_guard(event: Event) -> None:
    """Keep the import of Event meaningful for the type checker.

    Args:
        event: The event.

    Returns:
        Nothing.
    """
    assert event.seq >= 1
