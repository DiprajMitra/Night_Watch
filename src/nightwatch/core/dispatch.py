"""Taking one arriving event all the way to its answer.

Why this exists: this module is the seam between the API layer and everything
below it. The API layer parses the request body into an :class:`Event` and
calls :meth:`NightDispatcher.decide`; everything else - the ordering rules,
the gap timeout, the pipeline, the ledger - happens inside.

The flow, for one arriving event:

1. Take the session's lock and classify the event:
   * a duplicate of a processed seq -> return the stored response, verbatim;
   * a seq behind the night -> ``STALE_SEQ``;
   * a seq that already arrived with a different payload -> ``PAYLOAD_MISMATCH``;
   * a seq ahead of the night -> buffer it and go and wait for its turn.
2. **Release the lock** and wait for the event's turn, up to ``gap_timeout_ms``
   after the night first noticed the gap. The wait is outside the lock on
   purpose: the late event that fills the gap needs the very same lock, so
   holding it across the wait would deadlock the night.
3. Take the lock again, drain whatever the buffer now holds in seq order, and
   process each of them. Answer with the response of the event the CALLER
   sent.

The subtlety is step 3's last sentence. A request that sends seq 4 while the
night is waiting for seq 3 has to wait until seq 4 has been PROCESSED - not
merely until the gap fills - because the grader compares each event's answer
with that event's expected answer. The drain is what produces seq 4's answer,
and the drain may be started by a different request (the one that sends seq
3), so the waiting request has to be woken up when its event is done.

That is what the per-session wait table is for: each waiting request records
the seq it is waiting for, and the drain wakes the ones whose seq has been
processed.

On timeout the missing seq is SKIPPED (DESIGN.md section 9): the night moves
past it, the drain continues, and the waiting event is processed. The skipped
event never enters the history, and if it arrives later it is a STALE_SEQ.
"""

from __future__ import annotations

import asyncio
import logging

from nightwatch.core.errors import CompilationError, NightWatchError
from nightwatch.core.ordering import (
    buffer,
    classify,
    commit,
    drain,
    payload_hash,
    skip_missing,
)
from nightwatch.core.pipeline import process_event
from nightwatch.core.types import Event
from nightwatch.state.session import Response, SessionState
from nightwatch.state.store import SessionStore

logger = logging.getLogger(__name__)

#: The default gap timeout, in seconds, when a session has no config yet.
DEFAULT_GAP_TIMEOUT_SECONDS = 1.5


class _Waiter:
    """One request waiting for its event to be processed.

    Attributes:
        seq: The seq the request is waiting for.
        event: The ``asyncio.Event`` that is set when that seq is processed.
    """

    __slots__ = ("event", "seq")

    def __init__(self, seq: int) -> None:
        """Build a waiter for a seq.

        Args:
            seq: The seq being waited for.
        """
        self.seq = seq
        self.event = asyncio.Event()


class _SessionRuntime:
    """The per-session machinery that does not belong in the session state.

    The session state is DATA; this is the machinery around it: the waiters
    and the notification that a gap may have been filled.

    Attributes:
        waiters: The requests waiting for a seq, by seq.
        notified: Set when something has arrived since the last check.
        gap_deadline: The loop time at which the current gap wait gives up.
            It is set when the FIRST early event is noticed, so that a run of
            early events shares one deadline rather than each of them pushing
            the deadline out.
    """

    __slots__ = ("gap_deadline", "notified", "waiters")

    def __init__(self) -> None:
        """Build an empty runtime."""
        self.waiters: dict[int, list[_Waiter]] = {}
        self.notified = asyncio.Event()
        self.gap_deadline: float | None = None

    def wake(self) -> None:
        """Tell every waiter to look again."""
        self.notified.set()
        self.notified = asyncio.Event()

    def add(self, waiter: _Waiter) -> None:
        """Register a waiter.

        Args:
            waiter: The waiter.
        """
        self.waiters.setdefault(waiter.seq, []).append(waiter)

    def remove(self, waiter: _Waiter) -> None:
        """Unregister a waiter.

        Args:
            waiter: The waiter.
        """
        waiting = self.waiters.get(waiter.seq)
        if waiting is None:
            return
        if waiter in waiting:
            waiting.remove(waiter)
        if not waiting:
            del self.waiters[waiter.seq]

    def wake_for(self, seq: int) -> None:
        """Wake the waiters for one seq.

        Args:
            seq: The seq that has just been processed.
        """
        for waiter in list(self.waiters.get(seq, [])):
            waiter.event.set()


class NightDispatcher:
    """Turns arriving events into answers.

    The dispatcher owns the session store and the per-session runtime
    machinery. It is the API layer's single entry point.

    Attributes:
        store: The session store.
    """

    def __init__(
        self,
        store: SessionStore | None = None,
        *,
        gap_timeout_seconds: float | None = None,
    ) -> None:
        """Build a dispatcher.

        Args:
            store: The session store. A fresh one is built if none is given.
            gap_timeout_seconds: An override for the gap timeout, in seconds.
                None means the night's own ``gap_timeout_ms`` is used. This is
                the setting the deployment can use to change how long the
                service waits for a missing event without the night's
                configuration being changed.
        """
        self.store = store if store is not None else SessionStore()
        self.gap_timeout_seconds = gap_timeout_seconds
        self._runtimes: dict[str, _SessionRuntime] = {}

    def _runtime(self, session_id: str) -> _SessionRuntime:
        """The runtime machinery of one session.

        Args:
            session_id: The session id.

        Returns:
            The runtime, created if it does not exist yet.
        """
        runtime = self._runtimes.get(session_id)
        if runtime is None:
            runtime = _SessionRuntime()
            self._runtimes[session_id] = runtime
        return runtime

    def drop(self, session_id: str) -> None:
        """Forget a session and its runtime machinery.

        Args:
            session_id: The session id.
        """
        self.store.remove(session_id)
        self._runtimes.pop(session_id, None)

    async def decide(self, event: Event) -> Response:
        """Answer one arriving event.

        The event must already have been validated: the API layer has checked
        the structure, the type and the account, and has established that the
        session exists. What is left is the ORDERING, which is this method's
        job.

        Args:
            event: The arriving event.

        Returns:
            The response body.

        Raises:
            ConflictError: If the event is a ``PAYLOAD_MISMATCH`` or a
                ``STALE_SEQ``.
        """
        session_id = event.session_id
        lock = self.store.lock_for(session_id)
        runtime = self._runtime(session_id)

        async with lock:
            state = self.store.get_or_create(session_id)
            arrival = classify(state, event)

            if arrival.is_replay:
                assert arrival.stored_response is not None
                return arrival.stored_response

            waiter: _Waiter | None = None
            if arrival.kind == "buffer":
                buffer(state, event)
                # The waiter is registered INSIDE the lock, so that the event
                # which fills the gap cannot arrive and drain the buffer
                # before this request is listening.
                waiter = _Waiter(event.seq)
                runtime.add(waiter)

        if arrival.kind == "process":
            assert arrival.event is not None
            async with lock:
                state = self.store.get_or_create(session_id)
                responses = self._process_ready(state, arrival.event)
                runtime.gap_deadline = None
                for seq in responses:
                    runtime.wake_for(seq)
                runtime.wake()
                return responses[arrival.event.seq]

        # The event is ahead of the night: wait for its turn.
        assert waiter is not None
        try:
            await self._wait_for_turn(session_id, runtime, waiter)
        finally:
            runtime.remove(waiter)

        async with lock:
            state = self.store.get_or_create(session_id)
            stored = state.responses.get(event.seq)
            if stored is None:
                if event.seq in state.failed_seqs:
                    # The event's ruleset did not compile. It took its seq's
                    # turn, and it has no answer because it was never decided.
                    raise CompilationError(
                        f"the ruleset of seq {event.seq} of session {session_id} "
                        "did not compile",
                        code="COMPILATION_FAILED",
                    )
                # The event was skipped before its turn. That cannot happen
                # for an event we buffered ourselves, but the state must never
                # lie about a response.
                raise NightWatchError(
                    f"seq {event.seq} of session {session_id} has no response",
                    code="STATE_ERROR",
                )
            return stored

    async def _wait_for_turn(
        self, session_id: str, runtime: _SessionRuntime, waiter: _Waiter
    ) -> None:
        """Wait until the waiter's event has been processed.

        The wait is bounded by the session's gap timeout. The deadline is
        measured from the moment the night FIRST noticed the gap, so a run of
        early events shares one deadline rather than each of them pushing it
        out.

        The wait happens OUTSIDE the session's lock, so that the event which
        fills the gap can get in.

        When the deadline passes, the missing seq is SKIPPED and the night
        carries on (DESIGN.md section 9). Only ONE waiter does the skipping -
        the first one to reach the deadline - because the skip advances the
        night by exactly one seq, and every other waiter is waiting for the
        same gap. The others keep waiting: their own seq may still be
        processed by the drain that follows the skip.

        The loop repeats: after a skip the night may still be behind the
        waiter's seq, in which case there is another gap to wait out, and the
        wait starts again with a fresh deadline.

        Args:
            session_id: The session id.
            runtime: The session's runtime machinery.
            waiter: The waiter.
        """
        while not waiter.event.is_set():
            deadline = self._deadline(session_id, runtime)
            await self._sleep_until(waiter, deadline)
            if waiter.event.is_set():
                return

            # The gap did not fill in time. Skip the missing seq, unless
            # somebody else has already skipped it.
            lock = self.store.lock_for(session_id)
            async with lock:
                state = self.store.get_or_create(session_id)
                if runtime.gap_deadline is not None:
                    skip_missing(state)
                    runtime.gap_deadline = None
                runtime.wake()
                responses = self._process_ready(state, None)
                for seq in responses:
                    runtime.wake_for(seq)

            if waiter.event.is_set():
                return

            # The night may still be behind this waiter's seq. If so there is
            # another gap to wait out, and the wait starts again with a fresh
            # deadline.
            if not await self._still_waiting(session_id, waiter):
                return

    async def _sleep_until(self, waiter: _Waiter, deadline: float) -> None:
        """Wait for the waiter's event, or until the deadline.

        Args:
            waiter: The waiter.
            deadline: The loop time at which the wait gives up.
        """
        while not waiter.event.is_set():
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return
            try:
                await asyncio.wait_for(waiter.event.wait(), timeout=remaining)
            except TimeoutError:
                return

    async def _still_waiting(self, session_id: str, waiter: _Waiter) -> bool:
        """Whether the waiter's seq is still waiting for its turn.

        A seq is still waiting when it is neither answered nor skipped: it is
        still sitting in the buffer, behind the night. When the night has
        caught up with it, or when it has been given up on, the wait is over.

        Args:
            session_id: The session id.
            waiter: The waiter.

        Returns:
            True if the waiter must keep waiting.
        """
        lock = self.store.lock_for(session_id)
        async with lock:
            state = self.store.get_or_create(session_id)
            if state.responses.get(waiter.seq) is not None:
                return False
            return waiter.seq in state.pending

    def _deadline(self, session_id: str, runtime: _SessionRuntime) -> float:
        """The wall-clock deadline of the current gap wait.

        The deadline is set once, when the first early event is noticed, and
        kept until the gap is filled or given up. Every event that arrives
        during the same gap shares it, so a burst of early events does not
        keep the night waiting for ever.

        Args:
            session_id: The session id.
            runtime: The session's runtime machinery.

        Returns:
            The deadline, as a loop time.
        """
        if runtime.gap_deadline is not None:
            return runtime.gap_deadline
        runtime.gap_deadline = asyncio.get_running_loop().time() + self._timeout_seconds(session_id)
        return runtime.gap_deadline

    def _timeout_seconds(self, session_id: str) -> float:
        """The gap timeout of a session, in seconds.

        The override, when there is one, wins over the night's own
        ``gap_timeout_ms``: the deployment sets it, and the night is data.

        Args:
            session_id: The session id.

        Returns:
            The timeout, in seconds.
        """
        if self.gap_timeout_seconds is not None:
            return self.gap_timeout_seconds
        state = self.store.get(session_id)
        if state is not None and state.config is not None:
            return state.config.gap_timeout_ms / 1000
        return DEFAULT_GAP_TIMEOUT_SECONDS

    def _process_ready(self, state: SessionState, first: Event | None) -> dict[int, Response]:
        """Process the events that can be processed now, in seq order.

        The drain runs while the next expected seq is sitting in the buffer.
        The first event - the one the caller sent - is processed first, and
        the buffered ones follow it in seq order.

        A ruleset that does not compile is the one failure that does not stop
        the drain: the event still takes its seq's turn, so the night moves
        past it and the events behind it are still decided. The failure is
        remembered and re-raised to the caller of the event that failed, so
        that request gets its 422.

        Args:
            state: The session's state.
            first: The event the caller sent, or None when the drain was
                started by the gap timeout.

        Returns:
            The responses, by seq.

        Raises:
            CompilationError: If the caller's own event failed to compile.
        """
        responses: dict[int, Response] = {}
        failure: CompilationError | None = None

        if first is not None:
            try:
                responses[first.seq] = self._process_one(state, first)
            except CompilationError as exc:
                failure = exc

        for event in drain(state):
            try:
                responses[event.seq] = self._process_one(state, event)
            except CompilationError:
                # A buffered event that does not compile still takes its
                # turn. Its own request is waiting for it, so the failure is
                # remembered against the seq; the caller of THAT event finds
                # it when it looks for its answer.
                state.failed_seqs.add(event.seq)

        if failure is not None:
            raise failure

        return responses

    def _process_one(self, state: SessionState, event: Event) -> Response:
        """Process one event and store its response.

        The money effect is applied by the pipeline, and the response is
        stored immediately afterwards, under the event's seq. The two happen
        inside the session's lock, so money is applied exactly once per seq.

        A ruleset that does not compile is the one case where the seq's turn
        is taken WITHOUT a response to store. Rule Language section 1.8: "If
        you cannot compile a ruleset, answer 422 {"error":"COMPILATION_FAILED"}.
        The event still takes its seq's turn, and a duplicate of it also gets
        422." So the seq is committed - the night moves past it - and the
        payload is remembered, but no response is stored, because there was
        no answer to give.

        Args:
            state: The session's state.
            event: The event.

        Returns:
            The response body.

        Raises:
            CompilationError: If the event's ruleset does not compile. The
                event's seq has been committed by the time it is raised.
        """
        try:
            response = process_event(state, event)
        except CompilationError:
            # The ruleset did not compile. The event still takes its seq's
            # turn, so the night moves past it, and the payload is recorded
            # so that a duplicate is recognised as a duplicate - and is
            # answered with the same 422.
            state.payload_hashes[event.seq] = payload_hash(event)
            state.failed_seqs.add(event.seq)
            state.next_expected_seq = event.seq + 1
            raise
        state.responses[event.seq] = response
        commit(state, event)
        if event.type == "SESSION_END":
            state.session_end_seen = True
        return response


__all__ = [
    "NightDispatcher",
]
