#!/usr/bin/env bash
# Verify a LIVE public URL: /health returns 200, and the whole practice night
# replays correctly against it.
#
#   ./scripts/smoke_test.sh https://nightwatch.example.com
set -euo pipefail

BASE="${1:-http://127.0.0.1:8000}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "==> GET ${BASE}/health"
STATUS="$(curl -s -o /tmp/nw_health.json -w '%{http_code}' --max-time 10 "${BASE}/health")"
cat /tmp/nw_health.json; echo
if [ "$STATUS" != "200" ]; then
    echo "!! /health returned ${STATUS}, expected 200" >&2
    exit 1
fi

echo
echo "==> Replaying Night 0 against ${BASE}"
python3 "$REPO_ROOT/scripts/replay_night.py" "$REPO_ROOT/problem_set/Night_Watch_Night_0.json" --base "$BASE"
