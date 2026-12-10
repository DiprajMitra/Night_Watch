"""The uvicorn entrypoint.

Why this exists: the service runs as ONE long-lived process. DESIGN.md
section 10.1 is emphatic about it: "Single-process deployment, in-memory
state, per-session ``asyncio`` locks. This is a hard requirement, not a
preference." A second worker would put half of each night in a different
process memory, and every multi-request night would diverge.

So this module starts uvicorn with exactly one worker, on the host and port
the environment gives it.
"""

from __future__ import annotations

import uvicorn

from nightwatch.api.app import app
from nightwatch.config import configure_logging, settings


def main() -> None:
    """Start the server.

    The worker count is the setting's, and the setting only accepts 1 - the
    validator rejects anything else before the server ever starts - because
    the session state lives in this process's memory.

    Returns:
        Nothing.
    """
    configure_logging()
    uvicorn.run(
        "nightwatch.api.app:app",
        host=settings.host,
        port=settings.port,
        workers=settings.workers,
        log_level=settings.log_level.lower(),
        access_log=False,
    )


if __name__ == "__main__":
    main()


__all__ = [
    "app",
    "main",
]
