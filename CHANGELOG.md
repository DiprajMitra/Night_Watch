# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Contract documentation (`docs/DESIGN.md`) resolved from the official problem pack.
- Ground-truth fixtures transcribed from the practice night (`tests/fixtures/night0.py`):
  the compiled forms of R-ATO-02 and R-ATO-03 exactly as printed in Rule Language PDF
  section 1.7, both English wordings of R-ATO-02, and the wave-derived delivery order.
- The exact expected facts map for Night 0 seq 6
  (`tests/fixtures/expected_facts_seq6.py`).
- Ground-truth test suite (`tests/test_ground_truth.py`) asserting the fixtures match
  the pack: the compiled rules against PDF section 1.7, the four-key facts map, and
  the delivery order `[1, 2, 5, 6, 7, 4, 3]`.
- Practice-night replay and diff tooling (`scripts/replay_night.py`).
- Deployment artefacts for a persistent VM: Dockerfile, docker-compose, systemd unit,
  Caddy configuration, deploy and smoke-test scripts.
- Setup, submission and video-script documentation.
- `pre-commit` configuration running ruff, ruff-format and mypy, so the team cannot
  commit broken code by accident.
- Keyword glossary covering every keyword of the Rule Language table
  (`docs/GLOSSARY.md`).
- The keyword table (`src/nightwatch/features/registry.py`): one authoritative,
  frozen, import-time-validated table of all 93 keywords the Rule Language
  PDF defines — 36 event fields, 8 built-in facts and 49 features — each with
  the PDF's Meaning column transcribed verbatim. A feature's window, counted
  event types, shared key, filters and "the current event also counts" rule are
  derived mechanically from that prose by regex, so the semantics live in one
  place and stay auditable against the PDF.
- The window helpers (`src/nightwatch/features/windows.py`): the history model,
  an inclusive-both-ends window, the shared-key reader and the dotted-path
  value reader.
- The eight built-in facts (`src/nightwatch/features/builtin.py`), each
  implemented against its own scope rule, behind a `SessionView` protocol so
  the features layer stays free of the state layer.
- The feature/fact computer (`src/nightwatch/features/evaluate.py`): six
  generic feature families (`count_events`, `count_distinct`, `sum_amount`,
  `max_amount`, `last_event`, `mins_since`) implemented once, plus
  `compute_facts` and `facts_read_by`.
- Feature and fact test suite (`tests/unit/test_features.py`): a hand-built
  14-event history with every feature's expected value written out by hand,
  window-edge and key-sharing cases, and a check that the registry matches
  the PDF's own keyword column.
- The rule compiler — a deterministic, table-driven parser that turns a rule's
  English into an exact condition tree. No LLM, no network, no model at
  runtime; the vocabulary is the closed keyword table, and a phrase that
  resolves to zero keywords or to more than one is a compile failure rather
  than a guess.
  - `src/nightwatch/compile/keywords.py`: the alias table as DATA — one dict
    per keyword, plus the operator, boundary, enum, age-band, decision,
    reason, freeze and stop phrasings from Rule Language section 1.7.
  - `src/nightwatch/compile/leaf.py`: resolving one clause into
    `(fact, op, value)` — the name is the longest alias the clause starts
    with, the operator is the first operator phrase, and the value is typed
    (strings exact and case-sensitive, integers whole, booleans that are not
    numbers, enums from plain words, lists, quoted open text).
  - `src/nightwatch/compile/grammar.py`: the connective layer — `all`, `any`
    and `not`, spoken lists, counted group openers, nesting, and the
    distinction that matters most: "X or more" is a boundary, while a
    disjunction is only between two complete clauses.
  - `src/nightwatch/compile/outcome.py`: the decision, the reason, the freeze
    flag and the stop flag, found wherever they sit — before or after the
    condition, and separated from it by a whole sentence.
  - `src/nightwatch/compile/compiler.py`: `compile_rule` and `compile_ruleset`,
    raising `CompilationError` on anything that cannot be compiled exactly,
    sorting the rules by `(priority, id)` and logging each compiled tree at
    DEBUG as one line of JSON.
- The rule engine (`src/nightwatch/core/engine.py`): `evaluate(ruleset, facts)`
  walks the rules in evaluation order, reports the first match, and stops when
  a matching rule says to stop. The wanted box is applied once, in the leaf,
  so that a missing or wrongly-typed fact makes the leaf false — including
  under `neq` and `not_in`.
- Compiler and engine test suite (`tests/unit/test_compiler.py`): the ground
  truth (both wordings of R-ATO-02 compile to the same tree, and to exactly
  the JSON Rule Language section 1.7 prints), the grammar, the leaf, the
  outcome, the refusals, and the wanted box.
- The per-session state (`src/nightwatch/state/session.py`): the
  `SessionState` of DESIGN.md section 9, field for field — the config, the
  accounts, the customers, the live ruleset, the history, the stored answers,
  the payload hashes, the pending buffer, `next_expected_seq`, the analyst
  capacity used per Dhaka hour and the confirmed fraudsters. The available
  balance is `balance - reserved`, so a HOLD lowers what the customer can
  spend without lowering what the account holds.
- The ledger (`src/nightwatch/state/ledger.py`): the six money operations —
  `apply_debit`, `apply_credit`, `apply_reserve`, `release_reservation`,
  `capture_reservation` and `freeze`. A reservation belongs to the HOLD event
  that created it, so a later `ANALYST_VERDICT` on that seq can release it
  (FRAUD) or capture it (LEGIT). An impossible state raises rather than
  quietly producing a wrong balance.
- The session registry (`src/nightwatch/state/store.py`): an in-memory map of
  the nights, one `asyncio.Lock` PER SESSION so that two nights never block
  each other, and a janitor that evicts a session nobody has touched for the
  idle timeout — but never one that still holds a buffered event.
- The ordering layer (`src/nightwatch/core/ordering.py`): the three arrivals
  of section 8.4 — an idempotent replay, a `PAYLOAD_MISMATCH` and a
  `STALE_SEQ` — the buffering of an early event, the drain of the buffered
  run, and the skip of a seq the gap timeout gave up on. An event's identity
  is its canonical payload: the pack's fields minus `received_at`, which the
  network delays differently on each delivery, and minus any field the pack
  does not define.
- The decision pipeline (`src/nightwatch/core/pipeline.py`): the seven steps
  of Problem Statement section 10.2, with the money effect of section 10.1 —
  APPROVE debits, HOLD reserves, DECLINE changes nothing, money coming in is
  always credited even into a frozen account, and an approved INTERNAL
  transfer credits the receiving A- account immediately.
- The analyst verdicts (`src/nightwatch/core/verdicts.py`): FRAUD releases
  the reservation and marks the payee as a fraudster whatever was decided
  about that transfer; LEGIT captures the reservation and credits the
  receiver of a held INTERNAL transfer; every other case is a no-op.
- The dispatcher (`src/nightwatch/core/dispatch.py`): the seam between the
  API layer and everything below it. It classifies an arrival, buffers an
  early event, waits OUTSIDE the session lock for the event's turn (holding
  the lock across the wait would deadlock the night), then drains the buffer
  in seq order and answers each request with the response of ITS OWN seq.
- The state test suite (`tests/unit/test_state.py`): the ledger arithmetic
  and the session state, including the analyst capacity that is never given
  back within its Dhaka hour.
- The ordering test suite (`tests/unit/test_ordering.py`): the canonical
  hash, the three arrivals, the idempotent replay, the gap timeout, the
  out-of-order wave, the isolation of two sessions and the janitor.
- The pipeline test suite (`tests/unit/test_pipeline.py`): the seven steps,
  the frozen account, the insufficient funds, the internal transfer, the
  hold capacity, the freeze action, the verdicts and the concurrency — thirty
  requests across five sessions with no cross-talk and no lost money.
- The Night 0 replay (`tests/integration/test_night0_replay.py`): the whole
  practice night, delivered in the pack's order `[1, 2, 5, 6, 7, 4, 3]` and
  answered field by field against the pack's own expected bodies.
- The HTTP layer (`src/nightwatch/api/`):
  - `schemas.py`: the envelope and every event type, parsed STRICTLY — an
    amount is an integer and never a float or a boolean, because Python's
    `bool` is an `int` subclass and a naive check would accept `true` where
    an amount belongs. The pack's timestamp shape `YYYY-MM-DDTHH:MM:SS+06:00`
    is matched exactly; a `Z` suffix, a naive timestamp or fractional seconds
    are INVALID_FIELD.
  - `errors.py`: the wire-code to HTTP-status table of Problem Statement
    section 8.4, and the exact precedence
    `MALFORMED_JSON -> MISSING_FIELD -> INVALID_FIELD -> UNKNOWN_TYPE ->
    UNKNOWN_SESSION -> UNKNOWN_ACCOUNT -> PAYLOAD_MISMATCH -> STALE_SEQ`.
    Every error body is exactly `{"error":"<CODE>"}`.
  - `app.py`: `GET /health` (which reads no session state, so it answers
    while other requests are in flight) and `POST /decide`, which reads the
    body as RAW JSON so a malformed body is MALFORMED_JSON rather than a
    framework 422. The three guards of DESIGN.md section 18 — the rate
    limit, the concurrency cap and the body cap — are middlewares.
    Every request logs one structured line at INFO carrying the session id,
    the seq, the type, the decision, the matched rules and the duration; the
    customer payload is never logged at INFO, and a catch-all handler turns
    an unexpected error into a JSON 500 rather than an HTML page.
  - `deps.py`: the lifespan, the session store and the background janitor that
    evicts an idle night but never a live one.
- The live-server test (`tests/integration/test_live_server.py`): the practice
  night replayed through a REAL uvicorn server on a real port. The other
  tests drive the app in-process through `httpx.ASGITransport`, which never
  opens a socket; this one sends the night's deliveries over real HTTP and
  compares every answer with the pack's. It is the test that would catch a
  defect that only shows up over a socket — a middleware ordering that
  depends on the transport, a streamed rather than sent response, a
  keep-alive problem, a body read twice.

### Added
- Session cap (`Settings.max_sessions`, default 500). When the cap is reached a
  new session evicts the LEAST RECENTLY USED one — never the oldest — so an
  active night is never dropped in favour of a new one. A session holding a
  buffered (out-of-order) event is never evicted at all.
- Compiler recursion depth limit (`Settings.max_rule_depth`, default 20).
  Deeper nesting raises `CompilationError` and answers `422
  COMPILATION_FAILED` instead of exhausting the stack on untrusted rule text.
- `Settings.enable_docs` (default true, off in production). `/docs`, `/redoc`
  and `/openapi.json` are disabled when the service runs with
  `NIGHTWATCH_ENV=production`, leaving only `/health` and `/decide`.
- Deployment-readiness test suite
  (`tests/integration/test_deploy_readiness.py`, 16 tests): 30 concurrent
  requests across 5 interleaved sessions with no cross-session contamination
  and no lost balance updates; a `/decide` call well under the 8-second budget;
  a 1 MB body rejected; a 5 KB memo rejected; a 50-level nested rule text
  answered with 422 rather than raising; 100 concurrent requests leaving the
  service alive; and an assertion that every limit is READ from the settings
  at request time rather than hard-coded in the enforcing module.
- Scalability test suite (`tests/unit/test_performance.py`): the fact
  computation is proven LINEAR over the history — 4× the history costs well
  under 4× the time — and a full 400-event night computes in under a tenth of
  the grader's 8-second budget.
- `scripts/deploy.sh` and `deploy/docker-compose.yml` now write the full set of
  `NIGHTWATCH_*` limits, including the session cap, the rule-depth limit and
  the log level, so the deployed container and the local one enforce the same
  controls.
- `deploy/render.yaml` now sets `NIGHTWATCH_MAX_SESSIONS`, `NIGHTWATCH_MAX_RULE_DEPTH`
  and `NIGHTWATCH_ENABLE_DOCS=false` alongside the limits it already set.

### Changed
- `scripts/replay_night.py`: removed dead code in the wave-ordering helper and
  rebuilt it on a seq lookup, so it agrees with the fixture's delivery-order
  derivation.
- `tests/test_ground_truth.py`: the compiler test is no longer skipped. It now
  asserts that both wordings of R-ATO-02 and the wording of R-ATO-03 compile
  to exactly the JSON Rule Language PDF section 1.7 prints.
- `docs/DESIGN.md`: corrected the "current event also counts" set. The PDF
  gives `f.payers_60m` "The current event does not count", unlike its three
  otherwise-identical siblings; and `f.out_sum_30m_inc` does count the
  current event.
- `src/nightwatch/core/engine.py`: the rule engine now combines the matched
  rules by the STRICTEST decision — DECLINE > HOLD > APPROVE — and the reason
  codes carry only the reasons of the matched rules that share the winning
  decision.
- `src/nightwatch/features/evaluate.py`: the facts map is now keyed in the
  order the rules READ the facts, not alphabetically, because the pack's own
  answers are written that way and the map goes on the wire as a JSON object.
  `compute_evaluation_facts` adds the `event.*` paths the rules read, which
  the RESPONSE deliberately does not echo.
- `src/nightwatch/main.py`: the worker count now comes from the settings
  instead of being hardcoded, so the field the validator enforces is also the
  field the entrypoint uses. The validator still rejects anything but one
  worker: the session state lives in this process's memory.
- `src/nightwatch/config.py`: `NIGHTWATCH_SESSION_TTL_SECONDS` defaults to
  172800 (48 h), and every field is read by the code that enforces it.

### Notes
- The service is stateful by design and therefore targets a host that never
  sleeps, with a single worker process — not a stateless serverless platform.
  The recommended free target is a Render free-tier container held awake by an
  external keep-alive cron (`scripts/keepalive.sh`); a spin-down would wipe the
  in-memory session state and the ~1-minute cold start would exceed the
  grader's 8-second per-request budget.
- The service is public and unauthenticated by design, because the grader sends
  no credentials. It is hardened rather than protected: every limit is read
  from `Settings` at request time — body size, concurrent requests, per-IP rate
  limit, session cap and TTL, ruleset size, compiler depth and field lengths.
- The compiler does not exist yet, so the test that compiles Night 0's rules against
  PDF section 1.7 is marked pending and is un-skipped in Prompt 3.
