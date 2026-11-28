#!/usr/bin/env bash
# Stop the Music Catalog stack. Media and backups on the host are untouched.
# Usage: bin/stop.sh [dev|prod] [--clean]
set -euo pipefail

cd "$(dirname "$0")/.."

MODE=dev
CLEAN=false
for arg in "$@"; do
  case "$arg" in
    dev|prod) MODE="$arg" ;;
    --clean) CLEAN=true ;;
    *)
      echo "usage: $0 [dev|prod] [--clean]" >&2
      exit 2
      ;;
  esac
done

COMPOSE_FILE="compose.$MODE.yml"
if [[ ! -f "$COMPOSE_FILE" ]]; then
  echo "missing $COMPOSE_FILE (created in Phase 0)" >&2
  exit 1
fi

if $CLEAN; then
  docker compose -f "$COMPOSE_FILE" down --remove-orphans --rmi local
else
  docker compose -f "$COMPOSE_FILE" down --remove-orphans
fi
