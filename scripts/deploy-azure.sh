#!/usr/bin/env bash
# Build, push, and redeploy the DBAI admin image to Azure Container Apps.
# Called by the Forge Terminal "DBAI -> Azure" command card — the card never changes,
# this script does.  Edit DOCKERHUB_USER, APP_NAME, or RESOURCE_GROUP here.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

DOCKERHUB_USER="${DOCKERHUB_USER:-mikejsmith993}"
IMAGE="${IMAGE:-${DOCKERHUB_USER}/dbai-admin:latest}"
APP_NAME="${APP_NAME:-dbai-poc}"
RESOURCE_GROUP="${RESOURCE_GROUP:-dbai-poc-rg}"

echo "==> Building $IMAGE"
docker build -f deploy/aca/Dockerfile -t "$IMAGE" .

echo "==> Pushing $IMAGE"
docker push "$IMAGE"

echo "==> Updating Container App $APP_NAME"
az containerapp update \
  --name "$APP_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --image "$IMAGE" \
  --output table

echo ""
APP_FQDN="$(az containerapp show \
  --name "$APP_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --query properties.configuration.ingress.fqdn -o tsv 2>/dev/null || echo '<check Azure portal>')"
echo "Live at: https://${APP_FQDN}"
