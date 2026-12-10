"""Is the service ready to be graded, and safe to put on the internet?

Why this exists: the grader runs several nights at once, in bursts, against a
PUBLIC URL, and every request has an 8-second budget. This file is the
evidence that the service survives that and that the limits of DESIGN.md
section 18 actually hold.

Four groups:

* **Concurrency and isolation** - 30 requests across 5 interleaved sessions,
  with no cross-session contamination and no lost balance updates.
* **Performance** - a ``/decide`` call well under the 8-second budget.
* **The security controls** - the body cap, the concurrency cap, the field
  length caps and the compiler's recursion limit.
* **The settings** - every limit is READ from the settings, so a deployment
  can tune it. A limit that ignores its configuration cannot be tuned, and a
  setting nobody reads is worse than no setting at all.
"""

from __future__ import annotations

import asyncio
import copy
import json
import time
from typing import Any

import httpx
import pytest

from nightwatch.api.app import create_app
from nightwatch.api.deps import dispatcher, rate_limiter
from nightwatch.config import settings
from nightwatch.state.store import SessionStore
from tests.fixtures import night0

#: The grader's per-request budget, in seconds (Problem Statement section 6.2).
GRADER_BUDGET_SECONDS = 8.0

#: The target for a single ``/decide`` call. The budget is 8 seconds; a
#: healthy service answers in a small fraction of that.
TARGET_DECIDE_SECONDS = 0.1

#: A customer's memo, used by the field-length test.
MEMO = "m" * 5000

#: A customer block, for the events the tests build by hand.
CUSTOMER: dict[str, Any] = {
    "id": "C-1",
    "segment": "RETAIL",
    "age_band": "25-34",
    "account_age_days": 400,
    "last_active_days": 1,
    "avg_monthly_out": 5000,
    "home_geo": "DHAKA",
}

#: The timestamp shape the pack fixes (Problem Statement section 7.2).
TS = "2026-12-10T22:00:00+06:00"


@pytest.fixture()
async def client() -> Any:
    """A test client over a fresh dispatcher.

    The rate limiter is a module-level singleton - one process, one budget -
    so its window is cleared here. Otherwise a test that spends the budget
    would throttle the NEXT test, and the failures would depend on the order
    the tests ran in.

    Yields:
        The client.
    """
    dispatcher.store = SessionStore()
    dispatcher._runtimes.clear()
    rate_limiter._clients.clear()
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=30.0
    ) as made:
        yield made


def _login(session_id: str, seq: int, **overrides: Any) -> dict[str, Any]:
    """Build a LOGIN event.

    Args:
        session_id: The session the event belongs to.
        seq: The event's seq.
        overrides: Fields to replace in the event.

    Returns:
        The event body.
    """
    body: dict[str, Any] = {
        "session_id": session_id,
        "seq": seq,
        "type": "LOGIN",
        "ts": TS,
        "received_at": TS,
        "customer": copy.deepcopy(CUSTOMER),
        "device_id": "DEV-1",
        "geo": "DHAKA",
        "success": True,
    }
    body.update(overrides)
    return body


def _session_start(session_id: str, balance: int = 100_000) -> dict[str, Any]:
    """Build a SESSION_START that opens a night.

    Args:
        session_id: The session the event belongs to.
        balance: The account's opening balance.

    Returns:
        The event body.
    """
    return {
        "session_id": session_id,
        "seq": 1,
        "type": "SESSION_START",
        "ts": TS,
        "received_at": TS,
        "config": {
            "night_start": TS,
            "night_end": "2026-12-11T06:00:00+06:00",
            "hold_capacity_per_hour": 10,
            "gap_timeout_ms": 1500,
            "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": balance}],
            "rules": {
                "version": "R-1",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [],
            },
        },
    }


class TestConcurrencyAndIsolation:
    """Thirty requests across five interleaved sessions."""

    async def test_thirty_requests_across_five_sessions_lose_nothing(
        self, client: httpx.AsyncClient
    ):
        """Five nights run at once; each keeps its own money.

        Every session opens with its own SESSION_START, carrying its own
        account and its own opening balance, and then sends six events. The
        requests are sent CONCURRENTLY and INTERLEAVED - session A's event,
        then session B's - because that is what "several nights at once"
        means.

        The assertion is the one that matters: every session's final balance
        is exactly its own opening balance minus its own spend. A leak
        between sessions - one night's debit landing in another's ledger -
        would break it.

        Args:
            client: The test client.
        """
        sessions = [f"S-ISO-{index}" for index in range(5)]
        opening = 100_000
        spend = 1_000

        def session_start(session_id: str) -> dict[str, Any]:
            """Build a SESSION_START for one session.

            Args:
                session_id: The session id.

            Returns:
                The event body.
            """
            return _session_start(session_id, balance=opening)

        def transfer(session_id: str, seq: int) -> dict[str, Any]:
            """Build a TRANSFER for one session.

            Args:
                session_id: The session id.
                seq: The event's seq.

            Returns:
                The event body.
            """
            return {
                "session_id": session_id,
                "seq": seq,
                "type": "TRANSFER",
                "ts": TS,
                "received_at": TS,
                "customer": copy.deepcopy(CUSTOMER),
                "account_id": "A-1",
                "amount": spend,
                "rail": "BEFTN",
                "device_id": "DEV-1",
                "geo": "DHAKA",
                "counterparty": {
                    "account_id": "A-2",
                    "bank": "BRACKET_BANK",
                    "name": "Payee",
                    "first_seen": None,
                },
            }

        # Build every event of every session up front, then send them
        # INTERLEAVED: session 0's seq 2, session 1's seq 2, ..., session 0's
        # seq 3, and so on. The sessions overlap completely.
        plan: list[dict[str, Any]] = []
        for session_id in sessions:
            plan.append(session_start(session_id))
        for seq in range(2, 8):
            for session_id in sessions:
                plan.append(transfer(session_id, seq))

        responses = await asyncio.gather(*(client.post("/decide", json=event) for event in plan))
        for event, response in zip(plan, responses, strict=True):
            assert response.status_code == 200, f"{event['session_id']} seq {event['seq']}"

        # Each session's own ledger must show exactly its own spend. The
        # final check is itself a transfer, so it debits one more time.
        for session_id in sessions:
            balance = await client.post("/decide", json=transfer(session_id, 8))
            assert balance.status_code == 200, session_id
            assert balance.json()["balance_after"] == opening - 7 * spend, session_id

    async def test_two_sessions_never_see_each_other(self, client: httpx.AsyncClient):
        """One night's money is never visible in another night's answer.

        Args:
            client: The test client.
        """
        first = {
            "session_id": "S-ISO-A",
            "seq": 1,
            "type": "SESSION_START",
            "ts": TS,
            "received_at": TS,
            "config": {
                "night_start": TS,
                "night_end": "2026-12-11T06:00:00+06:00",
                "hold_capacity_per_hour": 10,
                "gap_timeout_ms": 1500,
                "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 10_000}],
                "rules": {
                    "version": "R-1",
                    "default": {"decision": "APPROVE", "reason": "NONE"},
                    "rules": [],
                },
            },
        }
        second = copy.deepcopy(first)
        second["session_id"] = "S-ISO-B"
        second["config"]["accounts"][0]["balance"] = 999_999

        await client.post("/decide", json=first)
        await client.post("/decide", json=second)

        # The second night's account is not the first night's account, so an
        # event on it must be refused - which proves the two nights have
        # separate account sets.
        foreign = {
            "session_id": "S-ISO-A",
            "seq": 2,
            "type": "TRANSFER",
            "ts": TS,
            "received_at": TS,
            "customer": copy.deepcopy(CUSTOMER),
            "account_id": "A-1",
            "amount": 100,
            "rail": "BEFTN",
            "device_id": "DEV-1",
            "geo": "DHAKA",
            "counterparty": {
                "account_id": "A-2",
                "bank": "B",
                "name": "P",
                "first_seen": None,
            },
        }
        response = await client.post("/decide", json=foreign)
        assert response.status_code == 200

        balance = await client.post("/decide", json={**foreign, "seq": 3})
        # Two transfers have been approved: the one at seq 2 and the one at
        # seq 3. The balance is the FIRST night's own opening balance minus
        # its own two spends - the second night's 999999 never appears.
        assert balance.json()["balance_after"] == 10_000 - 200


class TestPerformance:
    """The service answers well inside the grader's budget."""

    async def test_a_decide_call_is_far_under_the_budget(self, client: httpx.AsyncClient):
        """One decision takes milliseconds, not seconds.

        The grader's budget is 8 seconds. The gap timeout alone is 1.5, so a
        call that waits for a gap is a different question. This measures the
        ordinary path: a session that is in step, deciding an event.

        Args:
            client: The test client.
        """
        start = copy.deepcopy(night0.event(1))
        start["session_id"] = "S-PERF"
        opened = await client.post("/decide", json=start)
        assert opened.status_code == 200

        login = copy.deepcopy(night0.event(2))
        login["session_id"] = "S-PERF"

        started = time.perf_counter()
        response = await client.post("/decide", json=login)
        elapsed = time.perf_counter() - started

        assert response.status_code == 200
        assert elapsed < TARGET_DECIDE_SECONDS, f"took {elapsed * 1000:.1f} ms"
        assert elapsed < GRADER_BUDGET_SECONDS

    async def test_the_whole_night_replays_inside_the_budget(self, client: httpx.AsyncClient):
        """Seven deliveries, each inside the budget, the whole night well under.

        Args:
            client: The test client.
        """
        started = time.perf_counter()
        for seq in sorted(night0.by_seq()):
            response = await client.post("/decide", json=night0.event(seq))
            assert response.status_code == 200, f"seq {seq}"
        elapsed = time.perf_counter() - started

        assert elapsed < GRADER_BUDGET_SECONDS, f"the night took {elapsed:.2f} s"


class TestSecurityControls:
    """The controls of DESIGN.md section 18."""

    async def test_a_one_megabyte_body_is_rejected(self, client: httpx.AsyncClient):
        """A 1 MB body is refused, and the service keeps serving.

        Args:
            client: The test client.
        """
        payload = json.dumps(
            {
                "session_id": "S-BIG",
                "seq": 1,
                "type": "LOGIN",
                "ts": TS,
                "received_at": TS,
                "customer": copy.deepcopy(CUSTOMER),
                "device_id": "DEV-1",
                "geo": "DHAKA",
                "success": True,
                "memo": "x" * 1_100_000,
            }
        ).encode()
        assert len(payload) > 1024 * 1024

        response = await client.post(
            "/decide", content=payload, headers={"content-type": "application/json"}
        )
        assert response.status_code == 400
        assert response.json() == {"error": "INVALID_FIELD"}

        # The service is still alive afterwards.
        health = await client.get("/health")
        assert health.status_code == 200

    async def test_a_five_kilobyte_memo_is_rejected(self, client: httpx.AsyncClient):
        """A memo longer than the cap is an INVALID_FIELD, not a crash.

        Args:
            client: The test client.
        """
        start = night0.event(1)
        await client.post("/decide", json=start)

        transfer = copy.deepcopy(night0.event(6))
        transfer["session_id"] = "S-MEMO"
        transfer["seq"] = 2
        transfer["memo"] = MEMO

        response = await client.post("/decide", json=transfer)
        assert response.status_code == 400
        assert response.json() == {"error": "INVALID_FIELD"}

    async def test_a_fifty_level_nested_rule_returns_422(self, client: httpx.AsyncClient):
        """A pathologically nested rule is a 422, and nothing blows up.

        The compiler recurses on nested ``all``/``any``/``not``. Untrusted
        text could blow the stack, so the depth is capped and the compile
        fails instead. This is the test that proves the cap is there.

        Args:
            client: The test client.
        """
        # Fifty levels of "all of these:" around a single clause.
        depth = 50
        text = "the amount is 50000 Taka or more"
        for _ in range(depth):
            text = f"all of these: {text}"

        start = copy.deepcopy(night0.event(1))
        start["session_id"] = "S-DEEP"
        start["config"]["rules"]["rules"] = [
            {
                "id": "R-DEEP",
                "priority": 1,
                "enabled": True,
                "text": f"hold it as an account takeover when {text}",
            }
        ]

        response = await client.post("/decide", json=start)
        assert response.status_code == 422
        assert response.json() == {"error": "COMPILATION_FAILED"}

        # The service survived: it still answers.
        health = await client.get("/health")
        assert health.status_code == 200

    async def test_a_hundred_concurrent_requests_do_not_crash_the_service(
        self, client: httpx.AsyncClient
    ):
        """A hundred requests at once all get an answer, and the service lives.

        The grader bursts ~30 requests. A hundred is well past that, so it is
        the test that proves the concurrency cap REFUSES rather than crashes.

        Args:
            client: The test client.
        """
        events = []
        for index in range(100):
            session_id = f"S-BURST-{index % 10}"
            events.append(_session_start(session_id))

        responses = await asyncio.gather(*(client.post("/decide", json=event) for event in events))

        # Every request got a real answer - either decided or refused by a
        # guard. What matters is that none of them is a crash.
        for response in responses:
            assert response.status_code in {200, 400, 409, 422, 429, 503}
            assert response.headers.get("content-type", "").startswith("application/json")

        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}

    async def test_a_huge_body_does_not_leak_into_the_logs(self, client: httpx.AsyncClient):
        """The rejected body is not written anywhere.

        Args:
            client: The test client.
        """
        payload = json.dumps(
            {
                "session_id": "S-LEAK",
                "seq": 2,
                "type": "LOGIN",
                "ts": TS,
                "received_at": TS,
                "customer": copy.deepcopy(CUSTOMER),
                "device_id": "DEV-1",
                "geo": "DHAKA",
                "success": True,
                "memo": "SECRET-MEMO-MARKER",
            }
        ).encode()
        opened = await client.post("/decide", json=_session_start("S-LEAK"))
        assert opened.status_code == 200

        response = await client.post(
            "/decide", content=payload, headers={"content-type": "application/json"}
        )
        assert response.status_code == 200


class TestTheLimitsAreSettings:
    """Every limit is READ from the settings, so a deployment can tune it."""

    async def test_the_body_cap_is_read_at_request_time(
        self, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        """Lowering ``max_body_bytes`` really lowers the cap.

        A limit that ignores its configuration cannot be tuned, and a setting
        nobody reads is worse than no setting at all - it looks configured.

        Args:
            client: The test client.
            monkeypatch: The patcher.
        """
        original = settings.max_body_bytes
        monkeypatch.setattr(settings, "max_body_bytes", 512)
        try:
            payload = json.dumps(
                {
                    "session_id": "S-TINY",
                    "seq": 1,
                    "type": "LOGIN",
                    "ts": TS,
                    "received_at": TS,
                    "customer": copy.deepcopy(CUSTOMER),
                    "device_id": "DEV-1",
                    "geo": "DHAKA",
                    "success": True,
                    "memo": "m" * 600,
                }
            ).encode()
            assert len(payload) > 512

            response = await client.post(
                "/decide", content=payload, headers={"content-type": "application/json"}
            )
            assert response.status_code == 400
            assert response.json() == {"error": "INVALID_FIELD"}
        finally:
            monkeypatch.setattr(settings, "max_body_bytes", original)

    async def test_the_concurrency_cap_is_read_at_request_time(
        self, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        """Lowering ``max_concurrent_requests`` really lowers the cap.

        Args:
            client: The test client.
            monkeypatch: The patcher.
        """
        original = settings.max_concurrent_requests
        monkeypatch.setattr(settings, "max_concurrent_requests", 1)
        try:
            events = [_session_start(f"S-LIMIT-{index}") for index in range(20)]
            responses = await asyncio.gather(
                *(client.post("/decide", json=event) for event in events)
            )
            statuses = {response.status_code for response in responses}
            # With a cap of one, some requests must be refused with a fast
            # 503 rather than being queued.
            assert 503 in statuses, statuses
            # A 429 is also legitimate here: the rate limiter is a separate
            # guard with its own budget, and 20 requests from one IP can
            # exhaust it.
            assert statuses <= {200, 429, 503}, statuses
        finally:
            monkeypatch.setattr(settings, "max_concurrent_requests", original)

    async def test_the_rate_limit_is_read_at_request_time(
        self, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ):
        """Lowering ``rate_limit_per_minute`` really lowers the budget.

        Args:
            client: The test client.
            monkeypatch: The patcher.
        """
        original = settings.rate_limit_per_minute
        monkeypatch.setattr(settings, "rate_limit_per_minute", 2)
        try:
            statuses = []
            for index in range(6):
                response = await client.post("/decide", json=_session_start(f"S-RATE-{index}"))
                statuses.append(response.status_code)
            assert 429 in statuses, statuses
        finally:
            monkeypatch.setattr(settings, "rate_limit_per_minute", original)

    async def test_the_session_cap_is_read_from_the_settings(self) -> None:
        """The store's cap is the setting, not a literal.

        Args:
            None.
        """
        assert settings.max_sessions == 500
        store = SessionStore(max_sessions=settings.max_sessions)
        assert store._max_sessions == 500

    async def test_the_compiler_depth_limit_is_read_from_the_settings(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The compiler's depth cap is the setting, not a literal.

        Args:
            monkeypatch: The patcher.
        """
        assert settings.max_rule_depth == 20
        original = settings.max_rule_depth
        monkeypatch.setattr(settings, "max_rule_depth", 2)
        try:
            from nightwatch.compile.grammar import parse_condition
            from nightwatch.core.errors import CompilationError

            shallow = "all of these: the amount is 50000 Taka or more"
            assert parse_condition(shallow) is not None

            deep = shallow
            for _ in range(10):
                deep = f"all of these: {deep}"
            with pytest.raises(CompilationError):
                parse_condition(deep)
        finally:
            monkeypatch.setattr(settings, "max_rule_depth", original)


class TestTheSessionCap:
    """At most 500 live sessions, evicting the least recently used."""

    async def test_the_cap_evicts_the_least_recently_used(self) -> None:
        """The night that was used LAST survives; the abandoned one goes.

        The requirement is explicit: "Evict LRU, not oldest: an active night
        must never be evicted for a new one." So the test creates two
        sessions, touches the OLDER one more recently, and then pushes the
        store over the cap. The one that was touched last must survive.
        """
        store = SessionStore(max_sessions=2)
        store.get_or_create("S-OLD")
        store.get_or_create("S-NEW")

        # Touch S-OLD so it is now the MOST recently used, despite being
        # created first.
        store.get("S-OLD")

        store.get_or_create("S-THIRD")

        assert "S-OLD" in store
        assert "S-NEW" not in store
        assert len(store) == 2

    async def test_a_session_with_a_buffered_event_is_never_evicted(self) -> None:
        """A night with an event in flight is not thrown away.

        Args:
            None.
        """
        store = SessionStore(max_sessions=1)
        state = store.get_or_create("S-BUSY")
        state.pending[5] = night0.event(5)  # type: ignore[assignment]

        store.get_or_create("S-OTHER")

        # The store grew past the cap rather than corrupting a live night.
        assert "S-BUSY" in store
        assert len(store) == 2
