#!/usr/bin/env bash
# Keep the Night Watch service awake on a free Render service.
#
# WHY THIS EXISTS
# ---------------
# Render's free web services spin down after 15 minutes without inbound traffic,
# and take ~1 minute to start again. A spin-down destroys the service's in-memory
# session state (balances, hold reservations, freezes, event history), and the
# cold start exceeds the grader's 8-second per-request budget.
#
# Render's spin-down is driven purely by inbound traffic, and an external HTTP
# request counts. So a keep-alive ping every few minutes holds the service
# resident for the whole 48-hour evaluation window.
#
# WHERE TO RUN IT
# ---------------
# Anywhere that can reach the public URL and run a cron job:
#   - a free cloud cron service (cron-job.org, Koyeb cron, GitHub Actions
#     schedule, a second free Render cron service -- note free Render web
#     services cannot run cron jobs, so use a separate service or an external
#     scheduler), or
#   - a laptop / Raspberry Pi that is on and online for the whole window.
#
# It MUST NOT run on the Render service itself - a sleeping service cannot ping
# itself awake, and a cold start takes a minute regardless.
#
# USAGE
#   ./scripts/keepalive.sh https://your-service.onrender.com
#
# Or as a crontab entry (every 5 minutes):
#   */5 * * * * /home/artim/Projects/Ruet_Project/scripts/keepalive.sh https://your-service.onrender.com >> /tmp/nightwatch-keepalive.log 2>&1
#
# Every 5 minutes is deliberately far below Render's 15-minute idle threshold,
# so a single missed run (a brief network blip, a suspended laptop) does not
# cause a spin-down.
set -uo pipefail

BASE="${1:-${NIGHTWATCH_URL:-}}"
if [ -z "$BASE" ]; then
    echo "usage: $0 <base-url>   (or set NIGHTWATCH_URL)" >&2
    exit 2
fi

# Normalise: strip a trailing slash so "${BASE}/health" is always well-formed.
BASE="${BASE%/}"

# A generous timeout. If the service is waking up, this may take ~60s. The
# timeout only bounds how long WE wait, not how long Render takes to boot.
TIMEOUT="${KEEPALIVE_TIMEOUT:-90}"

# Ask for a cheap endpoint. /health must not depend on session state, so it is
# the correct probe: it does not create a session and does not mutate anything.
HTTP_CODE="$(curl -s -o /dev/null -w '%{http_code}' \
    --max-time "$TIMEOUT" \
    --retry 2 --retry-delay 3 --retry-connrefused \
    "${BASE}/health" 2>/dev/null)" || HTTP_CODE="000"

if [ "$HTTP_CODE" = "200" ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) ok ${BASE} (${HTTP_CODE})"
    exit 0
fi

# A non-200 here is worth knowing about but is not a reason to spam the service.
# The next run is 5 minutes away.
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) WARN ${BASE} returned '${HTTP_CODE}'" >&2
exit 1
