# Prompt Pack — Opus 4.8 build sequence

Seven prompts, run in order, plus one optional. Each one is self-contained: paste it
into puku-cli with Opus 4.8 as the model, from the repo root.

**Prompts 0–6 are the build. Prompt 7 is optional** — it buys margin on the two
components where a silent bug costs the most (the compiler, and out-of-order
delivery). Only run it once the public URL is live and the practice night replays
clean.

## How to start (right now)

1. **Open the repo root:** `cd /home/artim/Projects/Ruet_Project`
2. **Create the private GitHub repo** — <https://github.com/DiprajMitra/Night_Watch>
   → **+ → New repository** → name `Night_Watch` → **private** → do NOT tick
   "Add a README" (you have one). Do this **first**, because the rulebook requires a
   repo "created after 6:00 PM", and it takes two minutes.
3. **Paste Prompt 0** (below) into puku-cli. Wait for it to finish and commit.
4. **Paste Prompt 1**, then 2, 3, 4, 5, 6 — one at a time, in order. After each,
   confirm the four checks pass and a commit landed.
5. **After Prompt 6**, deploy, run the smoke test against the live URL, record the
   video, submit. **Prompt 7 is optional** — run it only if the URL is live, the
   night replays clean, and you have 30+ minutes of slack before the deadline.

Do **not** paste all seven at once. The prompts depend on each other's output, and
running them concurrently will produce a mess of half-written modules.

If you want the AI to pick the model for you, say so in the prompt itself
("use Opus 4.8") — puku-cli routes per request, so naming the model in the prompt
is the reliable way to pin it.

**Ground rules for every prompt**

* Read `docs/DESIGN.md` first. It is the contract. If the PDF and `DESIGN.md` disagree,
  the PDF wins — and then **update `DESIGN.md`** in the same change.
* Read the cited pages of `problem_set/Night_Watch_Rule_Language.pdf` and
  `problem_set/Night_Watch_Problem_Statement.pdf` before touching the code they
  describe. Do not work from memory of them.
* Never invent behaviour. If something is ambiguous, resolve it against the pack, record
  the reading in `docs/DESIGN.md` under §16, and move on.
* Write tests before the code that they test.
* Keep every `/decide` request under **8 s**; target under 100 ms.
* After each prompt: `ruff check .`, `ruff format --check .`, `mypy src/nightwatch`
  and `pytest -q` must all be clean before you move on.
* **Commit after every prompt**, with a conventional-commit message. The rulebook wants
  a repo "created after 6:00 PM with regular commits" and a commit hash — the history
  has to look like a real project.

---

## Prompt 0 — Repo hygiene and ground truth (do this first)

```
Set up the repository for the Byte City "Night Watch" service and lock in the
ground truth before writing any behaviour.

Context:
- docs/DESIGN.md is the full contract. Read it completely first.
- problem_set/Night_Watch_Night_0.json is one complete practice night with the
  grader's exact expected status and body for every delivery. It is our only
  executable specification.
- problem_set/Night_Watch_Rule_Language.pdf section 1.7 (page 8) gives the COMPILED
  form of the two rules in Night 0. That is the canonical expected output of our
  compiler.

Do this:
1. Read docs/DESIGN.md in full.
2. Read problem_set/Night_Watch_Rule_Language.pdf pages 3-16 (the whole language +
   keyword table).
3. Read problem_set/Night_Watch_Problem_Statement.pdf pages 6-16.
4. Read problem_set/Night_Watch_Night_0.json in full.
5. Create tests/fixtures/night0.py that loads the practice night and exposes helpers:
   - `deliveries()` -> the raw delivery list
   - `by_seq()` -> {seq: delivery}
   - `ruleset_R1()` and `ruleset_R2()` -> the two rulesets
   - `expected_response(seq)` -> the expected body
   - `expected_status(seq)` -> the expected status
   - `event(seq)` -> the raw event
   - `english(rule_id, version)` -> the English text of a rule
   - `compile_targets()` -> [(english_text, expected_compiled_rule), ...] built from
     Night 0's R-ATO-02 (both wordings) and R-ATO-03, using the compiled forms printed
     in Rule Language PDF section 1.7. Transcribe them EXACTLY as printed there,
     including the nesting order of all/any.
   NOTE: tests/fixtures/night0.py already exists in the repo with exactly this shape.
   Read it, verify it against the JSON and the PDF, and fix it if it disagrees. Do
   not rewrite it from scratch if it is already correct.
6. Create tests/fixtures/expected_facts_seq6.py holding the exact expected facts map
   for Night 0 seq 6:
   {"f.mins_since_sim_swap":15,"counterparty.is_new":true,"f.out_count_10m":0,
    "f.failed_logins_45m":2}
7. Write tests/test_ground_truth.py that asserts the fixture data matches the pack:
   - the compiled rule JSON in compile_targets() equals the JSON shown in Rule
     Language PDF section 1.7
   - the facts map for seq 6 has exactly those 4 keys and values
   - the delivery order derived from the night's wave spec is [1,2,5,6,7,4,3]
   Mark tests that require the not-yet-written compiler with @pytest.mark.skip and a
   reason; we un-skip them in Prompt 3.
8. Create docs/GLOSSARY.md: one line per keyword of the table, grouped into event
   types / event fields / built-in facts / features / outcome words, so a human can
   eyeball coverage. (A version already exists - extend it if needed.)
9. Project hygiene:
   - Add to pyproject.toml: `structlog`, `pydantic-settings`, `mypy`, `pytest-cov`,
     `types-*` stubs as needed. Add `[tool.mypy] strict = true` scoped to src/.
   - Add a `pre-commit` config running ruff, ruff-format and mypy.
   - Add `CHANGELOG.md` (Keep a Changelog format) and `LICENSE` (MIT, team name, 2026).
   - Add `Makefile` with targets: `make install`, `make lint`, `make typecheck`,
     `make test`, `make replay`, `make check` (lint + typecheck + test).
   - Set up mypy strict so it is clean from the start.
10. Set up the git repo properly:
    - `git config` is NOT to be touched globally. Use local config only if needed.
    - Make the FIRST commit now with a message like:
      `chore: scaffold Night Watch service, pin ground truth from Night 0`
    - The repo stays PRIVATE. Do not create a remote yet - we do that in Prompt 6 so
      the repository is genuinely "created after 6:00 PM".
    - Add the CI workflow (already present at .github/workflows/ci.yml) - verify it
      runs lint + typecheck + tests.

Do not write any service code yet. Run `make check`; everything must pass.
Then commit.
```

---

## Prompt 1 — Types, clock and text primitives

```
Build the foundation layer of the Night Watch service: types, Dhaka clock helpers
and text normalisation. No HTTP, no rules yet.

Read docs/DESIGN.md sections 4, 6, 7, 15 and 17, and Rule Language PDF sections
1.4-1.6 and section 2 before starting. DESIGN.md section 17 states the professional
standards this codebase follows - typed, documented, structured logging, typed errors,
no silent failures.

Files to create:

src/nightwatch/core/types.py
  - Event: a frozen dataclass carrying session_id, seq, type, ts, received_at and the
    type-specific fields, plus helpers: .customer, .account_id, .amount, .memo,
    .customer_id, .device_id, .card_id, .geo, .rail, .agent_id,
    .counterparty_account_id, .merchant, .beneficiary, .ref_seq, .verdict.
  - Account, Customer, Counterparty, Beneficiary, Merchant, SessionConfig, RuleSet,
    Rule, CompiledRule, Condition (sum type: Leaf/All/Any/Not), Leaf,
    Outcome (decision, reason, freeze), Decision enum, ReasonCode enum.
  - Condition is a frozen dataclass tree.
  - CompiledRule: id, priority, enabled, condition, outcome, stop.
  - RuleSet: version, default_decision, default_reason, rules (already sorted by
    (priority, id) ascending).
  - Every class gets a docstring. Use StrEnum for Decision and ReasonCode.

src/nightwatch/core/errors.py
  - A typed exception hierarchy: NightWatchError(Exception) with subclasses
    ValidationError (carries an error code such as "MISSING_FIELD"), CompilationError,
    StateError. Each carries the wire error code and a human message.
    The API layer maps these to HTTP status + {"error": "<CODE>"}.

src/nightwatch/core/clock.py
  - parse_timestamp(s) -> datetime. Format is exactly
    YYYY-MM-DDTHH:MM:SS+06:00. Reject anything else with a ValueError; the API layer
    turns that into 400 INVALID_FIELD.
  - dhaka_hour(dt) -> int, 0-23. All timestamps are already +06:00 so this is dt.hour.
  - minutes_since(earlier, later) -> int, whole minutes rounded down, never negative.
  - in_window(earlier_ts, now_ts, window_minutes) -> bool. The window is INCLUSIVE at
    both ends: earlier_ts in [now_ts - W, now_ts].
  - days_since(first_seen_date, now) -> int. first_seen is a YYYY-MM-DD date; count
    calendar days in Dhaka. Rule Language 1.5: "How many days ago, counted on a
    calendar in Dhaka, the customer first paid this payee."

src/nightwatch/core/text.py
  - normalise(s) -> str: Unicode NFC, then casefold. Used by contains_any on BOTH
    sides.
  - parse_number(text) -> int | None: digits with optional sign, no separators, no
    abbreviations. "-5" parses to -5.
  - parse_boundary(op_word, number) -> (op, value): map the desk's boundary phrases to
    operators. "X or more" / "at least X" -> gte; "X or less" / "no more than X" -> lte;
    "more than X" / "above X" -> gt; "less than X" / "under X" / "below X" -> lt;
    "exactly X" -> eq.
  - contains_any(substrings, haystack) -> bool: true if any needle occurs in haystack
    after normalising both. An empty needle list is false.

Rules:
- No third-party text/NLP libraries. Standard library only in this layer.
- Docstrings on every public function, quoting the exact PDF sentence it implements, so
  any line can be traced back to the spec.
- Full type hints. `mypy --strict` clean.
- Unit tests in tests/unit/test_types.py, test_clock.py, test_text.py, test_errors.py
  covering the boundary cases: a timestamp exactly on the window edge (inclusive),
  minutes_since rounding down (90s -> 1, 119s -> 1, 120s -> 2), NFC normalisation of a
  decomposed Bengali string, and contains_any with an empty list.

Then run `make check`. Then commit: `feat(core): typed foundations for events, clock and text`.
```

---

## Prompt 2 — The keyword table and feature computation

```
Build the keyword table and the feature/fact computer. This is the highest-value
component: 18 of the 100 scoring marks are "Facts & features", and the wrong value
here corrupts the whole night.

Read docs/DESIGN.md sections 6, 7 and 17, and Rule Language PDF section 2 (pages 9-15)
in full. Transcribe the keyword table VERBATIM. Do not paraphrase the Meaning column.

Files to create:

src/nightwatch/features/registry.py
  One authoritative table. For each keyword record:
    - keyword (e.g. "f.out_count_10m", "event.customer.segment",
      "counterparty.is_new", "txn.hour")
    - kind: "event_field" | "builtin" | "feature"
    - the verbatim Meaning text from the PDF
    - for features: the type (integer/string/boolean/null), the window in minutes, the
      event types that count, the key it shares with the current event, whether the
      current event also counts, and what "nothing counts" yields (0 vs missing).
    - for event fields: the dotted path into the event.
  Derive the feature metadata MECHANICALLY from the Meaning text, not by hand-typing
  40 separate bespoke functions. Write a small set of generic feature families and
  let the table select among them:
    - count_events(types, key_field, window, current_counts, amount_filter)
    - count_distinct(types, key_field, window, current_counts)
    - sum_amount(types, key_field, window, current_counts, filters)
    - max_amount(types, key_field, window, current_counts)
    - last_event(types, key_field, selector)   -> the memo/method/device of the latest
    - mins_since(types, key_field, selector)   -> whole minutes since the latest
  That keeps the semantics in ONE place and auditable against the PDF column.
  The table should be a frozen module-level constant, validated at import time
  (no duplicate keywords, every keyword has a Meaning, every feature has a family).

src/nightwatch/features/windows.py
  - The history model: a list of already-processed events for the session, in seq order.
  - Helpers: events_in_window(history, now_ts, window), matching_key(event, key_field),
    value_of(event, path).

src/nightwatch/features/builtin.py
  - The 8 built-in facts, implemented one by one:
    account.balance (money-out only, the AVAILABLE balance just before this event),
    txn.hour (Dhaka hour 0-23, money-out only), txn.geo_is_home (money-out events
    that carry a geo; MISSING on the others),
    txn.amount_pct_of_monthly_avg = floor(amount*100/max(1, avg_monthly_out)),
    counterparty.is_new (TRANSFER only), counterparty.first_seen_days (TRANSFER only,
    null if first_seen is null), counterparty.confirmed_fraud (TRANSFER only),
    counterparty.mins_since_beneficiary_add (TRANSFER only, null if never).

src/nightwatch/features/evaluate.py
  - compute_facts(event, history, session, ruleset) -> dict[str, Any]
    Computes EVERY built-in fact and EVERY feature defined in the table.
  - facts_read_by(ruleset) -> set[str]
    The set of keywords read by any ENABLED rule of the live ruleset. The response's
    facts map must contain exactly these (and nothing else).
  - Semantics to honour precisely:
    * "The current event also counts if it qualifies" applies ONLY to the features whose
      Meaning says so. In the PDF that is f.agents_90m, f.cp_senders_30m, f.payers_60m,
      f.senders_15m, f.senders_to_cp_60m, f.card_max_120m. Every other feature says
      "The current event does not count."
    * Count features with no matches are 0. Max/last/since features with no matches
      are MISSING (null).
    * "Earlier" means in the processed history, regardless of the decision the event
      got.
    * A past event counts only if it shares the key value with the current event; if
      the current event has no value for the key, the feature has no value; a past
      event with no value for the key never counts.
    * Windows are INCLUSIVE at both ends: ts in [t-W, t].
    * "since" is whole minutes rounded down.

Tests:
- tests/unit/test_features.py with a hand-built history and explicit expectations for
  at least: f.out_count_10m, f.out_count_30m, f.failed_logins_45m,
  f.failed_logins_20m/30m/60m, f.mins_since_sim_swap, f.mins_since_login,
  f.mins_since_out, f.mins_since_reset, f.mins_since_device_change,
  f.mins_since_fail, f.last_memo, f.last_out_memo, f.last_reset_method,
  f.new_device, f.card_cnt_5m, f.card_count_10m, f.card_30m, f.card_txn_15m,
  f.card_max_30m, f.card_max_120m, f.small_card_10m, f.cash_count_60m,
  f.cashouts_10m, f.cash_max_45m, f.cust_amt_60m, f.dev_big_60m, f.dev_fail_30m,
  f.dev_people_60m, f.devices_60m, f.bills_20m, f.agents_90m, f.cp_senders_30m,
  f.payers_60m, f.senders_15m, f.senders_to_cp_60m, f.out_cnt_60m,
  f.out_new_sum_90m, f.out_sum_30m_inc, f.out_sum_15m/30m/60m/90m, f.tr_max_60m,
  and every built-in.
- Include boundary tests: an event exactly W minutes earlier IS counted; W+1 minutes
  earlier is NOT.
- A test that a feature's value is null when the current event has no value for the
  shared key.
- A test that a feature marked "current event does not count" really excludes the
  current event, and one that a "current event also counts" feature includes it.
- A test that the registry table has no duplicate keywords and that every PDF keyword
  is present (assert the exact expected keyword set - transcribe the list from the
  PDF's section 2 headings).

Then run `make check`. Then commit:
`feat(features): keyword registry and the feature/fact computer`.
```

---

## Prompt 3 — The rule compiler (English -> conditions)

```
Build the compiler that turns a rule's English text into a condition tree. This is
the hardest component: a mistranslated rule produces a wrong decision, which costs
the rule-engine marks AND corrupts the night (wrong Taka, wrong later facts).

Read docs/DESIGN.md sections 4, 7 and 17, and Rule Language PDF sections 1.1-1.8
(pages 3-9) in full. Section 1.7 is the specification of the desk's phrasing
conventions; section 1.8 is the 422 semantics.

Design constraints:
- Deterministic. No LLM, no network, no ML model at runtime. A hand-written
  table-driven parser.
- The vocabulary is CLOSED. Only the keywords in the keyword table may be used. If a
  phrase resolves to zero keywords, or to more than one, the compile FAILS. Never
  guess - a wrong guess is worse than a 422, because a 422 costs one night while a
  wrong guess corrupts the night and every later event in it.
- Compile time must be well under 8 s. It happens synchronously inside the
  SESSION_START / RULES_UPDATE request.
- The compiler is a PURE function of (text) -> CompiledRule. No I/O, no framework
  imports. That is what makes it testable and trustworthy.

Files to create:

src/nightwatch/compile/keywords.py
  - The plain-name and phrasing aliases for every keyword, plus the operator phrases
    and the boundary phrases from Rule Language 1.7.
  - e.g. for f.out_count_10m, the phrasings the desk uses for it. Build this
    exhaustively from the Meaning column of the keyword table plus section 1.7's
    boundary/not/list/grouping conventions.
  - The alias table is data, not code. One dict per keyword.

src/nightwatch/compile/leaf.py
  - resolve_name(phrase) -> keyword | None
  - resolve_operator(phrase) -> op | None
  - resolve_value(op, phrase) -> value
  - parse_leaf(text) -> Leaf
  - Value typing per the PDF: strings exact and case-sensitive, integers whole,
    booleans are NOT numbers, enums map from plain words ("sent by RTGS" -> RTGS,
    "elderly customers" -> ELDERLY, "aged 60 or more" -> "60+"), lists for in/not_in,
    quoted strings for open text values.

src/nightwatch/compile/grammar.py
  - The connective layer: "both ... and ...", "all of these:", "all three:",
    "either ... or ...", "any one of these:", "at least one of ..." -> all/any;
    "it is not the case that ...", "not ..." -> not.
  - "X or more" is a BOUNDARY comparison, not a disjunction. Only a disjunction
    between two complete clauses is an `any`.
  - "when three things come together: A, B, and C" -> all of three leaves.
  - A spoken list after a colon: "three things: ..." -> all; "one of these: ..." -> any.
  - Nesting must work: the canonical example is
    "either the amount is 50000 Taka or more or the account has already sent 1 or more
     outgoing payments ... in the 10 minutes before this one"
    nested inside an all with two other conjuncts.

src/nightwatch/compile/outcome.py
  - parse_outcome(text) -> Outcome
  - The outcome may come BEFORE or AFTER the condition. Examples to handle:
      "then decline it as an account takeover, freeze the account, and don't check any
       further rules."
      "Decline it as an account takeover and freeze the account when three things come
       together: ..."
      "hold it for the analysts as an account takeover, and keep checking the rest."
  - The decision word is said exactly once. Reason codes come from the fixed set.
  - freeze is true iff "freeze the account" appears (only on DECLINE rules).
  - stop is true iff "don't check any further rules" appears; "keep checking the
    rest" means stop is false.
  - The words "stop", "block", "reject", "flag", "allow" are never outcomes.

src/nightwatch/compile/compiler.py
  - compile_ruleset(ruleset_json) -> CompiledRuleset
  - compile_rule(rule_json) -> CompiledRule
  - Raises CompilationError on any unresolved phrase, unknown keyword, missing
    outcome, or unparsable structure.
  - Sort compiled rules by (priority ascending, id ascending). Disabled rules are kept
    in the list but never evaluated and never contribute facts.
  - Log the compiled tree per rule id at DEBUG, one line of JSON, so a human can diff
    it against the English in seconds. Never at INFO - it is verbose.

src/nightwatch/core/engine.py
  - evaluate(ruleset, facts) -> MatchResult
  - Evaluate rules in (priority, id) order. The FIRST rule whose condition is true
    wins. Return its decision, reason, freeze flag, stop flag and its id.
  - stop means "no later rule is evaluated". If the matched rule does not stop,
    evaluation continues - but only the first match is reported.
  - IMPORTANT, re-read Rule Language section 1.2 and the Night 0 expectation: a rule
    with stop=false does NOT change the outcome of the matched rule; it only means
    evaluation continues. matched_rules is the list of rules that matched, in
    evaluation order.

Tests (tests/unit/test_compiler.py):
- THE GROUND TRUTH: compile Night 0's R-ATO-02 (R-2 wording) and R-ATO-03 and assert
  the compiled JSON is exactly what Rule Language PDF section 1.7 prints. Use the
  fixtures from Prompt 0. Un-skip the compiler tests in test_ground_truth.py.
- Compile Night 0's R-ATO-02 (R-1 wording) too - the SAME rule said differently. It
  must compile to the SAME condition tree as the R-2 wording. That equivalence is the
  single most important test in the project.
- Unit tests for the grammar: all/any/not, nested, spoken lists, "or more" vs
  disjunction, boundaries, lists, quoted strings, enums, booleans, is_missing.
- Tests that a nonsense rule raises CompilationError, not a silently wrong tree.
- A test that the compiler never returns a keyword outside the registry table.

Then run `make check`. Then commit:
`feat(compile): deterministic English to condition-tree compiler`.
```

---

## Prompt 4 — Session state, ordering, idempotency

```
Build the session state machine: per-session state, out-of-order buffering with the
gap timeout, idempotency, and the ledger.

Read docs/DESIGN.md sections 9, 10, 13 and 17, and Problem Statement sections 6 and 7.

Files to create:

src/nightwatch/state/session.py
  - SessionState: session_id, config, accounts (balance, frozen, reserved),
    customers, ruleset, ruleset_version, history (processed events in seq order),
    responses (seq -> stored response), payload_hashes (seq -> canonical hash),
    pending (seq -> buffered event), next_expected_seq, session_end_seen,
    holds_used_by_hour, confirmed_fraud_payees.

src/nightwatch/state/ledger.py
  - Available balance = balance - reserved.
  - apply_debit(account, amount), apply_reserve(account, amount),
    release_reservation(account, amount), capture_reservation(account, amount),
    apply_credit(account, amount), freeze(account).
  - A reservation belongs to the HOLD event that created it, so a later ANALYST_VERDICT
    on that seq can release or capture it. Keep a hold record per seq.

src/nightwatch/state/store.py
  - A registry of sessions, keyed by session_id. In-memory, single process.
  - One asyncio.Lock PER SESSION. Different sessions never block each other.
  - get_or_create, get, remove, and a janitor that evicts sessions idle for too long.

src/nightwatch/core/pipeline.py
  - The 7-step pipeline from DESIGN.md section 5.
  - Step 1 money in -> credit, APPROVE, ["NONE"], no rules.
  - Step 2 frozen -> DECLINE ["ACCOUNT_FROZEN"], matched_rules [], actions [].
  - Step 3 insufficient -> DECLINE ["INSUFFICIENT_FUNDS"], matched_rules [], actions [].
  - Step 4 evaluate the live ruleset.
  - Step 5 hold capacity: if decision is HOLD and holds_used_by_hour[dhaka_hour] >=
    hold_capacity_per_hour, the decision becomes APPROVE and reason_codes becomes
    ["HOLD_CAPACITY_EXCEEDED"]; matched_rules does NOT change. Only final HOLDs consume
    capacity.
  - Step 6 freeze: if the final decision is DECLINE and the matched rule had
    freeze=true, actions = [{"type":"FREEZE","account_id": account_id}].
  - Step 7 apply the money effect, set balance_after, store the response.
  - Money-out events: APPROVE debits, HOLD reserves (and lowers the available balance),
    DECLINE does nothing.
  - An approved INTERNAL transfer credits the receiving A- account immediately; a held
    one credits it only if an analyst later says LEGIT.
  - balance_after is the AVAILABLE balance of account_id after this event (money events
    only). Verify against Night 0 seq 6: a HOLD of 15000 from 80000 gives 65000.
  - Non-money events skip the whole pipeline and get the plain ACK.

src/nightwatch/core/ordering.py
  - The ordering algorithm.
  - An event with seq < next_expected_seq that we have already processed is an
    IDEMPOTENT replay: return the stored response verbatim, do not re-apply money.
  - An event with seq < next_expected_seq that we have NOT processed is STALE_SEQ.
  - An event with a seq we already have but a DIFFERENT canonical payload is
    PAYLOAD_MISMATCH. Canonicalise by hashing the event body EXCLUDING received_at
    (the network may vary it) and excluding unknown extra fields.
  - An event with seq > next_expected_seq is BUFFERED in pending.
  - After accepting an event, drain pending while pending[next_expected_seq] exists.
  - GAP TIMEOUT: after buffering, wait up to config.gap_timeout_ms for
    next_expected_seq to arrive. The wait must NOT block other sessions - do it with
    an asyncio.Event per expected seq, or a condition variable, not a sleep loop that
    holds a global lock. The per-session lock must not be held across the wait, or
    must be released before waiting, otherwise a late-arriving event for the SAME
    session cannot wake us up.
  - When the wait expires, the missing seq is SKIPPED: advance next_expected_seq past
    it and continue draining. The skipped event never enters the history and never
    arrives later (that would be STALE_SEQ).

src/nightwatch/core/verdicts.py
  - ANALYST_VERDICT handling per DESIGN.md section 11.
  - If the stored decision for ref_seq was HOLD and the hold is still open:
    FRAUD -> release the reservation; LEGIT -> capture it (final debit), and on an
    INTERNAL transfer credit the receiving account.
  - Every other case: no money effect.
  - A FRAUD verdict on a TRANSFER marks its payee as a fraudster, so
    counterparty.confirmed_fraud is true for later transfers to that payee.
  - The response is still the plain ACK (non-money event).

Tests (tests/unit/test_state.py, test_ordering.py, test_pipeline.py):
- The gap timeout skips a missing seq and the night continues.
- Out-of-order: deliver seq 4 before seq 3 and get the same answers as in-order.
- Idempotency: deliver the same seq twice, get identical bodies, and the balance
  changed only once.
- PAYLOAD_MISMATCH on the same seq with a changed amount.
- STALE_SEQ for an event behind next_expected_seq that was never processed.
- Hold capacity: the (hold_capacity_per_hour + 1)-th HOLD in one Dhaka hour becomes
  APPROVE with ["HOLD_CAPACITY_EXCEEDED"]; a HOLD in a different hour is unaffected;
  capacity does not come back when an analyst resolves a hold.
- Freeze: a later money-out from a frozen account is declined with ["ACCOUNT_FROZEN"];
  money coming in is still credited.
- Verdict: FRAUD releases, LEGIT captures, both no-ops on a non-HOLD target.
- Isolation: two sessions never see each other's state.
- CONCURRENCY: 30 concurrent requests across 5 interleaved sessions, asserting no
  cross-session contamination and no lost balance updates.

Then run `make check`. Then commit:
`feat(state): session state machine, ledger, ordering and idempotency`.
```

---

## Prompt 5 — The HTTP API

```
Build the HTTP layer: GET /health and POST /decide.

Read docs/DESIGN.md sections 3 and 17, and Problem Statement sections 5 and 8.

Files to create:

src/nightwatch/api/schemas.py
  - Pydantic models for the envelope and each event type. Use a discriminated union on
    `type`.
  - Be strict on types: amount must be an int (not a float, not a bool - Python's bool
    is an int subclass, guard against it), seq must be an int, and so on.

src/nightwatch/api/errors.py
  - The error code -> HTTP status table from DESIGN.md section 3.
  - Error precedence, in this order:
    MALFORMED_JSON -> MISSING_FIELD -> INVALID_FIELD -> UNKNOWN_TYPE ->
    UNKNOWN_SESSION -> UNKNOWN_ACCOUNT -> PAYLOAD_MISMATCH -> STALE_SEQ.
  - Every error body is exactly {"error":"<CODE>"}.

src/nightwatch/api/app.py
  - FastAPI app.
  - GET /health -> 200 {"status":"ok"}. Must answer within 90 s of the grader's first
    call, and instantly in practice. No dependency on session state.
  - POST /decide -> the single route every event type uses.
  - The request body is read as raw JSON first, so a malformed body produces
    MALFORMED_JSON rather than a framework 422.
  - Validation order inside the handler:
      1. body is valid JSON and an object -> else MALFORMED_JSON
      2. required fields present and non-null -> else MISSING_FIELD
      3. fields have the right types and impossible values are rejected
         (non-integer or non-positive amount, unknown rail, malformed timestamp,
         unknown enum, non-object customer block) -> else INVALID_FIELD
      4. type is one of the known event types -> else UNKNOWN_TYPE
      5. the session exists (a SESSION_START has been seen) -> else UNKNOWN_SESSION
      6. a money event's account_id, or an INTERNAL transfer's counterparty.account_id,
         is in config.accounts -> else UNKNOWN_ACCOUNT
      7. seq checks -> PAYLOAD_MISMATCH, then STALE_SEQ
      8. SESSION_START / RULES_UPDATE: compile the ruleset. On failure -> 422
         COMPILATION_FAILED, but the event still takes its seq's turn and a duplicate
         of it also gets 422.
  - An invalid event (400) changes NO state, is not stored, and does not take its seq's
    turn.
  - SESSION_START establishes the session: config, accounts with their opening
    balances, the live ruleset, next_expected_seq = 2.
  - RULES_UPDATE replaces the whole ruleset. On a compile failure the PREVIOUS
    ruleset stays in force and the night continues with no rules; if the previous
    ruleset was never compiled, the ruleset is None and every event that reaches the
    rule engine gets the ruleset default.
  - Response body for a money event includes decision, reason_codes, matched_rules,
    actions, balance_after, facts and explanation.
  - Response body for a non-money event is EXACTLY
    {"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}.
  - facts: exactly the built-in facts and features read by the ENABLED rules of the
    live ruleset, computed for this event, null for missing. Not event.* echoes, not
    disabled rules' facts, not features no rule reads.
  - explanation: a human-readable string. Not scored, but required on money events.
    Something like "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15,
    ..." - mirror the Night 0 style.
  - Use orjson for responses.
  - STRUCTURED LOGGING: log session_id, seq, type, decision, matched_rules and
    duration_ms on every /decide at INFO. Never log the raw customer payload at INFO
    - memo text, names and amounts are PII-shaped. Log the compiled ruleset at DEBUG.
  - A catch-all exception handler that returns a 500 with a JSON body, never an HTML
    error page (a non-JSON body fails the grader's check anyway).

src/nightwatch/api/deps.py
  - Lifespan: create the session store, clean up expired sessions.
  - A background janitor that drops sessions that have seen SESSION_END and have been
    idle for a while. Do not drop a live session.

src/nightwatch/config.py
  - A typed Settings object built from os.environ (pydantic-settings): host, port,
    log level, session TTL, gap timeout override. No hardcoded values anywhere else.
  - Use env_prefix="NIGHTWATCH_" and name the fields EXACTLY like this, because the
    deployment environment variables are already set on Render and must match:
      NIGHTWATCH_ENV                  -> env (default "development")
      NIGHTWATCH_WORKERS              -> workers (default 1; MUST stay 1 - multiple
                                         workers split session state across separate
                                         process memories and every multi-request night
                                         diverges. Reject or ignore values > 1.)
      NIGHTWATCH_SESSION_TTL_SECONDS  -> session_ttl_seconds (default 172800 = 48 h;
                                         the evaluation window is 48 hours, so do not
                                         default to 24 h)
      NIGHTWATCH_MAX_BODY_BYTES       -> max_body_bytes (default 262144 = 256 KB)
      NIGHTWATCH_MAX_CONCURRENT_REQUESTS -> max_concurrent_requests (default 64)
      NIGHTWATCH_RATE_LIMIT_PER_MINUTE   -> rate_limit_per_minute (default 120)
      NIGHTWATCH_HOST / NIGHTWATCH_PORT -> host / port (default "0.0.0.0" / 8000)
      NIGHTWATCH_LOG_LEVEL            -> log_level (default "INFO")
      NIGHTWATCH_GAP_TIMEOUT_SECONDS  -> gap_timeout_seconds (optional override)
  - Every one of these must actually be READ by the code that enforces it. The
    body-size cap, the concurrency cap and the rate limit are enforced from
    Settings, not from a literal in the module. Add a test that sets a tiny
    max_body_bytes and asserts a larger body is rejected - a Settings field that
    nothing reads is worse than no field at all, because it looks configured.

src/nightwatch/main.py
  - uvicorn entrypoint. ONE worker.

Tests (tests/integration/test_api.py):
- Replay Night 0 through the API in the exact wave order the file specifies and assert
  every delivery's status and body matches the expected body in the file.
- Also replay Night 0 in seq order and assert the same answers (out-of-order
  independence).
- Malformed JSON -> 400 MALFORMED_JSON.
- Missing field -> 400 MISSING_FIELD. Null field -> 400 MISSING_FIELD.
- Non-integer amount -> 400 INVALID_FIELD. Zero or negative amount -> 400 INVALID_FIELD.
- Boolean where an int is expected -> 400 INVALID_FIELD.
- Unknown rail -> 400 INVALID_FIELD. Malformed ts -> 400 INVALID_FIELD.
- Unknown type -> 400 UNKNOWN_TYPE.
- Unknown session -> 400 UNKNOWN_SESSION.
- Unknown account -> 400 UNKNOWN_ACCOUNT.
- Same seq, different amount -> 409 PAYLOAD_MISMATCH.
- A seq behind next_expected_seq that was skipped -> 409 STALE_SEQ.
- A RULES_UPDATE whose English cannot be compiled -> 422 COMPILATION_FAILED, and the
  previous ruleset stays in force.
- GET /health -> 200 {"status":"ok"}.

Then run `make check`. Then commit: `feat(api): health and decide endpoints`.
```

---

## Prompt 6 — Deployment, hardening and the submission

```
Make the service deployable and ready for the grader, then write the submission
materials.

Read docs/DESIGN.md sections 10, 10.1 and 17, and Problem Statement sections 12 and 13.

CRITICAL - THE HOSTING DECISION (read docs/DESIGN.md section 10.1 first):
The service is STATEFUL. It keeps per-session state (balances, holds, freezes, event
history) in the memory of a long-running process, for the whole 48-hour evaluation
window. It therefore CANNOT run as a stateless serverless function.

Vercel serverless functions are therefore WRONG for this service:
  - process memory does not survive between invocations
  - the Hobby plan caps at 10 concurrent executions, but the grader runs several
    nights at once with bursts of ~30 requests
  - Hobby instances are not kept warm, so cold starts threaten the 90 s health
    readiness window
  - deploying a Docker container to Vercel does not help - it runs as a Vercel
    Function (Container runtime is beta), with the same stateless model

TARGET: a host that never sleeps, with a public HTTPS URL.
Preferred (free): Render free tier PLUS a keep-alive cron job. Render's free
service spins down after 15 min without inbound traffic and takes ~1 min to
restart, which destroys in-memory session state and breaks the 8 s per-request
budget - BUT an external HTTP request counts as inbound activity, so a cron job
pinging /health every 5 minutes holds the instance resident for the whole 48 h
window. scripts/keepalive.sh already exists in the repo; wire it into a crontab
entry and VERIFY it (ping, wait 20 min, ping again, confirm the second is fast).
The keep-alive must run OUTSIDE the Render service - a sleeping instance cannot
ping itself awake.
Alternative (free): Koyeb free tier with scale-to-zero DISABLED - a real container
(1 vCPU / 512 MB / 2000 MB disk), Docker support, its own public HTTPS hostname.
The scale-to-zero setting is the one that matters: a sleeping instance loses all
session state and its cold start breaks the 8 s per-request budget.
Other alternatives: a persistent VM with Caddy in front, Fly.io with
min_machines_running = 1 (confirm it does not scale to zero), Render on a paid
plan, Railway, DigitalOcean, a Raspberry Pi at home.
Not available: Oracle Cloud Always Free (the always-free signup tier is closed
to new signups), and Render's free tier WITHOUT a keep-alive.

Do this:

1. Concurrency safety review.
   - Confirm the per-session lock design actually permits concurrent SESSIONS.
   - Confirm the gap-timeout wait does not hold the session lock while sleeping, and
     that a late-arriving event for the same session can wake the waiter.
   - Confirm no module-level mutable state is shared across sessions.
   - Confirm the deployment runs EXACTLY ONE worker process. Multiple workers would
     split session state across separate memories and every multi-request night would
     diverge. Document this in the README.
   - Add a test that runs 30 concurrent requests across 5 interleaved sessions and
     asserts no cross-session contamination and no lost balance updates.

2. Performance.
   - Assert in a test that a /decide call takes well under 8 s. Target < 100 ms.
   - Make sure feature computation is not quadratic over the whole history for every
     event. A night has maybe a few hundred events, so this is fine, but measure it
     and note it.

3. Security hardening (DESIGN.md section 18). The service is public and
   unauthenticated by design - the grader sends no credentials, so auth would break
   every check - but it must not be unprotected.
   Every limit below is read from Settings, NOT hardcoded in the module that
   enforces it. The deployment already sets these environment variables, and a
   limit that ignores its configuration is a limit that cannot be tuned.

   - Request body size cap: 256 KB (Settings.max_body_bytes). Check Content-Length
     AND cap the read. A body that is too large is 400 INVALID_FIELD.
   - Max concurrent in-flight requests: 64 (Settings.max_concurrent_requests),
     with a fast 503 beyond that. The grader bursts ~30, so the limit must be well
     above that.
   - Per-IP rate limit on /decide: 120 requests/minute
     (Settings.rate_limit_per_minute). Generous enough that the grader's bursts
     never trip it.
   - Session cap: at most 500 live sessions. Evict the LEAST RECENTLY USED, never the
     oldest - an active night must never be evicted for a new one.
   - Session TTL: 48 hours (Settings.session_ttl_seconds), so a legitimate night is
     never evicted mid-flight.
   - Ruleset limits: at most 500 rules, at most 8 KB per rule text, capped total
     size. Over the limit -> 422 COMPILATION_FAILED (not a crash).
   - Compiler recursion depth limit: 20. Deeper nesting -> CompilationError ->
     422. This is the one that stops a stack overflow from untrusted text.
   - Event field length caps: 4 KB for memo, 256 for ids. Longer -> 400 INVALID_FIELD.
   - Strict validation, no coercion: never int("5"), never bool("false"). Booleans
     are not numbers. This is both a correctness rule from the PDF and a safety rule.
   - No filesystem writes from request data. No secrets anywhere. Structured JSON logs
     only - never f-string user data into a log format string.
   - Disable /docs and /redoc behind a setting (ENABLE_DOCS=false by default in
     production).
   - Tests: a 1 MB body is rejected; 100 concurrent requests do not crash the
     service; a 5 KB memo is rejected; a 50-level nested rule text returns 422 and
     does not raise.

4. Docker + deployment artefacts.
   - Dockerfile: python:3.11-slim, non-root user, uvicorn with 1 worker, a
     HEALTHCHECK hitting /health, no dev dependencies. Keep it small.
   - docker-compose.yml for local running.
   - deploy/:
       * deploy/systemd/nightwatch.service  - a systemd unit with
         Restart=always, RestartSec=3, ExecStart with --workers 1, and an
         ExecStartPre that pulls the image
       * deploy/caddy/Caddyfile            - Caddy in front of the app; Caddy gets a
         free Let's Encrypt certificate automatically and renews it. This is how the
         URL becomes public HTTPS.
       * deploy/render.yaml                - a Render blueprint, for the case where
         Render is the chosen host. It MUST set the health check path and the
         instance count to 1, and the README must state the spin-down caveat.
         (One already exists in deploy/render.yaml - read it, keep it consistent
         with the final hosting decision, and do not rewrite it from scratch.)
       * scripts/keepalive.sh              - the keep-alive probe for a sleeping
         host. It already exists in the repo. READ IT, then wire it into a
         crontab entry and make sure it is documented in the README, because
         on Render's free tier it is what keeps the service alive for 48 hours.
       * deploy/vercel.json                - ONLY as a note that it is unsuitable for
         this service, with the reason. Do NOT wire the API to Vercel.
   - scripts/deploy.sh: build, push the image, restart the service, wait for
     /health, and print the public URL. Idempotent and safe to re-run.
   - scripts/smoke_test.sh: hit /health and replay Night 0 against the LIVE public
     URL, and fail loudly on any mismatch. This is what we run before submitting.

5. Reliability.
   - /health must not depend on any session state and must answer even while other
     requests are in flight.
   - The service must survive a process crash: systemd restarts it. Note in the
     README that a restart loses in-flight sessions, which is why there are NO
     redeploys after 10:00 PM.
   - Catch-all exception handler that returns a 500 with a JSON body.
   - Log every /decide at INFO: session_id, seq, type, decision, matched rules,
     duration. Never log the full customer payload at INFO.

6. README.md. This is graded - the form asks for a complete README with setup
   instructions, tech stack, and any AI models or coding assistants used.
   - What it is, how to run locally, how to run the tests.
   - The architecture in one text diagram and one paragraph.
   - THE AI CODING ASSISTANT DISCLOSURE. The rulebook says: "AI coding assistants are
     allowed. List them in your README. Every member must be able to explain the code."
     Name the assistant and the model used, exactly:
       "Built with the assistance of Claude Code (Anthropic Claude Opus 4.8) via
        puku-cli."
   - The tech stack, with a one-line reason for each choice.
   - A section explaining, in plain language, how the English rules are compiled, so a
     human can follow it. Include the two Night 0 rules and their compiled forms side
     by side.
   - A section on the scoring dimensions and which part of the code serves each.
   - A section on the hosting decision and why the service must not be serverless or
     sleep. Be honest about the spin-down tradeoff if the chosen host can sleep.
   - A short SECURITY section listing the controls that are in place.
   - Deployment instructions with the exact steps to get a public HTTPS URL.
   - How to run the practice night against a live URL.

7. docs/EXPLANATION-VIDEO.md
   - A 3-5 minute script for the explanation video: the problem, the architecture, the
     compiler, the state machine, the ledger, and what we would do with more time.
     Every member should be able to say their part.
   - The video is the ONLY tie-breaker. Skipping it means 0 in the tie-break. Plan
     for at least two takes of the recording.

8. GitHub setup (the form asks for the repo AND a commit hash):
   - The repository is https://github.com/DiprajMitra/Night_Watch.git
   - Add the remote and push. It must stay PRIVATE until after the 10:00 PM deadline.
   - Make sure the repo description, topics and a README look professional.
   - After 10:00 PM: switch the repo to PUBLIC, and verify
     `curl -sI https://github.com/DiprajMitra/Night_Watch | head -1` returns 200.
   - Record the FINAL commit hash and put it in the submission form.

9. Final check.
   - `make check` passes.
   - The whole practice night passes end to end through the real HTTP server, and
     through the PUBLIC URL (scripts/smoke_test.sh).
   - The service starts from the Dockerfile and /health returns 200 from the public URL.
   - Confirm the deployed process runs exactly ONE worker.
   - Do NOT make the repo public yet. Do NOT redeploy after 10:00 PM - the service
     must stay up and unchanged for the whole 48-hour evaluation window until 10 PM
     on 12 Dec 2026.
```

---

## Prompt 7 — Optional hardening: fuzz the compiler, permute the night (ONLY if you have time)

**Read this first: this prompt is OPTIONAL.** Prompts 0–6 are the build. Prompt 7 buys
margin, not points. **Do not start it unless the deployment is already live, the
public URL answers, and the practice night replays clean against it.** If the URL
is not up, this prompt is worthless — the deployment is worth far more than any
fuzzer.

Run it only if you have **30+ minutes of genuine slack** before the deadline and
your teammate is not waiting on you. If you are cutting it fine, skip straight to
the appendix and submit.

**Why this prompt exists.** Scoring is *graded against our own night*. One wrong
answer cascades: every later event in that night is computed from a wrong balance,
so a single compiler bug can cost an entire night's worth of dimensions rather
than one check. These four additions attack exactly that, in order of value per
minute:

1. **The compiler is the single highest-leverage component** (14 marks directly,
   plus it decides every consequence downstream). A parser that guesses when it is
   unsure produces a *plausible* wrong tree — and a plausible wrong tree passes a
   smoke test. That is the worst possible failure mode.
2. **The rule text in the hidden set will not be the exact text we practised on.**
   The two Night 0 rules come in two different English wordings (R-1 and R-2). If
   our compiler only handles the exact strings we saw, we pass the practice night
   and fail the real one.
3. **The night can arrive in any delivery order.** Our practice set has one
   canonical wave. The grader controls the order.

Do this:

### 1. A differential fuzzer for the compiler

Write `tests/fuzz_compiler.py` (or `src/nightwatch/compile/fuzz.py` invoked by a
pytest test). The idea is to **cross-check two independent implementations** of
the same parse:

* The **production compiler** (the deterministic one built in Prompt 3).
* A **reference parser** written from scratch, simpler and deliberately naive —
  it re-derives the condition tree from the sentence using a different strategy
  (for example: tokenise, find the boolean connectives by scanning for
  "and"/"or"/"not" at clause boundaries, then match each clause against the
  keyword table positionally, without the production compiler's phrase-matching
  machinery).

Generate a corpus of rule sentences by:
* taking each keyword-table row from `problem_set/Night_Watch_Rule_Language.pdf`
  and wrapping it in each of the connective templates the language defines
  ("all of", "any of", "not", nesting);
* applying **mutations** to the corpus: drop a keyword, swap two clauses, change an
  operator (`greater than` → `less than`), change a number, change a unit, change
  a subject, change a window length.

Then assert, over the whole corpus:

* The two parsers agree on the **normalised condition tree** — compare the tree
  structurally, ignoring key order and cosmetic formatting.
* **When they disagree, the production compiler raises `CompilationError` rather
  than returning a tree.** This is the property that actually matters. A
  disagreement where the production compiler returns a tree is a **bug in the
  production compiler** — it guessed. Every such case is a finding; write each one
  down with the offending sentence.
* The production compiler **never raises an unexpected exception type** — always
  `CompilationError` (which maps to 422), never `KeyError`/`AttributeError`/
  `RecursionError` escaping to the caller.
* The compiled tree satisfies the **structural invariants** from the Rule
  Language PDF: leaf nodes have exactly one operator, `all`/`any` have at least
  one child, `not` has exactly one child, every leaf references a fact that exists
  in the keyword table, every operator is in the closed vocabulary, and no tree
  exceeds the depth cap.

Run the fuzzer with a fixed seed and **commit the seed and the corpus**. A fuzzer
that finds nothing because it is not reproducible is worth nothing.

**If the fuzzer finds bugs in the production compiler, fix the production
compiler, not the reference parser.** The production compiler is what runs.

### 2. A paraphrase corpus for the rule language

Create `tests/fixtures/paraphrases.py`: for each of the two Night 0 rules, write
**at least four semantically identical English wordings** — including the two
official R-1 and R-2 forms, a terse imperative form, and a form with different
connective phrasing but the same boolean structure.

For every paraphrase, assert that the compiled tree is **semantically equivalent**
to the tree for the canonical wording. Compare **semantically**, not byte-wise:
two trees are equivalent if they have the same boolean structure and the same
leaves (same fact, same operator, same value) — the leaf *order* inside an `all`
may differ, and the tree may be re-associated (`all[a, all[b, c]]` and
`all[all[a, b], c]` are equivalent).

Also assert the **negative** cases: sentences that *look* close but mean something
different (a different window, a different subject, a different comparison
direction) must either compile to a *different* tree or fail to compile. They must
never silently compile to the same tree as the canonical wording. This is what
catches a parser that ignores the window length or the operator.

### 3. A second-opinion compile mode

Add an **optional** compile-time cross-check, enabled by an environment variable
(`NIGHTWATCH_COMPILE_STRICT=1`) and used only in tests — never in production,
where it would double the latency.

* The production compiler produces the tree.
* The reference parser independently produces a tree.
* If they disagree **and** the production compiler did not raise, the strict mode
  raises `CompilationError` (→ 422 `COMPILATION_FAILED`).

This turns the fuzzer's offline finding into a **runtime guarantee**: in strict
mode the service would rather refuse a rule than mis-apply one. Note in the
README that the grader will run in normal (non-strict) mode, and that strict mode
is a development tool.

**Do not enable strict mode for the deployment.** It is a safety net for
development, not the production configuration.

### 4. Replay the practice night in every delivery permutation

Extend `scripts/replay_night.py` with a `--permute` mode:

* Enumerate **every** ordering of Night 0's seven deliveries that respects the
  constraints in the night file (the wave spec), and for each ordering, replay it
  against a fresh service instance and diff every field of every response against
  the expected body.
* Assert that the **decisions and consequences are identical across all
  permitted orderings** — that is the whole point of the out-of-order and
  idempotency dimensions. The `facts` map may legitimately differ per event
  (a window that includes the current event depends on when the event arrives),
  so compare facts **only where the specification makes them order-independent**,
  and document in the test why the others differ.
* Assert that **replaying the same delivery twice** returns the identical response
  and does not double-apply the money movement (the idempotency dimension).
* Assert that a **stale sequence** (a seq already superseded) is rejected with
  `409 STALE_SEQ`, and that a **replayed seq with a different payload** is
  rejected with `409 PAYLOAD_MISMATCH`.

At minimum, run these three orderings: the canonical wave, its reverse, and one
fully shuffled ordering that the wave spec permits. If the full enumeration is
slow, keep the full enumeration as a slow-marked test and always run the three
named ones in the default suite.

### 5. Finish

* `ruff check .`, `ruff format --check .`, `mypy src/nightwatch`, `pytest -q` all
  clean.
* `pytest -q -m slow` passes (the full permutation enumeration).
* Re-run `./scripts/smoke_test.sh https://<your-public-url>` — the fuzzer must
  not have changed any behaviour the real service depends on.
* **Commit.** Conventional-commit message, e.g.
  `test: add compiler differential fuzzer and night permutation replay`.
* **Do not redeploy.** If a fix to the production compiler was needed, redeploy
  **once**, re-run the smoke test, and then stop. If it is past 9:55 PM, do not
  redeploy at all — a broken deploy is far worse than a missed improvement.

**Time-box this to 30 minutes.** If it is not working by then, `git checkout` the
branch, keep the passing state, and spend the remaining time on the video and the
submission form.

---

## Appendix — the four hours

| When | What |
|---|---|
| 6:00 PM | Statement released. Prompt 0 (ground truth + hygiene), then Prompt 1 (types). |
| 6:40 PM | Prompt 2 (features). This is 18 marks plus the input to every later decision. |
| 7:20 PM | Prompt 3 (the compiler). The highest-risk component - budget extra time here. |
| 8:10 PM | Prompt 4 (state machine). |
| 8:50 PM | Prompt 5 (API). Replay Night 0 through real HTTP. |
| 9:20 PM | Prompt 6 (Docker, deploy, README, GitHub, video script). **Get the public URL up.** |
| 9:35 PM | Smoke test against the public URL. Fix only what is broken. |
| 9:40 PM | **Prompt 7 (optional)** — only if the URL is live, the night replays clean, and you have 30+ min of slack. Otherwise skip it. |
| 9:55 PM | Final commit. Freeze the code. **Do not touch the deployment after this.** |
| 10:00 PM | Submit: base URL, GitHub repo, commit hash, video link. Repo public by 10:05 PM. |
| 10:05 PM | Switch the repo to public. Verify it loads. Stop touching everything. |
| 10 PM 10 Dec → 10 PM 12 Dec | Evaluation window. The service stays up and unchanged. |

**If you are running late, cut in this order:** features → compiler → pipeline → API →
deployment. Never cut the compiler: without it every night fails the rule-engine
dimension and the whole night diverges.

**Hard rules after 10:00 PM**
* No redeploys. No commits. The deployed service must not change.
* The service must stay up. Verify the process is supervised and auto-restarts.
* The repo goes public. Do not edit code after that either.
