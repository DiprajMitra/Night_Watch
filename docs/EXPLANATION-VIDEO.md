# Explanation Video — Script

**Length:** 3–5 minutes. **Purpose:** tie-breaks only. **Skipping it scores 0 in the
tie-break**, so record it even if the build is not finished.

**Format:** screen recording with voice. Upload to YouTube as **Unlisted** (anyone
with the link can view, it does not appear in search) or Google Drive with "Anyone
with the link". **Test the link in an incognito window before submitting.**

**Split between the two team members.** Every member must be able to explain the
code — that is an explicit rule.

| Segment | Who | Time |
|---|---|---|
| 1. The problem | A | 0:00–0:30 |
| 2. The architecture | B | 0:30–1:30 |
| 3. The compiler | A | 1:30–2:45 |
| 4. The state machine and the ledger | B | 2:45–3:45 |
| 5. What we would do with more time | A | 3:45–4:15 |

---

## 1. The problem (A)

> "It's 10 PM in Byte City, and the bank's risk desk is rewriting its fraud rules
> live, mid-shift. Every rule arrives as **spoken English** — not JSON — and gets
> replaced without warning. Every event of the night passes through our API, and we
> have to enforce the live rules exactly, keep every balance right while thousands
> of customers transact at once, and stay correct when the delivery is messy:
> events arrive out of order, twice, late, or never.
>
> The grader only sees HTTP. Two endpoints. Everything else is our problem."

**B-roll:** the problem statement PDF; the two endpoints in the README.

---

## 2. The architecture (B)

> "Three layers, and the boundary between them is what makes this testable.
>
> `api/` is the only layer that knows about HTTP. It validates the event, checks
> the error-code precedence, looks up the session, and handles the idempotency
> checks — then hands off.
>
> `state/` owns the mutable per-session state: the pending buffer for out-of-order
> events, the stored responses for replay, and the ledger. Each session has its own
> lock, so nights never block each other.
>
> `core/pipeline.py` is the decision pipeline: money in, frozen account, insufficient
> funds, rule engine, hold capacity, freeze action, apply and store.
>
> `features/` and `compile/` are **pure functions over plain data** — no I/O, no
> framework. That's what lets us test every rule and every feature without a
> running server, which matters when we have four hours and a hidden test set."

**B-roll:** the architecture diagram in the README.

---

## 3. The compiler (A) — the strongest segment

> "This is the hard part, and it's where most of our care went.
>
> The rule language has a **closed keyword table** — every fact, every feature, every
> event field a rule is allowed to mention. So the compiler is not natural language
> understanding in the general sense; it's a deterministic, table-driven parser over
> a fixed vocabulary. Recursive descent: split the text into the outcome part and
> the condition part, split the condition on `all`/`any`/`not`, and resolve each
> leaf to a keyword, an operator and a value.
>
> Look at this. One rule, said two different ways on the same night — the first
> version says 'the customer's SIM was swapped 60 minutes ago or less'; the second
> says 'the customer's latest SIM swap was 60 minutes ago or less'. Both compile to
> **the identical tree**. That equivalence is our most important test.
>
> And here's the design decision I'd defend hardest: **when the parser can't resolve
> a phrase, it fails loudly with a 422 rather than guessing.** Because the
> arithmetic is brutal. A 422 costs one night. A wrong guess produces a wrong
> decision, which produces the wrong Taka, which moves the ledger, which changes the
> features, which changes every later answer in that night. One guess can cost
> everything."

**B-roll:** the two English wordings side by side with the compiled JSON; the
ground-truth test.

---

## 4. The state machine and the ledger (B)

> "Now the messy delivery.
>
> Events are numbered `seq` from 1 to N. We buffer anything that arrives early and
> replay in order. If a `seq` never turns up, we wait `gap_timeout_ms` and then skip
> it — the night continues, because a dropped event is not a reason to lose the
> whole night.
>
> Idempotency: the same `seq` twice returns the **byte-identical** stored response
> and does not move money twice. The same `seq` with a *different* payload is a
> `409 PAYLOAD_MISMATCH`.
>
> And the ledger. This is the part the score calls consequences. `APPROVE` debits the
> account. `HOLD` doesn't — it **reserves** the amount, which lowers the available
> balance until an analyst resolves it, and it's `FRAUD` that releases the money or
> `LEGIT` that captures it. `DECLINE` changes nothing at all. And money coming *in*
> is always credited, even into a frozen account.
>
> Freezes last for the rest of the night and can't be undone. Hold capacity is
> counted per Dhaka hour and never comes back within that hour."

**B-roll:** the replay script output; the Night 0 expected response showing
`balance_after: 65000` from an 80000 balance with a 15000 hold.

---

## 5. What we would do with more time (A)

> "Three things, in order of value.
>
> First, a **differential test fuzzer** for the compiler: generate rule texts from
> the keyword table, compile them, and check the tree against an independently
> constructed expectation. That would have found bugs we don't know about yet.
>
> Second, a **richer parser** — our parser handles the phrasings we saw, but the
> desk's wording is free, so a rule we have never seen could use a construction we
> don't parse. Right now that produces a 422, which is safe but loses the night. A
> more robust grammar would win those nights.
>
> Third, **persisting the ledger to disk** so a process restart doesn't lose
> in-flight sessions. Today one worker means the process is the database — which is
> fast and simple, but it means a crash costs a night.
>
> That's the whole thing: compile the rules, compute the facts, apply the pipeline,
> keep the ledger exact. Thank you."

---

## Recording checklist

- [ ] Quiet room, phone or mic close, notifications off
- [ ] Screen at a readable zoom; terminal font large enough to read
- [ ] The code open and ready — do not search for files while recording
- [ ] Two takes of each segment; edit together
- [ ] Total under 5 minutes
- [ ] No customer data on screen — even though it is synthetic, the README says
      payloads are not logged, so keep it that way in the video
- [ ] Upload as Unlisted / "Anyone with the link"
- [ ] **Open the link in an incognito window and confirm it plays**

## What to have open during the recording

1. `README.md` — the architecture diagram
2. `problem_set/Night_Watch_Night_0.json` — the two rule texts
3. `tests/fixtures/night0.py` — the compiled ground truth
4. A terminal with `python scripts/replay_night.py` showing `7/7 deliveries matched`
