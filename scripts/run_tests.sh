#!/usr/bin/env bash
# Full local check: lint, unit + integration tests, and (if the service is up)
# the Night 0 replay.
set -euo pipefail

cd "$(dirname "$0")/.."

echo "== ruff =="
ruff check .

echo
echo "== pytest =="
pytest -q

echo
echo "== night 0 replay (skipped if the service is not running) =="
if curl -fsS --max-time 3 http://127.0.0.1:8000/health >/dev/null 2>&1; then
    python scripts/replay_night.py
else
    echo "service not running on :8000 - start it with 'uvicorn nightwatch.main:app --port 8000'"
fi
