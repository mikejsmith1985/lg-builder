#!/usr/bin/env bash
# Stop the Azure Container App without deleting any resources.
# Resources are preserved — run deploy-azure.sh to resume.
set -euo pipefail

APP_NAME="${APP_NAME:-dbai-poc}"
RESOURCE_GROUP="${RESOURCE_GROUP:-dbai-poc-rg}"

az containerapp stop --name "$APP_NAME" --resource-group "$RESOURCE_GROUP"
echo "ACA stopped — resources preserved. Run deploy-azure.sh to resume."
