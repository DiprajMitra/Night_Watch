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

## Take plan — do this, it is the difference between a take and a usable video

Each segment is recorded **twice**, back to back, before moving on. Segment A
records first, then B, then both record their second take. Then the pieces are
cut together in the order above.

| Take | Segments | Notes |
|---|---|---|
| Take 1 | A: 1, 3, 5 · B: 2, 4 | Read it once, plainly. Do not worry about mistakes. |
| Take 2 | A: 1, 3, 5 · B: 2, 4 | The good one. After the first pass you know the words; now slow down and hit the hard sentences exactly. |

**Which take to keep, per segment:**

* **Segments 1 and 5 (A)** — keep Take 2 if it is under 5 % longer; a slightly
  tighter Take 1 is fine.
* **Segment 2 (B)** — keep Take 1. It is the most diagrammatic segment, and the
  first time the words come out they are usually cleaner.
* **Segment 3 (A, the compiler)** — this is the segment the judges actually
  score. Take the one where you show the two English wordings side by side
  *and* the identical compiled JSON. If only one take has that on screen, keep
  that one even if the audio is rougher.
* **Segment 4 (B)** — keep the one where the terminal shows `7/7 deliveries
  matched`.

**Never re-record a segment for a minor stumble.** A clean 4-minute video with
one "um" beats a perfect 7-minute one. The clock is the constraint.

**Time check while recording:** if you are past 1:30 at the end of segment 2, or
past 2:45 at the end of segment 3, cut a sentence from the next segment. Do not
cut segments — segment 3 is the one that earns the tie-break.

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
> `asyncio.Lock`, so nights never block each other — and the lock is never held
> while we're waiting on a gap, so a late event can wake the waiter.
>
> `core/pipeline.py` is the decision pipeline: money in, frozen account, insufficient
> funds, rule engine, hold capacity, freeze action, apply and store.
>
> `features/` and `compile/` are **pure functions over plain data** — no I/O, no
> framework. That's what lets us test every rule and every feature without a
> running server, which matters when we have four hours and a hidden test set.
>
> One more decision worth stating: because the state lives in the memory of one
> process, we run exactly **one** worker. Two workers would split the nights
> across two memories, and every night taking more than one request would
> diverge."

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
> everything.
>
> The tricky bit inside the grammar is telling a **disjunction from a boundary**.
> 'The amount is 50000 Taka **or more**' is a comparison. 'The amount is 50000 Taka
> **or** the account has already sent 1 or more payments' is a disjunction. They
> differ only in whether the 'or' is followed by a complete clause or a comparison
> word — so we mask 'or more' and 'or less' before we split, and we split only at
> depth zero."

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
> counted per Dhaka hour and never comes back within that hour.
>
> And when several rules match at once, the **strictest** decision wins — decline
> beats hold beats approve — and only the reasons belonging to the winning decision
> are reported. `matched_rules` still lists every rule that matched."

**B-roll:** the replay script output showing `7/7 deliveries matched`; the Night 0
expected response showing the balance after a hold.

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

## The scripted demo — `scripts/demo.sh`

The segments above are for the spoken explanation. For the **terminal footage**,
there is a script that drives the live service end to end, so every number on
screen is real and every take is identical:

```bash
./scripts/demo.sh https://night-watch-xhuy.onrender.com
```

It walks the service in seven sections, each one announced in the terminal:

| Section | What it shows |
|---|---|
| 0 | The health check |
| A | The whole practice night replayed against the **live** URL — `7/7 deliveries matched` |
| B | The rule engine: the English text, and the condition tree the compiler produced for it |
| C | Out-of-order delivery — seq 4 before seq 3, then the same night in order, side by side |
| D | Idempotency — the same event twice, the second answer byte-identical |
| E | A duplicate whose `received_at` differs — still a duplicate |
| F | The error precedence, one line each |
| G | The gap timeout — a missing seq is skipped, and a late copy comes back `STALE_SEQ` |

Every command is echoed before it runs, so the viewer can follow along. Each
run uses a fresh session id, so it can be repeated as many times as needed.

**Recording it:** use a terminal with a large font, hide the editor, and let the
script run. About 90 seconds of output. Record it separately from the spoken
segments and cut it in where the narration mentions the terminal.

**Do not edit the script to make the output look better.** Every number in it
comes from the deployed service, which is the point.

**Do not push to GitHub while recording.** Render rebuilds and restarts the
container on every push, and a restart wipes the in-memory session store. The
demo would then die half way through with `UNKNOWN_SESSION` on the last two
deliveries — that is the service restarting, not the service being wrong. If
you see it, wait for the deploy to finish, run the script again, and record
the clean take.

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

## Where the video goes

The repository: https://github.com/DiprajMitra/Night_Watch.git

The video itself is hosted separately (YouTube Unlisted, or Google Drive with
"Anyone with the link"). Put the link in the README under
`docs/EXPLANATION-VIDEO.md`, and put the link in the submission form.

**Do not put the video link in a public repo until after the deadline** — but
the video itself must be uploaded and verified before the deadline, because the
tie-break is worth 0 if the link does not work.
