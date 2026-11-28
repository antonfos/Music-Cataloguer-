#!/usr/bin/env bash
# Maintenance tasks for the Music Catalog stack.
# Usage: bin/maintenance.sh <status|health|logs|shell|test|backup|restore|prune>
set -euo pipefail

cd "$(dirname "$0")/.."

COMPOSE_FILE="${COMPOSE_FILE:-compose.dev.yml}"
BACKUP_DIR="${BACKUP_DIR:-backups}"
MONGO_TOOLS_IMAGE="${MONGO_TOOLS_IMAGE:-mongo:8}"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

export PUID="${PUID:-$(id -u)}"
export PGID="${PGID:-$(id -g)}"

MONGO_URI="${MONGODB_URI:-mongodb://localhost:27017}"
APP_URL="http://127.0.0.1:${APP_PORT:-8000}"

usage() {
  cat <<'EOF'
usage: bin/maintenance.sh <command>

commands:
  status              container state
  health              app and MongoDB health
  logs [service]      follow logs (default: app)
  shell [service]     shell in a running container (default: app)
  test                run pytest in the dev image
  backup              mongodump to backups/
  restore <file>      mongorestore an archive (asks for confirmation)
  prune               remove dangling images

environment:
  COMPOSE_FILE        compose file, default compose.dev.yml
  BACKUP_DIR          backup folder, default backups
  MONGO_TOOLS_IMAGE   fallback tools image, default mongo:8
EOF
}

compose() {
  docker compose -f "$COMPOSE_FILE" "$@"
}

# Containerised Mongo tools reach a host Mongo over host networking.
host_uri() {
  echo "${MONGO_URI//host.docker.internal/127.0.0.1}"
}

backup() {
  mkdir -p "$BACKUP_DIR"
  local dir name uri
  dir="$(cd "$BACKUP_DIR" && pwd)"
  name="music_catalog-$(date +%Y%m%d-%H%M%S).archive.gz"
  uri="$(host_uri)"

  if command -v mongodump >/dev/null 2>&1; then
    mongodump --uri="$uri" --archive="$dir/$name" --gzip
  else
    docker run --rm --network host -v "$dir:/backup" "$MONGO_TOOLS_IMAGE" \
      mongodump --uri="$uri" --archive="/backup/$name" --gzip
  fi

  echo "backup written to $dir/$name"
}

restore() {
  local file="${1:-}"
  if [[ -z "$file" || ! -f "$file" ]]; then
    echo "usage: $0 restore <archive.gz>" >&2
    exit 2
  fi

  read -r -p "Restore $file into $MONGO_URI (drops existing data)? [y/N] " answer
  case "$answer" in
    y|Y) ;;
    *)
      echo "aborted"
      exit 1
      ;;
  esac

  local dir base uri
  dir="$(cd "$(dirname "$file")" && pwd)"
  base="$(basename "$file")"
  uri="$(host_uri)"

  if command -v mongorestore >/dev/null 2>&1; then
    mongorestore --uri="$uri" --archive="$file" --gzip --drop
  else
    docker run --rm --network host -v "$dir:/backup" "$MONGO_TOOLS_IMAGE" \
      mongorestore --uri="$uri" --archive="/backup/$base" --gzip --drop
  fi
}

command="${1:-}"
shift || true

case "$command" in
  status)
    compose ps
    ;;
  health)
    curl -fsS "$APP_URL/health"
    echo
    ;;
  logs)
    compose logs -f "${@:-app}"
    ;;
  shell)
    compose exec "${1:-app}" sh
    ;;
  test)
    compose run --rm app pytest -q
    ;;
  backup)
    backup
    ;;
  restore)
    restore "${1:-}"
    ;;
  prune)
    docker image prune -f
    ;;
  *)
    usage
    exit 2
    ;;
esac
