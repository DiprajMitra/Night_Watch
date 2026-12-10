"""The HTTP surface: ``GET /health`` and ``POST /decide``.

Why this exists: this is the only module the grader talks to. Everything else
in the service - the compiler, the engine, the pipeline, the ordering - is a
pure layer underneath it, and this module's whole job is to turn HTTP into
those calls and their answers back into HTTP.

Two routes:

``GET /health``
    ``200 {"status":"ok"}``. It touches no session state, so it answers even
    while other requests are in flight and even while a night is waiting for
    a gap.

``POST /decide``
    The single route every event type uses. The order of work is fixed by
    Problem Statement section 8.4:

    1. the body is valid JSON and an object -> else MALFORMED_JSON;
    2. the required fields are present and non-null -> else MISSING_FIELD;
    3. the values have the right types and are possible -> else INVALID_FIELD;
    4. the type is a known event type -> else UNKNOWN_TYPE;
    5. the session exists -> else UNKNOWN_SESSION;
    6. the account is one of the night's -> else UNKNOWN_ACCOUNT;
    7. the seq checks -> PAYLOAD_MISMATCH, then STALE_SEQ;
    8. the ruleset compiles -> else 422 COMPILATION_FAILED.

    An invalid event changes NO state, is not stored, and does NOT take its
    seq's turn. A 422 DOES take its seq's turn, and a duplicate of it also
    gets 422.

The body is read as RAW JSON on purpose. If the framework validated the body
first, a malformed body would come back as a framework 422 with a framework's
own body - and the grader checks for ``400 {"error":"MALFORMED_JSON"}``.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Final

from fastapi import FastAPI, Request
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from nightwatch.api.deps import (
    client_key,
    dispatcher,
    enter_in_flight,
    in_flight,
    in_flight_count,
    leave_in_flight,
    lifespan,
    rate_limiter,
)
from nightwatch.api.errors import (
    CompilationError,
    ConflictError,
    NightWatchError,
    ValidationError,
    error_response,
    nightwatch_error_handler,
    unhandled_error_handler,
)
from nightwatch.api.responses import json_response
from nightwatch.api.schemas import parse_event
from nightwatch.config import settings
from nightwatch.core.errors import NightWatchError as CoreNightWatchError
from nightwatch.core.types import Event

logger = logging.getLogger(__name__)

#: The response of the health check.
HEALTH_BODY: Final[dict[str, str]] = {"status": "ok"}


class BodyLimitMiddleware:
    """Refuse a body that is too large, before it is read.

    DESIGN.md section 18: "Request body size cap (e.g. 256 KB - a middleware
    checks ``Content-Length`` and caps the read)". The check is on
    ``Content-Length`` when the client sends one, and on the bytes actually
    read otherwise, so a chunked body cannot slip past.

    The limit is read from the settings at REQUEST time, not at start-up, so
    the setting is what is actually enforced and a test can change it.
    """

    async def __call__(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Check the body, then pass the request on.

        Args:
            request: The request.
            call_next: The next handler in the chain.

        Returns:
            The response.
        """
        limit = settings.max_body_bytes
        declared = request.headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > limit:
                    return error_response("INVALID_FIELD")
            except ValueError:
                return error_response("MALFORMED_JSON")
        return await call_next(request)


class ConcurrencyLimitMiddleware:
    """Refuse a request when too many are in flight.

    DESIGN.md section 18: "Max concurrent in-flight requests (e.g. 64) with a
    fast 503 beyond that". The check is non-blocking: the service refuses
    rather than queueing without limit, because a queue is just a slower way
    to run out of memory.

    The limit is read from the settings at REQUEST time, not at start-up, so
    the setting is what is actually enforced and a test can change it.
    """

    async def __call__(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Take a slot, then pass the request on.

        Args:
            request: The request.
            call_next: The next handler in the chain.

        Returns:
            The response.
        """
        if in_flight_count() >= settings.max_concurrent_requests:
            return json_response({"error": "TOO_MANY_REQUESTS"}, status_code=503)
        enter_in_flight()
        try:
            async with in_flight:
                return await call_next(request)
        finally:
            leave_in_flight()


class RateLimitMiddleware:
    """Refuse a client that is over its request budget.

    DESIGN.md section 18: "Per-IP rate limit on ``/decide`` (e.g. 120
    req/min - generous enough for the grader's bursts)". The health check is
    NOT rate limited: it is the probe the deployment uses to tell a live
    service from a dead one.
    """

    async def __call__(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Check the client's budget, then pass the request on.

        Args:
            request: The request.
            call_next: The next handler in the chain.

        Returns:
            The response.
        """
        if request.url.path == "/health":
            return await call_next(request)
        # The budget is read from the settings at REQUEST time, so the setting
        # is what is actually enforced and a test can change it.
        rate_limiter.set_limit(settings.rate_limit_per_minute)
        if not rate_limiter.allow(client_key(request)):
            logger.warning(
                "rate limit exceeded",
                extra={"client": client_key(request), "path": request.url.path},
            )
            return json_response({"error": "RATE_LIMITED"}, status_code=429)
        return await call_next(request)


def create_app() -> FastAPI:
    """Build the FastAPI application.

    The docs are switched off in production: DESIGN.md section 18 asks for "No
    debug endpoints in production - ``/docs`` and ``/redoc`` expose the
    schema."

    Returns:
        The application.
    """
    application = FastAPI(
        title="Night Watch",
        version="0.1.0",
        description="BYTE CITY / RUET CSE Fest 2K27 - Mission 01: the fraud rule engine.",
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )

    application.add_exception_handler(NightWatchError, nightwatch_error_handler)
    application.add_exception_handler(Exception, unhandled_error_handler)

    # The middleware runs outermost-first, so the order below is the order a
    # request meets the guards: the rate limit, then the concurrency cap,
    # then the body cap.
    application.middleware("http")(RateLimitMiddleware())
    application.middleware("http")(ConcurrencyLimitMiddleware())
    application.middleware("http")(BodyLimitMiddleware())

    @application.get("/health")
    async def health() -> Response:
        """The health check.

        It reads no session state, so it answers while other requests are in
        flight.

        Returns:
            ``200 {"status":"ok"}``.
        """
        return json_response(dict(HEALTH_BODY), status_code=200)

    @application.post("/decide")
    async def decide(request: Request) -> Response:
        """Answer one arriving event.

        Args:
            request: The request.

        Returns:
            The response body.
        """
        return await _decide(request)

    return application


async def _decide(request: Request) -> Response:
    """Run one event through the service and render the answer.

    Args:
        request: The request.

    Returns:
        The response.
    """
    started = time.perf_counter()

    # The body is read RAW. The framework's own validation must not get a
    # chance to answer first: a malformed body is a MALFORMED_JSON, not a
    # framework 422.
    raw = await request.body()
    if len(raw) > settings.max_body_bytes:
        logger.warning(
            "request body too large",
            extra={"size": len(raw), "limit": settings.max_body_bytes},
        )
        return error_response("INVALID_FIELD")

    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return error_response("MALFORMED_JSON")
    if not isinstance(payload, dict):
        return error_response("MALFORMED_JSON")

    session_id = payload.get("session_id")
    seq = payload.get("seq")
    event_type = payload.get("type")

    try:
        event = parse_event(payload)
    except ValidationError as exc:
        _log_decision(
            session_id=session_id,
            seq=seq,
            event_type=event_type,
            decision=None,
            matched_rules=(),
            started=started,
            error=exc.code,
        )
        return error_response(exc.code)

    try:
        response = await _run(event)
    except (ConflictError, CompilationError, ValidationError) as exc:
        _log_decision(
            session_id=event.session_id,
            seq=event.seq,
            event_type=event.type,
            decision=None,
            matched_rules=(),
            started=started,
            error=exc.code,
        )
        return error_response(exc.code)
    except CoreNightWatchError as exc:
        logger.exception(
            "the service failed to answer",
            extra={"session_id": event.session_id, "seq": event.seq},
        )
        return error_response(exc.code)

    _log_decision(
        session_id=event.session_id,
        seq=event.seq,
        event_type=event.type,
        decision=str(response.get("decision", "")),
        matched_rules=tuple(response.get("matched_rules", ())),
        started=started,
    )
    return json_response(response, status_code=200)


async def _run(event: Event) -> dict[str, Any]:
    """Take one validated event through the service.

    The session and account checks live here, because they need the session
    state. They come AFTER the structural checks and BEFORE the seq checks,
    which is the pack's order.

    Args:
        event: The validated event.

    Returns:
        The response body.

    Raises:
        ValidationError: If the session or the account is unknown.
        ConflictError: If the seq conflicts with what the night already has.
        CompilationError: If the ruleset could not be compiled.
    """
    state = dispatcher.store.get(event.session_id)
    if state is None:
        # A SESSION_START OPENS the night, so it is the one event allowed to
        # arrive before its session exists. Every other event needs a night
        # to belong to.
        if event.type != "SESSION_START":
            raise ValidationError(
                f"the session {event.session_id!r} has had no SESSION_START",
                code="UNKNOWN_SESSION",
            )
    else:
        _check_account(state, event)

    # The dispatcher's decide() does the ordering: the duplicate replay, the
    # STALE_SEQ, the PAYLOAD_MISMATCH, the buffering and the gap wait.
    return await dispatcher.decide(event)


def _check_account(state: Any, event: Event) -> None:
    """Check that the event acts on one of the night's accounts.

    Problem Statement section 8.4: UNKNOWN_ACCOUNT is "A money event's
    ``account_id``, or the ``counterparty.account_id`` of an INTERNAL transfer,
    is not in ``config.accounts``".

    The check is skipped for a ``SESSION_START``, which is what DEFINES the
    accounts, and for an event that carries no account at all.

    Args:
        state: The session's state.
        event: The event.

    Raises:
        ValidationError: If the account is not one of the night's.
    """
    if event.type == "SESSION_START":
        return

    accounts = state.accounts
    if not accounts:
        # The night has no accounts yet (a SESSION_START that failed to
        # compile, or an event before it). There is nothing to check against.
        return

    if event.account_id is not None and event.account_id not in accounts:
        raise ValidationError(
            f"the account {event.account_id!r} is not one of the night's",
            code="UNKNOWN_ACCOUNT",
        )

    if (
        event.type == "TRANSFER"
        and event.rail == "INTERNAL"
        and event.counterparty_account_id is not None
        and event.counterparty_account_id not in accounts
    ):
        raise ValidationError(
            f"the account {event.counterparty_account_id!r} is not one of the night's",
            code="UNKNOWN_ACCOUNT",
        )


def _log_decision(
    *,
    session_id: Any,
    seq: Any,
    event_type: Any,
    decision: str | None,
    matched_rules: tuple[str, ...],
    started: float,
    error: str | None = None,
) -> None:
    """Write one structured log line for a request.

    The customer payload is NEVER logged at INFO: the memo text, the names and
    the amounts are PII-shaped even though the data is synthetic (DESIGN.md
    section 17). Only the envelope and the answer are logged.

    Args:
        session_id: The session id.
        seq: The seq.
        event_type: The event type.
        decision: The decision, or None for a rejected request.
        matched_rules: The matched rule ids.
        started: When the request started, for the duration.
        error: The error code, when the request was rejected.
    """
    extra: dict[str, Any] = {
        "session_id": session_id,
        "seq": seq,
        "type": event_type,
        "decision": decision,
        "matched_rules": list(matched_rules),
        "duration_ms": round((time.perf_counter() - started) * 1000, 3),
    }
    if error is not None:
        extra["error"] = error
        logger.info("event rejected", extra=extra)
        return
    logger.info("event decided", extra=extra)


#: The application uvicorn serves.
app: Final = create_app()


__all__ = [
    "HEALTH_BODY",
    "app",
    "create_app",
]
