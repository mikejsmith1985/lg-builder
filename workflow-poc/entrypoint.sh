#!/bin/bash
#
# Entrypoint Script for HITL POC Container
#
# Purpose: Bootstrap credentials from Forge Vault at container startup, then launch
# the HITL TUI runner. This ensures no secrets are baked into the image — they are
# fetched fresh at runtime and never persist to disk beyond container lifetime.
#
# Workflow:
#   1. Validate Forge Vault configuration (URL + Token)
#   2. Fetch credentials from Vault using Python bootstrap script
#   3. Source credentials into environment
#   4. Verify all required credentials are present
#   5. Clean up sensitive files (remove tokens, restrict permissions)
#   6. Launch HITL TUI with passed arguments
#
# Security features:
#   - Vault token removed from environment after use
#   - Credential file permissions restricted to owner-only (600)
#   - Early exit on any validation failure (set -e)

set -e

echo "🚀 Starting HITL POC Container..."

# ────────────────────────────────────────────────────────────
# STEP 1: Validate Forge Vault Configuration
# ────────────────────────────────────────────────────────────
# The container requires two environment variables to bootstrap credentials.
# If either is missing, the container cannot proceed and should fail fast.

if [ -z "$FORGE_VAULT_URL" ]; then
    echo "❌ ERROR: FORGE_VAULT_URL not set"
    echo "   Set via: docker run -e FORGE_VAULT_URL=<url> ..."
    echo ""
    echo "   Example: docker run -e FORGE_VAULT_URL=http://host.docker.internal:3005 ..."
    exit 1
fi

if [ -z "$FORGE_VAULT_TOKEN" ]; then
    echo "❌ ERROR: FORGE_VAULT_TOKEN not set"
    echo "   Set via: docker run -e FORGE_VAULT_TOKEN=<token> ..."
    echo ""
    echo "   Obtain a token from Forge Vault UI or API"
    exit 1
fi

echo "✅ Vault configuration validated"
echo "   URL: $FORGE_VAULT_URL"

# ────────────────────────────────────────────────────────────
# STEP 2: Bootstrap Credentials from Vault
# ────────────────────────────────────────────────────────────
# Calls the Python script that fetches credentials from Vault API and writes
# them to /tmp/.env.vault in shell-sourceable format (VAR=value).

echo ""
echo "🔐 Fetching credentials from Forge Vault..."

python /app/fetch_from_vault.py

# Verify the credential file was created successfully
if [ ! -f "/tmp/.env.vault" ]; then
    echo ""
    echo "❌ ERROR: Credential bootstrap failed"
    echo "   Expected file /tmp/.env.vault was not created"
    echo "   Check fetch_from_vault.py logs above for details"
    exit 1
fi

echo "✅ Credentials bootstrapped successfully"

# ────────────────────────────────────────────────────────────
# STEP 3: Source Credentials into Environment
# ────────────────────────────────────────────────────────────
# The 'set -a' flag automatically exports all variables defined in the sourced file.
# This makes credentials available as environment variables for Python processes.

set -a
source /tmp/.env.vault
set +a

echo "✅ Environment variables loaded"

# ────────────────────────────────────────────────────────────
# STEP 4: Verify Critical Credentials Are Present
# ────────────────────────────────────────────────────────────
# Ensures the Vault bootstrap provided all required credentials. If any are missing,
# the container should fail rather than run in a degraded state.

required_vars=(
    "SNOW_DEV_ADMIN_USERNAME"
    "SNOW_DEV_ADMIN_PASSWORD"
    "SNOW_DEV_ADMIN_URL"
    "JIRA_API_TOKEN"
    "JIRA_BASE_URL"
)

missing_vars=()

for var in "${required_vars[@]}"; do
    if [ -z "${!var}" ]; then
        missing_vars+=("$var")
    fi
done

if [ ${#missing_vars[@]} -gt 0 ]; then
    echo ""
    echo "❌ ERROR: Required credentials missing after Vault bootstrap"
    echo ""
    echo "   Missing variables:"
    for var in "${missing_vars[@]}"; do
        echo "   - $var"
    done
    echo ""
    echo "   Verify these credentials are stored in Forge Vault with correct env var names"
    exit 1
fi

echo "✅ All required credentials present"

# ────────────────────────────────────────────────────────────
# STEP 5: Clean Up Sensitive Files
# ────────────────────────────────────────────────────────────
# Remove Vault authentication tokens from environment (no longer needed after bootstrap).
# Restrict credential file permissions to owner-only read (prevents other container
# processes from accessing secrets if running multiple services).

unset FORGE_VAULT_TOKEN
unset FORGE_VAULT_URL

chmod 600 /tmp/.env.vault

echo "✅ Sensitive data secured"

# ────────────────────────────────────────────────────────────
# STEP 6: Launch HITL TUI Runner
# ────────────────────────────────────────────────────────────
# The 'exec' replaces the shell process with Python, ensuring the TUI process receives
# signals directly (important for graceful shutdown on Ctrl+C or docker stop).
#
# Arguments are passed through from CMD or docker run command line.

echo ""
echo "🎯 Launching HITL TUI (feature/poc-9-e2e-integration)"
echo ""
echo "   Checkpoints: /app/.hitl_checkpoints"
echo "   Audit Trail: /app/.hitl_audit_trail"
echo ""
echo "   Press Ctrl+C to stop gracefully"
echo ""

exec python /app/hitl_tui_main.py "$@"
