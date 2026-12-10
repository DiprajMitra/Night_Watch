# Night Watch — Design Contract

**BYTE CITY · RUET CSE Fest 2K27 · Mission 01 (online preliminary)**

This document is the single source of truth for the implementation. Every module below is
built against this contract. When in doubt, the PDF problem pack wins; where the pack is
ambiguous, the resolved reading is recorded here with its rationale.

### Resolutions from the organizers' clarifications

The organizers answered three questions about the pack. Each answer resolves an ambiguity
the PDF leaves open, so each is treated as part of the pack itself. The clarifications are
quoted verbatim; the sections that implement them are named.

| # | Clarification (verbatim) | Resolved reading | Where |
|---|---|---|---|
| 1 | *"The rule engine chooses the strictest decision among the matched rules: DECLINE > HOLD > APPROVE."* | The engine is **strictest-wins**, not first-match-wins. Every matched rule votes; the strictest decision among them is the outcome. A matching `stop: true` rule ends the evaluation, so it is the only voter. | §3, §4, §5 |
| 2 | *"reason_codes contains reasons only from matched rules whose decision is the winning rule-engine decision, not from every matched rule."* | `reason_codes` is **filtered by the winning decision**. `matched_rules` is **not** — it still lists every matched rule id. | §3, §14 |
| 3 | *"A duplicate has the same session_id, seq, and payload, except that received_at may differ."* | The event's identity **excludes `received_at`** (and any field the pack does not define). A duplicate replays the stored response verbatim, even if the ruleset changed since. | §9 |

Clarification 1 is the one that changes the engine's shape, and the one that would cost
the most marks if we got it wrong: first-match-wins and strictest-wins disagree on
**every** event where two rules match, and one wrong answer cascades through the night.

---

## 0. What we are building

A stateful HTTP service that emulates Byte City Bank's real-time fraud rule desk.

| Method | Path | Purpose |
|---|---|---|
| GET  | `/health` | `{"status":"ok"}`, HTTP 200, must respond within 90 s of grader's first call |
| POST | `/decide` | One event in, one decision out. Every event type uses this route. |

Deployed at a **public HTTPS URL** on our own hosting. Grader sees HTTP only. No frontend.

### The four hard parts

1. **Spoken rules.** Rules arrive as natural English (`rules[].text`) and are replaced
   mid-night by `RULES_UPDATE`. We must compile English → condition tree over a *fixed*
   keyword table. There is no keyword the text may invent.
2. **Money is real.** Balances, reservations, credits, freezes — the ledger must be exact.
3. **The delivery is messy.** Events arrive out of order, duplicated, late, or never.
   We must re-order each night ourselves and never wait forever.
4. **Mistakes have consequences.** Letting an attack through means the same crew comes back
   later the same night. Every Taka saved or lost counts.

---

## 1. Scoring model — what actually earns points

100 marks total. Each graded field of each response is one *check*. Dimension marks =
`marks × (checks passed / checks in dimension)`.

| Dimension | Marks | What it demands |
|---|---|---|
| Facts & features | 18 | `facts` map must contain **exactly** the right keys with **exactly** the right values |
| Rule engine | 14 | English → conditions → correct `decision`/`reason_codes`/`matched_rules`/`actions` |
| Concurrency | 12 | Several nights at once; no cross-talk; no lost updates on balances |
| Out-of-order handling | 12 | Buffer + reorder by `seq`; replay affected events |
| Consequences (Taka) | 12 | Ledger + freeze + hold-reserve must be right, or the whole night diverges |
| Ledger | 10 | `balance_after`, credits, reservations |
| Idempotency | 9 | Same `seq` twice → byte-identical stored answer; never double-apply money |
| Validation | 7 | Exact 400/409/422 error codes |
| Isolation | 6 | Nights fully isolated; no state leaks between `session_id`s |

**Critical:** scoring is *graded against our own night*. A wrong answer makes the night
diverge and every later event is compared against what a correct service would have
produced. One early mistake is paid for many times over. **Early events matter most.**

### Graded response fields

`decision`, `reason_codes[]`, `matched_rules[]`, `actions[]`, `balance_after`,
and **every value inside `facts`**. `explanation` is *not* scored but is required on
money events.

---

## 2. The request contract

### Envelope (every event)

```json
{
  "session_id": "S-014",
  "seq": 1,
  "type": "LOGIN",
  "ts": "2026-12-10T22:40:00+06:00",
  "received_at": "2026-12-10T22:40:02+06:00",
  "...type-specific fields..."
}
```

* `session_id` — one simulated night. **State is per `session_id`. Nothing carries over.**
* `seq` — the event's identity and its place in the night, `1..N`. `seq = 1` is always
  `SESSION_START`, `seq = N` is always `SESSION_END`.
* `ts` — when it *happened*. Strictly increasing with `seq`.
* `received_at` — when the server received it. **Never earlier than `ts`.** May be far
  later (network delay) — so it is useless for ordering. No rule and no pipeline step
  uses it.

Timestamps are always `YYYY-MM-DDTHH:MM:SS+06:00` — whole seconds, Bangladesh time.

Fields not listed in the pack may appear on any event. **Ignore them.**

### Event types and their fields

| Type | Fields besides envelope |
|---|---|
| `SESSION_START` | `config` |
| `SESSION_END` | — |
| `RULES_UPDATE` | `rules` (a complete new ruleset, in English) |
| `LOGIN` | `customer`, `device_id`, `geo`, `success` |
| `SIM_SWAP` | `customer` |
| `DEVICE_CHANGE` | `customer`, `old_device_id`, `new_device_id` |
| `PASSWORD_RESET` | `customer`, `device_id`, `method` |
| `BENEFICIARY_ADD` | `customer`, `beneficiary` |
| `TRANSFER` | `customer`, `account_id`, `amount`, `rail`, `device_id`, `geo`, `counterparty`, `memo` (opt) |
| `MFS_CASHOUT` | `customer`, `account_id`, `amount`, `agent_id`, `geo`, `memo` (opt) |
| `CARD_TXN` | `customer`, `account_id`, `amount`, `card_id`, `merchant`, `entry_mode` |
| `BILL_PAY` | `customer`, `account_id`, `amount`, `biller_category` |
| `SALARY_CREDIT` | `customer`, `account_id`, `amount`, `source` |
| `REMITTANCE_IN` | `customer`, `account_id`, `amount`, `source_country` |
| `ANALYST_VERDICT` | `ref_seq`, `verdict` |

`memo` is the only nullable/absent field. Everything else listed is required.

### Blocks

* `customer`: `id`, `segment`, `age_band`, `account_age_days`, `last_active_days`,
  `avg_monthly_out`, `home_geo`. **Profile never changes within a night** even though it
  is repeated on every event. Each customer owns exactly one account.
* `counterparty`: `account_id`, `bank`, `name`, `first_seen` (`YYYY-MM-DD` or `null`).
  **The key `first_seen` itself is required** — `null` means never paid before.
* `beneficiary`: `account_id`, `bank`, `name`.
* `merchant`: `id`, `category`, `country`.
* `config` (`SESSION_START`): `night_start`, `night_end`, `hold_capacity_per_hour`,
  `gap_timeout_ms`, `accounts` (`account_id`, `customer_id`, `balance`), `rules`.

---

## 3. The response contract

### Every valid event

```json
{
  "decision": "APPROVE|HOLD|DECLINE|ACK",
  "reason_codes": ["NONE"],
  "matched_rules": [],
  "actions": [],
  "balance_after": 65000,
  "facts": { "f.mins_since_sim_swap": 15 },
  "explanation": "..."
}
```

* `decision` — `APPROVE`/`HOLD`/`DECLINE` for money-out events; `APPROVE` for money-in;
  `ACK` for everything else.
* `reason_codes` — **the reasons of the matched rules whose decision is the winning
  rule-engine decision, and no others.** The organizers' clarification, verbatim:
  *"reason_codes contains reasons only from matched rules whose decision is the winning
  rule-engine decision, not from every matched rule."* A pipeline system code
  (`ACCOUNT_FROZEN`, `INSUFFICIENT_FUNDS`, `HOLD_CAPACITY_EXCEEDED`) replaces the list
  entirely. `["NONE"]` when there is nothing to report.
* `matched_rules` — **every** rule id that matched, in evaluation order. `[]` if no
  rule matched or none were evaluated. This is not filtered by the winning decision —
  only `reason_codes` is.
* `actions` — `[]`, or one `FREEZE` action:
  `{"type":"FREEZE","account_id":"A-113"}`.
* `balance_after` — available balance of `account_id` after this event. **Money events
  only**; omit otherwise.
* `facts` — see §6. Money events only.
* `explanation` — human-readable. **Required on every money event.** Not scored.

### How several matched rules combine

This is the part the Rule Language PDF does not spell out, and the organizers
clarified it. Verbatim:

> **Several matched rules** — The rule engine chooses the strictest decision among the
> matched rules: DECLINE > HOLD > APPROVE.

So the engine is **not** first-match-wins. The rules that match decide *together*:

| Situation | `decision` | `reason_codes` | `matched_rules` |
|---|---|---|---|
| No rule matched | the ruleset's `default.decision` | `[default.reason]` | `[]` |
| One rule matched | that rule's decision | that rule's reason | `[that rule]` |
| A HOLD and a DECLINE matched | `DECLINE` | the DECLINE rule's reason only | **both** ids |
| Two DECLINE rules matched | `DECLINE` | **both** reasons, in evaluation order | both ids |
| A HOLD and an APPROVE matched | `HOLD` | the HOLD rule's reason only | both ids |

Three consequences worth stating outright, because each one is a way to lose marks:

1. **The order of the rules does not change the outcome** — only which rule is
   *reported* first. A DECLINE at priority 50 still beats a HOLD at priority 10.
   `priority` decides the evaluation *order* and the order of `matched_rules` and of
   `reason_codes`; it does not decide the outcome.
2. **`stop` still ends the evaluation.** Rule Language §1.2: *"If this rule **matches**,
   no later rule is evaluated."* So a matching `stop: true` rule is the whole answer —
   a later rule never gets a vote and cannot make the outcome stricter. This is the
   one place where "the strictest wins" does not apply, because there is only ever one
   matched rule.
3. **`freeze` comes only from a DECLINE.** Rule Language §1.2: *"Only on DECLINE
   rules. Not said means false."* A winning HOLD never freezes, and a winning DECLINE
   freezes only if one of the DECLINE rules asked for it.

### Every non-money event

```json
{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}
```

Exactly this. No `balance_after`, no `facts`.

### Error responses

An error has a status **and** a body `{"error":"<CODE>"}`. Both are graded.

| Status | error | When |
|---|---|---|
| 400 | `MALFORMED_JSON` | Body is not valid JSON, or not a JSON object |
| 400 | `MISSING_FIELD` | A required field is absent, or present with value `null` |
| 400 | `INVALID_FIELD` | Wrong type or impossible value: non-integer or non-positive amount, unknown rail, malformed timestamp, etc. |
| 400 | `UNKNOWN_TYPE` | `type` is not one of the event types |
| 400 | `UNKNOWN_SESSION` | `session_id` has had no `SESSION_START` |
| 400 | `UNKNOWN_ACCOUNT` | A money event's `account_id`, or the `counterparty.account_id` of an INTERNAL transfer, is not in `config.accounts` |
| 409 | `PAYLOAD_MISMATCH` | A `seq` already arrived with a different payload |
| 409 | `STALE_SEQ` | An event arrives after the night has already moved past its `seq` without it |
| 422 | `COMPILATION_FAILED` | Could not turn the English of a valid `SESSION_START`/`RULES_UPDATE` into rules |

**Each invalid test event has exactly one problem.** An invalid event (400) changes no
state, is not stored, and does not take its `seq`'s turn: the grader later sends a valid
event with that `seq`, or never does. A 422 **does** take its `seq`'s turn.

**Error precedence:** the first applicable code in the order the pack lists them, with
structural checks (`MALFORMED_JSON` → `MISSING_FIELD` → `INVALID_FIELD` → `UNKNOWN_TYPE`)
before session checks (`UNKNOWN_SESSION` → `UNKNOWN_ACCOUNT`) before seq checks
(`PAYLOAD_MISMATCH` → `STALE_SEQ`).

---

## 4. The rule language (companion document)

### Ruleset shape

```json
{
  "version": "R-1",
  "default": {"decision":"APPROVE","reason":"NONE"},
  "rules": [
    {"id":"R-ATO-02","priority":10,"enabled":true,"text":"If the customer's SIM was swapped ..."}
  ]
}
```

Only `version`, `default`, and each rule's `id`, `priority`, `enabled` are JSON. The
condition, outcome and stop flag live inside `text`.

* `priority` — **lower is evaluated first**. Ties broken by `id` ascending (codepoint order).
* `enabled: false` → the rule is skipped **completely** (its facts are not read and do not
  appear in the `facts` map).
* `default` — used when no rule matches.

**When more than one rule matches, they decide together.** The organizers clarified
this: *"The rule engine chooses the strictest decision among the matched rules: DECLINE
> HOLD > APPROVE."* So the outcome is the strictest decision among the matched rules,
**not** the first rule's decision. See §3, "How several matched rules combine", for the
full table and for how `reason_codes` is filtered by the winning decision.

`stop` — Rule Language §1.2: *"If this rule **matches**, no later rule is evaluated. A
stop rule that does not match has no effect. Always said."* So a matching stop rule is
the whole answer: it is the only matched rule, and no later rule can make the outcome
stricter.

### Compiled rule shape (our internal representation)

```json
{
  "id": "R-ATO-02",
  "priority": 10,
  "when": { "fact": "f.mins_since_sim_swap", "op": "lte", "value": 60 },
  "then": { "decision":"DECLINE", "reason":"ACCOUNT_TAKEOVER", "freeze": true },
  "stop": true
}
```

Condition forms:

| Form | True when |
|---|---|
| `{"fact":f,"op":o,"value":v}` | The comparison of fact `f` with `v` by operator `o` is true |
| `{"all":[c1,c2,...]}` | Every child is true. Empty `all` is **true**. |
| `{"any":[c1,c2,...]}` | At least one child is true. Empty `any` is **false**. |
| `{"not":c}` | The child is false |

Every condition is exactly true or false. No third value, nothing raises.

### Operators

| Operator | value type | True when |
|---|---|---|
| `eq`, `neq` | same JSON type as the fact | Equal / not equal. Strings compared exactly, **case-sensitive**, no trimming. |
| `gt`, `gte`, `lt`, `lte` | integer | Numeric comparison. The fact must be a number. |
| `in`, `not_in` | array | The fact equals one / none of the elements. Empty array: `in` is false, `not_in` is true. |
| `contains_any` | array of strings | After **Unicode NFC** normalisation and lower-casing **both sides**, the fact contains at least one element as a substring. Empty array → false. |
| `is_missing` | ignored | The fact is missing or null. |

**Wanted — missing facts and type mismatches.** For every operator except `is_missing`,
the leaf is **false** if the fact is missing, null, or of a type the operator or value
does not accept. This includes `neq` and `not_in`. A surrounding `not` does **not** turn
that false into true. A fact that does not apply to the event (e.g. the merchant's
category on a `TRANSFER`) is **missing** and counts as false for the leaf.

**Types are strict.** JSON has strings, numbers and booleans, and **booleans are not
numbers**. A rule saying "whether the payee is new equals the number 1" never matches,
even when the payee is new.

**Other details.** In `in`/`not_in`, an element of a different type never equals the fact.
`contains_any` on a non-string fact is false. An **empty-string element matches any
present string**. Every number in a ruleset and every numeric fact is a whole number and
may exceed 32 bits.

### Facts — three kinds

1. **Event fields** — `event.<path>`, e.g. `event.amount`, `event.customer.segment`,
   `event.merchant.category`, `event.counterparty.first_seen`.
   A path absent from this event, or whose value is `null`, **is missing**.
   An empty string `""` **is present**.
   Arrays are not addressed.
2. **Built-in facts** — see §6 table.
3. **Features** — `f.<name>` — see §6 and §7.

### Outcome words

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

The words "stop", "block", "reject", "flag" and "allow" are **never** used for an outcome.

### How the desk speaks (§1.7 — the conventions we must honour)

The wording is free and varies rule to rule; **only the meaning is fixed**. The desk always:

* **Names** — never a code name (no fact, feature, field, event-type keyword, no rule id).
  Every entity is named by its meaning and enough detail that exactly one keyword fits.
  E.g. "the number of outgoing payments (transfers, MFS cash-outs, card payments or bill
  payments) from the same account in the 10 minutes before this one" → `f.out_count_10m`.
* **Numbers** — in digits, exactly as in the rule: `50000`, `60`, `-5`. Never spelled out,
  rounded, abbreviated (`50k`, "an hour") or separated ("Taka", "minutes" may follow).
* **Open text values** — memo words, names, places, merchant and biller categories, reset
  methods — in double quotes, exactly, with case, spacing and Bangla kept.
* **Published enum values** — rails, segments, age bands, entry modes, verdicts — may be
  said in plain words that fit exactly one value: "sent by RTGS", "elderly customers",
  "aged 60 or more" for `60+`.
* **Types** — booleans are true/false, null is null. When a value's type differs from what
  the fact holds, the type is named: "the number 1", "the string '7000'".
* **Boundaries** — `gte`: "X or more", "at least X"; `lte`: "X or less", "no more than X";
  `gt`: "more than X", "above X"; `lt`: "less than X", "under X", "below X".
* **Not and missing** — `neq`: "is not equal to", "is something other than"; `not`: "it is
  not the case that ..."; "once the whole group covers" (all); "is missing"; "is missing or
  null". "Unless" is **never** used.
* **Lists** — every element, in order: "is one of", "is none of"; also for a list of one
  element. "is not equal to" is only used for `neq`; `contains_any`: "contains any of";
  "An empty list or group is said as one, which is never true" → `all` of an empty list is
  **true**, `any` of an empty list is **false**.
* **Grouping** — never a bare "A and B or C". Nested `all`/`any` are said as "both ... and
  ...", "either ... or ...", "all of these: ...", "any one of these: ...", or a spoken list
  ("three things: ...").
* **Nothing extra** — every part of the condition is said, and nothing else. No purpose
  ("this one is about SIM swaps"), no extra condition.

**Street tip:** the reason codes and memos may suggest what a rule is for. That is
*context*; the text decides. Where the two differ, **enforce the text exactly**, even when
it looks like a mistake. Adding fraud checks of your own makes your answers wrong.

---

## 5. The decision pipeline (§10.2)

Every valid, **new** money event goes through these steps in order. The first step that
produces a response ends the pipeline, **except steps 5–7 always follow step 4**.

1. **Money coming in.** Credit the amount; respond `APPROVE` with `["NONE"]`. No rules.
2. **Frozen account.** `account_id` is frozen → `DECLINE` with `["ACCOUNT_FROZEN"]`.
3. **Funds.** Available balance lower than amount → `DECLINE` with `["INSUFFICIENT_FUNDS"]`.
4. **Rule engine.** Evaluate the live ruleset. The matched rules decide **together**: the
   decision is the **strictest** among them (`DECLINE > HOLD > APPROVE`), and
   `reason_codes` holds the reasons of the matched rules carrying that winning
   decision. `matched_rules` holds every matched rule id, in evaluation order. See §3,
   "How several matched rules combine".
5. **Hold capacity.** If the decision is `HOLD` and this hour's capacity is used up: the
   decision becomes `APPROVE` and `reason_codes` becomes `["HOLD_CAPACITY_EXCEEDED"]`.
   `matched_rules` does **not** change.
6. **Freeze.** If the final decision is `DECLINE` **and** any matched **DECLINE** rule had
   `"freeze": true`: `actions` = `[{"type":"FREEZE","account_id":"<account_id>"}]`.
   A matched `HOLD` rule never freezes, even if it asked to — `"freeze"` is *"Only on
   DECLINE rules."*
7. **Apply and store.** Apply the money effect, set `balance_after`, store the response
   under its `seq`.

Responses from steps 2 and 3 have `matched_rules: []` and `actions: []` and are stored like
any other response. **Non-money events skip all of these steps.**

### Money in, money out (§10.1)

* Only `SALARY_CREDIT` and `REMITTANCE_IN` bring money in. Everything else that carries an
  `amount` takes money out: `TRANSFER`, `MFS_CASHOUT`, `CARD_TXN`, `BILL_PAY`.
* Each A- account starts the night with the balance in `config.accounts`.
* The **available balance** is what is left after every approved debit, every reserved
  hold and every credit so far.
* `APPROVE` on a money-out event debits the amount.
* `HOLD` **reserves** it, lowering the available balance until an analyst decides.
* `DECLINE` changes nothing.
* Money coming in is always credited, **even into a frozen account**.
* An approved `INTERNAL` transfer credits the receiving A- account **immediately**. A held
  one credits it only if an analyst later says `LEGIT`.

---

## 6. Built-in facts and features

### Built-in facts

| Fact | Type | Value |
|---|---|---|
| `account.balance` | integer | What the customer could still spend from `account_id` just before this event. Money-out events only. |
| `txn.hour` | integer | The hour a clock in Dhaka showed when the event happened, 0–23. Money-out events only. |
| `txn.geo_is_home` | boolean | `geo` is exactly `customer.home_geo`. Money-out events that carry a `geo`; missing on the others. |
| `txn.amount_pct_of_monthly_avg` | integer | `floor(amount × 100 / max(1, avg_monthly_out))`. Money-out events only. |
| `counterparty.is_new` | boolean | `first_seen` is null. Transfers only; missing on every other event. |
| `counterparty.first_seen_days` | integer | How many days ago, counted on a calendar in Dhaka, the customer first paid this payee. Missing if `first_seen` is null. Transfers only. |
| `counterparty.confirmed_fraud` | boolean | The analysts have confirmed this payee as a fraudster. Transfers only. |
| `counterparty.mins_since_beneficiary_add` | integer | Full minutes that had passed when this event happened, since the customer last added this payee as a beneficiary (`beneficiary.account_id` == `counterparty.account_id`). Missing if never. Transfers only. |

### Features

Every feature is a keyword of the table; a rule reads it like any other fact. The table
defines each one; there are no other features and a ruleset cannot declare its own.

**Window convention:** "in the W minutes before this event (both ends of the window
included)" means the event's `ts` lies in `[t − W, t]`, where `t` is this event's time.
**"since" means whole minutes, rounded down.**

**History scope.** A feature sees **every valid, non-duplicate event already processed in
this night**, in `seq` order, **whatever decision it got**. Events never processed (lost,
invalid, duplicated) are not in it. "Earlier" in the table means "in the history".

**Key sharing.** A past event counts only if it has the same value as the current event at
the feature's key (the same account, customer, card, device, payee). If the current event
has no value for the key, the feature has no value. A past event with no value for the key
never counts.

**"The current event also counts if it qualifies."** Some features explicitly include the
current event (e.g. `f.agents_90m`, `f.cp_senders_30m`,
`f.senders_15m`, `f.senders_to_cp_60m`, `f.card_max_120m`, `f.out_sum_30m_inc`). Others
explicitly do not
(e.g. `f.bills_20m`, `f.card_30m`, `f.card_cnt_5m`, `f.card_count_10m`, `f.card_txn_15m`,
`f.cash_count_60m`, `f.cash_max_45m`, `f.cashouts_10m`, `f.cust_amt_60m`, `f.dev_big_60m`,
`f.dev_fail_30m`, `f.dev_people_60m`, `f.devices_60m`, `f.failed_25m`, `f.failed_logins_{N}m`,
`f.out_cnt_60m`, `f.out_count_{N}m`, `f.out_new_sum_90m`, `f.payers_60m`,
`f.out_sum_{N}m`, `f.small_card_10m`, `f.tr_max_60m`). **Follow the table literally.**
Two rows here are the ones it is easiest to get wrong, and the PDF decides both:

- `f.out_sum_30m_inc` says "The current event **also** counts if it qualifies"
  (PDF p. 14), so it belongs in the first list, not the second.
- `f.payers_60m` says "The current event **does not** count" (PDF p. 14), even
  though its three near-identical siblings — `f.senders_15m`, `f.cp_senders_30m`
  and `f.senders_to_cp_60m` — all say "also counts". It belongs in the second
  list.

**Missing vs zero.** Count-type features that find nothing are **0**. Max/last-type
features that find nothing are **missing** (null) — `f.card_max_30m`, `f.card_max_120m`,
`f.cash_max_45m`, `f.tr_max_60m`, `f.last_memo`, `f.last_out_memo`, `f.last_reset_method`,
`f.mins_since_device_change`, `f.mins_since_fail`, `f.mins_since_login`, `f.mins_since_out`,
`f.mins_since_reset`, `f.mins_since_sim_swap`, `f.new_device`.

**The full feature list** (keyword → meaning) is in `problem_set/Night_Watch_Rule_Language.pdf`
§2, pages 11–14. Transcribe it verbatim into `src/nightwatch/features/registry.py` as a
data table, and let the compiler and the evaluator both read from that one table.

**Summary of the table:**

*Counts:* `f.agents_90m`, `f.bills_20m`, `f.card_30m`, `f.card_cnt_5m`, `f.card_count_10m`,
`f.card_txn_15m`, `f.cash_count_60m`, `f.cashouts_10m`, `f.cp_senders_30m`, `f.cust_amt_60m`,
`f.dev_big_60m`, `f.dev_fail_30m`, `f.dev_people_60m`, `f.devices_60m`, `f.failed_25m`,
`f.failed_logins_{N}m` (N ∈ 20, 30, 45, 60), `f.out_cnt_60m`, `f.out_count_{N}m`
(N ∈ 10, 15, 20, 25, 30), `f.payers_60m`, `f.senders_15m`, `f.senders_to_cp_60m`,
`f.small_card_10m`.

*Sums:* `f.cust_amt_60m` (sum of `event.amount` over transfers/logins of the same
customer in 60 min — a transfer/login normally has no amount, so this is normally 0),
`f.out_new_sum_90m`, `f.out_sum_30m_inc`, `f.out_sum_{N}m` (N ∈ 15, 30, 60, 90).

*Maxes:* `f.card_max_30m`, `f.card_max_120m`, `f.cash_max_45m`, `f.tr_max_60m`.

*Lasts:* `f.last_memo`, `f.last_out_memo`, `f.last_reset_method`, `f.new_device`.

*Since:* `f.mins_since_device_change`, `f.mins_since_fail`, `f.mins_since_login`,
`f.mins_since_out`, `f.mins_since_reset`, `f.mins_since_sim_swap`.

### The `facts` map we return

Every response that reached the rule engine carries the value of **every feature and every
built-in fact that an enabled rule of the live ruleset reads**, computed for this event,
with `null` for a missing value.

* Do **not** echo `event.*` fields.
* Do **not** include disabled rules' facts.
* Do **not** include features no rule reads.
* Names not in the keyword table are not graded; echo them as `null` or leave them out.
* Each value is graded separately.
* Responses that did not reach the rule engine may omit `facts` or send `{}`.

**Verified against Night 0** — seq 6 (TRANSFER), live ruleset R-2 has R-ATO-02 and
R-ATO-03 enabled, and the expected `facts` is exactly:

```json
{"f.mins_since_sim_swap":15,"counterparty.is_new":true,"f.out_count_10m":0,"f.failed_logins_45m":2}
```

R-ATO-02 reads `f.mins_since_sim_swap`, `counterparty.is_new`, `event.amount`,
`f.out_count_10m`. R-ATO-03 reads `f.failed_logins_45m`, `f.mins_since_sim_swap`.
`counterparty.first_seen_days` is **not** present (no rule reads it, and `first_seen` is
null anyway). `txn.hour`, `txn.geo_is_home`, `txn.amount_pct_of_monthly_avg`,
`account.balance` are **not** present (no rule reads them). Note `f.out_count_10m` is `0`,
not missing, and `counterparty.is_new` is `true`.

**Ordering of keys in the `facts` map does not matter** (JSON object).

---

## 7. Compiling English into rules

This is the highest-risk component. A mistranslated rule loses the rule-engine dimension
*and* corrupts the night (wrong decision → wrong Taka → wrong facts later).

### Strategy: a deterministic grammar, not an LLM at runtime

We compile at `SESSION_START` / `RULES_UPDATE` time, synchronously, inside the 8 s
request budget. A hand-written, table-driven parser is the right tool:

* The **keyword table** (§2 of the Rule Language PDF) is the complete closed vocabulary.
  The compiler never accepts a word that is not a keyword or a plain-English synonym of
  one.
* Each keyword has a **plain-name → keyword** mapping plus a set of phrasings the desk
  uses (from §1.7). We enumerate them.
* The parser is a **recursive-descent parser over clause structure**:
  split into outcome part + condition part; split condition on `all`/`any`/`not`
  boundaries; each leaf is `(keyword, operator, value)`.
* If anything cannot be resolved → **compile failure → 422 `COMPILATION_FAILED`**.

### Splitting the text

1. **Outcome part.** The text ends with the outcome: `approve it` / `hold it for the
   analysts` / `decline it`; then optionally `as a <reason>`; then optionally
   `and freeze the account`; then optionally `and don't check any further rules` /
   `and keep checking the rest`.
   * `stop` is present iff "don't check any further rules" appears.
   * `freeze` is present iff "freeze the account" appears (only on DECLINE rules).
   * The decision word is always said exactly once.
   * Note the desk's varied phrasing: "decline it as an account takeover, freeze the
   account, and don't check any further rules" vs "Decline it as an account takeover and
   freeze the account when three things come together: ...". The outcome may come
   **before** the condition, or **after** it, and may be split across the sentence.
2. **Condition part.** Find the top-level connective structure.

### Connective detection (the hard part)

* `both ... and ...`, `all of these: ...`, `all three: ...` → `all`
* `either ... or ...`, `any one of these: ...`, `at least one of ...` → `any`
* `it is not the case that ...`, `not ...` → `not`
* "X or more **or** Y" → `any` of two leaves
* "X **and** Y **and** Z" → `all` of three leaves
* "when three things come together: A, B, and C" → `all` of three leaves
* A comma-separated spoken list after a colon → depends on the conjunction used.

Nesting: "either the amount is 50000 Taka or more **or** the account has already sent 1 or
more outgoing payments ... in the 10 minutes before this one" → `any` of two leaves,
nested inside an `all` with the first two conjuncts.

**Disambiguation of "or":** "the amount is 50000 Taka **or more**" is a *boundary
comparison*, not a disjunction. Only a disjunction between two complete clauses is `any`.

### Leaf parsing

A leaf is `<name-phrase> <operator-phrase> <value-phrase>`, where `<name-phrase>` maps to
exactly one keyword:

* Built-in facts and features have **fixed** phrasings (from the table's "Meaning"
  column, e.g. "the customer's latest SIM swap was 60 minutes ago or less" →
  `f.mins_since_sim_swap` with `lte 60`). The desk's phrasing for these is close to the
  table's own wording — **use the table's Meaning column as the canonical phrasing**.
* `event.*` fields are named by meaning: "the amount" → `event.amount`; "the customer's
  segment" → `event.customer.segment`; "the rail" → `event.rail`; "the payee's first seen
  date" → `event.counterparty.first_seen`; "the merchant's category" →
  `event.merchant.category`; etc.
* Numbers: digits in the text; `X or more` → `gte`; `X or less` → `lte`; `more than X` →
  `gt`; `less than X` → `lt`; `at least X` → `gte`; `no more than X` → `lte`; `exactly X`
  → `eq`.
* Open text values: double-quoted string.
* Enum values: plain words → the enum member, e.g. "sent by RTGS" → `RTGS`;
  "elderly customers" → `ELDERLY`; "aged 60 or more" → `60+`.
* Booleans: `true`/`false`.
* Lists: "is one of A, B, C" → `in [A,B,C]`; "is none of ..." → `not_in`.
* `contains_any`: "contains any of ...".
* `is_missing`: "is missing", "is missing or null".

### Design for safety

* **Never guess.** If a phrase maps to zero or to more than one keyword → compile
  failure. A 422 costs one night; a wrong guess costs the night.
* **Resolve ambiguity by the table's exact keyword set.** E.g. `f.out_count_10m` vs
  `f.out_cnt_60m` differ by window and by what is counted — the table's Meaning column
  disambiguates; both the count set and the window must match.
* **Unit-test the compiler against the Night 0 ruleset.** The Rule Language PDF §1.7
  gives the two compiled forms of R-ATO-02 and R-ATO-03 as the *expected output*. That is
  our ground truth (see §8).
* **Keep the compiled ruleset inspectable.** Log the compiled tree per rule id so a human
  can diff it against the English in minutes, not hours.

### The 422 semantics (§1.8)

* **Success** → answer the plain ACK of §8 (`SESSION_START`/`RULES_UPDATE` are non-money
  events).
* **Failure** → `422 {"error":"COMPILATION_FAILED"}`. The event **still takes its seq's
  turn**, and a duplicate of it also gets 422.
* After a failed `SESSION_START`, the night exists with its `config` and accounts but
  **no rules**. Every event that reaches the rule engine then gets the ruleset default.
* After a failed `RULES_UPDATE`, the **previous ruleset stays in force**.
* Compiling counts towards the 8 s budget of that request.

---

## 8. Ground truth we already have (Night 0)

`problem_set/Night_Watch_Night_0.json` is one practice night (`P-03`, session `S-014`)
with every delivery, its wave, and the exact expected status and body.

It contains:

* seq 1 `SESSION_START` with ruleset R-1 (one rule, `R-ATO-02`).
* seq 2, 3 `LOGIN` (failed) — seq 3 arrives **out of order** (wave `ooo`, order `[4,3]`).
* seq 4 `SIM_SWAP`.
* seq 5 `RULES_UPDATE` → ruleset R-2: `R-ATO-02` **reworded** (same meaning, different
  English) plus a new rule `R-ATO-03`.
* seq 6 `TRANSFER` → expected `HOLD` / `ACCOUNT_TAKEOVER` / `["R-ATO-03"]` /
  `balance_after: 65000` / the 4-entry `facts` map above.
* seq 7 `SESSION_END`.

**This is the canonical compiler test.** The Rule Language PDF §1.7 shows the compiled
forms of both rules — our compiler must produce them.

The expected compiled `R-ATO-02` (R-2 wording):

```json
{"id":"R-ATO-02","when":{"all":[
  {"fact":"f.mins_since_sim_swap","op":"lte","value":60},
  {"fact":"counterparty.is_new","op":"eq","value":true},
  {"any":[
    {"fact":"event.amount","op":"gte","value":50000},
    {"fact":"f.out_count_10m","op":"gte","value":1}
  ]}]},
 "then":{"decision":"DECLINE","reason":"ACCOUNT_TAKEOVER","freeze":true},
 "stop":true}
```

And `R-ATO-03`:

```json
{"id":"R-ATO-03","when":{"all":[
  {"fact":"f.failed_logins_45m","op":"gte","value":2},
  {"fact":"f.mins_since_sim_swap","op":"lte","value":60}]},
 "then":{"decision":"HOLD","reason":"ACCOUNT_TAKEOVER"},
 "stop":false}
```

Verify against the practice file at seq 6: `f.out_count_10m = 0` so the `any` is false →
R-ATO-02 does not match; `f.failed_logins_45m = 2` and `f.mins_since_sim_swap = 15` →
R-ATO-03 matches → `HOLD`, not a stop, so evaluation continues (no further rule anyway).
`balance_after = 65000` = 80000 − 15000, because a **HOLD reserves** the amount.

**Also note:** the R-2 wording puts the outcome *first* ("Decline it as an account
takeover and freeze the account when three things come together: ..."). The compiler must
handle outcome-first.

---

## 9. Session state machine

### Per-session state

```
SessionState:
  session_id
  config             # night_start, night_end, hold_capacity_per_hour, gap_timeout_ms, accounts
  accounts: {account_id: AccountState}   # balance, frozen, reserved, hold_open
  customers: {customer_id: CustomerState}
  ruleset: CompiledRuleset | None        # current live ruleset
  ruleset_version
  history: []                             # processed events, in seq order
  responses: {seq: Response}              # stored answers (idempotency)
  payloads: {seq: hash}                   # for PAYLOAD_MISMATCH
  pending: {seq: Event}                   # buffered, not yet processed
  next_expected_seq
  session_end_seen
  holds_used_by_hour: {hour: count}
  confirmed_fraud_payees: set()
```

### Ordering and the gap timeout

* Events arrive out of order. We **buffer** anything with `seq > next_expected_seq` and
  process it only when the gap is filled.
* `gap_timeout_ms` (1500 ms in practice) is how long to wait for a missing event before
  deciding it will never arrive.
* **This is a wall-clock wait, so it must not block the event loop.** The request for the
  event that fills the gap waits; other sessions proceed concurrently.
* When the wait expires, the missing seq is **skipped** — the night continues with the
  next available seq. The skipped seq is never processed later (that would be a
  `STALE_SEQ`).
* **Strictly increasing with `seq`** means the `ts` of a skipped event is known to be
  before the next event. Our feature windows use `ts`, so a skipped event simply never
  enters the history.

### `STALE_SEQ` vs `PAYLOAD_MISMATCH`

* `PAYLOAD_MISMATCH` (409): the seq **has** arrived before with a **different** payload.
  We compare a canonical hash of the event body (excluding `received_at`, which the
  network may vary). Same seq, same payload → **idempotent replay**: return the stored
  response verbatim, do not re-apply money.
* `STALE_SEQ` (409): the event's seq is **behind** `next_expected_seq` and was never
  processed — the night has already moved past it without it. (A duplicate of a
  processed seq is *not* stale; it is idempotent.)

### `SESSION_END` and the night boundary

* `seq = N` is always `SESSION_END`. When we process it, the night is complete.
* An event arriving for a session that already ended → `STALE_SEQ`.
* If `SESSION_END` is itself missing (the gap timeout fires), the session stays open until
  the grader stops using it. We must not crash or leak memory across many sessions.

### Idempotency

* The stored response for a seq is returned **byte-identical** on replay.
* Money is applied exactly once per seq. The response is stored **after** the money effect
  is applied, atomically with the state mutation.

**What counts as a duplicate.** The organizers clarified it: *"A duplicate has the same
session_id, seq, and payload, except that received_at may differ."* So the identity of
an event is:

| Part of the event | Part of the identity? |
|---|---|
| `session_id` | Yes |
| `seq` | Yes |
| The payload — every other field the pack defines | Yes |
| `received_at` | **No** — it may differ between two deliveries |
| Any field the pack does not define | **No** — "Fields that are not listed in this document may appear on any event. Ignore them." |

`received_at` is excluded because Problem Statement §7.2 says it is *"delayed by the
network by different amounts, so it has **no order**"* and *"No rule and no pipeline step
uses it."* A network that re-delivers an event five minutes later must still get the
stored response, not a `PAYLOAD_MISMATCH`.

The consequence that matters for grading: **a duplicate is answered with exactly the
response that seq got the first time, even if the rules have changed since.** The
replay reads the stored response; it does not re-run the pipeline and it does not
re-read the live ruleset. A `RULES_UPDATE` between the two deliveries must not change
the replayed answer.

---

## 10. Concurrency and isolation

* Several nights run at once, with bursts of up to ~30 concurrent requests.
* **Isolation:** every `session_id` gets its own `SessionState`. No shared mutable state
  between sessions — no globals, no module-level caches keyed by anything but a session.
* **Concurrency within a session:** two requests for the same session may arrive
  concurrently (e.g. seq 4 and seq 3 out of order). They must not interleave
  state mutations. Use a **per-session `asyncio.Lock`** around the
  read-buffer-process-store critical section. The lock must be held for the *entire*
  wait-for-gap + process sequence, or the gap-wait must be done outside the lock.
* **Different sessions never block each other.** A per-session lock achieves this.
* **Single-process deployment, in-memory state, per-session `asyncio` locks.**
  **This is a hard requirement, not a preference** — see §10.1.
* Response must be well under the 8 s per-request budget. Target < 100 ms.

### 10.1 The hosting constraint that shapes the architecture

The service **must** run as a long-lived process with state that survives between
requests. It cannot be a stateless serverless function, and it cannot be a service
that sleeps.

**Why this is settled (verified against each provider's published limits, Dec 2026):**

| Host | Spin-down behaviour | Verdict |
|---|---|---|
| **Vercel serverless** | Stateless — process memory does not survive between invocations. Hobby caps at **10 concurrent executions**; grader runs several nights at once with bursts of ~30. Instances not kept warm. | **No** |
| **Vercel + Docker** | Container runtime is beta and runs as a Vercel Function — same stateless model. | **No** |
| **Render (free)** | Spins down after **15 minutes without inbound traffic**; wake takes **~1 minute**. 750 instance-hours/month per workspace. External HTTP requests count as inbound activity, so a keep-alive cron defeats the spin-down. | **Yes — with a keep-alive** |
| **Fly.io (free)** | Free tier now only grants a 7-day trial / $1 credit for new orgs; always-on VMs start ~$2.19/mo. | **Not free** |
| **Koyeb (free)** | 1 vCPU / 512 MB / 2000 MB disk. Supports Docker and scale-to-zero — **turn scale-to-zero OFF**. | **Conditional** |
| **A persistent VM** | Always on, in-memory state intact. | **Yes** |

> **Unless you can guarantee continuous traffic, Render's free tier is not safe for
> this service.**

**But continuous traffic can be manufactured.** Render's spin-down is driven purely
by *inbound traffic*, and Render's own documentation states that an external HTTP
request counts as inbound activity (and wakes the service). So a keep-alive that
pings `/health` every 5 minutes — far below the 15-minute threshold — holds the
instance resident for the whole evaluation window with **no cold start and no
spin-down**, at zero cost.

**The rules for the keep-alive:**

* It must run **outside** the Render service. A sleeping instance cannot ping
  itself awake, and waking it still costs a minute.
* It must probe an endpoint that is **free of side effects**. `/health` must not
  depend on session state and must not create or mutate a session.
* It must be **idempotent and cheap** — one GET, no retries storm, no payload.
* It must **survive a URL change**. The script takes the URL as an argument (or
  `NIGHTWATCH_URL`) rather than hard-coding it.
* It must be **verified**, not assumed: ping, wait 20 minutes, ping again, and
  confirm the second response is fast. A slow second response means the keep-alive
  is not reaching Render and the service is sleeping.

**The residual risk** is a keep-alive outage (a sleeping laptop, a cron provider
incident) lasting more than 15 minutes. The consequence is bounded to the first
request after the gap: it pays a ~1 min cold start and times out. After that the
service is awake again, though any session that was mid-flight at the moment of
the spin-down is lost — the same failure mode as a crash, which is why the
keep-alive must be running before the submission is made, and verified.

**The target: a host that never sleeps.**

| Option | Cost | Notes |
|---|---|---|
| **Render (free) + keep-alive cron** | Free | **The recommended path.** A real container, not a function. 750 instance-hours/month. `onrender.com` hostname, no domain needed. The keep-alive is what makes it safe. |
| **Koyeb (free, scale-to-zero OFF)** | Free tier | A real container, not a function. 1 vCPU / 512 MB / 2000 MB disk, Docker supported. **Must disable scale-to-zero** — a sleeping instance loses all session state. 512 MB is tight but adequate for this workload. |
| **Fly.io** | ~$2.19/mo | A real machine, not a function. Set `min_machines_running = 1`. |
| **Render (paid Starter)** | $7/mo | Always on, no spin-down, no keep-alive to babysit. |
| **DigitalOcean / Hetzner** | ~$4/mo | Most predictable. |
| **A Raspberry Pi at home** | Hardware cost | Needs port forwarding and a stable IP. |
| **Oracle Cloud Always Free** | — | **Unavailable.** The always-free signup tier was closed to new signups, so this is not a usable target. |

**The architectural consequence:** session state lives in the **process memory of a
single long-running server**. Therefore:

* **Exactly one worker process.** `uvicorn --workers 1`. Never `--workers 4` — the
  sessions would be split across four separate memories and every multi-request night
  would diverge.
* **A restart loses every in-flight session.** Mitigated by (a) deploying once and not
  touching it, (b) `restart: always` on the service unit, and (c) a supervisor that
  restarts the process on crash. A night that is in progress during a crash is
  lost — that is why the "no redeploys after 10:00 PM" rule matters operationally.
* **No external database.** A Redis/Postgres round-trip per request would add latency
  and a failure mode we cannot debug in the remaining hours. The state is small (a few
  hundred events per night, a few hundred nights) and fits in memory.
* **Do not put the service behind a serverless adapter.** No Vercel functions, no
  Cloudflare Workers, no Lambda — all lose in-process state between requests.

### 10.2 The fallback, if only a sleeping host is available

If Render free is genuinely the only option, the service **must not** keep state in
process memory. The minimum viable change:

* Keep the session store in an **external, always-available store**. Options, in
  order of preference for the time available:
  1. **Render Postgres** (free, 30 days) — but 30 days expires and the evaluation
     window is 48 hours, so it just barely fits. Risky.
  2. **Upstash Redis** (free tier, serverless, no sleep) — the natural fit. A single
     `GET`/`SET` per request, plus a `HSET` for the ledger.
  3. **A KV store on the platform** (Fly volumes are not free and do not survive
     scale-to-zero).

* **Every state transition must be atomic.** Use a Redis `MULTI`/`EXEC` or a Lua
  script so that "apply the money effect and store the response" is one operation.
  A partial write loses the night.
* **The gap-timeout wait becomes a distributed wait.** A sleeping instance cannot
  hold a lock for 1.5 seconds and expect to still be alive when it wakes.

This fallback roughly triples the complexity of the state layer and risks the
concurrency and idempotency dimensions (26 of the 100 marks). **Spend the time
getting a keep-alive working instead** — it is about ten minutes of work and
costs nothing, where this fallback costs a third of the build and a quarter of the
marks.

**Prefer this fallback over nothing only if the keep-alive genuinely cannot be
made reliable.** If you use it, you are trading a certain loss of the concurrency,
idempotency and stateful dimensions for a free tier.

---

## 11. Analyst verdicts (§10.4)

An `ANALYST_VERDICT` names an earlier event by `ref_seq`.

* If the stored decision for `ref_seq` was **HOLD** and the hold is **still open**:
  * `FRAUD` → the reserved amount is **released** to the sender (the hold becomes a
    decline in effect; the money goes back).
  * `LEGIT` → the reservation becomes a **final debit** (captured), and on an INTERNAL
    transfer the receiving A- account is credited.
* In **every other case** the verdict has **no money effect**: the event was not a HOLD,
  was already resolved, was never processed, was given up, is still in the future, or is
  not a money event.
* A `FRAUD` verdict on a `TRANSFER` also **tells us its payee is a fraudster**, whatever
  we decided about that transfer. From then on, `counterparty.confirmed_fraud` is true for
  every transfer to that payee. A repeated verdict changes nothing more.

**Note:** `ANALYST_VERDICT` is a non-money event → its response is the plain ACK
(`{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}`) — the
money effect is invisible in the response.

---

## 12. FREEZE (§10.5)

* Every later money-out event from a frozen account is declined at step 2 with
  `["ACCOUNT_FROZEN"]`.
* Money coming in is **not** affected.
* A freeze lasts for the rest of the night and **cannot be undone**.

---

## 13. HOLD and analyst capacity (§10.3)

* The analysts can take at most `hold_capacity_per_hour` holds **in each hour, by the
  Dhaka clock, in which the held events happened**.
* **Only final HOLDs use capacity.** A HOLD turned into an APPROVE at step 5 does not.
* **Capacity never comes back during that hour**, not even when an analyst resolves a
  hold.
* `txn.hour` is the Dhaka hour of the event (0–23) — the hour bucket key.

---

## 14. Reason codes

**Fraud families (used by rules):** `ACCOUNT_TAKEOVER`, `MULE_ACTIVITY`,
`SOCIAL_ENGINEERING_SCAM`, `CARD_TESTING`, `DORMANT_REACTIVATION`, `NONE`.

**System codes (set by the pipeline, never by rules):** `ACCOUNT_FROZEN`,
`INSUFFICIENT_FUNDS`, `HOLD_CAPACITY_EXCEEDED`.

**Which reasons appear.** The `reason_codes` list is not "every reason any matched rule
carried". It is **the reasons of the matched rules whose decision is the winning
rule-engine decision** — the organizers' clarification, verbatim: *"reason_codes contains
reasons only from matched rules whose decision is the winning rule-engine decision, not
from every matched rule."*

So when a HOLD rule and a DECLINE rule both match, the DECLINE wins and `reason_codes`
holds only the DECLINE rule's reason. When two DECLINE rules match, both reasons appear,
in evaluation order. The list is empty only when no rule matched — in which case the
ruleset's `default.reason` is used, which is `NONE` in practice.

---

## 15. Module map

```
src/nightwatch/
  api/
    app.py            # FastAPI app: GET /health, POST /decide
    schemas.py        # request/response models
    errors.py         # error codes -> HTTP status mapping
    deps.py           # app wiring, lifespan
  core/
    types.py          # Event, Config, RuleSet, CompiledRule, Condition, Decision...
    clock.py          # Dhaka-hour helpers, window math, minutes-since
    text.py           # NFC + casefold normalisation, number/boundary parsing
    pipeline.py       # the 7-step decision pipeline (§5)
  compile/
    compiler.py       # English -> CompiledRule
    grammar.py        # clause splitting, connective detection
    leaf.py           # name/operator/value resolution against the keyword table
    keywords.py       # the closed keyword vocabulary + plain-name aliases
    outcome.py        # outcome-part parsing (decision/reason/freeze/stop)
  features/
    registry.py       # THE keyword table: every fact and feature, verbatim from the PDF
    evaluate.py       # fact/feature computation for a given event + history
    windows.py        # window predicates, counting, summing, maxing, "since"
  state/
    session.py        # SessionState
    store.py          # session registry, per-session locks
    ledger.py         # balances, reservations, credits, freezes
  engine.py           # rule evaluation over a compiled ruleset
```

---

## 16. Open risks

| Risk | Mitigation |
|---|---|
| **Wrong host → stateless → total failure** | §10.1. Deploy on a persistent VM, one worker, verify with a live two-request test before submitting |
| **A restart mid-evaluation loses every session** | Deploy once, no redeploys after 10:00 PM, `restart: unless-stopped`, systemd/docker healthcheck |
| Compiler mis-parses a rule | Ground-truth test against Night 0's two rules; a table of paraphrases per keyword; **fail loudly (422) rather than guess** |
| Feature window off-by-one on the boundary | The window is **inclusive at both ends**: `ts ∈ [t−W, t]`. Unit-test with an event exactly on the boundary |
| `f.failed_logins_45m` counts the *current* event? | Table says the current event does not count. Follow literally, per feature |
| Feature "current event also counts" set | Only the features that explicitly say so: `f.agents_90m`, `f.cp_senders_30m`, `f.senders_15m`, `f.senders_to_cp_60m`, `f.card_max_120m`, `f.out_sum_30m_inc`. Note `f.payers_60m` does **not** — the PDF says "does not count" for that one |
| Gap timeout blocks the loop | Per-session lock; wait **outside** the global path; other sessions unaffected |
| Multi-worker state split | Single worker, in-memory — enforced in the systemd unit and the Dockerfile CMD |
| Facts map contains an extra key | Extra keys are not graded, but a **missing** key is a lost check. Be exact about *which* features a rule reads |
| A rule reads a feature the night never has | The feature is `null` in the `facts` map and the leaf is false |
| Out-of-order delivery changes `ts` ordering | `ts` is strictly increasing with `seq`, so **buffering by `seq` also orders `ts`**. Use `seq` order for history, not arrival order |
| GitHub repo made public too early | The rulebook: keep private until 10:00 PM, public by 10:05 PM. Automate with a scheduled toggle, not a manual click at 10:02 PM |
| Deployment URL changes at the last minute | Submit the final URL and **verify it 5 minutes before the deadline** |
| Two rules match and we report the first one's reason | The engine is **strictest-wins**, and `reason_codes` carries only the reasons of the matched rules that share the winning decision. Unit-tested in `tests/unit/test_engine.py` |
| A `stop` rule is treated as just another vote | A matching `stop: true` rule ends the evaluation; later rules are never evaluated, so they cannot change the outcome |
| A duplicate is rejected as `PAYLOAD_MISMATCH` because `received_at` moved | The identity hash **excludes `received_at`** (and any field the pack does not define). A duplicate replays the stored response verbatim |

---

## 17. Professional standards for this build

This is a hackathon with four hours, but the repo is a deliverable that judges read
(complete README, tech stack, AI assistant disclosure) and a teammate must be able to
explain. The code should read like a real service, not a script.

**Non-negotiables**

* **Typed.** Every public function has type hints. `mypy --strict` on `src/` is clean.
* **Documented.** Every module has a module docstring explaining *why* it exists, not
  what it does. Public functions have docstrings that quote the PDF sentence they
  implement, so a reader can trace any line back to the spec.
* **Structured logging.** `structlog` or stdlib `logging` with a JSON formatter.
  Log `session_id`, `seq`, `type`, `decision`, `matched_rules`, `duration_ms` on every
  `/decide`. **Never** log the raw customer payload at INFO — memo text, names and
  amounts are PII-shaped even though the data is synthetic. Never log a compiled
  ruleset's full text at INFO; log it at DEBUG.
* **Typed errors.** A hierarchy of exception classes (`NightWatchError` and subclasses
  `ValidationError`, `CompilationError`, `StateError`) — not bare `except Exception`
  with a print.
* **No silent failures.** Every catch block either recovers in a documented way or
  re-raises with context. No `pass` in an `except` block.
* **Configuration from the environment.** No hardcoded hosts, ports, secrets or URLs.
  A `Settings` object built from `os.environ` with typed fields and defaults.
* **Tests are part of the deliverable.** Unit tests for pure logic, integration tests
  for the HTTP surface. Aim for the risky paths to be covered, not for a coverage
  number.
* **Lint and format.** `ruff check` and `ruff format` clean. `mypy --strict` clean.
  A `pre-commit` config so the team cannot commit broken code by accident.

**What "professional" does NOT mean here**

* No microservices. No message queue. No database. No Redis. No ORM. No DI framework.
* No over-engineering behind an interface with one implementation "in case we swap it
  later" — we are not swapping it later.
* No abstractions for hypothetical requirements. The keyword table is the one thing
  that genuinely needs to be data-driven, and it is.
* **The one real architectural line:** `core/` and `compile/` and `features/` are pure
  functions over plain data with no I/O and no framework imports. `api/` is the only
  layer that knows about HTTP. `state/` owns the mutable session state. That boundary
  is what makes the whole thing testable without a running server, and it is worth
  defending.

**Repository hygiene**

* Conventional commits: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:`.
  The rulebook wants "regular commits" and a commit hash — the commit history should
  look like a real project, which means many small commits, not three giant ones.
* Every commit passes CI (lint + types + tests).
* A `CHANGELOG.md` that reads like one.
* `LICENSE` — MIT, with the team name and the year.

---

## 18. Security

The service is public and unauthenticated by design — the grader calls it with no
credentials, and adding auth would break every check. But "unauthenticated" is not
"unhardened". These are cheap and must be done.

**What the threat model actually is:** anyone on the internet can POST arbitrary
events to `/decide` and make the service allocate memory, spin CPU, and corrupt its
own state. The grader's traffic is legitimate; the rest is not distinguished by
anything except *shape*.

**Controls to implement**

| Control | Why |
|---|---|
| **Request body size cap** (e.g. 256 KB — a middleware checks `Content-Length` and caps the read) | An unbounded body is a trivial memory-exhaustion vector. Real bodies are a few KB. |
| **Max concurrent in-flight requests** (e.g. 64) with a fast 503 beyond that | The grader bursts ~30. Unbounded concurrency is a DoS vector. |
| **Per-IP rate limit** on `/decide` (e.g. 120 req/min — generous enough for the grader's bursts) | The grader sends several nights at once from one IP. A burst of 30 must not be throttled; a flood must be. |
| **Session cap** — at most N live sessions (e.g. 500), evicting the least-recently-active | The grader creates some number of nights. An attacker creating millions exhausts memory. Evict LRU, not oldest: an active night must never be evicted for a new one. |
| **Session TTL** — drop sessions idle beyond the evaluation window | Bounds memory growth. Must be generous (24–48 h) so a legitimate night is never evicted mid-flight. |
| **Ruleset size limits** — cap the number of rules (e.g. 500), each rule's `text` length (e.g. 8 KB), and the total ruleset size | The compiler parses untrusted text. A pathological rule could cause deep recursion or quadratic parsing. |
| **Recursion depth limit in the compiler** | The parser recurses on nested `all`/`any`/`not`. Untrusted text could blow the stack. Cap depth at ~20 and fail the compile (→ 422) if exceeded. |
| **Event-field length caps** | A single `memo` of 10 MB is legal JSON. Cap string lengths (e.g. 4 KB for `memo`, 256 for ids); reject longer as `INVALID_FIELD`. |
| **Strict validation, no coercion** | Never `int(x)` on a string, never `bool("false")`. The PDF requires strict types — booleans are not numbers. Coercion is both a correctness bug and an injection surface. |
| **No secrets, ever** | No API keys, database URLs or tokens in the repo, the image, or the logs. The service needs none. |
| **No filesystem writes from request data** | The only writable path is the log. `memo` and `name` must never reach a path, a log format string, or a shell. |
| **Structured logs, no injection** | `structlog` with JSON output. Never build a log line by f-string-concatenating user data into a format string. |
| **Non-root container** | The Dockerfile runs as a non-root user. No `privileged`, no `cap_add`, never mount the Docker socket. |
| **Only ports 80/443 open** | The app listens on 8000 but binds to `127.0.0.1`; Caddy is the only public surface. |
| **Bounded log output** | Rotation is set in the compose file. An attacker must not be able to fill the disk and take the service down — that would zero the score. |
| **No debug endpoints in production** | `/docs` and `/redoc` expose the schema. Disable them behind a setting. |

**Explicitly not doing** (and why it is fine):

* **No API key / auth on `/decide`.** The grader sends no credentials. Auth would
  make every check fail.
* **No per-session random tokens.** Same reason — it would change the wire contract.
* **No WAF or CDN.** Caddy plus the controls above are enough for a 48-hour window
  against a non-adversarial grader.

**The realistic threat in this competition** is not a targeted attack; it is an
accident — a malformed rule text, a huge payload, a client that disconnects
mid-request. The controls above mostly protect against that, which is why they are
worth the twenty minutes.

---

## 19. Plan quality — is this ready for a high score?

**What is solid**

* The contract is resolved from the official pack, not guessed. Every ambiguity
  (error-code precedence, `STALE_SEQ` vs idempotent replay, the gap-timeout skip,
  whether a `stop: false` rule changes the outcome, the exact "current event also
  counts" feature set) is documented with its rationale.
* The compiler has executable ground truth: the Rule Language PDF prints the
  compiled form of Night 0's two rules, transcribed in `tests/fixtures/night0.py`.
  The R-1 and R-2 wordings of the same rule must compile to an identical tree —
  the sharpest test available.
* The `facts` map semantics are pinned: only what enabled rules read, `0` vs `null`
  distinguished, verified against Night 0 seq 6.
* The deployment target is correct, and the failure mode of the wrong one
  (serverless / sleeping host) is understood before it costs a night.

**Where the score is actually at risk**

| Risk | Weight | Mitigation in the plan |
|---|---|---|
| The compiler mis-parses a rule the hidden nights use | 14 + 12, and cascades | Fail loudly rather than guess; exhaustive alias table; the PDF's Meaning column as canonical phrasing |
| The compiler *cannot* parse a valid rule → 422 → the night has no rules | Same | A 422 still yields the ruleset default for every event — better than a wrong tree |
| A feature's window or "current event counts" semantics is off by one | 18, and cascades | Feature metadata derived mechanically from the PDF table; boundary tests |
| The gap-timeout design mishandles a skipped seq | 12 + 12 | Buffered reorder with a per-session event, skip-on-timeout, STALE_SEQ for a late arrival |
| Hold capacity / freeze / verdict semantics are subtly wrong | 12 + 10 | Explicit unit tests for each |
| Hosting spins down or splits state | Everything | A host that never sleeps (Koyeb free with scale-to-zero off), one worker, verified with a two-request live test before submitting |
| Running out of time before the compiler is done | Everything | The prompt order puts the compiler third; the appendix says to cut deployment before the compiler |

**What would improve the score further, in priority order**

These four are implemented as **Prompt 7** (optional) in `docs/PROMPTS.md`. Run it
only once the public URL is live and the practice night replays clean.

1. **A compiler differential fuzzer.** Generate rule texts from the keyword table
   (permuting the phrasings the desk uses), compile them, and check the tree against
   an independently built expectation. Highest leverage: the compiler is where the
   points are, and a fuzzer finds gaps a human misses.
2. **A paraphrase corpus.** Write down every phrasing of every keyword the desk might
   use, from §1.7 of the Rule Language PDF, and unit-test the resolver against all.
3. **A "second opinion" compile mode.** Compile the same text two ways (strict and
   lenient) and fail the compile if they disagree. Catches ambiguity in the text.
4. **Replay the practice night in every delivery permutation** — not just the given
   wave order — and assert the answers are identical. Cheap, and it targets the
   out-of-order dimension directly.

**Honest assessment.** The plan is thorough and the design decisions are the right
ones. The realistic outcome depends almost entirely on execution: the compiler is
where the points are, and it is the part most likely to have gaps the hidden nights
expose. If time runs short, protect the compiler and the features — a night that
returns the ruleset default (because of a 422) still earns its validation, isolation
and part of its rule-engine marks, whereas a night with a *wrong* tree earns almost
nothing and cascades.
