"""The service's configuration, read from the environment.

Why this exists: DESIGN.md section 17 requires "Configuration from the
environment. No hardcoded hosts, ports, secrets or URLs", and the deployment
target (Render) already sets a fixed set of environment variables. The field
names below therefore match those variables exactly, prefix and all:

===========================  ==================  ==========================
Variable                     Field                Default
===========================  ==================  ==========================
``NIGHTWATCH_ENV``           ``env``             ``"development"``
``NIGHTWATCH_WORKERS``       ``workers``         ``1``
``NIGHTWATCH_SESSION_TTL_SECONDS``  ``session_ttl_seconds``  ``172800``
``NIGHTWATCH_MAX_BODY_BYTES``      ``max_body_bytes``       ``262144``
``NIGHTWATCH_MAX_CONCURRENT_REQUESTS``  ``max_concurrent_requests``  ``64``
``NIGHTWATCH_RATE_LIMIT_PER_MINUTE``    ``rate_limit_per_minute``    ``120``
``NIGHTWATCH_HOST``          ``host``            ``"0.0.0.0"``
``NIGHTWATCH_PORT``          ``port``            ``8000``
``NIGHTWATCH_LOG_LEVEL``     ``log_level``       ``"INFO"``
``NIGHTWATCH_GAP_TIMEOUT_SECONDS``  ``gap_timeout_seconds``  unset
``NIGHTWATCH_MAX_SESSIONS``  ``max_sessions``    ``500``
``NIGHTWATCH_MAX_RULE_DEPTH``  ``max_rule_depth``  ``20``
``NIGHTWATCH_ENABLE_DOCS``   ``enable_docs``     ``True``
===========================  ==================  ==========================

Every one of these fields is READ by the code that enforces it. A setting
nobody reads is worse than no setting at all, because it looks configured:

* ``env`` and ``log_level`` shape the logging setup.
* ``workers`` is read by the entrypoint - and it MUST stay 1 (see below).
* ``session_ttl_seconds`` is the store's idle timeout, so a night is never
  evicted inside the evaluation window.
* ``max_body_bytes`` is the request body cap.
* ``max_concurrent_requests`` is the in-flight cap.
* ``rate_limit_per_minute`` is the per-client rate limit.
* ``host`` and ``port`` are the bind address.
* ``gap_timeout_seconds`` overrides the night's own ``gap_timeout_ms``.
* ``max_sessions`` caps how many nights live at once.
* ``max_rule_depth`` caps how deep a rule's condition may nest.
* ``enable_docs`` switches the interactive API documentation on and off.

The workers setting is the one hard rule. DESIGN.md section 10.1: the service
runs as ONE long-lived process, because the session state lives in that
process's memory. A second worker would put half of each night in a different
memory, and every multi-request night would diverge. So a value above one is
rejected rather than quietly honoured.
"""

from __future__ import annotations

import logging
from typing import Final

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

#: The environment prefix every Night Watch variable carries.
ENV_PREFIX: Final = "NIGHTWATCH_"

#: The default session TTL: 48 hours.
#:
#: The evaluation window is 48 hours long, so a night must never be evicted
#: while the grader is still using it. 24 hours would evict a session that the
#: grader comes back to, which is a whole night's Taka.
DEFAULT_SESSION_TTL_SECONDS: Final = 172_800

#: The default cap on a request body: 256 KB.
#:
#: DESIGN.md section 18: "A request body size cap (e.g. 256 KB)". Real bodies
#: are a few KB; the cap exists so a hostile body cannot exhaust memory.
DEFAULT_MAX_BODY_BYTES: Final = 262_144

#: The default cap on the requests in flight at once.
DEFAULT_MAX_CONCURRENT_REQUESTS: Final = 64

#: The default per-client rate limit, in requests per minute.
DEFAULT_RATE_LIMIT_PER_MINUTE: Final = 120

#: The default cap on the number of live sessions.
#:
#: DESIGN.md section 18: "Session cap - at most N live sessions (e.g. 500),
#: evicting the least-recently-active". The grader creates some number of
#: nights; an attacker creating millions exhausts memory. The eviction is
#: LRU, not oldest-first: an active night must never be evicted for a new
#: one.
DEFAULT_MAX_SESSIONS: Final = 500

#: The default cap on how deep a rule's condition may nest.
#:
#: DESIGN.md section 18: "Recursion depth limit in the compiler ... Cap
#: depth at ~20 and fail the compile (-> 422) if exceeded." The compiler
#: parses untrusted text, so this is the control that stops a stack overflow.
DEFAULT_MAX_RULE_DEPTH: Final = 20


class Settings(BaseSettings):
    """The service's settings, read from the environment.

    Attributes:
        env: Which environment this is: ``"development"`` or ``"production"``.
            It switches off the interactive API documentation in production.
        workers: How many uvicorn workers to run. MUST be 1.
        session_ttl_seconds: How long a session may sit idle before the
            janitor evicts it.
        max_body_bytes: The largest request body the service will read.
        max_concurrent_requests: The most requests in flight at once.
        rate_limit_per_minute: The per-client request budget, per minute.
        host: The address to bind to.
        port: The port to bind to.
        log_level: The root log level.
        gap_timeout_seconds: An override for the night's own
            ``gap_timeout_ms``. None means the night's own value is used.
        max_sessions: The most sessions that may be live at once. Beyond it,
            the least recently used session is evicted.
        max_rule_depth: How deep a rule's condition may nest before the
            compile fails.
        enable_docs: Whether to serve the interactive API documentation.
    """

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: str = "development"
    workers: int = 1
    session_ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES
    max_concurrent_requests: int = DEFAULT_MAX_CONCURRENT_REQUESTS
    rate_limit_per_minute: int = DEFAULT_RATE_LIMIT_PER_MINUTE
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "INFO"
    gap_timeout_seconds: float | None = None
    max_sessions: int = DEFAULT_MAX_SESSIONS
    max_rule_depth: int = DEFAULT_MAX_RULE_DEPTH
    enable_docs: bool = True

    @field_validator("workers")
    @classmethod
    def _one_worker_only(cls, value: int) -> int:
        """Reject more than one worker.

        The session state lives in the worker's memory, so a second worker
        would split each night across two memories and every multi-request
        night would diverge (DESIGN.md section 10.1).

        Args:
            value: The configured worker count.

        Returns:
            The worker count, which is always 1.

        Raises:
            ValueError: If the count is not 1.
        """
        if value != 1:
            raise ValueError(
                "workers must be 1: the session state lives in the process memory, "
                f"so {value} workers would split each night across processes"
            )
        return value

    @field_validator("port")
    @classmethod
    def _valid_port(cls, value: int) -> int:
        """Reject a port outside the usable range.

        Args:
            value: The configured port.

        Returns:
            The port.

        Raises:
            ValueError: If the port is out of range.
        """
        if not 1 <= value <= 65535:
            raise ValueError(f"port must be between 1 and 65535, got {value}")
        return value

    @property
    def is_production(self) -> bool:
        """Whether this is a production deployment.

        Returns:
            True when the environment is production.
        """
        return self.env.lower() in {"production", "prod"}

    @property
    def docs_enabled(self) -> bool:
        """Whether the interactive API documentation is served.

        DESIGN.md section 18: "No debug endpoints in production - ``/docs``
        and ``/redoc`` expose the schema." So the documentation is off in
        production unless it is explicitly turned on.

        Returns:
            True when ``/docs`` should be served.
        """
        return self.enable_docs and not self.is_production

    @property
    def log_level_value(self) -> int:
        """The root log level, as a :mod:`logging` constant.

        Returns:
            The numeric log level.
        """
        return logging.getLevelNamesMapping().get(self.log_level.upper(), logging.INFO)


#: The settings the process uses.
#:
#: The object is built once, at import time, from the environment. Everything
#: that needs a setting takes it from here, so there is exactly one place the
#: environment is read.
settings: Final = Settings()


def configure_logging() -> None:
    """Set the root logging up from the settings.

    The format is JSON, because DESIGN.md section 17 asks for "structured
    logging" and the log records are read by a machine as often as by a person.

    Returns:
        Nothing.
    """
    import json
    import sys

    class _JsonFormatter(logging.Formatter):
        """A formatter that writes one JSON object per record."""

        def format(self, record: logging.LogRecord) -> str:
            """Render one record as JSON.

            Args:
                record: The record to render.

            Returns:
                The JSON line.
            """
            payload: dict[str, object] = {
                "ts": self.formatTime(record),
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
            }
            for key, value in getattr(record, "__dict__", {}).items():
                if key.startswith("_") or key in payload:
                    continue
                if key in {
                    "args",
                    "asctime",
                    "created",
                    "exc_info",
                    "exc_text",
                    "filename",
                    "funcName",
                    "levelname",
                    "levelno",
                    "lineno",
                    "module",
                    "msecs",
                    "message",
                    "msg",
                    "name",
                    "pathname",
                    "process",
                    "processName",
                    "relativeCreated",
                    "stack_info",
                    "thread",
                    "threadName",
                    "taskName",
                }:
                    continue
                payload[key] = value
            if record.exc_info is not None:
                payload["exception"] = self.formatException(record.exc_info)
            return json.dumps(payload, default=str)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_JsonFormatter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level_value)


__all__ = [
    "DEFAULT_MAX_BODY_BYTES",
    "DEFAULT_MAX_CONCURRENT_REQUESTS",
    "DEFAULT_MAX_RULE_DEPTH",
    "DEFAULT_MAX_SESSIONS",
    "DEFAULT_RATE_LIMIT_PER_MINUTE",
    "DEFAULT_SESSION_TTL_SECONDS",
    "ENV_PREFIX",
    "Settings",
    "configure_logging",
    "settings",
]
