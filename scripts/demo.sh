#!/usr/bin/env bash
# The demo, driven live against the deployed service.
#
# WHY THIS SCRIPT EXISTS
# ----------------------
# The explanation video is the ONLY tie-breaker, and skipping it scores 0. A
# scripted demo has three advantages over improvising one:
#
#   1. Every number on screen is REAL. The balances, the decisions and the
#      timings come from the live service, not from a mockup.
#   2. It is repeatable. If a take goes wrong, run it again and the output is
#      identical.
#   3. It is short. The whole demo is about 90 seconds of terminal output.
#
# WHAT IT SHOWS, IN ORDER
# -----------------------
#   0. The health check - the service is up.
#   A. The whole practice night, replayed against the live service - every
#      delivery answered with the grader's expected body, 7/7.
#   B. The rule engine - English in, a compiled condition tree out, with the
#      reason and the facts that produced the decision.
#   C. Out-of-order delivery - seq 4 arriving before seq 3, and the night
#      still producing the right answer for both.
#   D. Idempotency - the same event sent twice, and the second one returning
#      the identical stored response with the money moved only once.
#   E. A duplicate with a different received_at - still a duplicate, because
#      received_at carries no order.
#   F. The error precedence, one line each.
#   G. The gap timeout - a missing seq is skipped, and a late copy is stale.
#
# USAGE
#   ./scripts/demo.sh https://night-watch-xhuy.onrender.com
#
# Record it with a terminal that shows a decent font size. Every command is
# echoed first, so the viewer can follow along.
#
# ONE WARNING, AND IT IS NOT OPTIONAL
# ----------------------------------
# Do not push to the repository while you are recording. Render rebuilds and
# restarts the container on every push, and a restart wipes the in-memory
# session store. The demo would then die half way through with
# "UNKNOWN_SESSION" on the last two deliveries - which is the service being
# restarted, not the service being wrong.
set -uo pipefail

BASE="${1:-https://night-watch-xhuy.onrender.com}"
BASE="${BASE%/}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NIGHT="${REPO_ROOT}/problem_set/Night_Watch_Night_0.json"

# A fresh session id per run, so the demo never collides with a previous take.
SESSION="demo-$(date +%s)"

say() {
    printf '\n\033[1;36m%s\033[0m\n' "$*"
}

run() {
    printf '\033[0;90m$ %s\033[0m\n' "$*"
    eval "$@"
}

# Post one event and print the interesting parts of the answer.
# The status is printed too, because the error codes are part of the demo.
post() {
    local label="$1"; shift
    local payload="$1"
    printf '\033[0;90m$ curl -s -X POST %s/decide  ( %s )\033[0m\n' "$BASE" "$label"
    local body status
    body="$(curl -s --max-time 30 -w '\n%{http_code}' -X POST "${BASE}/decide" \
        -H 'Content-Type: application/json' -d "$payload")" || {
        echo "REQUEST FAILED" >&2
        return 1
    }
    status="${body##*$'\n'}"
    body="${body%$'\n'*}"
    printf '\033[0;90mHTTP %s\033[0m\n' "$status"
    echo "$body" | jq -C . 2>/dev/null || echo "$body"
}

# Extract one field from a delivery in the practice night.
field() {
    local seq="$1" path="$2"
    jq -c --argjson s "$seq" ".deliveries[] | select(.event.seq == \$s) | $path" "$NIGHT"
}

# The same field, but with the session id replaced by ours.
# The practice night ships with the session id S-014; a second take of this
# demo would find that session half-finished, so every section below runs
# against a session of our own.
own() {
    local seq="$1" path="$2"
    field "$seq" "$path" | jq -c --arg s "$SESSION" '. + {session_id: $s}'
}

say "0. The service"
run "curl -s ${BASE}/health | jq -C ."
run "echo 'instance count must be 1 - multiple workers split session state'"

say "A. A whole night, replayed against the LIVE service"
run "${REPO_ROOT}/scripts/replay_night.py ${NIGHT} --base ${BASE}"

say "B. The rule engine: English in, a condition tree out"
run "jq -r '.deliveries[] | select(.event.type==\"RULES_UPDATE\") | .event.rules.rules[0].text' ${NIGHT}"
run "echo '--- and the tree the compiler produced for it ---'"
run "cd ${REPO_ROOT} && .venv/bin/python -c \"
import json
from nightwatch.compile.compiler import compile_ruleset
d = json.load(open('problem_set/Night_Watch_Night_0.json'))
rules = next(dv['event']['rules'] for dv in d['deliveries'] if dv['event']['type']=='RULES_UPDATE')
for r in compile_ruleset(rules).rules:
    print(json.dumps(r.to_dict(), indent=2))
\""

say "C. Out-of-order delivery: seq 4 arrives BEFORE seq 3"
echo "The night buffers seq 4, waits for seq 3, then replays both in order."
echo "Both answers are identical to the in-order run - that is the point."
run "cd ${REPO_ROOT} && .venv/bin/python scripts/demo_out_of_order.py ${NIGHT} --base ${BASE}"
echo "The same night, delivered in order, for comparison:"
run "cd ${REPO_ROOT} && .venv/bin/python scripts/demo_out_of_order.py ${NIGHT} --base ${BASE} --in-order"

say "D. Idempotency: the same event, sent twice"
echo "First we open a night of our own and take it up to seq 5."
run "cd ${REPO_ROOT} && .venv/bin/python scripts/demo_primed_session.py ${NIGHT} --base ${BASE} --session ${SESSION}"
post "seq 6, TRANSFER (first time)" "$(own 6 '.event')"
post "seq 6, TRANSFER (AGAIN - the duplicate)" "$(own 6 '.event')"
echo "The second answer is the STORED response, byte for byte."
echo "And the balance moved only once."

say "E. A duplicate whose received_at differs - still a duplicate"
echo "received_at is the bank's arrival time. It has no order and no rule uses it,"
echo "so a redelivery with a different received_at is the SAME event."
DUP="$(own 6 '.event' | jq -c '. + {"received_at":"2026-12-10T23:59:59+06:00"}')"
post "seq 6 again, with a different received_at" "$DUP"

say "F. The error precedence, in one line each"
echo "The codes are tried in a fixed order and the FIRST one that applies is the answer."
post "malformed JSON" '{"session_id":'
post "unknown session" "$(own 2 '.event' | jq -c '. + {"session_id":"no-such-session"}')"
post "wrong payload for a seq we already answered" "$(own 6 '.event' | jq -c '. + {"amount": 999999}')"

say "G. The gap timeout: a missing seq is skipped, and a late copy is stale"
run "cd ${REPO_ROOT} && .venv/bin/python scripts/demo_stale_seq.py ${NIGHT} --base ${BASE}"

say "That is the whole service: two endpoints, and a rule engine that reads English."
printf '\033[1;36m%s\033[0m\n' "Live URL: ${BASE}"
printf '\033[1;36m%s\033[0m\n' "Repository: https://github.com/DiprajMitra/Night_Watch"
