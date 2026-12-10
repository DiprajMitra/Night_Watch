#!/usr/bin/env bash
# Build, run and expose the Night Watch service on this machine.
#
# Idempotent: safe to re-run. Intended to be run ON the VM.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

: "${DOMAIN:?set DOMAIN to the public hostname, e.g. nightwatch.example.com}"
: "${INSTALL_DIR:=/opt/nightwatch}"
: "${APP_PORT:=8000}"

echo "==> Building image"
docker build -t nightwatch:latest .

echo "==> Writing runtime config"
install -d -m 0755 "$INSTALL_DIR"
cat > "$INSTALL_DIR/docker-compose.yml" <<YAML
services:
  nightwatch:
    image: nightwatch:latest
    container_name: nightwatch
    restart: always
    ports:
      - "127.0.0.1:${APP_PORT}:8000"
    environment:
      - NIGHTWATCH_ENV=production
      - NIGHTWATCH_WORKERS=1
      - NIGHTWATCH_SESSION_TTL_SECONDS=172800
      - NIGHTWATCH_MAX_BODY_BYTES=262144
      - NIGHTWATCH_MAX_CONCURRENT_REQUESTS=64
      - NIGHTWATCH_RATE_LIMIT_PER_MINUTE=120
      - NIGHTWATCH_MAX_SESSIONS=500
      - NIGHTWATCH_MAX_RULE_DEPTH=20
      - NIGHTWATCH_LOG_LEVEL=INFO
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=4).status==200 else 1)"]
      interval: 30s
      timeout: 5s
      retries: 3
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"
YAML

echo "==> Starting container"
cd "$INSTALL_DIR"
docker compose up -d --force-recreate

echo "==> Waiting for /health"
for _ in $(seq 1 30); do
    if curl -fsS --max-time 3 "http://127.0.0.1:${APP_PORT}/health" >/dev/null 2>&1; then
        echo "    healthy"
        break
    fi
    sleep 1
done

if ! curl -fsS --max-time 3 "http://127.0.0.1:${APP_PORT}/health" >/dev/null 2>&1; then
    echo "!! service did not become healthy" >&2
    docker compose logs --tail 50 >&2
    exit 1
fi

if command -v caddy >/dev/null 2>&1; then
    echo "==> Installing Caddy config for ${DOMAIN}"
    sed "s/nightwatch.example.com/${DOMAIN}/g" \
        "$REPO_ROOT/deploy/caddy/Caddyfile" | sudo tee /etc/caddy/Caddyfile >/dev/null
    sudo systemctl reload caddy || sudo systemctl restart caddy
else
    echo "!! Caddy is not installed - the public HTTPS URL will not work." >&2
    echo "   Install it with: sudo apt install -y caddy" >&2
fi

echo
echo "==> Done"
echo "    local:  http://127.0.0.1:${APP_PORT}/health"
echo "    public: https://${DOMAIN}/health"
echo
echo "    Verify the public URL and replay the practice night:"
echo "      ./scripts/smoke_test.sh https://${DOMAIN}"
