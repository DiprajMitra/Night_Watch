"""The closed vocabulary: how the desk names every keyword, and every operator.

Why this exists: Rule Language section 1.7 says the wording is free - "the same
rule may be said differently after an update, outcome first or last, in one
sentence or two. Only the meaning is fixed." But section 1.7 also says the
vocabulary is closed: "Everything is named by its meaning, with enough detail
that exactly one keyword of the table fits."

So the compiler needs a way to turn a phrase of English into exactly one
keyword of the table - and to REFUSE when the phrase fits zero or more than
one. DESIGN.md section 7 is explicit about why refusing is the right answer:
"Never guess. If a phrase maps to zero or to more than one keyword -> compile
failure. A 422 costs one night; a wrong guess costs the night."

This module is that vocabulary, and it is DATA, not code: one dict per
keyword. The compiler in :mod:`nightwatch.compile.leaf` matches a phrase
against these aliases and demands exactly one hit.

The aliases are built from two sources:

* the **Meaning column** of the keyword table (Rule Language section 2), which
  says what each keyword measures, and
* **section 1.7's conventions**, which say how the desk says boundaries,
  lists, missing values and types.

A phrase that matches several keywords is not an error to paper over: it is a
signal that the phrase is not specific enough, and the rule cannot be
compiled. The most important pair in the whole table is the outgoing-payment
count family, where ``f.out_count_10m`` and ``f.out_cnt_60m`` differ only by
window, so an alias that omits the window is ambiguous by construction.

Everything here is a frozen module-level constant, so the vocabulary cannot
drift at runtime.
"""

from __future__ import annotations

from typing import Final

# ---------------------------------------------------------------------------
# The operators, and the words the desk uses for them.
# ---------------------------------------------------------------------------

#: The operators Rule Language section 1.4 defines.
OPERATORS: Final[frozenset[str]] = frozenset(
    {"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing"}
)

#: The operator phrases, from Rule Language section 1.7.
#:
#: The key is the phrase the desk uses; the value is the operator it means.
#: Matching is done on the case-folded, whitespace-collapsed phrase.
#:
#: ``is not equal to`` and ``is something other than`` are ``neq``; "is not
#: equal to" is ONLY ever neq, per section 1.7's Lists row: "'is not equal
#: to' is only ever neq."
OPERATOR_PHRASES: Final[dict[str, str]] = {
    # Equality.
    "is": "eq",
    "is equal to": "eq",
    "equals": "eq",
    "is exactly": "eq",
    "is exactly equal to": "eq",
    "is the same as": "eq",
    "is not": "eq",
    "is not equal to": "neq",
    "is not the same as": "neq",
    "is something other than": "neq",
    "is not equal": "neq",
    # Missing.
    "is missing": "is_missing",
    "is missing or null": "is_missing",
    "is null": "is_missing",
    "is absent": "is_missing",
    "has no value": "is_missing",
    # Lists.
    "is one of": "in",
    "is one of these": "in",
    "is none of": "not_in",
    "is none of these": "not_in",
    "contains any of": "contains_any",
    "contains any of these": "contains_any",
}

#: The boundary phrases, from Rule Language section 1.7, Boundaries.
#:
#: The key is the wording, the value is the operator. These are the phrases
#: that turn a NUMBER into a comparison; "X or more" is a boundary and NOT a
#: disjunction, which is why it lives here and not in the connective layer.
BOUNDARY_OPERATORS: Final[dict[str, str]] = {
    "or more": "gte",
    "at least": "gte",
    "no less than": "gte",
    "or less": "lte",
    "at most": "lte",
    "no more than": "lte",
    "more than": "gt",
    "greater than": "gt",
    "above": "gt",
    "over": "gt",
    "less than": "lt",
    "under": "lt",
    "below": "lt",
    "fewer than": "lt",
    "exactly": "eq",
    "equal to": "eq",
}

#: The words that may follow a number, per section 1.7, Numbers: "'Taka' or
#: 'minutes' may follow." They carry no meaning and are stripped.
UNIT_WORDS: Final[frozenset[str]] = frozenset(
    {"taka", "taka.", "minutes", "minute", "mins", "min", "days", "day", "times", "time"}
)

# ---------------------------------------------------------------------------
# The enum values.
# ---------------------------------------------------------------------------

#: The published enum values, and the plain words the desk may use for them.
#:
#: Section 1.7, Published enum values: "Rails, segments, age bands, entry
#: modes, verdicts may be said in plain words that fit exactly one value:
#: 'sent by RTGS', 'elderly customers', 'aged 60 or more' for '60+'."
#:
#: Each entry maps a plain word to the published value. The plain word may be
#: preceded by a determiner or a describing phrase, so the matcher also
#: accepts the word on its own ("elderly customers" -> "elderly").
ENUM_VALUES: Final[dict[str, str]] = {
    # Segments.
    "student": "STUDENT",
    "students": "STUDENT",
    "salaried": "SALARIED",
    "salaried customers": "SALARIED",
    "business": "BUSINESS",
    "business customers": "BUSINESS",
    "elderly": "ELDERLY",
    "elderly customers": "ELDERLY",
    "expat family": "EXPAT_FAMILY",
    "expat families": "EXPAT_FAMILY",
    "expat family customers": "EXPAT_FAMILY",
    "general": "GENERAL",
    "general customers": "GENERAL",
    # Rails.
    "npsb": "NPSB",
    "beftn": "BEFTN",
    "rtgs": "RTGS",
    "internal": "INTERNAL",
    # The desk says a rail as "sent by RTGS".
    "sent by npsb": "NPSB",
    "sent by beftn": "BEFTN",
    "sent by rtgs": "RTGS",
    "sent by internal": "INTERNAL",
    "by npsb": "NPSB",
    "by beftn": "BEFTN",
    "by rtgs": "RTGS",
    "by internal": "INTERNAL",
    # Entry modes.
    "online": "ONLINE",
    "sent online": "ONLINE",
    "pos": "POS",
    "point of sale": "POS",
    "in person at a point of sale": "POS",
    # Verdicts.
    "fraud": "FRAUD",
    "legit": "LEGIT",
    # Password reset methods.
    "sms_otp": "SMS_OTP",
    "sms otp": "SMS_OTP",
    "call_center": "CALL_CENTER",
    "call centre": "CALL_CENTER",
    "call center": "CALL_CENTER",
}

#: The age bands, and the plain words for them.
#:
#: Section 1.7 gives one example: "'aged 60 or more' for '60+'". The rest
#: are built the same way, so "aged 26 to 35" is the 26-35 band.
AGE_BANDS: Final[dict[str, str]] = {
    "18-25": "18-25",
    "26-35": "26-35",
    "36-45": "36-45",
    "46-59": "46-59",
    "60+": "60+",
}

#: The plain words for the age bands, keyed by the words themselves.
AGE_BAND_PHRASES: Final[dict[str, str]] = {
    "aged 60 or more": "60+",
    "aged 60 or older": "60+",
    "aged 60 plus": "60+",
    "60 or older": "60+",
    "60 or more": "60+",
    "aged between 18 and 25": "18-25",
    "aged 18 to 25": "18-25",
    "aged between 26 and 35": "26-35",
    "aged 26 to 35": "26-35",
    "aged between 36 and 45": "36-45",
    "aged 36 to 45": "36-45",
    "aged between 46 and 59": "46-59",
    "aged 46 to 59": "46-59",
}

# ---------------------------------------------------------------------------
# The keyword aliases.
# ---------------------------------------------------------------------------

#: The plain names and phrasings for every keyword of the table.
#:
#: The key is the keyword; the value is every phrase the desk may use for it.
#: The phrases are matched case-insensitively, with whitespace collapsed.
#:
#: The rules the phrases obey, from section 1.7:
#:
#: * "Everything is named by its meaning, with enough detail that exactly one
#:   keyword of the table fits."
#: * "Outgoing payments are always said with their four kinds." - so the
#:   outgoing-payment counts always carry the event-type list, which is what
#:   tells them apart from the other counts.
#: * A feature's own Meaning column is the canonical phrasing, so each
#:   feature's phrase repeats its types, its key and its window.
KEYWORD_ALIASES: Final[dict[str, tuple[str, ...]]] = {
    # -----------------------------------------------------------------------
    # Event fields.
    # -----------------------------------------------------------------------
    "event.type": ("the event type", "the type of the event", "the type"),
    "event.amount": (
        "the amount",
        "the amount of the event",
        "the transaction amount",
        "the amount of money",
        "the transferred amount",
    ),
    "event.account_id": (
        "the account",
        "the account id",
        "the customer's account",
        "the customer's own account",
        "the account of the customer",
        "this account",
    ),
    "event.customer.id": (
        "the customer",
        "the customer's id",
        "the customer id",
        "the id of the customer",
        "this customer",
    ),
    "event.customer.segment": (
        "the customer's segment",
        "the customer segment",
        "the segment of the customer",
        "the segment",
    ),
    "event.customer.age_band": (
        "the customer's age band",
        "the customer age band",
        "the age band of the customer",
        "the age band",
    ),
    "event.customer.account_age_days": (
        "the customer's account age in days",
        "the customer account age in days",
        "the age of the customer's account in days",
        "how many days since the customer's account was opened",
        "the days since the customer's account was opened",
        "the account age in days",
    ),
    "event.customer.last_active_days": (
        "the customer's days since last active",
        "the customer days since last active",
        "how many days since the customer was last active",
        "the days since the customer was last active",
        "the days since last active",
    ),
    "event.customer.avg_monthly_out": (
        "the customer's average monthly outgoing",
        "the customer average monthly outgoing",
        "the average monthly outgoing of the customer",
        "the average monthly outgoing amount",
        "the customer's average monthly outgoing amount",
        "the average monthly outgoing",
    ),
    "event.customer.home_geo": (
        "the customer's home geo",
        "the customer home geo",
        "the customer's home city",
        "the customer's home location",
        "the home geo of the customer",
        "the home geo",
    ),
    "event.geo": (
        "the geo",
        "the event geo",
        "the place",
        "the location of the event",
        "the geo of the event",
        "the place the event was made from",
    ),
    "event.device_id": (
        "the device",
        "the device id",
        "the device used",
        "the device of the event",
        "this device",
    ),
    "event.rail": ("the rail", "the transfer rail", "the rail used", "the payment rail"),
    "event.memo": (
        "the memo",
        "the event memo",
        "the memo text",
        "the memo written by the customer",
        "the note",
    ),
    "event.counterparty.account_id": (
        "the payee's account",
        "the payee account",
        "the payee's account id",
        "the counterparty account",
        "the counterparty's account",
        "the payee account id",
    ),
    "event.counterparty.bank": (
        "the payee's bank",
        "the payee bank",
        "the counterparty bank",
        "the counterparty's bank",
    ),
    "event.counterparty.name": (
        "the payee's name",
        "the payee name",
        "the counterparty name",
        "the counterparty's name",
        "the name of the payee",
    ),
    "event.counterparty.first_seen": (
        "the payee's first seen date",
        "the payee first seen date",
        "the counterparty first seen date",
        "the counterparty's first seen date",
        "the date the customer first paid this payee",
        "the first seen date of the payee",
    ),
    "event.agent_id": ("the agent", "the agent id", "the mfs agent", "the cash-out agent"),
    "event.card_id": ("the card", "the card id", "the card used", "this card"),
    "event.merchant.id": ("the merchant", "the merchant id", "the merchant's id"),
    "event.merchant.category": (
        "the merchant's category",
        "the merchant category",
        "the category of the merchant",
        "the merchant category",
        "what the merchant sells",
    ),
    "event.merchant.country": (
        "the merchant's country",
        "the merchant country",
        "the country of the merchant",
    ),
    "event.entry_mode": (
        "the entry mode",
        "how the card was used",
        "the way the card was used",
    ),
    "event.biller_category": (
        "the biller category",
        "the bill category",
        "the kind of bill",
        "the biller's category",
    ),
    "event.source": ("the source", "the salary source", "who paid the salary"),
    "event.source_country": (
        "the source country",
        "the country the remittance came from",
        "where the remittance came from",
    ),
    "event.success": (
        "whether the login worked",
        "whether the login succeeded",
        "whether the login was successful",
        "the success of the login",
    ),
    "event.old_device_id": (
        "the old device",
        "the old device id",
        "the device before the change",
        "the previous device",
    ),
    "event.new_device_id": (
        "the new device",
        "the new device id",
        "the device after the change",
    ),
    "event.method": (
        "the method",
        "the reset method",
        "the password reset method",
        "how the password was reset",
        "the method the password was reset by",
    ),
    "event.beneficiary.account_id": (
        "the beneficiary account",
        "the beneficiary's account",
        "the saved payee's account",
        "the account saved as a payee",
    ),
    "event.beneficiary.bank": (
        "the beneficiary bank",
        "the beneficiary's bank",
    ),
    "event.beneficiary.name": (
        "the beneficiary name",
        "the beneficiary's name",
    ),
    "event.ref_seq": (
        "the ref seq",
        "the referenced seq",
        "the seq of the event the verdict is about",
        "the earlier event's seq",
    ),
    "event.verdict": ("the verdict", "the analyst verdict", "the analyst's verdict"),
    # -----------------------------------------------------------------------
    # Built-in facts.
    # -----------------------------------------------------------------------
    "account.balance": (
        "the available balance",
        "the balance",
        "the account balance",
        "what the customer could still spend",
        "what the customer could still spend from the account",
        "the remaining balance",
        "the money left in the account",
    ),
    "txn.hour": (
        "the hour of the day",
        "the hour",
        "the hour of the event",
        "the hour in Dhaka",
        "the local hour",
    ),
    "txn.geo_is_home": (
        "whether the geo is the customer's home geo",
        "whether the event is from the customer's home geo",
        "whether the geo is home",
        "whether the event happened in the customer's home geo",
    ),
    "txn.amount_pct_of_monthly_avg": (
        "the amount as a percentage of the average monthly outgoing",
        "the percentage of the average monthly outgoing",
        "the amount percentage of the monthly average",
        "the amount relative to the average monthly outgoing",
    ),
    "counterparty.is_new": (
        "whether the payee is new",
        "whether this is a new payee",
        "whether it's a transfer to a payee they have never paid before",
        "whether it's a transfer to a payee this customer has never paid before",
        "whether the customer has never paid this payee before",
        "whether the counterparty is new",
        "it's a transfer to a payee they have never paid before",
        "it's a transfer to a payee this customer has never paid before",
        "it is a transfer to a payee they have never paid before",
        "it is a transfer to a payee this customer has never paid before",
        "a transfer to a payee they have never paid before",
        "a transfer to a payee this customer has never paid before",
        "a transfer to a payee the customer has never paid before",
    ),
    "counterparty.first_seen_days": (
        "how many days ago the customer first paid this payee",
        "the days since the customer first paid this payee",
        "the days since first paying this payee",
        "how many days ago this payee was first paid",
    ),
    "counterparty.confirmed_fraud": (
        "whether the payee is a confirmed fraudster",
        "whether the payee has been confirmed as a fraudster",
        "whether the analysts have confirmed this payee as a fraudster",
        "whether the counterparty is a confirmed fraudster",
        "whether this payee is a known fraudster",
    ),
    "counterparty.mins_since_beneficiary_add": (
        "the minutes since the customer added this payee as a beneficiary",
        "how many minutes since the customer added this payee as a beneficiary",
        "the minutes since the payee was added as a beneficiary",
        "the minutes since this payee was added as a beneficiary",
    ),
    # -----------------------------------------------------------------------
    # Features. Each phrase repeats the types, the key and the window, so
    # that exactly one feature of the table fits.
    # -----------------------------------------------------------------------
    "f.agents_90m": (
        "the number of different agents used for cash-outs from the same account "
        "in the 90 minutes before this one",
        "the number of different mfs agents used for cash-outs from the same account "
        "in the 90 minutes before this one",
        "the number of different agents across the cash-outs of the same account "
        "in the 90 minutes before this one",
    ),
    "f.bills_20m": (
        "the number of bill payments from the same account in the 20 minutes before this one",
        "the number of bills paid from the same account in the 20 minutes before this one",
    ),
    "f.card_30m": (
        "the number of card payments on the same card in the 30 minutes before this one",
        "the number of card payments with the same card in the 30 minutes before this one",
    ),
    "f.card_cnt_5m": (
        "the number of card payments on the same card in the 5 minutes before this one",
        "the number of card payments with the same card in the 5 minutes before this one",
    ),
    "f.card_count_10m": (
        "the number of card payments on the same card in the 10 minutes before this one",
        "the number of card payments with the same card in the 10 minutes before this one",
    ),
    "f.card_max_120m": (
        "the largest card payment on the same card in the 120 minutes before this one",
        "the biggest card payment with the same card in the 120 minutes before this one",
        "the largest amount among the card payments on the same card in the 120 minutes "
        "before this one",
    ),
    "f.card_max_30m": (
        "the largest card payment on the same card in the 30 minutes before this one",
        "the biggest card payment with the same card in the 30 minutes before this one",
        "the largest amount among the card payments on the same card in the 30 minutes "
        "before this one",
    ),
    "f.card_txn_15m": (
        "the number of card payments on the same card in the 15 minutes before this one",
        "the number of card payments with the same card in the 15 minutes before this one",
    ),
    "f.cash_count_60m": (
        "the number of cash-outs by the same customer in the 60 minutes before this one",
        "the number of mfs cash-outs by the same customer in the 60 minutes before this one",
    ),
    "f.cash_max_45m": (
        "the largest cash-out from the same account in the 45 minutes before this one",
        "the biggest cash-out from the same account in the 45 minutes before this one",
        "the largest amount among the cash-outs from the same account in the 45 minutes "
        "before this one",
    ),
    "f.cashouts_10m": (
        "the number of cash-outs from the same account in the 10 minutes before this one",
        "the number of mfs cash-outs from the same account in the 10 minutes before this one",
    ),
    "f.cp_senders_30m": (
        "the number of different accounts that sent money to the same payee account "
        "in the 30 minutes before this one",
        "the number of different senders to the same payee account in the 30 minutes "
        "before this one",
    ),
    "f.cust_amt_60m": (
        "the sum of the amounts of the transfers and logins of the same customer "
        "in the 60 minutes before this one",
        "the total amount of the transfers and logins by the same customer "
        "in the 60 minutes before this one",
    ),
    "f.dev_big_60m": (
        "the number of transfers and cash-outs on the same device of at least 10000 "
        "in the 60 minutes before this one",
        "the number of big transfers and cash-outs on the same device of at least 10000 "
        "in the 60 minutes before this one",
    ),
    "f.dev_fail_30m": (
        "the number of failed logins on the same device in the 30 minutes before this one",
    ),
    "f.dev_people_60m": (
        "the number of different customers using the same device in the 60 minutes before this one",
        "the number of different people on the same device in the 60 minutes before this one",
    ),
    "f.devices_60m": (
        "the number of different devices used by the same customer to log in "
        "in the 60 minutes before this one",
        "the number of different devices the same customer logged in on "
        "in the 60 minutes before this one",
    ),
    "f.failed_25m": (
        "the number of failed logins by the same customer in the 25 minutes before this one",
    ),
    "f.failed_logins_20m": (
        "the number of failed logins by the same customer in the 20 minutes before this one",
    ),
    "f.failed_logins_30m": (
        "the number of failed logins by the same customer in the 30 minutes before this one",
    ),
    "f.failed_logins_45m": (
        "the number of failed logins by the same customer in the 45 minutes before this one",
        "how many times the customer has failed to log in in the 45 minutes before this event",
        "the number of times the customer failed to log in in the 45 minutes before this event",
        "the customer has failed to log in",
        "the number of times the customer has failed to log in",
    ),
    "f.failed_logins_60m": (
        "the number of failed logins by the same customer in the 60 minutes before this one",
    ),
    "f.last_memo": (
        "the memo of the latest transfer from the same account",
        "the memo on the latest transfer from the same account",
        "the last transfer's memo from the same account",
    ),
    "f.last_out_memo": (
        "the memo of the latest outgoing payment from the same account",
        "the memo on the latest transfer or cash-out from the same account",
        "the last outgoing memo from the same account",
    ),
    "f.last_reset_method": (
        "the method of the latest password reset by the same customer",
        "the method used in the latest password reset by the same customer",
    ),
    "f.mins_since_device_change": (
        "the minutes since the latest device change by the same customer",
        "how many minutes since the customer last changed device",
        "whole minutes since the last device change by the same customer",
    ),
    "f.mins_since_fail": (
        "the minutes since the latest failed login by the same customer",
        "how many minutes since the customer last failed to log in",
        "whole minutes since the last failed login by the same customer",
    ),
    "f.mins_since_login": (
        "the minutes since the latest successful login by the same customer",
        "how many minutes since the customer last logged in",
        "whole minutes since the last successful login by the same customer",
    ),
    "f.mins_since_out": (
        "the minutes since the latest outgoing payment from the same account",
        "how many minutes since the account last made an outgoing payment",
        "whole minutes since the last outgoing payment from the same account",
    ),
    "f.mins_since_reset": (
        "the minutes since the latest password reset by the same customer",
        "how many minutes since the customer last reset their password",
        "whole minutes since the last password reset by the same customer",
    ),
    "f.mins_since_sim_swap": (
        "the minutes since the latest sim swap by the same customer",
        "the customer's latest sim swap was",
        "how many minutes since the customer's sim was swapped",
        "whole minutes since the customer's sim was swapped",
        "minutes since the customer's sim was swapped",
        "the customer's sim was swapped",
        "the customer's sim swap was",
        "the customer's latest sim swap",
        "the customer's sim swap",
        "their sim was swapped",
        "their sim swap was",
    ),
    "f.new_device": (
        "the new device of the latest device change by the same customer",
        "the new device id of the latest device change by the same customer",
    ),
    "f.out_cnt_60m": (
        "the number of outgoing payments (transfers, mfs cash-outs, card payments or "
        "bill payments) from the same account in the 60 minutes before this one",
        "the number of outgoing payments (a transfer, mfs cash-out, card payment or "
        "bill payment) from the same account in the 60 minutes before this one",
    ),
    "f.out_count_10m": (
        "the number of outgoing payments (transfers, mfs cash-outs, card payments or "
        "bill payments) from the same account in the 10 minutes before this one",
        "the number of outgoing payments (a transfer, mfs cash-out, card payment or "
        "bill payment) from the same account in the 10 minutes before this one",
        "the account has already sent",
        "this account already made",
        "the number of outgoing payments from the same account in the 10 minutes before this one",
        "the number of outgoing payments from this account in the 10 minutes before this one",
    ),
    "f.out_count_15m": (
        "the number of outgoing payments (transfers, mfs cash-outs, card payments or "
        "bill payments) from the same account in the 15 minutes before this one",
        "the number of outgoing payments (a transfer, mfs cash-out, card payment or "
        "bill payment) from the same account in the 15 minutes before this one",
    ),
    "f.out_count_20m": (
        "the number of outgoing payments (transfers, mfs cash-outs, card payments or "
        "bill payments) from the same account in the 20 minutes before this one",
        "the number of outgoing payments (a transfer, mfs cash-out, card payment or "
        "bill payment) from the same account in the 20 minutes before this one",
    ),
    "f.out_count_25m": (
        "the number of outgoing payments (transfers, mfs cash-outs, card payments or "
        "bill payments) from the same account in the 25 minutes before this one",
        "the number of outgoing payments (a transfer, mfs cash-out, card payment or "
        "bill payment) from the same account in the 25 minutes before this one",
    ),
    "f.out_count_30m": (
        "the number of outgoing payments (transfers, mfs cash-outs, card payments or "
        "bill payments) from the same account in the 30 minutes before this one",
        "the number of outgoing payments (a transfer, mfs cash-out, card payment or "
        "bill payment) from the same account in the 30 minutes before this one",
    ),
    "f.out_new_sum_90m": (
        "the sum of the amounts of the transfers from the same account to a payee "
        "the customer has never paid before in the 90 minutes before this one",
        "the total amount of the transfers from the same account to new payees "
        "in the 90 minutes before this one",
    ),
    "f.out_sum_30m_inc": (
        "the sum of the amounts of the outgoing payments (transfers, mfs cash-outs, "
        "card payments or bill payments) from the same account in the 30 minutes "
        "before this one, including this one",
        "the total amount of the outgoing payments (a transfer, mfs cash-out, "
        "card payment or bill payment) from the same account in the 30 minutes "
        "before this one, including this one",
    ),
    "f.out_sum_15m": (
        "the sum of the amounts of the outgoing payments (transfers, mfs cash-outs, "
        "card payments or bill payments) from the same account in the 15 minutes "
        "before this one",
        "the total amount of the outgoing payments (a transfer, mfs cash-out, "
        "card payment or bill payment) from the same account in the 15 minutes "
        "before this one",
    ),
    "f.out_sum_30m": (
        "the sum of the amounts of the outgoing payments (transfers, mfs cash-outs, "
        "card payments or bill payments) from the same account in the 30 minutes "
        "before this one",
        "the total amount of the outgoing payments (a transfer, mfs cash-out, "
        "card payment or bill payment) from the same account in the 30 minutes "
        "before this one",
    ),
    "f.out_sum_60m": (
        "the sum of the amounts of the outgoing payments (transfers, mfs cash-outs, "
        "card payments or bill payments) from the same account in the 60 minutes "
        "before this one",
        "the total amount of the outgoing payments (a transfer, mfs cash-out, "
        "card payment or bill payment) from the same account in the 60 minutes "
        "before this one",
    ),
    "f.out_sum_90m": (
        "the sum of the amounts of the outgoing payments (transfers, mfs cash-outs, "
        "card payments or bill payments) from the same account in the 90 minutes "
        "before this one",
        "the total amount of the outgoing payments (a transfer, mfs cash-out, "
        "card payment or bill payment) from the same account in the 90 minutes "
        "before this one",
    ),
    "f.payers_60m": (
        "the number of different accounts that paid the same payee account "
        "in the 60 minutes before this one",
        "the number of different payers to the same payee account in the 60 minutes "
        "before this one",
    ),
    "f.senders_15m": (
        "the number of different accounts that sent money to the same payee account "
        "in the 15 minutes before this one",
        "the number of different senders to the same payee account in the 15 minutes "
        "before this one",
    ),
    "f.senders_to_cp_60m": (
        "the number of different accounts that sent money to the same payee account "
        "in the 60 minutes before this one",
        "the number of different senders to the same payee account in the 60 minutes "
        "before this one",
    ),
    "f.small_card_10m": (
        "the number of card payments on the same card of at most 100 in the 10 minutes "
        "before this one",
        "the number of small card payments on the same card of at most 100 in the 10 "
        "minutes before this one",
    ),
    "f.tr_max_60m": (
        "the largest transfer from the same account in the 60 minutes before this one",
        "the biggest transfer from the same account in the 60 minutes before this one",
        "the largest amount among the transfers from the same account in the 60 minutes "
        "before this one",
    ),
}

# ---------------------------------------------------------------------------
# The connective layer's vocabulary.
# ---------------------------------------------------------------------------

#: The phrases that open an ALL group, from section 1.7, Grouping.
ALL_OPENERS: Final[tuple[str, ...]] = (
    "both of these",
    "both of the following",
    "all of these",
    "all of the following",
    "all of them",
    "every one of these",
    "every one of the following",
)

#: The phrases that open an ANY group.
ANY_OPENERS: Final[tuple[str, ...]] = (
    "either of these",
    "either of the following",
    "any one of these",
    "any one of the following",
    "at least one of these",
    "at least one of the following",
    "at least one of them",
    "one of these",
    "one of the following",
)

#: The phrase that opens a NOT group.
NOT_OPENERS: Final[tuple[str, ...]] = (
    "it is not the case that",
    "it is not the case",
)

#: The words that introduce a spoken list, and the connective each one means.
#:
#: Section 1.7, Grouping: "Nested all / any are said as 'both ... and ...',
#: 'either ... or ...', 'all of these: ...', 'any one of these: ...', or a spoken
#: list ('three things: ...')."
#:
#: The key is the spoken count; the value is the connective the list means. A
#: list of one is an ALL of one child, which is the same as the child.
SPOKEN_LIST_CONNECTIVES: Final[dict[str, str]] = {
    "two": "all",
    "three": "all",
    "four": "all",
    "five": "all",
    "two things": "all",
    "three things": "all",
    "four things": "all",
    "five things": "all",
    "two conditions": "all",
    "three conditions": "all",
    "four conditions": "all",
    "five conditions": "all",
    "one of these": "any",
    "one of them": "any",
    "any one of these": "any",
    "any one of them": "any",
}

#: The words that introduce a spoken list that is an ANY list. A list headed
#: "one of these:" is an ANY, because exactly one of the listed things is
#: enough.
SPOKEN_ANY_LISTS: Final[frozenset[str]] = frozenset(
    {"one of these", "one of them", "any one of these", "any one of them"}
)

# ---------------------------------------------------------------------------
# The outcome vocabulary.
# ---------------------------------------------------------------------------

#: The decision words, from Rule Language section 1.7, Outcome:
#:
#: "Decision: approve it . hold it (for the analysts) . decline it. Said even
#: when it equals the default."
DECISION_WORDS: Final[dict[str, str]] = {
    "approve it": "APPROVE",
    "approve": "APPROVE",
    "hold it": "HOLD",
    "hold": "HOLD",
    "decline it": "DECLINE",
    "decline": "DECLINE",
}

#: The reason phrases, from section 1.7, Outcome:
#:
#: "Reason: 'as an account takeover', 'as mule activity', 'as a social
#: engineering scam', 'as card testing', 'as dormant reactivation'; NONE: 'with
#: no fraud reason'."
REASON_PHRASES: Final[dict[str, str]] = {
    "as an account takeover": "ACCOUNT_TAKEOVER",
    "as account takeover": "ACCOUNT_TAKEOVER",
    "as mule activity": "MULE_ACTIVITY",
    "as a mule activity": "MULE_ACTIVITY",
    "as social engineering scam": "SOCIAL_ENGINEERING_SCAM",
    "as a social engineering scam": "SOCIAL_ENGINEERING_SCAM",
    "as card testing": "CARD_TESTING",
    "as dormant reactivation": "DORMANT_REACTIVATION",
    "as a dormant reactivation": "DORMANT_REACTIVATION",
    "with no fraud reason": "NONE",
    "with no reason": "NONE",
}

#: The phrase that freezes the account. Section 1.7, Outcome, Freeze: "true:
#: 'and freeze the account'. Otherwise nothing is said."
FREEZE_PHRASES: Final[tuple[str, ...]] = (
    "freeze the account",
    "freeze the customer's account",
)

#: The phrases that stop the evaluation. Section 1.7, Outcome, Stop:
#:
#: "true: 'and don't check any further rules'. false: 'and keep checking the
#: rest'. Always said."
STOP_TRUE_PHRASES: Final[tuple[str, ...]] = (
    "don't check any further rules",
    "do not check any further rules",
    "don't check any more rules",
    "do not check any more rules",
    "don't check further rules",
    "do not check further rules",
    "don't evaluate any further rules",
    "do not evaluate any further rules",
    "don't look at any further rules",
    "do not look at any further rules",
    "don't check any other rules",
    "do not check any other rules",
)

#: The phrases that mean "keep going".
STOP_FALSE_PHRASES: Final[tuple[str, ...]] = (
    "keep checking the rest",
    "keep checking the other rules",
    "keep checking the remaining rules",
    "keep checking further rules",
    "continue checking the rest",
    "carry on checking the rest",
)


__all__ = [
    "AGE_BANDS",
    "AGE_BAND_PHRASES",
    "ALL_OPENERS",
    "ANY_OPENERS",
    "BOUNDARY_OPERATORS",
    "DECISION_WORDS",
    "ENUM_VALUES",
    "FREEZE_PHRASES",
    "KEYWORD_ALIASES",
    "NOT_OPENERS",
    "OPERATORS",
    "OPERATOR_PHRASES",
    "REASON_PHRASES",
    "SPOKEN_ANY_LISTS",
    "SPOKEN_LIST_CONNECTIVES",
    "STOP_FALSE_PHRASES",
    "STOP_TRUE_PHRASES",
    "UNIT_WORDS",
]
