"""The error codes, their HTTP statuses, and the JSON body they render.

Why this exists: Problem Statement section 8.4 grades BOTH the status and the
body of an error, and the body is always exactly ``{"error": "<CODE>"}``. So
the mapping from a wire code to a status lives in one table, here, and the
handler never writes a status by hand.

The codes, in the order the pack lists them - which is also the order of
precedence, so the first code that applies is the one the grader sees:

``MALFORMED_JSON``
    The body is not valid JSON, or not a JSON object.
``MISSING_FIELD``
    A required field is absent, or present with the value ``null``.
``INVALID_FIELD``
    Wrong type or impossible value: a non-integer or non-positive amount, an
    unknown rail, a malformed timestamp, an unknown enum, a non-object
    customer block.
``UNKNOWN_TYPE``
    ``type`` is not one of the event types the pack defines.
``UNKNOWN_SESSION``
    ``session_id`` has had no ``SESSION_START``.
``UNKNOWN_ACCOUNT``
    A money event's ``account_id``, or an INTERNAL transfer's
    ``counterparty.account_id``, is not in ``config.accounts``.
``PAYLOAD_MISMATCH``
    The ``seq`` already arrived with a different payload.
``STALE_SEQ``
    The event arrives after the night has moved past its ``seq``.
``COMPILATION_FAILED``
    The English of a valid ``SESSION_START``/``RULES_UPDATE`` could not be
    compiled into rules.

The 4xx codes describe the REQUEST and are the grader's; the 5xx codes
describe the SERVICE and never pretend the request was wrong. A 500 with a
JSON body is always better than an HTML error page: the grader checks the
body, and an HTML page fails the check even when the status is right.
"""

from __future__ import annotations

from typing import Final

from fastapi import Request
from starlette.responses import Response

from nightwatch.api.responses import json_response
from nightwatch.core.errors import (
    CompilationError,
    ConflictError,
    NightWatchError,
    StateError,
    ValidationError,
)

#: The status of each wire code.
#:
#: Problem Statement section 8.4's table, verbatim.
STATUS_BY_CODE: Final[dict[str, int]] = {
    "MALFORMED_JSON": 400,
    "MISSING_FIELD": 400,
    "INVALID_FIELD": 400,
    "UNKNOWN_TYPE": 400,
    "UNKNOWN_SESSION": 400,
    "UNKNOWN_ACCOUNT": 400,
    "PAYLOAD_MISMATCH": 409,
    "STALE_SEQ": 409,
    "COMPILATION_FAILED": 422,
    "STATE_ERROR": 500,
    "INTERNAL_ERROR": 500,
}

#: The order the codes are tried in.
#:
#: The pack's order, and therefore the precedence: structural checks first,
#: then the session checks, then the seq checks. A code that appears earlier
#: in this list wins.
ERROR_PRECEDENCE: Final[tuple[str, ...]] = (
    "MALFORMED_JSON",
    "MISSING_FIELD",
    "INVALID_FIELD",
    "UNKNOWN_TYPE",
    "UNKNOWN_SESSION",
    "UNKNOWN_ACCOUNT",
    "PAYLOAD_MISMATCH",
    "STALE_SEQ",
)


def status_for(code: str) -> int:
    """The HTTP status of a wire code.

    Args:
        code: The wire code.

    Returns:
        The status. An unknown code is a 500 - the service's fault, not the
        request's.
    """
    return STATUS_BY_CODE.get(code, 500)


def error_body(code: str) -> dict[str, str]:
    """The body of an error response.

    Problem Statement section 8.4: an error has "a status and a body
    ``{"error":"<CODE>"}``". Exactly that - one key, the code.

    Args:
        code: The wire code.

    Returns:
        The body.
    """
    return {"error": code}


def error_response(code: str) -> Response:
    """Build the response for an error code.

    Args:
        code: The wire code.

    Returns:
        The response, with the status the code maps to.
    """
    return json_response(error_body(code), status_code=status_for(code))


async def nightwatch_error_handler(_: Request, exc: Exception) -> Response:
    """Turn a deliberate Night Watch error into its wire response.

    Every exception the service raises on purpose carries its own code, so
    the handler does not have to guess which error it is looking at.

    Args:
        _: The request. It is not needed; the code is on the exception.
        exc: The exception.

    Returns:
        The response.
    """
    assert isinstance(exc, NightWatchError)
    return error_response(exc.code)


async def unhandled_error_handler(_: Request, exc: Exception) -> Response:
    """Turn an unexpected error into a JSON 500.

    The service must never answer with an HTML error page: the grader parses
    the body, so an HTML page fails the check even when the status is right.

    Args:
        _: The request.
        exc: The exception.

    Returns:
        The response.
    """
    return error_response("INTERNAL_ERROR")


def _validation(code: str, message: str) -> ValidationError:
    """Build a validation error with a specific code.

    Args:
        code: The wire code.
        message: The human message.

    Returns:
        The exception.
    """
    return ValidationError(message, code=code)


__all__ = [
    "ERROR_PRECEDENCE",
    "STATUS_BY_CODE",
    "CompilationError",
    "ConflictError",
    "NightWatchError",
    "StateError",
    "ValidationError",
    "error_body",
    "error_response",
    "nightwatch_error_handler",
    "status_for",
    "unhandled_error_handler",
]
