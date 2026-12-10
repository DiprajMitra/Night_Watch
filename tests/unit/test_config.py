"""The settings, and the environment variables they come from.

Why this exists: DESIGN.md section 17 requires "Configuration from the
environment. No hardcoded hosts, ports, secrets or URLs", and the deployment
target already has its environment variables set. So the field names have to
match those variables exactly - a typo in one of them would silently fall
back to the default and the setting would never be read.

The tests also check the ONE rule that is not negotiable: ``workers`` must be
1. A second worker would put half of each night in a different process
memory, and every multi-request night would diverge (DESIGN.md section 10.1).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError as PydanticValidationError

from nightwatch.config import ENV_PREFIX, Settings


class TestEnvironmentVariableNames:
    """The field names match the deployment's variables exactly."""

    def test_the_prefix_is_the_one_the_deployment_uses(self):
        assert ENV_PREFIX == "NIGHTWATCH_"

    @pytest.mark.parametrize(
        ("field", "variable", "value"),
        [
            ("env", "NIGHTWATCH_ENV", "production"),
            ("session_ttl_seconds", "NIGHTWATCH_SESSION_TTL_SECONDS", "7"),
            ("max_body_bytes", "NIGHTWATCH_MAX_BODY_BYTES", "7"),
            ("max_concurrent_requests", "NIGHTWATCH_MAX_CONCURRENT_REQUESTS", "7"),
            ("rate_limit_per_minute", "NIGHTWATCH_RATE_LIMIT_PER_MINUTE", "7"),
            ("host", "NIGHTWATCH_HOST", "127.0.0.1"),
            ("port", "NIGHTWATCH_PORT", "7"),
            ("log_level", "NIGHTWATCH_LOG_LEVEL", "DEBUG"),
            ("gap_timeout_seconds", "NIGHTWATCH_GAP_TIMEOUT_SECONDS", "7"),
        ],
    )
    def test_the_field_is_read_from_its_variable(
        self, field: str, variable: str, value: str, monkeypatch
    ):
        monkeypatch.setenv(variable, value)
        settings = Settings()
        expected = value if field in {"env", "host", "log_level"} else int(value)
        assert getattr(settings, field) == expected

    def test_the_defaults_are_the_documented_ones(self, monkeypatch):
        for name in (
            "NIGHTWATCH_ENV",
            "NIGHTWATCH_WORKERS",
            "NIGHTWATCH_SESSION_TTL_SECONDS",
            "NIGHTWATCH_MAX_BODY_BYTES",
            "NIGHTWATCH_MAX_CONCURRENT_REQUESTS",
            "NIGHTWATCH_RATE_LIMIT_PER_MINUTE",
            "NIGHTWATCH_HOST",
            "NIGHTWATCH_PORT",
            "NIGHTWATCH_LOG_LEVEL",
            "NIGHTWATCH_GAP_TIMEOUT_SECONDS",
        ):
            monkeypatch.delenv(name, raising=False)
        settings = Settings()
        assert settings.env == "development"
        assert settings.workers == 1
        # The evaluation window is 48 hours, so the TTL must NOT be 24.
        assert settings.session_ttl_seconds == 172800
        assert settings.max_body_bytes == 262144
        assert settings.max_concurrent_requests == 64
        assert settings.rate_limit_per_minute == 120
        assert settings.host == "0.0.0.0"
        assert settings.port == 8000
        assert settings.log_level == "INFO"
        assert settings.gap_timeout_seconds is None


class TestOneWorker:
    """The service runs as ONE process."""

    def test_more_than_one_worker_is_rejected(self, monkeypatch):
        monkeypatch.setenv("NIGHTWATCH_WORKERS", "2")
        with pytest.raises(PydanticValidationError):
            Settings()

    def test_one_worker_is_accepted(self, monkeypatch):
        monkeypatch.setenv("NIGHTWATCH_WORKERS", "1")
        assert Settings().workers == 1


class TestProduction:
    """The production switch."""

    def test_production_is_recognised(self, monkeypatch):
        monkeypatch.setenv("NIGHTWATCH_ENV", "production")
        assert Settings().is_production is True

    def test_development_is_not_production(self, monkeypatch):
        monkeypatch.setenv("NIGHTWATCH_ENV", "development")
        assert Settings().is_production is False
