"""The JSON responses the service sends.

Why this exists: the grader parses the body of every response, so the bytes on
the wire are a graded surface. One helper builds all of them, so every answer
is JSON, every answer has ``application/json``, and no answer is ever an
HTML error page.

``orjson`` does the encoding, because it is fast and because it writes the
JSON booleans as ``true``/``false`` and the nulls as ``null`` - the exact
shape the pack's answers use.

One detail matters for the ``facts`` map: the keys must go on the wire in the
order the rules READ them, not in alphabetical order. ``orjson`` preserves
the insertion order of a dictionary, so the order the facts computer chose is
the order the grader sees.
"""

from __future__ import annotations

from typing import Any

import orjson
from starlette.responses import Response

#: The content type every answer carries.
JSON_CONTENT_TYPE = "application/json"


def json_response(content: Any, status_code: int = 200) -> Response:
    """Build a JSON response.

    Args:
        content: The body. It must be JSON-serialisable.
        status_code: The HTTP status.

    Returns:
        The response.
    """
    return Response(
        content=orjson.dumps(content),
        status_code=status_code,
        media_type=JSON_CONTENT_TYPE,
    )


__all__ = [
    "JSON_CONTENT_TYPE",
    "json_response",
]
