"""The decision pipeline: the seven steps, the money, the verdicts.

Why this exists: Problem Statement section 10.2 gives the pipeline exactly, and
section 11 scores "Consequences (Taka)" (12 marks), "Ledger" (10 marks) and
"Rule engine" (14 marks) on it. These tests walk the seven steps in order and
check that each one does what the pack says.

The pipeline, quoted from section 10.2:

    "Every valid, new money event goes through these steps in this order. The
    first step that produces a response ends the pipeline, except that steps
    5-7 always follow step 4.

    1. Money coming in. Credit the amount; respond APPROVE with ["NONE"]. No
       rules.
    2. Frozen account. account_id is frozen: DECLINE with ["ACCOUNT_FROZEN"].
    3. Funds. Available balance lower than amount: DECLINE with
       ["INSUFFICIENT_FUNDS"].
    4. Rule engine. Evaluate the live ruleset (Rule Language section 1).
    5. Hold capacity. The decision is HOLD and this hour's capacity is used
       up: the decision becomes APPROVE and reason_codes becomes
       ["HOLD_CAPACITY_EXCEEDED"]. matched_rules does not change.
    6. Freeze. The final decision is DECLINE and any matched DECLINE rule has
       "freeze": true: actions = [{"type":"FREEZE", "account_id":<account_id>}]
       and the account is frozen. Otherwise actions = [].
    7. Apply and store. Apply the money effect, set balance_after, and store
       the response under its seq."

And section 10.4, for the verdicts:

    "If your stored decision for that event was HOLD and the hold is still
    open: FRAUD returns the reserved amount to the sender (released); LEGIT
    turns the reservation into a final debit (captured), and on an INTERNAL
    transfer credits the receiving account. In every other case the verdict
    has no money effect."
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from nightwatch.core.clock import parse_timestamp
from nightwatch.core.dispatch import NightDispatcher
from nightwatch.core.pipeline import process_event
from nightwatch.core.types import (
    Account,
    Counterparty,
    Customer,
    Event,
    SessionConfig,
)
from nightwatch.state.session import SessionState
from nightwatch.state.store import SessionStore

# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

CUSTOMER = Customer(
    id="C-113",
    segment="SALARIED",
    age_band="26-35",
    account_age_days=1460,
    last_active_days=1,
    avg_monthly_out=30000,
    home_geo="Rajshahi",
)

#: A rule that HOLDS a transfer of 10000 Taka or more.
HOLD_RULE = (
    "If the amount is 10000 Taka or more, hold it for the analysts as a mule "
    "activity, and keep checking the rest."
)

#: A rule that DECLINES a transfer of 10000 Taka or more and freezes the
#: account.
DECLINE_RULE = (
    "If the amount is 10000 Taka or more, decline it as an account takeover, "
    "freeze the account, and don't check any further rules."
)


def make_config(
    hold_capacity_per_hour: int = 5,
    accounts: tuple[Account, ...] | None = None,
    rules: dict | None = None,
    gap_timeout_ms: int = 1500,
) -> SessionConfig:
    if accounts is None:
        accounts = (Account(account_id="A-113", customer_id="C-113", balance=80000),)
    if rules is None:
        rules = {
            "version": "R-1",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [],
        }
    return SessionConfig(
        night_start=parse_timestamp("2026-12-10T22:30:00+06:00"),
        night_end=parse_timestamp("2026-12-11T04:00:00+06:00"),
        hold_capacity_per_hour=hold_capacity_per_hour,
        gap_timeout_ms=gap_timeout_ms,
        accounts=accounts,
        rules=rules,
    )


def ruleset(*texts: str) -> dict:
    """A ruleset holding the given English rules."""
    return {
        "version": "R-1",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {"id": f"R-{index}", "priority": index * 10, "enabled": True, "text": text}
            for index, text in enumerate(texts, start=1)
        ],
    }


def start_event(config: SessionConfig, session_id: str = "S-014") -> Event:
    return Event(
        session_id=session_id,
        seq=1,
        type="SESSION_START",
        ts=parse_timestamp("2026-12-10T22:30:00+06:00"),
        received_at=parse_timestamp("2026-12-10T22:30:00+06:00"),
        config=config,
    )


def money_out_event(
    seq: int,
    amount: int,
    event_type: str = "MFS_CASHOUT",
    ts: str = "2026-12-10T23:20:00+06:00",
    session_id: str = "S-014",
    account_id: str = "A-113",
    rail: str | None = None,
    counterparty: Counterparty | None = None,
) -> Event:
    return Event(
        session_id=session_id,
        seq=seq,
        type=event_type,
        ts=parse_timestamp(ts),
        received_at=parse_timestamp(ts),
        customer=CUSTOMER,
        account_id=account_id,
        amount=amount,
        rail=rail,
        counterparty=counterparty,
    )


def money_in_event(
    seq: int,
    amount: int,
    event_type: str = "SALARY_CREDIT",
    ts: str = "2026-12-10T23:20:00+06:00",
    session_id: str = "S-014",
    account_id: str = "A-113",
) -> Event:
    return Event(
        session_id=session_id,
        seq=seq,
        type=event_type,
        ts=parse_timestamp(ts),
        received_at=parse_timestamp(ts),
        customer=CUSTOMER,
        account_id=account_id,
        amount=amount,
        source="ACME" if event_type == "SALARY_CREDIT" else None,
        source_country="BD" if event_type == "REMITTANCE_IN" else None,
    )


def verdict_event(
    seq: int,
    ref_seq: int,
    verdict: str,
    session_id: str = "S-014",
) -> Event:
    return Event(
        session_id=session_id,
        seq=seq,
        type="ANALYST_VERDICT",
        ts=parse_timestamp("2026-12-11T00:00:00+06:00"),
        received_at=parse_timestamp("2026-12-11T00:00:00+06:00"),
        ref_seq=ref_seq,
        verdict=verdict,
    )


def opened_session(config: SessionConfig | None = None) -> SessionState:
    """A session with its accounts open and its ruleset compiled."""
    from nightwatch.compile.compiler import compile_ruleset

    state = SessionState(session_id="S-014")
    used = config if config is not None else make_config()
    state.apply_config(used)
    state.ruleset = compile_ruleset(used.rules)
    state.ruleset_version = state.ruleset.version
    return state


# ---------------------------------------------------------------------------
# Step 1: money coming in
# ---------------------------------------------------------------------------


class TestMoneyIn:
    """Step 1: money coming in is credited and approved without any rules."""

    def test_money_in_is_credited_and_approved(self):
        state = opened_session()
        response = process_event(state, money_in_event(2, 5000))
        assert response["decision"] == "APPROVE"
        assert response["reason_codes"] == ["NONE"]
        assert response["matched_rules"] == []
        assert response["balance_after"] == 85000
        assert state.accounts["A-113"].balance == 85000

    def test_money_in_carries_no_facts(self):
        state = opened_session()
        response = process_event(state, money_in_event(2, 5000))
        assert "facts" not in response

    def test_money_in_is_credited_into_a_frozen_account(self):
        state = opened_session()
        state.accounts["A-113"].frozen = True
        response = process_event(state, money_in_event(2, 5000))
        assert response["decision"] == "APPROVE"
        assert state.accounts["A-113"].balance == 85000

    def test_a_remittance_is_money_in_too(self):
        state = opened_session()
        response = process_event(state, money_in_event(2, 5000, event_type="REMITTANCE_IN"))
        assert response["decision"] == "APPROVE"
        assert state.accounts["A-113"].balance == 85000


# ---------------------------------------------------------------------------
# Step 2: the frozen account
# ---------------------------------------------------------------------------


class TestFrozenAccount:
    """Step 2: a frozen account declines its money-out events."""

    def test_a_money_out_from_a_frozen_account_is_declined(self):
        state = opened_session()
        state.accounts["A-113"].frozen = True
        response = process_event(state, money_out_event(2, 1000))
        assert response["decision"] == "DECLINE"
        assert response["reason_codes"] == ["ACCOUNT_FROZEN"]

    def test_a_frozen_decline_has_no_matched_rules_and_no_actions(self):
        state = opened_session()
        state.accounts["A-113"].frozen = True
        response = process_event(state, money_out_event(2, 1000))
        assert response["matched_rules"] == []
        assert response["actions"] == []

    def test_a_frozen_decline_changes_no_money(self):
        state = opened_session()
        state.accounts["A-113"].frozen = True
        process_event(state, money_out_event(2, 1000))
        assert state.accounts["A-113"].balance == 80000

    def test_a_freeze_cannot_be_undone_by_the_pipeline(self):
        state = opened_session()
        state.accounts["A-113"].frozen = True
        process_event(state, money_out_event(2, 1000))
        assert state.accounts["A-113"].frozen is True


# ---------------------------------------------------------------------------
# Step 3: the funds
# ---------------------------------------------------------------------------


class TestInsufficientFunds:
    """Step 3: not enough money declines the event."""

    def test_an_amount_above_the_available_balance_is_declined(self):
        state = opened_session()
        response = process_event(state, money_out_event(2, 100000))
        assert response["decision"] == "DECLINE"
        assert response["reason_codes"] == ["INSUFFICIENT_FUNDS"]

    def test_an_insufficient_funds_decline_has_no_matched_rules(self):
        state = opened_session()
        response = process_event(state, money_out_event(2, 100000))
        assert response["matched_rules"] == []
        assert response["actions"] == []

    def test_an_insufficient_funds_decline_changes_no_money(self):
        state = opened_session()
        process_event(state, money_out_event(2, 100000))
        assert state.accounts["A-113"].balance == 80000

    def test_an_amount_exactly_equal_to_the_balance_is_allowed(self):
        state = opened_session()
        response = process_event(state, money_out_event(2, 80000))
        assert response["decision"] == "APPROVE"
        assert response["balance_after"] == 0


# ---------------------------------------------------------------------------
# Step 4 and 7: the rule engine and the money effect
# ---------------------------------------------------------------------------


class TestRuleEngine:
    """Step 4: the live ruleset decides."""

    def test_a_matching_rule_holds_the_event(self):
        state = opened_session(make_config(rules=ruleset(HOLD_RULE)))
        response = process_event(state, money_out_event(2, 15000))
        assert response["decision"] == "HOLD"
        assert response["reason_codes"] == ["MULE_ACTIVITY"]
        assert response["matched_rules"] == ["R-1"]

    def test_a_non_matching_rule_leaves_the_default(self):
        state = opened_session(make_config(rules=ruleset(HOLD_RULE)))
        response = process_event(state, money_out_event(2, 500))
        assert response["decision"] == "APPROVE"
        assert response["reason_codes"] == ["NONE"]
        assert response["matched_rules"] == []

    def test_an_approved_money_out_debits_the_amount(self):
        state = opened_session()
        response = process_event(state, money_out_event(2, 1000))
        assert response["decision"] == "APPROVE"
        assert response["balance_after"] == 79000
        assert state.accounts["A-113"].balance == 79000

    def test_a_held_money_out_reserves_the_amount(self):
        state = opened_session(make_config(rules=ruleset(HOLD_RULE)))
        response = process_event(state, money_out_event(2, 15000))
        assert response["decision"] == "HOLD"
        assert response["balance_after"] == 65000
        assert state.accounts["A-113"].balance == 80000
        assert state.accounts["A-113"].reserved == 15000

    def test_a_declined_money_out_changes_nothing(self):
        state = opened_session(make_config(rules=ruleset(DECLINE_RULE)))
        response = process_event(state, money_out_event(2, 15000))
        assert response["decision"] == "DECLINE"
        assert response["balance_after"] == 80000
        assert state.accounts["A-113"].balance == 80000

    def test_the_facts_map_carries_what_the_rules_read(self):
        state = opened_session(
            make_config(
                rules=ruleset(
                    "If the customer's SIM was swapped 60 minutes ago or less, "
                    "hold it for the analysts as an account takeover, and keep "
                    "checking the rest."
                )
            )
        )
        response = process_event(state, money_out_event(2, 15000))
        assert "f.mins_since_sim_swap" in response["facts"]

    def test_the_facts_map_has_no_event_fields(self):
        state = opened_session(
            make_config(
                rules=ruleset(
                    "If the amount is 10000 Taka or more, hold it for the "
                    "analysts as a mule activity, and keep checking the rest."
                )
            )
        )
        response = process_event(state, money_out_event(2, 15000))
        assert "event.amount" not in response["facts"]

    def test_every_money_event_carries_an_explanation(self):
        state = opened_session()
        response = process_event(state, money_out_event(2, 1000))
        assert response["explanation"]


class TestInternalTransfer:
    """An INTERNAL transfer moves money between two of the night's accounts."""

    def _session(self) -> SessionState:
        return opened_session(
            make_config(
                accounts=(
                    Account(account_id="A-113", customer_id="C-113", balance=80000),
                    Account(account_id="A-200", customer_id="C-200", balance=0),
                )
            )
        )

    def test_an_approved_internal_transfer_credits_the_receiver(self):
        state = self._session()
        response = process_event(
            state,
            money_out_event(
                2,
                5000,
                event_type="TRANSFER",
                rail="INTERNAL",
                counterparty=Counterparty(
                    account_id="A-200", bank="Byte City", name="Self", first_seen="2026-01-01"
                ),
            ),
        )
        assert response["decision"] == "APPROVE"
        assert state.accounts["A-200"].balance == 5000
        assert state.accounts["A-113"].balance == 75000

    def test_a_held_internal_transfer_does_not_credit_the_receiver(self):
        state = opened_session(
            make_config(
                rules=ruleset(HOLD_RULE),
                accounts=(
                    Account(account_id="A-113", customer_id="C-113", balance=80000),
                    Account(account_id="A-200", customer_id="C-200", balance=0),
                ),
            )
        )
        process_event(
            state,
            money_out_event(
                2,
                15000,
                event_type="TRANSFER",
                rail="INTERNAL",
                counterparty=Counterparty(
                    account_id="A-200", bank="Byte City", name="Self", first_seen="2026-01-01"
                ),
            ),
        )
        assert state.accounts["A-200"].balance == 0


# ---------------------------------------------------------------------------
# Step 5: the analyst capacity
# ---------------------------------------------------------------------------


class TestHoldCapacity:
    """Step 5: the hour's analyst capacity."""

    def _session(self, capacity: int = 2) -> SessionState:
        return opened_session(
            make_config(hold_capacity_per_hour=capacity, rules=ruleset(HOLD_RULE))
        )

    def test_a_hold_within_the_capacity_stays_a_hold(self):
        state = self._session(capacity=2)
        response = process_event(state, money_out_event(2, 15000))
        assert response["decision"] == "HOLD"

    def test_the_hold_past_the_capacity_becomes_an_approve(self):
        state = self._session(capacity=2)
        process_event(state, money_out_event(2, 15000))
        process_event(state, money_out_event(3, 15000))
        response = process_event(state, money_out_event(4, 15000))
        assert response["decision"] == "APPROVE"
        assert response["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]

    def test_the_capacity_exceeded_response_keeps_its_matched_rules(self):
        state = self._session(capacity=1)
        process_event(state, money_out_event(2, 15000))
        response = process_event(state, money_out_event(3, 15000))
        assert response["matched_rules"] == ["R-1"]

    def test_a_hold_turned_into_an_approve_still_moves_the_money(self):
        state = self._session(capacity=1)
        process_event(state, money_out_event(2, 15000))
        process_event(state, money_out_event(3, 15000))
        assert state.accounts["A-113"].balance == 65000
        assert state.accounts["A-113"].reserved == 15000

    def test_a_hold_in_another_hour_has_its_own_capacity(self):
        state = self._session(capacity=1)
        process_event(state, money_out_event(2, 15000, ts="2026-12-10T23:20:00+06:00"))
        response = process_event(state, money_out_event(3, 15000, ts="2026-12-11T00:20:00+06:00"))
        assert response["decision"] == "HOLD"

    def test_the_capacity_does_not_come_back_when_an_analyst_resolves_a_hold(self):
        state = self._session(capacity=1)
        process_event(state, money_out_event(2, 15000))
        process_event(state, verdict_event(3, 2, "FRAUD"))
        response = process_event(state, money_out_event(4, 15000))
        assert response["decision"] == "APPROVE"
        assert response["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]


# ---------------------------------------------------------------------------
# Step 6: the freeze
# ---------------------------------------------------------------------------


class TestFreezeAction:
    """Step 6: a DECLINE with a freeze rule freezes the account."""

    def test_a_freezing_decline_produces_a_freeze_action(self):
        state = opened_session(make_config(rules=ruleset(DECLINE_RULE)))
        response = process_event(state, money_out_event(2, 15000))
        assert response["decision"] == "DECLINE"
        assert response["actions"] == [{"type": "FREEZE", "account_id": "A-113"}]

    def test_the_freeze_action_freezes_the_account(self):
        state = opened_session(make_config(rules=ruleset(DECLINE_RULE)))
        process_event(state, money_out_event(2, 15000))
        assert state.accounts["A-113"].frozen is True

    def test_the_next_money_out_is_declined_as_frozen(self):
        state = opened_session(make_config(rules=ruleset(DECLINE_RULE)))
        process_event(state, money_out_event(2, 15000))
        response = process_event(state, money_out_event(3, 1000))
        assert response["reason_codes"] == ["ACCOUNT_FROZEN"]

    def test_money_coming_in_is_not_affected_by_a_freeze(self):
        state = opened_session(make_config(rules=ruleset(DECLINE_RULE)))
        process_event(state, money_out_event(2, 15000))
        response = process_event(state, money_in_event(3, 5000))
        assert response["decision"] == "APPROVE"
        assert state.accounts["A-113"].balance == 85000

    def test_a_decline_without_a_freeze_rule_produces_no_action(self):
        state = opened_session(
            make_config(
                rules=ruleset(
                    "If the amount is 10000 Taka or more, decline it as an "
                    "account takeover, and keep checking the rest."
                )
            )
        )
        response = process_event(state, money_out_event(2, 15000))
        assert response["decision"] == "DECLINE"
        assert response["actions"] == []
        assert state.accounts["A-113"].frozen is False


# ---------------------------------------------------------------------------
# Section 10.4: the analyst verdicts
# ---------------------------------------------------------------------------


class TestVerdicts:
    """A verdict releases or captures a hold."""

    def _held_session(self) -> SessionState:
        state = opened_session(make_config(rules=ruleset(HOLD_RULE)))
        process_event(state, money_out_event(2, 15000))
        return state

    def test_a_fraud_verdict_releases_the_money(self):
        state = self._held_session()
        process_event(state, verdict_event(3, 2, "FRAUD"))
        assert state.accounts["A-113"].balance == 80000
        assert state.accounts["A-113"].available == 80000
        assert state.accounts["A-113"].reserved == 0

    def test_a_legit_verdict_captures_the_money(self):
        state = self._held_session()
        process_event(state, verdict_event(3, 2, "LEGIT"))
        assert state.accounts["A-113"].balance == 65000
        assert state.accounts["A-113"].reserved == 0

    def test_a_verdict_is_answered_with_the_plain_ack(self):
        state = self._held_session()
        response = process_event(state, verdict_event(3, 2, "FRAUD"))
        assert response == {
            "decision": "ACK",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
        }

    def test_a_second_verdict_on_the_same_hold_changes_nothing(self):
        state = self._held_session()
        process_event(state, verdict_event(3, 2, "LEGIT"))
        process_event(state, verdict_event(4, 2, "FRAUD"))
        assert state.accounts["A-113"].balance == 65000

    def test_a_verdict_on_an_event_that_was_not_a_hold_has_no_effect(self):
        state = opened_session()
        process_event(state, money_out_event(2, 1000))
        process_event(state, verdict_event(3, 2, "FRAUD"))
        assert state.accounts["A-113"].balance == 79000

    def test_a_verdict_on_an_event_that_was_never_processed_has_no_effect(self):
        state = opened_session()
        process_event(state, verdict_event(3, 99, "FRAUD"))
        assert state.accounts["A-113"].balance == 80000

    def test_a_legit_verdict_credits_the_receiver_of_an_internal_transfer(self):
        state = opened_session(
            make_config(
                rules=ruleset(HOLD_RULE),
                accounts=(
                    Account(account_id="A-113", customer_id="C-113", balance=80000),
                    Account(account_id="A-200", customer_id="C-200", balance=0),
                ),
            )
        )
        process_event(
            state,
            money_out_event(
                2,
                15000,
                event_type="TRANSFER",
                rail="INTERNAL",
                counterparty=Counterparty(
                    account_id="A-200", bank="Byte City", name="Self", first_seen="2026-01-01"
                ),
            ),
        )
        process_event(state, verdict_event(3, 2, "LEGIT"))
        assert state.accounts["A-200"].balance == 15000
        assert state.accounts["A-113"].balance == 65000

    def test_a_fraud_verdict_marks_the_payee_as_a_fraudster(self):
        state = opened_session(make_config(rules=ruleset(HOLD_RULE)))
        process_event(
            state,
            money_out_event(
                2,
                15000,
                event_type="TRANSFER",
                rail="NPSB",
                counterparty=Counterparty(
                    account_id="X-771", bank="Eastern Bank", name="Rakib", first_seen=None
                ),
            ),
        )
        process_event(state, verdict_event(3, 2, "FRAUD"))
        assert "X-771" in state.confirmed_fraud_payees

    def test_a_fraud_verdict_marks_the_payee_even_when_nothing_was_held(self):
        state = opened_session()
        process_event(
            state,
            money_out_event(
                2,
                1000,
                event_type="TRANSFER",
                rail="NPSB",
                counterparty=Counterparty(
                    account_id="X-771", bank="Eastern Bank", name="Rakib", first_seen=None
                ),
            ),
        )
        process_event(state, verdict_event(3, 2, "FRAUD"))
        assert "X-771" in state.confirmed_fraud_payees


# ---------------------------------------------------------------------------
# Non-money events
# ---------------------------------------------------------------------------


class TestNonMoneyEvents:
    """A non-money event gets the plain ACK and nothing else."""

    def test_a_login_is_acked(self):
        state = opened_session()
        response = process_event(
            state,
            Event(
                session_id="S-014",
                seq=2,
                type="LOGIN",
                ts=parse_timestamp("2026-12-10T23:20:00+06:00"),
                received_at=parse_timestamp("2026-12-10T23:20:00+06:00"),
                customer=CUSTOMER,
                device_id="D-ff02",
                geo="Dhaka",
                success=False,
            ),
        )
        assert response == {
            "decision": "ACK",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
        }

    def test_a_non_money_event_has_no_balance_after(self):
        state = opened_session()
        response = process_event(
            state,
            Event(
                session_id="S-014",
                seq=2,
                type="SIM_SWAP",
                ts=parse_timestamp("2026-12-10T23:20:00+06:00"),
                received_at=parse_timestamp("2026-12-10T23:20:00+06:00"),
                customer=CUSTOMER,
            ),
        )
        assert "balance_after" not in response
        assert "facts" not in response


# ---------------------------------------------------------------------------
# Concurrency and isolation
# ---------------------------------------------------------------------------


class TestConcurrency:
    """Thirty requests across five sessions, with no cross-talk."""

    async def test_thirty_requests_across_five_sessions_lose_nothing(self):
        dispatcher = NightDispatcher(SessionStore())
        sessions = [f"S-{index}" for index in range(5)]

        async def open_session(session_id: str) -> None:
            await dispatcher.decide(start_event(make_config(), session_id=session_id))

        await asyncio.gather(*(open_session(session_id) for session_id in sessions))

        # Each session gets six money-out events of 1000 Taka, all of them
        # delivered at the same time.
        async def spend(session_id: str, seq: int) -> None:
            await dispatcher.decide(money_out_event(seq, 1000, session_id=session_id))

        tasks = [spend(session_id, seq) for session_id in sessions for seq in range(2, 8)]
        await asyncio.gather(*tasks)

        for session_id in sessions:
            state = dispatcher.store.get(session_id)
            assert state is not None
            assert state.accounts["A-113"].balance == 80000 - 6 * 1000
            assert len(state.history) == 7

    async def test_two_sessions_never_see_each_others_money(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(make_config(), session_id="S-A"))
        await dispatcher.decide(start_event(make_config(), session_id="S-B"))

        async def spend(session_id: str, seq: int) -> None:
            await dispatcher.decide(money_out_event(seq, 1000, session_id=session_id))

        await asyncio.gather(
            spend("S-A", 2),
            spend("S-A", 3),
            spend("S-A", 4),
            spend("S-B", 2),
            spend("S-B", 3),
            spend("S-B", 4),
        )

        first = dispatcher.store.get("S-A")
        second = dispatcher.store.get("S-B")
        assert first is not None
        assert second is not None
        assert first.accounts["A-113"].balance == 77000
        assert second.accounts["A-113"].balance == 77000
        assert first.responses is not second.responses

    async def test_one_session_does_not_block_another(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(make_config(), session_id="S-A"))
        await dispatcher.decide(start_event(make_config(gap_timeout_ms=2000), session_id="S-B"))

        # S-B is waiting for a gap that will never fill.
        waiting = asyncio.create_task(dispatcher.decide(money_out_event(3, 1000, session_id="S-B")))
        await asyncio.sleep(0.05)

        # S-A must finish while S-B is still waiting.
        await asyncio.wait_for(
            dispatcher.decide(money_out_event(2, 1000, session_id="S-A")), timeout=1
        )
        state = dispatcher.store.get("S-A")
        assert state is not None
        assert state.accounts["A-113"].balance == 79000

        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting

    async def test_interleaved_out_of_order_requests_lose_no_money(self):
        # Thirty requests, five sessions, every session's events delivered in
        # REVERSE seq order and all five sessions interleaved. Each request
        # therefore waits for its turn, and the money must still move exactly
        # once per event.
        dispatcher = NightDispatcher(SessionStore())
        sessions = [f"S-{index}" for index in range(5)]

        await asyncio.gather(
            *(
                dispatcher.decide(start_event(make_config(), session_id=session_id))
                for session_id in sessions
            )
        )

        requests: list[asyncio.Task[dict[str, Any]]] = []
        for seq in (7, 6, 5, 4, 3, 2):
            for session_id in sessions:
                requests.append(
                    asyncio.create_task(
                        dispatcher.decide(money_out_event(seq, 1000, session_id=session_id))
                    )
                )
        results = await asyncio.gather(*requests)

        # Every request got an answer, and every answer is its own.
        assert len(results) == 30
        assert all(response["decision"] == "APPROVE" for response in results)

        for session_id in sessions:
            state = dispatcher.store.get(session_id)
            assert state is not None
            account = state.accounts["A-113"]
            assert account.balance == 80000 - 6 * 1000
            assert account.available == 80000 - 6 * 1000
            assert [event.seq for event in state.history] == [1, 2, 3, 4, 5, 6, 7]
            assert sorted(state.responses) == [1, 2, 3, 4, 5, 6, 7]

    async def test_a_wave_of_out_of_order_requests_keeps_every_answer(self):
        # The grader's shape: a wave of events arrives out of order, each one
        # landing while the night is still waiting for the seq in front of it.
        # Every request must still get its OWN answer - the one for its own
        # seq, not the one for its neighbour.
        dispatcher = NightDispatcher(SessionStore())
        sessions = [f"S-{index}" for index in range(5)]

        await asyncio.gather(
            *(
                dispatcher.decide(start_event(make_config(), session_id=session_id))
                for session_id in sessions
            )
        )

        # The wave: seqs 5, 6 and 7 arrive before seqs 3 and 4.
        wave = [5, 6, 7, 3, 4]
        requests: dict[tuple[str, int], asyncio.Task[dict[str, Any]]] = {}
        for seq in wave:
            for session_id in sessions:
                requests[(session_id, seq)] = asyncio.create_task(
                    dispatcher.decide(money_out_event(seq, 1000, session_id=session_id))
                )
            await asyncio.sleep(0.005)

        for (session_id, seq), task in requests.items():
            response = await asyncio.wait_for(task, timeout=2)
            assert response["decision"] == "APPROVE"
            # The balance_after belongs to the request's OWN seq: each event
            # spends 1000 Taka, so the seq's answer reports the balance after
            # its own debit. The night processes seqs 3 to 7, so seq N leaves
            # 80000 - (N - 2) * 1000 behind.
            assert response["balance_after"] == 80000 - (seq - 2) * 1000, f"{session_id} seq {seq}"

        for session_id in sessions:
            state = dispatcher.store.get(session_id)
            assert state is not None
            assert [event.seq for event in state.history] == [1, 3, 4, 5, 6, 7]
            assert state.accounts["A-113"].balance == 80000 - 5 * 1000


class TestStoredResponses:
    """The response is stored under its seq and replayed verbatim."""

    async def test_the_response_is_stored_under_its_seq(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(make_config()))
        await dispatcher.decide(money_out_event(2, 1000))
        state = dispatcher.store.get("S-014")
        assert state is not None
        assert state.responses[2]["balance_after"] == 79000

    async def test_a_money_effect_is_applied_exactly_once_per_seq(self):
        dispatcher = NightDispatcher(SessionStore())
        await dispatcher.decide(start_event(make_config()))
        await dispatcher.decide(money_out_event(2, 1000))
        await dispatcher.decide(money_out_event(2, 1000))
        await dispatcher.decide(money_out_event(2, 1000))
        state = dispatcher.store.get("S-014")
        assert state is not None
        assert state.accounts["A-113"].balance == 79000
