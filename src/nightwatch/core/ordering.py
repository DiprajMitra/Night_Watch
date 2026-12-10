"""Deciding what to do with an event that has just arrived.

Why this exists: Problem Statement section 6 says "The events of a night may
not reach you in the order they happened" and "The same event may reach you
more than once". Section 11 scores "Out-of-order handling" (12 marks) and
"Idempotency" (9 marks) on exactly this. Three rules from section 8.4 decide
the fate of every arriving event:

* A ``seq`` that already has a stored answer and arrives with the SAME
  payload is an **idempotent replay**: the stored response is returned
  verbatim and no money moves.
* A ``seq`` that already has a stored answer and arrives with a DIFFERENT
  payload is a **PAYLOAD_MISMATCH** (409).
* A ``seq`` that is behind ``next_expected_seq`` and was never processed is a
  **STALE_SEQ** (409) - the night has already moved past it.

And an event whose ``seq`` is ahead of ``next_expected_seq`` is **buffered**
until the gap in front of it is filled, so that the history is always in seq
order (Rule Language section 1.6).

The gap wait is the subtle part. Problem Statement section 6.2 gives a gap
timeout of 1500 ms, and section 8.4 gives a per-request timeout of 8 s. The
wait must:

* not block the event loop, so that OTHER sessions keep working;
* not hold the session's lock, because the late event that fills the gap
  needs that same lock to get in - holding it would deadlock the night.

So the wait happens OUTSIDE the lock, on an ``asyncio.Event`` that the
arrival path sets. When the wait expires, the missing seq is **skipped**:
``next_expected_seq`` moves past it and the night continues. The skipped event
never enters the history, and if it arrives later it is a STALE_SEQ - never a
second chance.

Everything here is a pure function of the session state and the event, apart
from the wait, which is the one place this module touches the event loop.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Any, Final

from nightwatch.core.errors import CompilationError, ConflictError, StateError
from nightwatch.core.types import Event
from nightwatch.state.session import SessionState

logger = logging.getLogger(__name__)

#: The envelope fields that are part of an event's identity.
#:
#: Problem Statement section 7.2: "seq - The event's identity and its place
#: in the night." and "received_at - When the bank's server received it.
#: Never earlier than ts, but delayed by the network by different amounts, so
#: it has no order."
_ENVELOPE_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "session_id",
        "seq",
        "type",
        "ts",
        "received_at",
        "customer",
        "account_id",
        "amount",
        "memo",
        "device_id",
        "old_device_id",
        "new_device_id",
        "geo",
        "rail",
        "card_id",
        "agent_id",
        "merchant",
        "beneficiary",
        "counterparty",
        "entry_mode",
        "biller_category",
        "source",
        "source_country",
        "success",
        "method",
        "ref_seq",
        "verdict",
        "config",
        "rules",
    }
)

#: The fields excluded from the canonical hash.
#:
#: ``received_at`` is excluded because "it has no order" and the network may
#: vary it between two deliveries of the same event. Every other field that
#: is NOT in the pack's list of fields is excluded too, because section 7.2
#: says "Fields that are not listed in this document may appear on any event.
#: Ignore them." An extra field must not make a duplicate look like a
#: mismatch.
_HASH_EXCLUDED_FIELDS: Final[frozenset[str]] = frozenset({"received_at"})


@dataclass(frozen=True, slots=True)
class Arrival:
    """What the ordering layer decided about one arriving event.

    Attributes:
        kind: What happened. One of ``"process"``, ``"replay"``,
            ``"buffer"``, ``"stale"`` or ``"mismatch"``.
        event: The event, for ``"process"``, ``"buffer"`` and ``"replay"``.
        stored_response: The stored answer, for ``"replay"``.
    """

    kind: str
    event: Event | None = None
    stored_response: dict[str, Any] | None = None

    @property
    def is_process(self) -> bool:
        """Whether this event must now be processed.

        Returns:
            True for a ``"process"`` arrival.
        """
        return self.kind == "process"

    @property
    def is_replay(self) -> bool:
        """Whether this event is a duplicate of one already processed.

        Returns:
            True for a ``"replay"`` arrival.
        """
        return self.kind == "replay"


def canonical_payload(event: Event) -> dict[str, Any]:
    """The canonical form of an event's payload, for hashing.

    The canonical form is the event's own fields, minus ``received_at`` and
    minus any field the pack does not define. Two deliveries of the same event
    have the same canonical form even if the network added a field or shifted
    the arrival time.

    Args:
        event: The event.

    Returns:
        A JSON-serialisable dictionary.
    """
    raw = event.to_json()
    return {
        key: value
        for key, value in raw.items()
        if key not in _HASH_EXCLUDED_FIELDS and key in _ENVELOPE_FIELDS
    }


def payload_hash(event: Event) -> str:
    """The canonical hash of an event's payload.

    Two deliveries of the same event hash the same; a changed amount, a
    changed counterparty or a changed type hash differently. That is the whole
    of ``PAYLOAD_MISMATCH``: "A seq you already have arrives with a different
    payload." (section 8.4)

    The hash is taken over a canonical JSON encoding with sorted keys, so it
    does not depend on the order the fields happened to arrive in.

    Args:
        event: The event.

    Returns:
        The hex digest.
    """
    encoded = json.dumps(
        canonical_payload(event), sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def classify(state: SessionState, event: Event) -> Arrival:
    """Decide what an arriving event means, without changing any state.

    The three checks, in the order section 8.4 lists them:

    1. The seq has a stored answer. Same payload -> an idempotent replay;
       different payload -> ``PAYLOAD_MISMATCH``.
    2. The seq is behind ``next_expected_seq`` and was never processed ->
       ``STALE_SEQ``.
    3. The seq is ahead of ``next_expected_seq`` -> it is buffered.

    Args:
        state: The session's state.
        event: The arriving event.

    Returns:
        The arrival, saying what to do.

    Raises:
        ConflictError: If the event is a ``PAYLOAD_MISMATCH`` or a
            ``STALE_SEQ``. The wire code is on the exception.
    """
    seq = event.seq
    stored_hash = state.payload_hashes.get(seq)
    if stored_hash is not None:
        if stored_hash == payload_hash(event):
            stored = state.responses.get(seq)
            if stored is not None:
                return Arrival(kind="replay", event=event, stored_response=stored)
            if seq in state.failed_seqs:
                # The seq was answered with a 422: the ruleset did not
                # compile. Rule Language section 1.8: "The event still takes
                # its seq's turn, and a duplicate of it also gets 422."
                raise CompilationError(
                    f"the ruleset of seq {seq} of session {state.session_id} "
                    "did not compile",
                    code="COMPILATION_FAILED",
                )
            # The payload was seen but the response is gone: the state is
            # inconsistent, and there is nothing honest to return.
            raise StateError(f"seq {seq} of session {state.session_id} has no stored response")
        raise ConflictError(
            f"seq {seq} of session {state.session_id} arrived with a different payload",
            code="PAYLOAD_MISMATCH",
        )

    if seq < state.next_expected_seq:
        raise ConflictError(
            f"seq {seq} of session {state.session_id} is behind the night "
            f"(next expected {state.next_expected_seq})",
            code="STALE_SEQ",
        )

    if seq > state.next_expected_seq:
        return Arrival(kind="buffer", event=event)

    return Arrival(kind="process", event=event)


def buffer(state: SessionState, event: Event) -> None:
    """Put an early event into the session's pending buffer.

    Args:
        state: The session's state.
        event: The event, whose seq is ahead of ``next_expected_seq``.
    """
    state.pending[event.seq] = event


def commit(state: SessionState, event: Event) -> None:
    """Record that a processed event has taken its seq's turn.

    The event itself joins the history inside the pipeline, once its money
    effect has been applied. What happens here is the bookkeeping that says
    the seq is spent: the payload hash (so a duplicate is recognised and a
    changed payload is a mismatch) and the advance of ``next_expected_seq``.

    Args:
        state: The session's state.
        event: The processed event.
    """
    state.payload_hashes[event.seq] = payload_hash(event)
    state.next_expected_seq = event.seq + 1


def drain(state: SessionState) -> list[Event]:
    """Take the events that can now be processed, in seq order.

    The buffer is drained while the next expected seq is sitting in it. The
    events come out in seq order, because the history must be in seq order
    (Rule Language section 1.6).

    The night moves forward as it drains: ``next_expected_seq`` is advanced
    past each event that is taken out of the buffer. Without that, the drain
    would only ever take ONE event out, because the next iteration would look
    for the same seq again and find the buffer empty. The advance here is the
    same one :func:`commit` makes, done early so that the drain can see the
    whole run of contiguous events at once; ``commit`` then confirms it.

    Args:
        state: The session's state.

    Returns:
        The events to process, in seq order.
    """
    ready: list[Event] = []
    while True:
        event = state.pending.pop(state.next_expected_seq, None)
        if event is None:
            return ready
        state.next_expected_seq = event.seq + 1
        ready.append(event)


def skip_missing(state: SessionState) -> int:
    """Give up on the seq the night is waiting for, and move on.

    Problem Statement section 9: "When the wait expires, the missing seq is
    skipped - the night continues with the next available seq. The skipped seq
    is never processed later (that would be a STALE_SEQ)."

    Args:
        state: The session's state.

    Returns:
        The seq that was skipped.
    """
    skipped = state.next_expected_seq
    state.next_expected_seq = skipped + 1
    logger.info(
        "event skipped after the gap timeout",
        extra={"session_id": state.session_id, "skipped_seq": skipped},
    )
    return skipped


class GapWaiter:
    """The wait for a missing event, and the notification that it arrived.

    Each session gets one of these. The waiter is what lets the gap wait
    happen OUTSIDE the session's lock: the arrival path sets the event, and
    the waiting request wakes up and takes the lock again to drain.

    The wait is a wall-clock wait, so it must not block the event loop -
    ``asyncio.wait_for`` on an ``asyncio.Event`` does not.

    Attributes:
        session_id: The session this waiter belongs to.
    """

    def __init__(self, session_id: str) -> None:
        """Build a waiter for a session.

        Args:
            session_id: The session id.
        """
        self.session_id = session_id
        self._arrived = asyncio.Event()

    def notify(self) -> None:
        """Tell the waiter that something has arrived for this session.

        The waiter is woken up so that it can re-check whether the gap has
        been filled.
        """
        self._arrived.set()
        self._arrived = asyncio.Event()

    async def wait_for_arrival(self, timeout: float) -> bool:
        """Wait for something to arrive, or for the timeout to expire.

        Args:
            timeout: How long to wait, in seconds.

        Returns:
            True if something arrived in time, False if the wait expired.
        """
        if timeout <= 0:
            return False
        try:
            await asyncio.wait_for(self._arrived.wait(), timeout=timeout)
        except TimeoutError:
            return False
        return True


__all__ = [
    "Arrival",
    "GapWaiter",
    "buffer",
    "canonical_payload",
    "classify",
    "commit",
    "drain",
    "payload_hash",
    "skip_missing",
]
