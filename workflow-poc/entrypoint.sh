#!/bin/bash
#
# Entrypoint script for the HITL POC container.
#
# Purpose: optionally bootstrap live credentials from Forge Vault, then launch the
# requested runtime mode using the shared checkpoint and audit directories.

set -e

echo "🚀 Starting HITL POC Container..."

RUNNER_MODE="${RUNNER_MODE:-tui}"
INTEGRATION_MODE="${INTEGRATION_MODE:-rest}"
CHECKPOINT_DIR="${HITL_CHECKPOINTS_DIR:-/app/.hitl_checkpoints}"
AUDIT_LOG_FILE="${HITL_AUDIT_LOG_FILE:-/app/.hitl_audit_trail/audit.jsonl}"
POLL_INTERVAL_SECONDS="${POLL_INTERVAL:-2}"

export HITL_CHECKPOINTS_DIR="$CHECKPOINT_DIR"
export INTEGRATION_MODE
mkdir -p "$CHECKPOINT_DIR" "$(dirname "$AUDIT_LOG_FILE")"

requires_live_credentials=false
if [ "$RUNNER_MODE" = "runner" ] || [ "$RUNNER_MODE" = "full" ]; then
    requires_live_credentials=true
fi

if [ "$requires_live_credentials" = true ]; then
    if [ -z "$FORGE_VAULT_URL" ]; then
        echo "❌ ERROR: FORGE_VAULT_URL not set"
        echo "   Set via: docker run -e FORGE_VAULT_URL=<url> ..."
        exit 1
    fi

    if [ -z "$FORGE_VAULT_TOKEN" ]; then
        echo "❌ ERROR: FORGE_VAULT_TOKEN not set"
        echo "   Set via: docker run -e FORGE_VAULT_TOKEN=<token> ..."
        exit 1
    fi

    echo "✅ Vault configuration validated"
    echo "   URL: $FORGE_VAULT_URL"
    echo ""
    echo "🔐 Fetching credentials from Forge Vault..."

    python /app/fetch_from_vault.py

    if [ ! -f "/tmp/.env.vault" ]; then
        echo "❌ ERROR: Credential bootstrap failed"
        echo "   Expected file /tmp/.env.vault was not created"
        exit 1
    fi

    set -a
    source /tmp/.env.vault
    set +a

    required_vars=(
        "SNOW_DEV_ADMIN_USERNAME"
        "SNOW_DEV_ADMIN_PASSWORD"
        "SNOW_DEV_ADMIN_URL"
        "JIRA_API_TOKEN"
        "JIRA_BASE_URL"
        "JIRA_USERNAME"
    )

    missing_vars=()
    for required_var_name in "${required_vars[@]}"; do
        if [ -z "${!required_var_name}" ]; then
            missing_vars+=("$required_var_name")
        fi
    done

    if [ ${#missing_vars[@]} -gt 0 ]; then
        echo "❌ ERROR: Required credentials missing after Vault bootstrap"
        for missing_var_name in "${missing_vars[@]}"; do
            echo "   - $missing_var_name"
        done
        exit 1
    fi

    unset FORGE_VAULT_TOKEN
    unset FORGE_VAULT_URL
    chmod 600 /tmp/.env.vault

    echo "✅ Credentials bootstrapped successfully"
else
    echo "ℹ️  Live credential bootstrap skipped for RUNNER_MODE=$RUNNER_MODE"
fi

echo ""
echo "🎯 Launching HITL POC (mode=$RUNNER_MODE)"
echo "   Integration Mode: $INTEGRATION_MODE"
echo "   Checkpoints: $CHECKPOINT_DIR"
echo "   Audit Log: $AUDIT_LOG_FILE"
echo ""

if [ "$RUNNER_MODE" = "demo" ]; then
    exec python /app/demo_leadership_walkthrough.py --mode demo
fi

if [ "$RUNNER_MODE" = "runner" ]; then
    exec python /app/continuous_live_runner.py \
        --poll-interval-seconds "$POLL_INTERVAL_SECONDS" \
        --checkpoint-dir "$CHECKPOINT_DIR"
fi

if [ "$RUNNER_MODE" = "full" ]; then
    python /app/continuous_live_runner.py \
        --poll-interval-seconds "$POLL_INTERVAL_SECONDS" \
        --checkpoint-dir "$CHECKPOINT_DIR" \
        --no-auto-resume-not-ready &
    exec python /app/hitl_tui_main.py \
        --checkpoint-dir "$CHECKPOINT_DIR" \
        --poll-interval-seconds "$POLL_INTERVAL_SECONDS" \
        --audit-log-file "$AUDIT_LOG_FILE"
fi

if [ "$RUNNER_MODE" = "tui" ]; then
    exec python /app/hitl_tui_main.py \
        --checkpoint-dir "$CHECKPOINT_DIR" \
        --poll-interval-seconds "$POLL_INTERVAL_SECONDS" \
        --audit-log-file "$AUDIT_LOG_FILE"
fi

echo "❌ ERROR: Unsupported RUNNER_MODE '$RUNNER_MODE'"
echo "   Supported modes: demo, runner, full, tui"
exit 1
