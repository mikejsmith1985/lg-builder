#!/usr/bin/env bash
# Stop the local DBAI stack.  Named volumes (SQLite DB, checkpoints) are preserved.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

docker compose down
echo "DBAI stopped — volumes preserved."
