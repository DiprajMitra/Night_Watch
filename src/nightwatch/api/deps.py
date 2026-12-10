"""The application's lifespan, the shared dispatcher, and the request guards.

Why this exists: DESIGN.md section 17 draws "the one real architectural line"
at the API layer - ``core/``, ``compile/`` and ``features/`` are pure
functions over plain data, and ``api/`` is the only layer that knows about
HTTP. So everything HTTP-shaped lives here: the lifespan that builds and
tears down the state, the dispatcher the route calls, and the three guards
that keep a public service from being taken down by a flood.

The guards, from DESIGN.md section 18:

* a **body size cap** - a middleware checks ``Content-Length`` and the read
  itself is capped, so an unbounded body cannot exhaust memory;
* a **cap on the requests in flight** - beyond it the service answers 503
  immediately rather than queueing without limit;
* a **per-client rate limit** - generous enough for the grader's bursts
  (several nights at once from one IP) and tight enough to stop a flood.

The lifespan also starts the **janitor**: a background task that evicts the
sessions nobody is using any more. Problem Statement section 9: "If
SESSION_END is itself missing (the gap timeout fires), the session stays open
until the grader stops using it. We must not crash or leak memory across many
sessions."

A live session is NEVER dropped: the janitor skips any session that still
holds a buffered event, and the store's idle timeout is generous by default
(48 hours, the length of the evaluation window).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import timedelta

from fastapi import Request

from nightwatch.config import Settings, configure_logging, settings
from nightwatch.core.dispatch import NightDispatcher
from nightwatch.state.store import SessionStore

logger = logging.getLogger(__name__)

#: The dispatcher the application uses.
#:
#: One process, one dispatcher: the session state lives in that process's
#: memory (DESIGN.md section 10.1), so the dispatcher is built once, here,
#: and every request uses it.
dispatcher: NightDispatcher = NightDispatcher(
    SessionStore(max_sessions=settings.max_sessions),
    gap_timeout_seconds=settings.gap_timeout_seconds,
)


@dataclass(slots=True)
class _RateLimiter:
    """A per-client request budget, in requests per minute.

    The budget is a sliding window: each client keeps the timestamps of the
    requests it made in the last minute, and a request is refused when there
    are already too many of them.

    The grader sends several nights at once from one IP, so the budget has to
    be generous enough for a burst of ~30 - and the default of 120 per minute
    is. A flood is refused.

    Attributes:
        limit: How many requests a client may make in the window.
        window_seconds: The width of the sliding window, in seconds.
        _clients: The request timestamps of each client, by client key.
    """

    limit: int
    window_seconds: float = 60.0
    _clients: dict[str, deque[float]] = field(default_factory=dict)

    def allow(self, key: str) -> bool:
        """Whether a request from this client is within its budget.

        Args:
            key: The client's key - its IP address.

        Returns:
            True if the request may proceed.
        """
        now = time.monotonic()
        window = self._clients.get(key)
        if window is None:
            window = deque()
            self._clients[key] = window
        cutoff = now - self.window_seconds
        while window and window[0] < cutoff:
            window.popleft()
        if len(window) >= self.limit:
            return False
        window.append(now)
        return True

    def set_limit(self, limit: int) -> None:
        """Set the budget, from the settings, at request time.

        The limiter's own ``limit`` is read when the request is allowed, so
        the setting is what is actually enforced and a test can change it.

        Args:
            limit: The new budget, in requests per window.
        """
        self.limit = limit

    def forget(self, key: str) -> None:
        """Forget a client's budget.

        Args:
            key: The client's key.
        """
        self._clients.pop(key, None)


#: The rate limiter the application uses.
rate_limiter: _RateLimiter = _RateLimiter(limit=settings.rate_limit_per_minute)

#: The semaphore that caps the requests in flight.
in_flight: asyncio.Semaphore = asyncio.Semaphore(settings.max_concurrent_requests)

#: The lock that guards the in-flight counter.
#:
#: The counter is read by the middleware to decide whether a request may
#: start, and incremented and decremented around the request's life. The
#: counter lives outside the semaphore because the semaphore's capacity is
#: fixed at start-up, while the CAP is read from the settings at request
#: time - a test that lowers ``max_concurrent_requests`` must see the lower
#: cap take effect.
_in_flight_lock = threading.Lock()

#: How many requests are in flight RIGHT NOW.
_in_flight_count = 0


def in_flight_count() -> int:
    """How many requests are in flight right now.

    Returns:
        The number of requests currently being served.
    """
    global _in_flight_count
    with _in_flight_lock:
        return _in_flight_count


def enter_in_flight() -> None:
    """Count one more request as in flight.

    Returns:
        Nothing.
    """
    global _in_flight_count
    with _in_flight_lock:
        _in_flight_count += 1


def leave_in_flight() -> None:
    """Count one fewer request as in flight.

    Returns:
        Nothing.
    """
    global _in_flight_count
    with _in_flight_lock:
        _in_flight_count -= 1


def client_key(request: Request) -> str:
    """The key a request is rate limited by.

    The client address is the key. A proxy in front of the service is
    handled by trusting the first entry of ``X-Forwarded-For`` when it is
    present, because the service runs behind a proxy in the deployment.

    Args:
        request: The request.

    Returns:
        The client's key.
    """
    headers = request.headers
    forwarded = headers.get("x-forwarded-for")
    if forwarded:
        return str(forwarded.split(",")[0].strip())
    client = request.client
    if client is not None and client.host:
        return str(client.host)
    return "unknown"


async def start_janitor(store: SessionStore, interval_seconds: float) -> asyncio.Task[None]:
    """Start the background janitor.

    Args:
        store: The session store to sweep.
        interval_seconds: How long to sleep between sweeps.

    Returns:
        The task, so the caller can cancel it on shutdown.
    """
    return asyncio.create_task(store.janitor(interval=timedelta(seconds=interval_seconds)))


@contextlib.asynccontextmanager
async def lifespan(app: object) -> AsyncIterator[None]:
    """Build the service on startup and tear it down on shutdown.

    The janitor is started here and cancelled on the way out. The session
    store is NOT cleared on shutdown - the process is dying anyway, and the
    state is its memory.

    Args:
        app: The FastAPI application. It is not needed, but the lifespan
            protocol passes it.

    Yields:
        Nothing; the lifetime of the application.
    """
    store = dispatcher.store
    # The idle timeout is the session TTL: a session nobody has touched for
    # the length of the evaluation window is finished.
    store._idle_timeout = timedelta(seconds=settings.session_ttl_seconds)
    configure_logging()
    task = await start_janitor(store, interval_seconds=60.0)
    logger.info(
        "night watch started",
        extra={
            "env": settings.env,
            "session_ttl_seconds": settings.session_ttl_seconds,
            "max_body_bytes": settings.max_body_bytes,
            "max_concurrent_requests": settings.max_concurrent_requests,
            "rate_limit_per_minute": settings.rate_limit_per_minute,
        },
    )
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        logger.info("night watch stopped")


def build_settings(overrides: Settings | None = None) -> Settings:
    """The settings the application runs with.

    Args:
        overrides: The settings to use, or None for the process-wide ones.

    Returns:
        The settings.
    """
    return overrides if overrides is not None else settings


__all__ = [
    "build_settings",
    "client_key",
    "dispatcher",
    "enter_in_flight",
    "in_flight",
    "in_flight_count",
    "leave_in_flight",
    "lifespan",
    "rate_limiter",
    "start_janitor",
]
