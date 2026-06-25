#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# DBAI POC — fast redeploy of the admin-console image to the live Container App.
#
# WHY this exists (and why the old inline command card was broken):
#   The previous card pushed and deployed the SAME image string every run
#   (`mikejsmith993/dbai-admin:latest`). `az containerapp update --image <X>` is a
#   no-op when X already equals the running image, so ACA never created a new
#   revision and never re-pulled the freshly-pushed `:latest`. The push looked
#   successful but the container stayed frozen on an old digest → "old UI served".
#
#   This script tags every build with a UNIQUE, IMMUTABLE tag, so the image string
#   changes on every run. That guarantees a new ACA revision and a fresh pull.
#
# The Forge command card stays STATIC and just calls this script:
#   bash -c "cd /mnt/c/ProjectsWin/DBAI && bash scripts/redeploy.sh"
#
# Prerequisites (one-time per terminal session):  docker login   &&   az login
#
# Optional env overrides:
#   DOCKERHUB_USER  Docker Hub account that owns the image (default: mikejsmith993)
#   APP_NAME        Container App name           (default: dbai-poc)
#   RESOURCE_GROUP  Azure resource group         (default: dbai-poc-rg)
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "$REPO_ROOT"

DOCKERHUB_USER="${DOCKERHUB_USER:-mikejsmith993}"
APP_NAME="${APP_NAME:-dbai-poc}"
RESOURCE_GROUP="${RESOURCE_GROUP:-dbai-poc-rg}"

IMAGE_REPO="${DOCKERHUB_USER}/dbai-admin"
# Unique per run: short commit + UTC timestamp. The timestamp guarantees uniqueness
# even when the working tree is dirty or HEAD hasn't moved, so the ACA update is
# never a no-op.
GIT_SHA="$(git rev-parse --short HEAD 2>/dev/null || echo nogit)"
BUILD_TAG="${GIT_SHA}-$(date -u +%Y%m%d%H%M%S)"
IMAGE="${IMAGE_REPO}:${BUILD_TAG}"

echo "════════════════════════════════════════════════════════"
echo "  DBAI redeploy"
echo "  Image:  ${IMAGE}"
echo "  App:    ${APP_NAME}  (rg: ${RESOURCE_GROUP})"
echo "════════════════════════════════════════════════════════"

# Fail fast with a clear message instead of a cryptic docker/az error mid-run.
docker info  >/dev/null 2>&1 || { echo "ERROR: Docker is not running / not logged in. Run: docker login"; exit 1; }
az account show >/dev/null 2>&1 || { echo "ERROR: Not logged in to Azure. Run: az login"; exit 1; }

echo "==> Building ${IMAGE}"
docker build -f deploy/aca/Dockerfile -t "$IMAGE" .

echo "==> Pushing ${IMAGE}"
docker push "$IMAGE"

echo "==> Updating ${APP_NAME} to ${IMAGE} (unique tag → new revision → fresh pull)"
az containerapp update \
  --name "$APP_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --image "$IMAGE" \
  --output table

# ── Verify the new revision is actually live and healthy (Article X: prove it) ──
# `az containerapp update` returns BEFORE traffic shifts to the new revision, so a curl right after
# can hit the OLD revision and report a stale bundle (a misleading false-negative). Wait until the
# newest revision is both Healthy AND taking 100% of traffic before curling.
FQDN="$(az containerapp show -n "$APP_NAME" -g "$RESOURCE_GROUP" \
  --query properties.configuration.ingress.fqdn -o tsv)"
echo ""
echo "==> Waiting for the new revision to take traffic (cold start can take ~10-30s)"
for _attempt in $(seq 1 30); do
  read -r LIVE_REV TRAFFIC HEALTH < <(az containerapp revision list -n "$APP_NAME" -g "$RESOURCE_GROUP" \
    --query "sort_by([?properties.trafficWeight>\`0\`],&properties.createdTime)[-1].[name,properties.trafficWeight,properties.healthState]" \
    -o tsv 2>/dev/null)
  if [ "${TRAFFIC:-0}" = "100" ] && [ "${HEALTH:-}" = "Healthy" ]; then break; fi
  sleep 3
done
echo "    serving revision: ${LIVE_REV:-?}  traffic: ${TRAFFIC:-?}%  health: ${HEALTH:-?}"

echo "==> Verifying https://${FQDN}"
HTTP_CODE="$(curl -s -o /dev/null -w '%{http_code}' "https://${FQDN}/" || echo 000)"
BUNDLE="$(curl -s "https://${FQDN}/" | grep -oE 'index-[A-Za-z0-9_-]+\.js' | head -1 || true)"
echo "    HTTP ${HTTP_CODE}   bundle: ${BUNDLE:-<none>}"

echo ""
echo "Deployed ${IMAGE}"
echo "Live:    https://${FQDN}"
