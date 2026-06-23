#!/usr/bin/env bash
# Idempotent deploy of the combined DBAI app (+ the point-to-any-repo test-runner Job) to
# Azure Container Apps, using Azure Container Registry. Safe to run repeatedly: it creates
# resources the first time and updates them on every run after.
#
# Prerequisite you run (interactive): az login
#   Docker Hub is NOT required — images are built locally and pushed to ACR via `az acr login`
#   (token auth), which also sidesteps Docker Hub pull rate-limits.
#
# Usage:   ./deploy/aca/deploy.sh
# Common overrides (env):
#   RESOURCE_GROUP ACR_NAME APP_NAME JOB_NAME ENVIRONMENT LOCATION TAG REPO_TEST_MODE
#   REPO_TEST_MODE=aca (default) wires the real ACA-Job executor; REPO_TEST_MODE=sim runs the
#   in-process simulator (no Azure job execution — for demos / when the real executor isn't wired).

set -euo pipefail

# ── Configuration (override via environment) ─────────────────────────────────
RESOURCE_GROUP="${RESOURCE_GROUP:-dbai-poc-rg}"
LOCATION="${LOCATION:-eastus}"
ENVIRONMENT="${ENVIRONMENT:-dbai-poc-env}"
APP_NAME="${APP_NAME:-dbai-poc}"
ACR_NAME="${ACR_NAME:-dbaipocacr}"
JOB_NAME="${JOB_NAME:-dbai-test-runner}"
ENV_FILE="${ENV_FILE:-team.env}"
TARGET_PORT="${TARGET_PORT:-3000}"
TAG="${TAG:-$(git rev-parse --short HEAD)}"
JOB_RUN_TIMEOUT="${JOB_RUN_TIMEOUT:-600}"
# Execution mode for "point the pipeline at any repo":
#   aca = real ephemeral ACA-Job per run (needs the app's managed identity to start the job)
#   sim = in-process simulator (no real execution; results synthesized from the repo name)
REPO_TEST_MODE="${REPO_TEST_MODE:-aca}"

ACR_LOGIN_SERVER="${ACR_NAME}.azurecr.io"
APP_IMAGE="${ACR_LOGIN_SERVER}/dbai-admin:${TAG}"
JOB_IMAGE="${ACR_LOGIN_SERVER}/dbai-test-runner:latest"

# Quiet existence probe so every step is create-or-update (idempotent).
exists() { "$@" >/dev/null 2>&1; }

# ── 1. Azure CLI prerequisites ────────────────────────────────────────────────
echo "==> Ensuring containerapp extension + providers"
az extension add --name containerapp --upgrade --yes >/dev/null 2>&1 || true
az provider register --namespace Microsoft.App --wait >/dev/null 2>&1 || true
az provider register --namespace Microsoft.OperationalInsights --wait >/dev/null 2>&1 || true
az provider register --namespace Microsoft.Storage --wait >/dev/null 2>&1 || true  # apps /apps volume

# ── 2. Resource group + Container Apps environment (create if missing) ─────────
echo "==> Resource group + Container Apps environment"
az group create -n "$RESOURCE_GROUP" -l "$LOCATION" -o none
exists az containerapp env show -n "$ENVIRONMENT" -g "$RESOURCE_GROUP" \
  || az containerapp env create -n "$ENVIRONMENT" -g "$RESOURCE_GROUP" -l "$LOCATION" -o none

# ── 3. ACR (create if missing) + login ─────────────────────────────────────────
echo "==> Azure Container Registry $ACR_NAME"
exists az acr show -n "$ACR_NAME" -g "$RESOURCE_GROUP" \
  || az acr create -n "$ACR_NAME" -g "$RESOURCE_GROUP" --sku Basic --admin-enabled true -o none
az acr login -n "$ACR_NAME"

# ── 4. Build + push both images (local build → ACR; ACR Tasks not required) ────
echo "==> Building + pushing $APP_IMAGE"
docker build -f deploy/aca/Dockerfile -t "$APP_IMAGE" .
docker push "$APP_IMAGE"
echo "==> Building + pushing $JOB_IMAGE"
docker build -f deploy/aca/job-runner/Dockerfile -t "$JOB_IMAGE" deploy/aca/job-runner
docker push "$JOB_IMAGE"

ACR_USER="$(az acr credential show -n "$ACR_NAME" --query username -o tsv)"
ACR_PASS="$(az acr credential show -n "$ACR_NAME" --query 'passwords[0].value' -o tsv)"

# ── 5. Test-runner ACA Job (create or update) ─────────────────────────────────
# Manual trigger; one ephemeral container per run, time/resource-bounded; retry 0 so a failure is
# final and surfaces as 'aborted'. Referenced BY NAME (Article II). Egress lockdown (VNet/NSG) is a
# deferred ops step (see deploy/aca/job-runner).
echo "==> Test-runner Job $JOB_NAME"
if exists az containerapp job show -n "$JOB_NAME" -g "$RESOURCE_GROUP"; then
  az containerapp job update -n "$JOB_NAME" -g "$RESOURCE_GROUP" \
    --image "$JOB_IMAGE" --replica-timeout "$JOB_RUN_TIMEOUT" --cpu 1.0 --memory 2.0Gi -o none
else
  az containerapp job create -n "$JOB_NAME" -g "$RESOURCE_GROUP" --environment "$ENVIRONMENT" \
    --trigger-type Manual --replica-timeout "$JOB_RUN_TIMEOUT" --replica-retry-limit 0 \
    --parallelism 1 --replica-completion-count 1 --image "$JOB_IMAGE" --cpu 1.0 --memory 2.0Gi \
    --registry-server "$ACR_LOGIN_SERVER" --registry-username "$ACR_USER" --registry-password "$ACR_PASS" \
    -o none
fi

# ── 5b. Apps persistent volume (Azure Files) — durable home for built apps ─────
# Registered apps are built once into /apps/<name> on this share and run on demand; the share is
# mounted into the runner job so build_app/run_app modes share one durable, cheap artifact store.
APPS_STORAGE_ACCOUNT="${APPS_STORAGE_ACCOUNT:-dbaipocappsvol}"
APPS_SHARE="${APPS_SHARE:-apps}"
APPS_ENV_STORAGE="${APPS_ENV_STORAGE:-appsvol}"
APPS_MOUNT_PATH="/apps"
# The runner runs as non-root (uid 10001); mount the share writable by that user, else build_app
# can't write /apps/<name>. (Verified: without this, builds fail "could not create … on the volume".)
APPS_MOUNT_OPTIONS="uid=10001,gid=10001,file_mode=0777,dir_mode=0777,mfsymlinks,nobrl"
# Pick a Python that actually has PyYAML (the YAML patch below needs it; python3 may lack it).
APPS_PY=""
for _candidate in python3 python; do
  if command -v "$_candidate" >/dev/null 2>&1 && "$_candidate" -c "import yaml" >/dev/null 2>&1; then
    APPS_PY="$_candidate"; break
  fi
done

echo "==> Apps volume (Azure Files share $APPS_SHARE)"
exists az storage account show -n "$APPS_STORAGE_ACCOUNT" -g "$RESOURCE_GROUP" \
  || az storage account create -n "$APPS_STORAGE_ACCOUNT" -g "$RESOURCE_GROUP" -l "$LOCATION" \
       --sku Standard_LRS -o none
APPS_SA_KEY="$(az storage account keys list -n "$APPS_STORAGE_ACCOUNT" -g "$RESOURCE_GROUP" --query '[0].value' -o tsv)"
az storage share create --name "$APPS_SHARE" --account-name "$APPS_STORAGE_ACCOUNT" \
  --account-key "$APPS_SA_KEY" -o none >/dev/null 2>&1 || true
az containerapp env storage set -n "$ENVIRONMENT" -g "$RESOURCE_GROUP" \
  --storage-name "$APPS_ENV_STORAGE" --azure-file-account-name "$APPS_STORAGE_ACCOUNT" \
  --azure-file-account-key "$APPS_SA_KEY" --azure-file-share-name "$APPS_SHARE" \
  --access-mode ReadWrite -o none

# Mount the share at /apps in the runner job. The CLI has no job --mount flag, so patch the job's
# YAML (show → inject volume + volumeMount → update). Guarded: a failure leaves apps in sim, not broken.
# Idempotent: once mounted, the mount survives image-only job updates, and re-submitting the full
# YAML is rejected (ContainerAppInvalidMountPath) — so skip the patch when /apps is already mounted.
JOB_YAML="${TMPDIR:-/tmp}/dbai-job.yaml"
if az containerapp job show -n "$JOB_NAME" -g "$RESOURCE_GROUP" -o json 2>/dev/null | grep -q '"/apps"'; then
  echo "    $APPS_MOUNT_PATH already mounted into $JOB_NAME (skipping patch)"
elif [ -n "$APPS_PY" ] \
   && az containerapp job show -n "$JOB_NAME" -g "$RESOURCE_GROUP" -o yaml > "$JOB_YAML" 2>/dev/null \
   && APPS_ENV_STORAGE="$APPS_ENV_STORAGE" APPS_MOUNT_PATH="$APPS_MOUNT_PATH" \
      APPS_MOUNT_OPTIONS="$APPS_MOUNT_OPTIONS" JOB_YAML="$JOB_YAML" "$APPS_PY" - <<'PY'
import os, yaml
storage_name = os.environ["APPS_ENV_STORAGE"]
mount_path = os.environ["APPS_MOUNT_PATH"]
mount_options = os.environ["APPS_MOUNT_OPTIONS"]
job_yaml = os.environ["JOB_YAML"]
with open(job_yaml) as handle:
    document = yaml.safe_load(handle)
template = document.setdefault("properties", {}).setdefault("template", {})
volumes = template.get("volumes") or []
appsvol = next((v for v in volumes if v.get("name") == "appsvol"), None)
if appsvol is None:
    appsvol = {"name": "appsvol", "storageType": "AzureFile", "storageName": storage_name}
    volumes.append(appsvol)
appsvol["storageName"] = storage_name
appsvol["mountOptions"] = mount_options  # writable by the non-root runner
template["volumes"] = volumes
for container in template.get("containers") or []:
    mounts = container.get("volumeMounts") or []
    if not any(m.get("mountPath") == mount_path for m in mounts):
        mounts.append({"volumeName": "appsvol", "mountPath": mount_path})
    container["volumeMounts"] = mounts
with open(job_yaml, "w") as handle:
    yaml.safe_dump(document, handle)
PY
then
  az containerapp job update -n "$JOB_NAME" -g "$RESOURCE_GROUP" --yaml "$JOB_YAML" -o none \
    && echo "    mounted $APPS_MOUNT_PATH into $JOB_NAME (writable by the runner)" \
    || echo "    WARN: job YAML update failed — registered apps run in sim until the volume mounts"
  rm -f "$JOB_YAML"
else
  echo "    WARN: could not patch the job YAML (need a Python with PyYAML) — apps run in sim for now"
fi

# ── 6. Container App (create or update) ────────────────────────────────────────
echo "==> Container App $APP_NAME"
if exists az containerapp show -n "$APP_NAME" -g "$RESOURCE_GROUP"; then
  az containerapp registry set -n "$APP_NAME" -g "$RESOURCE_GROUP" \
    --server "$ACR_LOGIN_SERVER" --username "$ACR_USER" --password "$ACR_PASS" -o none
  az containerapp update -n "$APP_NAME" -g "$RESOURCE_GROUP" --image "$APP_IMAGE" -o none
else
  # First-time only: translate team.env infra credentials into ACA secrets + env-var references.
  declare -a SECRET_ARGS=()
  declare -a ENVVAR_ARGS=()
  if [ -f "$ENV_FILE" ]; then
    while IFS='=' read -r raw_key raw_value; do
      [[ -z "$raw_key" || "$raw_key" == \#* || -z "$raw_value" ]] && continue
      secret_name="$(echo "$raw_key" | tr '[:upper:]_' '[:lower:]-')"
      SECRET_ARGS+=("${secret_name}=${raw_value}")
      ENVVAR_ARGS+=("${raw_key}=secretref:${secret_name}")
    done < <(grep -E '^[A-Za-z_]+=' "$ENV_FILE")
  fi
  CREATE_ARGS=(-n "$APP_NAME" -g "$RESOURCE_GROUP" --environment "$ENVIRONMENT" --image "$APP_IMAGE"
    --target-port "$TARGET_PORT" --ingress external --cpu 0.25 --memory 0.5Gi
    --min-replicas 0 --max-replicas 1
    --registry-server "$ACR_LOGIN_SERVER" --registry-username "$ACR_USER" --registry-password "$ACR_PASS")
  [ ${#SECRET_ARGS[@]} -gt 0 ] && CREATE_ARGS+=(--secrets "${SECRET_ARGS[@]}")
  [ ${#ENVVAR_ARGS[@]} -gt 0 ] && CREATE_ARGS+=(--env-vars "${ENVVAR_ARGS[@]}")
  az containerapp create "${CREATE_ARGS[@]}" -o none
fi

# ── 7. Re-assert scale-to-zero (idempotent guard) ─────────────────────────────
az containerapp update -n "$APP_NAME" -g "$RESOURCE_GROUP" --min-replicas 0 --max-replicas 1 -o none

APP_FQDN="$(az containerapp show -n "$APP_NAME" -g "$RESOURCE_GROUP" \
  --query properties.configuration.ingress.fqdn -o tsv)"

# ── 8. Wire the point-to-any-repo executor (mode-dependent) ───────────────────
echo "==> Configuring repo-test executor (mode=$REPO_TEST_MODE)"
if [ "$REPO_TEST_MODE" = "sim" ]; then
  az containerapp update -n "$APP_NAME" -g "$RESOURCE_GROUP" \
    --set-env-vars REPO_TEST_EXECUTOR=sim "APP_PUBLIC_URL=https://${APP_FQDN}" -o none
else
  # Real ACA-Job executor: the app starts a Job execution per run via its system-assigned managed
  # identity (no secrets in the container). Assign the identity and grant it rights to start the job.
  PRINCIPAL_ID="$(az containerapp identity assign -n "$APP_NAME" -g "$RESOURCE_GROUP" \
    --system-assigned --query principalId -o tsv)"
  JOB_ID="$(az containerapp job show -n "$JOB_NAME" -g "$RESOURCE_GROUP" --query id -o tsv)"
  if az role assignment create --assignee "$PRINCIPAL_ID" --role "Contributor" --scope "$JOB_ID" -o none 2>/dev/null; then
    echo "    granted Contributor on $JOB_NAME to the app's managed identity"
  else
    echo "    WARN: could not create the role assignment (needs Owner / User Access Administrator)."
    echo "          Grant the app's managed identity ($PRINCIPAL_ID) rights to start the job manually:"
    echo "          az role assignment create --assignee $PRINCIPAL_ID --role Contributor --scope $JOB_ID"
  fi
  az containerapp update -n "$APP_NAME" -g "$RESOURCE_GROUP" \
    --set-env-vars \
      REPO_TEST_JOB_NAME="$JOB_NAME" \
      REPO_TEST_RESOURCE_GROUP="$RESOURCE_GROUP" \
      AZURE_SUBSCRIPTION_ID="$(az account show --query id -o tsv)" \
      "APP_PUBLIC_URL=https://${APP_FQDN}" -o none
fi

echo ""
echo "Deployed: https://${APP_FQDN}"
echo "Test-runner job: ${JOB_NAME} (executor mode: ${REPO_TEST_MODE})"
echo "First hit after idle cold-starts in ~10-30s; the app scales back to zero when unused."
