#!/usr/bin/env bash
# Build and start the Music Catalog stack.
# Usage: bin/start.sh [dev|prod]
set -euo pipefail

cd "$(dirname "$0")/.."

MODE="${1:-dev}"
case "$MODE" in
  dev|prod) ;;
  *)
    echo "usage: $0 [dev|prod]" >&2
    exit 2
    ;;
esac

COMPOSE_FILE="compose.$MODE.yml"
if [[ ! -f "$COMPOSE_FILE" ]]; then
  echo "missing $COMPOSE_FILE (created in Phase 0)" >&2
  exit 1
fi

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
else
  echo "warning: .env not found, using defaults from $COMPOSE_FILE" >&2
fi

export PUID="${PUID:-$(id -u)}"
export PGID="${PGID:-$(id -g)}"

APP_PORT="${APP_PORT:-8000}"
APP_URL="http://127.0.0.1:$APP_PORT"

docker compose -f "$COMPOSE_FILE" up -d --build
docker compose -f "$COMPOSE_FILE" ps

echo "waiting for $APP_URL/health"
for _ in $(seq 1 30); do
  if curl -fsS "$APP_URL/health" >/dev/null 2>&1; then
    echo "healthy: $APP_URL"
    exit 0
  fi
  sleep 1
done

echo "app did not become healthy in 30s" >&2
docker compose -f "$COMPOSE_FILE" logs --tail=30 app >&2 || true
echo "check: bin/maintenance.sh logs" >&2
exit 1
