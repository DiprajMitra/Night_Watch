"""The ledger and the per-session state.

Why this exists: Problem Statement section 11 scores "Ledger" (10 marks) and
"Consequences (Taka)" (12 marks) on the money, and section 10.1 gives the
arithmetic in one sentence. These tests pin that sentence down, operation by
operation, because a mistake here is worth a whole night's Taka.

The rules under test, quoted from section 10.1:

    "Each A- account starts the night with the balance in config.accounts.
    The available balance is what is left after every approved debit, every
    reserved hold and every credit so far. APPROVE on a money-out event debits
    the amount. HOLD reserves it, which lowers the available balance until an
    analyst decides. DECLINE changes nothing. Money coming in is always
    credited, even into a frozen account. An approved INTERNAL transfer
    credits the receiving A- account immediately. A held one credits it only
    if an analyst later says LEGIT."
"""

from __future__ import annotations

import pytest

from nightwatch.core.errors import StateError
from nightwatch.core.types import Account, SessionConfig
from nightwatch.state import ledger
from nightwatch.state.session import AccountState, Hold, SessionState, new_session


def make_account(balance: int = 1000) -> AccountState:
    return AccountState(account_id="A-1", customer_id="C-1", balance=balance)


def make_hold(seq: int = 10, amount: int = 100) -> Hold:
    return Hold(seq=seq, amount=amount, account_id="A-1")


class TestAvailableBalance:
    """The available balance is the balance minus what is reserved."""

    def test_a_fresh_account_has_its_whole_balance_available(self):
        account = make_account(80000)
        assert account.available == 80000

    def test_a_reservation_lowers_the_available_balance(self):
        account = make_account(80000)
        ledger.apply_reserve(account, make_hold(amount=15000))
        assert account.available == 65000

    def test_the_accounts_own_balance_does_not_move_when_money_is_reserved(self):
        account = make_account(80000)
        ledger.apply_reserve(account, make_hold(amount=15000))
        assert account.balance == 80000
        assert account.reserved == 15000


class TestDebit:
    """An APPROVE takes the money out for good."""

    def test_a_debit_lowers_the_balance(self):
        account = make_account(1000)
        ledger.apply_debit(account, 400)
        assert account.balance == 600
        assert account.available == 600

    def test_a_debit_below_zero_is_refused(self):
        account = make_account(100)
        with pytest.raises(StateError):
            ledger.apply_debit(account, 200)
        assert account.balance == 100


class TestCredit:
    """Money coming in is always credited."""

    def test_a_credit_raises_the_balance(self):
        account = make_account(1000)
        ledger.apply_credit(account, 500)
        assert account.balance == 1500

    def test_money_coming_in_is_credited_into_a_frozen_account(self):
        # "Money coming in is always credited, even into a frozen account."
        account = make_account(1000)
        ledger.freeze(account)
        ledger.apply_credit(account, 500)
        assert account.balance == 1500
        assert account.frozen is True


class TestReserve:
    """A HOLD reserves the amount."""

    def test_a_reservation_records_the_hold_under_its_seq(self):
        account = make_account(1000)
        hold = make_hold(seq=7, amount=250)
        ledger.apply_reserve(account, hold)
        assert account.holds[7] is hold
        assert ledger.has_open_hold(account, 7)

    def test_a_reservation_beyond_the_available_balance_is_refused(self):
        account = make_account(100)
        with pytest.raises(StateError):
            ledger.apply_reserve(account, make_hold(amount=500))
        assert account.reserved == 0

    def test_the_same_seq_cannot_be_held_twice(self):
        account = make_account(1000)
        ledger.apply_reserve(account, make_hold(seq=7, amount=100))
        with pytest.raises(StateError):
            ledger.apply_reserve(account, make_hold(seq=7, amount=100))


class TestRelease:
    """A FRAUD verdict gives the money back."""

    def test_a_release_gives_the_available_balance_back(self):
        account = make_account(80000)
        ledger.apply_reserve(account, make_hold(seq=7, amount=15000))
        released = ledger.release_reservation(account, 7)
        assert released is not None
        assert account.available == 80000
        assert account.balance == 80000

    def test_a_released_hold_is_no_longer_open(self):
        account = make_account(80000)
        ledger.apply_reserve(account, make_hold(seq=7, amount=15000))
        ledger.release_reservation(account, 7)
        assert not ledger.has_open_hold(account, 7)

    def test_releasing_a_seq_that_is_not_held_returns_nothing(self):
        account = make_account(80000)
        assert ledger.release_reservation(account, 99) is None

    def test_a_hold_cannot_be_released_twice(self):
        account = make_account(80000)
        ledger.apply_reserve(account, make_hold(seq=7, amount=15000))
        assert ledger.release_reservation(account, 7) is not None
        assert ledger.release_reservation(account, 7) is None
        assert account.available == 80000


class TestCapture:
    """A LEGIT verdict turns the reservation into a final debit."""

    def test_a_capture_lowers_the_accounts_own_balance(self):
        account = make_account(80000)
        ledger.apply_reserve(account, make_hold(seq=7, amount=15000))
        captured = ledger.capture_reservation(account, 7)
        assert captured is not None
        assert account.balance == 65000

    def test_a_capture_does_not_move_the_available_balance(self):
        # The money was already unavailable while it was held.
        account = make_account(80000)
        ledger.apply_reserve(account, make_hold(seq=7, amount=15000))
        ledger.capture_reservation(account, 7)
        assert account.available == 65000
        assert account.reserved == 0

    def test_a_captured_hold_is_no_longer_open(self):
        account = make_account(80000)
        ledger.apply_reserve(account, make_hold(seq=7, amount=15000))
        ledger.capture_reservation(account, 7)
        assert not ledger.has_open_hold(account, 7)

    def test_a_hold_cannot_be_captured_twice(self):
        account = make_account(80000)
        ledger.apply_reserve(account, make_hold(seq=7, amount=15000))
        assert ledger.capture_reservation(account, 7) is not None
        assert ledger.capture_reservation(account, 7) is None
        assert account.balance == 65000


class TestFreeze:
    """A freeze lasts for the rest of the night and cannot be undone."""

    def test_freezing_marks_the_account(self):
        account = make_account()
        ledger.freeze(account)
        assert ledger.is_frozen(account)
        assert account.frozen is True


class TestSessionState:
    """The session state: the accounts, the capacity, the customers."""

    def test_a_new_session_waits_for_its_first_event(self):
        state = new_session("S-1")
        assert state.session_id == "S-1"
        assert state.next_expected_seq == 1
        assert state.ruleset is None
        assert state.session_end_seen is False
        assert state.history == []
        assert state.responses == {}
        assert state.pending == {}

    def test_applying_a_config_opens_the_accounts_with_their_balances(self):
        state = new_session("S-1")
        state.apply_config(
            SessionConfig(
                night_start=None,  # type: ignore[arg-type]
                night_end=None,  # type: ignore[arg-type]
                hold_capacity_per_hour=5,
                gap_timeout_ms=1500,
                accounts=(
                    Account(account_id="A-113", customer_id="C-113", balance=80000),
                    Account(account_id="A-200", customer_id="C-200", balance=5000),
                ),
                rules={},
            )
        )
        assert state.accounts["A-113"].balance == 80000
        assert state.accounts["A-200"].available == 5000
        assert len(state.accounts) == 2

    def test_a_customer_is_remembered_with_the_account_it_owns(self):
        from nightwatch.core.types import Customer

        state = new_session("S-1")
        state.apply_config(
            SessionConfig(
                night_start=None,  # type: ignore[arg-type]
                night_end=None,  # type: ignore[arg-type]
                hold_capacity_per_hour=5,
                gap_timeout_ms=1500,
                accounts=(Account(account_id="A-113", customer_id="C-113", balance=80000),),
                rules={},
            )
        )
        state.remember_customer(
            Customer(
                id="C-113",
                segment="SALARIED",
                age_band="26-35",
                account_age_days=1460,
                last_active_days=1,
                avg_monthly_out=30000,
                home_geo="Rajshahi",
            )
        )
        assert state.customers["C-113"].account_id == "A-113"

    def test_a_repeated_customer_profile_does_not_overwrite_the_first(self):
        from nightwatch.core.types import Customer

        state = new_session("S-1")
        first = Customer(
            id="C-113",
            segment="SALARIED",
            age_band="26-35",
            account_age_days=1460,
            last_active_days=1,
            avg_monthly_out=30000,
            home_geo="Rajshahi",
        )
        state.remember_customer(first)
        state.remember_customer(
            Customer(
                id="C-113",
                segment="SALARIED",
                age_band="26-35",
                account_age_days=9999,
                last_active_days=9,
                avg_monthly_out=1,
                home_geo="Dhaka",
            )
        )
        assert state.customers["C-113"].profile is first


class TestHoldCapacity:
    """The analyst capacity of a Dhaka hour."""

    def _session(self, capacity: int) -> SessionState:
        state = new_session("S-1")
        state.apply_config(
            SessionConfig(
                night_start=None,  # type: ignore[arg-type]
                night_end=None,  # type: ignore[arg-type]
                hold_capacity_per_hour=capacity,
                gap_timeout_ms=1500,
                accounts=(),
                rules={},
            )
        )
        return state

    def test_the_capacity_is_taken_one_hold_at_a_time(self):
        state = self._session(2)
        assert state.use_hold_capacity(23) is True
        assert state.use_hold_capacity(23) is True

    def test_the_third_hold_in_the_hour_has_no_capacity(self):
        state = self._session(2)
        state.use_hold_capacity(23)
        state.use_hold_capacity(23)
        assert state.use_hold_capacity(23) is False

    def test_a_refused_hold_does_not_consume_capacity(self):
        state = self._session(1)
        assert state.use_hold_capacity(23) is True
        assert state.use_hold_capacity(23) is False
        assert state.holds_used_by_hour[23] == 1

    def test_another_hour_has_its_own_capacity(self):
        state = self._session(1)
        assert state.use_hold_capacity(22) is True
        assert state.use_hold_capacity(23) is True

    def test_the_capacity_left_in_an_hour_is_reported(self):
        state = self._session(3)
        assert state.hold_capacity_left(23) == 3
        state.use_hold_capacity(23)
        assert state.hold_capacity_left(23) == 2
