#!/usr/bin/env bash
# Rebuild and restart the full DBAI local stack.
# Called by the Forge Terminal "DBAI Local" command card — the card never changes,
# this script does.  Edit here to add services, change the browser URL, etc.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

echo "==> Building all services (no cache)..."
docker compose build --no-cache

echo "==> Starting stack..."
docker compose up -d --force-recreate --remove-orphans

echo "==> Service status:"
docker compose ps

echo "==> Waiting for admin console to be ready..."
sleep 8

echo "==> Opening browser..."
explorer.exe "http://localhost:3000" 2>/dev/null || \
  xdg-open "http://localhost:3000" 2>/dev/null || \
  echo "Open http://localhost:3000 in your browser."
