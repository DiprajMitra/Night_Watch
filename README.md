# Night Watch

**A stateful fraud rule engine for Byte City Bank.**
BYTE CITY — AI Hackathon · RUET CSE Fest 2K27 · Mission 01 (online preliminary)

> The bank's risk desk rewrites its fraud rules and pushes them live, mid-night, in
> natural English. Every event of the night passes through our API. We have to apply
> the live rules exactly, keep every balance right while thousands of customers
> transact at once, and stay correct when the delivery is messy — events arrive late,
> out of order, twice, or never.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | `{"status":"ok"}` — HTTP 200, no session state required |
| `POST` | `/decide` | One event in, one decision out (every event type uses this route) |

---

## Tech stack

| Choice | Why |
|---|---|
| **Python 3.11** | Fast to write and to change under time pressure; the whole problem is string and data work, which Python does well. |
| **FastAPI + Uvicorn** | Async request handling for concurrent nights, with a small surface area. Uvicorn runs **one worker** — see *Architecture*. |
| **Pydantic v2** | Strict request validation with a discriminated union on `type`. |
| **Standard-library text processing** | The rule compiler is a deterministic, table-driven parser. No LLM at runtime — see *The compiler*. |
| **In-memory per-session state** | A night's state is a few hundred events. A database round-trip per request would add latency and a failure mode we cannot debug in four hours. |
| **pytest + ruff + mypy --strict** | The test suite is the specification; the grader's hidden nights are the exam. |
| **Docker + Render (free) with a keep-alive cron** | The service is stateful — it needs one long-lived, never-sleeping process with a public HTTPS URL. See *Hosting*. |

---

## Architecture

![Night Watch architecture](Architecture.png)

```
                         POST /decide
                              │
              ┌───────────────┴────────────────┐
              │  api/  (the only HTTP-aware   │
              │         layer)                 │
              │  • validate → error precedence │
              │  • session lookup              │
              │  • seq checks (idempotency)    │
              └───────────────┬────────────────┘
                              │
              ┌───────────────┴────────────────┐
              │  state/  (per session_id)      │
              │  • pending buffer + reorder    │
              │  • responses[seq] for replay   │
              │  • ledger: balance/reserved    │
              │  • per-session asyncio.Lock    │
              └───────────────┬────────────────┘
                              │
              ┌───────────────┴────────────────┐
              │  core/pipeline.py              │
              │   1 money in    → APPROVE       │
              │   2 frozen      → DECLINE       │
              │   3 funds       → DECLINE       │
              │   4 rule engine → the outcome  │
              │   5 hold capacity              │
              │   6 freeze action              │
              │   7 apply + store               │
              └──────┬───────────────┬─────────┘
                     │               │
       ┌─────────────┴──┐      ┌─────┴──────────────┐
       │  features/      │      │  compile/          │
       │  the keyword    │      │  English text →    │
       │  table + the    │      │  a condition tree  │
       │  fact computer  │      │  (deterministic)   │
       └────────────────┘      └────────────────────┘
```

`core/`, `features/` and `compile/` are **pure functions over plain data** — no I/O,
no framework imports. `api/` is the only layer that knows about HTTP. `state/` owns
the mutable per-session state. That boundary is what makes the whole thing testable
without a running server.

---

## The two hard problems

### 1. The rules are spoken, and they change

Rules arrive as natural English and are replaced mid-night. Each rule's condition,
outcome and stop flag are expressed in words; only its `id`, `priority` and
`enabled` are JSON.

The **keyword table** (in the companion *Rule Language* document) is a closed
vocabulary: every fact, feature, event field and outcome word a rule may use. The
compiler is a deterministic, table-driven recursive-descent parser over that
vocabulary.

It is deliberately built to **fail loudly rather than guess**. If a phrase resolves to
zero keywords, or to more than one, the compile fails and the service answers
`422 COMPILATION_FAILED`. This is not timidity — it is arithmetic. A 422 costs one
night. A wrong guess produces a wrong decision, which produces the wrong Taka, which
changes the ledger, which changes the features, which changes every later answer in
that night. The asymmetry is enormous.

A worked example, from the official practice night — one rule, two wordings, one
compiled tree:

**English (as the desk said it):**

> *Decline it as an account takeover and freeze the account when three things come
> together: the customer's latest SIM swap was 60 minutes ago or less, it's a
> transfer to a payee this customer has never paid before, and either the amount is
> at least 50000 Taka or this account already made at least 1 outgoing payment (a
> transfer, MFS cash-out, card payment or bill payment) in the 10 minutes before this
> one. Once that matches, don't check any further rules.*

**Compiled:**

```json
{
  "id": "R-ATO-02",
  "when": { "all": [
    { "fact": "f.mins_since_sim_swap", "op": "lte", "value": 60 },
    { "fact": "counterparty.is_new",     "op": "eq",  "value": true },
    { "any": [
      { "fact": "event.amount",   "op": "gte", "value": 50000 },
      { "fact": "f.out_count_10m", "op": "gte", "value": 1 }
    ]}
  ]},
  "then": { "decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": true },
  "stop": true
}
```

The same rule was also said another way earlier the same night — *"If the customer's
SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have
never paid before, and on top of both of those either the amount is 50000 Taka or
more or the account has already sent 1 or more outgoing payments…"* — and **must
compile to the identical tree.** That equivalence is the single most important test
in the repository.

#### When more than one rule matches

The ruleset is not a chain of if/else. Every rule whose condition is true
**matches**, and the matched rules decide *together*:

* The outcome is the **strictest** decision among them — `DECLINE > HOLD > APPROVE`.
  So a matched `HOLD` rule never softens a matched `DECLINE` rule, and the order of
  the rules in the ruleset does not change the answer. `priority` decides which rule is
  *reported* first, not which decision wins.
* `reason_codes` carries the reasons of the matched rules that hold the **winning**
  decision, and nothing else. A matched `HOLD` rule's reason is not reported when a
  `DECLINE` wins; two matched `DECLINE` rules contribute both reasons.
* `matched_rules` still lists **every** rule that matched, in evaluation order.
* `stop` is the exception: a rule with `"stop": true` ends the evaluation when it
  matches, so it is the only matched rule and nothing later can change the answer.
* `freeze` comes only from a `DECLINE` — a matched `HOLD` rule never freezes the
  account, even if its text asked to.

### 2. The delivery is messy, and the money is real

Events arrive out of order, duplicated, late, or never. Each night is a sequence
`seq = 1..N`; we buffer anything that arrives early and replay it in order.

* **Gap timeout.** A missing event is waited for `gap_timeout_ms`, then skipped and
  the night continues.
* **Idempotency.** The same `seq` twice returns the byte-identical stored response
  and does not move money twice. A duplicate is the same `session_id`, `seq` and
  payload — `received_at` is excluded from that comparison, because the network
  delays it differently on each delivery and it carries no order. The replay returns
  the *first* response verbatim, even if a `RULES_UPDATE` changed the ruleset in
  between. The same `seq` with a genuinely *different* payload is
  `409 PAYLOAD_MISMATCH`.
* **The ledger.** `APPROVE` debits, `HOLD` **reserves** the amount (lowering the
  available balance until an analyst decides), `DECLINE` changes nothing. Money
  coming in is always credited, even into a frozen account.
* **Freeze** lasts for the rest of the night and cannot be undone.
* **Hold capacity** is counted per Dhaka hour and never comes back within that hour.

---

## Hosting: why one process, and why not Vercel or Render

The service keeps per-session state in the memory of a long-running process, and
that state must survive for the whole 48-hour evaluation window. So it runs as
**exactly one Uvicorn worker** — multiple workers would split sessions across
separate memories and every night taking more than one request would diverge.

That also rules out stateless serverless platforms. Vercel serverless functions do
not preserve process memory between invocations; the Hobby plan caps at 10
concurrent executions (the grader runs several nights at once, in bursts of ~30
requests) and does not keep instances warm, which threatens the 90-second health
readiness window. Deploying a Docker container to Vercel does not help — the
Container runtime runs it as a Vercel Function with the same stateless model.

**Render's free tier is the same problem, but it has a fix.** A free Render
service spins down after 15 minutes without inbound traffic and takes about a
minute to start again. The spin-down wipes in-memory session state mid-night,
and the cold start exceeds the grader's 8-second per-request budget.

But Render's spin-down is driven purely by *inbound traffic*, and an external
HTTP request counts. A cron job that pings `/health` every 5 minutes holds the
instance resident for the whole 48-hour window — no spin-down, no cold start,
no cost. `scripts/keepalive.sh` is that cron job.

**The service therefore runs on a host that never sleeps.** The recommended free
target is a **Render free-tier container with a keep-alive cron** (a real
container, not a function, with its own public HTTPS hostname — no domain
needed). Alternatives: a **Koyeb free-tier container with scale-to-zero turned
off**, a persistent VM with Caddy in front, Fly.io with
`min_machines_running = 1`, a paid Render plan, or a Raspberry Pi at home.
Oracle Cloud Always Free is not available — the always-free signup tier is
closed to new signups. See [`docs/SETUP.md`](docs/SETUP.md).

---

## Scoring dimensions, and the code that serves each

100 marks, graded as `marks × (checks passed / checks in dimension)`. Every
graded field — `decision`, `reason_codes[]`, `matched_rules[]`, `actions[]`,
`balance_after` and every value in `facts` — is compared against what a correct
service would have produced, so one early mistake is paid for many times over.

| Dimension | Marks | Where it lives |
|---|---|---|
| **Facts & features** | 18 | `features/` — the keyword table and the fact computer. Every feature reads the history **once per window**, so the cost is linear, not quadratic: 800 events compute in ~3 ms against the grader's 8-second budget. |
| **Rule engine** | 14 | `compile/` — the English-to-condition-tree compiler, and `core/engine.py` for the strictest-wins evaluation. |
| **Concurrency** | 12 | `state/store.py` — one `asyncio.Lock` **per session**, so nights never block each other; the session lock is never held while waiting on the gap timeout. |
| **Out-of-order handling** | 12 | `core/dispatch.py` — the pending buffer, the reorder by `seq`, and the gap timeout that skips a missing event instead of losing the night. |
| **Consequences (Taka)** | 12 | `state/ledger.py` + `core/pipeline.py` — debit, hold-reserve, freeze and credit. |
| **Ledger** | 10 | `state/ledger.py` — `balance_after`, credits and reservations, counted per Dhaka hour. |
| **Idempotency** | 9 | `state/store.py` — the stored response per `seq`, replayed byte-identically; the payload fingerprint that produces `409 PAYLOAD_MISMATCH`. |
| **Validation** | 7 | `api/` — strict Pydantic models, the error-code precedence, and no coercion anywhere (`int("5")` and `bool("false")` are rejected). |
| **Isolation** | 6 | `state/store.py` — state is keyed by `session_id` and nothing crosses between nights. |

---

## Security

The service is public and unauthenticated **by design** — the grader sends no
credentials, so auth would fail every check. It is not unprotected. Every limit
below is read from `Settings` at request time, never hard-coded in the module
that enforces it, so a limit can be tightened by changing configuration rather
than by editing code.

| Control | Setting | Default | Behaviour when exceeded |
|---|---|---|---|
| Request body size | `max_body_bytes` | 256 KB | `400 INVALID_FIELD` — both `Content-Length` and the actual read are capped |
| Concurrent in-flight requests | `max_concurrent_requests` | 64 | `503 TOO_MANY_REQUESTS`, fast |
| Per-IP rate limit on `/decide` | `rate_limit_per_minute` | 120/min | `429 RATE_LIMITED` |
| Live sessions | `max_sessions` | 500 | Evicts the **least recently used** session — never the oldest, so an active night is never dropped for a new one. A session holding a buffered event is never evicted at all. |
| Session TTL | `session_ttl_seconds` | 48 h | The session is expired and its state released |
| Ruleset size | — | 500 rules, 8 KB per rule text, capped total | `422 COMPILATION_FAILED` — never a crash |
| Compiler recursion depth | `max_rule_depth` | 20 | `422 COMPILATION_FAILED` — this is the one that stops a stack overflow from untrusted text |
| Field lengths | — | 4 KB for `memo`, 256 for ids | `400 INVALID_FIELD` |

Also in place: no filesystem writes from request data; no secrets anywhere in the
image or the config; structured JSON logs only, with user data passed as `extra`
fields rather than f-string-interpolated into the log format (so a memo
containing a newline cannot forge a log line); and `/docs`, `/redoc` and
`/openapi.json` are disabled in production (`enable_docs`), leaving only
`/health` and `/decide` reachable.

---

## Deploying to a public HTTPS URL

The service must run as **one long-lived process** on a host that never sleeps,
with a public HTTPS URL. The three supported paths:

### A. Render (free) + a keep-alive cron — recommended

Render's free web services spin down after 15 minutes without inbound traffic.
That is fatal for us: a spin-down wipes the in-memory session state mid-night,
and the ~1 minute cold start blows the grader's 8-second per-request budget.
But the spin-down is driven purely by *inbound traffic*, and an external HTTP
request counts — so a cron job pinging `/health` every 5 minutes holds the
instance resident for the whole 48-hour window.

```bash
# 1. Create a Render web service from this repo (Docker runtime, free plan).
#    Or push the blueprint and let Render read deploy/render.yaml.
#    deploy/render.yaml already sets: instanceCount 1, healthCheckPath /health,
#    and every NIGHTWATCH_* limit.

# 2. Once Render gives you the URL, hold it awake. Run this ANYWHERE that is
#    online for the whole window - a cloud cron service, a GitHub Actions
#    schedule, or a laptop. It MUST NOT run on the Render service itself.
*/5 * * * * /home/artim/Projects/Ruet_Project/scripts/keepalive.sh https://<service>.onrender.com >> /tmp/nightwatch-keepalive.log 2>&1

# 3. Verify it. The service must survive an idle period.
./scripts/keepalive.sh https://<service>.onrender.com   # ok (200)
# wait 20 minutes, then run it again - the SECOND call must be fast.
# A slow second call means the instance spun down: the keep-alive is not
# running where you think it is.
```

### B. Any persistent VM (Docker + Caddy)

```bash
git clone https://github.com/DiprajMitra/Night_Watch.git
cd Night_Watch
DOMAIN=nightwatch.example.com ./scripts/deploy.sh
```

`scripts/deploy.sh` builds the image, writes a compose file with every limit
set, starts the container, waits for `/health`, and installs the Caddy config
for automatic HTTPS. It is idempotent — re-running it is safe.

### C. Koyeb free with scale-to-zero disabled, or Fly.io with `min_machines_running = 1`

Both work unchanged; the requirement is simply that the container never sleeps.
See [`docs/RENDER-SETUP.md`](docs/RENDER-SETUP.md) for the host-by-host
comparison.

### Verifying the deployment

```bash
./scripts/smoke_test.sh https://<your-public-url>
# GET https://<your-public-url>/health   -> 200 {"status":"ok"}
# 7/7 deliveries matched
```

`smoke_test.sh` replays the whole practice night against the **live public
URL**, in the exact wave order the night file specifies — including the
out-of-order wave — and diffs every field of every response against the
grader's expected answer. It exits non-zero on any mismatch, so it fails
loudly rather than quietly.

Checklist before the evaluation window opens:

- [ ] `curl -sI https://<url>/health` → `200`
- [ ] `./scripts/smoke_test.sh https://<url>` → `7/7 deliveries matched`
- [ ] The container log shows exactly one worker (`Started server process [1]`)
- [ ] The keep-alive cron is running **outside** the service
- [ ] Auto-deploy is **off** — a redeploy restarts the process and loses every
      in-flight session

> **Why auto-deploy must be off — this is not a theoretical risk.** Render
> rebuilds and restarts the container on every push to the default branch. A
> restart wipes the in-memory session store, so every night that was in flight
> is lost mid-way: the seqs answered before the restart are fine, and the ones
> after it come back `400 UNKNOWN_SESSION`. We hit exactly this during
> development — a demo run lost its session half way through because a push
> had triggered a rebuild. Turn auto-deploy off in the Render dashboard
> (*Settings → Build & Deploy → Auto-Deploy: No*) and deploy deliberately, or
> accept that every push costs you the live state.

---

## Running it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

uvicorn nightwatch.main:app --port 8000 --workers 1
```

The service binds to `${PORT:-8000}` (Render injects `PORT`), and runs **exactly
one worker**.

```bash
make check      # ruff + mypy --strict + pytest
make replay     # replay the practice night against a running service
make smoke BASE=https://<your-public-url>   # the same, against the live URL
```

### The practice night

`problem_set/Night_Watch_Night_0.json` is one complete night with the grader's
exact expected answer for every delivery. It is our executable specification, and
the compiler's ground truth: the companion *Rule Language* document prints the
compiled form of its two rules.

```bash
python scripts/replay_night.py
# 7/7 deliveries matched
```

The replay sends each delivery in the exact wave order the night file specifies —
including the out-of-order wave — and diffs every field of every response.
Against a live public URL:

```bash
./scripts/smoke_test.sh https://<your-public-url>
```

### The scripted demo

`scripts/demo.sh` drives the **live** service through everything the video
needs to show — the health check, the whole night replayed, the rule engine
compiling English into a condition tree, an out-of-order delivery, an
idempotent replay, the error precedence and the gap timeout:

```bash
./scripts/demo.sh https://<your-public-url>
```

Every number it prints comes from the deployed service, and every command is
echoed first so a recording is easy to follow. See
[`docs/EXPLANATION-VIDEO.md`](docs/EXPLANATION-VIDEO.md).

---

## Testing

| Suite | Covers |
|---|---|
| `tests/unit/` | The clock and window arithmetic, the text primitives, every feature, the compiler grammar, the state machine, the pipeline, and the **scalability** of the fact computation (linear, not quadratic, over the history) |
| `tests/integration/` | The HTTP surface: the full Night 0 replay, every error code, idempotency, concurrency, and the **deployment readiness** checks (limits read from settings, oversized bodies rejected, deep nesting refused, the service surviving 100 concurrent requests) |
| `tests/fixtures/` | The ground truth transcribed from the official pack |

The risky paths are what is covered: window boundaries (the window is inclusive at
both ends), the "current event also counts" rule per feature, `0` versus `missing`
for absent features, the compiler's refusal to guess, 30 concurrent requests
across 5 interleaved sessions, a 1 MB body, a 5 KB memo, and a 50-level nested
rule text.

**563 tests.** `make check` runs ruff, `mypy --strict` and pytest together.

---

## Documentation

| Document | What it holds |
|---|---|
| [`docs/DESIGN.md`](docs/DESIGN.md) | The full contract: schema, error codes, the rule language, the decision pipeline, feature semantics, the state machine, the open risks |
| [`docs/SETUP.md`](docs/SETUP.md) | Step-by-step: local dev, GitHub, VM provisioning, deployment, the submission form, the video |
| [`docs/PROMPTS.md`](docs/PROMPTS.md) | The build sequence |
| [`docs/GLOSSARY.md`](docs/GLOSSARY.md) | Every keyword of the table |
| [`docs/EXPLANATION-VIDEO.md`](docs/EXPLANATION-VIDEO.md) | The demo video script |

---

## AI coding assistant disclosure

Built with the assistance of Claude Code (Anthropic Claude Opus 4.8) via puku-cli.

Every member of the team is able to explain the code.

---

## License

MIT — see [`LICENSE`](LICENSE).
