"""Tests for the data model.

The important properties are the ones the pack pins down exactly: the compiled
rule JSON must match Rule Language section 1.7, rules must sort into evaluation
order, and an absent event field must be *missing* rather than defaulted.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nightwatch.core.clock import parse_timestamp
from nightwatch.core.types import (
    EVENT_TYPES,
    MONEY_IN_TYPES,
    MONEY_OUT_TYPES,
    Account,
    All,
    Any_,
    CompiledRule,
    CompiledRuleset,
    Counterparty,
    Customer,
    Decision,
    Leaf,
    Merchant,
    Not,
    Outcome,
    ReasonCode,
    Rule,
    RuleSet,
    SessionConfig,
    is_money_event,
    is_money_in,
    is_money_out,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


class TestDecisionAndReasonCode:
    """Problem Statement section 8.2 and 8.3."""

    def test_decision_values(self) -> None:
        assert Decision.APPROVE == "APPROVE"
        assert Decision.HOLD == "HOLD"
        assert Decision.DECLINE == "DECLINE"
        assert Decision.ACK == "ACK"

    def test_reason_code_values(self) -> None:
        assert ReasonCode.ACCOUNT_TAKEOVER == "ACCOUNT_TAKEOVER"
        assert ReasonCode.MULE_ACTIVITY == "MULE_ACTIVITY"
        assert ReasonCode.SOCIAL_ENGINEERING_SCAM == "SOCIAL_ENGINEERING_SCAM"
        assert ReasonCode.CARD_TESTING == "CARD_TESTING"
        assert ReasonCode.DORMANT_REACTIVATION == "DORMANT_REACTIVATION"
        assert ReasonCode.NONE == "NONE"

    def test_system_reason_codes(self) -> None:
        """Section 8.3: "System codes (set by the pipeline, never by rules)." """
        assert ReasonCode.ACCOUNT_FROZEN == "ACCOUNT_FROZEN"
        assert ReasonCode.INSUFFICIENT_FUNDS == "INSUFFICIENT_FUNDS"
        assert ReasonCode.HOLD_CAPACITY_EXCEEDED == "HOLD_CAPACITY_EXCEEDED"

    def test_enums_serialise_as_their_value(self) -> None:
        """A StrEnum must land in JSON as the bare string, not as a repr."""
        assert json.dumps({"d": Decision.HOLD}) == '{"d": "HOLD"}'
        assert json.dumps({"r": ReasonCode.NONE}) == '{"r": "NONE"}'


class TestEventTypes:
    """Problem Statement section 7.3 lists fifteen event types."""

    def test_the_event_type_set(self) -> None:
        assert (
            frozenset(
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
            == EVENT_TYPES
        )

    def test_money_direction(self) -> None:
        """Section 10.1: only SALARY_CREDIT and REMITTANCE_IN bring money in."""
        assert frozenset({"SALARY_CREDIT", "REMITTANCE_IN"}) == MONEY_IN_TYPES
        assert frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"}) == MONEY_OUT_TYPES
        assert is_money_in("SALARY_CREDIT") is True
        assert is_money_in("TRANSFER") is False
        assert is_money_out("TRANSFER") is True
        assert is_money_out("SALARY_CREDIT") is False

    def test_non_money_types(self) -> None:
        for event_type in ("LOGIN", "SIM_SWAP", "SESSION_START", "SESSION_END"):
            assert is_money_event(event_type) is False

    def test_money_in_and_money_out_do_not_overlap(self) -> None:
        assert MONEY_IN_TYPES.isdisjoint(MONEY_OUT_TYPES)


class TestEvent:
    """Rule Language section 1.5: "A path absent from this event, or whose value is
    null, is missing. An empty string "" is present." """

    def test_absent_fields_are_none(self) -> None:
        from nightwatch.core.types import Event

        event = Event(
            session_id="S-014",
            seq=1,
            type="SESSION_START",
            ts=parse_timestamp("2026-12-10T22:30:00+06:00"),
            received_at=parse_timestamp("2026-12-10T22:30:00+06:00"),
        )
        assert event.account_id is None
        assert event.amount is None
        assert event.customer is None
        assert event.customer_id is None
        assert event.counterparty_account_id is None
        assert event.memo is None

    def test_a_present_empty_string_is_not_none(self) -> None:
        from nightwatch.core.types import Event

        event = Event(
            session_id="S-014",
            seq=6,
            type="TRANSFER",
            ts=parse_timestamp("2026-12-10T23:20:00+06:00"),
            received_at=parse_timestamp("2026-12-10T23:20:03+06:00"),
            memo="",
        )
        assert event.memo == ""
        assert event.memo is not None

    def test_customer_id_comes_from_the_customer_block(self) -> None:
        from nightwatch.core.types import Event

        customer = Customer(
            id="C-113",
            segment="SALARIED",
            age_band="26-35",
            account_age_days=1460,
            last_active_days=1,
            avg_monthly_out=30000,
            home_geo="Rajshahi",
        )
        event = Event(
            session_id="S-014",
            seq=6,
            type="TRANSFER",
            ts=parse_timestamp("2026-12-10T23:20:00+06:00"),
            received_at=parse_timestamp("2026-12-10T23:20:03+06:00"),
            customer=customer,
        )
        assert event.customer_id == "C-113"

    def test_counterparty_account_id_comes_from_the_payee_block(self) -> None:
        from nightwatch.core.types import Event

        event = Event(
            session_id="S-014",
            seq=6,
            type="TRANSFER",
            ts=parse_timestamp("2026-12-10T23:20:00+06:00"),
            received_at=parse_timestamp("2026-12-10T23:20:03+06:00"),
            counterparty=Counterparty(
                account_id="X-771",
                bank="Eastern Bank",
                name="Rakib Traders",
                first_seen=None,
            ),
        )
        assert event.counterparty_account_id == "X-771"

    def test_a_counterparty_with_null_first_seen_is_still_present(self) -> None:
        """Section 7.6: "The key itself is required" - null means never paid."""
        counterparty = Counterparty(
            account_id="X-771", bank="Eastern Bank", name="Rakib Traders", first_seen=None
        )
        assert counterparty.first_seen is None

    def test_the_event_is_frozen(self) -> None:
        from nightwatch.core.types import Event

        event = Event(
            session_id="S-014",
            seq=1,
            type="SESSION_START",
            ts=parse_timestamp("2026-12-10T22:30:00+06:00"),
            received_at=parse_timestamp("2026-12-10T22:30:00+06:00"),
        )
        with pytest.raises((AttributeError, TypeError)):
            event.seq = 2  # type: ignore[misc]


class TestRuleSet:
    """Rule Language section 1.2."""

    def test_parses_the_night_0_ruleset(self) -> None:
        """The R-1 ruleset of Night 0, exactly as the grader sends it."""
        from tests.fixtures import night0

        ruleset = RuleSet.from_json(night0.ruleset_R1())
        assert ruleset.version == "R-1"
        assert ruleset.default_decision == Decision.APPROVE
        assert ruleset.default_reason == ReasonCode.NONE
        assert len(ruleset.rules) == 1
        rule = ruleset.rules[0]
        assert rule.id == "R-ATO-02"
        assert rule.priority == 10
        assert rule.enabled is True
        assert rule.text == night0.english("R-ATO-02", "R-1")

    def test_parses_the_night_0_ruleset_update(self) -> None:
        from tests.fixtures import night0

        ruleset = RuleSet.from_json(night0.ruleset_R2())
        assert ruleset.version == "R-2"
        assert [rule.id for rule in ruleset.rules] == ["R-ATO-02", "R-ATO-03"]
        assert [rule.priority for rule in ruleset.rules] == [10, 20]


class TestCompiledRule:
    """Rule Language section 1.1: the compiled rule shape."""

    def test_to_dict_matches_the_shape_the_pdf_prints(self) -> None:
        from tests.fixtures import night0

        compiled = CompiledRule(
            id="R-ATO-02",
            priority=10,
            enabled=True,
            condition=All(
                children=(
                    Leaf(fact="f.mins_since_sim_swap", op="lte", value=60),
                    Leaf(fact="counterparty.is_new", op="eq", value=True),
                    Any_(
                        children=(
                            Leaf(fact="event.amount", op="gte", value=50000),
                            Leaf(fact="f.out_count_10m", op="gte", value=1),
                        )
                    ),
                )
            ),
            outcome=Outcome(
                decision=Decision.DECLINE,
                reason=ReasonCode.ACCOUNT_TAKEOVER,
                freeze=True,
            ),
            stop=True,
        )
        assert compiled.to_dict() == night0.COMPILED_R_ATO_02_R2

    def test_to_dict_matches_the_pdf_for_r_ato_03(self) -> None:
        from tests.fixtures import night0

        compiled = CompiledRule(
            id="R-ATO-03",
            priority=20,
            enabled=True,
            condition=All(
                children=(
                    Leaf(fact="f.failed_logins_45m", op="gte", value=2),
                    Leaf(fact="f.mins_since_sim_swap", op="lte", value=60),
                )
            ),
            outcome=Outcome(
                decision=Decision.HOLD, reason=ReasonCode.ACCOUNT_TAKEOVER, freeze=False
            ),
            stop=False,
        )
        assert compiled.to_dict() == night0.COMPILED_R_ATO_03_R2

    def test_to_dict_is_json_serialisable(self) -> None:
        compiled = CompiledRule(
            id="R-X",
            priority=1,
            enabled=True,
            condition=Not(child=Leaf(fact="event.memo", op="is_missing", value=None)),
            outcome=Outcome(decision=Decision.APPROVE, reason=ReasonCode.NONE),
            stop=False,
        )
        assert json.loads(json.dumps(compiled.to_dict())) == compiled.to_dict()

    def test_the_nesting_order_is_preserved(self) -> None:
        """The `any` is the third child of the `all`, not hoisted."""
        compiled = CompiledRule(
            id="R-ATO-02",
            priority=10,
            enabled=True,
            condition=All(
                children=(
                    Leaf(fact="f.mins_since_sim_swap", op="lte", value=60),
                    Leaf(fact="counterparty.is_new", op="eq", value=True),
                    Any_(
                        children=(
                            Leaf(fact="event.amount", op="gte", value=50000),
                            Leaf(fact="f.out_count_10m", op="gte", value=1),
                        )
                    ),
                )
            ),
            outcome=Outcome(
                decision=Decision.DECLINE,
                reason=ReasonCode.ACCOUNT_TAKEOVER,
                freeze=True,
            ),
            stop=True,
        )
        assert isinstance(compiled.condition, All)
        assert isinstance(compiled.condition.children[2], Any_)


class TestCompiledRuleset:
    """Rule Language section 1.2: "Lower is evaluated first. Ties are broken by id
    in ascending code-point order." """

    @staticmethod
    def _rule(rule_id: str, priority: int, enabled: bool = True) -> CompiledRule:
        return CompiledRule(
            id=rule_id,
            priority=priority,
            enabled=enabled,
            condition=Leaf(fact="event.amount", op="gte", value=1),
            outcome=Outcome(decision=Decision.APPROVE, reason=ReasonCode.NONE),
            stop=False,
        )

    def test_sorts_by_priority_then_id(self) -> None:
        ruleset = CompiledRuleset.from_rules(
            version="R-1",
            default_decision=Decision.APPROVE,
            default_reason=ReasonCode.NONE,
            rules=[
                self._rule("R-C", 20),
                self._rule("R-B", 10),
                self._rule("R-A", 10),
            ],
        )
        assert [rule.id for rule in self._rules(ruleset)] == ["R-A", "R-B", "R-C"]

    @staticmethod
    def _rules(ruleset: CompiledRuleset) -> tuple[CompiledRule, ...]:
        return ruleset.rules

    def test_a_disabled_rule_is_skipped_completely(self) -> None:
        """Section 1.2: "enabled: false - the rule is skipped completely." """
        ruleset = CompiledRuleset.from_rules(
            version="R-1",
            default_decision=Decision.APPROVE,
            default_reason=ReasonCode.NONE,
            rules=[self._rule("R-A", 10), self._rule("R-B", 20, enabled=False)],
        )
        assert [rule.id for rule in ruleset.rules] == ["R-A", "R-B"]
        assert [rule.id for rule in ruleset.enabled_rules()] == ["R-A"]

    def test_ties_break_on_id_in_codepoint_order(self) -> None:
        ruleset = CompiledRuleset.from_rules(
            version="R-1",
            default_decision=Decision.APPROVE,
            default_reason=ReasonCode.NONE,
            rules=[self._rule("R-B", 10), self._rule("R-A", 10)],
        )
        assert [rule.id for rule in ruleset.rules] == ["R-A", "R-B"]


class TestConfigBlocks:
    """Problem Statement sections 7.5 to 7.7."""

    def test_the_night_0_config_parses(self) -> None:
        from tests.fixtures import night0

        raw = night0.event(1)["config"]
        config = SessionConfig(
            night_start=parse_timestamp(raw["night_start"]),
            night_end=parse_timestamp(raw["night_end"]),
            hold_capacity_per_hour=raw["hold_capacity_per_hour"],
            gap_timeout_ms=raw["gap_timeout_ms"],
            accounts=tuple(
                Account(
                    account_id=account["account_id"],
                    customer_id=account["customer_id"],
                    balance=account["balance"],
                )
                for account in raw["accounts"]
            ),
            rules=raw["rules"],
        )
        assert config.hold_capacity_per_hour == 5
        assert config.gap_timeout_ms == 1500
        assert len(config.accounts) == 1
        assert config.accounts[0].account_id == "A-113"
        assert config.accounts[0].balance == 80000

    def test_the_merchant_block(self) -> None:
        merchant = Merchant(id="M-1", category="GROCERY", country="BD")
        assert merchant.category == "GROCERY"

    def test_a_rule_carries_its_english_text(self) -> None:
        rule = Rule(id="R-A", priority=10, enabled=True, text="Decline it.")
        assert rule.text == "Decline it."
