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

**Running out of time?** Prompts 5, 6 and 7 are marked FAST. They carry an explicit
instruction to write all the files first, run the checks once, and fix what fails —
rather than iterating file-by-file. That single change is worth a lot of minutes.
If you are genuinely short, run **Prompt 6 step 2** (README) and **step 6**
(submission materials) *before* the optional Prompt 7. A service that is up and
submitted beats one that is perfect.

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

### The three organizer clarifications — READ THESE FIRST

The organizers answered three questions about the pack. **These are part of the pack**
and they override anything the PDF leaves ambiguous. They are recorded in `DESIGN.md`
under "Resolutions from the organizers' clarifications".

1. **Several matched rules.** *"The rule engine chooses the strictest decision among
   the matched rules: DECLINE > HOLD > APPROVE."*
   → The engine is **strictest-wins**, NOT first-match-wins. Every matched rule votes
   and the strictest decision among them is the outcome. A matching rule with
   `stop: true` ends the evaluation, so it is the only voter.
2. **`reason_codes`.** *"reason_codes contains reasons only from matched rules whose
   decision is the winning rule-engine decision, not from every matched rule."*
   → `reason_codes` is **filtered by the winning decision**. `matched_rules` is **not** —
   it still lists every matched rule id, in evaluation order.
3. **Duplicate deliveries.** *"A duplicate has the same session_id, seq, and payload,
   except that received_at may differ."*
   → The event's identity **excludes `received_at`** and excludes any field the pack
   does not define. A duplicate replays the stored response **verbatim**, even if a
   `RULES_UPDATE` changed the ruleset since.

Clarification 1 is the most expensive one to get wrong: first-match-wins and
strictest-wins disagree on **every** event where two rules match, and one wrong answer
cascades through the whole night.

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
  - Evaluate rules in (priority, id) order. EVERY rule whose condition is true MATCHES.
  - THE MATCHED RULES DECIDE TOGETHER (organizers' clarification, verbatim): "The rule
    engine chooses the strictest decision among the matched rules: DECLINE > HOLD >
    APPROVE." So the outcome is the STRICTEST decision among the matched rules - it is
    NOT the first rule's decision. This is the single most important line in this file.
  - Return the winning decision, the reason codes, the freeze flag, the stop flag and
    the winning rule's id.
  - The REASON CODES are filtered by the winning decision (organizers' clarification,
    verbatim): "reason_codes contains reasons only from matched rules whose decision is
    the winning rule-engine decision, not from every matched rule." So if a HOLD rule
    and a DECLINE rule both matched, only the DECLINE rule's reason appears. If two
    DECLINE rules matched, both reasons appear, in evaluation order.
  - matched_rules is NOT filtered: it is the list of EVERY rule that matched, in
    evaluation order.
  - stop means "no later rule is evaluated". If the matched rule stops, the evaluation
    ends there, so it is the only matched rule and nothing later can change the
    outcome.
  - freeze comes ONLY from a DECLINE: Rule Language 1.2 says freeze is "Only on DECLINE
    rules". A matched HOLD rule never freezes, even if it asked to. A winning DECLINE
    freezes if any of the DECLINE rules that matched asked for it.
  - When no rule matches, the result carries the ruleset's default decision and default
    reason, with an empty matched_rules and a null matched_rule_id.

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
- THE ENGINE'S COMBINATION RULES (write them in tests/unit/test_engine.py, and read
  DESIGN.md section 3, "How several matched rules combine" first):
  - a matched HOLD and a matched DECLINE give DECLINE, with ONLY the DECLINE rule's
    reason in reason_codes, and BOTH rule ids in matched_rules;
  - two matched DECLINE rules give DECLINE with BOTH reasons, in evaluation order;
  - a matched HOLD and a matched APPROVE give HOLD, with only the HOLD rule's reason;
  - swapping the priorities of the HOLD rule and the DECLINE rule does NOT change the
    outcome - the order decides which rule is reported first, not which decision wins;
  - a matching rule with stop=true ends the evaluation, so a later, stricter rule is
    never evaluated and cannot change the outcome;
  - a matched HOLD rule that asks to freeze the account does NOT freeze it.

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
  - Step 4 evaluate the live ruleset. THE MATCHED RULES DECIDE TOGETHER (organizers'
    clarification, verbatim): "The rule engine chooses the strictest decision among the
    matched rules: DECLINE > HOLD > APPROVE." So the decision is the STRICTEST decision
    among the matched rules - NOT the first rule's decision. And: "reason_codes contains
    reasons only from matched rules whose decision is the winning rule-engine decision,
    not from every matched rule." So reason_codes holds only the reasons of the matched
    rules that carry the WINNING decision, while matched_rules still lists EVERY matched
    rule id in evaluation order.
  - Step 5 hold capacity: if decision is HOLD and holds_used_by_hour[dhaka_hour] >=
    hold_capacity_per_hour, the decision becomes APPROVE and reason_codes becomes
    ["HOLD_CAPACITY_EXCEEDED"]; matched_rules does NOT change. Only final HOLDs consume
    capacity.
  - Step 6 freeze: if the final decision is DECLINE and any matched DECLINE rule had
    freeze=true, actions = [{"type":"FREEZE","account_id": account_id}]. A matched HOLD
    rule NEVER freezes, even if it asked to - Rule Language 1.2 says freeze is "Only on
    DECLINE rules".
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
    PAYLOAD_MISMATCH.
  - THE IDENTITY OF AN EVENT (organizers' clarification, verbatim): "A duplicate has the
    same session_id, seq, and payload, except that received_at may differ." So the
    canonical payload is the event's fields MINUS received_at, and minus any field the
    pack does not define ("Fields that are not listed in this document may appear on any
    event. Ignore them."). received_at is excluded because Problem Statement 7.2 says it
    "has no order" and "No rule and no pipeline step uses it".
  - A REPLAY MUST NOT RE-RUN THE PIPELINE. Problem Statement 6: "Answer a duplicate with
    exactly the response you gave that seq the first time, even if the rules have
    changed since." Return the stored response verbatim - do not re-evaluate the ruleset.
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
- A duplicate whose received_at DIFFERS is still a duplicate, not a PAYLOAD_MISMATCH.
- A duplicate is answered with the FIRST response even after a RULES_UPDATE changed the
  ruleset - the replay must not re-run the pipeline.
- PAYLOAD_MISMATCH on the same seq with a changed amount.
- STALE_SEQ for an event behind next_expected_seq that was never processed.
- STRICTEST WINS: a matched HOLD and a matched DECLINE give DECLINE, and reason_codes
  holds ONLY the DECLINE rule's reason while matched_rules holds both ids.
- STRICTEST WINS: two matched DECLINE rules give DECLINE with BOTH reasons, in
  evaluation order.
- STRICTEST WINS: a matched HOLD and a matched APPROVE give HOLD, with only the HOLD
  rule's reason.
- STRICTEST WINS: the ORDER of the rules does not change the outcome - swapping the
  priorities of the HOLD rule and the DECLINE rule still gives DECLINE.
- A matching rule with stop=true ends the evaluation, so a later, stricter rule is
  never evaluated and cannot change the outcome.
- A matched HOLD rule that asks to freeze the account does NOT freeze it.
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

## Prompt 5 — The HTTP API (FAST — write it in one pass)

```
Build the HTTP layer: GET /health and POST /decide.

TIME IS SHORT. Work in ONE pass: write all the files, then run the tests once, then
fix what fails. Do NOT write a file, test it, think about it, rewrite it, and test
again. Do NOT explore the codebase beyond what you need - DESIGN.md is the contract
and you have read it.

Read docs/DESIGN.md sections 3 and 17, and Problem Statement sections 5 and 8.

=== THE CONTRACT (do not re-derive this, just build it) ===

src/nightwatch/api/schemas.py
  Pydantic models for the envelope and each event type. Discriminated union on `type`.
  STRICT types: amount is an int (not float, not bool - bool is an int subclass in
  Python, guard it explicitly), seq is an int, and so on.

src/nightwatch/api/errors.py
  Error code -> HTTP status table (DESIGN.md section 3).
  Error precedence, EXACTLY this order:
    MALFORMED_JSON -> MISSING_FIELD -> INVALID_FIELD -> UNKNOWN_TYPE ->
    UNKNOWN_SESSION -> UNKNOWN_ACCOUNT -> PAYLOAD_MISMATCH -> STALE_SEQ
  Every error body is exactly {"error":"<CODE>"}.

src/nightwatch/api/app.py
  FastAPI app.
  - GET /health -> 200 {"status":"ok"}. No dependency on session state. Answers even
    while other requests are in flight.
  - POST /decide -> the single route every event type uses.
  - Read the body as RAW JSON first, so a malformed body gives MALFORMED_JSON rather
    than a framework 422.
  - Validation order inside the handler:
      1. body is valid JSON and an object -> else MALFORMED_JSON
      2. required fields present and non-null -> else MISSING_FIELD
      3. right types, and impossible values rejected (non-integer or non-positive
         amount, unknown rail, malformed timestamp, unknown enum, non-object customer
         block) -> else INVALID_FIELD
      4. type is a known event type -> else UNKNOWN_TYPE
      5. the session exists (a SESSION_START has been seen) -> else UNKNOWN_SESSION
      6. a money event's account_id, or an INTERNAL transfer's counterparty.account_id,
         is in config.accounts -> else UNKNOWN_ACCOUNT
      7. seq checks -> PAYLOAD_MISMATCH, then STALE_SEQ
      8. SESSION_START / RULES_UPDATE: compile the ruleset. On failure -> 422
         COMPILATION_FAILED, but the event still takes its seq's turn and a duplicate
         of it also gets 422.
  - An invalid event (400) changes NO state, is not stored, and does NOT take its
    seq's turn.
  - SESSION_START establishes the session: config, accounts with their opening
    balances, the live ruleset, next_expected_seq = 2.
  - RULES_UPDATE replaces the whole ruleset. On a compile failure the PREVIOUS ruleset
    stays in force; if it was never compiled, the ruleset is None and every event
    reaching the rule engine gets the ruleset default.
  - Money-event response body: decision, reason_codes, matched_rules, actions,
    balance_after, facts, explanation.
  - reason_codes is a LIST, and it is FILTERED BY THE WINNING DECISION (organizers'
    clarification, verbatim): "reason_codes contains reasons only from matched rules
    whose decision is the winning rule-engine decision, not from every matched rule."
    So if a HOLD rule and a DECLINE rule both matched, reason_codes holds ONLY the
    DECLINE rule's reason. matched_rules is NOT filtered - it holds EVERY matched rule
    id, in evaluation order.
  - The decision itself is the STRICTEST among the matched rules, "DECLINE > HOLD >
    APPROVE" - see DESIGN.md section 3, "How several matched rules combine". Do NOT
    implement first-match-wins.
  - Non-money-event response body is EXACTLY:
      {"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}
  - facts: exactly the built-in facts and features read by the ENABLED rules of the
    live ruleset, computed for this event, null for missing. NOT event.* echoes, NOT
    disabled rules' facts, NOT features no rule reads.
  - explanation: a human-readable string. Not scored, but required on money events.
    Mirror the Night 0 style, e.g. "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts:
    f.mins_since_sim_swap=15, ...".
  - Use orjson for responses.
  - STRUCTURED LOGGING: at INFO log session_id, seq, type, decision, matched_rules and
    duration_ms on every /decide. NEVER log the raw customer payload at INFO - memo
    text, names and amounts are PII-shaped. Log the compiled ruleset at DEBUG.
  - Catch-all exception handler returning a 500 with a JSON body, never an HTML error
    page (a non-JSON body fails the grader's check anyway).

src/nightwatch/api/deps.py
  Lifespan: create the session store, clean up expired sessions. A background janitor
  drops sessions that have seen SESSION_END and have been idle a while. Never drop a
  live session.

src/nightwatch/config.py
  A typed Settings object (pydantic-settings), env_prefix="NIGHTWATCH_". No hardcoded
  values anywhere else. The deployment environment variables are ALREADY SET on
  Render, so the field names MUST match exactly:
    NIGHTWATCH_ENV                    -> env                    (default "development")
    NIGHTWATCH_WORKERS                -> workers                (default 1; MUST stay 1 -
                                           multiple workers split session state across
                                           separate process memories and every
                                           multi-request night diverges. Ignore or
                                           reject values > 1.)
    NIGHTWATCH_SESSION_TTL_SECONDS    -> session_ttl_seconds    (default 172800 = 48 h;
                                           the evaluation window is 48 hours - do NOT
                                           default to 24 h)
    NIGHTWATCH_MAX_BODY_BYTES         -> max_body_bytes         (default 262144)
    NIGHTWATCH_MAX_CONCURRENT_REQUESTS-> max_concurrent_requests(default 64)
    NIGHTWATCH_RATE_LIMIT_PER_MINUTE  -> rate_limit_per_minute  (default 120)
    NIGHTWATCH_HOST / NIGHTWATCH_PORT -> host / port             (default "0.0.0.0" / 8000)
    NIGHTWATCH_LOG_LEVEL              -> log_level              (default "INFO")
    NIGHTWATCH_GAP_TIMEOUT_SECONDS    -> gap_timeout_seconds    (optional override)
  Every one of these must actually be READ by the code that enforces it. A Settings
  field that nothing reads is worse than no field at all, because it looks configured.
  Add a test that sets a tiny max_body_bytes and asserts a larger body is rejected.

src/nightwatch/main.py
  uvicorn entrypoint. ONE worker.

=== TESTS (tests/integration/test_api.py) ===
- Replay Night 0 through the API in the exact wave order the file specifies; assert
  every delivery's status and body matches the expected body in the file.
- Replay Night 0 in seq order; assert the same answers (out-of-order independence).
- Malformed JSON -> 400 MALFORMED_JSON.
- Missing field -> 400 MISSING_FIELD. Null field -> 400 MISSING_FIELD.
- Non-integer amount -> 400 INVALID_FIELD. Zero or negative amount -> 400 INVALID_FIELD.
- Boolean where an int is expected -> 400 INVALID_FIELD.
- Unknown rail -> 400 INVALID_FIELD. Malformed ts -> 400 INVALID_FIELD.
- Unknown type -> 400 UNKNOWN_TYPE.
- Unknown session -> 400 UNKNOWN_SESSION.
- Unknown account -> 400 UNKNOWN_ACCOUNT.
- Same seq, different amount -> 409 PAYLOAD_MISMATCH.
- Same seq, same payload but a DIFFERENT received_at -> 200, with the FIRST response
  verbatim (organizers' clarification: "A duplicate has the same session_id, seq, and
  payload, except that received_at may differ.").
- A duplicate arriving AFTER a RULES_UPDATE still gets the FIRST response, byte for
  byte - the replay must not re-run the pipeline.
- A seq behind next_expected_seq that was skipped -> 409 STALE_SEQ.
- A RULES_UPDATE whose English cannot be compiled -> 422 COMPILATION_FAILED, and the
  previous ruleset stays in force.
- GET /health -> 200 {"status":"ok"}.

Then `make check`. Then commit: `feat(api): health and decide endpoints`.

DONE WHEN: `make check` is green AND the Night 0 replay passes through the real HTTP
server. If a test fails, fix the CODE, not the test - the expected bodies come from
the problem pack and are correct by definition.
```

---

## Prompt 6 — Deployment, hardening and the submission (FAST)

```
Make the service deployable and ready for the grader, then write the submission
materials.

TIME IS SHORT. Write all the files first, then run the checks once, then fix what
fails. Do NOT iterate file-by-file. The deployment artefacts (Dockerfile,
docker-compose.yml, deploy/render.yaml, scripts/keepalive.sh, deploy/caddy/Caddyfile,
deploy/systemd/nightwatch.service) ALREADY EXIST in this repo - READ them, make them
consistent, do NOT rewrite them from scratch.

Read docs/DESIGN.md sections 10, 10.1 and 17, and Problem Statement sections 12 and 13.

=== HOSTING (read DESIGN.md 10.1) ===
The service is STATEFUL: it keeps per-session state (balances, holds, freezes, event
history) in the memory of one long-running process for the whole 48-hour window. It
therefore CANNOT run as a stateless serverless function. Vercel serverless functions
are wrong: process memory does not survive between invocations, the Hobby plan caps at
10 concurrent executions (the grader runs several nights at once with bursts of ~30),
and instances are not kept warm. Deploying a Docker container to Vercel does not help
- it runs as a Vercel Function with the same stateless model.

TARGET: a host that never sleeps, with a public HTTPS URL.
PREFERRED (free): Render free tier PLUS a keep-alive cron job. Render's free service
spins down after 15 min without inbound traffic and takes ~1 min to restart, which
destroys in-memory session state and breaks the 8 s per-request budget - BUT an
external HTTP request counts as inbound activity, so a cron job pinging /health every
5 minutes holds the instance resident for the whole 48 h window. scripts/keepalive.sh
already exists; wire it into a crontab entry and VERIFY it (ping, wait 20 min, ping
again, confirm the second is fast). It must run OUTSIDE the Render service - a
sleeping instance cannot ping itself awake.
ALTERNATIVES: Koyeb free with scale-to-zero DISABLED (a real container; sleeping is
optional); a persistent VM with Caddy in front; Fly.io with min_machines_running = 1;
Render on a paid plan; Railway; DigitalOcean; a Raspberry Pi at home.
NOT AVAILABLE: Oracle Cloud Always Free (signup tier closed to new signups), and
Render's free tier WITHOUT a keep-alive.

Do this, in this order. Steps 1-3 are the code; 4-6 are the paperwork. If time runs
short, do 1, 2, 5, 6 and skip 3 and 4 - a working service beats a hardened one.

1. Concurrency safety review. READ the code, do not redesign it.
   - Confirm the per-session lock permits concurrent SESSIONS.
   - Confirm the gap-timeout wait does not hold the session lock while sleeping, and
     that a late-arriving event for the same session can wake the waiter.
   - Confirm no module-level mutable state is shared across sessions.
   - Confirm the deployment runs EXACTLY ONE worker. Document this in the README.
   - ONE test: 30 concurrent requests across 5 interleaved sessions, asserting no
     cross-session contamination and no lost balance updates.

2. Performance.
   - One test asserting a /decide call is well under 8 s (target < 100 ms).
   - Check feature computation is not quadratic over the whole history. A night has a
     few hundred events, so this is fine, but measure it and note it.

3. Security hardening (DESIGN.md section 18). Public and unauthenticated by design -
   the grader sends no credentials, so auth would break every check - but not
   unprotected. Every limit is read from Settings, NOT a literal in the enforcing
   module; the deployment already sets these environment variables, and a limit that
   ignores its configuration cannot be tuned.
   - Body size cap: 256 KB (Settings.max_body_bytes). Check Content-Length AND cap
     the read. Too large -> 400 INVALID_FIELD.
   - Max concurrent in-flight: 64 (Settings.max_concurrent_requests), fast 503
     beyond it. The grader bursts ~30, so stay well above that.
   - Per-IP rate limit on /decide: 120 req/min (Settings.rate_limit_per_minute).
   - Session cap: at most 500 live sessions. Evict the LEAST RECENTLY USED, never the
     oldest - an active night must never be evicted for a new one.
   - Session TTL: 48 h (Settings.session_ttl_seconds).
   - Ruleset limits: at most 500 rules, at most 8 KB per rule text, capped total size.
     Over the limit -> 422 COMPILATION_FAILED, not a crash.
   - Compiler recursion depth limit: 20. Deeper -> CompilationError -> 422. This is
     the one that stops a stack overflow from untrusted text.
   - Event field length caps: 4 KB for memo, 256 for ids. Longer -> 400 INVALID_FIELD.
   - Strict validation, no coercion: never int("5"), never bool("false"). Booleans are
     not numbers. Both a correctness rule from the PDF and a safety rule.
   - No filesystem writes from request data. No secrets. Structured JSON logs only -
     never f-string user data into a log format string.
   - Disable /docs and /redoc behind a setting (ENABLE_DOCS=false in production).
   - FOUR tests: a 1 MB body is rejected; 100 concurrent requests do not crash the
     service; a 5 KB memo is rejected; a 50-level nested rule text returns 422 and
     does not raise.

4. Deployment artefacts. These ALREADY EXIST - read, verify, adjust, do not rewrite.
   - Dockerfile: python:3.11-slim, non-root user, uvicorn with 1 worker, HEALTHCHECK
     hitting /health. IMPORTANT: it must bind to ${PORT:-8000} because Render injects
     PORT and routes traffic to the bound port; if the app ignores PORT, Render
     assumes 10000 and traffic never arrives. VERIFY this is still true.
   - deploy/render.yaml: health check path /health, instance count 1, plan free, and a
     comment stating the spin-down caveat and the keep-alive requirement.
   - scripts/keepalive.sh: the keep-alive probe. It exists and works. Confirm it is
     referenced in the README.
   - scripts/deploy.sh and scripts/smoke_test.sh exist. Confirm they are idempotent
     and that smoke_test.sh replays Night 0 against the LIVE URL and fails loudly.

5. README.md. This is GRADED - the form asks for setup instructions, tech stack, and
   the AI models/coding assistants used. The README already exists with most of this.
   - Confirm it has: what it is, how to run locally, how to run the tests.
   - The architecture as ONE text diagram and one paragraph.
   - THE AI CODING ASSISTANT DISCLOSURE, verbatim:
       "Built with the assistance of Claude Code (Anthropic Claude Opus 4.8) via
        puku-cli."
   - The tech stack with a one-line reason for each choice.
   - A plain-language section on how the English rules are compiled, with the two
     Night 0 rules and their compiled forms side by side.
   - A short section on how SEVERAL matched rules combine, in plain language: the
     strictest decision wins (DECLINE > HOLD > APPROVE), the reasons are the ones
     belonging to the winning decision, and matched_rules still lists every match.
     This is the kind of detail a judge reads for - it shows the rule engine was
     designed, not guessed.
   - A section on the scoring dimensions and which part of the code serves each.
   - A section on the hosting decision and why the service must not be serverless or
     sleep. Be honest about the spin-down tradeoff if the chosen host can sleep.
   - A short SECURITY section listing the controls in place.
   - Deployment steps to a public HTTPS URL, and how to run the practice night live.

6. Submission materials.
   - docs/EXPLANATION-VIDEO.md: a 3-5 minute script - problem, architecture, compiler,
     state machine, ledger, what we would do with more time. The video is the ONLY
     tie-breaker; skipping it means 0 in the tie-break. Plan two takes.
   - The repository is https://github.com/DiprajMitra/Night_Watch.git
   - Add the remote and push. It MUST stay PRIVATE until after the 10:00 PM deadline.
   - Repo description, topics, and a README that look professional.
   - After 10:00 PM: switch the repo to PUBLIC, then verify
     `curl -sI https://github.com/DiprajMitra/Night_Watch | head -1` returns 200.
   - Record the FINAL commit hash (`git log -1 --format=%H`) for the submission form.

FINAL CHECK:
- `make check` passes.
- The practice night passes end to end through the real HTTP server, and through the
  PUBLIC URL (scripts/smoke_test.sh).
- The service starts from the Dockerfile and /health returns 200 from the public URL.
- The deployed process runs exactly ONE worker.
- Do NOT make the repo public yet. Do NOT redeploy after 10:00 PM - the service must
  stay up and unchanged for the whole 48-hour evaluation window until 10 PM on
  12 Dec 2026.

Then commit: `chore(deploy): harden, document and prepare the submission`.
```

---

## Prompt 7 — Optional hardening (ONLY if there is time left after Prompt 6)

```
OPTIONAL. Run this ONLY if all of these are true: the public URL is live, the practice
night replays clean against it, and you have 30+ minutes of genuine slack.

If the URL is not up, this prompt is WORTHLESS - a working deployment beats a fuzzer
every time. If you are near the deadline, skip it and spend the time on the video and
the submission form.

Time-box to 30 MINUTES. If it is not working by then, `git checkout` the branch, keep
the passing state, and move on.

WHY: scoring is graded against our own night, so one wrong answer cascades into every
later event. These four additions attack exactly that, in priority order.

1. A compiler differential fuzzer.
   Write a SECOND, deliberately naive reference parser from scratch (different
   strategy: tokenise, find and/or/not at clause boundaries, match clauses against the
   keyword table positionally - no phrase-matching machinery). Generate rule
   sentences from every keyword-table row wrapped in each connective template, then
   MUTATE them: drop a keyword, swap two clauses, change an operator (greater than ->
   less than), change a number, a unit, a subject, a window length.
   Assert over the whole corpus:
   - The two parsers agree on the NORMALISED tree (compare structurally, ignoring key
     order and cosmetic formatting).
   - CRITICAL: when they disagree, the production compiler raises CompilationError
     rather than returning a tree. A disagreement where production RETURNS a tree is
     a BUG in the production compiler - it guessed. Write every such case down.
   - The production compiler never raises an unexpected exception type - always
     CompilationError (-> 422), never KeyError/AttributeError/RecursionError.
   - Every tree satisfies the structural invariants: a leaf has exactly one operator;
     all/any have at least one child; not has exactly one child; every leaf
     references a fact that exists in the keyword table; every operator is in the
     closed vocabulary; no tree exceeds the depth cap.
   Use a FIXED seed and COMMIT the seed and the corpus. A fuzzer that finds nothing
   because it is not reproducible is worth nothing.
   If the fuzzer finds bugs, fix the PRODUCTION compiler, not the reference parser.

2. A paraphrase corpus.
   For each of the two Night 0 rules write at least FOUR semantically identical
   English wordings - including the official R-1 and R-2 forms, a terse imperative
   form, and a form with different connective phrasing but the same boolean structure.
   Assert each compiles to a tree SEMANTICALLY EQUIVALENT to the canonical wording:
   same boolean structure and same leaves (fact, operator, value). Leaf ORDER inside
   an all may differ, and trees may be re-associated (all[a, all[b, c]] equals
   all[all[a, b], c]).
   Also assert NEGATIVE cases: a sentence that looks close but means something
   different (different window, subject, or comparison direction) must either
   compile to a DIFFERENT tree or fail to compile. It must never silently compile to
   the same tree. This catches a parser that ignores the window length or operator.

3. A second-opinion compile mode.
   Add an OPTIONAL cross-check enabled by NIGHTWATCH_COMPILE_STRICT=1, used only in
   tests - NEVER in production, where it would double the latency. The production
   compiler produces the tree; the reference parser independently produces one; if
   they disagree and production did not raise, strict mode raises CompilationError
   (-> 422). Note in the README that the grader runs in normal mode.
   Do NOT enable strict mode for the deployment.

4. Replay the practice night in every delivery permutation.
   Extend scripts/replay_night.py with --permute: enumerate EVERY ordering of
   Night 0's seven deliveries that respects the night's wave spec, replay each
   against a fresh service instance, and diff every field of every response.
   - Assert decisions and consequences are IDENTICAL across all permitted orderings
     - that is the point of the out-of-order and idempotency dimensions.
   - CRITICAL, because the rules can be PERMUTED as well as the deliveries: the
     decision must NOT depend on the ORDER of the rules in the ruleset. Build the
     same ruleset with the priorities swapped (or the rules listed in a different
     order) and assert the decision, reason_codes and money effect are IDENTICAL.
     The outcome is the STRICTEST decision among the matched rules - "DECLINE > HOLD >
     APPROVE" - so a DECLINE at priority 50 still beats a HOLD at priority 10. If the
     engine is first-match-wins, this assertion FAILS, which is exactly why it is
     here.
   - The facts map may legitimately differ per event (a window that includes the
     current event depends on arrival order), so compare facts only where the spec
     makes them order-independent, and document in the test why the others differ.
   - Replaying the same delivery twice returns the identical response and does NOT
     double-apply the money movement (idempotency). The replay must also survive a
     changed received_at and a RULES_UPDATE in between.
   - A stale sequence is rejected with 409 STALE_SEQ; a replayed seq with a
     different payload is rejected with 409 PAYLOAD_MISMATCH.
   At minimum run three orderings: the canonical wave, its reverse, and one fully
   shuffled ordering the wave spec permits. If the full enumeration is slow, keep it
   as a @pytest.mark.slow test and always run the three named ones in the default
   suite.

FINISH:
- `ruff check .`, `ruff format --check .`, `mypy src/nightwatch`, `pytest -q` all
  clean.
- `pytest -q -m slow` passes.
- Re-run scripts/smoke_test.sh against the PUBLIC URL - the fuzzer must not have
  changed behaviour the real service depends on.
- Commit: `test: add compiler differential fuzzer and night permutation replay`.
- Do NOT redeploy. If a production-compiler fix was needed, redeploy ONCE, re-run the
  smoke test, then stop. If it is past 9:55 PM, do not redeploy at all - a broken
  deploy is far worse than a missed improvement.
```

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
| 9:50 PM | Record the video. **Do not start this at 9:55 — it is the tie-breaker and it is not optional.** |
| 9:55 PM | Final commit. Freeze the code. **Do not touch the deployment after this.** |
| 10:00 PM | Submit: base URL, GitHub repo, commit hash, video link. Repo public by 10:05 PM. |
| 10:05 PM | Switch the repo to public. Verify it loads. Stop touching everything. |
| 10 PM 10 Dec → 10 PM 12 Dec | Evaluation window. The service stays up and unchanged. |

**If you are running late, cut in this order:** features → compiler → pipeline → API →
deployment. Never cut the compiler: without it every night fails the rule-engine
dimension and the whole night diverges.

**Fast-mode reminders** (Prompts 5-7):
* Write all the files, then run the checks once. Do not iterate file-by-file.
* If a test fails, fix the CODE, not the test — the expected bodies come from the
  problem pack and are correct by definition.
* Prompt 6's step 1 (concurrency review) is a READ, not a redesign. Do not refactor
  working code to satisfy it.
* Prompt 6's steps 3 and 4 are optional. If time is short, do 1, 2, 5, 6.
* The deployment artefacts already exist in the repo. Read them; do not rewrite them.

**Hard rules after 10:00 PM**
* No redeploys. No commits. The deployed service must not change.
* The service must stay up. Verify the process is supervised and auto-restarts.
* The repo goes public. Do not edit code after that either.
