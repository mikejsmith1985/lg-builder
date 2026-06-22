#!/usr/bin/env bash
# Deploy the combined DBAI app to Azure Container Apps (serverless Consumption, scale-to-zero).
#
# Prerequisites (you run these — they are interactive):
#   docker login          # Docker Hub
#   az login              # Azure
#
# Then:  DOCKERHUB_USER=yourname ./deploy/aca/deploy.sh
#
# Design notes:
#   - One container (nginx + API + runner) behind one external ingress on port 3000.
#   - Scales to zero when idle (min replicas 0) and never beyond one replica (max 1) => ~$0 idle.
#   - Only SHARED infra credentials from team.env are injected as secrets. The per-user AI
#     provider key is intentionally NOT injected — each user enters their own in the console.

set -euo pipefail

# ── Configuration (override via environment) ─────────────────────────────────
DOCKERHUB_USER="${DOCKERHUB_USER:?Set DOCKERHUB_USER to your Docker Hub username}"
IMAGE="${IMAGE:-${DOCKERHUB_USER}/dbai-admin:latest}"
RESOURCE_GROUP="${RESOURCE_GROUP:-dbai-poc-rg}"
LOCATION="${LOCATION:-eastus}"
ENVIRONMENT="${ENVIRONMENT:-dbai-poc-env}"
APP_NAME="${APP_NAME:-dbai-poc}"
ENV_FILE="${ENV_FILE:-team.env}"
# Ingress target port the app's nginx listens on (verified from deploy/aca/nginx.conf).
TARGET_PORT=3000
# Test-runner ACA Job (point-to-any-repo): one ephemeral container per member run that clones a
# repo, runs its tests under a hard timeout, and POSTs the outcome back. Referenced BY NAME only.
JOB_NAME="${JOB_NAME:-dbai-test-runner}"
JOB_RUNNER_IMAGE="${JOB_RUNNER_IMAGE:-${DOCKERHUB_USER}/dbai-test-runner:latest}"
JOB_RUN_TIMEOUT="${JOB_RUN_TIMEOUT:-600}"

# ── 1. Build and push the image (run from the repository root) ────────────────
echo "==> Building $IMAGE"
docker build -f deploy/aca/Dockerfile -t "$IMAGE" .
echo "==> Pushing $IMAGE"
docker push "$IMAGE"

# ── 2. Azure CLI prerequisites ────────────────────────────────────────────────
echo "==> Ensuring Azure CLI containerapp extension and providers"
az extension add --name containerapp --upgrade --yes
az provider register --namespace Microsoft.App --wait
az provider register --namespace Microsoft.OperationalInsights --wait

# ── 3. Resource group + Container Apps environment ────────────────────────────
echo "==> Creating resource group and Container Apps environment"
az group create --name "$RESOURCE_GROUP" --location "$LOCATION" --output none
az containerapp env create \
  --name "$ENVIRONMENT" \
  --resource-group "$RESOURCE_GROUP" \
  --location "$LOCATION" \
  --output none

# ── 4. Turn team.env into ACA secrets + matching env-var references ───────────
# Secret names must be lowercase letters, digits, and dashes; env-var names keep their
# original UPPER_SNAKE_CASE so the runner reads them as it expects.
echo "==> Translating $ENV_FILE infra credentials into Container App secrets"
declare -a SECRET_ARGS=()
declare -a ENVVAR_ARGS=()
while IFS='=' read -r raw_key raw_value; do
  [[ -z "$raw_key" || "$raw_key" == \#* ]] && continue
  [[ -z "$raw_value" ]] && continue
  secret_name="$(echo "$raw_key" | tr '[:upper:]_' '[:lower:]-')"
  SECRET_ARGS+=("${secret_name}=${raw_value}")
  ENVVAR_ARGS+=("${raw_key}=secretref:${secret_name}")
done < <(grep -E '^[A-Za-z_]+=' "$ENV_FILE")

# ── 5. Create the Container App (external ingress, min sizing, scale-to-zero) ──
echo "==> Creating Container App $APP_NAME"
az containerapp create \
  --name "$APP_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --environment "$ENVIRONMENT" \
  --image "$IMAGE" \
  --target-port "$TARGET_PORT" \
  --ingress external \
  --cpu 0.25 --memory 0.5Gi \
  --min-replicas 0 --max-replicas 1 \
  --secrets "${SECRET_ARGS[@]}" \
  --env-vars "${ENVVAR_ARGS[@]}" \
  --output none

# ── 6. Re-assert the scale profile (idempotent guard for min=0/max=1) ─────────
echo "==> Enforcing scale 0..1"
az containerapp update \
  --name "$APP_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --min-replicas 0 --max-replicas 1 \
  --output none

# ── 7. Test-runner ACA Job (point-to-any-repo) ────────────────────────────────
# Manual trigger so the app starts one execution per run via `az containerapp job start`. Each
# execution is its own throwaway container (replica-timeout = hard run bound; retry 0 so a failure
# is final and surfaces as 'aborted'; cpu/memory ceiling per FR-009). The global concurrency cap
# (~5) is enforced app-side by repo_test_executor (AtCapacityError + runner queue), so parallelism
# here is 1 replica per execution.
#
# EGRESS (FR-012a): locking egress to provider + callback + PyPI/npm requires a VNet-integrated
# Container Apps environment + NSG rules — an ops step deferred here. Primary isolation today is the
# per-run ephemeral non-root container + the hard timeout. Document before exposing externally.
echo "==> Building $JOB_RUNNER_IMAGE"
docker build -f deploy/aca/job-runner/Dockerfile -t "$JOB_RUNNER_IMAGE" deploy/aca/job-runner
echo "==> Pushing $JOB_RUNNER_IMAGE"
docker push "$JOB_RUNNER_IMAGE"
echo "==> Creating/updating ACA Job $JOB_NAME"
az containerapp job create \
  --name "$JOB_NAME" \
  --resource-group "$RESOURCE_GROUP" \
  --environment "$ENVIRONMENT" \
  --trigger-type Manual \
  --replica-timeout "$JOB_RUN_TIMEOUT" \
  --replica-retry-limit 0 \
  --parallelism 1 \
  --replica-completion-count 1 \
  --image "$JOB_RUNNER_IMAGE" \
  --cpu 1.0 --memory 2.0Gi \
  --output none 2>/dev/null \
  || az containerapp job update \
       --name "$JOB_NAME" \
       --resource-group "$RESOURCE_GROUP" \
       --replica-timeout "$JOB_RUN_TIMEOUT" \
       --image "$JOB_RUNNER_IMAGE" \
       --cpu 1.0 --memory 2.0Gi \
       --output none

# ── 8. Print the public URL ───────────────────────────────────────────────────
APP_FQDN="$(az containerapp show --name "$APP_NAME" --resource-group "$RESOURCE_GROUP" \
  --query properties.configuration.ingress.fqdn -o tsv)"
echo ""
echo "Deployed. Open: https://${APP_FQDN}"
echo "First hit after idle cold-starts in ~10-30s; it scales back to zero when unused."
echo "Test-runner job '${JOB_NAME}' ready (started per member run via 'az containerapp job start')."
