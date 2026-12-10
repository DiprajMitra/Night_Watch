"""The data model of the Night Watch service: events, rules, conditions, outcomes.

Why this exists: this module is the shared vocabulary of the whole service. The API
layer parses JSON into these types, the compiler produces a ``CompiledRule`` out of
a rule's English, the engine evaluates a ``Condition`` tree against a ``facts`` map,
and the state layer stores the events in its history.

The types are frozen dataclasses rather than mutable objects because they model
facts about a night, not mutable state. The mutable state (balances, holds, freezes)
belongs to ``nightwatch.state``, which owns it exclusively.

The event-field semantics follow Rule Language section 1.5: "Any field of the
**current event** by its dotted path... A path absent from this event, or whose value
is null, **is missing**. An empty string "" **is present**." So the accessors below
return ``None`` for an absent field and never invent a default.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class Decision(StrEnum):
    """The decision a money event receives.

    Problem Statement section 8.2: "APPROVE, HOLD or DECLINE for money-out events;
    APPROVE for money coming in; ACK for everything else."
    """

    APPROVE = "APPROVE"
    HOLD = "HOLD"
    DECLINE = "DECLINE"
    ACK = "ACK"

    @property
    def severity(self) -> int:
        """How strict this decision is, for combining matched rules.

        The organizers' clarification: "The rule engine chooses the strictest
        decision among the matched rules: DECLINE > HOLD > APPROVE." So the
        comparison is a total order over the three money decisions, and the
        strictest matched rule decides the outcome.

        ``ACK`` is not a money decision - it is what a non-money event gets -
        so it never wins a rule comparison. It is given severity 0, below
        ``APPROVE``, which keeps the ordering total without changing the
        meaning of any money decision.
        """
        return _DECISION_SEVERITY[self]


#: The severity of each decision, from the least strict to the strictest.
#:
#: The organizers' clarification: "DECLINE > HOLD > APPROVE". The numbers are
#: only an ordering device; the names are what the pack prints.
_DECISION_SEVERITY: dict[Decision, int] = {
    Decision.ACK: 0,
    Decision.APPROVE: 1,
    Decision.HOLD: 2,
    Decision.DECLINE: 3,
}


class ReasonCode(StrEnum):
    """Every reason code a response may carry.

    Problem Statement section 8.3 splits them in two:

    * Fraud families, used by rules: ``ACCOUNT_TAKEOVER``, ``MULE_ACTIVITY``,
      ``SOCIAL_ENGINEERING_SCAM``, ``CARD_TESTING``, ``DORMANT_REACTIVATION``,
      ``NONE``.
    * System codes, set by the pipeline and never by rules: ``ACCOUNT_FROZEN``,
      ``INSUFFICIENT_FUNDS``, ``HOLD_CAPACITY_EXCEEDED``.
    """

    ACCOUNT_TAKEOVER = "ACCOUNT_TAKEOVER"
    MULE_ACTIVITY = "MULE_ACTIVITY"
    SOCIAL_ENGINEERING_SCAM = "SOCIAL_ENGINEERING_SCAM"
    CARD_TESTING = "CARD_TESTING"
    DORMANT_REACTIVATION = "DORMANT_REACTIVATION"
    NONE = "NONE"
    ACCOUNT_FROZEN = "ACCOUNT_FROZEN"
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
    HOLD_CAPACITY_EXCEEDED = "HOLD_CAPACITY_EXCEEDED"


@dataclass(frozen=True, slots=True)
class Customer:
    """The customer block, repeated on every event of a night.

    Problem Statement section 7.5: "A customer's profile never changes within a
    night, even though it is repeated on every event. Each customer owns exactly one
    account."
    """

    id: str
    segment: str
    age_band: str
    account_age_days: int
    last_active_days: int
    avg_monthly_out: int
    home_geo: str


@dataclass(frozen=True, slots=True)
class Counterparty:
    """The payee block of a transfer.

    Problem Statement section 7.6. ``first_seen`` is the date the customer first
    paid this payee, or None if never. Its KEY is required even when the value is
    null - that is what makes ``counterparty.is_new`` true.
    """

    account_id: str
    bank: str
    name: str
    first_seen: str | None = None


@dataclass(frozen=True, slots=True)
class Beneficiary:
    """The payee block of a beneficiary add.

    Problem Statement section 7.6: ``account_id``, ``bank`` and ``name``.
    """

    account_id: str
    bank: str
    name: str


@dataclass(frozen=True, slots=True)
class Merchant:
    """The merchant block of a card payment.

    Problem Statement section 7.6: ``id``, ``category`` and ``country``.
    """

    id: str
    category: str
    country: str


@dataclass(frozen=True, slots=True)
class Account:
    """One of the night's accounts, as given in ``config.accounts``.

    Problem Statement section 7.7: "Every A- account of the night: (account_id,
    customer_id, balance), with its opening balance."
    """

    account_id: str
    customer_id: str
    balance: int


@dataclass(frozen=True, slots=True)
class SessionConfig:
    """The session configuration carried by ``SESSION_START``.

    Problem Statement section 7.7: ``night_start``, ``night_end``,
    ``hold_capacity_per_hour``, ``gap_timeout_ms``, ``accounts`` and ``rules``.
    """

    night_start: datetime
    night_end: datetime
    hold_capacity_per_hour: int
    gap_timeout_ms: int
    accounts: tuple[Account, ...]
    rules: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Rule:
    """One rule of a ruleset, exactly as it arrives in JSON.

    Rule Language section 1.2: "Only ``version``, ``default``, and each rule's
    ``id``, ``priority`` and ``enabled`` are JSON. The condition, outcome and stop
    flag live inside ``text``."

    ``text`` is the rule in English. The compiler turns it into a ``CompiledRule``.
    """

    id: str
    priority: int
    enabled: bool
    text: str


@dataclass(frozen=True, slots=True)
class RuleSet:
    """A ruleset as it arrives in JSON: a version, a default and a list of rules.

    Rule Language section 1.2: ``version`` is the ruleset name, ``default`` is
    "used when no rule matches", and ``rules`` is the list of rules.

    ``default_decision`` and ``default_reason`` are the two fields of ``default``,
    split out because a decision and a reason are different kinds of thing.
    """

    version: str
    default_decision: Decision
    default_reason: ReasonCode
    rules: tuple[Rule, ...]

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> RuleSet:
        """Build a ruleset from the JSON the grader sends.

        Rule Language section 1.2: "Rulesets from the grader are always well-formed:
        exactly these fields, valid values, at most 5 levels of nesting, and texts
        that follow Section 1.7. You never need to validate a ruleset."

        Args:
            payload: The ``rules`` object from the event body.

        Returns:
            The parsed ruleset.
        """
        default = payload.get("default", {})
        return cls(
            version=payload["version"],
            default_decision=Decision(default.get("decision", "APPROVE")),
            default_reason=ReasonCode(default.get("reason", "NONE")),
            rules=tuple(
                Rule(
                    id=rule["id"],
                    priority=rule["priority"],
                    enabled=rule["enabled"],
                    text=rule["text"],
                )
                for rule in payload.get("rules", [])
            ),
        )


@dataclass(frozen=True, slots=True)
class Leaf:
    """A single comparison: one fact against one value.

    Rule Language section 1.3: "{"fact": f, "op": o, "value": v} - The comparison of
    fact f with v by operator o is true."

    ``value`` is typed as ``Any`` on purpose. Rule Language section 1.4 allows a
    value to be a string, an integer, an array or a boolean, and the operator
    decides which types it accepts. Narrowing it here would mean re-deriving the
    operator table in the type system.
    """

    fact: str
    op: str
    value: Any


@dataclass(frozen=True, slots=True)
class All:
    """Every child must be true.

    Rule Language section 1.3: "{"all": [c1, c2, ...]} - Every child is true. An
    empty all is **true**."
    """

    children: tuple[Condition, ...]


@dataclass(frozen=True, slots=True)
class Any_:
    """At least one child must be true.

    Rule Language section 1.3: "{"any": [c1, c2, ...]} - At least one child is true.
    An empty any is **false**."

    Named ``Any_`` because ``Any`` is the name of the typing special form.
    """

    children: tuple[Condition, ...]


@dataclass(frozen=True, slots=True)
class Not:
    """The child must be false.

    Rule Language section 1.3: "{"not": c} - The child is false."
    """

    child: Condition


#: A condition is one of the four shapes above.
Condition = Leaf | All | Any_ | Not


@dataclass(frozen=True, slots=True)
class Outcome:
    """What a rule does when it matches.

    Rule Language section 1.2: ``then.decision`` is APPROVE, HOLD or DECLINE;
    ``then.reason`` is a fraud family or NONE; ``then.freeze`` is "Only on DECLINE
    rules. Not said means false."
    """

    decision: Decision
    reason: ReasonCode
    freeze: bool = False


@dataclass(frozen=True, slots=True)
class CompiledRule:
    """A rule with its English resolved into an exact condition tree.

    Rule Language section 1.1: "compiled rule { "id": string, "when": condition,
    "then": { "decision": decision, "reason": reason, "freeze": boolean },
    "stop": boolean }".

    ``stop`` is "If this rule **matches**, no later rule is evaluated. A stop rule
    that does not match has no effect. Always said." (section 1.2)
    """

    id: str
    priority: int
    enabled: bool
    condition: Condition
    outcome: Outcome
    stop: bool

    def to_dict(self) -> dict[str, Any]:
        """Render the rule in the shape Rule Language section 1.7 prints.

        The shape is what the PDF prints for the two Night 0 rules, so it doubles as
        the ground truth the compiler is tested against: the compiled tree of
        ``R-ATO-02`` must equal the PDF's JSON exactly.

        ``freeze`` is included only when it is true. Rule Language section 1.7
        says of freeze: "true: 'and freeze the account'. Otherwise nothing is
        said." The PDF's own JSON bears this out - ``R-ATO-02`` prints
        ``"freeze": true`` because it freezes the account, while ``R-ATO-03``
        prints a ``then`` block with no ``freeze`` key at all, because it does
        not freeze anything.

        Returns:
            A JSON-serialisable dictionary.
        """
        then: dict[str, Any] = {
            "decision": str(self.outcome.decision),
            "reason": str(self.outcome.reason),
        }
        if self.outcome.freeze:
            then["freeze"] = True
        return {
            "id": self.id,
            "when": _condition_to_dict(self.condition),
            "then": then,
            "stop": self.stop,
        }


def _condition_to_dict(condition: Condition) -> dict[str, Any]:
    """Render one condition node in the shape Rule Language section 1.3 defines.

    Args:
        condition: The node to render.

    Returns:
        A JSON-serialisable dictionary.
    """
    if isinstance(condition, Leaf):
        return {"fact": condition.fact, "op": condition.op, "value": condition.value}
    if isinstance(condition, All):
        return {"all": [_condition_to_dict(child) for child in condition.children]}
    if isinstance(condition, Any_):
        return {"any": [_condition_to_dict(child) for child in condition.children]}
    if isinstance(condition, Not):
        return {"not": _condition_to_dict(condition.child)}
    raise TypeError(f"not a condition: {condition!r}")


@dataclass(frozen=True, slots=True)
class CompiledRuleset:
    """The live ruleset of a night: a version, a default and compiled rules.

    The rules are sorted by ``(priority, id)`` ascending, because Rule Language
    section 1.2 says "**Lower is evaluated first**. Ties are broken by id in
    ascending code-point order."
    """

    version: str
    default_decision: Decision
    default_reason: ReasonCode
    rules: tuple[CompiledRule, ...] = field(default_factory=tuple)

    @classmethod
    def from_rules(
        cls,
        version: str,
        default_decision: Decision,
        default_reason: ReasonCode,
        rules: list[CompiledRule],
    ) -> CompiledRuleset:
        """Build a ruleset, sorting its rules into evaluation order.

        Args:
            version: The ruleset version.
            default_decision: The decision used when no rule matches.
            default_reason: The reason used when no rule matches.
            rules: The compiled rules, in any order.

        Returns:
            A ruleset whose rules are sorted by ``(priority, id)`` ascending.
        """
        return cls(
            version=version,
            default_decision=default_decision,
            default_reason=default_reason,
            rules=tuple(sorted(rules, key=lambda rule: (rule.priority, rule.id))),
        )

    def enabled_rules(self) -> tuple[CompiledRule, ...]:
        """The rules that are actually evaluated.

        Rule Language section 1.2: "``enabled: false`` - the rule is skipped
        completely." A disabled rule's facts are not read and do not appear in the
        response's ``facts`` map.

        Returns:
            The enabled rules, in evaluation order.
        """
        return tuple(rule for rule in self.rules if rule.enabled)


@dataclass(frozen=True, slots=True)
class Event:
    """One event from the grader: the envelope plus its type-specific fields.

    Problem Statement section 7.1: "Every request is one JSON object: an envelope
    that every event has, plus the fields of its type."

    The envelope is ``session_id``, ``seq``, ``type``, ``ts`` and ``received_at``.
    Every other field is optional at this level, because which ones are present
    depends on ``type`` - and because "Fields that are not listed in this document
    may appear on any event. Ignore them." (section 7.2)

    The accessors below return None for a field the event does not carry. That is
    what Rule Language section 1.5 means by a fact being *missing*, and it is
    different from a field present with an empty-string value, which is present.
    """

    session_id: str
    seq: int
    type: str
    ts: datetime
    received_at: datetime
    customer: Customer | None = None
    account_id: str | None = None
    amount: int | None = None
    memo: str | None = None
    device_id: str | None = None
    old_device_id: str | None = None
    new_device_id: str | None = None
    geo: str | None = None
    rail: str | None = None
    card_id: str | None = None
    agent_id: str | None = None
    merchant: Merchant | None = None
    beneficiary: Beneficiary | None = None
    counterparty: Counterparty | None = None
    entry_mode: str | None = None
    biller_category: str | None = None
    source: str | None = None
    source_country: str | None = None
    success: bool | None = None
    method: str | None = None
    ref_seq: int | None = None
    verdict: str | None = None
    config: SessionConfig | None = None
    rules: dict[str, Any] | None = None

    @property
    def customer_id(self) -> str | None:
        """The customer's id, or None if the event carries no customer block.

        Used as the key for the features that are scoped to a customer
        (``customer.id``), e.g. ``f.failed_logins_45m``.
        """
        return self.customer.id if self.customer is not None else None

    @property
    def counterparty_account_id(self) -> str | None:
        """The payee's account id, or None if this is not a transfer.

        The key for the payee-scoped features (``counterparty.account_id``), e.g.
        ``f.cp_senders_30m``.
        """
        return self.counterparty.account_id if self.counterparty is not None else None

    def to_json(self) -> dict[str, Any]:
        """The event as a JSON-shaped dictionary.

        This is the wire shape of the event, used to hash a delivery: two
        deliveries of the same event must produce the same dictionary, so the
        nested blocks are rendered in their wire form and the timestamps are
        rendered in the pack's fixed format.

        A field that the event does not carry is simply absent, which is what
        distinguishes "the field is missing" from "the field is null".

        Returns:
            A JSON-serialisable dictionary.
        """
        payload: dict[str, Any] = {
            "session_id": self.session_id,
            "seq": self.seq,
            "type": self.type,
            "ts": self.ts.isoformat(),
            "received_at": self.received_at.isoformat(),
        }

        if self.customer is not None:
            payload["customer"] = {
                "id": self.customer.id,
                "segment": self.customer.segment,
                "age_band": self.customer.age_band,
                "account_age_days": self.customer.account_age_days,
                "last_active_days": self.customer.last_active_days,
                "avg_monthly_out": self.customer.avg_monthly_out,
                "home_geo": self.customer.home_geo,
            }
        if self.account_id is not None:
            payload["account_id"] = self.account_id
        if self.amount is not None:
            payload["amount"] = self.amount
        if self.memo is not None:
            payload["memo"] = self.memo
        if self.device_id is not None:
            payload["device_id"] = self.device_id
        if self.old_device_id is not None:
            payload["old_device_id"] = self.old_device_id
        if self.new_device_id is not None:
            payload["new_device_id"] = self.new_device_id
        if self.geo is not None:
            payload["geo"] = self.geo
        if self.rail is not None:
            payload["rail"] = self.rail
        if self.card_id is not None:
            payload["card_id"] = self.card_id
        if self.agent_id is not None:
            payload["agent_id"] = self.agent_id
        if self.merchant is not None:
            payload["merchant"] = {
                "id": self.merchant.id,
                "category": self.merchant.category,
                "country": self.merchant.country,
            }
        if self.beneficiary is not None:
            payload["beneficiary"] = {
                "account_id": self.beneficiary.account_id,
                "bank": self.beneficiary.bank,
                "name": self.beneficiary.name,
            }
        if self.counterparty is not None:
            payload["counterparty"] = {
                "account_id": self.counterparty.account_id,
                "bank": self.counterparty.bank,
                "name": self.counterparty.name,
                "first_seen": self.counterparty.first_seen,
            }
        if self.entry_mode is not None:
            payload["entry_mode"] = self.entry_mode
        if self.biller_category is not None:
            payload["biller_category"] = self.biller_category
        if self.source is not None:
            payload["source"] = self.source
        if self.source_country is not None:
            payload["source_country"] = self.source_country
        if self.success is not None:
            payload["success"] = self.success
        if self.method is not None:
            payload["method"] = self.method
        if self.ref_seq is not None:
            payload["ref_seq"] = self.ref_seq
        if self.verdict is not None:
            payload["verdict"] = self.verdict
        if self.config is not None:
            payload["config"] = {
                "night_start": self.config.night_start.isoformat(),
                "night_end": self.config.night_end.isoformat(),
                "hold_capacity_per_hour": self.config.hold_capacity_per_hour,
                "gap_timeout_ms": self.config.gap_timeout_ms,
                "accounts": [
                    {
                        "account_id": account.account_id,
                        "customer_id": account.customer_id,
                        "balance": account.balance,
                    }
                    for account in self.config.accounts
                ],
                "rules": self.config.rules,
            }
        if self.rules is not None:
            payload["rules"] = self.rules
        return payload


#: The event types the pack defines (Problem Statement section 7.3).
EVENT_TYPES: frozenset[str] = frozenset(
    {
        "ANALYST_VERDICT",
        "BENEFICIARY_ADD",
        "BILL_PAY",
        "CARD_TXN",
        "DEVICE_CHANGE",
        "LOGIN",
        "MFS_CASHOUT",
        "PASSWORD_RESET",
        "REMITTANCE_IN",
        "RULES_UPDATE",
        "SALARY_CREDIT",
        "SESSION_END",
        "SESSION_START",
        "SIM_SWAP",
        "TRANSFER",
    }
)

#: The event types that take money OUT of the customer's account.
#:
#: Problem Statement section 10.1: "Only two event types bring money into an
#: account: SALARY_CREDIT and REMITTANCE_IN. Every other event type that carries an
#: amount takes money out of the customer's account; this document calls those
#: **money-out events**."
MONEY_OUT_TYPES: frozenset[str] = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})

#: The event types that bring money IN.
MONEY_IN_TYPES: frozenset[str] = frozenset({"SALARY_CREDIT", "REMITTANCE_IN"})


def is_money_event(event_type: str) -> bool:
    """Whether an event type carries money in or out.

    Problem Statement section 10.1: "Only two event types bring money into an
    account: SALARY_CREDIT and REMITTANCE_IN. Every other event type that carries an
    amount takes money out."

    Args:
        event_type: The event's ``type``.

    Returns:
        True if the event is a money event of either direction.
    """
    return event_type in MONEY_OUT_TYPES or event_type in MONEY_IN_TYPES


def is_money_in(event_type: str) -> bool:
    """Whether an event type brings money in.

    Args:
        event_type: The event's ``type``.

    Returns:
        True for SALARY_CREDIT and REMITTANCE_IN.
    """
    return event_type in MONEY_IN_TYPES


def is_money_out(event_type: str) -> bool:
    """Whether an event type takes money out.

    Args:
        event_type: The event's ``type``.

    Returns:
        True for TRANSFER, MFS_CASHOUT, CARD_TXN and BILL_PAY.
    """
    return event_type in MONEY_OUT_TYPES


__all__ = [
    "EVENT_TYPES",
    "MONEY_IN_TYPES",
    "MONEY_OUT_TYPES",
    "Account",
    "All",
    "Any_",
    "Beneficiary",
    "CompiledRule",
    "CompiledRuleset",
    "Condition",
    "Counterparty",
    "Customer",
    "Decision",
    "Event",
    "Leaf",
    "Merchant",
    "Not",
    "Outcome",
    "ReasonCode",
    "Rule",
    "RuleSet",
    "SessionConfig",
    "is_money_event",
    "is_money_in",
    "is_money_out",
]
