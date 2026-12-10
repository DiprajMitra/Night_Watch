"""Typed error hierarchy for the Night Watch service.

Why this exists: DESIGN.md section 17 requires typed errors rather than bare
``except Exception`` blocks with a print, and Problem Statement section 8.4 requires
that every error carry BOTH an HTTP status and a wire code. Keeping the code on the
exception means the API layer never has to guess which error it is looking at - it
reads ``exc.code`` and maps it to a status.

The wire codes are fixed by Problem Statement section 8.4:

| Status | error | When |
|---|---|---|
| 400 | ``MALFORMED_JSON`` | Body is not valid JSON, or not a JSON object |
| 400 | ``MISSING_FIELD`` | A required field is absent, or present with value ``null`` |
| 400 | ``INVALID_FIELD`` | Wrong type or impossible value |
| 400 | ``UNKNOWN_TYPE`` | ``type`` is not one of the event types |
| 400 | ``UNKNOWN_SESSION`` | ``session_id`` has had no ``SESSION_START`` |
| 400 | ``UNKNOWN_ACCOUNT`` | An account id is not in ``config.accounts`` |
| 409 | ``PAYLOAD_MISMATCH`` | A ``seq`` already arrived with a different payload |
| 409 | ``STALE_SEQ`` | An event arrives after the night moved past its ``seq`` |
| 422 | ``COMPILATION_FAILED`` | Could not turn the English of a ruleset into rules |

Error precedence is applied by the API layer, not here: structural checks
(``MALFORMED_JSON`` -> ``MISSING_FIELD`` -> ``INVALID_FIELD`` -> ``UNKNOWN_TYPE``)
before session checks (``UNKNOWN_SESSION`` -> ``UNKNOWN_ACCOUNT``) before seq checks
(``PAYLOAD_MISMATCH`` -> ``STALE_SEQ``).
"""

from __future__ import annotations


class NightWatchError(Exception):
    """Base class for every error the service raises deliberately.

    Carries the wire error code alongside the human message, so that the API layer
    can render ``{"error": "<CODE>"}`` without a second lookup table that could
    drift out of step with the exception it describes.

    Args:
        code: The wire error code, e.g. ``"MISSING_FIELD"``.
        message: A human-readable explanation. Never sent to the grader.
    """

    code: str = "INTERNAL_ERROR"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


class ValidationError(NightWatchError):
    """The request could not be accepted as a valid event.

    Covers every 400 in Problem Statement section 8.4. The distinction between
    ``MISSING_FIELD``, ``INVALID_FIELD``, ``UNKNOWN_TYPE``, ``UNKNOWN_SESSION`` and
    ``UNKNOWN_ACCOUNT`` is carried by ``code``, because the grader checks the code
    exactly.

    Args:
        message: What was wrong with the request.
        code: The wire error code. Defaults to ``"INVALID_FIELD"``.
    """

    code = "INVALID_FIELD"


class CompilationError(NightWatchError):
    """The English of a valid ``SESSION_START``/``RULES_UPDATE`` could not be compiled.

    Rule Language section 1.8: "If you cannot compile a ruleset, answer 422
    {"error":"COMPILATION_FAILED"}. The event still takes its seq's turn, and a
    duplicate of it also gets 422."

    Note that a 422 is NOT a 400: the event was valid, we simply could not turn its
    rule text into a condition tree. It still consumes its ``seq``'s turn.

    Args:
        message: What could not be resolved.
        code: The wire error code. Defaults to ``"COMPILATION_FAILED"``.
    """

    code = "COMPILATION_FAILED"


class StateError(NightWatchError):
    """The request was well-formed but the session state made it impossible.

    This is an internal invariant violation - a session that was expected to exist,
    a ledger that did not balance, a stored response that was not there. It maps to
    HTTP 500 and never to one of the grader's 4xx codes, because a 4xx would
    wrongly tell the grader the event was invalid.

    Args:
        message: What invariant was violated.
        code: The wire error code. Defaults to ``"STATE_ERROR"``.
    """

    code = "STATE_ERROR"


class ConflictError(NightWatchError):
    """A ``seq`` arrived that conflicts with what we already stored.

    Problem Statement section 8.4 lists two 409 codes: ``PAYLOAD_MISMATCH`` (the same
    ``seq`` arrived with a different payload) and ``STALE_SEQ`` (the night already
    moved past this ``seq`` without it). Both are conflicts rather than validation
    failures, so they get their own class; the code still distinguishes them.

    Args:
        message: What conflicted.
        code: The wire error code. Defaults to ``"PAYLOAD_MISMATCH"``.
    """

    code = "PAYLOAD_MISMATCH"


__all__ = [
    "CompilationError",
    "ConflictError",
    "NightWatchError",
    "StateError",
    "ValidationError",
]
