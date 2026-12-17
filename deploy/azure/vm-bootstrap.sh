#!/usr/bin/env bash
# Runs ON the Azure VM to build and start the full 3-region LumiGrid stack + Caddy HTTPS.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/lumigrid}"
DOMAIN="${1:-${DOMAIN:-}}"

if [[ -z "$DOMAIN" ]]; then
  echo "Usage: $0 <domain>" >&2
  exit 1
fi

echo "==> Waiting for cloud-init to finish..."
if command -v cloud-init >/dev/null 2>&1; then
  cloud-init status --wait >/dev/null || true
fi

echo "==> Verifying Docker and Compose..."
for _ in $(seq 1 30); do
  if sudo docker info >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
sudo docker info >/dev/null
sudo docker compose version

cd "$APP_DIR"

echo "==> Preparing $APP_DIR/.env..."
if [[ ! -f .env ]]; then
  cp .env.example .env
fi

# Ensure DOMAIN is set to the target custom domain
if grep -q '^DOMAIN=' .env; then
  sed -i "s|^DOMAIN=.*|DOMAIN=${DOMAIN}|" .env
else
  printf '\n# Public custom domain for Caddy HTTPS\nDOMAIN=%s\n' "$DOMAIN" >> .env
fi

# Generate a strong random JWT_SECRET if still using the default dev placeholder
CURRENT_JWT="$(grep -E '^JWT_SECRET=' .env | head -n1 | cut -d= -f2- || true)"
if [[ -z "$CURRENT_JWT" || "$CURRENT_JWT" == *"dev-secret"* ]]; then
  NEW_JWT="$(openssl rand -hex 32)"
  if grep -q '^JWT_SECRET=' .env; then
    sed -i "s|^JWT_SECRET=.*|JWT_SECRET=${NEW_JWT}|" .env
  else
    printf 'JWT_SECRET=%s\n' "$NEW_JWT" >> .env
  fi
fi
chmod 600 .env

echo "==> Building shared LumiGrid application image (lumigrid-app:latest)..."
sudo docker build -t lumigrid-app:latest .

echo "==> Pulling database, Kafka, and Caddy images..."
sudo docker compose -f compose.yaml -f deploy/azure/compose.azure.yaml pull --ignore-buildable

echo "==> Starting full 3-region LumiGrid stack + Caddy reverse proxy..."
sudo docker compose -f compose.yaml -f deploy/azure/compose.azure.yaml up -d --no-build --remove-orphans

echo "==> Waiting for Global API health (first boot initializes 17 DBs + 3 Kafkas; usually 2-4 min)..."
MAX_WAIT=360
ELAPSED=0
while (( ELAPSED < MAX_WAIT )); do
  if curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
    echo "==> Global API is healthy!"
    curl -fsS http://127.0.0.1:8000/api/health
    echo
    break
  fi
  RUNNING="$(sudo docker compose -f compose.yaml -f deploy/azure/compose.azure.yaml ps --status running -q | wc -l)"
  echo "    [${ELAPSED}s/${MAX_WAIT}s] ${RUNNING} containers running; waiting for Global API..."
  sleep 15
  ELAPSED=$((ELAPSED + 15))
done

if ! curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
  echo "ERROR: Global API did not become healthy within ${MAX_WAIT}s." >&2
  sudo docker compose -f compose.yaml -f deploy/azure/compose.azure.yaml ps
  exit 1
fi

echo "==> Stack summary:"
sudo docker compose -f compose.yaml -f deploy/azure/compose.azure.yaml ps --format "table {{.Name}}\t{{.Status}}"
