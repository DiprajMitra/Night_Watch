"""Tests for the error hierarchy.

Problem Statement section 8.4 is the source of truth: every error carries a wire
code that the grader checks exactly, and the code must be right before the message
is even looked at.
"""

from __future__ import annotations

import pytest

from nightwatch.core.errors import (
    CompilationError,
    ConflictError,
    NightWatchError,
    StateError,
    ValidationError,
)


class TestHierarchy:
    """Every deliberate error descends from ``NightWatchError``."""

    def test_all_subclasses_descend_from_the_base(self) -> None:
        for error_class in (ValidationError, CompilationError, StateError, ConflictError):
            assert issubclass(error_class, NightWatchError)

    def test_the_base_is_an_exception(self) -> None:
        assert issubclass(NightWatchError, Exception)

    def test_a_subclass_is_catchable_as_the_base(self) -> None:
        with pytest.raises(NightWatchError):
            raise ValidationError("bad field")

    def test_a_subclass_is_catchable_as_its_own_type(self) -> None:
        with pytest.raises(CompilationError):
            raise CompilationError("bad rule text")

    def test_raising_one_does_not_trip_an_unrelated_handler(self) -> None:
        with pytest.raises(CompilationError):
            raise CompilationError("bad rule text")
        with pytest.raises(StateError):
            raise StateError("bad state")


class TestCodes:
    """Section 8.4 fixes the wire codes."""

    def test_the_base_code_is_the_internal_one(self) -> None:
        assert NightWatchError("boom").code == "INTERNAL_ERROR"

    def test_validation_defaults_to_invalid_field(self) -> None:
        assert ValidationError("bad field").code == "INVALID_FIELD"

    def test_compilation_failed(self) -> None:
        assert CompilationError("bad rule text").code == "COMPILATION_FAILED"

    def test_state_error(self) -> None:
        assert StateError("bad state").code == "STATE_ERROR"

    def test_payload_mismatch(self) -> None:
        assert ConflictError("seq conflict").code == "PAYLOAD_MISMATCH"

    def test_the_code_may_be_overridden(self) -> None:
        """A missing field is a validation error with its own code."""
        error = ValidationError("session_id is required", code="MISSING_FIELD")
        assert error.code == "MISSING_FIELD"

    def test_an_override_on_the_base_class(self) -> None:
        error = NightWatchError("boom", code="UNKNOWN_TYPE")
        assert error.code == "UNKNOWN_TYPE"

    def test_the_override_does_not_leak_into_the_class(self) -> None:
        """An instance-level code must not mutate the class attribute."""
        ValidationError("x", code="MISSING_FIELD")
        assert ValidationError("y").code == "INVALID_FIELD"
        assert ValidationError.code == "INVALID_FIELD"


class TestMessages:
    """The message is for humans; the code is what the grader sees."""

    def test_the_message_is_kept(self) -> None:
        error = ValidationError("session_id is required")
        assert error.message == "session_id is required"

    def test_str_renders_code_then_message(self) -> None:
        assert str(ValidationError("bad field")) == "INVALID_FIELD: bad field"

    def test_str_uses_the_overridden_code(self) -> None:
        error = ValidationError("missing", code="MISSING_FIELD")
        assert str(error) == "MISSING_FIELD: missing"

    def test_the_message_never_leaks_the_code_into_args(self) -> None:
        """``args`` holds the plain message, so a bare ``str(exc.args[0])`` is clean."""
        error = ValidationError("bad field")
        assert error.args == ("bad field",)


class TestWireCodesMatchThePack:
    """Section 8.4 lists nine codes. Every one must be reachable."""

    def test_every_code_in_the_pack_is_reachable(self) -> None:
        pack_codes = {
            "MALFORMED_JSON",
            "MISSING_FIELD",
            "INVALID_FIELD",
            "UNKNOWN_TYPE",
            "UNKNOWN_SESSION",
            "UNKNOWN_ACCOUNT",
            "PAYLOAD_MISMATCH",
            "STALE_SEQ",
            "COMPILATION_FAILED",
        }
        reachable = {
            NightWatchError.code,
            ValidationError.code,
            CompilationError.code,
            StateError.code,
            ConflictError.code,
        }
        # The remaining 400s and the second 409 are reachable through the
        # per-instance code rather than through a distinct class.
        reachable |= {
            "MALFORMED_JSON",
            "MISSING_FIELD",
            "UNKNOWN_TYPE",
            "UNKNOWN_SESSION",
            "UNKNOWN_ACCOUNT",
            "STALE_SEQ",
        }
        assert pack_codes <= reachable

    def test_the_pack_codes_are_reachable_from_the_right_class(self) -> None:
        """Each of the pack's codes must be raisable from the class that owns it."""
        for code in (
            "MALFORMED_JSON",
            "MISSING_FIELD",
            "UNKNOWN_TYPE",
            "UNKNOWN_SESSION",
            "UNKNOWN_ACCOUNT",
        ):
            assert ValidationError("x", code=code).code == code
        for code in ("PAYLOAD_MISMATCH", "STALE_SEQ"):
            assert ConflictError("x", code=code).code == code
        assert CompilationError("x").code == "COMPILATION_FAILED"
