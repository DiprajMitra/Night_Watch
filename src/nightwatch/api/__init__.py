"""The HTTP layer of the Night Watch service.

Why this exists: DESIGN.md section 17 draws "the one real architectural line"
here - ``core/``, ``compile/`` and ``features/`` are pure functions over plain
data with no I/O and no framework imports, and this package is the only layer
that knows about HTTP.

The modules here are:

``schemas``
    The wire shape of an event, and how a request body becomes an
    :class:`~nightwatch.core.types.Event`.
``errors``
    The wire error codes, their HTTP statuses, and the JSON bodies they
    render.
``deps``
    The lifespan, the shared dispatcher, and the request guards.
``app``
    The FastAPI application: ``GET /health`` and ``POST /decide``.
"""

from __future__ import annotations

__all__: list[str] = []
