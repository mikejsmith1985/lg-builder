#!/usr/bin/env bash
# Deploy the Hello World POC service to Azure Container Apps.
#
# Creates or updates:
#   1. An Azure Application Insights resource (dbai-hello-world-insights)
#   2. A Container App (dbai-hello-world) serving the FastAPI hello-world app
#
# The App Insights app_id printed at the end goes into the admin console
# under Settings → Production Workflow → Azure App Insights App ID.
# The API key must be injected via Forge Vault as AZURE_APP_INSIGHTS_API_KEY.
#
# Prerequisites (run interactively before this script):
#   docker login
#   az login
#
# Usage:
#   DOCKERHUB_USER=mikejsmith993 ./deploy/aca/deploy-hello-world.sh
#   DOCKERHUB_USER=mikejsmith993 INTRODUCE_BUG=true ./deploy/aca/deploy-hello-world.sh

set -euo pipefail

DOCKERHUB_USER="${DOCKERHUB_USER:?Set DOCKERHUB_USER}"
INTRODUCE_BUG="${INTRODUCE_BUG:-false}"

IMAGE="${IMAGE:-${DOCKERHUB_USER}/dbai-hello-world:latest}"
RESOURCE_GROUP="${RESOURCE_GROUP:-dbai-poc-rg}"
LOCATION="${LOCATION:-eastus}"
ENVIRONMENT="${ENVIRONMENT:-dbai-poc-env}"
APP_NAME="${APP_NAME:-dbai-hello-world}"
INSIGHTS_NAME="${INSIGHTS_NAME:-dbai-hello-world-insights}"

# ── 1. Build and push ────────────────────────────────────────────────────────
echo "==> Building $IMAGE"
docker build -f hello-world-app/Dockerfile -t "$IMAGE" hello-world-app/
echo "==> Pushing $IMAGE"
docker push "$IMAGE"

# ── 2. Azure CLI prerequisites ───────────────────────────────────────────────
az extension add --name containerapp --upgrade --yes 2>/dev/null || true
az provider register --namespace Microsoft.App --wait
az provider register --namespace Microsoft.Insights --wait

# ── 3. Resource group must exist (created by main deploy.sh) ────────────────
az group create --name "$RESOURCE_GROUP" --location "$LOCATION" --output none 2>/dev/null || true

# ── 4. Create Application Insights resource ──────────────────────────────────
echo "==> Creating Application Insights resource $INSIGHTS_NAME"
az monitor app-insights component create \
  --app "$INSIGHTS_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --location "$LOCATION" \
  --kind web \
  --output none 2>/dev/null || echo "    (already exists — skipping)"

# Retrieve the connection string and app ID.
APPINSIGHTS_CONNECTION_STRING="$(az monitor app-insights component show \
  --app "$INSIGHTS_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --query connectionString -o tsv)"

APPINSIGHTS_APP_ID="$(az monitor app-insights component show \
  --app "$INSIGHTS_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --query appId -o tsv)"

echo "    App Insights app_id: $APPINSIGHTS_APP_ID"

# ── 5. Create or update the Container App ───────────────────────────────────
echo "==> Deploying Container App $APP_NAME (INTRODUCE_BUG=$INTRODUCE_BUG)"
if az containerapp show --name "$APP_NAME" --resource-group "$RESOURCE_GROUP" &>/dev/null; then
  # App exists — update image and env vars (this is how bug/fix deploys work).
  az containerapp update \
    --name "$APP_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --image "$IMAGE" \
    --set-env-vars \
      "INTRODUCE_BUG=${INTRODUCE_BUG}" \
      "APPLICATIONINSIGHTS_CONNECTION_STRING=${APPINSIGHTS_CONNECTION_STRING}" \
    --output none
  echo "    Updated existing Container App."
else
  # First deploy — create the app.
  az containerapp create \
    --name "$APP_NAME" \
    --resource-group "$RESOURCE_GROUP" \
    --environment "$ENVIRONMENT" \
    --image "$IMAGE" \
    --target-port 8080 \
    --ingress external \
    --cpu 0.25 --memory 0.5Gi \
    --min-replicas 0 --max-replicas 1 \
    --env-vars \
      "INTRODUCE_BUG=${INTRODUCE_BUG}" \
      "APPLICATIONINSIGHTS_CONNECTION_STRING=${APPINSIGHTS_CONNECTION_STRING}" \
    --output none
  echo "    Created new Container App."
fi

# ── 6. Print configuration values ───────────────────────────────────────────
APP_FQDN="$(az containerapp show \
  --name "$APP_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --query properties.configuration.ingress.fqdn -o tsv)"

echo ""
echo "════════════════════════════════════════════════════════"
echo "  Hello World service deployed."
echo ""
echo "  URL:       https://${APP_FQDN}/hello"
echo "  Bug flag:  INTRODUCE_BUG=${INTRODUCE_BUG}"
echo ""
echo "  Configure these in the admin console:"
echo "  ┌──────────────────────────────────────────────────────"
echo "  │ Settings → Production Workflow"
echo "  │   Monitoring provider: azure_app_insights"
echo "  │   App Insights App ID: ${APPINSIGHTS_APP_ID}"
echo "  │"
echo "  │ Forge Vault → inject secret:"
echo "  │   AZURE_APP_INSIGHTS_API_KEY = <create API key below>"
echo "  └──────────────────────────────────────────────────────"
echo ""
echo "  Create an API key:"
echo "  az monitor app-insights api-key create \\"
echo "    --app ${INSIGHTS_NAME} \\"
echo "    --resource-group ${RESOURCE_GROUP} \\"
echo "    --api-key dbai-monitoring-key \\"
echo "    --read-properties ReadTelemetry \\"
echo "    --query apiKey -o tsv"
echo "════════════════════════════════════════════════════════"
