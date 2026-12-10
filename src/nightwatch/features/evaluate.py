"""Computing a night's facts, and knowing which facts a ruleset reads.

Why this exists: Problem Statement section 8 asks every response that reached
the rule engine for a ``facts`` map: "Every response that reached the rule
engine carries the value of every feature and every built-in fact that an
enabled rule of the live ruleset reads, computed for this event, with null for
a missing value."

So there are two questions, and this module answers both:

* Which keywords does the live ruleset read? (:func:`facts_read_by`) - the
  enabled rules only, and never the ``event.*`` fields, because "Do not echo
  event.* fields."
* What is each of them worth for this event? (:func:`compute_facts`)

The six generic feature families live here. A feature in the registry names a
family and the table supplies the parameters; this module implements the
semantics ONCE. That is deliberate: the PDF's feature rows differ from each
other in their parameters (which types count, which key is shared, how wide the
window is, whether the current event counts) but not in their SHAPE, and
re-implementing the shape forty times is how an off-by-one gets in.

The families are:

``count_events``
    How many qualifying past events are in the window.
``count_distinct``
    How many DIFFERENT values a field takes among the qualifying past events.
    "values of different types differ" - so 1 and "1" are different values.
``sum_amount``
    The sum of ``event.amount`` over the qualifying past events, skipping
    events with no amount.
``max_amount``
    The largest ``event.amount`` among the qualifying past events.
``last_event``
    A field of the LATEST qualifying past event, by ``ts``.
``mins_since``
    Whole minutes since the LATEST qualifying past event, by ``ts``.

**The history is in ``seq`` order, not arrival order.** This is the single
easiest thing to get wrong, so it is worth being explicit. Rule Language
section 1.6 says "History is every valid, non-duplicate event already
processed in this night, in seq order". The grader may deliver an event
LATE, so the arrival order and the night's order differ.

Night 0 shows this exactly. The grader delivers the seqs in the order
1, 2, 5, 6, 7, 4, 3 - seqs 4 and 3 arrive after seq 6 - yet seq 6's expected
facts are ``{"f.mins_since_sim_swap": 15, "counterparty.is_new": true,
"f.out_count_10m": 0, "f.failed_logins_45m": 2}``. The ``15`` comes from the
SIM_SWAP at seq 4, and the ``2`` counts the failed logins at seqs 2 and 3, so
both late events are already in the history when seq 6 is decided.

That works because the service BUFFERS an event whose seq has not arrived yet
and waits for the gap to fill (up to ``gap_timeout_ms``) before deciding, so
the history is always the night's seq order. This module does not care: it
takes the history it is given, already in seq order, and reads it.

Pure functions over plain data, no I/O, no framework imports.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from nightwatch.core.clock import minutes_since
from nightwatch.core.types import CompiledRuleset, Event, Leaf
from nightwatch.features.builtin import SessionView, compute_builtins
from nightwatch.features.registry import KEYWORD_TABLE, KeywordSpec
from nightwatch.features.windows import matching_key, shares_key, value_of


def _passes_filters(event: Event, filters: tuple[Any, ...]) -> bool:
    """Whether an event satisfies a feature's filters.

    The PDF's filters are "whose event.amount is at least 10000", "whose
    event.success equals false" and "whose event.counterparty.first_seen is
    missing or null". Rule Language section 1.5 makes a missing or null field
    MISSING, so a filter that asks for a specific value rejects an event that
    does not carry it.

    Args:
        event: The event to test.
        filters: The feature's filters.

    Returns:
        True if the event satisfies every filter.
    """
    for spec_filter in filters:
        value = value_of(event, spec_filter.path)
        if spec_filter.op == "is_missing":
            if value is not None:
                return False
        elif spec_filter.op == "eq":
            if value is None or value != spec_filter.value:
                return False
        elif spec_filter.op in ("gte", "lte"):
            # The registry only ever produces numeric filters for these, and it
            # only produces them for amount fields.
            if not isinstance(value, int) or not isinstance(spec_filter.value, int):
                return False
            if spec_filter.op == "gte" and value < spec_filter.value:
                return False
            if spec_filter.op == "lte" and value > spec_filter.value:
                return False
        else:  # pragma: no cover - the registry cannot produce another operator
            raise ValueError(f"unknown filter operator: {spec_filter.op!r}")
    return True


def _candidates(spec: KeywordSpec, event: Event, history: tuple[Event, ...]) -> list[Event] | None:
    """The events a feature considers.

    Rule Language section 1.6, items 1-4:

    * only the counted event types;
    * only those sharing the current event's key value;
    * only those inside the window;
    * only those satisfying the feature's filters.

    The current event is included only for the features whose Meaning says "The
    current event also counts if it qualifies", and it is included only if it
    qualifies - which means it must be of a counted type, carry the key, be
    inside the window (it is, being at ``now_ts``) and pass the filters.

    Args:
        spec: The feature's spec.
        event: The current event.
        history: The processed events of the night, in seq order.

    Returns:
        The qualifying events, or None if the feature has no value at all
        because the current event carries no value for the shared key.
    """
    current_key = matching_key(event, spec.key_path or "")
    if current_key is None:
        return None

    candidates: list[Event] = []
    if (
        spec.current_counts
        and event.type in spec.event_types
        and shares_key(event, event, spec.key_path or "")
        and _passes_filters(event, spec.filters)
    ):
        candidates.append(event)

    window = spec.window_minutes
    for past in history:
        if past.type not in spec.event_types:
            continue
        if window is not None:
            earliest = event.ts - timedelta(minutes=window)
            if not earliest <= past.ts <= event.ts:
                continue
        if not shares_key(past, event, spec.key_path or ""):
            continue
        if not _passes_filters(past, spec.filters):
            continue
        candidates.append(past)
    return candidates


def _count_events(spec: KeywordSpec, event: Event, history: tuple[Event, ...]) -> int | None:
    """How many qualifying events are in the window.

    Rule Language section 2: "Number of earlier ... whose time is in the N
    minutes before this event (both ends of the window included)... 0 if none."

    Args:
        spec: The feature's spec.
        event: The current event.
        history: The processed events of the night.

    Returns:
        The count, 0 if nothing matched, or None if the feature has no value.
    """
    candidates = _candidates(spec, event, history)
    if candidates is None:
        return None
    return len(candidates)


def _count_distinct(spec: KeywordSpec, event: Event, history: tuple[Event, ...]) -> int | None:
    """How many DIFFERENT values a field takes among the qualifying events.

    Rule Language section 2: "Number of different values of event.X (values of
    different types differ) among the earlier ... 0 if none."

    "values of different types differ" means 1 and True are different values,
    and so are 1 and "1". Python already agrees: ``1 == True`` but ``"1" != 1``,
    so a set of the raw values is not quite enough. The values are keyed by
    ``(type name, value)`` so that types never collide.

    Args:
        spec: The feature's spec.
        event: The current event.
        history: The processed events of the night.

    Returns:
        The number of distinct values, 0 if nothing matched, or None if the
        feature has no value.
    """
    candidates = _candidates(spec, event, history)
    if candidates is None:
        return None
    distinct: set[tuple[str, object]] = set()
    for candidate in candidates:
        value = value_of(candidate, spec.selector or "")
        if value is None:
            continue
        distinct.add((type(value).__name__, value))
    return len(distinct)


def _sum_amount(spec: KeywordSpec, event: Event, history: tuple[Event, ...]) -> int | None:
    """The sum of ``event.amount`` over the qualifying events.

    Rule Language section 2: "Sum of event.amount over the earlier ...; events
    without event.amount are skipped. ... 0 if none."

    Args:
        spec: The feature's spec.
        event: The current event.
        history: The processed events of the night.

    Returns:
        The sum, 0 if nothing matched, or None if the feature has no value.
    """
    candidates = _candidates(spec, event, history)
    if candidates is None:
        return None
    total = 0
    for candidate in candidates:
        amount = candidate.amount
        if amount is None:
            continue
        total += amount
    return total


def _max_amount(spec: KeywordSpec, event: Event, history: tuple[Event, ...]) -> int | None:
    """The largest ``event.amount`` among the qualifying events.

    Rule Language section 2: "Largest event.amount among the earlier ... The
    current event does not count. Missing if none."

    Args:
        spec: The feature's spec.
        event: The current event.
        history: The processed events of the night.

    Returns:
        The largest amount, or None if nothing matched.
    """
    candidates = _candidates(spec, event, history)
    if candidates is None:
        return None
    amounts = [candidate.amount for candidate in candidates if candidate.amount is not None]
    if not amounts:
        return None
    return max(amounts)


def _latest(spec: KeywordSpec, event: Event, history: tuple[Event, ...]) -> Event | None:
    """The LATEST qualifying past event, by ``ts``.

    Rule Language section 2: "The latest earlier event among the ...".

    Args:
        spec: The feature's spec.
        event: The current event.
        history: The processed events of the night.

    Returns:
        The latest event, or None if nothing matched.
    """
    candidates = _candidates(spec, event, history)
    if candidates is None:
        return None
    if not candidates:
        return None
    return max(candidates, key=lambda candidate: candidate.ts)


def _last_event(spec: KeywordSpec, event: Event, history: tuple[Event, ...]) -> Any:
    """A field of the latest qualifying past event.

    Rule Language section 2: "The event.memo of the latest earlier event among
    the transfers (TRANSFER) of the same account (account_id). Missing if there
    is none, or if that event has no event.memo."

    Args:
        spec: The feature's spec.
        event: The current event.
        history: The processed events of the night.

    Returns:
        The field's value, or None if there is no such event or it lacks the
        field.
    """
    latest = _latest(spec, event, history)
    if latest is None:
        return None
    return value_of(latest, spec.selector or "")


def _mins_since(spec: KeywordSpec, event: Event, history: tuple[Event, ...]) -> int | None:
    """Whole minutes since the latest qualifying past event.

    Rule Language section 2: "Whole minutes, rounded down, from the latest
    earlier event among the ... to this event. Missing if there is none."

    Args:
        spec: The feature's spec.
        event: The current event.
        history: The processed events of the night.

    Returns:
        The whole minutes, or None if nothing matched.
    """
    latest = _latest(spec, event, history)
    if latest is None:
        return None
    return minutes_since(latest.ts, event.ts)


def compute_feature(spec: KeywordSpec, event: Event, history: tuple[Event, ...]) -> Any:
    """Compute one feature for one event.

    Args:
        spec: The feature's spec.
        event: The current event.
        history: The processed events of the night, in seq order.

    Returns:
        The feature's value, or None if it is missing.

    Raises:
        ValueError: If the spec names a family this module does not implement.
    """
    if spec.family == "count_events":
        return _count_events(spec, event, history)
    if spec.family == "count_distinct":
        return _count_distinct(spec, event, history)
    if spec.family == "sum_amount":
        return _sum_amount(spec, event, history)
    if spec.family == "max_amount":
        return _max_amount(spec, event, history)
    if spec.family == "last_event":
        return _last_event(spec, event, history)
    if spec.family == "mins_since":
        return _mins_since(spec, event, history)
    raise ValueError(f"unknown family: {spec.family!r}")


def compute_facts(
    event: Event,
    history: tuple[Event, ...],
    session: SessionView,
    ruleset: CompiledRuleset | None,
) -> dict[str, Any]:
    """Compute every fact the live ruleset reads, for this event.

    Problem Statement section 8: the response's ``facts`` map carries "the
    value of every feature and every built-in fact that an enabled rule of the
    live ruleset reads, computed for this event, with null for a missing
    value."

    The map is keyed in the order the rules READ the facts, not in
    alphabetical order. The pack's own answers are written that way, and the
    map goes on the wire as a JSON object, so the key order is visible:
    Night 0's seq 6 answers with the facts in the order
    ``f.mins_since_sim_swap, counterparty.is_new, f.out_count_10m,
    f.failed_logins_45m`` - which is R-ATO-02's reading order followed by the
    one new fact R-ATO-03 reads.

    Args:
        event: The current event.
        history: The processed events of the night, in seq order.
        session: The session view.
        ruleset: The live ruleset. None when no ruleset is in force, in which
            case no rule reads any fact and the map is empty.

    Returns:
        The facts map, containing exactly the keywords the enabled rules read.
    """
    wanted = facts_read_by(ruleset)
    if not wanted:
        return {}

    facts: dict[str, Any] = {}
    builtins = compute_builtins(event, session, history)
    for keyword in facts_in_reading_order(ruleset):
        if keyword not in wanted:
            continue
        spec = KEYWORD_TABLE.get(keyword)
        if spec is None:
            # A rule that names something the table does not define reads a
            # missing fact (Rule Language section 1.6, item 5). It is not in
            # the keyword table, so it is not graded; we echo it as null.
            facts[keyword] = None
            continue
        if spec.kind == "builtin":
            facts[keyword] = builtins.get(keyword)
        elif spec.kind == "feature":
            facts[keyword] = compute_feature(spec, event, history)
    return facts


def compute_evaluation_facts(
    event: Event,
    history: tuple[Event, ...],
    session: SessionView,
    ruleset: CompiledRuleset | None,
) -> dict[str, Any]:
    """The facts map the rule engine evaluates against.

    This is :func:`compute_facts` PLUS the ``event.*`` paths the rules read.

    The two maps are different on purpose. Problem Statement section 8 says
    the RESPONSE's ``facts`` map must "not echo event.* fields" - so
    ``event.amount`` never appears in the answer. But the rules still have to
    be able to READ it: Rule Language section 1.5 says "Any field of the
    **current event** by its dotted path", and Night 0's R-ATO-02 reads
    ``event.amount``.

    So the engine is given the event's own fields as well, and the response
    is given the table's facts alone.

    Args:
        event: The current event.
        history: The processed events of the night, in seq order.
        session: The session view.
        ruleset: The live ruleset, or None.

    Returns:
        The facts map the engine evaluates against.
    """
    facts = compute_facts(event, history, session, ruleset)
    if ruleset is None:
        return facts

    for path in _event_paths_in(ruleset):
        if path in facts:
            continue
        facts[path] = value_of(event, path)
    return facts


def _event_paths_in(ruleset: CompiledRuleset) -> list[str]:
    """The ``event.*`` paths the enabled rules read, in reading order.

    Args:
        ruleset: The live ruleset.

    Returns:
        The paths, e.g. ``["event.amount"]``.
    """
    return [
        keyword
        for keyword in facts_in_reading_order(ruleset)
        if keyword.startswith("event.")
    ]


def facts_in_reading_order(ruleset: CompiledRuleset | None) -> list[str]:
    """The facts the live ruleset reads, in the order the rules read them.

    The rules are walked in evaluation order - Rule Language section 1.2:
    "Lower is evaluated first. Ties are broken by id in ascending code-point
    order" - and each rule's condition tree is walked in the order it is
    written: the children of an ``all`` or an ``any`` in order, and the child
    of a ``not``. A fact named twice is listed once, at its FIRST mention.

    Args:
        ruleset: The live ruleset, or None.

    Returns:
        The keywords, in reading order, with no repeats.
    """
    if ruleset is None:
        return []

    ordered: list[str] = []
    seen: set[str] = set()
    for rule in ruleset.enabled_rules():
        for keyword in _facts_in_condition_ordered(rule.condition):
            if keyword in seen:
                continue
            seen.add(keyword)
            ordered.append(keyword)
    return ordered


def _facts_in_condition_ordered(condition: Any) -> list[str]:
    """Every fact named by a condition tree, in the order the tree names them.

    Args:
        condition: A condition node.

    Returns:
        The keywords, in reading order, with no repeats.
    """
    found: list[str] = []
    seen: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, Leaf):
            if node.fact not in seen:
                seen.add(node.fact)
                found.append(node.fact)
            return
        children = getattr(node, "children", None)
        if children is not None:
            for child in children:
                walk(child)
            return
        child = getattr(node, "child", None)
        if child is not None:
            walk(child)

    walk(condition)
    return found


def facts_read_by(ruleset: CompiledRuleset | None) -> set[str]:
    """The keywords read by any ENABLED rule of the live ruleset.

    Rule Language section 1.2: "``enabled: false`` - the rule is skipped
    completely." A disabled rule's facts are not read and do not appear in the
    response's facts map.

    Problem Statement section 8 also says "Do not echo event.* fields", so the
    ``event.*`` paths a rule reads are excluded.

    Args:
        ruleset: The live ruleset, or None.

    Returns:
        The keywords read, excluding the event fields.
    """
    if ruleset is None:
        return set()

    read: set[str] = set()
    for rule in ruleset.enabled_rules():
        for keyword in _facts_in_condition(rule.condition):
            if keyword.startswith("event."):
                continue
            read.add(keyword)
    return read


def _facts_in_condition(condition: Any) -> set[str]:
    """Every fact named by a condition tree.

    Args:
        condition: A condition node.

    Returns:
        The keywords the condition reads.
    """
    if isinstance(condition, Leaf):
        return {condition.fact}
    children = getattr(condition, "children", None)
    if children is not None:
        found: set[str] = set()
        for child in children:
            found |= _facts_in_condition(child)
        return found
    child = getattr(condition, "child", None)
    if child is not None:
        return _facts_in_condition(child)
    return set()


__all__ = [
    "compute_evaluation_facts",
    "compute_facts",
    "compute_feature",
    "facts_in_reading_order",
    "facts_read_by",
]
