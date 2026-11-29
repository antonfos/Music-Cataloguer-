#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

docker run --rm \
  --user "$(id -u):$(id -g)" \
  -e HOME=/tmp \
  -v "$PWD":/work \
  -w /work \
  node:22-alpine \
  sh -c "npm install --no-audit --no-fund && ./node_modules/.bin/tailwindcss -i app/web/static/src/input.css -o app/web/static/app.css --minify"

echo "wrote app/web/static/app.css"
