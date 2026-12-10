"""The practice night, replayed through a REAL HTTP server.

Why this exists: every other test drives the application in-process, through
``httpx.ASGITransport``. That exercises the routes, the middleware and the
error handlers, but it never opens a socket: ASGITransport calls the ASGI
callable directly, so the server, the socket layer and the real network path
are never involved.

The grader talks to a running server over a socket, so the DONE-WHEN condition
for this task - "the Night 0 replay passes through the real HTTP server" -
needs a server that is really listening. So this module starts uvicorn on a
real port, sends the night's deliveries over real HTTP, and compares every
answer with the pack's.

This is the one test that would catch a defect the in-process tests cannot:
something that works under ASGI but not over a socket - a middleware ordering
that depends on the transport, a response that is streamed rather than sent,
a keep-alive problem, a body that is read twice.
"""

from __future__ import annotations

import asyncio
import socket
from typing import Any

import httpx
import pytest
import uvicorn

from nightwatch.api.app import create_app
from nightwatch.api.deps import dispatcher
from nightwatch.state.store import SessionStore
from tests.fixtures import night0

#: The stagger inside Night 0's out-of-order wave.
#:
#: Problem Statement section 6.2: "Stagger inside an out-of-order wave at
#: most 100 ms". The wave is sent as two requests a short while apart, so the
#: requests really do arrive one after the other.
WAVE_STAGGER_SECONDS = 0.02


def _free_port() -> int:
    """Find a port nothing is listening on.

    Returns:
        The port number.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture()
async def live_server() -> Any:
    """A real uvicorn server, listening on a real port.

    Yields:
        The base URL of the server.
    """
    dispatcher.store = SessionStore()
    dispatcher._runtimes.clear()

    port = _free_port()
    config = uvicorn.Config(
        create_app(),
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)

    task = asyncio.create_task(server.serve())
    try:
        # Wait for the server to be really listening, rather than assuming it
        # is: a request sent too early would fail with a connection error and
        # the test would be flaky for a reason that has nothing to do with the
        # service.
        for _ in range(200):
            if server.started:
                break
            await asyncio.sleep(0.02)
        else:  # pragma: no cover - the server always starts in practice
            raise RuntimeError("the test server did not start")

        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


class TestLiveServer:
    """The practice night, over a real socket."""

    async def test_the_health_check_answers_over_a_socket(self, live_server: str):
        async with httpx.AsyncClient(base_url=live_server) as client:
            response = await client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    async def test_the_wave_order_replay_matches_the_pack(self, live_server: str):
        """The grader's order: the seqs arrive as ``1, 2, 5, 6, 7, 4, 3``.

        The seqs 5, 6 and 7 arrive while the night is still waiting for seq 3,
        so they have to be buffered and answered later - and seq 6's answer has
        to see the late SIM_SWAP (seq 4) and the late failed LOGIN (seq 3) in
        the history, which is what the pack's expected facts prove.

        The requests are sent CONCURRENTLY, because a request that is sent and
        waited for would never exercise the buffering at all.

        Args:
            live_server: The base URL of the running server.
        """
        order = night0.delivery_order()
        wave = {seq for seq in order if seq in (3, 4)}

        async with httpx.AsyncClient(base_url=live_server, timeout=10.0) as client:
            tasks: dict[int, asyncio.Task[httpx.Response]] = {}
            for seq in order:
                tasks[seq] = asyncio.create_task(client.post("/decide", json=night0.event(seq)))
                if seq in wave:
                    await asyncio.sleep(WAVE_STAGGER_SECONDS)

            for seq, task in tasks.items():
                response = await task
                assert response.status_code == night0.expected_status(seq), f"seq {seq}"
                assert response.json() == night0.expected_response(seq), f"seq {seq}"

    async def test_the_seq_order_replay_gives_the_same_answers(self, live_server: str):
        """The same night, delivered in seq order, answers the same.

        Args:
            live_server: The base URL of the running server.
        """
        async with httpx.AsyncClient(base_url=live_server, timeout=10.0) as client:
            for seq in sorted(night0.by_seq()):
                response = await client.post("/decide", json=night0.event(seq))
                assert response.status_code == night0.expected_status(seq), f"seq {seq}"
                assert response.json() == night0.expected_response(seq), f"seq {seq}"

    async def test_a_malformed_body_is_answered_with_json_over_a_socket(self, live_server: str):
        """The error body must be JSON over a socket too, not an HTML page.

        Args:
            live_server: The base URL of the running server.
        """
        async with httpx.AsyncClient(base_url=live_server) as client:
            response = await client.post(
                "/decide",
                content=b"{not json",
                headers={"content-type": "application/json"},
            )
        assert response.status_code == 400
        assert response.json() == {"error": "MALFORMED_JSON"}
