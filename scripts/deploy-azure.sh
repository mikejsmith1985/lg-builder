#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# DBAI POC — Full Azure deploy
#
# Deploys everything the team needs in one shot:
#   1. Main DBAI app  (admin console + LangGraph runners)
#   2. Hello World service  (the "built" app with App Insights telemetry)
#
# Reads ALL credentials and config from team.env — no manual admin console
# steps needed after the deploy.  startup_configure.py inside the container
# seeds the DB automatically on every cold start (including scale-to-zero).
#
# Prerequisites (one-time per terminal session):
#   docker login
#   az login
#
# Usage:
#   DOCKERHUB_USER=mikejsmith993 bash scripts/deploy-azure.sh
#   DOCKERHUB_USER=mikejsmith993 INTRODUCE_BUG=true bash scripts/deploy-azure.sh
#
# Optional env overrides:
#   ENV_FILE          path to team.env (default: team.env)
#   INTRODUCE_BUG     true|false — sets hello-world bug flag (default: false)
#   SKIP_HELLO_WORLD  true — deploy only the main DBAI app, skip hello-world
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

DOCKERHUB_USER="${DOCKERHUB_USER:?Set DOCKERHUB_USER to your Docker Hub username}"
ENV_FILE="${ENV_FILE:-${REPO_ROOT}/team.env}"
INTRODUCE_BUG="${INTRODUCE_BUG:-false}"
SKIP_HELLO_WORLD="${SKIP_HELLO_WORLD:-false}"

# ── Validate prerequisites ────────────────────────────────────────────────────

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: $ENV_FILE not found."
  echo "Copy team.env.example to team.env and fill in all values."
  exit 1
fi

if ! az account show &>/dev/null; then
  echo "ERROR: Not logged in to Azure. Run: az login"
  exit 1
fi

if ! docker info &>/dev/null; then
  echo "ERROR: Docker is not running or not logged in. Run: docker login"
  exit 1
fi

echo "════════════════════════════════════════════════════════"
echo "  DBAI POC — Full Azure Deploy"
echo "  User:         $DOCKERHUB_USER"
echo "  Config file:  $ENV_FILE"
echo "  Bug flag:     INTRODUCE_BUG=$INTRODUCE_BUG"
echo "════════════════════════════════════════════════════════"

# ── Step 1: Deploy main DBAI app ─────────────────────────────────────────────
echo ""
echo "==> [1/2] Deploying main DBAI app (admin console + runners)..."
cd "$REPO_ROOT"
DOCKERHUB_USER="$DOCKERHUB_USER" \
ENV_FILE="$ENV_FILE" \
  bash deploy/aca/deploy.sh

# ── Step 2: Deploy hello-world monitoring service ────────────────────────────
if [[ "$SKIP_HELLO_WORLD" == "true" ]]; then
  echo ""
  echo "==> [2/2] Skipping hello-world service (SKIP_HELLO_WORLD=true)."
else
  echo ""
  echo "==> [2/2] Deploying hello-world service with App Insights..."
  cd "$REPO_ROOT"
  DOCKERHUB_USER="$DOCKERHUB_USER" \
  INTRODUCE_BUG="$INTRODUCE_BUG" \
    bash deploy/aca/deploy-hello-world.sh
fi

# ── Summary ───────────────────────────────────────────────────────────────────
DBAI_FQDN="$(az containerapp show \
  --name dbai-poc \
  --resource-group dbai-poc-rg \
  --query properties.configuration.ingress.fqdn -o tsv 2>/dev/null || echo '<unknown>')"

HW_FQDN="$(az containerapp show \
  --name dbai-hello-world \
  --resource-group dbai-poc-rg \
  --query properties.configuration.ingress.fqdn -o tsv 2>/dev/null || echo '<unknown>')"

echo ""
echo "════════════════════════════════════════════════════════"
echo "  Deploy complete."
echo ""
echo "  Admin console:  https://${DBAI_FQDN}"
echo "  Hello World:    https://${HW_FQDN}/hello"
echo ""
echo "  The container auto-configures on first request:"
echo "    ✓ Jira → SBRO project"
echo "    ✓ SimHITL enabled (SLA 1 min / escalation 2 min)"
echo "    ✓ App Insights monitoring → dbai-hello-world"
echo "    ✓ AI provider → Anthropic (smithbros-claude-api-key)"
echo ""
echo "  To introduce the bug for the defect demo:"
echo "    INTRODUCE_BUG=true bash scripts/deploy-azure.sh"
echo ""
echo "  To fix the bug:"
echo "    INTRODUCE_BUG=false bash scripts/deploy-azure.sh"
echo "════════════════════════════════════════════════════════"
