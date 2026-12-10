# Glossary — every keyword of the Rule Language table

The table is **closed**: a rule may only use what it defines. This file is the human
readable index of `src/nightwatch/features/registry.py`, which is the authoritative copy.

Source: `problem_set/Night_Watch_Rule_Language.pdf` section 2, pages 9–15.

Status legend: `T` transcribed from the PDF, `P` pending.

## Coverage at a glance

| Group | Count |
|---|---|
| Event types | 12 |
| Event fields (`event.*`) | 36 |
| Built-in facts | 8 |
| Features (`f.*`) | 37 rows — 34 plain keywords plus 3 `{N}` families that cover 47 concrete keywords |
| Outcome words | 12 |

Every keyword below is marked `T` — transcribed from the PDF and checked against the
Meaning column. The three `{N}` families stand for these concrete keywords:

| Family | Expands to |
|---|---|
| `f.failed_logins_{N}m` | `f.failed_logins_20m`, `f.failed_logins_30m`, `f.failed_logins_45m`, `f.failed_logins_60m` |
| `f.out_count_{N}m` | `f.out_count_10m`, `f.out_count_15m`, `f.out_count_20m`, `f.out_count_25m`, `f.out_count_30m` |
| `f.out_sum_{N}m` | `f.out_sum_15m`, `f.out_sum_30m`, `f.out_sum_60m`, `f.out_sum_90m` |

No other window is defined for those families — a rule naming any other `N` is
speaking about something the table does not define, so its leaf reads a missing fact.

## Event types

`LOGIN` · `DEVICE_CHANGE` · `SIM_SWAP` · `PASSWORD_RESET` · `BENEFICIARY_ADD` ·
`TRANSFER` · `MFS_CASHOUT` · `CARD_TXN` · `BILL_PAY` · `SALARY_CREDIT` ·
`REMITTANCE_IN` · `ANALYST_VERDICT` — **T**

## Event fields (`event.*`)

| Keyword | Meaning |
|---|---|
| `event.type` | The event type |
| `event.amount` | The amount in whole Taka |
| `event.account_id` | The customer's own account |
| `event.customer.id` | The customer |
| `event.customer.segment` | STUDENT / SALARIED / BUSINESS / ELDERLY / EXPAT_FAMILY / GENERAL |
| `event.customer.age_band` | 18-25 / 26-35 / 36-45 / 46-59 / 60+ |
| `event.customer.account_age_days` | Days since the account was opened |
| `event.customer.last_active_days` | Days since the customer was last active before tonight |
| `event.customer.avg_monthly_out` | Average monthly outgoing amount in Taka |
| `event.customer.home_geo` | The customer's usual city or district |
| `event.geo` | Where the event was made |
| `event.device_id` | The device used |
| `event.rail` | NPSB / BEFTN / RTGS / INTERNAL |
| `event.memo` | Free text written by the customer |
| `event.counterparty.account_id` | The payee's account |
| `event.counterparty.bank` | The payee's bank |
| `event.counterparty.name` | The payee's name |
| `event.counterparty.first_seen` | The date the customer first paid this payee, or null |
| `event.agent_id` | The MFS agent who paid the cash out |
| `event.card_id` | The card used |
| `event.merchant.id` | The merchant |
| `event.merchant.category` | What the merchant sells |
| `event.merchant.country` | The merchant's country |
| `event.entry_mode` | ONLINE / POS |
| `event.biller_category` | What kind of bill |
| `event.source` | Who paid the salary |
| `event.source_country` | Where the remittance came from |
| `event.success` | Whether the login worked |
| `event.old_device_id` | The device before the change |
| `event.new_device_id` | The device after the change |
| `event.method` | How the password was reset (SMS_OTP / CALL_CENTER / ...) |
| `event.beneficiary.account_id` | The account saved as a payee |
| `event.beneficiary.bank` | The saved payee's bank |
| `event.beneficiary.name` | The saved payee's name |
| `event.ref_seq` | The seq of the earlier event the verdict is about |
| `event.verdict` | FRAUD / LEGIT |

All **T**.

## Built-in facts

| Keyword | Type | Value |
|---|---|---|
| `account.balance` | integer | What the customer could still spend, just before this event. Money-out only. |
| `txn.hour` | integer | The Dhaka hour (0-23) the event happened. Money-out only. |
| `txn.geo_is_home` | boolean | `geo` is exactly `customer.home_geo`. Money-out with a geo. |
| `txn.amount_pct_of_monthly_avg` | integer | `floor(amount × 100 / max(1, avg_monthly_out))`. Money-out only. |
| `counterparty.is_new` | boolean | `first_seen` is null. Transfers only. |
| `counterparty.first_seen_days` | integer | Days since the customer first paid this payee. Transfers only. |
| `counterparty.confirmed_fraud` | boolean | The analysts confirmed this payee as a fraudster. Transfers only. |
| `counterparty.mins_since_beneficiary_add` | integer | Minutes since the customer last added this payee. Transfers only. |

All **T**.

## Features

| Keyword | Window | Current event counts? | Nothing counts → |
|---|---|---|---|
| `f.agents_90m` | 90 min | **yes** | 0 |
| `f.bills_20m` | 20 min | no | 0 |
| `f.card_30m` | 30 min | no | 0 |
| `f.card_cnt_5m` | 5 min | no | 0 |
| `f.card_count_10m` | 10 min | no | 0 |
| `f.card_txn_15m` | 15 min | no | 0 |
| `f.cash_count_60m` | 60 min | no | 0 |
| `f.cash_max_45m` | 45 min | no | **missing** |
| `f.cashouts_10m` | 10 min | no | 0 |
| `f.cp_senders_30m` | 30 min | **yes** | 0 |
| `f.cust_amt_60m` | 60 min | no | 0 |
| `f.dev_big_60m` | 60 min | no | 0 |
| `f.dev_fail_30m` | 30 min | no | 0 |
| `f.dev_people_60m` | 60 min | no | 0 |
| `f.devices_60m` | 60 min | no | 0 |
| `f.failed_25m` | 25 min | no | 0 |
| `f.failed_logins_{N}m` (N ∈ 20,30,45,60) | N min | no | 0 |
| `f.last_memo` | — | no | **missing** |
| `f.last_out_memo` | — | no | **missing** |
| `f.last_reset_method` | — | no | **missing** |
| `f.mins_since_device_change` | — | no | **missing** |
| `f.mins_since_fail` | — | no | **missing** |
| `f.mins_since_login` | — | no | **missing** |
| `f.mins_since_out` | — | no | **missing** |
| `f.mins_since_reset` | — | no | **missing** |
| `f.mins_since_sim_swap` | — | no | **missing** |
| `f.new_device` | — | no | **missing** |
| `f.out_cnt_60m` | 60 min | no | 0 |
| `f.out_count_{N}m` (N ∈ 10,15,20,25,30) | N min | no | 0 |
| `f.out_new_sum_90m` | 90 min | no | 0 |
| `f.out_sum_30m_inc` | 30 min | no | 0 |
| `f.out_sum_{N}m` (N ∈ 15,30,60,90) | N min | no | 0 |
| `f.payers_60m` | 60 min | **yes** | 0 |
| `f.senders_15m` | 15 min | **yes** | 0 |
| `f.senders_to_cp_60m` | 60 min | **yes** | 0 |
| `f.small_card_10m` | 10 min | no | 0 |
| `f.tr_max_60m` | 60 min | no | **missing** |

All **T** — the verbatim Meaning column for each is the source of truth in
`registry.py`.

## Outcome words

| Keyword | Said as |
|---|---|
| `APPROVE` | "approve" |
| `HOLD` | "hold" (for the analysts) |
| `DECLINE` | "decline" |
| `ACCOUNT_TAKEOVER` | "account takeover" |
| `MULE_ACTIVITY` | "mule activity" |
| `SOCIAL_ENGINEERING_SCAM` | "social engineering scam" |
| `CARD_TESTING` | "card testing" |
| `DORMANT_REACTIVATION` | "dormant reactivation" |
| `NONE` | "no fraud reason" |
| freeze | "freeze the account" |
| stop | "don't check any further rules" |
| continue | "keep checking the rest" |

All **T**.
